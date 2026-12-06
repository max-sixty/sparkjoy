import { describe, expect, test } from 'bun:test'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { BACKGROUND_CONTEXT } from '@earendil-works/chord/context'
import type {
  Api,
  AssistantMessage,
  Model,
  SimpleStreamOptions,
  TranscriptContext,
  Usage,
} from '@earendil-works/pi-ai'
import { createModels, createProvider } from '@earendil-works/pi-ai/models'
import { createAssistantMessageEventStream } from '@earendil-works/pi-ai/utils/event-stream'
import {
  CompactionEntry,
  type CompactionSettings,
  createRegistry,
  Harness,
  LiveDoc,
  MemoryStorage,
  ProviderDoc,
  UsageDoc,
} from '@earendil-works/pi-durable'
import { openNodeJsonlStorage } from '@earendil-works/pi-durable/storage/jsonl/node'
import { createCodingTools } from '@earendil-works/pi-durable/tools'
import {
  createSparkjoyDurableExtension,
  SparkjoyDoc,
  type SparkjoyDurableOptions,
  type SparkjoyVerdictRecord,
} from './durable'

type RecordedCall = {
  context: TranscriptContext
  options: SimpleStreamOptions | undefined
}

type ScriptReply = {
  text: string
  usage: Partial<Usage>
  stopReason?: AssistantMessage['stopReason']
  errorMessage?: string
}

function makeUsage(partial: Partial<Usage>): Usage {
  const input = partial.input ?? 0
  const output = partial.output ?? 20
  const cacheRead = partial.cacheRead ?? 0
  const cacheWrite = partial.cacheWrite ?? 0
  return {
    input,
    output,
    cacheRead,
    cacheWrite,
    ...(partial.cacheWrite1h !== undefined
      ? { cacheWrite1h: partial.cacheWrite1h }
      : {}),
    totalTokens: input + output + cacheRead + cacheWrite,
    cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 },
  }
}

function fakeClock() {
  let time = 1_700_000_000_000
  const timers = new Set<{ due: number; fn: () => void; canceled: boolean }>()

  return {
    now: () => time,
    setTimer: (fn: () => void, ms: number) => {
      const entry = { due: time + Math.max(0, ms), fn, canceled: false }
      timers.add(entry)
      return () => {
        entry.canceled = true
        timers.delete(entry)
      }
    },
    async advance(ms: number) {
      time += ms
      for (let round = 0; round < 10; round++) {
        const ready = [...timers].filter(t => !t.canceled && t.due <= time)
        if (ready.length === 0) break
        for (const t of ready) {
          timers.delete(t)
          if (!t.canceled) t.fn()
        }
        await new Promise(resolve => setTimeout(resolve, 20))
      }
      await new Promise(resolve => setTimeout(resolve, 25))
    },
  }
}

// Idle checks run as background tasks, which `waitForIdle()` doesn't wait for,
// so a test that advances the clock past an idle check's deadline waits here
// for every idle task that is now due to finish, compaction included.
async function settleDueIdleTasks(harness: Harness, now: number) {
  const { tasks } = await harness.inspect(BACKGROUND_CONTEXT)
  for (const { record } of tasks) {
    if (record.kind !== 'sparkjoy.idle') continue
    if ((record.input as { due: number }).due > now) continue
    await harness.waitForTask(record.id, BACKGROUND_CONTEXT)
  }
}

async function setupDurable({
  replies,
  sparkjoy = {},
  contextWindow = 1_000_000,
  keepRecentTokens = 10,
  compaction = { enabled: false },
  conversation,
  cost = { input: 4, output: 20, cacheRead: 0.2, cacheWrite: 8 },
}: {
  replies: ScriptReply[]
  sparkjoy?: SparkjoyDurableOptions
  contextWindow?: number
  keepRecentTokens?: number
  // The model's prices per million tokens, the author's figures by default.
  cost?: Model<Api>['cost']
  // The harness's compaction settings, and the conversation's over them.
  compaction?: CompactionSettings
  conversation?: CompactionSettings
}) {
  const calls: RecordedCall[] = []
  const verdicts: SparkjoyVerdictRecord[] = []
  const clock = fakeClock()
  let replyIndex = 0

  const model: Model<Api> = {
    id: 'test-model',
    name: 'Test Model',
    api: 'anthropic-messages',
    provider: 'test-provider',
    baseUrl: 'https://example.invalid',
    reasoning: false,
    input: ['text'],
    cost,
    contextWindow,
    maxTokens: 16_000,
    promptCache: { short: 300, long: 3600 },
  }

  const streamFn = (
    m: Model<Api>,
    context: TranscriptContext,
    options?: SimpleStreamOptions,
  ) => {
    calls.push({ context, options })
    const reply = replies[replyIndex++] ?? {
      text: 'Summary of conversation.',
      usage: { input: 500, output: 50 },
    }
    const stream = createAssistantMessageEventStream()
    const message: AssistantMessage = {
      role: 'assistant',
      content: reply.text ? [{ type: 'text', text: reply.text }] : [],
      api: m.api,
      provider: m.provider,
      model: m.id,
      usage: makeUsage(reply.usage),
      stopReason: reply.stopReason ?? 'stop',
      ...(reply.errorMessage ? { errorMessage: reply.errorMessage } : {}),
      timestamp: clock.now(),
    }
    queueMicrotask(() => {
      if (message.stopReason === 'error' || message.stopReason === 'aborted') {
        stream.push({ type: 'error', reason: message.stopReason, error: message })
      } else {
        stream.push({ type: 'done', reason: 'stop', message })
      }
      stream.end()
    })
    return stream
  }

  const models = createModels()
  models.setProvider(
    createProvider({
      id: 'test-provider',
      name: 'Test Provider',
      baseUrl: 'https://example.invalid',
      auth: {
        apiKey: { name: 'test', resolve: async () => ({ auth: { apiKey: 'test' } }) },
      },
      models: [model],
      api: {
        stream: () => {
          throw new Error('Expected streamSimple(), not raw stream()')
        },
        streamSimple: streamFn,
      },
    }),
  )

  const registry = createRegistry()
  registry.install(createCodingTools())
  registry.install(
    createSparkjoyDurableExtension({
      ...sparkjoy,
      onVerdict: r => verdicts.push(r),
    }),
  )

  const harness = await Harness.open(
    new MemoryStorage(),
    {
      models,
      registry,
      now: clock.now,
      setTimer: clock.setTimer,
      settings: { compaction: { keepRecentTokens, ...compaction } },
    },
    BACKGROUND_CONTEXT,
  )
  const root = await harness.root(BACKGROUND_CONTEXT, {
    agent: {
      model: { provider: 'test-provider', modelId: 'test-model' },
      thinkingLevel: 'off',
      ...(conversation && { compaction: conversation }),
    },
  })

  return { harness, root, calls, verdicts, clock }
}

describe('pi/durable', () => {
  test('judges over warm cached transcript after a run and compacts durably', async () => {
    const { harness, root, calls, verdicts } = await setupDurable({
      replies: [
        // Turn 1: where the question's threshold is 0 (gives compaction prior history to summarize)
        {
          text: 'Audited all modules for migration.',
          usage: { input: 5_000, cacheRead: 45_000, cacheWrite: 0 },
        },
        // Turn 2: where the threshold is above 0
        {
          text: 'Completed the migration.',
          usage: {
            input: 5_000,
            cacheRead: 295_000,
            cacheWrite: 3_000,
            cacheWrite1h: 3_000,
          },
        },
        // Judge call
        {
          text: '{"next":"start new feature","beta":0.1,"compact":true,"reason":"migration finished"}',
          usage: { input: 200, cacheRead: 300_000 },
        },
        // Compaction summary
        {
          text: '## Goal\nCompleted migration.',
          usage: { input: 5_000, output: 80 },
        },
      ],
    })
    try {
      const sub1 = await root.submit(
        { type: 'input', content: 'Audit all modules before migrating. '.repeat(20) },
        BACKGROUND_CONTEXT,
      )
      await sub1.wait(BACKGROUND_CONTEXT)
      await root.waitForIdle(BACKGROUND_CONTEXT)

      const sub2 = await root.submit(
        {
          type: 'input',
          content:
            'Finish the migration and summarize what changed across all modules. '.repeat(
              5,
            ),
        },
        BACKGROUND_CONTEXT,
      )
      await sub2.wait(BACKGROUND_CONTEXT)
      await root.waitForIdle(BACKGROUND_CONTEXT)

      expect(calls.length).toBe(4)
      const provider = await harness.snapshot(ProviderDoc, root.id, BACKGROUND_CONTEXT)
      expect(calls[2]!.options?.sessionId).toBe(provider?.sessionId)
      expect(calls[2]!.options?.disableContinuation).toBe(true)
      expect(calls[2]!.context.messages[0]?.role).toBe('system')

      expect(verdicts.length).toBe(1)
      expect(verdicts[0]?.kind).toBe('Compacting')
      // The context the question is asked at counts the turn's reply.
      expect(verdicts[0]?.tokens).toBe(5_000 + 295_000 + 3_000 + 20)
      expect(verdicts[0]?.compacted).toBe(true)
      expect(verdicts[0]?.missed).toBe(false)

      const doc = await harness.snapshot(SparkjoyDoc, root.id, BACKGROUND_CONTEXT)
      expect(doc?.verdicts.length).toBe(1)
      expect(doc?.verdicts[0]?.compactionTaskId).toBeDefined()
      expect(doc?.verdicts[0]?.answer).toMatchObject({ beta: 0.1 })
      expect(doc?.verdicts[0]?.betaThreshold).toEqual(expect.any(Number))

      // Judge usage is recorded in the conversation's UsageDoc (`pi.usage`)
      const usageDoc = await harness.snapshot(UsageDoc, root.id, BACKGROUND_CONTEXT)
      expect(usageDoc?.models['test-provider/test-model']?.cacheRead).toBe(640_000)

      // Wait for compaction task and verify a CompactionEntry was placed
      const compTask = await harness.waitForTask(
        doc!.verdicts[0]!.compactionTaskId!,
        BACKGROUND_CONTEXT,
      )
      expect(compTask.state.status).toBe('terminal')
      const view = await root.context(BACKGROUND_CONTEXT)
      expect(view.entries.some(e => CompactionEntry.is(e))).toBe(true)
    } finally {
      await harness.close(BACKGROUND_CONTEXT)
    }
  })

  test('the verdict’s record states where the conversation’s background compaction starts, by pi-durable’s layering of its settings', async () => {
    const { harness, root, calls } = await setupDurable({
      sparkjoy: { mode: 'classify' },
      compaction: {
        enabled: true,
        reserveTokens: 20_000,
        backgroundTokens: 30_000,
        modelOverrides: { 'test-provider/test-model': { reserveTokens: 50_000 } },
      },
      conversation: { backgroundTokens: 40_000 },
      replies: [
        {
          text: 'Done.',
          usage: { input: 5_000, cacheRead: 295_000, cacheWrite: 0 },
        },
        {
          text: '{"compact":false,"reason":"mid-task"}',
          usage: { input: 200, cacheRead: 298_000 },
        },
      ],
    })
    try {
      const sub = await root.submit(
        { type: 'input', content: 'Work.' },
        BACKGROUND_CONTEXT,
      )
      await sub.wait(BACKGROUND_CONTEXT)
      await root.waitForIdle(BACKGROUND_CONTEXT)

      // 1M less the harness's reserve for the model and the conversation's
      // background tokens.
      expect(calls.length).toBe(2)
      const doc = await harness.snapshot(SparkjoyDoc, root.id, BACKGROUND_CONTEXT)
      expect(doc?.verdicts[0]?.compactsAt).toBe(910_000)
    } finally {
      await harness.close(BACKGROUND_CONTEXT)
    }
  })

  test('classify mode records verdict in SparkjoyDoc without compacting', async () => {
    const { harness, root, calls, verdicts } = await setupDurable({
      sparkjoy: { mode: 'classify' },
      replies: [
        {
          text: 'Done.',
          usage: { input: 5_000, cacheRead: 295_000, cacheWrite: 0 },
        },
        {
          text: '{"compact":true,"reason":"finished"}',
          usage: { input: 200, cacheRead: 298_000 },
        },
      ],
    })
    try {
      const sub = await root.submit(
        { type: 'input', content: 'Work.' },
        BACKGROUND_CONTEXT,
      )
      await sub.wait(BACKGROUND_CONTEXT)
      await root.waitForIdle(BACKGROUND_CONTEXT)

      expect(calls.length).toBe(2)
      expect(verdicts[0]?.kind).toBe('Would compact')
      expect(verdicts[0]?.compacted).toBe(false)
      const view = await root.context(BACKGROUND_CONTEXT)
      expect(view.entries.some(e => CompactionEntry.is(e))).toBe(false)
    } finally {
      await harness.close(BACKGROUND_CONTEXT)
    }
  })

  test('schedules a background idle task that does not block waitForIdle and compacts at deadline', async () => {
    const { harness, root, calls, verdicts, clock } = await setupDurable({
      replies: [
        // Turn 1: where the question's threshold is 0
        {
          text: 'Gathered requirements.',
          usage: { input: 5_000, cacheRead: 45_000, cacheWrite: 0 },
        },
        // Turn 2: 1h cache write, where the threshold is above 0
        {
          text: 'Drafting architecture.',
          usage: {
            input: 5_000,
            cacheRead: 295_000,
            cacheWrite: 3_000,
            cacheWrite1h: 3_000,
          },
        },
        // Turn-end judge: keep
        {
          text: '{"compact":false,"reason":"mid-design"}',
          usage: { input: 200, cacheRead: 300_000 },
        },
        // Idle judge at 55 minutes: compact
        {
          text: '{"compact":true,"reason":"cache about to lapse"}',
          usage: { input: 200, cacheRead: 300_000 },
        },
        // Compaction summary
        {
          text: '## Goal\nIdle summary.',
          usage: { input: 5_000, output: 80 },
        },
      ],
    })
    try {
      const sub1 = await root.submit(
        { type: 'input', content: 'Gather requirements. '.repeat(20) },
        BACKGROUND_CONTEXT,
      )
      await sub1.wait(BACKGROUND_CONTEXT)
      await root.waitForIdle(BACKGROUND_CONTEXT)

      const sub2 = await root.submit(
        { type: 'input', content: 'Design notes. '.repeat(5) },
        BACKGROUND_CONTEXT,
      )
      await sub2.wait(BACKGROUND_CONTEXT)
      // Must NOT block on the 55-minute background idle task!
      await root.waitForIdle(BACKGROUND_CONTEXT)

      expect(verdicts.length).toBe(1)
      expect(verdicts[0]?.kind).toBe('Kept')
      expect(calls.length).toBe(3)

      // Advance fake clock 55 minutes -> durable idle task wakes, judges, compacts
      await clock.advance(55 * 60_000)
      await settleDueIdleTasks(harness, clock.now())
      await root.waitForIdle(BACKGROUND_CONTEXT)

      expect(verdicts.length).toBe(2)
      expect(verdicts[1]?.kind).toBe('Compacting')
      expect(verdicts[1]?.idleMinutes).toBe(55)
      const view = await root.context(BACKGROUND_CONTEXT)
      expect(view.entries.some(e => CompactionEntry.is(e))).toBe(true)
    } finally {
      await harness.close(BACKGROUND_CONTEXT)
    }
  })

  test('asks nothing at a turn end where the question’s threshold is 0, and asks once the conversation sits idle', async () => {
    // On a 200k window the test model's idle floor is 35k, below 62,585
    // tokens, where its threshold first rises above 0.
    const { harness, root, calls, verdicts, clock } = await setupDurable({
      contextWindow: 200_000,
      replies: [
        {
          text: 'Read the module.',
          usage: {
            input: 5_000,
            cacheRead: 42_000,
            cacheWrite: 3_000,
            cacheWrite1h: 3_000,
          },
        },
        {
          text: '{"compact":false,"reason":"mid-task"}',
          usage: { input: 200, cacheRead: 50_000 },
        },
      ],
    })
    try {
      const sub = await root.submit(
        { type: 'input', content: 'Read the module.' },
        BACKGROUND_CONTEXT,
      )
      await sub.wait(BACKGROUND_CONTEXT)
      await root.waitForIdle(BACKGROUND_CONTEXT)
      expect(calls.length).toBe(1)
      expect(verdicts).toEqual([])

      await clock.advance(55 * 60_000)
      await settleDueIdleTasks(harness, clock.now())
      await root.waitForIdle(BACKGROUND_CONTEXT)
      expect(calls.length).toBe(2)
      expect(verdicts.map(v => v.idleMinutes)).toEqual([55])
    } finally {
      await harness.close(BACKGROUND_CONTEXT)
    }
  })

  test('an idle question on a five-minute cache states the threshold the turn end’s prices give', async () => {
    const { harness, root, verdicts, clock } = await setupDurable({
      contextWindow: 200_000,
      // Prices where a cached read is a tenth of an input token and a cache
      // write 1.25 times one, unlike the author's figures.
      cost: { input: 3, output: 15, cacheRead: 0.3, cacheWrite: 3.75 },
      replies: [
        {
          text: 'Read the module.',
          usage: {
            input: 5_000,
            cacheRead: 42_000,
            cacheWrite: 3_000,
            cacheWrite1h: 0,
          },
        },
        {
          text: '{"compact":false,"reason":"mid-task"}',
          usage: { input: 200, cacheRead: 50_000 },
        },
      ],
    })
    try {
      const sub = await root.submit(
        { type: 'input', content: 'Read the module.' },
        BACKGROUND_CONTEXT,
      )
      await sub.wait(BACKGROUND_CONTEXT)
      await root.waitForIdle(BACKGROUND_CONTEXT)

      await clock.advance(4 * 60_000)
      await settleDueIdleTasks(harness, clock.now())
      await root.waitForIdle(BACKGROUND_CONTEXT)
      // The turn end's question, then the idle one. A cache write costs 12.5
      // cached reads at these prices; the author's figures, which the idle
      // question would take without the turn end's prices, say 40 and state
      // 0.39.
      expect(verdicts.map(v => [v.idleMinutes, v.betaThreshold])).toEqual([
        [undefined, 0.08],
        [4, 0.49],
      ])
    } finally {
      await harness.close(BACKGROUND_CONTEXT)
    }
  })

  test('idle task skips cleanly when a new turn happens before the deadline', async () => {
    const { harness, root, calls, verdicts, clock } = await setupDurable({
      contextWindow: 200_000,
      replies: [
        // Turn 1: where the question's threshold is 0, above where it starts asking in an idle session, 5m cache -> schedules 4m idle
        {
          text: 'Turn 1.',
          usage: {
            input: 5_000,
            cacheRead: 42_000,
            cacheWrite: 3_000,
            cacheWrite1h: 0,
          },
        },
        // Turn 2: small context (below where either question starts)
        {
          text: 'Turn 2.',
          usage: { input: 5_000, cacheRead: 25_000, cacheWrite: 0 },
        },
      ],
    })
    try {
      const sub1 = await root.submit(
        { type: 'input', content: 'First.' },
        BACKGROUND_CONTEXT,
      )
      await sub1.wait(BACKGROUND_CONTEXT)
      await root.waitForIdle(BACKGROUND_CONTEXT)

      // Advance 2 minutes and send a second turn before the 4-minute idle deadline
      await clock.advance(2 * 60_000)
      const sub2 = await root.submit(
        { type: 'input', content: 'Second.' },
        BACKGROUND_CONTEXT,
      )
      await sub2.wait(BACKGROUND_CONTEXT)
      await root.waitForIdle(BACKGROUND_CONTEXT)

      // Advance past the original 4-minute deadline -> idle task sees newer tailEntryId and skips
      await clock.advance(3 * 60_000)
      await settleDueIdleTasks(harness, clock.now())
      expect(calls.length).toBe(2)
      expect(verdicts.length).toBe(0)
    } finally {
      await harness.close(BACKGROUND_CONTEXT)
    }
  })

  test('respects per-conversation SparkjoyDoc mode override', async () => {
    const { harness, root, calls, verdicts } = await setupDurable({
      sparkjoy: { mode: 'on' },
      replies: [
        {
          text: 'Done.',
          usage: { input: 5_000, cacheRead: 300_000, cacheWrite: 3_000 },
        },
      ],
    })
    try {
      await root.commit(async tx => {
        const doc = await tx.doc(SparkjoyDoc, root.id)
        doc.mode = 'off'
      }, BACKGROUND_CONTEXT)

      const sub = await root.submit(
        { type: 'input', content: 'Work.' },
        BACKGROUND_CONTEXT,
      )
      await sub.wait(BACKGROUND_CONTEXT)
      await root.waitForIdle(BACKGROUND_CONTEXT)

      expect(calls.length).toBe(1)
      expect(verdicts.length).toBe(0)
    } finally {
      await harness.close(BACKGROUND_CONTEXT)
    }
  })

  test('skips judging when a compaction is already recorded in LiveDoc.compactions', async () => {
    const { harness, root, calls, verdicts } = await setupDurable({
      replies: [
        {
          text: 'Done.',
          usage: { input: 5_000, cacheRead: 300_000, cacheWrite: 3_000 },
        },
      ],
    })
    try {
      await root.commit(async tx => {
        const live = await tx.doc(LiveDoc, root.id)
        live.compactions = [
          { taskId: 999 as never, trigger: 'threshold', blocking: false, attempt: 1 },
        ]
      }, BACKGROUND_CONTEXT)

      const sub = await root.submit(
        { type: 'input', content: 'Work.' },
        BACKGROUND_CONTEXT,
      )
      await sub.wait(BACKGROUND_CONTEXT)
      await root.waitForIdle(BACKGROUND_CONTEXT)

      expect(calls.length).toBe(1)
      expect(verdicts.length).toBe(0)
    } finally {
      await harness.close(BACKGROUND_CONTEXT)
    }
  })

  test('cancels superseded idle tasks via signal and survives JSONL close/reopen', async () => {
    const dir = mkdtempSync(join(tmpdir(), 'sparkjoy-durable-disk-'))
    const calls: RecordedCall[] = []
    const verdicts: SparkjoyVerdictRecord[] = []
    const clock = fakeClock()
    let idx = 0
    const replies: ScriptReply[] = [
      // Turn 1: schedules 55m idle task #1
      {
        text: 'Turn 1.',
        usage: {
          input: 5_000,
          cacheRead: 295_000,
          cacheWrite: 3_000,
          cacheWrite1h: 3_000,
        },
      },
      {
        text: '{"compact":false,"reason":"keep 1"}',
        usage: { input: 200, cacheRead: 300_000 },
      },
      // Turn 2: must cancel idle task #1 and schedule only idle task #2
      {
        text: 'Turn 2.',
        usage: {
          input: 5_000,
          cacheRead: 310_000,
          cacheWrite: 3_000,
          cacheWrite1h: 3_000,
        },
      },
      {
        text: '{"compact":false,"reason":"keep 2"}',
        usage: { input: 200, cacheRead: 315_000 },
      },
      // Idle judge after disk reopen -> compacts
      {
        text: '{"compact":true,"reason":"idle compact"}',
        usage: { input: 200, cacheRead: 315_000 },
      },
      {
        text: '## Goal\nReopened summary.',
        usage: { input: 5_000, output: 80 },
      },
    ]

    const model: Model<Api> = {
      id: 'test-model',
      name: 'Test Model',
      api: 'anthropic-messages',
      provider: 'test-provider',
      baseUrl: 'https://example.invalid',
      reasoning: false,
      input: ['text'],
      cost: { input: 4, output: 20, cacheRead: 0.2, cacheWrite: 8 },
      contextWindow: 1_000_000,
      maxTokens: 16_000,
      promptCache: { short: 300, long: 3600 },
    }
    const openAt = async () => {
      const models = createModels()
      models.setProvider(
        createProvider({
          id: 'test-provider',
          name: 'Test',
          baseUrl: 'https://example.invalid',
          auth: {
            apiKey: { name: 't', resolve: async () => ({ auth: { apiKey: 't' } }) },
          },
          models: [model],
          api: {
            stream: () => {
              throw new Error('Expected streamSimple()')
            },
            streamSimple: (m, context, options) => {
              calls.push({ context, options })
              const reply = replies[idx++]!
              const stream = createAssistantMessageEventStream()
              queueMicrotask(() => {
                stream.push({
                  type: 'done',
                  reason: 'stop',
                  message: {
                    role: 'assistant',
                    content: [{ type: 'text', text: reply.text }],
                    api: m.api,
                    provider: m.provider,
                    model: m.id,
                    usage: makeUsage(reply.usage),
                    stopReason: 'stop',
                    timestamp: clock.now(),
                  },
                })
                stream.end()
              })
              return stream
            },
          },
        }),
      )
      const registry = createRegistry()
      registry.install(
        createSparkjoyDurableExtension({
          mode: 'on',
          onVerdict: r => verdicts.push(r),
        }),
      )
      const storage = await openNodeJsonlStorage(join(dir, 'store'), BACKGROUND_CONTEXT)
      return Harness.open(
        storage,
        {
          models,
          registry,
          now: clock.now,
          setTimer: clock.setTimer,
          settings: { compaction: { enabled: false, keepRecentTokens: 10 } },
        },
        BACKGROUND_CONTEXT,
      )
    }

    try {
      const h1 = await openAt()
      const root1 = await h1.root(BACKGROUND_CONTEXT, {
        agent: {
          model: { provider: 'test-provider', modelId: 'test-model' },
          thinkingLevel: 'off',
        },
      })
      await (
        await root1.submit(
          { type: 'input', content: 'Turn 1 work. '.repeat(20) },
          BACKGROUND_CONTEXT,
        )
      ).wait(BACKGROUND_CONTEXT)
      await root1.waitForIdle(BACKGROUND_CONTEXT)

      await clock.advance(5 * 60_000)
      await (
        await root1.submit(
          { type: 'input', content: 'Turn 2 work. '.repeat(20) },
          BACKGROUND_CONTEXT,
        )
      ).wait(BACKGROUND_CONTEXT)
      await root1.waitForIdle(BACKGROUND_CONTEXT)

      const snap = await h1.inspect(BACKGROUND_CONTEXT)
      const sleepingIdle = snap.tasks.filter(
        t => t.record.kind === 'sparkjoy.idle' && t.state.kind === 'sleeping',
      )
      expect(sleepingIdle.length).toBe(1)
      await h1.close(BACKGROUND_CONTEXT)

      const h2 = await openAt()
      await h2.resume(BACKGROUND_CONTEXT)
      const root2 = (await h2.conversation(root1.id, BACKGROUND_CONTEXT))!
      await clock.advance(55 * 60_000)
      await settleDueIdleTasks(h2, clock.now())
      await root2.waitForIdle(BACKGROUND_CONTEXT)

      const doc = await h2.snapshot(SparkjoyDoc, root1.id, BACKGROUND_CONTEXT)
      expect(doc?.verdicts.at(-1)?.compacted).toBe(true)
      expect(doc?.verdicts.at(-1)?.idleMinutes).toBe(55)
      const view = await root2.context(BACKGROUND_CONTEXT)
      expect(view.entries.some(e => CompactionEntry.is(e))).toBe(true)
      await h2.close(BACKGROUND_CONTEXT)
    } finally {
      rmSync(dir, { recursive: true, force: true })
    }
  })

  test('records compacted: false and arms idle retry when CompactionTask finds nothing to compact', async () => {
    const { harness, root, verdicts, clock } = await setupDurable({
      keepRecentTokens: 20_000,
      replies: [
        {
          text: 'Only turn.',
          usage: {
            input: 5_000,
            cacheRead: 295_000,
            cacheWrite: 3_000,
            cacheWrite1h: 3_000,
          },
        },
        {
          text: '{"compact":true,"reason":"done"}',
          usage: { input: 200, cacheRead: 300_000 },
        },
        {
          text: '{"compact":false,"reason":"keep on idle"}',
          usage: { input: 200, cacheRead: 300_000 },
        },
      ],
    })
    try {
      const sub = await root.submit(
        { type: 'input', content: 'Hi.' },
        BACKGROUND_CONTEXT,
      )
      await sub.wait(BACKGROUND_CONTEXT)
      await root.waitForIdle(BACKGROUND_CONTEXT)

      const doc = await harness.snapshot(SparkjoyDoc, root.id, BACKGROUND_CONTEXT)
      expect(doc?.verdicts[0]?.compacted).toBe(false)
      expect(doc?.verdicts[0]?.kind).toBe("Didn't compact")
      expect(doc?.verdicts[0]?.reason).toBe('Nothing to compact')

      await clock.advance(55 * 60_000)
      await settleDueIdleTasks(harness, clock.now())
      await root.waitForIdle(BACKGROUND_CONTEXT)
      expect(verdicts.length).toBe(2)
      expect(verdicts[1]?.idleMinutes).toBe(55)
    } finally {
      await harness.close(BACKGROUND_CONTEXT)
    }
  })

  test('skips task-owned subagent conversations, truncated turns, and configure() drift, and preserves overrides on fork', async () => {
    const { harness, root, calls, verdicts, clock } = await setupDurable({
      replies: [
        // Root turn 1: truncated (`length`) -> skipped!
        {
          text: 'Cut off...',
          stopReason: 'length',
          usage: {
            input: 5_000,
            cacheRead: 295_000,
            cacheWrite: 3_000,
            cacheWrite1h: 3_000,
          },
        },
        // Root turn 2: normal, kept -> arms 55m idle task
        {
          text: 'Finished turn 2.',
          usage: {
            input: 5_000,
            cacheRead: 295_000,
            cacheWrite: 3_000,
            cacheWrite1h: 3_000,
          },
        },
        {
          text: '{"compact":false,"reason":"keep"}',
          usage: { input: 200, cacheRead: 300_000 },
        },
        // Subagent turn (task-owned conversation) -> must not be judged or arm idle!
        {
          text: 'Subagent done.',
          usage: {
            input: 5_000,
            cacheRead: 295_000,
            cacheWrite: 3_000,
            cacheWrite1h: 3_000,
          },
        },
      ],
    })
    try {
      // 1. Truncated (`stopReason: 'length'`) turn is skipped.
      await (
        await root.submit({ type: 'input', content: 'Truncate.' }, BACKGROUND_CONTEXT)
      ).wait(BACKGROUND_CONTEXT)
      await root.waitForIdle(BACKGROUND_CONTEXT)
      expect(calls.length).toBe(1)
      expect(verdicts.length).toBe(0)

      // 2. Turn 2 runs judge (keep) and arms 55m idle task; then configure()
      //    changes thinkingLevel so the idle task must skip rather than miss cache.
      await (
        await root.submit({ type: 'input', content: 'Turn 2.' }, BACKGROUND_CONTEXT)
      ).wait(BACKGROUND_CONTEXT)
      await root.waitForIdle(BACKGROUND_CONTEXT)
      expect(calls.length).toBe(3)
      expect(verdicts.length).toBe(1)

      // 3. Fork preserves per-conversation `SparkjoyDoc` overrides set after Turn 2.
      await root.commit(async tx => {
        const doc = await tx.doc(SparkjoyDoc, root.id)
        doc.mode = 'off'
        doc.instructions = 'Keep branch context'
      }, BACKGROUND_CONTEXT)
      const view = await root.context(BACKGROUND_CONTEXT)
      const forked = await root.fork(
        view.entries.at(-1)!.id,
        { ownership: { kind: 'ownerless' } },
        BACKGROUND_CONTEXT,
      )
      const forkedDoc = await harness.snapshot(
        SparkjoyDoc,
        forked.id,
        BACKGROUND_CONTEXT,
      )
      expect(forkedDoc?.mode).toBe('off')
      expect(forkedDoc?.instructions).toBe('Keep branch context')

      // Restore mode on root, then change thinkingLevel so idle task skips due to drift.
      await root.commit(async tx => {
        const doc = await tx.doc(SparkjoyDoc, root.id)
        doc.mode = 'on'
      }, BACKGROUND_CONTEXT)
      await root.configure({ thinkingLevel: 'high' }, BACKGROUND_CONTEXT)

      // 4. Task-owned subagent conversation is skipped completely (no judge, no idle).
      const ownerTaskId = (await harness.inspect(BACKGROUND_CONTEXT)).tasks[0]!.record
        .id
      const subagent = await harness.createConversation(
        {
          ownership: { kind: 'task', taskId: ownerTaskId },
          agent: {
            model: { provider: 'test-provider', modelId: 'test-model' },
            thinkingLevel: 'off',
          },
        },
        BACKGROUND_CONTEXT,
      )
      await (
        await subagent.submit(
          { type: 'input', content: 'Subagent work.' },
          BACKGROUND_CONTEXT,
        )
      ).wait(BACKGROUND_CONTEXT)
      await subagent.waitForIdle(BACKGROUND_CONTEXT)
      expect(calls.length).toBe(4)

      // Advance 55m: neither root (thinkingLevel drifted) nor subagent (skipped) calls judge.
      await clock.advance(55 * 60_000)
      await settleDueIdleTasks(harness, clock.now())
      await root.waitForIdle(BACKGROUND_CONTEXT)
      expect(calls.length).toBe(4)
      expect(verdicts.length).toBe(1)
    } finally {
      await harness.close(BACKGROUND_CONTEXT)
    }
  })
})
