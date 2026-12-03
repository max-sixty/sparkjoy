// Prints the question a checkout of sparkjoy asks, for one case, so the evals
// and the README's copies of the question show exactly what the plugin asks.
//
//   bun evals/question.ts <checkout>/hooks/register.ts <tokens> [--idle <minutes>] [--instructions <text>] [--compacts-at <tokens>] < reply
//
// Current checkouts export `question()` from hooks/decision.ts, while older
// checkouts define it unexported inside hooks/register.ts. To handle both
// uniformly, this imports a copy of register.ts that re-exports `question()`,
// written beside the original so relative imports resolve, and removed once
// imported. It passes each parameter by name: `reply`, `tokens` (the context's
// size), `compactsAt`, `idleMinutes`, `figures`, `instructions`, `lean`,
// `harness`, `window` and `threshold`, so a checkout whose question takes
// fewer of them is called with just those. `figures`, `lean`, `harness`,
// `window` and `threshold` are left out, so the question is Claude Code's on
// a 1M window and states the figures in `AUTHOR`, which come from my
// sessions, as the cases do, with no lean, and the threshold they give.
// `compactsAt`, where the question says Claude Code compacts on its own, is
// 967k unless told otherwise: where it compacts a 1M model while sparkjoy is
// on, and where it compacted every case's session.

import { readFileSync, unlinkSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { parseArgs } from 'node:util'

const {
  positionals: [registerPath, tokens],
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
const source = readFileSync(registerPath, 'utf8')
// A checkout from before the plugin's figures has no AUTHOR; newer ones import it from hooks/decision.ts.
const has = (name: string) =>
  new RegExp(`^const ${name}\\b|\\b${name}\\b(?=[^}]*} from)`, 'm').test(source)
const copy = resolve(dirname(registerPath), `.question-${process.pid}.ts`)
writeFileSync(
  copy,
  `${source}
export { question }
export const BOUNDS = {
  turnEnd: ${has('firstAsked') ? 'firstAsked(() => AUTHOR) ?? WINDOW' : has('AUTHOR') ? 'AUTHOR.FLOOR' : 'null'},
  idle: ${has('AUTHOR') ? 'AUTHOR.IDLE_FLOOR' : 'null'},
}
`,
)
const { question, BOUNDS } = await import(copy).finally(() => unlinkSync(copy))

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
