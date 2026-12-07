// Shared Node/Bun runner for `model/report.py` used by Pi (`/sparkjoy report`)
// and programmatic Pi Durable hosts (`sparkjoy/report`). Kept separate from
// `pi/durable.ts` so the durable extension itself stays free of `node:*` imports.
//
// For Pi Durable, reads conversations, tasks, submissions, and `SparkjoyDoc`
// verdicts through `@earendil-works/pi-durable`'s read-only `Storage` API (supporting
// JSONL directories, SQLite files, and any `Storage` instance), writes Pi-format
// session/log JSONL into a temporary folder, and lets `model/report.py` handle
// fitting, replay, and HTML rendering.

import { spawn } from 'node:child_process'
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import type { Context } from '@earendil-works/chord/context'
import type { AssistantMessage, Message } from '@earendil-works/pi-ai'
import type {
  ConversationId,
  ConversationRecord,
  Cursor,
  EntryId,
  Page,
  Storage,
  TaskId,
} from '@earendil-works/pi-durable'
import type { SparkjoyDocState, SparkjoyVerdictRecord } from './durable'

const REPORT_SCRIPT = ['../model/report.py', '../../model/report.py']
  .map(rel => fileURLToPath(new URL(rel, import.meta.url)))
  .find(path => existsSync(path))!

const UV_INSTALL_URL = 'https://docs.astral.sh/uv/'

// Pi Durable's summary wrapper (`SUMMARY_PREFIX` / `SUMMARY_SUFFIX` in `@earendil-works/pi-durable`).
const DURABLE_SUMMARY_PREFIX =
  'The conversation history before this point was compacted into the following summary:\n\n<summary>\n'
const DURABLE_SUMMARY_SUFFIX = '\n</summary>'

export interface ReportOptions {
  harness: 'pi' | 'durable'
  /**
   * Session directory (Pi) or Pi Durable storage path (a JSONL directory, a
   * parent folder of JSONL stores, or a SQLite database file).
   */
  sourceDir?: string
  /**
   * Open Pi Durable `Storage` to report on directly (any backend: JSONL,
   * SQLite, Memory, IndexedDB). Takes precedence over `sourceDir`.
   */
  storage?: Storage
  /** sparkjoy data directory holding logs and `figures.json` (Pi). */
  dataDir?: string
  /**
   * Save fitted figures: `true` writes the default path (`figures.json` for Pi;
   * `sparkjoy-figures.json` beside `sourceDir` for Pi Durable), a string writes
   * that path, `false`/omitted leaves saved figures untouched.
   */
  figures?: boolean | string
  /** Extra CLI flags forwarded to `model/report.py` (e.g. `--since`, `--until`, `--no-open`). */
  extraArgs?: readonly string[]
  /** Cancellation signal for the subprocess. */
  signal?: AbortSignal
}

export interface ReportResult {
  summary: string
  htmlPath: string
}

/** Reads a saved `figures.json` file, returning `undefined` when missing or unreadable. */
export function readFiguresFile(path: string): Record<string, unknown> | undefined {
  try {
    return JSON.parse(readFileSync(path, 'utf8'))
  } catch {
    return undefined
  }
}

async function scanAll<T>(
  fetch: (cursor: Cursor | undefined) => Promise<Page<T, Cursor>>,
): Promise<T[]> {
  const out: T[] = []
  let cursor: Cursor | undefined
  for (;;) {
    const page = await fetch(cursor)
    out.push(...page.items)
    if (!page.next) return out
    cursor = page.next
  }
}

function textOf(content: unknown): string {
  if (typeof content === 'string') return content
  if (!Array.isArray(content)) return ''
  return content
    .filter(
      (b): b is { type: 'text'; text: string } =>
        Boolean(b) &&
        typeof b === 'object' &&
        (b as { type?: unknown }).type === 'text' &&
        typeof (b as { text?: unknown }).text === 'string',
    )
    .map(b => b.text)
    .join('\n')
}

function unwrapSummary(text: string): string {
  let out = text
  if (out.startsWith(DURABLE_SUMMARY_PREFIX)) {
    out = out.slice(DURABLE_SUMMARY_PREFIX.length)
  }
  if (out.endsWith(DURABLE_SUMMARY_SUFFIX)) {
    out = out.slice(0, -DURABLE_SUMMARY_SUFFIX.length)
  }
  return out
}

function verdictDedupKey(v: SparkjoyVerdictRecord): string {
  return `${v.t}|${v.kind}|${v.tokens}|${v.reason}|${v.compactionTaskId ?? ''}`
}

function hasUsage(msg: Message | undefined): msg is AssistantMessage {
  if (!msg || msg.role !== 'assistant') return false
  if (msg.stopReason === 'error' || msg.stopReason === 'aborted') return false
  const u = msg.usage
  return (u.input || u.cacheRead || u.cacheWrite || u.output) > 0
}

function iso(ms: number): string {
  return new Date(ms).toISOString()
}

function normalizeVerdict(
  v: SparkjoyVerdictRecord,
  sessionId: string,
): Record<string, unknown> {
  const out: Record<string, unknown> = {
    t: iso(v.t),
    session: sessionId,
    event: 'verdict',
    kind: v.kind,
    reason: v.reason,
    tokens: v.tokens,
    missed: v.missed,
  }
  if (v.idleMinutes !== undefined) out.idle_minutes = v.idleMinutes
  if (v.compactsAt !== undefined) out.compacts_at = v.compactsAt
  if (v.window !== undefined) out.window = v.window
  if (v.figures !== undefined) out.figures = v.figures
  if (v.compactBias !== undefined) out.compact_bias = v.compactBias
  if (v.betaThreshold !== undefined) out.beta_threshold = v.betaThreshold
  if (v.answer !== undefined) out.answer = v.answer
  if (
    v.cacheRead !== undefined ||
    v.cacheWrite !== undefined ||
    v.input !== undefined ||
    v.output !== undefined
  ) {
    out.usage = {
      input: v.input ?? 0,
      cacheRead: v.cacheRead ?? 0,
      cacheWrite: v.cacheWrite ?? 0,
      output: v.output ?? 0,
    }
  }
  return out
}

async function exportDurableStorage(
  storage: Storage,
  idPrefix: string,
  sessionsDir: string,
  logDir: string,
  ctx: Context,
): Promise<void> {
  const [convs, tasks, subs] = await Promise.all([
    scanAll(c => storage.scanConversations({ order: 'ascending' }, 200, c, ctx)),
    scanAll(c => storage.scanTasks({ order: 'ascending' }, 200, c, ctx)),
    scanAll(c =>
      storage.scanSubmissions({ status: 'done', order: 'ascending' }, 200, c, ctx),
    ),
  ])

  const convById = new Map<ConversationId, ConversationRecord>(
    convs.map(c => [c.id, c]),
  )
  const taskById = new Map(tasks.map(t => [t.id, t]))
  const subEntryToCompTask = new Map<EntryId, TaskId>()
  for (const sub of subs) {
    if (
      sub.type === 'write' &&
      sub.requestId?.startsWith('compaction:') &&
      sub.entry !== undefined
    ) {
      const tid = Number(sub.requestId.slice('compaction:'.length))
      if (Number.isFinite(tid)) subEntryToCompTask.set(sub.entry, tid as TaskId)
    }
  }

  const verdictsByConv = new Map<ConversationId, readonly SparkjoyVerdictRecord[]>()
  for (const conv of convs) {
    if (conv.owner !== undefined) continue
    const rec = await storage.findDocument(
      {
        kind: 'sparkjoy.state',
        scope: { kind: 'conversation', conversationId: conv.id },
      },
      'current',
      ctx,
    )
    if (!rec) continue
    const stored = await storage.document(rec.id, 'current', ctx)
    const state = stored?.value as SparkjoyDocState | undefined
    if (Array.isArray(state?.verdicts)) verdictsByConv.set(conv.id, state.verdicts)
  }

  const rootOwner = (conv: ConversationRecord): ConversationId => {
    const seen = new Set<ConversationId>([conv.id])
    let cur = conv
    while (cur.owner) {
      const parent = convById.get(cur.owner.conversationId)
      if (!parent || seen.has(parent.id)) break
      seen.add(parent.id)
      cur = parent
    }
    return cur.id
  }

  const subagentLines = new Map<ConversationId, string[]>()
  for (const conv of convs) {
    if (!conv.owner) continue
    const rootId = rootOwner(conv)
    const entries = await scanAll(c =>
      storage.scanEntries(
        {
          conversationId: conv.id,
          minEntryId: conv.parent ? ((conv.parent.at + 1) as EntryId) : undefined,
          order: 'ascending',
        },
        200,
        c,
        ctx,
      ),
    )
    for (const entry of entries) {
      if (entry.conversationId !== conv.id || entry.kind !== 'pi.assistant') continue
      const msg = entry.model?.[0]
      if (!hasUsage(msg)) continue
      const lines = subagentLines.get(rootId) ?? []
      lines.push(
        JSON.stringify({
          type: 'usage',
          id: `sub-${entry.id}`,
          timestamp: iso(msg.timestamp),
          kind: 'subagent',
          usage: msg.usage,
        }),
      )
      subagentLines.set(rootId, lines)
    }
  }

  const ancestorVerdictKeys = (conv: ConversationRecord): Set<string> => {
    const keys = new Set<string>()
    const seen = new Set<ConversationId>([conv.id])
    let cur = conv
    while (cur.parent) {
      const pid = cur.parent.conversationId
      if (seen.has(pid)) break
      seen.add(pid)
      for (const v of verdictsByConv.get(pid) ?? []) keys.add(verdictDedupKey(v))
      const next = convById.get(pid)
      if (!next) break
      cur = next
    }
    return keys
  }

  for (const conv of convs) {
    if (conv.owner !== undefined) continue
    const rawEntries = await scanAll(c =>
      storage.scanEntries(
        {
          conversationId: conv.id,
          minEntryId: conv.parent ? ((conv.parent.at + 1) as EntryId) : undefined,
          order: 'ascending',
        },
        200,
        c,
        ctx,
      ),
    )
    const entries = rawEntries.filter(e => e.conversationId === conv.id)
    if (entries.length === 0) continue

    const sessionId = `${idPrefix}${conv.id}`
    const inherited = ancestorVerdictKeys(conv)
    const ownVerdicts = (verdictsByConv.get(conv.id) ?? []).filter(
      v => !inherited.has(verdictDedupKey(v)),
    )

    const sparkjoyCompTasks = new Set<TaskId>()
    const verdictByCompTask = new Map<TaskId, SparkjoyVerdictRecord>()
    for (const v of ownVerdicts) {
      if (v.compactionTaskId !== undefined) {
        sparkjoyCompTasks.add(v.compactionTaskId)
        verdictByCompTask.set(v.compactionTaskId, v)
      }
    }
    for (const task of tasks) {
      if (task.conversationId !== conv.id || task.kind !== 'pi.compaction') continue
      const ownerKind =
        task.owner !== undefined ? taskById.get(task.owner)?.kind : undefined
      if (ownerKind === 'sparkjoy.judge' || ownerKind === 'sparkjoy.idle') {
        sparkjoyCompTasks.add(task.id)
      }
    }

    const sessionLines: string[] = [
      JSON.stringify({ type: 'session', version: 3, id: sessionId, timestamp: iso(0) }),
    ]
    const logLines: string[] = ownVerdicts.map(v =>
      JSON.stringify(normalizeVerdict(v, sessionId)),
    )

    let lastTsMs = 0
    let lastContextTokens: number | undefined
    for (const entry of entries) {
      const msg = entry.model?.[0]
      const msgTs = msg && typeof msg.timestamp === 'number' ? msg.timestamp : undefined
      if (
        entry.kind === 'pi.user' ||
        entry.kind === 'pi.tool-result' ||
        entry.kind === 'pi.assistant'
      ) {
        if (!msg) continue
        const dur =
          entry.kind === 'pi.assistant' &&
          typeof (msg as AssistantMessage & { durationMs?: number }).durationMs ===
            'number'
            ? (msg as AssistantMessage & { durationMs?: number }).durationMs!
            : 0
        const tsMs = (msgTs ?? lastTsMs) + dur
        lastTsMs = tsMs
        if (hasUsage(msg)) {
          const u = msg.usage
          lastContextTokens = u.input + u.cacheRead + u.cacheWrite + u.output
        }
        sessionLines.push(
          JSON.stringify({
            type: 'message',
            id: String(entry.id),
            timestamp: iso(tsMs),
            message: msg,
          }),
        )
      } else if (entry.kind === 'pi.compaction') {
        const compTid = entry.byTaskId ?? subEntryToCompTask.get(entry.id)
        const task = compTid !== undefined ? taskById.get(compTid) : undefined
        const tsMs = msgTs ?? task?.endedAt ?? lastTsMs
        lastTsMs = tsMs
        const summary = unwrapSummary(textOf(msg?.content))
        const matchedV =
          compTid !== undefined ? verdictByCompTask.get(compTid) : undefined
        const tokensBefore = matchedV?.tokens ?? lastContextTokens
        const isSparkjoy = compTid !== undefined && sparkjoyCompTasks.has(compTid)
        const data = entry.data as { reason?: string } | undefined
        const reason = typeof data?.reason === 'string' ? data.reason : undefined

        const compLine: Record<string, unknown> = {
          type: 'compaction',
          id: String(entry.id),
          timestamp: iso(tsMs),
          summary,
        }
        if (tokensBefore !== undefined) compLine.tokensBefore = tokensBefore
        if (matchedV?.summaryTokens) {
          compLine.usage = { output: matchedV.summaryTokens }
        }
        if (!isSparkjoy && reason === undefined) compLine.fromHook = true
        sessionLines.push(JSON.stringify(compLine))

        if (isSparkjoy) {
          const startMs = Math.min(task?.startedAt ?? tsMs, tsMs)
          const endMs = Math.max(task?.endedAt ?? tsMs, tsMs)
          logLines.push(
            JSON.stringify({
              t: iso(startMs),
              session: sessionId,
              event: 'compaction',
              phase: 'start',
            }),
            JSON.stringify({
              t: iso(endMs),
              session: sessionId,
              event: 'compaction',
              phase: 'end',
            }),
          )
        } else if (reason !== undefined) {
          logLines.push(
            JSON.stringify({
              t: iso(tsMs),
              session: sessionId,
              event: 'session.compact',
              entry_id: String(entry.id),
              reason,
            }),
          )
        }
      }
    }

    for (const subLine of subagentLines.get(conv.id) ?? []) {
      sessionLines.push(subLine)
    }

    const fileStem = `${String(conv.id).padStart(8, '0')}_${sessionId}`
    writeFileSync(
      join(sessionsDir, `${fileStem}.jsonl`),
      `${sessionLines.join('\n')}\n`,
    )
    if (logLines.length > 0) {
      const convLogDir = join(logDir, sessionId)
      mkdirSync(convLogDir, { recursive: true })
      writeFileSync(join(convLogDir, 'durable.jsonl'), `${logLines.join('\n')}\n`)
    }
  }
}

async function openDurableStorages(
  sourcePath: string,
  ctx: Context,
): Promise<Storage[]> {
  if (!existsSync(sourcePath)) return []
  const st = statSync(sourcePath)
  if (st.isFile()) {
    const { openNodeSqliteStorage } =
      await import('@earendil-works/pi-durable/storage/sqlite/node')
    return [await openNodeSqliteStorage(sourcePath, { mode: 'read-only' })]
  }
  const dirs = existsSync(join(sourcePath, 'main.jsonl'))
    ? [sourcePath]
    : readdirSync(sourcePath, { withFileTypes: true })
        .filter(
          d => d.isDirectory() && existsSync(join(sourcePath, d.name, 'main.jsonl')),
        )
        .map(d => join(sourcePath, d.name))
        .sort()
  if (dirs.length === 0) return []
  const { openNodeJsonlStorage } =
    await import('@earendil-works/pi-durable/storage/jsonl/node')
  return Promise.all(
    dirs.map(dir => openNodeJsonlStorage(dir, ctx, { readOnly: true })),
  )
}

function reportArgs(
  harness: 'pi' | 'durable',
  sourceDir: string | undefined,
  figures: boolean | string | undefined,
  extraArgs: readonly string[] | undefined,
): string[] {
  const args = ['run', '--script', '--locked', REPORT_SCRIPT, '--harness', harness]
  if (sourceDir) args.push('--projects', sourceDir)
  if (figures === true) {
    args.push('--figures')
  } else if (typeof figures === 'string') {
    args.push('--figures', figures)
  }
  if (extraArgs?.length) args.push(...extraArgs)
  return args
}

function parseReportOutput(stdout: string): ReportResult {
  const lines = stdout
    .split(/\r?\n/)
    .map(line => line.trimEnd())
    .filter(line => line.length > 0)
  const htmlPath = lines.at(-1) ?? ''
  const summary = lines.slice(0, -1).join('\n')
  return { summary, htmlPath }
}

/** Runs `model/report.py` via `uv` and resolves with the printed summary and HTML path. */
export async function generateReport(options: ReportOptions): Promise<ReportResult> {
  let tmpDir: string | undefined
  let sourceDir = options.sourceDir
  let dataDir = options.dataDir
  let figures = options.figures
  const opened: Storage[] = []
  let closeCtx: Context | undefined

  try {
    if (options.harness === 'durable') {
      if (!options.storage && !options.sourceDir) {
        throw new Error('sparkjoy durable report needs `sourceDir` or `storage`.')
      }
      if (figures === true) {
        if (!options.sourceDir) {
          throw new Error(
            'Pass a file path in `figures` when reporting from a `Storage` instance.',
          )
        }
        const isFile =
          existsSync(options.sourceDir) && statSync(options.sourceDir).isFile()
        figures = isFile
          ? `${options.sourceDir}.sparkjoy-figures.json`
          : join(options.sourceDir, 'sparkjoy-figures.json')
      }

      const { BACKGROUND_CONTEXT } = await import('@earendil-works/chord/context')
      closeCtx = BACKGROUND_CONTEXT
      const storages = options.storage
        ? [options.storage]
        : await openDurableStorages(options.sourceDir!, BACKGROUND_CONTEXT)
      if (!options.storage) opened.push(...storages)

      tmpDir = mkdtempSync(join(tmpdir(), 'sparkjoy-durable-report-'))
      const sessionsDir = join(tmpDir, 'sessions')
      const tmpDataDir = join(tmpDir, 'data')
      const logDir = join(tmpDataDir, 'log')
      mkdirSync(sessionsDir, { recursive: true })
      mkdirSync(logDir, { recursive: true })

      for (let i = 0; i < storages.length; i++) {
        const prefix = storages.length > 1 ? `s${i}-` : ''
        await exportDurableStorage(
          storages[i]!,
          prefix,
          sessionsDir,
          logDir,
          BACKGROUND_CONTEXT,
        )
      }
      sourceDir = sessionsDir
      dataDir = tmpDataDir
    }

    const args = reportArgs(options.harness, sourceDir, figures, options.extraArgs)
    return await new Promise<ReportResult>((resolve, reject) => {
      const child = spawn('uv', args, {
        stdio: ['ignore', 'pipe', 'pipe'],
        env: dataDir ? { ...process.env, SPARKJOY_DATA: dataDir } : process.env,
        signal: options.signal,
      })
      let stdout = ''
      let stderr = ''
      child.stdout.setEncoding('utf8')
      child.stderr.setEncoding('utf8')
      child.stdout.on('data', chunk => {
        stdout += chunk
      })
      child.stderr.on('data', chunk => {
        stderr += chunk
      })
      child.on('error', err => {
        const code = (err as NodeJS.ErrnoException).code
        if (code === 'ENOENT') {
          reject(new Error(`sparkjoy report needs uv (${UV_INSTALL_URL}).`))
          return
        }
        reject(err)
      })
      child.on('close', code => {
        if (code === 0) {
          resolve(parseReportOutput(stdout))
          return
        }
        const detail = stderr.trim() || stdout.trim() || `exit code ${code}`
        reject(new Error(`sparkjoy report failed: ${detail}`))
      })
    })
  } finally {
    for (const s of opened) {
      if (closeCtx) await s.close(closeCtx).catch(() => {})
    }
    if (tmpDir) rmSync(tmpDir, { recursive: true, force: true })
  }
}
