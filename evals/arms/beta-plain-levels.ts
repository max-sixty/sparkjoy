import { AUTHOR } from '../../hooks/decision.ts'
import { draft } from './drafts.ts'

// The `plain-levels` draft (drafts.ts). evals/question.ts exports `question` from a
// copy of this file, and fails on a file that already exports it.
// oxlint-disable-next-line no-unused-vars
function question(tokens: number, idleMinutes?: number) {
  return draft('plain-levels', tokens, idleMinutes, AUTHOR)
}
