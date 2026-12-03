// Drafts of the turn-end question that ask for beta, the exponent of the cost
// model's power law (docs/cost-model.md, "Cost and context"), in place of
// relevant_share, for a round of the evals that compares them with the
// question in hooks/decision.ts. Each file beside this one renders one draft
// for `evals/run.py --question-from`, which labels its runs with the file's
// name:
//
//   beta.ts           the lead draft: beta alone, a significant chance of a
//                     mistake folded into it as "likely above 1"
//   beta-veto.ts      beta, with that chance kept apart as mistake_risk,
//                     which keeps whatever beta says
//   beta-retained.ts  beta, with a table of how much a request gets done
//                     right after compacting, compared with one at this size,
//                     by beta, and what it costs
//   beta-map.ts       beta, with the threshold given as a table of the size
//                     from which compacting pays at each beta, in place of
//                     the one value at this size
//   beta-levels.ts    beta, with a table of levels of work after the
//                     considerations
//   beta-mix.ts       beta, with the cost model's mix of work (a quarter near
//                     1.25, the rest near 0.25) in place of "averages 0.5"
//   beta-alone.ts     beta, with no threshold stated, which measures how far
//                     a stated threshold pulls the estimate
//   beta-no-lean.ts   beta, without the line that says to take the higher
//                     value when torn between two
//
// Each differs from beta.ts by the one change its line names. An idle session
// is asked the question in hooks/decision.ts, unchanged. The drafts go once
// the round picks one, which then replaces the turn-end question there.

import {
  type Figures,
  betaBreakEven,
  betaThreshold,
  question as current,
  terms,
  thousands,
} from '../../hooks/decision.ts'

export type Arm =
  | 'beta'
  | 'veto'
  | 'retained'
  | 'map'
  | 'levels'
  | 'mix'
  | 'alone'
  | 'nolean'

const MISTAKE = 'a substantive mistake because the summary dropped something it needed'

const KINDS =
  'a wrong edit or result, a missed decision or constraint, or heading in the wrong direction, beyond simply re-reading a file or checking git'

const DETAIL =
  'A summary drops exact output, what was tried and failed, what the user objected to and why, and a design or fix still taking shape. Work that iterates with the user on something just shown, or takes up a half-done fix or design, needs that detail; after a compaction it re-reads and re-runs what it can and loses the rest.'

const LEAN_HIGH =
  'Models generally underrate how much the work leans on its context, so when torn between two values, take the higher.'

// The considerations in estimating beta, as beta.ts lists them; `average`
// replaces the first, `mistake` says whether the third is there, and `lean`
// whether the last is.
function considerations(average: string, mistake: boolean, lean: boolean) {
  return [
    average,
    `It is higher the more complicated the work and the more of this context it draws on. ${DETAIL} So β is higher midway through complicated work, and lower at a clean break.`,
    ...(mistake
      ? [
          `If compacting now carries a significant chance that the work makes ${MISTAKE}, β is likely above 1. Such a mistake is ${KINDS}. Our cost model counts a mistake only as the work it loses, which understates what one costs, so in that case give β a higher value still.`,
        ]
      : []),
    'Whatever the work can find again by re-reading files, checking git or opening a page, it gets back after a compaction, so that adds little to β; count what would be hard to find again.',
    "If the current task isn't finished yet but only a few requests remain to finish it, give β for those requests, which still draw on this context, rather than for what follows: compacting once the task is finished means the summary only has to cover finished work.",
    'If the work is all finished, with nothing about it left open, or what comes next only reports a result or starts something new, β is close to 0, since the summary carries all it needs. Open items the user may take up next keep it nearer the average.',
    ...(lean ? [LEAN_HIGH] : []),
  ]
    .map(line => `- ${line}`)
    .join('\n')
}

const AVERAGE =
  'We expect it to average about 0.5 across sessions, ranging from 0 to 3.'

const MIX =
  "In our cost model's base case, about three quarters of the work gains little from a larger context, with β near 0.25, and a quarter gains a lot, with β near 1.25. That averages 0.5, and β ranges from 0 to 3."

const LEVELS = `These levels describe the work at each value; give a value between two of them where the work falls between:

| β | the work ahead |
| --- | --- |
| 0 | all finished with nothing left open, or something new: the summary carries all it needs |
| 0.25 | follow-ups that rest on files, commits or a page, such as reporting, merging or a routine next step |
| 0.5 | the same task goes on, drawing now and then on detail from this conversation; the average across sessions |
| 0.75 | complicated work goes on, coming back to exact output, what was tried and failed, or what the user objected to and why |
| 1 | iterating with the user on something just shown, or taking up a half-done fix or design |
| 2 to 3 | progress needs a material share of this context, and that context isn't simple to collect again: it isn't just files to re-read. Or compacting now carries a significant chance of a substantive mistake, such as a wrong edit or a missed decision |`

// Beside each beta, the work a request gets done at K against one at
// `tokens`, (K / tokens)^beta, and after them what a request at K costs
// against one at `tokens`, c(K) / c(tokens).
function retained(tokens: number, figures: Figures) {
  const { K, READ } = figures
  const { c0 } = terms(figures)
  const rows = [0, 0.25, 0.5, 1, 2]
    .map(b => `| ${b} | ${Math.round(100 * (K / tokens) ** b)}% |`)
    .join('\n')
  const cost = Math.round((100 * (READ * K + c0)) / (READ * tokens + c0))
  const [small, large] = [thousands(K), thousands(tokens)]
  return `Compacting now takes the context from ${large} to about ${small}. Depending on β, a request with ${small} of context gets this much done compared with one with ${large}:

| β | work done at ${small}, compared with ${large} |
| --- | --- |
${rows}

A request at ${small} also costs about ${cost}% as much as one at ${large}. As the context grows again after compacting, both come closer to 100%.`
}

// Beside each beta, the size from which compacting pays: the smallest size,
// to the thousand, at which `betaBreakEven` passes it. Past the last row,
// compacting pays from `last`, whatever beta.
function map(figures: Figures, lean: number, last: number) {
  const from = (beta: number) => {
    let [lo, hi] = [figures.K, last]
    while (hi - lo > 1000) {
      const mid = (lo + hi) / 2
      if (betaBreakEven(mid, figures, lean, last) > beta) hi = mid
      else lo = mid
    }
    return hi
  }
  const top = betaThreshold(last - 1000, figures, lean, last)
  const rows = [0, 0.25, 0.5, 0.6, 0.65, 0.7, 0.75]
    .map(b => `| ${b} | ${thousands(from(b))} |`)
    .join('\n')
  return `| β | compact from |
| --- | --- |
${rows}
| ${top.toFixed(2)} or more | ${thousands(last)} |`
}

const SCHEMA = (mistake: boolean) => {
  const fields = [
    [
      'next',
      '{"type": "string", "description": "what most likely comes next, in a few words"}',
    ],
    ...(mistake
      ? [
          [
            'mistake_risk',
            '{"type": "boolean", "description": "whether compacting now carries a significant chance of such a mistake"}',
          ],
        ]
      : []),
    [
      'beta',
      '{"type": "number", "description": "how much the work ahead gets out of a larger context: doubling the context makes a request 2^β times as effective"}',
    ],
    ['compact', '{"type": "boolean", "description": "whether to compact now"}'],
    ['reason', '{"type": "string", "description": "one short line saying why"}'],
  ]
  return `\`\`\`json
{
  "type": "object",
  "properties": {
${fields.map(([name, schema]) => `    "${name}": ${schema}`).join(',\n')}
  },
  "required": [${fields.map(([name]) => `"${name}"`).join(', ')}],
  "additionalProperties": false
}
\`\`\``
}

export function draft(
  arm: Arm,
  tokens: number,
  idleMinutes: number | undefined,
  figures: Figures,
  lean = 0,
  // The last threshold: compacting pays there whatever beta, as in the cost
  // model, whose thresholds run up to AUTO in model/fit.py.
  last = 965_000,
) {
  if (idleMinutes !== undefined) return current(tokens, idleMinutes, figures)
  const now = thousands(tokens)
  const threshold = betaThreshold(tokens, figures, lean, last).toFixed(2)
  const veto = arm === 'veto'
  const estimate = veto
    ? `**The two most important estimates are about the work ahead:**

- **mistake_risk**: whether compacting now carries a significant chance that the work makes ${MISTAKE}: ${KINDS}.
- **beta** (β): how much the work ahead gets out of a larger context.`
    : '**The most important estimate is beta (β): how much the work ahead gets out of a larger context.**'
  const list = `Some considerations in estimating β:

${considerations(arm === 'mix' ? MIX : AVERAGE, !veto, arm !== 'nolean')}${arm === 'levels' ? `\n\n${LEVELS}` : ''}`
  const average = `for a session that is average in everything but ${veto ? 'these two estimates' : 'β'}`
  const rule =
    arm === 'alone'
      ? ''
      : arm === 'map'
        ? `\n\nAt ${now}, ${average}, our cost model says to compact where the context has reached the size beside β in this table, and to keep otherwise:\n\n${map(figures, lean, last)}`
        : `\n\nAt ${now}, ${average}, our cost model says to compact when \`β < ${threshold}\`${veto ? ' and mistake_risk is false' : ''}, and to keep otherwise.`
  return `This request comes from the sparkjoy plugin, not from the user, and a program reads your answer.
Your turn just ended, with ${now} tokens of context.

The goal of this request is to make the right decision on whether to compact the session now.
Compacting replaces the conversation with a model-generated summary of about 5k tokens.
It also keeps your last reply, with the few messages before it, word for word, so a next step written there survives.
The system prompt and tools stay cached. On top of the summary, Claude Code reloads the instruction files, the skills used so far and up to five recently read or edited files, all written to the cache again.
Compacting takes about a minute, which holds up the next turn if the user is waiting on it.

${estimate}

Our cost model assumes the work a request gets done is proportional to its context's size raised to the power β. Doubling the context makes a request 2^β times as effective: at β = 0.5, a request with 250k of context gets half as much done as one with 1M, and at β = 0, a request gets as much done at any size. Estimate β for the work you can reasonably foresee from here.${arm === 'retained' ? `\n\n${retained(tokens, figures)}` : ''}

${list}${rule}

Answer with nothing but one JSON object that matches this schema:

${SCHEMA(veto)}`
}
