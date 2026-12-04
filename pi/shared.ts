// Shared Pi-ecosystem helpers built on `@earendil-works/pi-ai`, used by both
// the `pi-coding-agent` extension (`pi/extension.ts`) and the `pi-durable`
// extension (`pi/durable.ts`).

import {
  type Api,
  type AssistantMessage,
  calculateCost,
  getCacheWarmingDelayMs,
  getPromptCacheTtlMs,
  type Model,
  type ModelThinkingLevel,
  type SimpleStreamOptions,
  type Usage,
} from '@earendil-works/pi-ai'
import { calculateContextTokens } from '@earendil-works/pi-ai/utils/estimate'
import {
  AUTHOR,
  type CacheUsage,
  type Figures,
  IDLE_MS,
  WINDOW,
} from '../hooks/decision'

// Where sparkjoy asks an idle session from, as a share of the window: AUTHOR's
// 175k on a 1M window, scaled to smaller Pi models (e.g. 272k or 500k
// windows).
const IDLE_FLOOR_SHARE = AUTHOR.IDLE_FLOOR / WINDOW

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
  const window = effectiveWindow(model)
  const idleFloor =
    window >= WINDOW
      ? AUTHOR.IDLE_FLOOR
      : Math.max(1, Math.round(window * IDLE_FLOOR_SHARE))

  // Pi keeps a compact system prompt + `keepRecentTokens` verbatim after
  // compaction, with the summary. The question's threshold is 0 at any turn
  // end too close to that for a compaction to be worthwhile, so sparkjoy asks
  // nothing there (`turnEnd`).
  const k = Math.max(
    1,
    Math.min(AUTHOR.K, keepRecentTokens + systemTokens + AUTHOR.SUMMARY),
  )
  const p = Math.max(0, Math.min(systemTokens, Math.floor(k * 0.5)))

  const priced = at && prices(model, at)
  return {
    ...AUTHOR,
    ...priced,
    IDLE_FLOOR: idleFloor,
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
// cached reads, and a cached read in dollars (PRICE), at turn end `at`, as pi-ai's `calculateCost` prices a request
// holding its context, with the turn's mix of cache writes: at the model's
// price tier for that size, and a one-hour write at twice the input price. A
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
  if (usage) {
    const write = usage.cacheWrite
    const hour = usage.cacheWrite1h ?? 0
    if (write > 0) {
      if (hour > 0 && hour === write) return IDLE_MS['1h']
      if (hour === 0 && model.api === 'anthropic-messages') return IDLE_MS['5m']
      if (hour > 0 && hour < write) return undefined
    } else if (model.api === 'anthropic-messages' && usage.cacheRead === 0) {
      // Nothing was written to or read from Anthropic's prompt cache on this
      // turn, so there is no cache entry about to lapse.
      return undefined
    }
  }
  const ttlMs = getPromptCacheTtlMs(model, streamOptions)
  if (ttlMs === undefined || ttlMs < 60_000) return undefined
  return getCacheWarmingDelayMs(ttlMs)
}

// The context a turn's last request leaves, its reply included, as pi-ai
// counts it, or undefined where the request reported none.
export function contextTokensOf(usage: Usage | undefined): number | undefined {
  if (!usage) return undefined
  const total = calculateContextTokens(usage)
  return total > 0 ? total : undefined
}

export function cacheUsageOf(usage: Usage): CacheUsage {
  return {
    input: usage.input,
    cacheRead: usage.cacheRead,
    cacheWrite: usage.cacheWrite,
  }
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
// state is never overwritten by the judge request.
export function judgeStreamOptions(
  base: SimpleStreamOptions | undefined,
  sessionId: string | undefined,
  thinkingLevel: ModelThinkingLevel | 'off' | undefined,
  signal?: AbortSignal,
): SimpleStreamOptions {
  return {
    ...base,
    ...(sessionId !== undefined ? { sessionId } : {}),
    disableContinuation: true,
    ...(signal !== undefined ? { signal } : {}),
    ...(thinkingLevel && thinkingLevel !== 'off' ? { reasoning: thinkingLevel } : {}),
  }
}
