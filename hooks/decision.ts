// Harness-independent decision logic for sparkjoy: the cost model figures,
// turn-end and idle prompts, the cost model's threshold at a turn end, verdict
// parsing, cache-miss check, and status formatting shared by the Claude Code,
// Pi, and Pi Durable adapters.

// The figures that set the question's threshold and where sparkjoy starts
// asking, as docs/cost-model.md fits them to my sessions of 18-22 Nov 2026
// ("Parameter values"). `/sparkjoy report` fits the same figures to the user's
// own sessions and saves them (`FIGURES`), and sparkjoy uses those instead
// (`fitted`), falling back to these figure by figure. The costs
// follow that page's model and its table of symbols ("Costs"), which are those
// of `terms()` in model/fit.py, and each key is the name model/report.py saves
// its figure under: a figure whose meaning changes takes a new name, so a file
// an older report saved falls back for it.
export const AUTHOR = {
  // What a token costs, in cached reads: on Opus and Sonnet 5.5 a read is
  // 0.05x the input price (i), a one-hour cache write 2x (w) and an output
  // token 5x (o). The report prices the model most of the user's requests
  // used, at the cache lifetime most of their sessions did. A cached read
  // costs PRICE dollars, $0.20 per million tokens on Opus 5.5, which only
  // `/sparkjoy` reads, to state costs in dollars.
  INPUT: 20,
  WRITE: 40,
  OUTPUT: 100,
  PRICE: 0.2e-6,
  // The output tokens of the compaction request (N): an analysis, which
  // Claude Code drops, then the summary. Transcripts log the summary but not
  // the request that wrote it, which outputs about 0.54 tokens for each of
  // the summary's characters (SUMMARY_TOKENS in model/fit.py). In my sessions
  // of 18-22 Nov 2026 the summary is a median 11.9k characters, which makes
  // about 6.4k.
  SUMMARY: 6_428,
  // The context after a compaction (K): the first request after it, plus the
  // files the next few requests read again. Across 478 compactions in my
  // sessions of 18-22 Nov 2026 the first request carried a median 128k
  // tokens, and the next few requests read 11k more again than after another
  // turn end. Every later request reads K, and the requests after the
  // compaction make a cache write of all of it but P.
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
  K: 138_730,
  // The system prompt and tools (P), which Claude Code keeps in a cache
  // shared across sessions, so no request after a compaction makes a cache
  // write of them: the median the first request after a compaction read from
  // the cache.
  P: 33_453,
  // What a token in the context costs a request, in cached reads (h): one
  // read, or a cache write where the request found the prompt cache expired
  // or invalidated and wrote its context again, blended over the requests. In
  // my sessions of 18-22 Nov 2026, 0.28% of the requests but the first after
  // a compaction found it lapsed, most of them within the hour it lives.
  READ: 1.1073,
  // The tokens the context gains per request (g), leaving out the first few
  // requests after a compaction, whose extra reading K counts.
  G: 1_627,
  // The tokens a request outputs, and those it reads uncached, a mean over
  // every request of my sessions of 18-22 Nov 2026 (`out` and `inp` in
  // model/fit.py's `measure`). With the prices they give what a request costs
  // beside the context it holds (`terms`).
  OUT: 713,
  IN: 2,
  // Of the turn ends from K after which a session sat idle long enough for the
  // idle question, the share where the next request came after the cache the
  // question renewed had lapsed, so that keeping the context cost a cache
  // write (LAPSED, ℓ in docs/cost-model.md, "Idle sessions"), and the share
  // where none came, so that a compaction would have gone unused (ENDED): 113
  // and 13 of 199 in my sessions of 18-22 Nov 2026 on the one-hour cache. On
  // the five-minute cache, 76% and 2%. In the others the next request came
  // while the cache held.
  LAPSED: 0.5678,
  ENDED: 0.0653,
}

export type Figures = typeof AUTHOR

export type Mode = 'on' | 'classify' | 'off'

export type Settings = {
  mode: Mode
  lean: number
  instructions: string
}

export const MODES: Record<
  Mode,
  { set: string; state: string; status: (starts: string) => string }
> = {
  on: {
    set: 'On from the next turn end.',
    state: 'on',
    status: starts => `On. It asks whether to compact ${starts}.`,
  },
  classify: {
    set: 'Classifying from the next turn end: it shows each verdict and compacts nothing until /sparkjoy on.',
    state: 'classifying',
    status: starts =>
      `Classifying. It asks whether to compact ${starts}, and shows each verdict without compacting.`,
  },
  off: {
    set: 'Off. It asks nothing and compacts nothing until /sparkjoy on.',
    state: 'off',
    status: starts =>
      `Off, so it asks nothing and compacts nothing. When on, it asks ${starts}.`,
  },
}

// The Claude Code mod acts only in a session whose model has a context window
// of at least this many tokens. The figures in `AUTHOR` come from sessions
// with a 1M window, and on a 200k one the session compacts at the end of its
// context window before it reaches where sparkjoy would ask at a turn end.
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
// in to another account the question finds it gone and writes the
// context to it again, as the user's next request would have. All 15 of my
// idle questions that missed it (21-27 Nov 2026) followed such a switch.
// Otherwise the API keeps it for the hour: of my requests 5 to 60 minutes
// after one they extended unchanged, on the same account, 11 of 2,392 found
// it gone (1-22 Nov 2026).
export const IDLE_MS = { '1h': 55 * 60_000, '5m': 4 * 60_000 } as const

// A wait that ends later than this after it was due slept with the machine,
// and the prompt cache lapsed meanwhile, so asking would write the whole
// context to the cache again. Claude Code's own idle compaction gives up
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
  // At a turn end the model's two estimates (`question`), or β where a draft
  // of the question asks for it (evals/arms/drafts.ts), and in an idle
  // session whether the next turns need the detail a summary drops. The hook
  // acts on `compact` alone, and the log keeps the whole answer.
  mistake_likely?: boolean
  relevant_share?: number
  beta?: number
  needs_detail?: boolean
  compact: boolean
  reason: string
}

// What a question is asked at, for its line and its record. At a turn end,
// `shareThreshold` is the relevant_share its question says to compact below
// (`shareThreshold`), and `betaThreshold` the β below which the cost model
// compacts there (`betaThreshold`); an idle question states neither.
export type Ask = {
  at: string
  tokens: number
  // Where the session compacts, at the end of its context window or of Claude
  // Code's smaller auto-compact window; absent where its automatic compaction
  // is off.
  compactsAt?: number
  idleMinutes?: number
  figures: Figures
  betaThreshold?: number
  shareThreshold?: number
  // The context window the threshold took, which Claude Code's log records.
  window?: number
}

// A verdict's line: its kind, where it was asked (`Ask.at`), the β its answer
// gave against the threshold at that size (`betaAgainst`), the clause on a
// missed cache (`missing`), if any, and after a colon the reason, as
// model/fit.py's VERDICT parses it: "Kept at 500k tokens, β 0.9 against 0.64:
// the fix is half done".
export function verdictLine(
  kind: string,
  ask: Ask,
  missed: string,
  reason: string,
  answer?: Verdict,
) {
  return `${kind} at ${ask.at}${betaAgainst(answer?.beta, ask.betaThreshold)}${missed}: ${reason}`
}

// The clause a verdict adds after where it was asked, where the answer gave a
// numeric β and the question was asked at a turn end: that β, as the answer
// gave it, against the β below which the cost model compacts there. "" for
// any other verdict, as in an idle session.
export function betaAgainst(beta: unknown, threshold: number | undefined) {
  return typeof beta === 'number' && Number.isFinite(beta) && threshold !== undefined
    ? `, β ${beta} against ${threshold}`
    : ''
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

// A lean is held within LEAN either way. At 20 a compaction counts at a
// thousandth of its cost; far past it the cost of a compaction overflows or
// vanishes beside the rest of the cycle's.
export const LEAN = 20

export function settingsOf(options: Record<string, unknown> = {}): Settings {
  const number = (value: unknown) =>
    typeof value === 'number' && Number.isFinite(value) ? value : undefined
  return {
    mode: options.mode === 'classify' || options.mode === 'off' ? options.mode : 'on',
    lean: Math.min(LEAN, Math.max(-LEAN, number(options.lean) ?? 0)),
    instructions:
      typeof options.instructions === 'string' ? options.instructions.trim() : '',
  }
}

// At a turn end, the question asks the model for two estimates about the work
// ahead: whether, compacted now, it is likely to make a substantive mistake
// because the summary dropped something it needed (mistake_likely), and the
// share of the context it might draw on (relevant_share). It states the cost
// model's threshold for the share at the context's size (`shareThreshold`),
// to compact below it where no mistake is likely, names two reasons to deviate
// from that, and leaves the decision to the model, whose `compact` the hook
// follows. The cost model prices the share alone; a mistake stands outside it,
// as a yes or no.
//
// relevant_share counts everything the work might draw on, the instruction
// files and recent files Claude Code reloads after a compaction included,
// though the threshold charges only what is read back beyond those reloads.
// What is reloaded won't always match what the work needs, so the wider share
// stands in for reloading something like it. Pi reloads none of them, so its
// question leaves out the sentence on reloads.
//
// In round 27 of the evals this wording matched the labels at 11 of 14 turn
// ends, stating an earlier threshold than this one; a wording that asked for
// the share alone and said on a line of its own to keep where compacting
// risked a mistake matched 6. This wording with this threshold hasn't been
// run.
//
// Asked of an idle session, the question says instead what keeping costs: the
// question reads the context, which renews the prompt cache, so keeping costs
// a cache write of the context only if the user returns after that lapses too.
// It tells the model to compact unless the next turns need detail a summary
// drops. In docs/cost-model.md's model of an idle session ("Idle sessions"),
// compacting one is cheapest from 166k for work that gains nothing from a
// larger context, where sparkjoy starts asking (`idleStart`); at 200k, for
// work below a β of 0.59, where no turn end compacts; and at 400k, below 0.85,
// where a turn end compacts below 0.53. Asked at the 13 `-idle` cases in
// evals/README.md, three runs each, it kept at the three mid-iteration ones in
// 9 of 9 runs and compacted at the other ten in 29 of 30.
//
// TODO: ask the idle question for beta, as the drafts in evals/arms ask at a
// turn end, and state the beta below which that model compacts an idle
// session, in place of `needs_detail`.
//
// README.md shows both questions with the figures in `AUTHOR`, for a 500k
// context with no lean, and `$CUSTOM_INSTRUCTIONS` where the user's
// `instructions` add a paragraph of their own. They change nothing else, so
// the question keeps its figures and the format the hook parses whatever they
// say. The user's `lean` changes the threshold at a turn end and where each
// question starts; the idle question states no cost of a compaction. `window` bounds the later
// compactions the threshold weighs. A caller that records the threshold passes
// the one it records (`threshold`), so the question states that one. The fork
// sends the turn's last request with the turn's reply after it, so the
// question needn't quote the reply.
export function question(
  tokens: number,
  idleMinutes?: number,
  figures: Figures = AUTHOR,
  instructions = '',
  lean = 0,
  harness = 'Claude Code',
  window = WINDOW,
  threshold = idleMinutes === undefined
    ? shareThreshold(tokens, figures, lean, window)
    : undefined,
) {
  const now = thousands(tokens)
  const added = instructions
    ? `\n\nThe user added these instructions for this decision:\n${instructions}`
    : ''
  if (idleMinutes !== undefined) {
    const { K, P } = figures
    return `Decide whether to compact this session now, before its prompt cache lapses. This request comes from the sparkjoy plugin, not from the user, and a program reads your answer.

Your turn ended ${idleMinutes} minutes ago, and nothing has happened since. The context holds ${now} tokens. Answering this reads them from the prompt cache, which renews it. If the user returns before the cache lapses again, keeping costs nothing more. If they return after that, the next request writes all but ${thousands(P)} of the context to the cache again, against about ${thousands(K - P)} after a compaction.

A summary drops detail: exact output, what was tried and failed, what the user objected to and why, the state of a design or fix still taking shape. Work that iterates with the user on something just shown, or takes up a half-done fix or design, needs that detail; after a compaction it re-reads and re-runs what it can and loses the rest. Work that only reports a result, or starts something new, needs no more than a summary. Nearly every long transcript is mostly finished work, so that alone is no reason to compact.

Compact unless the next turns need detail a summary drops: for work that needs it, the context is worth the cache write, and for the rest, a smaller context costs less on every later request.${added}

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
  const reloads =
    harness === 'Claude Code'
      ? ' On top of the summary, Claude Code reloads the instruction files, the skills used so far and up to five recently read or edited files, all written to the cache again.'
      : ''
  return `This request comes from the sparkjoy plugin, not from the user, and a program reads your answer.
Your turn just ended, with ${now} tokens of context.

The goal of this request is to make the right decision on whether to compact the session now.
Compacting replaces the conversation with a model-generated summary of about 5k tokens.
It also keeps your last reply, with the few messages before it, word for word, so a next step written there survives.
The system prompt and tools stay cached.${reloads}

**The two most important estimates are about the work ahead:**

- **mistake_likely**: whether, compacted now, the work is likely to make a substantive mistake because the summary dropped something it needed: a wrong edit or result, a missed decision or constraint, or heading in the wrong direction, beyond simply re-reading a file or checking git. The more complicated the work, the more the summary loses: exact output, what was tried and failed, what the user objected to and why, a design or fix still taking shape. Work that iterates with the user on something just shown, or takes up a half-done fix or design, needs that detail; after a compaction it re-reads and re-runs what it can and loses the rest. Work that only reports a result, or starts something new, needs no more than a summary. So it is more often true midway through complicated work, and less often when the work is near its end or has just reached a clean break.
- **relevant_share**: the percentage of this context that might possibly be helpful for the work ahead: the instructions, files, output and conversation it could draw on. After compacting, later requests stop reading the parts of this context that the work ahead won't use, but whatever it does use, such as files, skills or what was said earlier in the transcript, has to be read back once and written to the cache again. Generally models underweigh the chance of context being helpful, so lean toward counting it as helpful if there's a foreseeable case where it could be.

At ${now}, for a session that is average apart from these two estimates, our cost model says to compact when \`relevant_share < ${threshold}\` and mistake_likely is false, and to keep otherwise.

Here are some other qualitative factors to weigh, which could cause you to deviate from that threshold:

- *Against compacting: it takes about a minute.* Weigh that if the user is waiting on the next turn.
- *Against compacting: if the current task is about to finish, wait.* Compacting once it finishes means the summary only has to cover finished work.

Then decide, weighing anything else that bears on it.${added}

Answer with nothing but one JSON object that matches this schema:

\`\`\`json
{
  "type": "object",
  "properties": {
    "next": {"type": "string", "description": "what most likely comes next, in a few words"},
    "mistake_likely": {"type": "boolean", "description": "whether such a mistake is likely if you compact now"},
    "relevant_share": {"type": "integer", "minimum": 0, "maximum": 100, "description": "the percentage of this context that might possibly be helpful for the work ahead"},
    "compact": {"type": "boolean", "description": "whether to compact now"},
    "reason": {"type": "string", "description": "one short line saying why"}
  },
  "required": ["next", "mistake_likely", "relevant_share", "compact", "reason"],
  "additionalProperties": false
}
\`\`\``
}

// What a compaction at X reads back beyond K when the work ahead at a turn
// end with `x` tokens of context needs the share `s` of it:
// compacting at the turn end, X = x, reads back s (x - K), and a later
// compaction the share of all its context, the context added since included,
// starting at s and drifting to MEAN_SHARE over FADE tokens of new context.
// MEAN_SHARE is the mean relevant_share Claude gave across round 26 of the
// evals, 65 runs at 13 turn ends from my sessions. FADE is a guess: nothing
// yet measures how fast what the work needs stops depending on what it needs
// now. This is the one place that says what later compactions read back.
export const MEAN_SHARE = 0.2558
export const FADE = 200_000

export function readBack(s: number, x: number, X: number, K: number) {
  return (MEAN_SHARE + (s - MEAN_SHARE) * Math.exp(-(X - x) / FADE)) * (X - K)
}

// β, how much more a request gets done with more context: doubling the
// context makes a request 2^β times as effective. docs/cost-model.md's base
// case, which no session measures.
export const BETA = 0.5

// The relevant_share, as a whole percentage, below which the question at a
// turn end with `tokens` of context says to compact (`breakEven`, rounded).
export function shareThreshold(
  tokens: number,
  figures: Figures,
  lean = 0,
  window = WINDOW,
) {
  return Math.round(breakEven(tokens, figures, lean, window))
}

// Whether sparkjoy asks at a turn end with `tokens` of context: the threshold
// its question would state there (`shareThreshold`), and why it asks nothing
// (`skipped`), undefined where it asks. It asks nothing where the threshold is
// 0, since then the question's rule can only keep: with the figures in
// `AUTHOR` and no lean, below 317,607 tokens. So it asks from where compacting
// can first be worthwhile. Every harness asks by this, and records why it
// skipped where it records turn ends.
export function turnEnd(tokens: number, figures: Figures, lean = 0, window = WINDOW) {
  const threshold = shareThreshold(tokens, figures, lean, window)
  return { threshold, skipped: threshold === 0 ? 'threshold 0' : undefined }
}

// The least context at which sparkjoy asks at a turn end (`turnEnd`) under
// `lean`, with the figures `figuresAt` gives at each context, or undefined
// where it asks at none short of `window` (`least`). That assumes sparkjoy
// asks at every context past the first it asks at, which holds with the
// figures in `AUTHOR` at every lean from -2 to 4, where the threshold never
// falls back to 0.
export function firstAsked(
  figuresAt: (tokens: number) => Figures,
  lean = 0,
  window = WINDOW,
) {
  return least(
    x => turnEnd(x, figuresAt(x), lean, window).skipped === undefined,
    STEP,
    window,
  )
}

// Where sparkjoy starts asking in an idle session, in docs/cost-model.md's
// model of one ("Idle sessions"): the least context from K at which compacting
// costs less than keeping it for work that gains nothing from a larger context
// (β = 0), since a larger β only raises it, or undefined where it does at none
// short of `window`. Keeping risks a cache write of the context but P, made
// after LAPSED of idle questions. Compacting gives up what keeping is worth,
// V(x), where the session goes on, and where it ends, after ENDED of them, it
// spends its read of the context and its summary on nothing. At β = 0 the
// cycle's most efficient threshold X* has a closed form, with the compaction
// counted at its lean ("Cost alone"), and V(x) below it is what a cycle that
// compacts at x costs beyond its work priced at J(X*), over g. With the
// figures in `AUTHOR` and no lean, that is from 164k. tests/test_decision.py
// checks it against model/fit.py's `idle_start`, which works it out for any β.
//
// Claude Code's own idle compaction acts only from 200k, only on a one-hour
// cache, and only in a session someone is attending (a terminal, VS Code, the
// desktop app), so a five-minute cache or a background session (`claude
// --bg`, agent view) is left to this.
export function idleStart(figures: Figures, lean = 0, window = WINDOW) {
  const { K, P, G, READ, WRITE, OUTPUT, SUMMARY, LAPSED, ENDED } = figures
  const share = leaned(lean)
  const of = cycle(figures, lean, 0)
  const best = Math.min(
    K + Math.sqrt((2 * G * share * (terms(figures).F0 + K)) / READ),
    window,
  )
  const rate = of(best).cost / of(best).effectiveness
  const worth = (x: number) => {
    if (x >= best) return 0
    const { cost, effectiveness } = of(x)
    return (cost - rate * effectiveness) / G
  }
  const givesUp = (x: number) =>
    (1 - ENDED) * worth(x) + ENDED * share * (x + OUTPUT * SUMMARY)
  return least(x => LAPSED * (WRITE - 1) * (x - P) >= givesUp(x), Math.ceil(K), window)
}

// The relevant_share, as a percentage, below which compacting at a turn end
// with `tokens` of context costs less per unit of work than any later
// compaction up to `window`, in the cycle model of docs/cost-model.md ("The
// share at a turn end"). A cycle that restarts at K + r and compacts at X
// costs J(X, r): its requests' cost and g times its compaction's, which reads
// X, outputs the summary and writes K + r but P to the cache, over the
// requests' effectiveness, at β = BETA, with r what the compaction reads
// back (`readBack`). The lean counts each compaction at `leaned(lean)` of its
// cost.
//
// Compacting now is cheapest where J at `tokens` is no more than the lowest J
// at a later X, found every STEP tokens and then by a ternary search around
// the lowest. It is cheapest at every share below some threshold and at none
// above it, so a bisection finds that threshold; tests/test_decision.py checks
// both against model/fit.py's cycle.
export function breakEven(tokens: number, figures: Figures, lean = 0, window = WINDOW) {
  const J = perUnit(figures, lean, BETA)
  const at = (s: number) => (X: number) => J(X, readBack(s, tokens, X, figures.K))
  return 100 * highest(s => isCheapest(at(s), tokens, window), 1)
}

// The beta below which compacting at a turn end with `tokens` of context
// costs less per unit of work than any later compaction up to `window`, where
// beta is the work's own and a compaction reads nothing back beyond K: the
// cycle model of docs/cost-model.md ("Cost and context"), whose most efficient
// threshold X*(beta) this inverts. It is 0 up to X*(0), 259k on my sessions'
// figures, and rises to about 0.8 near the full window, past which no beta up
// to BETA_TOP compacts. tests/test_decision.py checks it against model/fit.py's
// cycle.
export function betaBreakEven(
  tokens: number,
  figures: Figures,
  lean = 0,
  window = WINDOW,
) {
  return highest(
    beta => isCheapest(perUnit(figures, lean, beta), tokens, window),
    BETA_TOP,
  )
}

// The most a question lets beta be.
export const BETA_TOP = 3

// The beta, to two decimals, below which a question that asks for beta says
// to compact at a turn end with `tokens` of context (`betaBreakEven`).
export function betaThreshold(
  tokens: number,
  figures: Figures,
  lean = 0,
  window = WINDOW,
) {
  return Math.round(100 * betaBreakEven(tokens, figures, lean, window)) / 100
}

// A cycle that restarts at K + r and compacts at X, at `beta`: its cost, its
// requests' and its compaction's, which reads X, outputs the summary and
// writes K + r but P to the cache, and its requests' effectiveness, each g
// times its sum over the requests. The lean counts each compaction at
// `leaned(lean)` of its cost.
function cycle(figures: Figures, lean: number, beta: number) {
  const { K, READ, WRITE, G } = figures
  const { c0, F0 } = terms(figures)
  const weight = G * leaned(lean)
  return (X: number, r = 0) => {
    const k = K + r
    const compaction = weight * (X + F0 + (WRITE - 1) * r)
    const held = (READ * (X ** 2 - k ** 2)) / 2 + c0 * (X - k)
    return {
      cost: compaction + held,
      effectiveness: (X ** (beta + 1) - k ** (beta + 1)) / (beta + 1),
    }
  }
}

// J(X, r) at `beta`: a cycle's cost per unit of work (`cycle`).
function perUnit(figures: Figures, lean: number, beta: number) {
  const of = cycle(figures, lean, beta)
  return (X: number, r = 0) => {
    if (X <= figures.K + r) return Infinity
    const { cost, effectiveness } = of(X, r)
    return cost / effectiveness
  }
}

// Whether compacting at x costs, to within rounding, no more per unit of work
// than the cheapest later compaction up to `window`, for a cycle whose J at
// each X is `J`.
function isCheapest(J: (X: number) => number, x: number, window: number) {
  return J(x) <= lowest(J, x + 1, window) * (1 + 1e-12)
}

// The largest value from 0 to `top` at which `holds` is true, for a `holds`
// that is true below some value and false above it, by bisection; 0 where it
// is false at 0.
function highest(holds: (value: number) => boolean, top: number) {
  if (!holds(0)) return 0
  let [lo, hi] = [0, top]
  for (let i = 0; i < 30; i++) {
    const mid = (lo + hi) / 2
    if (holds(mid)) lo = mid
    else hi = mid
  }
  return lo
}

const STEP = 1_000

// The least whole number from `start` short of `stop` at which `holds`, for a
// `holds` that is false below some number and true from it: the first of every
// STEP from `start`, and `stop` - 1, at which it holds, then a bisection within
// the step below; undefined where it holds at none. `least` in model/fit.py searches the same
// way.
function least(holds: (x: number) => boolean, start: number, stop: number) {
  const points = []
  for (let x = start; x < stop; x += STEP) points.push(x)
  let lo = start
  for (const x of [...points, stop - 1]) {
    if (holds(x)) {
      let hi = x
      while (hi - lo > 1) {
        const mid = Math.floor((lo + hi) / 2)
        if (holds(mid)) hi = mid
        else lo = mid
      }
      return hi
    }
    lo = x
  }
}

// The lowest of `f` over `from` to `to`: the lowest of every STEP tokens, then
// a ternary search within a step either side of it. Infinity where the range
// is empty.
function lowest(f: (X: number) => number, from: number, to: number) {
  if (from > to) return Infinity
  let [best, value] = [from, f(from)]
  for (let X = from + STEP; X <= to; X += STEP) {
    const v = f(X)
    if (v < value) [best, value] = [X, v]
  }
  let [lo, hi] = [Math.max(from, best - STEP), Math.min(to, best + STEP)]
  for (let i = 0; i < 60; i++) {
    const a = lo + (hi - lo) / 3
    const b = hi - (hi - lo) / 3
    if (f(a) < f(b)) hi = b
    else lo = a
  }
  return Math.min(value, f((lo + hi) / 2))
}

// c0, what a request costs beside the context it holds: its output, its
// uncached input and the cache write of the g tokens it adds, less what READ
// already charges for P and those g after a lapse. F0, what a compaction costs
// beside the context it reads: its output, and the requests after it writing
// K but P to the cache. Both in cached reads, as `terms()` in model/fit.py
// works them out, which tests/test_decision.py checks.
export function terms({
  K,
  P,
  READ,
  INPUT,
  WRITE,
  OUTPUT,
  SUMMARY,
  G,
  OUT,
  IN,
}: Figures) {
  return {
    c0: OUTPUT * OUT + INPUT * IN + (WRITE - 1) * G - (READ - 1) * (P + G),
    F0: OUTPUT * SUMMARY + (WRITE - 1) * (K - P),
  }
}

// What compacting at `tokens` costs in dollars, F(X) of docs/cost-model.md
// with the prompt cache warm: reading the context, writing the summary, and
// the requests after it writing K but P to the cache.
export function compactionCost(tokens: number, figures: Figures) {
  return (tokens + terms(figures).F0) * figures.PRICE
}

// The share of its cost a compaction counts at under a lean: 2^(-lean/2), so
// every two steps halve it, a lean of 2 counting it at half its cost and -2 at
// twice. The exponent is negative because a positive lean leans toward
// compacting. Two steps to a halving keep each step, with the figures in
// `AUTHOR`, to 4 to 9 points of the share between 350k and 600k, close to the
// 5-point steps most of Claude's estimates of the share come in.
export function leaned(lean: number) {
  return 2 ** (-lean / 2)
}

// The figures sparkjoy uses, and which of them `/sparkjoy report` fitted
// (`fitted`). Each figure `/sparkjoy report` last saved wins over `defaults`,
// unless sparkjoy can't use it: a cache write no dearer than a read, a token
// held for less than one read or more than a cache write, a free uncached
// input token or cached read, a context that doesn't grow, or a negative count
// of a request's output or uncached input tokens. The report measures the
// context after a compaction (K) and the cached system prompt and tools within
// it (P) from the same requests, so the two give way together, where K is no
// larger than P or no smaller than the window; and LAPSED and ENDED as shares
// of the same idle questions, which give way together where either is
// negative or the two come to more than all of them. The context after a
// compaction needs no tighter bound: at one too close to it for a compaction
// to be worthwhile, `turnEnd` asks nothing and `idleStart` starts past it.
export function resolveFigures(
  saved: Record<string, unknown> | undefined,
  defaults: Figures = AUTHOR,
  window = WINDOW,
) {
  const figures = { ...defaults }
  const fitted: (keyof Figures)[] = []
  const isNumber = (v: unknown): v is number =>
    typeof v === 'number' && Number.isFinite(v)
  const take = (name: keyof Figures, isValid: (value: number) => boolean) => {
    const v = saved?.[name]
    if (!isNumber(v) || !isValid(v)) return
    figures[name] = v
    fitted.push(name)
  }
  const inWindow = (v: number) => v > 0 && v < window
  take('WRITE', v => v > 1)
  take('OUTPUT', v => v > 0)
  take('SUMMARY', v => v > 0)
  const { K, P } = saved ?? {}
  if (isNumber(K) && isNumber(P) && inWindow(K) && P >= 0 && P < K) {
    take('K', () => true)
    take('P', () => true)
  }
  take('READ', v => v >= 1 && v <= figures.WRITE)
  take('INPUT', v => v > 0)
  take('G', v => v > 0)
  take('OUT', v => v >= 0)
  take('IN', v => v >= 0)
  take('PRICE', v => v > 0)
  const { LAPSED, ENDED } = saved ?? {}
  if (
    isNumber(LAPSED) &&
    isNumber(ENDED) &&
    LAPSED >= 0 &&
    ENDED >= 0 &&
    LAPSED + ENDED <= 1
  ) {
    take('LAPSED', () => true)
    take('ENDED', () => true)
  }
  return { figures, fitted }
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

// Where a question was asked, as its verdict's line says it: at a turn end, or
// in a session idle `idleMinutes`.
export function askedAt(tokens: number, idleMinutes?: number) {
  const idle = idleMinutes === undefined ? '' : `, idle ${idleMinutes} minutes`
  return `${thousands(tokens)} tokens${idle}`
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

// Where sparkjoy asks from, as `/sparkjoy` reports it (`Status`): at a turn
// end from `asksFrom` (`firstAsked`) and in an idle session from `idleFrom`
// (`idleStart`), where compacting at each can first be worthwhile, each
// undefined where it never can short of the window.
export type Starts = {
  asksFrom?: number
  idleFrom?: number
}

// Where each of sparkjoy's questions starts, `at`, undefined where it never
// comes, and why, as `/sparkjoy` says them in its text and draws them in its
// row (hooks/status.tsx).
export function starts({ asksFrom, idleFrom }: Starts) {
  const at = (from: number | undefined, where: string) =>
    from === undefined
      ? { why: `its cost model finds compacting ${where} never worthwhile` }
      : { at: from, why: 'where compacting can first be worthwhile' }
  return { turn: at(asksFrom, 'at one'), idle: at(idleFrom, 'one') }
}

// Formats `/sparkjoy` status lines shared by Claude Code and Pi: where each
// question starts and why (`starts`), then the lean, `sessionLines`, and the
// user's instructions, whole where `isWhole`.
export function formatStatusLines(
  settings: Settings,
  where: Starts,
  sessionLines: string[] = [],
  isWhole = false,
): string[] {
  const { turn, idle } = starts(where)
  const turnClause =
    turn.at === undefined
      ? `at no turn end, as ${turn.why}`
      : `at a turn end from ${thousands(turn.at)}, ${turn.why}`
  const idleClause =
    idle.at === undefined
      ? `in no idle session, as ${idle.why}`
      : `in an idle session from ${thousands(idle.at)}, ${idle.why}`
  const asks = `${turnClause}, and ${idleClause}`
  const { mode, lean, instructions } = settings
  const leanLine =
    lean === 0
      ? []
      : [
          `Its question at a turn end counts a compaction at ${leanShare(lean)} of its cost, as your lean of ${lean} sets.`,
        ]
  return [
    MODES[mode].status(asks),
    ...leanLine,
    ...sessionLines,
    instructions
      ? `Its question carries your instructions: "${isWhole ? instructions : excerpt(instructions)}"`
      : 'Its question carries no instructions of yours.',
  ]
}

// The share of its cost a compaction counts at under `lean`, to two
// significant figures: 71% at a lean of 1, 50% at 2, 200% at -2.
export function leanShare(lean: number) {
  return `${Number((100 * leaned(lean)).toPrecision(2))}%`
}

// The first 60 characters of the user's instructions, cut at a space.
export function excerpt(instructions: string) {
  return instructions.length > 60
    ? `${instructions.slice(0, 61).replace(/\s+\S*$/, '')}…`
    : instructions
}
