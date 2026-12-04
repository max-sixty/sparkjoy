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
import { join } from 'node:path'
import type {
  Api,
  AssistantMessage,
  Message,
  Model,
  SimpleStreamOptions,
  Transport,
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
  type Miss,
  missing,
  type Mode,
  MODES,
  question,
  resolveFigures,
  type Settings,
  settingsOf,
  turnEnd,
  type Verdict,
  verdictLine,
} from '../hooks/decision'
import {
  cacheUsageOf,
  contextTokensOf,
  effectiveWindow,
  extractText,
  idleWaitMs,
  judgeStreamOptions,
  modelFigures,
  type TurnEnd,
} from './shared'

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
  // Where the session compacts at the end of its context window, and the β
  // below which the question said to compact; and the model's whole answer.
  compacts_at?: number
  beta_threshold?: number
  answer?: Verdict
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
  /** Timer override for deterministic timer tests. */
  setTimer?: (fn: () => void, ms: number) => ReturnType<typeof setTimeout>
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

function writeSettingsFile(dataDir: string, settings: Settings) {
  mkdirSync(dataDir, { recursive: true })
  const out: Record<string, unknown> = {
    mode: settings.mode,
    compact_bias: settings.compact_bias,
  }
  if (settings.instructions) out.instructions = settings.instructions
  writeFileSync(join(dataDir, 'settings.json'), `${JSON.stringify(out, null, 2)}\n`)
}

function readSavedFigures(dataDir: string): Record<string, unknown> | undefined {
  try {
    return JSON.parse(readFileSync(join(dataDir, 'figures.json'), 'utf8'))
  } catch {
    return undefined
  }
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

function lastAssistantMessage(ctx: ExtensionContext): AssistantMessage | undefined {
  const branch = ctx.sessionManager.getBranch()
  for (let i = branch.length - 1; i >= 0; i--) {
    const entry = branch[i]
    if (entry.type === 'message' && entry.message.role === 'assistant') {
      return entry.message
    }
  }
  return undefined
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
// a virtual/router model, so the judge hits the same provider cache and prices.
function resolvePhysicalModel(
  ctx: ExtensionContext,
  last?: AssistantMessage,
): Model<Api> | undefined {
  const active = ctx.model
  if (!active) return undefined
  if (last && (last.provider !== active.provider || last.model !== active.id)) {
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
    let settings: Settings = settingsOf({
      ...readSettingsFile(dataDir),
      ...options.settings,
    })
    const watch: Watch = { changes: 0, compactingSelf: false }

    const isActive = (ctx: ExtensionContext) =>
      settings.mode !== 'off' && (ctx.hasUI || !!options.allowHeadless)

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
      ctx: ExtensionContext,
      text: string,
      isCurrent: boolean,
      record: SparkjoyPiVerdict & Record<string, unknown>,
    ) => {
      if (isCurrent) {
        pi.appendEntry(ENTRY_TYPE, { text })
        if (ctx.hasUI) ctx.ui.notify(`sparkjoy: ${text}`, 'info')
      }
      appendLog(dataDir, ctx.sessionManager.getSessionId(), now(), {
        transcript: ctx.sessionManager.getSessionFile() ?? null,
        harness: 'pi',
        ...record,
      })
      options.onEvent?.({ ...record, line: text })
    }

    const streamBaseOptions = (): SimpleStreamOptions => {
      const piSettings = pi.getSettings()
      const transport: Transport | undefined =
        piSettings.transport === 'websocket-cached' ? 'websocket' : piSettings.transport
      return {
        ...(piSettings.thinkingBudgets
          ? { thinkingBudgets: piSettings.thinkingBudgets }
          : {}),
        ...(transport ? { transport } : {}),
      }
    }

    // The figures for `model`, priced at turn end `at` where there is one, its
    // window, and where the session compacts at the end of its context window
    // (`compactsAt`, absent where its automatic compaction is off), by its
    // compaction settings as Pi resolves them: the model's override, then the
    // general setting, then Pi's default.
    const resolveFor = (model: Model<Api> | undefined, at?: TurnEnd) => {
      const compaction = pi.getSettings().compaction
      const key = model ? `${model.provider}/${model.id}` : undefined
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
      const defaults: Figures | undefined = model
        ? modelFigures(model, keepRecent, at)
        : undefined
      const window = effectiveWindow(model)
      return {
        ...resolveFigures(readSavedFigures(dataDir), defaults, window),
        window,
        compactsAt: isAuto ? window - reserve : undefined,
      }
    }

    pi.registerEntryRenderer<{ text?: string }>(ENTRY_TYPE, (entry, _opts, theme) => {
      const text = entry.data?.text
      if (!text) return undefined
      return new Text(theme.fg('dim', `sparkjoy: ${text}`), 0, 0)
    })

    pi.on('session_start', () => {
      settings = settingsOf({ ...readSettingsFile(dataDir), ...options.settings })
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

    pi.on('session_compact', () => {
      bump()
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

    pi.on('session_shutdown', () => {
      bump()
    })

    const askJudge = async (
      ctx: ExtensionContext,
      model: Model<Api>,
      stands: () => boolean,
      ask: Ask,
      prompt: string,
      miss: Miss,
    ): Promise<boolean> => {
      const projection = ctx.sessionManager.buildSessionProjection()
      const blockImages = pi.getSettings().images?.blockImages ?? false
      const messages = [
        ...applyBlockImages(convertToLlm(projection.messages), blockImages),
        { role: 'user' as const, content: prompt, timestamp: now() },
      ]

      let answer: AssistantMessage
      try {
        // Use `streamSimple` (not `complete`) so provider-neutral options like
        // `reasoning` and `thinkingBudgets` are mapped identically to Pi's main
        // agent loop and hit the warm prompt cache when thinking is enabled.
        answer = await ctx.modelRegistry
          .streamSimple(
            model,
            { messages },
            judgeStreamOptions(
              streamBaseOptions(),
              ctx.sessionManager.getSessionId(),
              ctx.thinkingLevel,
            ),
          )
          .result()
      } catch (error) {
        const reason = error instanceof Error ? error.message : String(error)
        emit(ctx, `Failed: ${reason}`, stands(), {
          event: 'verdict',
          kind: 'Failed',
          reason,
          tokens: ask.tokens,
          idle_minutes: ask.idleMinutes,
          compacts_at: ask.compactsAt,
          beta_threshold: ask.betaThreshold,
        })
        return false
      }

      const usage = answer.usage
      const missed = missing(cacheUsageOf(usage), ask.tokens, miss, '')
      const isAnswered =
        answer.stopReason !== 'error' && answer.stopReason !== 'aborted'
      const text = isAnswered ? extractText(answer) : ''
      const outcome = classifyVerdict(
        settings.mode,
        isAnswered,
        text,
        answer.errorMessage || answer.stopReason,
      )

      const recordVerdict = (kind: string, reason: string) => {
        const line = verdictLine(kind, ask, missed, reason, outcome.verdict)
        emit(ctx, line, stands(), {
          event: 'verdict',
          kind,
          reason,
          tokens: ask.tokens,
          idle_minutes: ask.idleMinutes,
          compacts_at: ask.compactsAt,
          figures: ask.figures,
          beta_threshold: ask.betaThreshold,
          compact_bias: settings.compact_bias,
          usage,
          missed: missed !== '',
          answer: outcome.verdict,
        })
      }

      if (!stands()) {
        recordVerdict('Dropped the verdict', 'the conversation moved on')
        return false
      }

      recordVerdict(outcome.kind, outcome.reason)
      if (!outcome.shouldCompact) return false

      const sessionId = ctx.sessionManager.getSessionId()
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
              emit(ctx, `Didn't compact at ${ask.at}: ${msg}`, stands(), {
                event: 'compaction',
                phase: 'end',
                error: msg,
              })
              resolve()
            },
          })
        })
      } finally {
        watch.compactingSelf = false
      }
      return succeeded
    }

    const runIdle = async (
      ctx: ExtensionContext,
      model: Model<Api>,
      changes: number,
      tokens: number,
      due: number,
      minutes: number,
      at: TurnEnd,
    ) => {
      watch.idleTimer = undefined
      const isUntouched = () =>
        isActive(ctx) &&
        watch.changes === changes &&
        ctx.isIdle() &&
        ctx.getContextUsage()?.tokens === tokens
      if (now() > due + LATE_MS || !isUntouched()) return
      // The figures as they stand now, priced at the turn end, as where the
      // idle question starts took them.
      const { figures, compactsAt, window } = resolveFor(model, at)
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
      await askJudge(ctx, model, isUntouched, ask, prompt, 'idle')
    }

    const afterTurn = async (
      ctx: ExtensionContext,
      changes: number,
      last: AssistantMessage,
    ) => {
      const isCurrent = () => watch.changes === changes && ctx.isIdle()
      const model = resolvePhysicalModel(ctx, last)
      if (!model || !isCurrent()) return

      const usage = last.usage
      const tokens = ctx.getContextUsage()?.tokens ?? contextTokensOf(usage)
      if (tokens == null || tokens <= 0) return

      const { figures, window, compactsAt } = resolveFor(model, { tokens, usage })
      const wait = idleWaitMs(usage, model, streamBaseOptions())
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
        const miss: Miss = usage.cacheWrite > 0 ? 'bug' : 'plain'
        compacted = await askJudge(ctx, model, isCurrent, ask, prompt, miss)
      }

      if (
        !compacted &&
        isCurrent() &&
        wait !== undefined &&
        tokens >=
          (idleStart(figures, settings.compact_bias, compactsAt ?? window) ?? Infinity)
      ) {
        const due = now() + wait
        const minutes = Math.max(1, Math.round(wait / 60_000))
        clearIdle()
        watch.idleTimer = setTimer(
          () =>
            void runIdle(ctx, model, changes, tokens, due, minutes, { tokens, usage }),
          wait,
        )
      }
    }

    pi.on('agent_settled', (event, ctx) => {
      if (!isActive(ctx) || event.aborted || !ctx.model) return
      const last = lastAssistantMessage(ctx)
      if (
        !last ||
        last.stopReason === 'error' ||
        last.stopReason === 'aborted' ||
        last.stopReason === 'toolUse'
      ) {
        return
      }
      const changes = watch.changes
      // Run outside the settled notification dispatch so the turn finishes immediately.
      setTimer(() => void afterTurn(ctx, changes, last), 0)
    })

    // Where sparkjoy first asks at a turn end, priced as a turn end with the
    // last turn's mix of cache writes would be, and in an idle session, priced
    // as the last turn end was, which set the idle question's timer.
    const formatStatus = (ctx: ExtensionContext) => {
      const last = lastAssistantMessage(ctx)
      const model = resolvePhysicalModel(ctx, last)
      const { window, compactsAt } = resolveFor(model)
      const priced = (tokens: number | undefined) =>
        resolveFor(
          model,
          tokens === undefined ? undefined : { tokens, usage: last?.usage },
        ).figures
      const asksFrom = firstAsked(priced, settings.compact_bias, window)
      const tokens = ctx.getContextUsage()?.tokens ?? contextTokensOf(last?.usage)
      return [
        ...formatStatusLines(
          settings,
          {
            asksFrom,
            idleFrom: idleStart(
              priced(tokens ?? undefined),
              settings.compact_bias,
              compactsAt ?? window,
            ),
          },
          [],
          true,
        ),
        '/sparkjoy on | classify | off | compact_bias <n> | instructions <text|clear>',
      ].join('\n')
    }

    pi.registerCommand('sparkjoy', {
      description: "Show or change sparkjoy's compaction settings",
      handler: async (args, ctx) => {
        const trimmed = args.trim()
        const [word = '', ...rest] = trimmed.split(/\s+/)
        const value = rest.join(' ').trim()
        const notify = (msg: string) => {
          if (ctx.hasUI) ctx.ui.notify(msg, 'info')
        }

        if (trimmed === '') {
          notify(formatStatus(ctx))
          return
        }
        if (word === 'on' || word === 'classify' || word === 'off') {
          settings = { ...settings, mode: word as Mode }
          writeSettingsFile(dataDir, settings)
          // Cancel a pending idle question and drop any verdict still in
          // flight, so the new mode governs the next ask.
          bump()
          notify(MODES[settings.mode].set)
          return
        }
        if (word === 'compact_bias') {
          const parsed = Number(value)
          if (value === '' || !Number.isFinite(parsed)) {
            notify('Usage: /sparkjoy compact_bias <number>')
            return
          }
          // Held within the bounds `settingsOf` reads a bias with.
          const { compact_bias } = settingsOf({ compact_bias: parsed })
          settings = { ...settings, compact_bias }
          writeSettingsFile(dataDir, settings)
          notify(`Set compact_bias to ${compact_bias}.`)
          return
        }
        if (word === 'instructions') {
          settings = {
            ...settings,
            instructions: value === 'clear' ? '' : value,
          }
          writeSettingsFile(dataDir, settings)
          notify(
            settings.instructions
              ? `Set instructions: "${settings.instructions}"`
              : 'Cleared custom instructions.',
          )
          return
        }
        notify(
          `/sparkjoy takes on, classify, off, compact_bias, or instructions, not "${word}".`,
        )
      },
    })
  }
}

export default createSparkjoyExtension()
