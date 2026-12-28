// sparkjoy in a Pi Roam session, as Pi Roam builds and loads it: a real server
// and session worker, with an agent on a faux model.

import assert from 'node:assert/strict'
import { after, before, it } from 'node:test'
import { fileURLToPath } from 'node:url'
import { BACKGROUND_CONTEXT as context } from '@earendil-works/pi-roam/v1'
import {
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

const PLUGIN = fileURLToPath(new URL('../', import.meta.url))
const VERDICT = { next: 'a new task', beta: 0, compact: true, reason: 'all merged' }

let server: TestServer
let session: TestHarness
before(async () => {
  server = await testServer({ plugins: [PLUGIN, TEST_MODEL_PROVIDER] }, context)
  session = await testHarness(server, { plugins: [PLUGIN] }, context)
})
after(async () => {
  await session?.close(context)
  await server?.close(context)
})

it('checks at a turn end and compacts where the model says to', async () => {
  const asked: string[] = []
  const answer = (text: string) => (request: { messages: readonly unknown[] }) => {
    asked.push(JSON.stringify(request.messages.at(-1)))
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

  assert.deepEqual(
    asked.map(message => message.includes('This message is from the sparkjoy plugin')),
    [false, false, true, false],
  )
  const { entries } = await root.context(context)
  assert.ok(entries.some(entry => CompactionEntry.is(entry)))
  assert.deepEqual(session.errors, [])
})
