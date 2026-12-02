// Harness-independent decision logic for sparkjoy: the cost model figures,
// turn-end and idle prompts, payback math, verdict parsing, cache-miss check,
// and status formatting shared by the Claude Code, Pi, and Pi Durable adapters.

// The floors sparkjoy asks from and the figures the question's sums use, as my
// sessions of 7-15 Nov 2026 measured them (docs/cost-model.md); FLOOR's
// comment gives what my sessions of 18-22 Nov 2026 say of the floors.
// `/sparkjoy report` fits the same figures to the user's own sessions and
// saves them (`FIGURES`), and sparkjoy uses those instead (`fitted`), falling
// back to these figure by figure. A floor the user set in their settings wins
// over both. The costs follow that page's model and its table of
// symbols ("Costs"), which are those of `terms()` in
// model/fit.py, and each key is the name model/report.py saves its figure
// under: a figure whose meaning changes takes a new name, so a file an older
// report saved falls back for it.
export const AUTHOR = {
  // The judge is asked at a turn end only from FLOOR context tokens, and in
  // an idle session from IDLE_FLOOR. In docs/cost-model.md's replay of my
  // sessions of 18-22 Nov 2026 ("Floors"), the pair that costs least counting cost alone is
  // 250k and 150k; this one saves as much at the model's base case for β,
  // 1.1 points short of the most efficient pair. The pair is fitted by cost
  // alone, since the question decides above it. The report finds the pair
  // that minimizes the cost of the user's sessions (`floors` in
  // model/fit.py). Compacting just before the cache lapses pays from about
  // 159k on a one-hour cache and 171k on a five-minute one, counting only the
  // next request, whose cache write it
  // shrinks. Claude Code's own idle compaction acts only from 200k, only on a
  // one-hour cache, and only in a session someone is attending (a terminal, VS
  // Code, the desktop app), so a five-minute cache or a background session
  // (`claude --bg`, agent view) is left to this.
  FLOOR: 250_000,
  IDLE_FLOOR: 175_000,
  // What a token costs, in cached reads: on Opus and Sonnet 5.5 a read is
  // 0.05x the input price, a one-hour cache write 2x (w) and an output token
  // 5x (o). The report prices the model most of the user's requests used, at
  // the cache lifetime most of their sessions did.
  WRITE: 40,
  OUTPUT: 100,
  // The output tokens of the compaction request (N): an analysis, which
  // Claude Code drops, then the summary. Transcripts log the summary but not
  // the request that wrote it, which outputs about 0.54 tokens for each of
  // the summary's characters (SUMMARY_TOKENS in model/fit.py). In my sessions
  // of 18-22 Nov 2026 the summary is a median 11.9k characters, which makes
  // about 6.4k.
  SUMMARY: 6_400,
  // The context after a compaction (K): the first request after it, plus the
  // files the next few requests read again. Across 141 compactions in my
  // sessions (7-16 Nov 2026) the first request carried a median 122k
  // tokens (quartiles 111k-128k): the opening prompt (system prompt, tools,
  // instructions; 85k), the summary, and the recent messages and files
  // re-attached (34k). The next few requests read about 20k more again than
  // after another turn end. Every later request reads K, and the requests
  // after the compaction make a cache write of all of it but P.
  //
  // Most of K beyond P is the user's own instructions and skills, so K varies
  // more between users than across these sessions, and the report fits it.
  // Published sizes of the first request after a compaction:
  // - 37k with little memory and few skills, on a 200k window
  //   (https://github.com/anthropics/claude-code/issues/87602);
  // - 99k with five skills attached again in full, on 200k
  //   (https://github.com/anthropics/claude-code/issues/82851);
  // - about 320k with a 248 KB rules directory, on 1M
  //   (https://github.com/anthropics/claude-code/issues/85489).
  // Of what Claude Code attaches again, only the skill listing scales with the
  // window, at 1% of it (https://code.claude.com/docs/en/skills), so a figure
  // from a 200k window carries over to 1M with about 8k more. Before Claude
  // Code 2.1.304 a compaction dropped the listing
  // (https://github.com/anthropics/claude-code/issues/82017), and my first
  // request after one carried a median 92k.
  K: 142_000,
  // The system prompt and tools (P), which Claude Code keeps in a cache
  // shared across sessions, so no request after a compaction makes a cache
  // write of them.
  P: 30_000,
  // What a token in the context costs a request, in cached reads (h): one
  // read, or a cache write where the request found the prompt cache expired
  // or invalidated and wrote its context again, blended over the requests. In
  // my sessions of 18-22 Nov 2026, 0.28% of the requests but the first after
  // a compaction found it lapsed, most of them within the hour it lives.
  READ: 1.11,
  // The tokens the context gains per request (g), leaving out the first few
  // requests after a compaction, whose extra reading K counts. The question at
  // a turn end divides the room left before the harness compacts on its own by
  // it.
  G: 1_627,
  // The median requests in a turn.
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

// The Claude Code mod acts only in a session whose model has a context window
// of at least this many tokens. The floors and figures in `AUTHOR` come from
// sessions with a 1M window, and on a 200k one Claude Code compacts before the
// context reaches FLOOR.
export const WINDOW = 1_000_000

// How long a session sits idle before it is asked, by the lifetime of the
// prompt cache its last turn wrote to: inside that lifetime, so the question
// reads the context from the cache, and its read keeps the cache alive for the
// summary after it. On a five-minute cache that leaves a minute of margin, the
// lateness LATE_MS allows. Of my turn ends followed by more than 4 minutes
// idle, 95% ran past 5, so the question seldom comes just before the user
// returns to a warm cache.
//
// The cache belongs to the account's organization, so once Claude Code signs
// in to another account the question finds it gone and pays to write the
// context to it again, as the user's next request would have. All 15 of my
// idle questions that missed it (21-27 Nov 2026) followed such a switch.
// Otherwise the API keeps it for the hour: of my requests 5 to 60 minutes
// after one they extended unchanged, on the same account, 11 of 2,392 found
// it gone (1-22 Nov 2026).
export const IDLE_MS = { '1h': 55 * 60_000, '5m': 4 * 60_000 } as const

// A wait that ends later than this after it was due slept with the machine,
// and the prompt cache lapsed meanwhile, so asking would pay to write the
// whole context to the cache again. Claude Code's own idle compaction gives up
// at the same point.
export const LATE_MS = 60_000

// The share of the turn's last request that the question didn't read from the
// prompt cache, past which it missed the cache. The fork sends that request
// again, which the request itself left cached, so a hit reads all of it and a
// miss only the system prompt and tools, and any share between separates them.
// The turn's reply and the question come after it, and are never cached.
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
  // Where the question said the session compacts on its own; absent where its
  // automatic compaction is off.
  compactsAt?: number
  idleMinutes?: number
  figures: Figures
}

// What a question's line makes of a miss of the prompt cache. After a turn
// that had just written to the cache (`bug`), the miss is a bug, and the line
// says so. In an idle session (`idle`) it needn't be: Claude Code may have
// signed in to another account meanwhile (IDLE_MS), or, as the wait runs from
// the turn's end, a last request that ran long may have used up the cache's
// margin. The mod can't tell which, since `$.session.identity` answers only a
// mod that managed settings enable. So the line points to `/sparkjoy report`,
// whose table of misses shows whether other sessions lost their cache at the
// same time, as a switch makes them do, and the README's FAQ lists the causes.
// The mod acts on an idle question's verdict even when the question missed.
// The miss wrote the context to the cache again, so waiting another lifetime
// and asking again would keep the context for a user who returns within it.
// That would be a second path for a case that should stay rare, and the report
// and `/sparkjoy bug` are there to make it rarer. After a turn that wrote
// nothing (`plain`), there was nothing to read.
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

// The question gives the context's size and what a compaction would save,
// summed into one figure, the requests it takes to pay for itself, and says
// keeping only puts the compaction off, since the harness compacts on its own
// at `compactsAt`, and about how many requests from now (`own`); then what a
// summary drops, and which work needs that; then asks the model to weigh the
// two. Asked of an idle
// session, it says the prompt cache is about to lapse instead, so keeping
// costs the cache write that follows, and tells the model to compact even in
// the middle of a task. An idle line that said to compact unless the next turn
// continued work needing the detail kept at three of the six `-idle` cases
// in evals/README.md, in 8 of 18 runs. README.md shows both
// versions with the figures in `AUTHOR`, for a 500k context with no lean,
// Claude Code compacting on its own at 967k, and
// `$CUSTOM_INSTRUCTIONS` where the user's `instructions` add a paragraph of
// their own. They change nothing else, so the question keeps its figures and
// the format the hook parses whatever they say. The user's `lean` changes only
// what a compaction costs (`compaction`), and so the requests it takes to pay
// for itself; the idle question states no cost of a compaction.
//
// An earlier question stated every figure behind the sum, and the cost of each
// side in its own list. Asked as the fork asks it, at the eval cases in the
// middle of a task it compacted in all 12 runs. This one keeps there in 16 of
// 18, and its verdict follows its answer about the detail whatever it says of
// the context's size, until the harness's own compaction is a few requests
// away (evals/README.md, "Size"). So a long task whose next turns need the
// detail keeps it until the harness compacts on its own, and compacts at the
// turn end before that compaction rather than in the middle of a turn.
// The fork sends the turn's last request with the turn's reply after it, so
// the question needn't quote the reply. The answer gives what most likely
// comes next and whether that needs the transcript's detail before `compact`,
// though the hook reads only `compact` and `reason` (evals/README.md, "Fields
// the hook doesn't read").
export function question(
  tokens: number,
  compactsAt: number | undefined,
  idleMinutes?: number,
  figures: Figures = AUTHOR,
  instructions = '',
  lean = 0,
  harness = 'Claude Code',
) {
  const { K, P, TURN_MEDIAN, G } = figures
  const now = thousands(tokens)
  const isIdle = idleMinutes !== undefined
  const goal = isIdle
    ? 'Decide whether to compact this session now, before its prompt cache lapses.'
    : 'Decide whether to compact this session now.'
  const requests = payback(tokens, figures, lean)
  const situation = isIdle
    ? `Your turn ended ${idleMinutes} minutes ago, and nothing has happened since. The context holds ${now} tokens, and the prompt cache holding it lapses within a few minutes, so the next request will write all but ${thousands(P)} of it to the cache again, against about ${thousands(K - P)} after a compaction.`
    : `Your turn just ended, with ${now} tokens of context. A compaction would cut it to about ${thousands(K)}, and pays for itself once the session runs ${requests} more requests that need nothing it dropped (a turn runs a median of ${Math.round(TURN_MEDIAN)}). ${own(tokens, compactsAt, G, harness)}`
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

// How many later requests a compaction at `tokens` takes to pay for itself,
// at the user's `lean`: its cost over what each later request saves.
export function payback(tokens: number, figures: Figures, lean: number) {
  return Math.ceil(compaction(tokens, figures, lean) / saving(tokens, figures))
}

// What a compaction at `tokens` costs, in cached reads, F(x) = x + F0, counted
// at the share of it the user's `lean` sets (`leaned`): the compaction request
// reads the context and outputs the summary, then the requests after it make a
// cache write of K but P. A cache write costs WRITE - 1 more than the read it
// stands in for. The question at a turn end takes it from here (`payback`),
// and so does any later sum that prices a compaction, so the lean reaches
// each. The floors stay where they are, since they come from `AUTHOR` or the
// report's fit (`fitted`), and no sum here works them out.
export function compaction(
  tokens: number,
  { WRITE, OUTPUT, SUMMARY, K, P }: Figures,
  lean: number,
) {
  return (tokens + OUTPUT * SUMMARY + (WRITE - 1) * (K - P)) * leaned(lean)
}

// The share of its cost a compaction counts at under a lean: 2^-lean, so a
// lean of 1 counts it at half its cost and -1 at twice it.
export function leaned(lean: number) {
  return 2 ** -lean
}

// What each request after a compaction at `tokens` saves, in cached reads: it
// reads tokens - K less, at READ for each token held, which counts the cache
// writes after lapses.
export function saving(tokens: number, { READ, K }: Figures) {
  return READ * (tokens - K)
}

// The floors and figures sparkjoy uses, and where each floor comes from. A
// floor the user set wins over the one `/sparkjoy report` last saved, and each
// figure the report saved wins over `defaults`. A source whose value the
// question's sums can't use gives way to the next: a floor outside the window,
// a cache write no dearer than a read, a context after a compaction no larger
// than the cached system prompt and tools or at least the FLOOR the question
// is asked from at a turn end, a token held for less than one read or more
// than a cache write, a turn of under one request, or a request that adds
// nothing to the context. A floor at a turn end, the report's or the user's,
// must also lie above the context after a compaction, where a compaction can
// pay for itself.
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
  // FLOOR before K, and K before P, so each is held below the one before;
  // each source's FLOOR is held above its K.
  const floor = (v: number) => inWindow(v) && v > contextAfter(v)
  take('FLOOR', floor)
  take('FLOOR', floor, 'setting')
  take('IDLE_FLOOR', inWindow)
  take('IDLE_FLOOR', inWindow, 'setting')
  take('WRITE', v => v > 1)
  take('OUTPUT', v => v > 0)
  take('SUMMARY', v => v > 0)
  take('K', below(figures.FLOOR))
  take('P', v => v >= 0 && v < figures.K)
  take('READ', v => v >= 1 && v <= figures.WRITE)
  take('TURN_MEDIAN', v => v >= 1)
  take('G', v => v > 0)
  return { figures, from }
}

// That keeping only puts the compaction off, since the harness compacts on its
// own at `compactsAt`, about how many requests from now at G tokens a request;
// or, where its automatic compaction is off (`compactsAt` undefined), that the
// session stops once the context fills.
function own(
  tokens: number,
  compactsAt: number | undefined,
  G: number,
  harness: string,
) {
  if (compactsAt === undefined)
    return `${harness}'s automatic compaction is off, so once the context fills the window, the session stops until it is compacted.`
  // Past `compactsAt`, the harness compacts before the next request.
  const runway = Math.round((compactsAt - tokens) / G)
  const when = runway > 1 ? `about ${runway} requests from now` : 'at its next request'
  return `Keeping only puts the compaction off: ${harness} compacts on its own at ${thousands(compactsAt)}, ${when}, in the middle of a turn.`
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
  if (verdict?.compact && mode === 'on') {
    return {
      kind: 'Compacting',
      reason: verdict.reason,
      shouldCompact: true,
      isBug: false,
      verdict,
    }
  }
  if (verdict?.compact) {
    return {
      kind: 'Would compact',
      reason: verdict.reason,
      shouldCompact: false,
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
  sessionLines: string[] = [],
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
    ...sessionLines,
    instructions
      ? `Its question carries your instructions: "${excerpt}"`
      : 'Its question carries no instructions of yours.',
  ]
}
