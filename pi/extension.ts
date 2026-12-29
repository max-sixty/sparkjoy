// Pi (`@earendil-works/pi-coding-agent`) extension for sparkjoy.
//
// At the end of each settled run (`agent_settled`) where its question's
// threshold is above 0 (`turnEnd`), and before an idle session's
// prompt cache lapses, asks the session's own model over its
// prompt-cached transcript whether to compact, and compacts via `ctx.compact()`
// if it says to. Because Pi persists the system prompt and active tool
// declarations inline as `SystemMessage` entries in the session projection,
// replaying `convertToLlm(projection.messages)` with `sessionId` and
// `disableContinuation: true` hits the warm prompt cache directly without
// touching the conversation history.

import { appendFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { isAbsolute, join, relative } from 'node:path'
import type {
  Api,
  AssistantMessage,
  Message,
  Model,
  ModelThinkingLevel,
  SimpleStreamOptions,
  Usage,
} from '@earendil-works/pi-ai'
import {
  convertToLlm,
  DEFAULT_COMPACTION_SETTINGS,
  type ExtensionAPI,
  type ExtensionContext,
  type ExtensionFactory,
  getAgentDir,
} from '@earendil-works/pi-coding-agent'
import { Text } from '@earendil-works/pi-tui'
import {
  type Ask,
  askedAt,
  classifyVerdict,
  type Figures,
  firstAsked,
  formatStatusLines,
  idleDue,
  idleStart,
  LATE_MS,
  type Mode,
  MODES,
  question,
  resolveFigures,
  type Settings,
  settingsOf,
  turnEnd,
  type Verdict,
  verdictLine,
} from '../hooks/decision.js'
import { generateReport, readFiguresFile } from './report.js'
import {
  contextTokensOf,
  effectiveWindow,
  extractText,
  idleAt,
  idlePlan,
  judgeStreamOptions,
  missedCache,
  modelFigures,
  type TurnEnd,
} from './shared.js'

const ENTRY_TYPE = 'sparkjoy'

export interface SparkjoyPiVerdict {
  event: 'verdict' | 'compaction'
  kind?: string
  reason?: string
  tokens?: number
  idle_minutes?: number
  missed?: boolean
  phase?: 'start' | 'end'
  error?: string
  line?: string
  // Where the session compacts at the end of its context window, its context
  // window, and the β below which the question said to compact; and the model's
  // whole answer, with the model that gave it.
  compacts_at?: number
  window?: number
  beta_threshold?: number
  answer?: Verdict
  model?: string
}

export interface SparkjoyPiOptions {
  /** Override persisted settings (primarily for tests or programmatic hosts). */
  settings?: Partial<Settings>
  /** Directory for `settings.json` and `log/`. Defaults to `<agentDir>/sparkjoy`. */
  dataDir?: string
  /** Run even when `ctx.hasUI` is false (e.g. SDK or test sessions). */
  allowHeadless?: boolean
  /** Clock override for deterministic timer tests. */
  now?: () => number
  /**
   * Timer override for deterministic timer tests. `fn` returns the promise of
   * the work it starts, so a test can wait for that work to finish.
   */
  setTimer?: (fn: () => Promise<void>, ms: number) => ReturnType<typeof setTimeout>
  clearTimer?: (id: ReturnType<typeof setTimeout>) => void
  /** Observer called on every logged verdict/compaction record. */
  onEvent?: (record: SparkjoyPiVerdict) => void
}

type Watch = {
  changes: number
  compactingSelf: boolean
  idleTimer?: ReturnType<typeof setTimeout>
}

function defaultDataDir() {
  return join(getAgentDir(), 'sparkjoy')
}

function readSettingsFile(dataDir: string): Record<string, unknown> {
  try {
    return JSON.parse(readFileSync(join(dataDir, 'settings.json'), 'utf8'))
  } catch {
    return {}
  }
}

// Re-reads `settings.json` before applying `patch` so concurrent Pi sessions
// editing different fields do not overwrite each other.
function updateSettingsFile(
  dataDir: string,
  patch: Partial<Pick<Settings, 'mode' | 'compact_bias' | 'instructions'>>,
): Settings {
  const merged = settingsOf({ ...readSettingsFile(dataDir), ...patch })
  mkdirSync(dataDir, { recursive: true })
  const out: Record<string, unknown> = {
    mode: merged.mode,
    compact_bias: merged.compact_bias,
  }
  if (merged.instructions) out.instructions = merged.instructions
  writeFileSync(join(dataDir, 'settings.json'), `${JSON.stringify(out, null, 2)}\n`)
  return merged
}

function readSavedFigures(dataDir: string): Record<string, unknown> | undefined {
  return readFiguresFile(join(dataDir, 'figures.json'))
}

function appendLog(
  dataDir: string,
  sessionId: string,
  nowMs: number,
  facts: Record<string, unknown>,
) {
  try {
    const t = new Date(nowMs).toISOString()
    const dir = join(dataDir, 'log', sessionId)
    mkdirSync(dir, { recursive: true })
    const path = join(dir, `${t.slice(0, 10)}.jsonl`)
    appendFileSync(path, `${JSON.stringify({ t, session: sessionId, ...facts })}\n`)
  } catch {
    // Logging is best-effort; never fail a turn over a log write.
  }
}

// Returns the latest assistant message after the most recent compaction on the
// branch. Stops at a `compaction` entry so post-auto-compaction turn ends and
// `/sparkjoy` never reuse stale pre-compaction usage.
function lastAssistantMessage(ctx: ExtensionContext): AssistantMessage | undefined {
  const branch = ctx.sessionManager.getBranch()
  for (let i = branch.length - 1; i >= 0; i--) {
    const entry = branch[i]
    if (entry.type === 'compaction') return undefined
    if (entry.type === 'message' && entry.message.role === 'assistant') {
      return entry.message
    }
  }
  return undefined
}

// Returns the latest successful assistant message on the branch, looking past
// compactions, so a router model resolves to the model that answered last even
// right after a compaction, as Pi's own context limits do (`virtual-models.md`).
// Pick models with it, not usage: that is `lastAssistantMessage`'s job.
function lastResponse(ctx: ExtensionContext): AssistantMessage | undefined {
  const branch = ctx.sessionManager.getBranch()
  for (let i = branch.length - 1; i >= 0; i--) {
    const entry = branch[i]
    if (
      entry.type === 'message' &&
      entry.message.role === 'assistant' &&
      entry.message.stopReason !== 'error' &&
      entry.message.stopReason !== 'aborted'
    ) {
      return entry.message
    }
  }
  return undefined
}

// Entry types that never enter the model's context (`docs/extensions.md`).
const NON_CONTEXT_ENTRIES = new Set(['custom', 'usage', 'label', 'session_info'])

// Latest context-bearing entry ID on the branch, ignoring metadata/state
// entries so turn-end and idle checks detect `!cmd`, custom messages, `/tree`,
// and compaction without dropping verdicts when another extension appends state.
function latestContentEntryId(ctx: ExtensionContext): string | undefined {
  const branch = ctx.sessionManager.getBranch()
  for (let i = branch.length - 1; i >= 0; i--) {
    const entry = branch[i]
    if (!NON_CONTEXT_ENTRIES.has(entry.type)) {
      return entry.id
    }
  }
  return undefined
}

// When Pi last refreshed the prompt cache to keep it warm, which it records in
// the session, or 0 where it never has.
function refreshedAt(ctx: ExtensionContext): number {
  const last = ctx.sessionManager
    .getBranch()
    .findLast(entry => entry.type === 'usage' && entry.kind === 'cache_warm')
  return last ? Date.parse(last.timestamp) : 0
}

// Mirrors Pi's `convertToLlmWithBlockImages` so `images.blockImages` does not
// cause a cache mismatch or leak image blocks into the judge request.
function applyBlockImages(messages: Message[], blockImages: boolean): Message[] {
  if (!blockImages) return messages
  return messages.map(msg => {
    if (
      (msg.role === 'user' || msg.role === 'toolResult') &&
      Array.isArray(msg.content) &&
      msg.content.some(block => block.type === 'image')
    ) {
      const content = msg.content
        .map(block =>
          block.type === 'image'
            ? ({ type: 'text', text: 'Image reading is disabled.' } as const)
            : block,
        )
        .filter(
          (block, i, arr) =>
            !(
              block.type === 'text' &&
              block.text === 'Image reading is disabled.' &&
              i > 0 &&
              arr[i - 1].type === 'text' &&
              (arr[i - 1] as { text: string }).text === 'Image reading is disabled.'
            ),
        )
      return { ...msg, content } as Message
    }
    return msg
  })
}

// Resolves the physical model that answered the last turn when `ctx.model` is
// a virtual/router model (`api === 'pi-virtual'`), so the judge hits the same
// provider cache and prices without reverting manual `/model` switches.
function resolvePhysicalModel(
  ctx: ExtensionContext,
  last?: AssistantMessage,
): Model<Api> | undefined {
  const active = ctx.model
  if (!active) return undefined
  if (
    active.api === 'pi-virtual' &&
    last &&
    (last.provider !== active.provider || last.model !== active.id)
  ) {
    const routed = ctx.modelRegistry.find(last.provider, last.model)
    if (routed) return routed
  }
  return active
}

export function createSparkjoyExtension(
  options: SparkjoyPiOptions = {},
): ExtensionFactory {
  const dataDir = options.dataDir ?? defaultDataDir()
  const now = options.now ?? (() => Date.now())
  const setTimer = options.setTimer ?? ((fn, ms) => setTimeout(fn, ms))
  const clearTimer = options.clearTimer ?? (id => clearTimeout(id))

  return function sparkjoy(pi: ExtensionAPI) {
    const overrides: Partial<Settings> = { ...options.settings }
    const watch: Watch = { changes: 0, compactingSelf: false }

    const currentSettings = (): Settings =>
      settingsOf({ ...readSettingsFile(dataDir), ...overrides })

    const isActive = (ctx: ExtensionContext) =>
      currentSettings().mode !== 'off' && (ctx.hasUI || !!options.allowHeadless)

    const clearIdle = () => {
      if (watch.idleTimer !== undefined) {
        clearTimer(watch.idleTimer)
        watch.idleTimer = undefined
      }
    }

    const bump = () => {
      watch.changes++
      clearIdle()
    }

    const emit = (
      sessionId: string,
      sessionFile: string | null,
      text: string,
      isCurrent: boolean,
      record: SparkjoyPiVerdict & Record<string, unknown>,
    ) => {
      if (isCurrent) {
        try {
          pi.appendEntry(ENTRY_TYPE, { text })
        } catch {
          // Session runner was invalidated via `dispose()` without `session_shutdown`.
        }
      }
      appendLog(dataDir, sessionId, now(), {
        transcript: sessionFile,
        harness: 'pi',
        ...record,
      })
      options.onEvent?.({ ...record, line: text })
    }

    const streamBaseOptions = (): SimpleStreamOptions => {
      const piSettings = pi.getSettings()
      return {
        ...(piSettings.thinkingBudgets
          ? { thinkingBudgets: piSettings.thinkingBudgets }
          : {}),
        ...(piSettings.transport ? { transport: piSettings.transport } : {}),
      }
    }

    // The figures for `physicalModel`, priced at turn end `at` where there is
    // one, its window, and where the session compacts at the end of its context
    // window (`compactsAt`, absent where its automatic compaction is off or the
    // model reports no window). `modelOverrides` is keyed by `ctxModel`, as
    // Pi's `SettingsManager.getCompactionSettings(this.model)` resolves it.
    const resolveFor = (
      ctxModel: Model<Api> | undefined,
      physicalModel: Model<Api> | undefined,
      at?: TurnEnd,
    ) => {
      const compaction = pi.getSettings().compaction
      const key = ctxModel ? `${ctxModel.provider}/${ctxModel.id}` : undefined
      const override = key ? compaction?.modelOverrides?.[key] : undefined
      const keepRecent =
        override?.keepRecentTokens ??
        compaction?.keepRecentTokens ??
        DEFAULT_COMPACTION_SETTINGS.keepRecentTokens
      const reserve =
        override?.reserveTokens ??
        compaction?.reserveTokens ??
        DEFAULT_COMPACTION_SETTINGS.reserveTokens
      const isAuto = compaction?.enabled ?? DEFAULT_COMPACTION_SETTINGS.enabled
      const defaults: Figures | undefined = physicalModel
        ? modelFigures(physicalModel, keepRecent, at)
        : undefined
      const window = effectiveWindow(physicalModel)
      const hasWindow = physicalModel !== undefined && physicalModel.contextWindow > 0
      return {
        ...resolveFigures(readSavedFigures(dataDir), defaults, window),
        window,
        compactsAt:
          isAuto && hasWindow && window > reserve ? window - reserve : undefined,
      }
    }

    pi.registerEntryRenderer<{ text?: string }>(ENTRY_TYPE, (entry, _opts, theme) => {
      const text = entry.data?.text
      if (!text) return undefined
      return new Text(theme.fg('dim', `sparkjoy: ${text}`), 1, 0)
    })

    pi.on('session_start', () => {
      bump()
    })

    pi.on('agent_start', () => {
      bump()
    })

    pi.on('session_before_compact', () => {
      // Ignore the event emitted by our own `ctx.compact()` call so compaction
      // failures still report and allow the idle timer to retry.
      if (!watch.compactingSelf) bump()
    })

    const sessionWindow = (ctx: ExtensionContext) => {
      if (!ctx.model) return {}
      const { window, compactsAt } = resolveFor(
        ctx.model,
        resolvePhysicalModel(ctx, lastResponse(ctx)),
      )
      return {
        window,
        ...(compactsAt !== undefined ? { compacts_at: compactsAt } : {}),
      }
    }

    pi.on('session_compact', (event, ctx) => {
      const isSelf = watch.compactingSelf
      bump()
      // Sparkjoy's own compactions are already logged as compaction start/end
      // spans; log other compactions so `/sparkjoy report` knows whether Pi
      // compacted automatically (`threshold`/`overflow`) or via `/compact`.
      if (!isSelf) {
        const sessionId = ctx?.sessionManager?.getSessionId()
        if (sessionId) {
          appendLog(dataDir, sessionId, now(), {
            event: 'session.compact',
            harness: 'pi',
            entry_id: event.compactionEntry.id,
            reason: event.reason,
            from_extension: event.fromExtension,
            ...sessionWindow(ctx),
          })
        }
      }
    })

    pi.on('session_before_tree', () => {
      bump()
    })

    pi.on('session_tree', () => {
      bump()
    })

    pi.on('model_select', () => {
      bump()
    })

    pi.on('thinking_level_select', () => {
      bump()
    })

    pi.on('session_shutdown', (_event, ctx) => {
      bump()
      const sessionId = ctx?.sessionManager?.getSessionId()
      if (sessionId) {
        appendLog(dataDir, sessionId, now(), {
          event: 'session.end',
          harness: 'pi',
          ...sessionWindow(ctx),
        })
      }
    })

    const askJudge = async (
      ctx: ExtensionContext,
      model: Model<Api>,
      stands: () => boolean,
      ask: Ask,
      prompt: string,
      turnUsage: Usage | undefined,
      thinkingLevel: ModelThinkingLevel | 'off' | undefined,
      settings: Settings,
    ): Promise<boolean> => {
      const sessionId = ctx.sessionManager.getSessionId()
      const sessionFile = ctx.sessionManager.getSessionFile() ?? null
      const projection = ctx.sessionManager.buildSessionProjection()
      const blockImages = pi.getSettings().images?.blockImages ?? false
      const messages = [
        ...applyBlockImages(convertToLlm(projection.messages), blockImages),
        { role: 'user' as const, content: prompt, timestamp: now() },
      ]
      const baseOpts = streamBaseOptions()

      let answer: AssistantMessage
      try {
        // Use `streamSimple` (not `complete`) so provider-neutral options like
        // `reasoning` and `thinkingBudgets` are mapped identically to Pi's main
        // agent loop and hit the warm prompt cache when thinking is enabled.
        answer = await ctx.modelRegistry
          .streamSimple(
            model,
            { messages },
            judgeStreamOptions(model, baseOpts, sessionId, thinkingLevel),
          )
          .result()
      } catch (error) {
        const reason = error instanceof Error ? error.message : String(error)
        emit(sessionId, sessionFile, `Failed: ${reason}`, stands(), {
          event: 'verdict',
          kind: 'Failed',
          reason,
          tokens: ask.tokens,
          idle_minutes: ask.idleMinutes,
          compacts_at: ask.compactsAt,
          window: ask.window,
          beta_threshold: ask.betaThreshold,
        })
        return false
      }

      const usage = answer.usage
      const missed = missedCache(turnUsage, usage, ask.tokens, model, baseOpts)
      const isAnswered =
        answer.stopReason !== 'error' && answer.stopReason !== 'aborted'
      const text = isAnswered ? extractText(answer) : ''
      const outcome = classifyVerdict(
        settings.mode,
        isAnswered,
        text,
        answer.errorMessage || answer.stopReason,
      )

      if (usage.totalTokens > 0 || usage.input > 0 || usage.cacheRead > 0) {
        try {
          // Optional chain preserves runtime compatibility with Pi < 1.8.0 (`peerDependencies: "*"`).
          pi.appendUsage?.({
            kind: 'sparkjoy',
            provider: answer.provider,
            model: answer.responseModel ?? answer.model,
            usage,
          })
        } catch {
          // Session runner was invalidated via `dispose()` without `session_shutdown`.
        }
      }

      const recordVerdict = (kind: string, reason: string) => {
        const line = verdictLine(kind, ask, missed, reason, outcome.verdict)
        emit(sessionId, sessionFile, line, stands(), {
          event: 'verdict',
          kind,
          reason,
          tokens: ask.tokens,
          idle_minutes: ask.idleMinutes,
          compacts_at: ask.compactsAt,
          window: ask.window,
          figures: ask.figures,
          beta_threshold: ask.betaThreshold,
          compact_bias: settings.compact_bias,
          usage,
          missed: missed !== '',
          answer: outcome.verdict,
          model: answer.model,
        })
      }

      if (!stands()) {
        recordVerdict('Dropped the verdict', 'the conversation moved on')
        return false
      }

      recordVerdict(outcome.kind, outcome.reason)
      if (!outcome.shouldCompact) return false

      appendLog(dataDir, sessionId, now(), {
        event: 'compaction',
        phase: 'start',
        tokens: ask.tokens,
        harness: 'pi',
      })
      options.onEvent?.({
        event: 'compaction',
        phase: 'start',
        tokens: ask.tokens,
      })

      let succeeded = false
      watch.compactingSelf = true
      try {
        await new Promise<void>(resolve => {
          ctx.compact({
            onComplete: () => {
              succeeded = true
              appendLog(dataDir, sessionId, now(), {
                event: 'compaction',
                phase: 'end',
                harness: 'pi',
              })
              options.onEvent?.({ event: 'compaction', phase: 'end' })
              resolve()
            },
            onError: error => {
              const msg = error.message || String(error)
              emit(
                sessionId,
                sessionFile,
                `Didn't compact at ${ask.at} · ${msg}`,
                stands(),
                {
                  event: 'compaction',
                  phase: 'end',
                  error: msg,
                },
              )
              resolve()
            },
          })
        })
      } catch {
        // Ignore if `ctx.compact` threw because the session was disposed mid-flight.
      } finally {
        watch.compactingSelf = false
      }
      return succeeded
    }

    const isUnchanged = (
      ctx: ExtensionContext,
      changes: number,
      contentEntryId: string | undefined,
    ) => {
      if (watch.changes !== changes) return false
      try {
        return (
          isActive(ctx) && ctx.isIdle() && latestContentEntryId(ctx) === contentEntryId
        )
      } catch {
        return false
      }
    }

    const runIdle = async (
      ctx: ExtensionContext,
      ctxModel: Model<Api>,
      model: Model<Api>,
      changes: number,
      tokens: number,
      since: number,
      wait: number,
      minutes: number,
      at: TurnEnd,
      contentEntryId: string | undefined,
      thinkingLevel: ModelThinkingLevel | 'off' | undefined,
    ) => {
      watch.idleTimer = undefined
      const isUntouched = () => isUnchanged(ctx, changes, contentEntryId)
      if (!isUntouched()) return
      // The cache lapses soon after `wait` from its last use: the turn end, or
      // Pi's last refresh.
      if (now() > Math.max(since, refreshedAt(ctx)) + wait + LATE_MS) return
      const settings = currentSettings()
      // The figures as they stand now, priced at the turn end, as where the
      // idle question starts took them.
      const { figures, compactsAt, window } = resolveFor(ctxModel, model, at)
      // No later compaction comes past where the session compacts on its own,
      // as where the idle question starts (`idleStart`) takes it.
      const until = compactsAt ?? window
      const { threshold, skipped } = idleDue(
        tokens,
        figures,
        settings.compact_bias,
        until,
      )
      if (skipped !== undefined) return
      const ask: Ask = {
        at: askedAt(tokens, minutes),
        tokens,
        compactsAt,
        window,
        idleMinutes: minutes,
        figures,
        betaThreshold: threshold,
      }
      const prompt = question(
        tokens,
        minutes,
        figures,
        settings.instructions,
        settings.compact_bias,
        'Pi',
        until,
        ask.betaThreshold,
      )
      await askJudge(
        ctx,
        model,
        isUntouched,
        ask,
        prompt,
        at.usage,
        thinkingLevel,
        settings,
      )
    }

    const afterTurn = async (
      ctx: ExtensionContext,
      changes: number,
      last: AssistantMessage,
      contentEntryId: string | undefined,
    ) => {
      const isCurrent = () => isUnchanged(ctx, changes, contentEntryId)
      if (!isCurrent()) return
      const ctxModel = ctx.model
      const model = resolvePhysicalModel(ctx, last)
      if (!ctxModel || !model || !isCurrent()) return

      const settings = currentSettings()
      const usage = last.usage
      const tokens = ctx.getContextUsage()?.tokens ?? contextTokensOf(usage)
      if (tokens == null || tokens <= 0) return

      const thinkingLevel = last.thinkingLevel ?? ctx.thinkingLevel
      const { figures, window, compactsAt } = resolveFor(ctxModel, model, {
        tokens,
        usage,
      })
      const plan = idlePlan(
        last.timestamp,
        usage,
        model,
        streamBaseOptions(),
        thinkingLevel,
        // Pi doesn't keep a routed request's cache warm.
        (pi.getSettings().cacheWarming ?? 'idle') === 'idle' &&
          model.provider === ctxModel.provider &&
          model.id === ctxModel.id,
      )
      let compacted = false

      // Pi logs no turn end it asks nothing of.
      const { threshold, skipped } = turnEnd(
        tokens,
        figures,
        settings.compact_bias,
        window,
      )
      if (skipped === undefined) {
        const ask: Ask = {
          at: askedAt(tokens),
          tokens,
          compactsAt,
          window,
          figures,
          betaThreshold: threshold,
        }
        const prompt = question(
          tokens,
          undefined,
          figures,
          settings.instructions,
          settings.compact_bias,
          'Pi',
          window,
          threshold,
        )
        compacted = await askJudge(
          ctx,
          model,
          isCurrent,
          ask,
          prompt,
          usage,
          thinkingLevel,
          settings,
        )
      }

      if (
        !compacted &&
        isCurrent() &&
        plan !== undefined &&
        tokens >=
          (idleStart(figures, settings.compact_bias, compactsAt ?? window) ?? Infinity)
      ) {
        const since = now()
        const delay = idleAt(plan, since).due - since
        const minutes = Math.max(1, Math.round(delay / 60_000))
        clearIdle()
        const timer = setTimer(
          () =>
            runIdle(
              ctx,
              ctxModel,
              model,
              changes,
              tokens,
              since,
              plan.wait,
              minutes,
              { tokens, usage },
              contentEntryId,
              thinkingLevel,
            ),
          delay,
        )
        ;(timer as { unref?: () => void })?.unref?.()
        watch.idleTimer = timer
      }
    }

    pi.on('agent_settled', (event, ctx) => {
      if (!isActive(ctx) || event.aborted || !ctx.model) return
      const last = lastAssistantMessage(ctx)
      if (
        !last ||
        last.stopReason === 'error' ||
        last.stopReason === 'aborted' ||
        last.stopReason === 'toolUse' ||
        last.stopReason === 'length'
      ) {
        return
      }
      const changes = watch.changes
      const contentEntryId = latestContentEntryId(ctx)
      // Run outside the settled notification dispatch so the turn finishes immediately.
      setTimer(() => afterTurn(ctx, changes, last, contentEntryId), 0)
    })

    // Where sparkjoy first asks at a turn end, priced as a turn end with the
    // last turn's mix of cache writes would be, and in an idle session, priced
    // as the last turn end was, which set the idle question's timer.
    const formatStatus = (ctx: ExtensionContext) => {
      const settings = currentSettings()
      const last = lastAssistantMessage(ctx)
      const ctxModel = ctx.model
      const model = resolvePhysicalModel(ctx, lastResponse(ctx))
      const { window, compactsAt } = resolveFor(ctxModel, model)
      const priced = (tokens: number | undefined) =>
        resolveFor(
          ctxModel,
          model,
          tokens === undefined ? undefined : { tokens, usage: last?.usage },
        ).figures
      const end = compactsAt ?? window
      const asksFrom = firstAsked(priced, settings.compact_bias, window, end)
      const tokens = ctx.getContextUsage()?.tokens ?? contextTokensOf(last?.usage)
      return [
        ...formatStatusLines(
          settings,
          {
            asksFrom,
            idleFrom: idleStart(
              priced(tokens ?? undefined),
              settings.compact_bias,
              end,
            ),
          },
          [],
          true,
        ),
        '/sparkjoy on | classify | off | compact_bias <n> | instructions <text|clear> | report',
      ].join('\n')
    }

    const resolveSessionsDir = (ctx: ExtensionContext) => {
      const defaultRoot = join(getAgentDir(), 'sessions')
      const sessionDir = ctx.sessionManager.getSessionDir()
      if (sessionDir) {
        const rel = relative(defaultRoot, sessionDir)
        if (rel.startsWith('..') || isAbsolute(rel)) return sessionDir
      }
      return defaultRoot
    }

    const SUBCOMMANDS = [
      { value: 'on', label: 'on', description: 'Check and compact when worthwhile' },
      {
        value: 'classify',
        label: 'classify',
        description: 'Check and show verdicts without compacting',
      },
      { value: 'off', label: 'off', description: 'Stop running checks' },
      {
        value: 'compact_bias',
        label: 'compact_bias',
        description: 'Set bias toward compacting (number)',
      },
      {
        value: 'instructions',
        label: 'instructions',
        description: 'Set or clear custom check instructions',
      },
      {
        value: 'report',
        label: 'report',
        description: 'Open a page of what sparkjoy did, and tune it to your sessions',
      },
    ]

    pi.registerCommand('sparkjoy', {
      description: "Show or change sparkjoy's compaction settings, or build a report",
      getArgumentCompletions: prefix => {
        const trimmed = prefix.trimStart()
        if (trimmed.includes(' ')) return null
        return SUBCOMMANDS.filter(item => item.value.startsWith(trimmed))
      },
      handler: async (args, ctx) => {
        const trimmed = args.trim()
        const [word = '', ...rest] = trimmed.split(/\s+/)
        const value = rest.join(' ').trim()
        const notify = (msg: string, level: 'info' | 'warning' | 'error' = 'info') => {
          if (ctx.hasUI) ctx.ui.notify(msg, level)
        }

        if (trimmed === '') {
          notify(formatStatus(ctx))
          return
        }
        if (word === 'on' || word === 'classify' || word === 'off') {
          delete overrides.mode
          const updated = updateSettingsFile(dataDir, { mode: word as Mode })
          // Cancel a pending idle question and drop any verdict still in
          // flight, so the new mode governs the next ask.
          bump()
          notify(MODES[updated.mode].set)
          return
        }
        if (word === 'compact_bias') {
          const parsed = Number(value)
          if (value === '' || !Number.isFinite(parsed)) {
            notify('Usage: /sparkjoy compact_bias <number>')
            return
          }
          delete overrides.compact_bias
          const updated = updateSettingsFile(dataDir, { compact_bias: parsed })
          notify(`Set compact_bias to ${updated.compact_bias}.`)
          return
        }
        if (word === 'instructions') {
          delete overrides.instructions
          const updated = updateSettingsFile(dataDir, {
            instructions: value === 'clear' ? '' : value,
          })
          notify(
            updated.instructions
              ? `Set instructions: "${updated.instructions}"`
              : 'Cleared custom instructions.',
          )
          return
        }
        if (word === 'report') {
          if (ctx.hasUI)
            ctx.ui.setStatus?.('sparkjoy-report', 'Building sparkjoy report…')
          try {
            const { summary, htmlPath } = await generateReport({
              harness: 'pi',
              sourceDir: resolveSessionsDir(ctx),
              dataDir,
              figures: true,
              extraArgs: rest,
              signal: ctx.signal,
            })
            notify([summary, htmlPath].filter(Boolean).join('\n'))
          } catch (error) {
            const msg = error instanceof Error ? error.message : String(error)
            notify(msg, 'error')
          } finally {
            if (ctx.hasUI) ctx.ui.setStatus?.('sparkjoy-report', undefined)
          }
          return
        }
        notify(
          `/sparkjoy takes on, classify, off, compact_bias, instructions, or report, not "${word}".`,
        )
      },
    })
  }
}

export default createSparkjoyExtension()
