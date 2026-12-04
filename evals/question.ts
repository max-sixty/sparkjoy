// Prints the question a checkout of sparkjoy asks, for one case, so the evals
// and the README's copies of the question show exactly what the plugin asks.
//
//   bun evals/question.ts <file> <tokens> [--idle <minutes>] [--instructions <text>] [--compacts-at <tokens>] < reply
//
// <file> is a checkout's hooks/register.ts, or a file that exports
// `question()` itself, such as a scratch copy of hooks/decision.ts with a
// variant of the question. Checkouts since Pi support export `question()` and
// the figures from hooks/decision.ts, which imports nothing, so bun loads it
// as it is, and loads a scratch copy of it the same way; the hooks module
// beside it may not load outside Claude Code. Older checkouts
// define `question()` unexported inside hooks/register.ts, so for those this
// imports a copy of register.ts that re-exports it, written beside the
// original so relative imports resolve, and removed once imported. It passes
// each parameter by name: `reply`, `tokens` (the context's
// size), `compactsAt`, `idleMinutes`, `figures`, `instructions`, `lean`,
// `harness`, `window` and `threshold`, so a checkout whose question takes
// fewer of them is called with just those. `figures`, `lean`, `harness`,
// `window` and `threshold` are left out, so the question is Claude Code's on
// a 1M window and states the figures in `AUTHOR`, which come from my
// sessions, as the cases do, with no lean, and the threshold they give.
// `compactsAt`, where the question says the session compacts at the end of its
// context window, is 967k unless told otherwise: the end of a 1M model's
// window while sparkjoy is on, and where every case's session compacted.

import { existsSync, readFileSync, unlinkSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { parseArgs } from 'node:util'

const {
  positionals: [file, tokens],
  values: { idle, instructions, bounds, 'compacts-at': compactsAt },
} = parseArgs({
  allowPositionals: true,
  options: {
    idle: { type: 'string' },
    instructions: { type: 'string' },
    bounds: { type: 'boolean' },
    'compacts-at': { type: 'string', default: '967000' },
  },
})
const isDecision = /^export function question\b/m.test(readFileSync(file, 'utf8'))
const decisionPath = isDecision ? resolve(file) : resolve(dirname(file), 'decision.ts')
const { question, BOUNDS } = existsSync(decisionPath)
  ? await fromDecision(decisionPath)
  : await fromRegister(file)

async function fromDecision(path: string) {
  const { question, AUTHOR, WINDOW, firstAsked } = await import(path)
  return {
    question,
    BOUNDS: {
      turnEnd: firstAsked ? (firstAsked(() => AUTHOR) ?? WINDOW) : AUTHOR.FLOOR,
      idle: AUTHOR.IDLE_FLOOR,
    },
  }
}

// A checkout from before the plugin's figures has no AUTHOR.
async function fromRegister(path: string) {
  const source = readFileSync(path, 'utf8')
  const hasAuthor = /^const AUTHOR\b/m.test(source)
  const copy = resolve(dirname(path), `.question-${process.pid}.ts`)
  writeFileSync(
    copy,
    `${source}
export { question }
export const BOUNDS = {
  turnEnd: ${hasAuthor ? 'AUTHOR.FLOOR' : 'null'},
  idle: ${hasAuthor ? 'AUTHOR.IDLE_FLOOR' : 'null'},
}
`,
  )
  return await import(copy).finally(() => unlinkSync(copy))
}

// With --bounds, the sizes from which the checkout asks at all, as JSON, with
// the figures in `AUTHOR`, no lean and a 1M window: `turnEnd`, the least
// context at which it asks at a turn end (`firstAsked`, or the window where it
// asks at none short of it), or its floor in a checkout from before that, and
// `idle`, its floor in an idle session. A bound the checkout doesn't have is
// null.
if (bounds) {
  process.stdout.write(JSON.stringify(BOUNDS))
  process.exit(0)
}

const params = /^function question\(([^)]*)\)/.exec(question.toString())![1]
const names = params.split(',').map(p => p.trim().split(/[\s:=?]/)[0])
const values: Record<string, unknown> = {
  reply: await Bun.stdin.text(),
  tokens: Number(tokens),
  compactsAt: Number(compactsAt),
  idleMinutes: idle === undefined ? undefined : Number(idle),
  figures: undefined,
  instructions,
  lean: undefined,
  harness: undefined,
  window: undefined,
  threshold: undefined,
}
const unknown = names.filter(name => !(name in values))
if (unknown.length > 0)
  throw new Error(`question() takes parameters this script doesn't know: ${unknown}`)
process.stdout.write(question(...names.map(name => values[name])))
