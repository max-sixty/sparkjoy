import { sharpen } from './sharp.ts'

// The `combined` variant (sharp.ts). evals/question.ts exports `question` from a
// copy of this file, and fails on a file that already exports it.
// oxlint-disable-next-line no-unused-vars
function question(tokens: number, idleMinutes?: number) {
  return sharpen(['no-average', 'commit', 'work-not-size'], tokens, idleMinutes)
}
