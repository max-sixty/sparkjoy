// Harness-independent decision logic for sparkjoy: the cost model figures,
// the question at a turn end and in an idle session, the cost model's
// threshold at each, verdict parsing, cache-miss check, and status formatting
// shared by the Claude Code, Pi, and Pi Durable adapters.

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
  // question refreshed had lapsed, so that keeping the context cost a cache
  // write (LAPSED, ℓ in docs/cost-model.md, "Idle sessions"), and the share
  // where none came, so that a compaction would have gone unused (ENDED): 112
  // and 13 of 198 in my sessions of 18-22 Nov 2026 on the one-hour cache. On
  // the five-minute cache, 76% and 2%. In the others the next request came
  // while the cache held.
  LAPSED: 0.5657,
  ENDED: 0.0657,
}

export type Figures = typeof AUTHOR

export type Mode = 'on' | 'classify' | 'off'

export type Settings = {
  mode: Mode
  compact_bias: number
  // How many times the Claude Code mod samples for each 1M tokens the context
  // grows, inside a turn and at turn ends below where one is asked
  // (`sampleChance`). Pi samples nothing.
  samples_per_million: number
  instructions: string
}

export const MODES: Record<
  Mode,
  { set: string; state: string; status: (starts: string) => string }
> = {
  on: {
    set: 'On from the next turn end.',
    state: 'on',
    status: starts => `On. It checks whether to compact ${starts}.`,
  },
  classify: {
    set: 'Classifying from the next turn end: it shows each verdict and compacts nothing until /sparkjoy on.',
    state: 'classifying',
    status: starts =>
      `Classifying. It checks whether to compact ${starts}, and shows each verdict without compacting.`,
  },
  off: {
    set: 'Off. It runs no checks and compacts nothing until /sparkjoy on.',
    state: 'off',
    status: starts =>
      `Off, so it runs no checks and compacts nothing. When on, it checks ${starts}.`,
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
//
// In a background session (`claude --bg` or `claude agents`), Claude Code
// stops the process an hour after the turn ends unless someone has the
// session open, and the process's timers stop with it. So the question and
// the compaction it may start have to end within that hour too. In my
// background sessions (3-10 Dec 2026), each idle compaction ended within 75
// seconds of its question, and where Claude Code stopped the process, it did
// so 5 to 6 minutes after the question.
export const IDLE_MS = { '1h': 55 * 60_000, '5m': 4 * 60_000 } as const

// How long a turn end stays quiet before the Claude Code mod checks it. A
// turn often ends only to start again within a second or two, as a background
// task's notification, a monitor's event or another session's message arrives,
// and a check started at once reads the whole context for a verdict the new
// turn then drops. In my sessions of 28 Nov to 10 Dec 2026, 885 of the 911
// dropped turn-end verdicts had the next turn start within 2 seconds of the
// turn end (447M of the 877M tokens checks read), against 3 of 705 verdicts
// that stood. Claude Code reports no structured sign of such a turn coming:
// a Stop hook's background tasks say the session may be woken, not when.
export const QUIET_MS = 2_000

// Inside a turn, where the Claude Code mod can't compact, it samples instead:
// it asks the turn-end question about a request the turn goes on from, with a
// chance of `perMillion` in 1M for each token the context gained since the
// request before, and logs the answer without acting on it. At a turn end
// below where one is asked, where the β threshold is 0 (`turnEnd`), it asks
// the turn end's own question with a chance of `perMillion` in 1M for each
// token the turn added, and logs that answer too. So a session is sampled
// about `perMillion` times for each 1M tokens it grows inside turns, at any
// context size, and as often for each 1M tokens added by turns that end below
// where one is asked; the chance is 0 where the context shrank, as after a
// compaction. The mid-turn answers give the model's estimate of β inside
// turns, which no turn-end question sees, and how often it would compact
// there. The turn-end answers give its β at the turn ends no check sees, which
// model/report.py's line for turns no check judged rests on (`beta_lines`).
// Weighing each answer by one over its chance (each `sample` record keeps it)
// estimates these per request, or per turn end, over those that grew the
// context at all. In my sessions of 4 to 13 Dec 2026, the default of 1 makes
// about 10 mid-turn samples and 4 turn-end samples a day, which add about
// 0.1% to what the sessions cost.
export function sampleChance(grew: number, perMillion: number) {
  return Math.min(1, (Math.max(0, grew) * perMillion) / 1_000_000)
}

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
  // The model's estimate of β (`question`). The hook acts on `compact` alone,
  // and the log keeps the whole answer.
  beta?: number
  compact: boolean
  reason: string
}

// What a question is asked at, for its line and its record. `betaThreshold`
// is the β below which its question says to compact: `betaThreshold` at a
// turn end, and `idleThreshold` in an idle session.
export type Ask = {
  at: string
  tokens: number
  // Where the session compacts, at the end of its context window or of Claude
  // Code's smaller auto-compact window; absent where its automatic compaction
  // is off.
  compactsAt?: number
  idleMinutes?: number
  figures: Figures
  betaThreshold: number
  // The context window, which Claude Code's log records. A turn end's
  // threshold takes it, and an idle session's takes where the session
  // compacts on its own (`compactsAt`) where that is set.
  window?: number
}

// A verdict's line: its kind, where it was asked (`Ask.at`), the clause on a
// missed cache (`missing`), if any, then after a middle dot the reason, and
// after another the β its answer gave compared with the threshold there
// (`betaComparison`):
// "Kept at 500k tokens · the fix is half done · value of context 0.90 > 0.64 threshold".
// model/fit.py's VERDICT parses all but the comparison, which the log records.
export function verdictLine(
  kind: string,
  ask: { at: string; betaThreshold?: number },
  missed: string,
  reason: string,
  answer?: { beta?: unknown },
) {
  const comparison = betaComparison(answer?.beta, ask.betaThreshold)
  return `${kind} at ${ask.at}${missed} · ${reason}${comparison ? ` · ${comparison}` : ''}`
}

// How a verdict's numeric β compares with the threshold the question stated:
// "value of context 1.50 > 0.37 threshold", with "<" or "=" where that holds. ""
// for any other verdict. The line names β in words, as its reader may know
// nothing of the cost model. model/report.py's `beta_comparison` says the same.
export function betaComparison(beta: unknown, threshold: number | undefined) {
  if (typeof beta !== 'number' || !Number.isFinite(beta) || threshold === undefined)
    return ''
  const sign = beta < threshold ? '<' : beta > threshold ? '>' : '='
  return `value of context ${beta.toFixed(2)} ${sign} ${threshold.toFixed(2)} threshold`
}

export type CacheUsage = {
  input: number
  cacheRead: number
  cacheWrite: number
}

// A bias is held within BIAS either way. At 20 a compaction counts at a
// thousandth of its cost; far past it the cost of a compaction overflows or
// vanishes beside the rest of the cycle's.
export const BIAS = 20

export function settingsOf(options: Record<string, unknown> = {}): Settings {
  const number = (value: unknown) =>
    typeof value === 'number' && Number.isFinite(value) ? value : undefined
  return {
    mode: options.mode === 'classify' || options.mode === 'off' ? options.mode : 'on',
    compact_bias: Math.min(BIAS, Math.max(-BIAS, number(options.compact_bias) ?? 0)),
    samples_per_million: Math.max(0, number(options.samples_per_million) ?? 1),
    instructions:
      typeof options.instructions === 'string' ? options.instructions.trim() : '',
  }
}

// The question asks the model for β, the exponent of the cost model's power
// law (docs/cost-model.md, "Cost and effectiveness"), for the work it can foresee,
// with the cases that raise or lower it to weigh, and states the β below which
// the cost model compacts at the context's size. It leaves the decision to the
// model, whose `compact` the hook follows. A significant chance of a
// substantive mistake goes into β, as "2 to 3", since the cost model counts
// lost context only as slower progress. Pi reloads no files after a
// compaction, so its question leaves out the sentence on reloads.
//
// At a turn end it states `betaThreshold`. In an idle session, asked just
// before the prompt cache lapses, it says how long ago the turn ended, adds a
// paragraph on what keeping the context costs there, and states
// `idleThreshold`, the β below which docs/cost-model.md's model of an idle
// session ("Idle sessions") compacts it. Answering reads the context, which
// refreshes the cache, so keeping costs a cache write of the context only if the
// user returns after the cache lapses again. That threshold weighs the write,
// and so lies above the turn end's: with the figures in `AUTHOR`, 0.62 at
// 200k, where a turn end compacts no work, and 0.86 at 400k, against 0.53.
//
// Asked `midTurn`, in the middle of a turn (`sampleChance`), it says so where
// a turn end's says the turn just ended, and that a compaction would pause
// the work under way. It also counts that interruption toward β, and gives a
// scale for it, since models told only to weigh it put β on scales of their
// own. The average it states is about the mean β Opus 5.5 gave there without
// the scale, sparkjoy's default for the mid-turn line (docs/figures.json,
// `beta`).
//
// The wording started from two drafts of the 4 Dec 2026 round (beta-plain's
// plain words cut toward beta-terse's length, weighing cases rather than
// ordering them), widened its high-end numbers to 1–2 and 2–3, and on 5 Dec
// 2026 clarified finished work (0 to 0.1), allowed negative β when irrelevant
// context hurts new work, and scoped the handover warning to choices not yet
// written down. Together, those changes halved the β Claude gave at turn ends
// labelled compact (mean 0.51 to 0.27) and raised idle runs that matched their
// labels from 19 to 24 of 26; at turn ends, 40 of 50 against 37 is within
// noise (evals/README.md, "How far β spreads").
//
// README.md shows both questions with the figures in `AUTHOR`, for a 500k
// context with no bias, and `$CUSTOM_INSTRUCTIONS` where the user's
// `instructions` add a paragraph of their own. They change nothing else, so
// the question keeps its figures and the format the hook parses whatever they
// say. The user's `compact_bias` changes the threshold and where each question
// starts. `window` bounds the later compactions the threshold weighs. A caller
// that records the threshold passes the one it records (`threshold`), so the
// question states that one. The fork sends the turn's last request with the
// turn's reply after it, so the question needn't quote the reply.
export function question(
  tokens: number,
  idleMinutes?: number,
  figures: Figures = AUTHOR,
  instructions = '',
  bias = 0,
  harness = 'Claude Code',
  window = WINDOW,
  threshold = idleMinutes === undefined
    ? betaThreshold(tokens, figures, bias, window)
    : idleThreshold(tokens, figures, bias, window),
  midTurn = false,
) {
  const now = thousands(tokens)
  const { K, P } = figures
  const ended =
    idleMinutes !== undefined
      ? `Your turn ended ${idleMinutes} minutes ago with ${now} tokens of context, and nothing has happened since.`
      : midTurn
        ? `You are in the middle of your turn, with ${now} tokens of context, and your work goes on after this reply.`
        : `Your turn just ended with ${now} tokens of context.`
  const delays = midTurn
    ? 'which pauses the work under way'
    : 'which delays the next turn if the user is waiting'
  const average = midTurn
    ? 'In the middle of a turn β averages about 1.2'
    : 'Across sessions β averages about 0.5'
  const interrupts = midTurn
    ? "\n- You are in the middle of a turn, so compacting now interrupts the work under way, and that counts toward β: you find your place again and redo half-done steps, while the user waits, and then catches what you get wrong. When unsure, estimate high. For scale, following a written checklist is about 0.8, editing with the plan and the last test output only in context about 1.3, a diagnosis or design whose findings aren't written down about 1.8, and having only the closing report left about 0.1."
    : ''
  const reloads =
    harness === 'Claude Code'
      ? ' Your system prompt and tools stay, and Claude Code reloads instruction files, skills loaded so far, and up to five recently read or edited files.'
      : ''
  const lapse =
    idleMinutes === undefined
      ? ''
      : `\n\nThe session's prompt cache is about to lapse. Answering this reads the context from the cache, which refreshes it, so keeping costs nothing more if the user returns before it lapses again. If they return after that, the next request writes all but ${thousands(P)} of the context to the cache again, against about ${thousands(K - P)} after a compaction. The threshold below weighs that write by how often a user returns after the cache lapses.`
  const added = instructions
    ? `\n\nThe user added these instructions for this decision:\n${instructions}`
    : ''
  return `This message is from the sparkjoy plugin, not the user, and a program reads your reply. ${ended} Decide whether to compact the session now.

Compacting replaces the conversation with a summary of about 5k tokens. It keeps your last reply and the few messages before it word for word, so a next step written there survives.${reloads} It takes about a minute, ${delays}.

In sparkjoy's cost model, how much a request gets done is proportional to context size raised to the power β, so doubling the context makes a request 2^β times as effective. At β = 0.5, a request with 250k tokens gets half as much done as one with 1M. ${average}; it can be negative when irrelevant context hurts new work, 0 when extra context adds nothing, and up to 2–3 when compacting risks a mistake.

**Estimate β** for the work you can reasonably foresee from here, weighing these:
${interrupts}
- A significant chance that compacting now leads to a substantive mistake, because the summary drops something you need: a wrong edit, a missed decision or constraint, heading down the wrong path. That puts β at 2 to 3, since the cost model counts lost context only as slower progress. Watch for it when your last reply hands over a result whose choices aren't written down yet: users often question a choice next, and the reasons behind it are lost if they live only in context.
- Complex work that depends on detail a summary drops, such as exact output, failed attempts, what the user objected to, or a fix or design still taking shape, puts β at 1 to 2.
- If the current task needs only a few more requests, estimate β for those. Compacting once it is done means the summary only has to cover finished work.
- When the current task is finished (merged or closed out, not waiting on active rework or iteration), or the next step only reports a result or starts something new, extra context adds little or nothing: β is 0 to 0.1. If the existing context is mostly irrelevant to that new work, it can actively hurt performance on new tasks, making β negative (for example, -0.5 to -0.1).
- What re-reading files or checking git recovers adds little to β. If much of the context belongs to earlier tasks the work ahead won't use, compacting mostly drops unused history, which lowers β.${lapse}

At ${now}, for a session that is average in everything except β, the cost model says to compact when \`β < ${threshold.toFixed(2)}\` and keep otherwise.${added}

Reply with only one JSON object matching this schema:

\`\`\`json
{
  "type": "object",
  "properties": {
    "next": {"type": "string", "description": "what most likely comes next, in a few words"},
    "beta": {"type": "number", "description": "how much the work ahead gets out of a larger context: doubling the context makes a request 2^β times as effective"},
    "compact": {"type": "boolean", "description": "whether to compact now"},
    "reason": {"type": "string", "description": "one short line saying why"}
  },
  "required": ["next", "beta", "compact", "reason"],
  "additionalProperties": false
}
\`\`\``
}

// Whether sparkjoy asks at a turn end with `tokens` of context: the threshold
// its question would state there (`betaThreshold`), and why it asks nothing
// (`skipped`), undefined where it asks. It asks nothing where the threshold is
// 0, since then the question's rule can only keep: with the figures in
// `AUTHOR` and no bias, below 259,104 tokens. So it asks from where compacting
// can first be worthwhile. Every harness asks by this, and records why it
// skipped where it records turn ends.
export function turnEnd(tokens: number, figures: Figures, bias = 0, window = WINDOW) {
  const threshold = betaThreshold(tokens, figures, bias, window)
  return { threshold, skipped: threshold === 0 ? 'threshold 0' : undefined }
}

// The least context at which sparkjoy asks at a turn end (`turnEnd`) under
// `bias`, with the figures `figuresAt` gives at each context, or undefined
// where it asks at none short of `end` (`least`), where the session compacts.
// That assumes sparkjoy asks at every context past the first it asks at, which
// holds with the figures in `AUTHOR` at every bias from -2 to 4, where the
// threshold never falls back to 0.
export function firstAsked(
  figuresAt: (tokens: number) => Figures,
  bias = 0,
  window = WINDOW,
  end = window,
) {
  return least(
    x => turnEnd(x, figuresAt(x), bias, window).skipped === undefined,
    STEP,
    end,
  )
}

// Where sparkjoy starts asking in an idle session: the least context from K
// at which the β its question would state there (`idleThreshold`) is above 0,
// where compacting is cheapest for work of β 0.005, which rounds up to 0.01;
// undefined where it is cheapest at none short of `window`. A larger β only
// moves it later. With the figures in `AUTHOR` and no bias, that is from
// 164k. So sparkjoy asks an idle session from where compacting one can first
// be worthwhile, as `turnEnd` asks at a turn end. tests/test_decision.py
// checks it against model/fit.py's `idle_start`.
//
// Claude Code's own idle compaction acts only from 200k, only on a one-hour
// cache, and only in a session someone is attending (a terminal, VS Code, the
// desktop app), so a five-minute cache or a background session (`claude
// --bg`, agent view) is left to this.
export function idleStart(figures: Figures, bias = 0, window = WINDOW) {
  return least(idleCompacts(figures, bias, 0.005, window), Math.ceil(figures.K), window)
}

// Whether sparkjoy asks an idle session with `tokens` of context once its
// wait is over: the threshold its question would state there
// (`idleThreshold`), and why it asks nothing (`skipped`), undefined where it
// asks. The wait began only from where the idle question starts
// (`idleStart`), but the figures or the bias can change during it, and where
// the threshold is now 0 the question's rule can only keep, so it asks
// nothing, as `turnEnd` does.
export function idleDue(tokens: number, figures: Figures, bias = 0, window = WINDOW) {
  const threshold = idleThreshold(tokens, figures, bias, window)
  return { threshold, skipped: threshold === 0 ? 'threshold 0' : undefined }
}

// The β, to two decimals, below which the question in an idle session with
// `tokens` of context says to compact (`idleCompacts`, `betaBelow`).
// tests/test_decision.py checks it against model/fit.py's `idle_beta`.
export function idleThreshold(
  tokens: number,
  figures: Figures,
  bias = 0,
  window = WINDOW,
) {
  const compacts = (beta: number) => idleCompacts(figures, bias, beta, window)(tokens)
  return Math.round(100 * betaBelow(compacts)) / 100
}

// Whether compacting an idle session with x tokens of context costs less than
// keeping it, for work at `beta`, in docs/cost-model.md's model of one ("Idle
// sessions"), as `idle_compacts` in model/fit.py decides. Keeping risks a
// cache write of the context but P, made after LAPSED of idle questions.
// Compacting gives up what keeping is worth, V(x), where the session goes on,
// and where it ends, after ENDED of them, it spends its read of the context
// and its summary on nothing. J(X*), the least cost per unit of work of a
// cycle that compacts at any X up to `window` (`perUnit`), prices the work
// each request gets done. V(x) is the most that the requests up to a later
// compaction get done at that price, less what they cost, over g: the
// surplus of a cycle from K that compacts at X, at its most from x on, less
// its value at x, and 0 from `window` on. The most from each point every STEP
// tokens comes from one pass over them, refined by a ternary search around
// where it lies, and a gain within rounding of the cycle's cost counts as
// none. The bias counts each compaction at `biased(bias)` of its cost.
// Compacting at K or below leaves the context no smaller, so it never holds
// there.
function idleCompacts(figures: Figures, bias: number, beta: number, window: number) {
  const { K, P, G, WRITE, OUTPUT, SUMMARY, LAPSED, ENDED } = figures
  const of = cycle(figures, bias, beta, window)
  const rate = lowest(perUnit(figures, bias, beta, window), K, window)
  const surplus = (X: number) => {
    const { cost, effectiveness } = of(X)
    return rate * effectiveness - cost
  }
  const grid: number[] = []
  for (let X = K; X < window; X += STEP) grid.push(X)
  grid.push(window)
  const values = grid.map(surplus)
  // Where the surplus is at its most from each point of the grid on.
  const peaks = grid.map(() => 0)
  for (let i = grid.length - 1, top = i; i >= 0; i--) {
    if (values[i]! > values[top]!) top = i
    peaks[i] = top
  }
  const worth = (x: number) => {
    if (x >= window) return 0
    const at = grid[peaks[Math.min(Math.ceil((x - K) / STEP), grid.length - 1)]!]!
    const near = Math.max(x, at - STEP)
    const most = -lowest(X => -surplus(X), near, Math.min(window, at + STEP))
    const gain = most - surplus(x)
    return gain > 1e-12 * of(x).cost ? gain / G : 0
  }
  return (x: number) =>
    x > K &&
    LAPSED * (WRITE - 1) * (x - P) >=
      (1 - ENDED) * worth(x) + ENDED * biased(bias) * (x + OUTPUT * SUMMARY)
}

// The β below which compacting at a turn end with `tokens` of context costs
// less per unit of work than any later compaction up to `window`, for work of
// that β, in the cycle model of docs/cost-model.md ("Cost and effectiveness"): it
// inverts that model's most efficient threshold X*(β). With the figures in
// `AUTHOR` it is 0 up to X*(0) and rises with the context. Compacting
// now is cheapest where J at `tokens` is no more than the lowest J at a later
// X, found every STEP tokens and then by a ternary search around the lowest;
// that holds for every β below the threshold and none above it, so a
// bisection finds the threshold. tests/test_decision.py checks it against
// model/fit.py's cycle.
export function betaBreakEven(
  tokens: number,
  figures: Figures,
  bias = 0,
  window = WINDOW,
) {
  return betaBelow(beta =>
    isCheapest(perUnit(figures, bias, beta, window), tokens, window),
  )
}

// The β below which `compacts` holds, for a `compacts` that holds below some β
// and not above it, or 0 where it doesn't hold at 0: by bisection from 0 to
// BETA_TOP, the most Claude's estimates of β usually reach, doubled while
// `compacts` still holds there. Near the end of the window an idle session
// compacts work at a β far past 3, since keeping is worth little there and the
// cache write it risks is largest: past 57 at 964k on a 965k window, and past
// 56,000 a token short of it. So the doubling stops once past BETA_MOST, and
// where `compacts` holds up to there the question states 1,536, a β no
// estimate reaches.
function betaBelow(compacts: (beta: number) => boolean) {
  if (!compacts(0)) return 0
  let [lo, hi] = [0, BETA_TOP]
  while (hi < BETA_MOST && compacts(hi)) [lo, hi] = [hi, 2 * hi]
  for (let i = 0; i < 40; i++) {
    const mid = (lo + hi) / 2
    if (compacts(mid)) lo = mid
    else hi = mid
  }
  return lo
}

const BETA_TOP = 3
const BETA_MOST = 1_000

// The β, to two decimals, below which the question at a turn end with
// `tokens` of context says to compact (`betaBreakEven`).
export function betaThreshold(
  tokens: number,
  figures: Figures,
  bias = 0,
  window = WINDOW,
) {
  return Math.round(100 * betaBreakEven(tokens, figures, bias, window)) / 100
}

// A cycle that restarts at K and compacts at X, at `beta`: its cost, its
// requests' and its compaction's, which reads X, outputs the summary and
// writes K but P to the cache, and its requests' effectiveness, each g times
// its sum over the requests. The bias counts each compaction at
// `biased(bias)` of its cost. Effectiveness is the integral of
// (x / window)^β, which only scales it, so that no power of a context
// overflows at a large β.
function cycle(figures: Figures, bias: number, beta: number, window: number) {
  const { K, READ, G } = figures
  const { c0, F0 } = terms(figures)
  const weight = G * biased(bias)
  return (X: number) => {
    const compaction = weight * (X + F0)
    const held = (READ * (X ** 2 - K ** 2)) / 2 + c0 * (X - K)
    return {
      cost: compaction + held,
      effectiveness:
        (window * ((X / window) ** (beta + 1) - (K / window) ** (beta + 1))) /
        (beta + 1),
    }
  }
}

// J(X) at `beta`: a cycle's cost per unit of work (`cycle`).
function perUnit(figures: Figures, bias: number, beta: number, window: number) {
  const of = cycle(figures, bias, beta, window)
  return (X: number) => {
    if (X <= figures.K) return Infinity
    const { cost, effectiveness } = of(X)
    return cost / effectiveness
  }
}

// Whether compacting at x costs, to within rounding, no more per unit of work
// than the cheapest later compaction up to `window`, for a cycle whose J at
// each X is `J`.
function isCheapest(J: (X: number) => number, x: number, window: number) {
  return J(x) <= lowest(J, x + 1, window) * (1 + 1e-12)
}

const STEP = 1_000

// The least whole number from `start` short of `stop` at which `holds`, for a
// `holds` that is false below some number and true from it: the first of every
// STEP from `start`, and `stop` - 1, at which it holds, then a bisection within
// the step below; undefined where it holds at none, or where `start` is past
// `stop`. `least` in model/fit.py searches the same
// way.
function least(holds: (x: number) => boolean, start: number, stop: number) {
  if (start >= stop) return undefined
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

// The lowest of `f` over `from` to `to`: the lowest of every STEP tokens and
// of `to`, then a ternary search within a step either side of it. Infinity
// where the range is empty.
function lowest(f: (X: number) => number, from: number, to: number) {
  if (from > to) return Infinity
  let [best, value] = [from, f(from)]
  for (let X = from + STEP; X <= to; X += STEP) {
    const v = f(X)
    if (v < value) [best, value] = [X, v]
  }
  const end = f(to)
  if (end < value) [best, value] = [to, end]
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

// The share of its cost a compaction counts at under a bias: 2^(-bias/2), so
// every two steps halve it, a bias of 2 counting it at half its cost and -2 at
// twice. The exponent is negative because a positive bias favors compacting.
// With the figures in `AUTHOR`, each step from -1 to 1 moves the threshold on
// β by 0.02 to 0.1 between 350k and 600k.
export function biased(bias: number) {
  return 2 ** (-bias / 2)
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
// A miss, at a turn end or in an idle session, most often follows Claude Code
// signing in to another account, since the cache belongs to the account's
// organization. The mod can't see a switch: `$.session.identity` answers only
// a mod that managed settings enable. So `route` points to `/sparkjoy report`,
// whose table of misses shows whether other sessions lost their cache at the
// same time, as a switch makes them do, and the README's FAQ lists the other
// causes. The mod acts on an idle question's verdict even when the question
// missed. The miss wrote the context to the cache again, so waiting another
// lifetime and asking again would keep the context for a user who returns
// within it, but that would be a second path for a case that should stay rare.
export function missing(
  usage: CacheUsage,
  tokens: number,
  route = '; /sparkjoy report lists the misses',
) {
  const read = usage.cacheRead
  const input = usage.input + read + usage.cacheWrite
  if (input === 0 || read >= (1 - MISSED) * tokens) return ''
  return `, after missing the prompt cache (read ${thousands(read)} of ${thousands(input)}${route})`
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

// The most characters kept in a verdict's reason, so an unreadable or runaway
// reply can't dump conversation text into the transcript, status output, or a
// bug report (the local log still keeps a valid verdict's whole `answer`).
const REASON_LIMIT = 400

// First REASON_LIMIT Unicode code points of `text`, so a cut never splits a
// surrogate pair (which Python's UTF-8 writer in model/bug.py rejects).
function cap(text: string) {
  const chars = Array.from(text)
  return chars.length > REASON_LIMIT
    ? `${chars.slice(0, REASON_LIMIT).join('')}…`
    : text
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
      reason: cap(verdict.reason),
      shouldCompact: true,
      isBug: false,
      verdict,
    }
  }
  if (verdict?.compact) {
    return {
      kind: 'Would compact',
      reason: cap(verdict.reason),
      shouldCompact: false,
      isBug: false,
      verdict,
    }
  }
  if (verdict) {
    return {
      kind: 'Kept',
      reason: cap(verdict.reason),
      shouldCompact: false,
      isBug: false,
      verdict,
    }
  }
  if (isAnswered) {
    return {
      kind: 'Unreadable verdict',
      reason: cap(text),
      shouldCompact: false,
      isBug: true,
    }
  }
  return {
    kind: 'No verdict',
    reason: cap(errorReason),
    shouldCompact: false,
    isBug: false,
  }
}

// Where sparkjoy asks from, as `/sparkjoy` reports it (`Status`): at a turn
// end from `asksFrom` (`firstAsked`) and in an idle session from `idleFrom`
// (`idleStart`), where compacting at each can first be worthwhile, each
// undefined where it never can before the session compacts, and `idleFrom` also where
// the harness can't tell sparkjoy how long a cache lasts, so it asks no idle
// session.
export type Starts = {
  asksFrom?: number
  idleFrom?: number
}

// Where each question starts and why, as the status says it: "at turn ends
// from 259k and in idle sessions from 164k, the sizes where compacting can
// first be worthwhile". Where it asks no idle session, it says nothing of them.
export function startsClause({ asksFrom, idleFrom }: Starts) {
  const where = 'where compacting can first be worthwhile'
  if (asksFrom !== undefined && idleFrom !== undefined)
    return `at turn ends from ${thousands(asksFrom)} and in idle sessions from ${thousands(idleFrom)}, the sizes ${where}`
  if (asksFrom !== undefined)
    return `at turn ends from ${thousands(asksFrom)}, ${where}`
  if (idleFrom !== undefined)
    return `only in idle sessions, from ${thousands(idleFrom)}, ${where}`
  return 'at no size this session reaches'
}

// Formats `/sparkjoy` status lines shared by Claude Code and Pi: where each
// question starts and why, then the bias, `sessionLines`, and the user's
// instructions, whole where `isWhole`. `inactive` says why the session runs
// no checks where it runs none though on or classifying.
export function formatStatusLines(
  settings: Settings,
  { asksFrom, idleFrom }: Starts,
  sessionLines: string[] = [],
  isWhole = false,
  inactive?: string,
): string[] {
  const { mode, compact_bias: bias, instructions } = settings
  const biasLine =
    bias === 0
      ? []
      : [
          `With your bias toward compacting at ${bias}, its checks count a compaction at ${biasShare(bias)} of its cost.`,
        ]
  const asks = startsClause({ asksFrom, idleFrom })
  const modeLine =
    inactive === undefined
      ? MODES[mode].status(asks)
      : `${mode === 'on' ? 'On' : 'Classifying'}, but inactive here: sparkjoy ${inactive}.${asksFrom === undefined && idleFrom === undefined ? '' : ` Where active, it checks whether to compact ${asks}.`}`
  return [
    modeLine,
    ...biasLine,
    ...sessionLines,
    instructions
      ? `Its checks carry your instructions: "${isWhole ? instructions : excerpt(instructions)}"`
      : 'Its checks carry no instructions of yours.',
  ]
}

// The share of its cost a compaction counts at under `bias`, to two
// significant figures: 71% at a bias of 1, 50% at 2, 200% at -2.
export function biasShare(bias: number) {
  return `${Number((100 * biased(bias)).toPrecision(2))}%`
}

// The first 60 characters of the user's instructions, cut at a space.
export function excerpt(instructions: string) {
  return instructions.length > 60
    ? `${instructions.slice(0, 61).replace(/\s+\S*$/, '')}…`
    : instructions
}
