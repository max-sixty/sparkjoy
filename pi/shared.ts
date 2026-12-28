// Shared Pi-ecosystem helpers built on `@earendil-works/pi-ai`, used by both
// the `pi-coding-agent` extension (`pi/extension.ts`) and the `pi-durable`
// extension (`pi/durable.ts`).

import {
  type Api,
  type AssistantMessage,
  CACHE_WARMING_MAX_IDLE_AGE_MS,
  calculateCost,
  evaluateCacheWarming,
  getCacheWarmingDelayMs,
  getPromptCacheTtlMs,
  isCacheWarmingReplayable,
  type Model,
  type ModelThinkingLevel,
  type SimpleStreamOptions,
  type Usage,
} from '@earendil-works/pi-ai'
import {
  AUTHOR,
  type CacheUsage,
  type Figures,
  IDLE_MS,
  LATE_MS,
  missing,
  WINDOW,
} from '../hooks/decision.js'

// Effective context window for a Pi model, falling back to `WINDOW` when the
// catalog omits or zeroes `contextWindow`, since the figures, the question's
// threshold and the end of the window, where the session compacts, all depend
// on it.
export function effectiveWindow(model: Model<Api> | undefined): number {
  return model && model.contextWindow > 0 ? model.contextWindow : WINDOW
}

// Derives default cost-model figures for a Pi `Model` from its context window,
// its prices at the turn end the question is asked at (`prices`), and
// configured `keepRecentTokens`. Figures saved in sparkjoy's data folder
// override these through `resolveFigures()`.
export function modelFigures(
  model: Model<Api>,
  keepRecentTokens = 20_000,
  at?: TurnEnd,
  systemTokens = 4_000,
): Figures {
  // Pi keeps a compact system prompt + `keepRecentTokens` verbatim after
  // compaction, with the summary. The question's threshold is 0 at any turn
  // end too close to that for a compaction to be worthwhile, so sparkjoy asks
  // nothing there (`turnEnd`), and an idle session is asked only from where
  // compacting one can first be worthwhile (`idleStart`).
  const k = Math.max(
    1,
    Math.min(AUTHOR.K, keepRecentTokens + systemTokens + AUTHOR.SUMMARY),
  )
  const p = Math.max(0, Math.min(systemTokens, Math.floor(k * 0.5)))

  const priced = at && prices(model, at)
  return {
    ...AUTHOR,
    ...priced,
    K: k,
    P: p,
    READ: Math.min(AUTHOR.READ, priced?.WRITE ?? AUTHOR.WRITE),
  }
}

// A turn end to price: the context the question's threshold is stated at, and
// the usage of the turn's last request, whose cache writes give the mix of
// five-minute and one-hour writes.
export type TurnEnd = { tokens: number; usage?: Usage }

// What an uncached input token, a cache write and an output token cost in
// cached reads, and a cached read in dollars (PRICE), at turn end `at`, as
// pi-ai's `calculateCost` prices a request holding its context, with the
// turn's mix of cache writes: at the model's price tier for that size, and a
// one-hour write at twice the input price. A
// model that prices no cache read bills each request's whole context as input,
// so the input price stands in for a read; one that prices no cache write is
// charged its input price for one, as pi-ai's cache warming does. A model with
// no prices at all leaves the author's.
function prices(model: Model<Api>, { tokens, usage }: TurnEnd) {
  // A thousand of each kind but cached reads, which make up the rest of the
  // context, so `calculateCost` picks the tier for its size.
  const each = 1_000
  const cacheRead = Math.max(each, tokens - 2 * each)
  const writes = usage?.cacheWrite ?? 0
  const hours = writes > 0 ? (usage?.cacheWrite1h ?? 0) / writes : 0
  const cost = calculateCost(model, {
    input: each,
    output: each,
    cacheRead,
    cacheWrite: each,
    cacheWrite1h: hours * each,
    totalTokens: 0,
    cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 },
  })
  const read = cost.cacheRead > 0 ? cost.cacheRead / cacheRead : cost.input / each
  if (!(read > 0)) return undefined
  return {
    INPUT: cost.input / each / read,
    WRITE: (cost.cacheWrite > 0 ? cost.cacheWrite : cost.input) / each / read,
    OUTPUT: cost.output / each / read,
    PRICE: read,
  }
}

// How long to wait before asking an idle session to compact, just before its
// prompt cache lapses. Prefers Anthropic's explicit 1h/5m cache-write split
// when present, then falls back to `pi-ai`'s model prompt-cache TTL catalog.
export function idleWaitMs(
  usage: Usage | undefined,
  model: Model<Api>,
  streamOptions?: SimpleStreamOptions,
): number | undefined {
  if (streamOptions?.cacheRetention === 'none') return undefined
  if (usage) {
    const write = usage.cacheWrite
    const hour = usage.cacheWrite1h ?? 0
    if (write > 0) {
      if (hour > 0 && hour === write) return IDLE_MS['1h']
      if (hour === 0 && model.api === 'anthropic-messages') return IDLE_MS['5m']
      if (hour > 0 && hour < write) return undefined
    } else if (model.api === 'anthropic-messages') {
      // Nothing was written to or read from Anthropic's prompt cache on this
      // turn, so there is no cache entry about to lapse.
      if (usage.cacheRead === 0) return undefined
      const ttlMs = getPromptCacheTtlMs(model, streamOptions)
      return ttlMs !== undefined && ttlMs >= 3_600_000 ? IDLE_MS['1h'] : IDLE_MS['5m']
    }
  }
  const ttlMs = getPromptCacheTtlMs(model, streamOptions)
  if (ttlMs === undefined || ttlMs <= LATE_MS) return undefined
  const delay = getCacheWarmingDelayMs(ttlMs)
  if (delay === undefined) return undefined
  return Math.min(delay, ttlMs - LATE_MS)
}

// When to ask an idle session, which `idleAt` turns into a time: `wait` after
// its prompt cache was last used. Where the host keeps the cache warm that is
// its last refresh, at `warmUntil`, one coming every `refreshMs` until then.
export type IdlePlan = { wait: number; warmUntil?: number; refreshMs?: number }

// The plan for a session whose last request was sent at `sentAt`, or undefined
// where it has no prompt cache about to lapse (`idleWaitMs`).
//
// Pi and Pi Roam keep an idle session's cache warm unless a setting turns that
// off (`warms`): just before the cache lapses they send the last request again,
// for half an hour after it, where pi-ai's policy expects that to save enough.
// On a five-minute cache that is a refresh every four and a half minutes, the
// last at 27, so the session is asked at 31 minutes rather than 4, when the
// cache would live on whatever the answer. On a one-hour cache the first
// refresh would come past the half hour, so there is none.
export function idlePlan(
  sentAt: number,
  usage: Usage | undefined,
  model: Model<Api>,
  streamOptions: SimpleStreamOptions | undefined,
  thinkingLevel: ModelThinkingLevel | 'off' | undefined,
  warms: boolean,
): IdlePlan | undefined {
  const wait = idleWaitMs(usage, model, streamOptions)
  if (wait === undefined) return undefined
  const ttlMs = getPromptCacheTtlMs(model, streamOptions)
  const refreshMs = ttlMs === undefined ? undefined : getCacheWarmingDelayMs(ttlMs)
  if (
    !warms ||
    !usage ||
    refreshMs === undefined ||
    !isCacheWarmingReplayable(
      model,
      judgeStreamOptions(model, streamOptions, undefined, thinkingLevel),
    ) ||
    evaluateCacheWarming(model, promptTokens(usage), 'idle').action !== 'warm'
  ) {
    return { wait }
  }
  const refreshes = Math.floor(CACHE_WARMING_MAX_IDLE_AGE_MS / refreshMs)
  return { wait, warmUntil: sentAt + refreshes * refreshMs, refreshMs }
}

// When `plan` asks a session idle since `now`, and how many refreshes the host
// sends before then. Where warming ended early, as when the machine slept or a
// refresh failed, the cache has lapsed by the time the check is due, and asking
// would write the whole context to it again, so each adapter first makes sure
// that the refreshes came.
export function idleAt({ wait, warmUntil = 0, refreshMs = 1 }: IdlePlan, now: number) {
  return warmUntil > now
    ? { due: warmUntil + wait, refreshes: Math.ceil((warmUntil - now) / refreshMs) }
    : { due: now + wait, refreshes: 0 }
}

// The prompt a request sent, as the provider counted it.
export function promptTokens(usage: Usage): number {
  return usage.input + usage.cacheRead + usage.cacheWrite
}

// The context a turn's last request leaves, its reply included, as pi-ai
// counts it, or undefined where the request reported none. Inlined rather than
// imported from `@earendil-works/pi-ai/utils/estimate`, which Pi's extension
// loader does not alias or expose in `VIRTUAL_MODULES`.
export function contextTokensOf(usage: Usage | undefined): number | undefined {
  if (!usage) return undefined
  const total = usage.totalTokens || promptTokens(usage) + usage.output
  return total > 0 ? total : undefined
}

export function cacheUsageOf(usage: Usage): CacheUsage {
  return {
    input: usage.input,
    cacheRead: usage.cacheRead,
    cacheWrite: usage.cacheWrite,
  }
}

// Clause added to a verdict line when the judge missed a prompt cache that
// should have been warm, or "" when caching is disabled or unsupported for
// this model/turn.
export function missedCache(
  turnUsage: Usage | undefined,
  judgeUsage: Usage,
  tokens: number,
  model: Model<Api>,
  streamOptions?: SimpleStreamOptions,
): string {
  if (streamOptions?.cacheRetention === 'none') return ''
  if (!(model.cost.cacheRead > 0)) return ''
  if (
    model.api === 'anthropic-messages' &&
    turnUsage !== undefined &&
    turnUsage.cacheRead === 0 &&
    turnUsage.cacheWrite === 0
  ) {
    return ''
  }
  return missing(cacheUsageOf(judgeUsage), tokens)
}

export function extractText(message: AssistantMessage): string {
  return message.content
    .filter((block): block is { type: 'text'; text: string } => block.type === 'text')
    .map(block => block.text)
    .join('')
}

// Options for a cache-warm side query on the active conversation: preserves
// the session's `sessionId` (prompt_cache_key / thread routing) and cache
// retention while setting `disableContinuation: true` so server-side thread
// state is never overwritten by the judge request. For `openai-codex-responses`,
// forces SSE transport because `pi-ai` ignores `disableContinuation` on its
// cached WebSocket path and would overwrite the session's continuation state.
export function judgeStreamOptions(
  model: Model<Api>,
  base: SimpleStreamOptions | undefined,
  sessionId: string | undefined,
  thinkingLevel: ModelThinkingLevel | 'off' | undefined,
  signal?: AbortSignal,
): SimpleStreamOptions {
  return {
    ...base,
    ...(model.api === 'openai-codex-responses' ? { transport: 'sse' as const } : {}),
    ...(sessionId !== undefined ? { sessionId } : {}),
    disableContinuation: true,
    ...(signal !== undefined ? { signal } : {}),
    ...(thinkingLevel && thinkingLevel !== 'off' ? { reasoning: thinkingLevel } : {}),
  }
}
