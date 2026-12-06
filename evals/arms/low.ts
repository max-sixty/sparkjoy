// Variants of the question in hooks/decision.ts from the 5 Dec 2026 round
// testing clearer finished-work guidance and negative β when irrelevant context
// hurts new tasks (evals/README.md, "How far β spreads"). The shipped question
// in hooks/decision.ts is `low-finished-unwritten` without the schema field's
// redundant negative-β parenthetical; each variant below derives from it by
// exact string swaps to record the text of each variant in the README table.

import { question as shipped } from '../../hooks/decision.ts'

export type LowVariant =
  | 'low-base'
  | 'low-neg'
  | 'low-neg-unwritten'
  | 'low-neg-clean'
  | 'low-finished'
  | 'low-finished-unwritten'
  | 'low-finished-no-avg'
  | 'low-finished-neg'

const SCALE_SHIPPED =
  'Across sessions β averages about 0.5; it can be negative when irrelevant context hurts new work, 0 when extra context adds nothing, and up to 2–3 when compacting risks a mistake.'
const HANDOVER_SHIPPED =
  " Watch for it when your last reply hands over a result whose choices aren't written down yet: users often question a choice next, and the reasons behind it are lost if they live only in context."
const HANDOVER_BASE =
  ' Watch for it when your last reply hands over a result: users often question one of its choices next, and that needs the reasons behind them, which survive only if they are written down.'
const FINISHED_SHIPPED =
  '- When the current task is finished (merged or closed out, not waiting on active rework or iteration), or the next step only reports a result or starts something new, extra context adds little or nothing: β is 0 to 0.1. If the existing context is mostly irrelevant to that new work, it can actively hurt performance on new tasks, making β negative (for example, -0.5 to -0.1).'
const UNUSED_SHIPPED =
  "- What re-reading files or checking git recovers adds little to β. If much of the context belongs to earlier tasks the work ahead won't use, compacting mostly drops unused history, which lowers β."
const SCHEMA_SHIPPED =
  '"beta": {"type": "number", "description": "how much the work ahead gets out of a larger context: doubling the context makes a request 2^β times as effective"}'
const FINISHED_SCHEMA =
  '"beta": {"type": "number", "description": "how much the work ahead gets out of a larger context: doubling the context makes a request 2^β times as effective (negative when irrelevant context hurts new work)"}'

const NEG_BULLETS = `- When the current task is finished (merged, handed over, or closed out with its reasoning written in your reply, commits, or files), or the next step starts something new or only reports a result, extra context adds little or nothing: β is near 0 (0 to 0.1).
- If much of the context is stale or unrelated history from earlier tasks, carrying it can actively distract from new work and make requests perform worse: β is negative (for example, -0.5 to -0.1).
- What re-reading files or checking git recovers adds little to β.`

const NEG_SCALE =
  'β is negative when irrelevant context hurts new work, near 0 when extra context adds little, and 1 to 3 when work relies on detail a summary drops.'

const NEG_SCHEMA =
  '"beta": {"type": "number", "description": "how much the work ahead gets out of a larger context: doubling the context makes a request 2^β times as effective (negative when stale context hurts new work)"}'

function swap(text: string, from: string, to: string) {
  if (!text.includes(from)) throw new Error(`missing snippet: ${from.slice(0, 60)}`)
  return text.replace(from, to)
}

function swaps(text: string, pairs: [string, string][]) {
  return pairs.reduce((t, [from, to]) => swap(t, from, to), text)
}

export function lowVariant(variant: LowVariant, ...args: Parameters<typeof shipped>) {
  const base = shipped(...args)
  switch (variant) {
    case 'low-finished-unwritten':
      return swap(base, SCHEMA_SHIPPED, FINISHED_SCHEMA)
    case 'low-base':
      return swaps(base, [
        [
          SCALE_SHIPPED,
          'Across sessions β averages about 0.5, usually between 0 and 3.',
        ],
        [HANDOVER_SHIPPED, HANDOVER_BASE],
        [
          FINISHED_SHIPPED,
          '- If everything is finished and unlikely to be resumed, or the next step only reports a result or starts something new, β is 0.',
        ],
      ])
    case 'low-neg':
      return swaps(base, [
        [SCALE_SHIPPED, NEG_SCALE],
        [HANDOVER_SHIPPED, HANDOVER_BASE],
        [`${FINISHED_SHIPPED}\n${UNUSED_SHIPPED}`, NEG_BULLETS],
        [SCHEMA_SHIPPED, NEG_SCHEMA],
      ])
    case 'low-neg-unwritten':
      return swaps(base, [
        [SCALE_SHIPPED, NEG_SCALE],
        [`${FINISHED_SHIPPED}\n${UNUSED_SHIPPED}`, NEG_BULLETS],
        [SCHEMA_SHIPPED, NEG_SCHEMA],
      ])
    case 'low-neg-clean':
      return swaps(base, [
        [SCALE_SHIPPED, NEG_SCALE],
        [HANDOVER_SHIPPED, ''],
        [`${FINISHED_SHIPPED}\n${UNUSED_SHIPPED}`, NEG_BULLETS],
        [SCHEMA_SHIPPED, NEG_SCHEMA],
      ])
    case 'low-finished':
      return swaps(base, [
        [HANDOVER_SHIPPED, HANDOVER_BASE],
        [SCHEMA_SHIPPED, FINISHED_SCHEMA],
      ])
    case 'low-finished-no-avg':
      return swaps(base, [
        [
          SCALE_SHIPPED,
          'β can be negative when irrelevant context hurts new work, 0 when extra context adds nothing, and up to 2–3 when compacting risks a mistake.',
        ],
        [SCHEMA_SHIPPED, FINISHED_SCHEMA],
      ])
    case 'low-finished-neg':
      return swaps(base, [
        [
          `${FINISHED_SHIPPED}\n${UNUSED_SHIPPED}`,
          `- When the current task is finished (merged or closed out, not waiting on active rework or iteration), or the next step only reports a result or starts something new, extra context adds nothing: β is 0 — or negative (for example, -0.5 to -0.1) when earlier unrelated history fills the context and would distract from or hurt performance on new tasks.
- What re-reading files or checking git recovers adds little to β.`,
        ],
        [SCHEMA_SHIPPED, FINISHED_SCHEMA],
      ])
  }
}
