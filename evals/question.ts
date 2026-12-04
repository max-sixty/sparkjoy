// Prints the question a checkout of sparkjoy asks, for one case, so the evals
// and the README's copies of the question show exactly what the plugin asks.
//
//   bun evals/question.ts <file> <tokens> [--idle <minutes> | --mid-turn] [--instructions <text>] [--compacts-at <tokens>] < reply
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
// size), `compactsAt`, `idleMinutes`, `figures`, `instructions`, `bias`
// (`lean` in older checkouts), `harness`, `window`, `threshold` and
// `midTurn`, so a checkout whose question takes fewer of them is called with
// just those.
// `figures`, `bias`, `harness` and `threshold` are left out, so the question
// is Claude Code's and states the figures in `AUTHOR`, which come from my
// sessions, as the cases do, with no bias, and the threshold they give.
// `compactsAt`, where the session compacts at the end of its context window,
// is 967k unless told otherwise: the end of a 1M model's window while
// sparkjoy is on, and where every case's session compacted. A turn end's
// threshold takes the 1M window, and an idle session's takes `compactsAt` as
// its `window`, as the plugin does.

import { existsSync, readFileSync, unlinkSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { parseArgs } from 'node:util'

const {
  positionals: [file, tokens],
  values: {
    idle,
    'mid-turn': midTurn,
    instructions,
    bounds,
    'compacts-at': compactsAt,
  },
} = parseArgs({
  allowPositionals: true,
  options: {
    idle: { type: 'string' },
    'mid-turn': { type: 'boolean', default: false },
    instructions: { type: 'string' },
    bounds: { type: 'boolean' },
    'compacts-at': { type: 'string', default: '967000' },
  },
})
const isDecision = /^export function question\b/m.test(readFileSync(file, 'utf8'))
const decisionPath = isDecision ? resolve(file) : resolve(dirname(file), 'decision.ts')
const loaded = existsSync(decisionPath)
  ? await import(decisionPath)
  : await fromRegister(file)
const { question } = loaded

async function fromRegister(path: string) {
  const copy = resolve(dirname(path), `.question-${process.pid}.ts`)
  writeFileSync(copy, `${readFileSync(path, 'utf8')}\nexport { question }\n`)
  return await import(copy).finally(() => unlinkSync(copy))
}

// With --bounds, the sizes from which the checkout asks at all, as JSON, with
// the figures in `AUTHOR` and no bias: `turnEnd`, the least context at which
// it asks at a turn end on a 1M window (`firstAsked`), and `idle`, where it
// asks an idle session from with the session compacting at `compactsAt`
// (`idleStart`), each the window where it asks at none short of it. evals/run.py asks this only of the checkout it runs from,
// whose hooks/decision.ts exports both.
if (bounds) {
  const { AUTHOR, WINDOW, firstAsked, idleStart } = loaded
  process.stdout.write(
    JSON.stringify({
      turnEnd: firstAsked(() => AUTHOR) ?? WINDOW,
      idle: idleStart(AUTHOR, 0, Number(compactsAt)) ?? WINDOW,
    }),
  )
  process.exit(0)
}

// The names of `question()`'s parameters, read from its source: each item of
// its parameter list, split at the commas outside a default's own brackets,
// since a default such as `threshold`'s calls functions.
function parameters(source: string) {
  const names: string[] = []
  let depth = 0
  let item = ''
  for (const char of source.slice(source.indexOf('(') + 1)) {
    if (depth === 0 && (char === ',' || char === ')')) {
      names.push(item.trim().split(/[\s:=?]/)[0]!)
      item = ''
      if (char === ')') break
      continue
    }
    if ('([{'.includes(char)) depth++
    if (')]}'.includes(char)) depth--
    item += char
  }
  return names.filter(name => name !== '')
}

const names = parameters(question.toString())
const values: Record<string, unknown> = {
  reply: await Bun.stdin.text(),
  tokens: Number(tokens),
  compactsAt: Number(compactsAt),
  idleMinutes: idle === undefined ? undefined : Number(idle),
  figures: undefined,
  instructions,
  bias: undefined,
  lean: undefined,
  harness: undefined,
  window: idle === undefined ? undefined : Number(compactsAt),
  threshold: undefined,
  midTurn,
}
const unknown = names.filter(name => !(name in values))
if (unknown.length > 0)
  throw new Error(`question() takes parameters this script doesn't know: ${unknown}`)
process.stdout.write(question(...names.map(name => values[name])))
