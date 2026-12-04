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
//                     from which the cost model compacts at each beta, in place of
//                     the one value at this size
//   beta-levels.ts    beta, with a table of levels of work after the
//                     considerations
//   beta-mix.ts       beta, with the cost model's mix of work (a quarter near
//                     1.25, the rest near 0.25) in place of "averages 0.5"
//   beta-alone.ts     beta, with no threshold stated, which measures how far
//                     a stated threshold pulls the estimate
//
// Each differs from beta.ts by the one change its line names. Four more
// reshape it as a whole, with what it says kept (`shape`):
//
//   beta-sections.ts  under headings, with what raises beta apart from what
//                     lowers it
//   beta-steps.ts     as numbered steps, one for each field of the answer,
//                     with the cases for beta in the order to check them
//   beta-terse.ts     every consideration, in about half the words
//   beta-minimal.ts   the estimate, the main cases and the rule, in about a
//                     sixth of the words
//
// One more differs from beta-steps.ts by one change:
//
//   beta-risk.ts      beta-steps, with where to look for the chance of a
//                     mistake: the user's next message often revisits a
//                     choice in what the last reply handed over, which needs
//                     the reasons behind it, and a summary drops them
//
// And one more differs from beta-risk.ts by one change:
//
//   beta-unused.ts    beta-risk, with the share of the context the coming
//                     work won't use lowering beta
//
// And one rewrites beta-unused.ts from its goals:
//
//   beta-plain.ts     beta-unused as Neon (Gemini, through Antigravity) rewrote
//                     it on 3 December 2026 from the cost model, the drafts'
//                     history and the eval findings, when asked for plain words
//                     that don't read like Claude wrote them
//
// And two add one detail each to beta-plain, as Neon added it when asked to
// keep the rest and match its plain language:
//
//   beta-plain-levels.ts  beta-plain, with beta-levels.ts's scale of typical
//                         beta values for kinds of work
//   beta-plain-mix.ts     beta-plain, with beta-mix.ts's mix of work behind the
//                         average of 0.5
//
// An idle session is asked the question in hooks/decision.ts, unchanged. The
// drafts go once the round picks one, which then replaces the turn-end
// question there.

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
  | 'sections'
  | 'steps'
  | 'risk'
  | 'unused'
  | 'plain'
  | 'plain-levels'
  | 'plain-mix'
  | 'terse'
  | 'minimal'

const UNUSED =
  "The same goes for context the work won't use: the larger the share of this context that covers earlier tasks the coming requests won't touch, the less compacting loses of what they need, and the lower β is."

const MISTAKE = 'a substantive mistake because the summary dropped something it needed'

const KINDS =
  'a wrong edit or result, a missed decision or constraint, or heading in the wrong direction, beyond simply re-reading a file or checking git'

const DETAIL =
  'A summary drops exact output, what was tried and failed, what the user objected to and why, and a design or fix still taking shape. Work that iterates with the user on something just shown, or takes up a half-done fix or design, needs that detail; after a compaction it re-reads and re-runs what it can and loses the rest.'

// The considerations in estimating beta, as beta.ts lists them; `average`
// replaces the first, and `mistake` says whether the third is there.
function considerations(average: string, mistake: boolean) {
  return [
    average,
    `It is higher the more complicated the work and the more of this context it draws on. ${DETAIL} So β is higher midway through complicated work, and lower at a clean break.`,
    ...(mistake
      ? [
          `If compacting now carries a significant chance that the work makes ${MISTAKE}, β is likely above 1, potentially substantially so. Such a mistake is ${KINDS}. Our cost model counts a mistake only as the work it loses, which understates what one costs, so in that case give β a higher value still.`,
        ]
      : []),
    'Whatever the work can find again by re-reading files, checking git or opening a page, it gets back after a compaction, so that adds little to β; count what would be hard to find again.',
    "If the current task isn't finished yet but only a few requests remain to finish it, give β for those requests, which still draw on this context, rather than for what follows: compacting once the task is finished means the summary only has to cover finished work.",
    'If the work is all finished, with nothing about it left open, or what comes next only reports a result or starts something new, β is close to 0, since the summary carries all it needs. Open items the user may take up next keep it nearer the average.',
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

// Beside each beta, the size from which the cost model compacts: the smallest size,
// to the thousand, at which `betaBreakEven` passes it. Past the last row,
// it compacts from `last`, whatever beta.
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

const COMPACTING = `Compacting replaces the conversation with a model-generated summary of about 5k tokens.
It also keeps your last reply, with the few messages before it, word for word, so a next step written there survives.
The system prompt and tools stay cached. On top of the summary, Claude Code reloads the instruction files, the skills used so far and up to five recently read or edited files, all written to the cache again.
Compacting takes about a minute, which holds up the next turn if the user is waiting on it.`

const OPENING =
  'This request comes from the sparkjoy plugin, not from the user, and a program reads your answer.'

const POWER =
  "Our cost model assumes the work a request gets done is proportional to its context's size raised to the power β. Doubling the context makes a request 2^β times as effective: at β = 0.5, a request with 250k of context gets half as much done as one with 1M, and at β = 0, a request gets as much done at any size."

const UNDERSTATED =
  'our cost model counts a mistake only as the work it loses, which understates what one costs'

// Where beta-risk.ts says to look for that chance of a mistake.
const HANDOVER =
  "Where your last reply hands over a result or a proposal, the user's next message often questions one of its choices, asks to change one, or asks for the same change in a similar case. That work needs the reasons behind those choices, such as what a review or test found, which alternatives were rejected and why, and what the user asked for along the way. Your last reply survives word for word, but those reasons survive only where the reply itself, a commit, a page or a file states them, and changing a choice without knowing its reasons can bring back the problem it solved."

// The drafts that reshape the lead as a whole, at `now` with `threshold`, and
// `risk`, which is `steps` with HANDOVER after its first case.
function shape(
  arm:
    | 'sections'
    | 'steps'
    | 'risk'
    | 'unused'
    | 'plain'
    | 'plain-levels'
    | 'plain-mix'
    | 'terse'
    | 'minimal',
  now: string,
  threshold: string,
) {
  const rule = `At ${now}, for a session that is average in everything but β, our cost model says to compact when \`β < ${threshold}\`, and to keep otherwise.`
  const answer = `Answer with nothing but one JSON object that matches this schema:\n\n${SCHEMA(false)}`
  if (arm === 'plain')
    return `This message is from the sparkjoy plugin, not the user, and a program reads your reply. Your turn just ended with ${now} tokens of context. Decide whether to compact the session now.

Compacting replaces the conversation history with a model-generated summary of about 5k tokens. It keeps your last reply and the few messages before it word for word, so any next step written there survives. Your system prompt and tools remain, and Claude Code reloads instruction files, skills loaded so far, and up to five recently read or edited files. Compacting takes about a minute, which delays the next turn if the user is waiting.

Work through these steps, then answer:

1. State what comes next (\`next\`): the work you can reasonably foresee from here. If the current task still needs a few requests to finish, focus on those remaining requests rather than on what might follow. Waiting until the task finishes lets compaction summarize finished work.

2. Estimate \`beta\` (β) for that work. In sparkjoy's cost model, how much work a request gets done is proportional to context size raised to the power β, so doubling the context makes a request 2^β times as effective. At β = 0, context size makes no difference. At β = 0.5, a request with 250k tokens gets half as much done as one with 1M. Across sessions, we expect β to average about 0.5, typically between 0 and 3.

   Check these cases in order and take the first that fits:
   - There is a significant chance that compacting now leads to a substantive mistake because the summary drops something you need: a wrong edit or result, a missed decision or constraint, or heading down the wrong path, not just having to re-read a file or check git. In that case, β is likely above 1, and potentially much higher, because the cost model counts lost context only as slower progress, which understates what a mistake costs.

     This risk is easy to miss when your last reply hands over a result or proposal. Users often follow up by questioning one of its choices, asking to change it, or asking for the same change in a similar case. Doing that safely requires the reasons behind those choices: what a review or test found, which alternatives were rejected and why, and what the user asked for along the way. Your last reply survives word for word, but those reasons survive only if they are recorded in the reply, a commit, a file, or a page. Without them, changing a choice can bring back the problem it solved.
   - The upcoming work is complex and depends on conversation details a summary drops: exact tool or test output, earlier attempts that failed, what the user objected to and why, or a design or fix still taking shape. Iterating with the user on something you just showed them, or continuing a half-done fix, design, or investigation, relies on that detail. After compacting, you have to re-read or re-run what you can and lose the rest. That puts β well above the 0.5 average, often near 1.
   - Everything is finished with nothing left open, or the next step only reports a result or starts something new. The summary has everything you need, so β is close to 0.
   - Otherwise, β is near the 0.5 average. Finished work that leaves open items the user may pick up next falls between 0 and the average, depending on how much unrecorded conversation context those items still need.

   Count only the context you will actually need and cannot easily reconstruct. Material you can recover by re-reading files, checking git, or opening a page adds little to β. If a large share of the context belongs to earlier tasks you won't need for the work ahead, compacting drops mostly unused history, which also lowers β. Even if most of the context is recoverable or from unrelated earlier tasks, β still stays above 1 when losing a small unrecorded detail leaves a significant chance of a substantive mistake.

3. Apply the rule (\`compact\`). At ${now} tokens, for a session that is average in everything except β, the cost model says to compact when \`β < ${threshold}\` and keep otherwise.

4. Explain your decision (\`reason\`) in one short line.

Reply with only one JSON object matching this schema:\n\n${SCHEMA(false)}`
  if (arm === 'plain-levels')
    return `This message is from the sparkjoy plugin, not the user, and a program reads your reply. Your turn just ended with ${now} tokens of context. Decide whether to compact the session now.

Compacting replaces the conversation history with a model-generated summary of about 5k tokens. It keeps your last reply and the few messages before it word for word, so any next step written there survives. Your system prompt and tools remain, and Claude Code reloads instruction files, skills loaded so far, and up to five recently read or edited files. Compacting takes about a minute, which delays the next turn if the user is waiting.

Work through these steps, then answer:

1. State what comes next (\`next\`): the work you can reasonably foresee from here. If the current task still needs a few requests to finish, focus on those remaining requests rather than on what might follow. Waiting until the task finishes lets compaction summarize finished work.

2. Estimate \`beta\` (β) for that work. In sparkjoy's cost model, how much work a request gets done is proportional to context size raised to the power β, so doubling the context makes a request 2^β times as effective. At β = 0, context size makes no difference. At β = 0.5, a request with 250k tokens gets half as much done as one with 1M. Across sessions, we expect β to average about 0.5, typically between 0 and 3.

   Place the work ahead at one of these typical β values, or between two:

   | β | Work ahead |
   | --- | --- |
   | 0 | Everything is finished with nothing left open, or the next step starts something new. The summary has everything you need. |
   | 0.25 | Follow-ups or open items that rest on files, commits, or a page, such as reporting a result, merging, or a routine next step. |
   | 0.5 | The same task continues, drawing occasionally on details from this conversation. This is the average across sessions. |
   | 0.75 | Complex work continues and depends on conversation details a summary drops: exact tool or test output, earlier attempts that failed, or what the user objected to and why. |
   | 1 | Iterating with the user on something you just showed them, or continuing a half-done fix, design, or investigation. |
   | 2 to 3 | Progress needs a material share of this context that cannot easily be reconstructed, rather than files you can just re-read. Or compacting now carries a significant chance of a substantive mistake because the summary drops something you need: a wrong edit or result, a missed decision or constraint, or heading down the wrong path. |

   Check for substantive mistake risk even when the work ahead otherwise fits a lower point on the scale. Having to re-read a file or check git does not count. When that risk is significant, β is likely 2 to 3, and potentially higher, because the cost model counts lost context only as slower progress, which understates what a mistake costs.

   This risk is easy to miss when your last reply hands over a result or proposal. Users often follow up by questioning one of its choices, asking to change it, or asking for the same change in a similar case. Doing that safely requires the reasons behind those choices: what a review or test found, which alternatives were rejected and why, and what the user asked for along the way. Your last reply survives word for word, but those reasons survive only if they are recorded in the reply, a commit, a file, or a page. Without them, changing a choice can bring back the problem it solved.

   Count only the context you will actually need and cannot easily reconstruct. Material you can recover by re-reading files, checking git, or opening a page adds little to β. If a large share of the context belongs to earlier tasks you won't need for the work ahead, compacting drops mostly unused history, which also lowers β. Even if most of the context is recoverable or from unrelated earlier tasks, β still stays above 1 when losing a small unrecorded detail leaves a significant chance of a substantive mistake.

3. Apply the rule (\`compact\`). At ${now} tokens, for a session that is average in everything except β, the cost model says to compact when \`β < ${threshold}\` and keep otherwise.

4. Explain your decision (\`reason\`) in one short line.

Reply with only one JSON object matching this schema:\n\n${SCHEMA(false)}`
  if (arm === 'plain-mix')
    return `This message is from the sparkjoy plugin, not the user, and a program reads your reply. Your turn just ended with ${now} tokens of context. Decide whether to compact the session now.

Compacting replaces the conversation history with a model-generated summary of about 5k tokens. It keeps your last reply and the few messages before it word for word, so any next step written there survives. Your system prompt and tools remain, and Claude Code reloads instruction files, skills loaded so far, and up to five recently read or edited files. Compacting takes about a minute, which delays the next turn if the user is waiting.

Work through these steps, then answer:

1. State what comes next (\`next\`): the work you can reasonably foresee from here. If the current task still needs a few requests to finish, focus on those remaining requests rather than on what might follow. Waiting until the task finishes lets compaction summarize finished work.

2. Estimate \`beta\` (β) for that work. In sparkjoy's cost model, how much work a request gets done is proportional to context size raised to the power β, so doubling the context makes a request 2^β times as effective. At β = 0, context size makes no difference. At β = 0.5, a request with 250k tokens gets half as much done as one with 1M. Across sessions, we expect about three quarters of the work to gain little from a larger context, with β near 0.25, and a quarter to gain a lot, with β near 1.25. That averages 0.5, and β is typically between 0 and 3.

   Check these cases in order and take the first that fits:
   - There is a significant chance that compacting now leads to a substantive mistake because the summary drops something you need: a wrong edit or result, a missed decision or constraint, or heading down the wrong path, not just having to re-read a file or check git. In that case, β is likely above 1, and potentially much higher, because the cost model counts lost context only as slower progress, which understates what a mistake costs.

     This risk is easy to miss when your last reply hands over a result or proposal. Users often follow up by questioning one of its choices, asking to change it, or asking for the same change in a similar case. Doing that safely requires the reasons behind those choices: what a review or test found, which alternatives were rejected and why, and what the user asked for along the way. Your last reply survives word for word, but those reasons survive only if they are recorded in the reply, a commit, a file, or a page. Without them, changing a choice can bring back the problem it solved.
   - The upcoming work is complex and depends on conversation details a summary drops: exact tool or test output, earlier attempts that failed, what the user objected to and why, or a design or fix still taking shape. Iterating with the user on something you just showed them, or continuing a half-done fix, design, or investigation, relies on that detail. After compacting, you have to re-read or re-run what you can and lose the rest. That puts β well above the 0.5 average, often near 1.
   - Everything is finished with nothing left open, or the next step only reports a result or starts something new. The summary has everything you need, so β is close to 0.
   - Otherwise, β is near the 0.5 average. Finished work that leaves open items the user may pick up next falls between 0 and the average, depending on how much unrecorded conversation context those items still need.

   Count only the context you will actually need and cannot easily reconstruct. Material you can recover by re-reading files, checking git, or opening a page adds little to β. If a large share of the context belongs to earlier tasks you won't need for the work ahead, compacting drops mostly unused history, which also lowers β. Even if most of the context is recoverable or from unrelated earlier tasks, β still stays above 1 when losing a small unrecorded detail leaves a significant chance of a substantive mistake.

3. Apply the rule (\`compact\`). At ${now} tokens, for a session that is average in everything except β, the cost model says to compact when \`β < ${threshold}\` and keep otherwise.

4. Explain your decision (\`reason\`) in one short line.

Reply with only one JSON object matching this schema:\n\n${SCHEMA(false)}`
  if (arm === 'sections')
    return `${OPENING}
Your turn just ended, with ${now} tokens of context. Decide whether to compact the session now.

## What compacting does

${COMPACTING}

## What to estimate: beta (β)

β is how much the work ahead gets out of a larger context. ${POWER} We expect it to average about 0.5 across sessions, ranging from 0 to 3. Estimate it for the work you can reasonably foresee from here.

## What raises β

- Complicated work that draws on this context. ${DETAIL} So β is higher midway through complicated work.
- A significant chance that, compacted now, the work makes ${MISTAKE}: ${KINDS}. Then β is likely above 1, potentially substantially so, since ${UNDERSTATED}.
- A task that isn't finished yet, with only a few requests left to finish it. Give β for those requests, which still draw on this context: compacting once the task is finished means the summary only has to cover finished work.

## What lowers β

- Work that is all finished, with nothing about it left open, or a next step that only reports a result or starts something new. Then β is close to 0, since the summary carries all it needs. Open items the user may take up next keep it nearer the average.
- What the work can find again by re-reading files, checking git or opening a page, which it gets back after a compaction. Count what would be hard to find again.
- A clean break in the work.

## The rule

${rule}

## Your answer

${answer}`
  if (arm === 'steps' || arm === 'risk' || arm === 'unused')
    return `${OPENING}
Your turn just ended, with ${now} tokens of context.

The goal of this request is to make the right decision on whether to compact the session now.
${COMPACTING}

Work through these steps, then answer.

1. **Say what comes next** (\`next\`): the work you can reasonably foresee from here.
2. **Estimate beta (β) for that work** (\`beta\`): how much it gets out of a larger context. ${POWER} We expect it to average about 0.5 across sessions, ranging from 0 to 3. Take the first of these that fits:
   - Compacting now carries a significant chance that the work makes ${MISTAKE}: ${KINDS}. Then β is likely above 1, potentially substantially so, since ${UNDERSTATED}.${arm === 'risk' || arm === 'unused' ? ` ${HANDOVER}` : ''}
   - The current task isn't finished yet, but only a few requests remain to finish it. Give β for those requests, which still draw on this context: compacting once the task is finished means the summary only has to cover finished work.
   - The work is complicated and draws on this context. ${DETAIL} Then β is above the average.
   - The work is all finished, with nothing about it left open, or what comes next only reports a result or starts something new. Then β is close to 0, since the summary carries all it needs. Open items the user may take up next keep it nearer the average.
   - Otherwise β is near the average.

   Whatever the work can find again by re-reading files, checking git or opening a page, it gets back after a compaction, so that adds little to β; count what would be hard to find again.${arm === 'unused' ? ` ${UNUSED}` : ''}
3. **Apply the rule** (\`compact\`). ${rule}
4. **Say why** (\`reason\`), in one short line.

${answer}`
  if (arm === 'terse')
    return `${OPENING}
Your turn just ended, with ${now} tokens of context. Decide whether to compact the session now.

Compacting replaces the conversation with a summary of about 5k tokens, keeps your last reply and the few messages before it word for word, and reloads the instruction files, the skills used so far and up to five recently read or edited files. It takes about a minute, which holds up the next turn if the user is waiting on it.

**Estimate beta (β)**: how much the work you can foresee from here gets out of a larger context. Doubling the context makes a request 2^β times as effective, so at β = 0.5 a request with 250k of context gets half as much done as one with 1M. We expect β to average about 0.5, ranging from 0 to 3.

- It is higher midway through complicated work that needs detail a summary drops: exact output, what was tried and failed, what the user objected to and why, a design or fix still taking shape.
- It is likely above 1, potentially substantially so, if compacting now carries a significant chance of a substantive mistake, such as a wrong edit, a missed decision or heading in the wrong direction, since ${UNDERSTATED}.
- If the current task isn't finished but only a few requests remain to finish it, give β for those requests.
- It is close to 0 if the work is all finished with nothing left open, or what comes next only reports a result or starts something new.
- What re-reading files or checking git recovers adds little.

${rule}

${answer}`
  return `${OPENING}
Your turn just ended with ${now} tokens of context. Decide whether to compact the session now into a summary of about 5k tokens.

Estimate beta (β): doubling the context makes the work ahead 2^β times as effective. It averages about 0.5. It is near 0 when the work is all finished or what comes next is new, higher in complicated work that needs detail a summary drops, and above 1 if compacting now risks a substantive mistake.

At ${now}, compact when \`β < ${threshold}\`.

Answer with only this JSON: {"next": "<what comes next>", "beta": <number>, "compact": <true or false>, "reason": "<one short line>"}`
}

export function draft(
  arm: Arm,
  tokens: number,
  idleMinutes: number | undefined,
  figures: Figures,
  lean = 0,
  // The last threshold: the cost model compacts there whatever beta, as in the cost
  // model, whose thresholds run up to AUTO in model/fit.py.
  last = 965_000,
) {
  if (idleMinutes !== undefined) return current(tokens, idleMinutes, figures)
  const now = thousands(tokens)
  const threshold = betaThreshold(tokens, figures, lean, last).toFixed(2)
  if (
    arm === 'sections' ||
    arm === 'steps' ||
    arm === 'risk' ||
    arm === 'unused' ||
    arm === 'plain' ||
    arm === 'plain-levels' ||
    arm === 'plain-mix' ||
    arm === 'terse' ||
    arm === 'minimal'
  )
    return shape(arm, now, threshold)
  const veto = arm === 'veto'
  const estimate = veto
    ? `**The two most important estimates are about the work ahead:**

- **mistake_risk**: whether compacting now carries a significant chance that the work makes ${MISTAKE}: ${KINDS}.
- **beta** (β): how much the work ahead gets out of a larger context.`
    : '**The most important estimate is beta (β): how much the work ahead gets out of a larger context.**'
  const list = `Some considerations in estimating β:

${considerations(arm === 'mix' ? MIX : AVERAGE, !veto)}${arm === 'levels' ? `\n\n${LEVELS}` : ''}`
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
${COMPACTING}

${estimate}

Our cost model assumes the work a request gets done is proportional to its context's size raised to the power β. Doubling the context makes a request 2^β times as effective: at β = 0.5, a request with 250k of context gets half as much done as one with 1M, and at β = 0, a request gets as much done at any size. Estimate β for the work you can reasonably foresee from here.${arm === 'retained' ? `\n\n${retained(tokens, figures)}` : ''}

${list}${rule}

Answer with nothing but one JSON object that matches this schema:

${SCHEMA(veto)}`
}
