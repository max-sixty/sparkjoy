import { sharpen } from './sharp.ts'

// The `ends-meaning` variant (sharp.ts). evals/question.ts exports `question` from a
// copy of this file, and fails on a file that already exports it.
// oxlint-disable-next-line no-unused-vars
function question(tokens: number, idleMinutes?: number) {
  return sharpen(['ends-meaning'], tokens, idleMinutes)
}
