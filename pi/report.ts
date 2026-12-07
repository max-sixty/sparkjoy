// Shared Node/Bun runner for `model/report.py` used by Pi (`/sparkjoy report`)
// and programmatic Pi Durable hosts (`@max-sixty/sparkjoy/report`). Kept separate
// from `pi/durable.ts` so the durable extension itself stays free of `node:*` imports.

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
  EntryRecord,
  Page,
  Storage,
  TaskId,
} from '@earendil-works/pi-durable'
import type { SparkjoyDocState, SparkjoyVerdictRecord } from './durable.js'

const REPORT_SCRIPT = ['../model/report.py', '../../model/report.py']
  .map(rel => fileURLToPath(new URL(rel, import.meta.url)))
  .find(path => existsSync(path))!

const UV_INSTALL_URL = 'https://docs.astral.sh/uv/'
const DURABLE_SUMMARY_PREFIX =
  'The conversation history before this point was compacted into the following summary:\n\n<summary>\n'
const DURABLE_SUMMARY_SUFFIX = '\n</summary>'

export interface ReportOptions {
  harness: 'pi' | 'durable'
  /** Session dir (Pi) or Pi Durable JSONL dir, parent folder of stores, or SQLite file. */
  sourceDir?: string
  /** Open Pi Durable `Storage` (JSONL, SQLite, Memory, IndexedDB); overrides `sourceDir`. */
  storage?: Storage
  /** sparkjoy data directory holding logs and `figures.json` (Pi). */
  dataDir?: string
  /** Save fitted figures: `true` for default path, or an explicit output path. */
  figures?: boolean | string
  /** Extra CLI flags forwarded to `model/report.py` (e.g. `--since`, `--until`, `--no-open`). */
  extraArgs?: readonly string[]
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
  for (let cursor: Cursor | undefined; ;) {
    const page = await fetch(cursor)
    out.push(...page.items)
    if (!page.next) return out
    cursor = page.next
  }
}

async function ownEntries(
  storage: Storage,
  conv: ConversationRecord,
  ctx: Context,
): Promise<EntryRecord[]> {
  const all = await scanAll(c =>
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
  return all.filter(e => e.conversationId === conv.id)
}

const iso = (ms: number) => new Date(ms).toISOString()
const verdictKey = (v: SparkjoyVerdictRecord) =>
  `${v.t}|${v.kind}|${v.tokens}|${v.reason}|${v.compactionTaskId ?? ''}`

function hasUsage(msg: Message | undefined): msg is AssistantMessage {
  if (!msg || msg.role !== 'assistant') return false
  if (msg.stopReason === 'error' || msg.stopReason === 'aborted') return false
  const u = msg.usage
  return (u.input || u.cacheRead || u.cacheWrite || u.output) > 0
}

function unwrapSummary(content: unknown): string {
  const raw =
    typeof content === 'string'
      ? content
      : Array.isArray(content)
        ? content
            .filter(
              (b): b is { type: 'text'; text: string } =>
                b?.type === 'text' && typeof b.text === 'string',
            )
            .map(b => b.text)
            .join('\n')
        : ''
  const trimmed = raw.startsWith(DURABLE_SUMMARY_PREFIX)
    ? raw.slice(DURABLE_SUMMARY_PREFIX.length)
    : raw
  return trimmed.endsWith(DURABLE_SUMMARY_SUFFIX)
    ? trimmed.slice(0, -DURABLE_SUMMARY_SUFFIX.length)
    : trimmed
}

function normalizeVerdict(v: SparkjoyVerdictRecord, session: string) {
  const hasCounts = (v.cacheRead ?? v.cacheWrite ?? v.input ?? v.output) !== undefined
  return {
    t: iso(v.t),
    session,
    event: 'verdict',
    kind: v.kind,
    reason: v.reason,
    tokens: v.tokens,
    missed: v.missed,
    idle_minutes: v.idleMinutes,
    compacts_at: v.compactsAt,
    window: v.window,
    figures: v.figures,
    compact_bias: v.compactBias,
    beta_threshold: v.betaThreshold,
    answer: v.answer,
    usage: hasCounts
      ? {
          input: v.input ?? 0,
          cacheRead: v.cacheRead ?? 0,
          cacheWrite: v.cacheWrite ?? 0,
          output: v.output ?? 0,
        }
      : undefined,
  }
}

// Exports a Pi Durable `Storage` into Pi session + sparkjoy log JSONL files so
// `model/report.py` handles fitting, replay, and rendering without knowing
// pi-durable's storage format.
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

  const convById = new Map(convs.map(c => [c.id, c]))
  const taskById = new Map<TaskId, (typeof tasks)[number]>(tasks.map(t => [t.id, t]))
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
  const subagentRecords = new Map<ConversationId, object[]>()
  for (const conv of convs) {
    if (conv.owner !== undefined) {
      const seen = new Set<ConversationId>([conv.id])
      let root = conv
      while (root.owner && !seen.has(root.owner.conversationId)) {
        const parent = convById.get(root.owner.conversationId)
        if (!parent) break
        seen.add(parent.id)
        root = parent
      }
      const entries = await ownEntries(storage, conv, ctx)
      for (const entry of entries) {
        if (entry.kind !== 'pi.assistant') continue
        const msg = entry.model?.[0]
        if (!hasUsage(msg)) continue
        const list = subagentRecords.get(root.id) ?? []
        list.push({
          type: 'usage',
          id: `sub-${entry.id}`,
          timestamp: iso(msg.timestamp),
          kind: 'subagent',
          usage: msg.usage,
        })
        subagentRecords.set(root.id, list)
      }
      continue
    }
    const rec = await storage.findDocument(
      {
        kind: 'sparkjoy.state',
        scope: { kind: 'conversation', conversationId: conv.id },
      },
      'current',
      ctx,
    )
    const stored = rec ? await storage.document(rec.id, 'current', ctx) : undefined
    const state = stored?.value as SparkjoyDocState | undefined
    if (Array.isArray(state?.verdicts)) verdictsByConv.set(conv.id, state.verdicts)
  }

  for (const conv of convs) {
    if (conv.owner !== undefined) continue
    const entries = await ownEntries(storage, conv, ctx)
    if (entries.length === 0) continue

    const sessionId = `${idPrefix}${conv.id}`
    const inherited = new Set<string>()
    for (let cur = conv; cur.parent;) {
      const parent = convById.get(cur.parent.conversationId)
      if (!parent) break
      for (const v of verdictsByConv.get(parent.id) ?? []) inherited.add(verdictKey(v))
      cur = parent
    }
    const ownVerdicts = (verdictsByConv.get(conv.id) ?? []).filter(
      v => !inherited.has(verdictKey(v)),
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

    const sessionRecs: object[] = [
      { type: 'session', version: 3, id: sessionId, timestamp: iso(0) },
    ]
    const logRecs: object[] = ownVerdicts.map(v => normalizeVerdict(v, sessionId))

    let lastTsMs = 0
    let lastContextTokens: number | undefined
    for (const entry of entries) {
      const msg = entry.model?.[0]
      const msgTs = typeof msg?.timestamp === 'number' ? msg.timestamp : undefined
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
        lastTsMs = (msgTs ?? lastTsMs) + dur
        if (hasUsage(msg)) {
          const u = msg.usage
          lastContextTokens = u.input + u.cacheRead + u.cacheWrite + u.output
        }
        sessionRecs.push({
          type: 'message',
          id: String(entry.id),
          timestamp: iso(lastTsMs),
          message: msg,
        })
      } else if (entry.kind === 'pi.compaction') {
        const compTid = entry.byTaskId ?? subEntryToCompTask.get(entry.id)
        const task = compTid !== undefined ? taskById.get(compTid) : undefined
        lastTsMs = msgTs ?? task?.endedAt ?? lastTsMs
        const matchedV =
          compTid !== undefined ? verdictByCompTask.get(compTid) : undefined
        const isSparkjoy = compTid !== undefined && sparkjoyCompTasks.has(compTid)
        const rawReason = (entry.data as { reason?: unknown } | undefined)?.reason
        const reason = typeof rawReason === 'string' ? rawReason : undefined

        sessionRecs.push({
          type: 'compaction',
          id: String(entry.id),
          timestamp: iso(lastTsMs),
          summary: unwrapSummary(msg?.content),
          tokensBefore: matchedV?.tokens ?? lastContextTokens,
          usage: matchedV?.summaryTokens
            ? { output: matchedV.summaryTokens }
            : undefined,
          fromHook: !isSparkjoy && reason === undefined ? true : undefined,
        })
        if (isSparkjoy) {
          logRecs.push(
            {
              t: iso(Math.min(task?.startedAt ?? lastTsMs, lastTsMs)),
              session: sessionId,
              event: 'compaction',
              phase: 'start',
            },
            {
              t: iso(Math.max(task?.endedAt ?? lastTsMs, lastTsMs)),
              session: sessionId,
              event: 'compaction',
              phase: 'end',
            },
          )
        } else if (reason !== undefined) {
          logRecs.push({
            t: iso(lastTsMs),
            session: sessionId,
            event: 'session.compact',
            entry_id: String(entry.id),
            reason,
          })
        }
      }
    }

    sessionRecs.push(...(subagentRecords.get(conv.id) ?? []))
    const fileStem = `${String(conv.id).padStart(8, '0')}_${sessionId}`
    writeFileSync(
      join(sessionsDir, `${fileStem}.jsonl`),
      `${sessionRecs.map(r => JSON.stringify(r)).join('\n')}\n`,
    )
    if (logRecs.length > 0) {
      const convLogDir = join(logDir, sessionId)
      mkdirSync(convLogDir, { recursive: true })
      writeFileSync(
        join(convLogDir, 'durable.jsonl'),
        `${logRecs.map(r => JSON.stringify(r)).join('\n')}\n`,
      )
    }
  }
}

async function openDurableStorages(
  sourcePath: string,
  ctx: Context,
): Promise<Storage[]> {
  if (!existsSync(sourcePath)) return []
  if (statSync(sourcePath).isFile()) {
    const { openNodeSqliteStorage } =
      await import('@earendil-works/pi-durable/storage/sqlite/node')
    return [await openNodeSqliteStorage(sourcePath)]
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
        figures =
          existsSync(options.sourceDir) && statSync(options.sourceDir).isFile()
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
        await exportDurableStorage(
          storages[i]!,
          storages.length > 1 ? `s${i}-` : '',
          sessionsDir,
          logDir,
          BACKGROUND_CONTEXT,
        )
      }
      sourceDir = sessionsDir
      dataDir = tmpDataDir
    }

    const args = [
      'run',
      '--script',
      '--locked',
      REPORT_SCRIPT,
      '--harness',
      options.harness,
      ...(sourceDir ? ['--projects', sourceDir] : []),
      ...(figures === true
        ? ['--figures']
        : typeof figures === 'string'
          ? ['--figures', figures]
          : []),
      ...(options.extraArgs ?? []),
    ]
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
        reject(
          code === 'ENOENT'
            ? new Error(`sparkjoy report needs uv (${UV_INSTALL_URL}).`)
            : err,
        )
      })
      child.on('close', code => {
        if (code !== 0) {
          const detail = stderr.trim() || stdout.trim() || `exit code ${code}`
          reject(new Error(`sparkjoy report failed: ${detail}`))
          return
        }
        const lines = stdout
          .split(/\r?\n/)
          .map(line => line.trimEnd())
          .filter(Boolean)
        resolve({
          summary: lines.slice(0, -1).join('\n'),
          htmlPath: lines.at(-1) ?? '',
        })
      })
    })
  } finally {
    for (const s of opened) {
      if (closeCtx) await s.close(closeCtx).catch(() => {})
    }
    if (tmpDir) rmSync(tmpDir, { recursive: true, force: true })
  }
}
