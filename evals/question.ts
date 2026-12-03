// Prints the question a checkout of sparkjoy asks, for one case, so the evals
// and the README's copies of the question show exactly what the plugin asks.
//
//   bun evals/question.ts <file> <tokens> [--idle <minutes>] [--instructions <text>] [--compacts-at <tokens>] < reply
//
// <file> is a checkout's hooks/register.ts, or a file that exports
// `question()` itself, such as a scratch copy of hooks/decision.ts with a
// variant of the question. Current checkouts' register.ts imports `question()`
// from hooks/decision.ts, while older checkouts define it unexported inside
// register.ts. To handle all of these uniformly, this imports a copy of the
// file that exports `question()`, written beside the original so relative
// imports resolve, and removed once imported. It passes each parameter by
// name: `reply`, `tokens` (the context's size), `compactsAt`, `idleMinutes`,
// `figures`, `instructions`, `lean`, `harness`, `window` and `threshold`, so a
// checkout whose question takes fewer of them is called with just those.
// `figures`, `lean`, `harness`, `window` and `threshold` are left out, so the
// question is Claude Code's on a 1M window and states the figures in `AUTHOR`,
// which come from my sessions, as the cases do, with no lean, and the
// threshold they give. `compactsAt`, where the question says Claude Code
// compacts on its own, is 967k unless told otherwise: where it compacts a 1M
// model while sparkjoy is on, and where it compacted every case's session.

import { readFileSync, unlinkSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { parseArgs } from 'node:util'

const {
  positionals: [path, tokens],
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
const source = readFileSync(path, 'utf8')
// Whether the file defines `name` at top level, as hooks/decision.ts does, or
// imports it, as register.ts does. A checkout from before the plugin's figures
// has no AUTHOR.
const has = (name: string) =>
  new RegExp(
    `^(export )?(const|function) ${name}\\b|\\b${name}\\b(?=[^}]*} from)`,
    'm',
  ).test(source)
// A file that defines `question()` exported, as hooks/decision.ts does,
// already exports it.
const exported = /^export function question\b/m.test(source)
const copy = resolve(dirname(path), `.question-${process.pid}.ts`)
writeFileSync(
  copy,
  `${source}
${exported ? '' : 'export { question }'}
export const BOUNDS = {
  floor: ${has('AUTHOR') ? 'AUTHOR.FLOOR' : 'null'},
  idleFloor: ${has('AUTHOR') ? 'AUTHOR.IDLE_FLOOR' : 'null'},
}
`,
)
const { question, BOUNDS } = await import(copy).finally(() => unlinkSync(copy))

// With --bounds, the sizes from which the checkout asks at all, as JSON:
// `floor` at a turn end and `idleFloor` in an idle session. A bound the
// checkout doesn't have is null.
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
