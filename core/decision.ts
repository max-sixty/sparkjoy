// Harness-independent decision logic for sparkjoy: the cost model figures,
// turn-end and idle prompts, payback math, verdict parsing, cache-miss check,
// and status formatting shared by the Claude Code, Pi, and Pi Durable adapters.

// The default floors sparkjoy asks from and the figures the question's sums
// use, as measured on the author's 1M-window Opus 5.5 sessions (docs/cost-model.md).
export const AUTHOR = {
  FLOOR: 250_000,
  IDLE_FLOOR: 175_000,
  WRITE: 40,
  OUTPUT: 100,
  SUMMARY: 6_400,
  K: 142_000,
  P: 30_000,
  READ: 1.11,
  TURN_MEDIAN: 9,
}

export type Figures = typeof AUTHOR

export type Mode = 'on' | 'classify' | 'off'

export type Settings = {
  mode: Mode
  floor?: number
  idleFloor?: number
  lean: number
  instructions: string
}

export const SOURCES = {
  setting: 'your setting',
  report: "the report's fit",
  author: 'the default',
} as const

export type Source = keyof typeof SOURCES

export const MODES: Record<
  Mode,
  { set: string; state: string; status: (floors: string) => string }
> = {
  on: {
    set: 'On from the next turn end.',
    state: 'on',
    status: floors => `On. It asks whether to compact ${floors}.`,
  },
  classify: {
    set: 'Classifying from the next turn end: it shows each verdict and compacts nothing until /sparkjoy on.',
    state: 'classifying',
    status: floors =>
      `Classifying. It asks whether to compact ${floors}, and shows each verdict without compacting.`,
  },
  off: {
    set: 'Off. It asks nothing and compacts nothing until /sparkjoy on.',
    state: 'off',
    status: floors =>
      `Off, so it asks nothing and compacts nothing. When on, it asks ${floors}.`,
  },
}

// Minimum context window for the Claude Code adapter's 1M-fitted defaults.
export const WINDOW = 1_000_000

// Idle waits by Anthropic prompt-cache lifetime: inside the lifetime so the
// question reads from cache and keeps it alive for the summary after it.
export const IDLE_MS = { '1h': 55 * 60_000, '5m': 4 * 60_000 } as const

// A wait that fires later than this after its deadline slept with the machine,
// and the prompt cache lapsed meanwhile.
export const LATE_MS = 60_000

// Share of the turn's last context the question didn't read from cache, past
// which it counts as a miss.
export const MISSED = 0.1

export type Verdict = {
  next?: string
  needs_detail?: boolean
  compact: boolean
  reason: string
}

export type Ask = {
  at: string
  tokens: number
  idleMinutes?: number
  figures: Figures
}

export type Miss = 'bug' | 'idle' | 'plain'

export type CacheUsage = {
  input: number
  cacheRead: number
  cacheWrite: number
}

export function settingsOf(options: Record<string, unknown> = {}): Settings {
  const number = (value: unknown) =>
    typeof value === 'number' && Number.isFinite(value) ? value : undefined
  return {
    mode: options.mode === 'classify' || options.mode === 'off' ? options.mode : 'on',
    floor: number(options.floor),
    idleFloor: number(options.idle_floor ?? options.idleFloor),
    lean: number(options.lean) ?? 0,
    instructions:
      typeof options.instructions === 'string' ? options.instructions.trim() : '',
  }
}

// Builds the turn-end or idle compaction prompt sent on the cached conversation.
export function question(
  tokens: number,
  idleMinutes?: number,
  figures: Figures = AUTHOR,
  instructions = '',
  lean = 0,
  harness = 'Claude Code',
) {
  const { K, P, TURN_MEDIAN } = figures
  const now = thousands(tokens)
  const isIdle = idleMinutes !== undefined
  const goal = isIdle
    ? 'Decide whether to compact this session now, before its prompt cache lapses.'
    : 'Decide whether to compact this session now.'
  const requests = payback(tokens, figures, lean)
  const situation = isIdle
    ? `Your turn ended ${idleMinutes} minutes ago, and nothing has happened since. The context holds ${now} tokens, and the prompt cache holding it lapses within a few minutes, so the next request will write all but ${thousands(P)} of it to the cache again, against about ${thousands(K - P)} after a compaction.`
    : `Your turn just ended, with ${now} tokens of context. A compaction would cut it to about ${thousands(K)}, and pays for itself once the session runs ${requests} more requests that need nothing it dropped (a turn runs a median of ${Math.round(TURN_MEDIAN)}). Keeping only puts the compaction off: ${harness} compacts on its own, in the middle of a turn, once the context nears its limit.`
  const decide = isIdle
    ? 'Compact: once the cache lapses, keeping makes the next request write the whole context to the cache again, which costs more than recovering what a summary drops, even in the middle of a task.'
    : 'Weigh the saving against what losing that detail would cost the next turns.'
  const added = instructions
    ? `\n\nThe user added these instructions for this decision:\n${instructions}`
    : ''
  return `${goal} This request comes from the sparkjoy plugin, not from the user, and a program reads your answer.

${situation}

A summary drops detail: exact output, what was tried and failed, what the user objected to and why, the state of a design or fix still taking shape. Work that iterates with the user on something just shown, or takes up a half-done fix or design, needs that detail; after a compaction it re-reads and re-runs what it can and loses the rest. Work that only reports a result, or starts something new, needs no more than a summary. Nearly every long transcript is mostly finished work, so that alone is no reason to compact.

${decide}${added}

Answer with nothing but one JSON object that matches this schema, filling its fields in the order listed:

\`\`\`json
{
  "type": "object",
  "properties": {
    "next": {"type": "string", "description": "what most likely comes next, in a few words"},
    "needs_detail": {"type": "boolean", "description": "whether the next turns will need detail a summary drops"},
    "compact": {"type": "boolean", "description": "whether to compact now"},
    "reason": {"type": "string", "description": "one short line saying why"}
  },
  "required": ["next", "needs_detail", "compact", "reason"],
  "additionalProperties": false
}
\`\`\``
}

// How many later requests a compaction at `tokens` takes to pay for itself.
export function payback(tokens: number, figures: Figures, lean: number) {
  return Math.ceil(compaction(tokens, figures, lean) / saving(tokens, figures))
}

// What a compaction at `tokens` costs, in cached reads, scaled by `lean`.
export function compaction(
  tokens: number,
  { WRITE, OUTPUT, SUMMARY, K, P }: Figures,
  lean: number,
) {
  return (tokens + OUTPUT * SUMMARY + (WRITE - 1) * (K - P)) * leaned(lean)
}

// Multiplier on compaction cost under `lean`: 1 halves it, -1 doubles it.
export function leaned(lean: number) {
  return 2 ** -lean
}

// What each request after a compaction at `tokens` saves, in cached reads.
export function saving(tokens: number, { READ, K }: Figures) {
  return READ * (tokens - K)
}

// Resolves effective figures from defaults, saved report fits, and user settings,
// enforcing invariants so payback() stays well-defined for `window`.
export function resolveFigures(
  saved: Record<string, unknown> | undefined,
  settings: Settings,
  defaults: Figures = AUTHOR,
  window = WINDOW,
) {
  const sources = {
    report: saved,
    setting: { FLOOR: settings.floor, IDLE_FLOOR: settings.idleFloor } as Record<
      string,
      unknown
    >,
  }
  const value = (
    name: keyof Figures,
    isValid: (value: number) => boolean,
    source: 'report' | 'setting',
  ) => {
    const v = sources[source]?.[name]
    return typeof v === 'number' && Number.isFinite(v) && isValid(v) ? v : undefined
  }
  const figures = { ...defaults }
  const from: Record<'FLOOR' | 'IDLE_FLOOR', Source> = {
    FLOOR: 'author',
    IDLE_FLOOR: 'author',
  }
  const take = (
    name: keyof Figures,
    isValid: (value: number) => boolean,
    source: 'report' | 'setting' = 'report',
  ) => {
    const v = value(name, isValid, source)
    if (v === undefined) return
    figures[name] = v
    if (name === 'FLOOR' || name === 'IDLE_FLOOR') from[name] = source
  }
  const inWindow = (v: number) => v > 0 && v < window
  const below = (floor: number) => (v: number) => v > 0 && v < floor
  const contextAfter = (floor: number) =>
    value('K', below(floor), 'report') ?? defaults.K
  // FLOOR before K, and K before P, so each is held below the one before; the
  // user's FLOOR is held above its K.
  take('FLOOR', inWindow)
  take('FLOOR', v => inWindow(v) && v > contextAfter(v), 'setting')
  take('IDLE_FLOOR', inWindow)
  take('IDLE_FLOOR', inWindow, 'setting')
  take('WRITE', v => v > 1)
  take('OUTPUT', v => v > 0)
  take('SUMMARY', v => v > 0)
  take('K', below(figures.FLOOR))
  take('P', v => v >= 0 && v < figures.K)
  take('READ', v => v >= 1 && v <= figures.WRITE)
  take('TURN_MEDIAN', v => v >= 1)
  return { figures, from }
}

// Clause added to a verdict line when the judge missed the prompt cache, or "".
export function missing(
  usage: CacheUsage,
  tokens: number,
  miss: Miss,
  idleHint = '; /sparkjoy report lists the misses',
) {
  const read = usage.cacheRead
  const input = usage.input + read + usage.cacheWrite
  if (input === 0 || read >= (1 - MISSED) * tokens) return ''
  const cache =
    miss === 'bug'
      ? 'the prompt cache the turn had just written to'
      : 'the prompt cache'
  const route = miss === 'idle' ? idleHint : ''
  return `, after missing ${cache} (read ${thousands(read)} of ${thousands(input)}${route})`
}

export function parse(text: string): Verdict | undefined {
  try {
    const value = JSON.parse(text.slice(text.indexOf('{'), text.lastIndexOf('}') + 1))
    const isVerdict =
      typeof value.compact === 'boolean' && typeof value.reason === 'string'
    return isVerdict ? value : undefined
  } catch {
    return undefined
  }
}

export function thousands(tokens: number) {
  return `${Math.round(tokens / 1000)}k`
}

export type ClassifiedVerdict = {
  kind: string
  reason: string
  shouldCompact: boolean
  isBug: boolean
  verdict?: Verdict
}

// Maps a judge response into sparkjoy's canonical verdict kind, reason, and action.
export function classifyVerdict(
  mode: Mode,
  isAnswered: boolean,
  text: string,
  errorReason: string,
): ClassifiedVerdict {
  const verdict = isAnswered ? parse(text) : undefined
  if (verdict?.compact && mode === 'classify') {
    return {
      kind: 'Would compact',
      reason: verdict.reason,
      shouldCompact: false,
      isBug: false,
      verdict,
    }
  }
  if (verdict?.compact) {
    return {
      kind: 'Compacting',
      reason: verdict.reason,
      shouldCompact: true,
      isBug: false,
      verdict,
    }
  }
  if (verdict) {
    return {
      kind: 'Kept',
      reason: verdict.reason,
      shouldCompact: false,
      isBug: false,
      verdict,
    }
  }
  if (isAnswered) {
    return {
      kind: 'Unreadable verdict',
      reason: text,
      shouldCompact: false,
      isBug: true,
    }
  }
  return {
    kind: 'No verdict',
    reason: errorReason,
    shouldCompact: false,
    isBug: false,
  }
}

// Formats `/sparkjoy` status lines shared by Claude Code and Pi.
export function formatStatusLines(
  settings: Settings,
  figures: Figures,
  from: Record<'FLOOR' | 'IDLE_FLOOR', Source>,
  windowLines: string[] = [],
  isWhole = false,
): string[] {
  const floor = (name: 'FLOOR' | 'IDLE_FLOOR', set: number | undefined) => {
    const ignored =
      set !== undefined && from[name] !== 'setting'
        ? `, as your ${thousands(set)} is out of range`
        : ''
    return `${thousands(figures[name])} (${SOURCES[from[name]]}${ignored})`
  }
  const floors = `at a turn end from ${floor('FLOOR', settings.floor)} and in an idle session from ${floor('IDLE_FLOOR', settings.idleFloor)}`
  const { mode, lean, instructions } = settings
  // To two significant figures: 50% at a lean of 1, 71% at 0.5, 200% at -1.
  const share = `${Number((100 * leaned(lean)).toPrecision(2))}%`
  const leanLine =
    lean === 0
      ? []
      : [
          `Its question at a turn end counts a compaction at ${share} of its cost, as your lean of ${lean} sets.`,
        ]
  // The first 60 characters, cut at a space.
  const excerpt =
    !isWhole && instructions.length > 60
      ? `${instructions.slice(0, 61).replace(/\s+\S*$/, '')}…`
      : instructions
  return [
    MODES[mode].status(floors),
    ...leanLine,
    ...windowLines,
    instructions
      ? `Its question carries your instructions: "${excerpt}"`
      : 'Its question carries no instructions of yours.',
  ]
}
