// Variants of the question in hooks/decision.ts that aim to spread Claude's β
// toward the values the work ahead calls for, for a round of the evals that
// compares them with that question. Claude's β at the cases bunches between
// 0.1 and 1.5 whatever the work, and its β at a finished piece of work rises
// with the threshold the question states. evals/README.md ("How far β
// spreads") gives the round's results. Each file beside this one
// named `sharp-*.ts` renders one variant for `evals/run.py --question-from`,
// which labels its runs with the file's name:
//
//   sharp-base.ts           the question unchanged
//   sharp-no-average.ts     without the sentence that β averages about 0.5,
//                           an assumption of the cost model that no session
//                           measured
//   sharp-work-not-size.ts  with a paragraph saying β belongs to the work and
//                           not to the context's size, before the threshold
//   sharp-commit.ts         with a paragraph asking for the β the reasons
//                           support rather than one hedged toward the middle
//   sharp-ends.ts           with the cases' values stated as numbers: 0 to
//                           0.1 for finished work, 1 or more for work that
//                           leans on detail, 2 or more where a mistake is likely
//   sharp-lost-first.ts     with a field before `beta` naming what compacting
//                           would drop that the work ahead needs
//   sharp-combined.ts       no-average, commit and work-not-size together
//
// A second round followed from the first, where every variant left β at
// about 0.3 at the finished pieces of work whose reasons said a summary
// carries what comes next:
//
//   sharp-no-handover.ts    without the sentence that a reply handing over a
//                           result is often questioned next, which puts every
//                           closeout at some risk of a mistake
//   sharp-loss-first.ts     with a field before `beta` asking how much less,
//                           in percent, a request right after compacting would
//                           get done, the claim β makes at this size
//   sharp-kinds.ts          with a field before `beta` naming which of four
//                           kinds the work ahead is, so code could give each
//                           kind its β
//   sharp-units-first.ts    with a field before `beta` asking how many units
//                           of progress a request makes right after compacting,
//                           against 100 with this context, from which code
//                           could derive β
//
// Each but sharp-combined differs from the question by its one change, made by
// replacing text in the question as it renders, so a change to that text
// makes the variant fail rather than ask something else.

import { question as current, thousands } from '../../hooks/decision.ts'

export type Change =
  | 'no-average'
  | 'work-not-size'
  | 'commit'
  | 'ends'
  | 'lost-first'
  | 'no-handover'
  | 'loss-first'
  | 'kinds'
  | 'units-first'

const COMMIT =
  'Give the β your reasons support rather than one hedged toward the middle. Where a summary carries what the work ahead needs, β is near 0; where that work leans on detail a summary drops, β is 1 or more. A β near 0.5 fits work that needs some of that detail now and then.'

const WORK_NOT_SIZE =
  "β describes the work ahead and doesn't change with the context's size, so the same work has the same β at 300k as at 800k. Estimate it from the work alone, before comparing it with the threshold below, which does rise with the size."

const LOST =
  '"lost": {"type": "string", "description": "what compacting now would drop that the work ahead needs, in a few words, or \\"nothing\\""},\n    '

const LOSS =
  '"loss": {"type": "number", "description": "how much less, in percent, a request right after compacting would get done than one with this context"},\n    '

const KINDS =
  '"kind": {"type": "string", "enum": ["finished", "recorded", "detail", "risk"], "description": "the work ahead: finished (done, or something new next); recorded (goes on from what files, git, a page or your last reply hold); detail (goes on drawing on detail only this conversation holds, such as exact output, failed attempts, objections, or a design taking shape); risk (a summary would likely lead to a substantive mistake)"},\n    '

const UNITS =
  '"units": {"type": "number", "description": "suppose the next request with this full context makes 100 units of useful progress: how many units the same request would make right after compacting, 100 if it would do the work equally well, counting re-reading and correcting mistakes"},\n    '

// `text` with `old` replaced by `replacement`, where `old` occurs exactly once.
function swap(text: string, old: string, replacement: string) {
  const at = text.indexOf(old)
  if (at < 0 || text.indexOf(old, at + 1) >= 0)
    throw new Error(`Expected one occurrence of: ${old}`)
  return text.slice(0, at) + replacement + text.slice(at + old.length)
}

function edit(text: string, change: Change, tokens: number) {
  const threshold = `\n\nAt ${thousands(tokens)}, for a session that is average`
  switch (change) {
    case 'no-average':
      return swap(
        text,
        ' Across sessions β averages about 0.5, usually between 0 and 3.',
        '',
      )
    case 'work-not-size':
      return swap(text, threshold, `\n\n${WORK_NOT_SIZE}${threshold}`)
    case 'commit':
      return swap(text, threshold, `\n\n${COMMIT}${threshold}`)
    case 'ends':
      return [
        [
          'That puts β above 1, potentially much higher, since',
          'That puts β at 2 or more, since',
        ],
        ['puts β well above 0.5, often near 1.', 'puts β at 1 or more.'],
        ['β is close to 0.', 'β is 0 to 0.1.'],
      ].reduce((t, [old, replacement]) => swap(t, old!, replacement!), text)
    case 'lost-first':
      return swap(
        swap(text, '"beta": {', `${LOST}"beta": {`),
        '"required": ["next", "beta",',
        '"required": ["next", "lost", "beta",',
      )
    case 'no-handover':
      return swap(
        text,
        ' Watch for it when your last reply hands over a result: users often question one of its choices next, and that needs the reasons behind them, which survive only if they are written down.',
        '',
      )
    case 'kinds':
      return swap(
        swap(text, '"beta": {', `${KINDS}"beta": {`),
        '"required": ["next", "beta",',
        '"required": ["next", "kind", "beta",',
      )
    case 'units-first':
      return swap(
        swap(text, '"beta": {', `${UNITS}"beta": {`),
        '"required": ["next", "beta",',
        '"required": ["next", "units", "beta",',
      )
    case 'loss-first':
      return swap(
        swap(text, '"beta": {', `${LOSS}"beta": {`),
        '"required": ["next", "beta",',
        '"required": ["next", "loss", "beta",',
      )
  }
}

export function sharpen(changes: Change[], tokens: number, idleMinutes?: number) {
  return changes.reduce(
    (text, change) => edit(text, change, tokens),
    current(tokens, idleMinutes),
  )
}
