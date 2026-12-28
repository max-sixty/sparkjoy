// sparkjoy in a Pi Roam session, as Pi Roam builds and loads it: a real server
// and session worker, with an agent on a faux model.

import assert from 'node:assert/strict'
import { after, afterEach, before, beforeEach, it } from 'node:test'
import { fileURLToPath } from 'node:url'
import { BACKGROUND_CONTEXT as context } from '@earendil-works/pi-roam/v1'
import { makeThing, Things } from '@earendil-works/pi-roam/v1/server'
import {
  owner,
  TEST_MODEL_PROVIDER,
  type TestHarness,
  type TestServer,
  testHarness,
  testServer,
} from '@earendil-works/pi-roam/v1/testing'
import {
  CompactionEntry,
  fauxAssistantMessage,
  fauxText,
} from '@earendil-works/pi-roam/v1/worker'
import { type Mode, SettingsKind, VerdictEntry } from '../contract.ts'

const PLUGIN = fileURLToPath(new URL('../', import.meta.url))
const VERDICT = { next: 'a new task', beta: 0, compact: true, reason: 'all merged' }

let server: TestServer
let session: TestHarness
before(async () => {
  server = await testServer({ plugins: [PLUGIN, TEST_MODEL_PROVIDER] }, context)
})
beforeEach(async () => {
  session = await testHarness(server, { plugins: [PLUGIN] }, context)
})
afterEach(() => session?.close(context))
after(() => server?.close(context))

// Gives the session's workspace settings of its own, over the whole Pi's.
async function override(mode: Mode) {
  const { person } = await owner(server, context)
  const { thing } = await server.host.root(
    async ctx =>
      makeThing(
        await ctx.get(Things, {}),
        SettingsKind,
        {
          workspace: session.workspace,
          name: 'sparkjoy',
          input: { mode },
          by: { kind: 'person', person },
        },
        ctx,
      ),
    context,
  )
  await session.held(thing, held => held.granted.has('read'), context)
}

// Two turns, the second ending where a check is worthwhile, and what they left:
// which requests were checks, the verdicts shown, and whether it compacted.
async function work() {
  const checks: boolean[] = []
  const answer = (text: string) => (request: { messages: readonly unknown[] }) => {
    const last = JSON.stringify(request.messages.at(-1))
    checks.push(last.includes('This message is from the sparkjoy plugin'))
    return fauxAssistantMessage([fauxText(text)])
  }
  session.respond([
    answer('Read the first log.'),
    answer('Read the second, and merged the fixes.'),
    answer(JSON.stringify(VERDICT)),
    answer('The user shared a log, and its fixes are merged.'),
  ])

  const { durable } = await session.harness(context)
  const root = await durable.root(context)
  // The faux model's window is 128k, where Durable's own compaction starts
  // below the size that makes a check worthwhile.
  await root.configure({ compaction: { enabled: false } }, context)

  // About 45k tokens, too few for a check, then 60k more.
  await session.ask('Read this log. '.repeat(12_000), context)
  await session.ask('Read this log. '.repeat(16_000), context)
  await root.waitForIdle(context)

  const { items } = await durable.commit(
    tx => tx.scanEntries({ conversationId: root.id, order: 'ascending' }, 100),
    context,
  )
  assert.deepEqual(session.errors, [])
  return {
    checks,
    lines: items.flatMap(entry => (VerdictEntry.is(entry) ? [entry.data.text] : [])),
    compacted: items.some(entry => CompactionEntry.is(entry)),
  }
}

it('checks at a turn end, shows the verdict, and compacts where it says to', async () => {
  const { checks, lines, compacted } = await work()
  assert.deepEqual(checks, [false, false, true, false])
  assert.equal(lines.length, 1)
  assert.match(lines[0]!, /^Compacting at \d+k tokens · all merged · value of context/)
  assert.ok(compacted)
})

it('shows the verdict without compacting in a workspace set to classify', async () => {
  await override('classify')
  const { checks, lines, compacted } = await work()
  assert.deepEqual(checks, [false, false, true])
  assert.match(lines[0]!, /^Would compact at \d+k tokens · all merged/)
  assert.ok(!compacted)
})

it('runs no check in a workspace set to off', async () => {
  await override('off')
  const { checks, lines } = await work()
  assert.deepEqual(checks, [false, false])
  assert.deepEqual(lines, [])
})
