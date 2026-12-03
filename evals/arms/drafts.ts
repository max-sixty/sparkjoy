// Drafts of the turn-end question that ask for beta, the exponent of the cost
// model's power law (docs/cost-model.md, "Cost and context"), in place of
// relevant_share, for a round of the evals that compares them with the
// question in hooks/decision.ts. Each file beside this one renders one draft
// for `evals/run.py --question-from`, which labels its runs with the file's
// name:
//
//   beta.ts           the lead draft: beta alone, a substantial chance of a
//                     mistake folded into it as "likely above 1"
//   beta-veto.ts      beta, with the chance of a mistake kept apart as
//                     mistake_likely, which keeps whatever beta says
//   beta-retained.ts  beta, with a table of what compacting now leaves the
//                     next requests getting done at each beta, at this size
//   beta-map.ts       beta, with a table of the size from which compacting
//                     pays at each beta
//   beta-levels.ts    beta, estimated against a table of levels in place of
//                     the list of considerations
//   beta-mix.ts       beta, with the cost model's mix of work (a quarter near
//                     1.25, the rest near 0.25) in place of "averages 0.5"
//   beta-alone.ts     beta, with no threshold stated, which measures how far
//                     a stated threshold pulls the estimate
//
// Each differs from beta.ts by the one change its line names. An idle session
// is asked the question in hooks/decision.ts, unchanged. The drafts go once
// the round picks one, which then replaces the turn-end question there.

import {
  type Figures,
  betaBreakEven,
  betaThreshold,
  question as current,
  thousands,
} from '../../hooks/decision.ts'

export type Arm = 'beta' | 'veto' | 'retained' | 'map' | 'levels' | 'mix' | 'alone'

const MISTAKE = 'a substantive mistake because the summary dropped something it needed'

const KINDS =
  'a wrong edit or result, a missed decision or constraint, or heading in the wrong direction, beyond simply re-reading a file or checking git'

const DETAIL =
  'A summary drops exact output, what was tried and failed, what the user objected to and why, and a design or fix still taking shape. Work that iterates with the user on something just shown, or takes up a half-done fix or design, needs that detail; after a compaction it re-reads and re-runs what it can and loses the rest.'

const LEAN_HIGH =
  'Models generally underrate how much the work leans on its context, so when torn between two values, take the higher.'

// The considerations in estimating beta, as beta.ts lists them; `average`
// replaces the first, and `mistake` says whether the third is there.
function considerations(average: string, mistake: boolean) {
  return [
    average,
    `It is higher the more complicated the work and the more of this context it draws on. ${DETAIL} So beta is higher midway through complicated work, and lower near its end or at a clean break.`,
    ...(mistake
      ? [
          `If compacting now brings a significant chance that the work makes ${MISTAKE}, beta is likely above 1. Such a mistake is ${KINDS}.`,
        ]
      : []),
    'Whatever the work can find again by re-reading files, checking git or opening a page costs only a cache write to read back, so it adds little to beta.',
    'If the work is finished, or what comes next only reports a result or starts something new, beta is close to 0, since the summary carries all it needs.',
    LEAN_HIGH,
  ]
    .map(line => `- ${line}`)
    .join('\n')
}

const AVERAGE = 'Across sessions it averages about 0.5, and it ranges from 0 to 3.'

const MIX =
  'Across sessions, about three quarters of the work gains little from a larger context, with beta near 0.25, and a quarter gains a lot, with beta near 1.25. That averages 0.5, and beta ranges from 0 to 3.'

const LEVELS = `Estimate it against these levels, and give a value between two of them where the work falls between:

| beta | the work ahead |
| --- | --- |
| 0 | finished, or something new: the summary carries all it needs |
| 0.25 | follow-ups that rest on files, commits or a page, such as reporting, merging or a routine next step |
| 0.5 | the same task goes on, drawing now and then on detail from this conversation; the average across sessions |
| 0.75 | complicated work goes on, coming back to exact output, what was tried and failed, or what the user objected to and why |
| 1 or more | iterating with the user on something just shown, or a half-done fix or design, where compacting now brings a significant chance of a substantive mistake, such as a wrong edit or a missed decision |
| 2 to 3 | work that stalls without its history |

${LEAN_HIGH}`

// Beside each beta, the share of the work a request gets done at K against
// one at `tokens`: (K / tokens)^beta.
function retained(tokens: number, K: number) {
  const rows = [0, 0.25, 0.5, 1, 2]
    .map(b => `| ${b} | ${Math.round(100 * (K / tokens) ** b)}% |`)
    .join('\n')
  return `Compacting now takes the context from ${thousands(tokens)} to about ${thousands(K)}. Until the context grows back, each of the next requests would get done this share of what it would with the context kept:

| beta | share of the work done |
| --- | --- |
${rows}`
}

// Beside each beta, the size from which compacting pays: the smallest size,
// to the thousand, at which `betaBreakEven` passes it. Past the last row no
// size up to the window compacts.
function map(figures: Figures, lean: number, window: number) {
  const from = (beta: number) => {
    let [lo, hi] = [figures.K, window]
    while (hi - lo > 1000) {
      const mid = (lo + hi) / 2
      if (betaBreakEven(mid, figures, lean, window) > beta) hi = mid
      else lo = mid
    }
    return hi
  }
  const top = betaThreshold(window - 1000, figures, lean, window)
  const rows = [0, 0.25, 0.5, 0.6, 0.7, 0.75]
    .map(b => `| ${b} | ${thousands(from(b))} |`)
    .join('\n')
  return `The threshold rises with the context's size. By beta, compacting pays from these sizes:

| beta | compact from |
| --- | --- |
${rows}
| ${top.toFixed(2)} or more | never: Claude Code compacts on its own first |`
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
            'mistake_likely',
            '{"type": "boolean", "description": "whether such a mistake is likely if you compact now"}',
          ],
        ]
      : []),
    [
      'beta',
      '{"type": "number", "minimum": 0, "maximum": 3, "description": "how much the work ahead gets out of a larger context: doubling the context makes a request 2^beta times as effective"}',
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
  window = 1_000_000,
) {
  if (idleMinutes !== undefined) return current(tokens, idleMinutes, figures)
  const now = thousands(tokens)
  const threshold = betaThreshold(tokens, figures, lean, window).toFixed(2)
  const veto = arm === 'veto'
  const estimate = veto
    ? `**The two most important estimates are about the work ahead:**

- **mistake_likely**: whether, compacted now, the work is likely to make ${MISTAKE}: ${KINDS}.
- **beta**: how much the work ahead gets out of a larger context.`
    : '**The most important estimate is beta: how much the work ahead gets out of a larger context.**'
  const list =
    arm === 'levels'
      ? LEVELS
      : `Some considerations in estimating beta:

${considerations(arm === 'mix' ? MIX : AVERAGE, !veto)}`
  const rule =
    arm === 'alone'
      ? ''
      : `At ${now}, for a session that is average apart from ${veto ? 'these two estimates' : 'beta'}, our cost model says to compact when \`beta < ${threshold}\`${veto ? ' and mistake_likely is false' : ''}, and to keep otherwise.${arm === 'map' ? `\n\n${map(figures, lean, window)}` : ''}\n\n`
  const factors =
    arm === 'alone'
      ? 'Here are some qualitative factors to weigh:'
      : 'Here are some other qualitative factors to weigh, which could cause you to deviate from that threshold:'
  return `This request comes from the sparkjoy plugin, not from the user, and a program reads your answer.
Your turn just ended, with ${now} tokens of context.

The goal of this request is to make the right decision on whether to compact the session now.
Compacting replaces the conversation with a model-generated summary of about 5k tokens.
It also keeps your last reply, with the few messages before it, word for word, so a next step written there survives.
The system prompt and tools stay cached. On top of the summary, Claude Code reloads the instruction files, the skills used so far and up to five recently read or edited files, all written to the cache again.

${estimate}

Our cost model assumes the work a request gets done is proportional to its context's size raised to the power beta. Doubling the context makes a request 2^beta times as effective: at beta = 0.5, a request with 250k of context gets half as much done as one with 1M, and at beta = 0, a request gets as much done at any size. Estimate beta for the work you can reasonably foresee from here.${arm === 'retained' ? `\n\n${retained(tokens, figures.K)}` : ''}

${list}

${rule}${factors}

- *Against compacting: it takes about a minute.* Weigh that if the user is waiting on the next turn.
- *Against compacting: if the current task is about to finish, wait.* Compacting once it finishes means the summary only has to cover finished work.

Then decide, weighing anything else that bears on it.

Answer with nothing but one JSON object that matches this schema:

${SCHEMA(veto)}`
}
