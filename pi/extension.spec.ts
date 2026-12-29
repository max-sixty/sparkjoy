import { describe, expect, jest, test } from 'bun:test'
import { spawnSync } from 'node:child_process'
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  renameSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import {
  type Api,
  type AssistantMessage,
  calculateCost,
  type Model,
  type SimpleStreamOptions,
  type TranscriptContext,
  type Usage,
} from '@earendil-works/pi-ai'
import { createProvider } from '@earendil-works/pi-ai/models'
import { createAssistantMessageEventStream } from '@earendil-works/pi-ai/utils/event-stream'
import {
  createAgentSession,
  DefaultResourceLoader,
  ModelRegistry,
  ModelRuntime,
  SessionManager,
  SettingsManager,
} from '@earendil-works/pi-coding-agent'
import {
  createSparkjoyExtension,
  type SparkjoyPiOptions,
  type SparkjoyPiVerdict,
} from './extension'
import { generateReport, readFiguresFile } from './report'
import { idleWaitMs, judgeStreamOptions, missedCache, modelFigures } from './shared'

type RecordedCall = {
  context: TranscriptContext
  options: SimpleStreamOptions | undefined
}

type ScriptReply = {
  text: string
  usage: Partial<Usage>
  stopReason?: AssistantMessage['stopReason']
  errorMessage?: string
  delayMs?: number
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
  let nextId = 1
  const pending = new Map<number, { due: number; fn: () => Promise<void> }>()

  // Fires the timers now due, returning the work they started.
  const fireDue = () => {
    const started: Promise<void>[] = []
    for (const [id, entry] of Array.from(pending.entries())) {
      if (entry.due <= time) {
        pending.delete(id)
        started.push(entry.fn())
      }
    }
    return started
  }

  return {
    now: () => time,
    setTimer: (fn: () => Promise<void>, ms: number) => {
      const id = nextId++
      pending.set(id, { due: time + ms, fn })
      return id as unknown as ReturnType<typeof setTimeout>
    },
    clearTimer: (id: ReturnType<typeof setTimeout>) => {
      pending.delete(id as unknown as number)
    },
    pendingCount: () => pending.size,
    async advance(ms: number) {
      time += ms
      await this.flush()
    },
    // Moves the clock on and fires what is then due once, without firing the
    // timers that work arms.
    async jump(ms: number) {
      time += ms
      await Promise.all(fireDue())
    },
    // Fires the due timers without waiting for their work, so a test can act
    // while it is in flight.
    start: () => fireDue(),
    // Fires the due timers and waits for their work, repeating while that
    // work arms timers already due.
    async flush() {
      for (;;) {
        const started = fireDue()
        if (started.length === 0) return
        await Promise.all(started)
      }
    },
  }
}

async function setupPi({
  replies,
  sparkjoy = {},
  contextWindow = 1_000_000,
  promptCache,
  api = 'anthropic-messages',
  keepRecentTokens = 100,
  reserveTokens,
  router = false,
  cacheWarming = 'off',
}: {
  replies: ScriptReply[]
  sparkjoy?: SparkjoyPiOptions
  contextWindow?: number
  promptCache?: { short?: number; long?: number }
  api?: Api
  keepRecentTokens?: number
  // Turns Pi's own compaction on, reserving this many tokens of the window.
  reserveTokens?: number
  // Selects a router (virtual) model with no declared window, which routes
  // every request to the test model.
  router?: boolean
  cacheWarming?: 'off' | 'idle'
}) {
  const dir = mkdtempSync(join(tmpdir(), 'sparkjoy-pi-'))
  const dataDir = join(dir, 'data')
  const agentDir = join(dir, 'agent')
  const calls: RecordedCall[] = []
  const events: SparkjoyPiVerdict[] = []
  const clock = fakeClock()
  let replyIndex = 0

  const model: Model<Api> = {
    id: 'test-model',
    name: 'Test Model',
    api,
    provider: 'test-provider',
    baseUrl: 'https://example.invalid',
    reasoning: false,
    input: ['text'],
    cost: { input: 4, output: 20, cacheRead: 0.2, cacheWrite: 8 },
    contextWindow,
    maxTokens: 16_000,
    ...(promptCache ? { promptCache } : {}),
  }

  const streamFn = (
    m: Model<Api>,
    context: TranscriptContext,
    options?: SimpleStreamOptions,
  ) => {
    calls.push({ context, options })
    const reply = replies[replyIndex++] ?? {
      text: 'Summary of prior conversation.',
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
    const deliver = () => {
      if (options?.signal?.aborted) {
        stream.push({
          type: 'error',
          reason: 'aborted',
          error: { ...message, stopReason: 'aborted', errorMessage: 'aborted' },
        })
      } else if (message.stopReason === 'error' || message.stopReason === 'aborted') {
        stream.push({ type: 'error', reason: message.stopReason, error: message })
      } else {
        stream.push({ type: 'done', reason: 'stop', message })
      }
      stream.end()
    }
    if (reply.delayMs) setTimeout(deliver, reply.delayMs)
    else queueMicrotask(deliver)
    return stream
  }

  const provider = createProvider({
    id: 'test-provider',
    name: 'Test Provider',
    baseUrl: 'https://example.invalid',
    auth: {
      apiKey: { name: 'test', resolve: async () => ({ auth: { apiKey: 'test' } }) },
    },
    models: [model],
    // Reject raw `stream()` so tests catch any regression back to `complete()`,
    // which ignores provider-neutral `reasoning` and breaks prompt caching.
    api: {
      stream: () => {
        throw new Error('Expected streamSimple(), not raw stream()')
      },
      streamSimple: streamFn,
    },
  })

  const modelRuntime = await ModelRuntime.create({
    modelsPath: null,
    refreshOnCreate: false,
  })
  modelRuntime.registerNativeProvider(provider)
  if (router) {
    // A router dispatches only to a provider Pi has found credentials for.
    await modelRuntime.refresh()
    modelRuntime.registerVirtualModel({
      provider: 'router',
      id: 'auto',
      name: 'Auto',
      route: () => ({ model, thinkingLevel: 'off' }),
    })
  }
  const selected = router ? modelRuntime.getModel('router', 'auto')! : model

  const sessionManager = SessionManager.inMemory()
  const settingsManager = SettingsManager.inMemory({
    compaction: {
      enabled: reserveTokens !== undefined,
      keepRecentTokens,
      ...(reserveTokens !== undefined && { reserveTokens }),
    },
    cacheWarming,
  })

  const extension = createSparkjoyExtension({
    dataDir,
    allowHeadless: true,
    now: clock.now,
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer,
    onEvent: e => events.push(e),
    ...sparkjoy,
  })

  const resourceLoader = new DefaultResourceLoader({
    cwd: dir,
    agentDir,
    settingsManager,
    noExtensions: true,
    noSkills: true,
    noPromptTemplates: true,
    noThemes: true,
    extensionFactories: [extension],
  })
  await resourceLoader.reload()

  const { session } = await createAgentSession({
    cwd: dir,
    agentDir,
    model: selected,
    thinkingLevel: 'off',
    modelRuntime,
    sessionManager,
    settingsManager,
    resourceLoader,
  })

  const cleanup = () => {
    session.dispose()
    rmSync(dir, { recursive: true, force: true })
  }

  return { session, sessionManager, calls, events, clock, dataDir, cleanup }
}

describe('pi/shared', () => {
  test("modelFigures caps K by what Pi keeps and derives the model's prices", () => {
    const luna: Model<Api> = {
      id: 'gpt-6-luna',
      name: 'GPT-6 Luna',
      api: 'openai-codex-responses',
      provider: 'openai-codex',
      baseUrl: 'https://chatgpt.com/backend-api',
      reasoning: true,
      input: ['text'],
      cost: { input: 0.1, output: 0.5, cacheRead: 0.01, cacheWrite: 0.125 },
      contextWindow: 272_000,
      maxTokens: 128_000,
    }
    // A turn end at `tokens` whose last request read `read` tokens from the
    // cache and wrote 1,000 to it, `hour` of them for an hour.
    const turn = (tokens: number, hour = 0, read = tokens - 1_000) => ({
      tokens,
      usage: {
        input: 0,
        output: 0,
        cacheRead: read,
        cacheWrite: 1_000,
        cacheWrite1h: hour,
        totalTokens: read + 1_000,
        cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 },
      },
    })
    const figs = modelFigures(luna, 20_000, turn(150_000))
    expect(figs.INPUT).toBeCloseTo(10)
    expect(figs.WRITE).toBeCloseTo(12.5)
    expect(figs.OUTPUT).toBeCloseTo(50)
    // A cached read at the model's $0.01 per million tokens.
    expect(figs.PRICE).toBeCloseTo(0.01e-6, 12)
    // What Pi keeps after a compaction: the recent 20k, the system prompt and
    // the summary.
    expect(figs.K).toBe(20_000 + 4_000 + 6_428)
    expect(figs.P).toBeLessThan(figs.K)

    // pi-ai's own prices: a one-hour write at twice the input price, and the
    // tier for the request's size.
    const sonnet: Model<Api> = {
      ...luna,
      id: 'claude-sonnet-4-5',
      api: 'anthropic-messages',
      provider: 'anthropic',
      cost: {
        input: 3,
        output: 15,
        cacheRead: 0.3,
        cacheWrite: 3.75,
        tiers: [
          {
            inputTokensAbove: 200_000,
            input: 6,
            output: 22.5,
            cacheRead: 0.6,
            cacheWrite: 7.5,
          },
        ],
      },
      contextWindow: 1_000_000,
    }
    expect(modelFigures(sonnet, 20_000, turn(180_000, 1_000)).WRITE).toBeCloseTo(20)
    expect(modelFigures(sonnet, 20_000, turn(180_000)).WRITE).toBeCloseTo(12.5)
    // Half the writes for an hour: (3.75 + 6) / 2 / 0.3.
    expect(modelFigures(sonnet, 20_000, turn(180_000, 500)).WRITE).toBeCloseTo(16.25)
    expect(modelFigures(sonnet, 20_000, turn(300_000)).OUTPUT).toBeCloseTo(37.5)
    // The tier is the one for the context the threshold is stated at, though
    // the last request read below the tier's threshold.
    expect(modelFigures(sonnet, 20_000, turn(201_000, 0, 198_000)).OUTPUT).toBeCloseTo(
      37.5,
    )

    // A model that prices no cache read bills the whole context as input, so
    // a read costs an input token, as a cache write does.
    const uncached: Model<Api> = {
      ...luna,
      id: 'o3-pro',
      cost: { input: 20, output: 80, cacheRead: 0, cacheWrite: 0 },
    }
    expect(modelFigures(uncached, 20_000, turn(180_000))).toMatchObject({
      INPUT: 1,
      WRITE: 1,
      OUTPUT: 4,
      READ: 1,
    })
  })

  test('idleWaitMs detects Anthropic 1h/5m cache writes and falls back to model TTL', () => {
    const claude: Model<Api> = {
      id: 'claude-opus-5-5',
      name: 'Claude Opus 5.5',
      api: 'anthropic-messages',
      provider: 'anthropic',
      baseUrl: 'https://api.anthropic.com',
      reasoning: true,
      input: ['text'],
      cost: { input: 4, output: 20, cacheRead: 0.2, cacheWrite: 8 },
      contextWindow: 1_000_000,
      maxTokens: 16_000,
      promptCache: { short: 300, long: 3600 },
    }
    expect(
      idleWaitMs(makeUsage({ cacheWrite: 3_000, cacheWrite1h: 3_000 }), claude),
    ).toBe(55 * 60_000)
    expect(idleWaitMs(makeUsage({ cacheWrite: 3_000, cacheWrite1h: 0 }), claude)).toBe(
      4 * 60_000,
    )
    expect(
      idleWaitMs(makeUsage({ cacheWrite: 3_000, cacheWrite1h: 1_000 }), claude),
    ).toBeUndefined()
    // Uncached Anthropic turn (0 write, 0 read) arms no idle timer
    expect(
      idleWaitMs(makeUsage({ input: 200_000, cacheWrite: 0, cacheRead: 0 }), claude),
    ).toBeUndefined()
    // Pure cache hit on Anthropic (0 write, >0 read) uses consistent 5m/1h idle wait,
    // even on proxies whose catalog omits `promptCache`
    expect(idleWaitMs(makeUsage({ cacheWrite: 0, cacheRead: 200_000 }), claude)).toBe(
      4 * 60_000,
    )
    expect(
      idleWaitMs(makeUsage({ cacheWrite: 0, cacheRead: 200_000 }), {
        ...claude,
        promptCache: undefined,
      }),
    ).toBe(4 * 60_000)
    expect(
      idleWaitMs(makeUsage({ cacheWrite: 0, cacheRead: 200_000 }), claude, {
        cacheRetention: 'long',
      }),
    ).toBe(55 * 60_000)
    // Explicit `cacheRetention: 'none'` disables idle timer even if usage had cacheWrite
    expect(
      idleWaitMs(makeUsage({ cacheWrite: 3_000, cacheWrite1h: 3_000 }), claude, {
        cacheRetention: 'none',
      }),
    ).toBeUndefined()
  })

  test('judgeStreamOptions forces SSE on openai-codex-responses and missedCache skips uncached models', () => {
    const codex: Model<Api> = {
      id: 'gpt-5-codex',
      name: 'GPT-5 Codex',
      api: 'openai-codex-responses',
      provider: 'openai-codex',
      baseUrl: 'https://chatgpt.com/backend-api',
      reasoning: true,
      input: ['text'],
      cost: { input: 2, output: 10, cacheRead: 0.2, cacheWrite: 0 },
      contextWindow: 272_000,
      maxTokens: 16_000,
    }
    expect(
      judgeStreamOptions(codex, { transport: 'auto' }, 'sess-1', 'high'),
    ).toMatchObject({
      transport: 'sse',
      sessionId: 'sess-1',
      disableContinuation: true,
      reasoning: 'high',
    })

    const uncached: Model<Api> = {
      ...codex,
      api: 'openai-responses',
      cost: { input: 20, output: 80, cacheRead: 0, cacheWrite: 0 },
    }
    expect(
      missedCache(
        makeUsage({ input: 300_000 }),
        makeUsage({ input: 300_200 }),
        300_000,
        uncached,
      ),
    ).toBe('')
    expect(
      missedCache(
        makeUsage({ input: 300_000 }),
        makeUsage({ input: 300_200 }),
        300_000,
        codex,
        { cacheRetention: 'none' },
      ),
    ).toBe('')
  })
})

describe('pi/extension', () => {
  test('asks over the cached session projection with sessionId + disableContinuation and compacts', async () => {
    const ctx = await setupPi({
      replies: [
        // Turn 1: where the question's threshold is 0 (builds prior history before cut point)
        {
          text: 'Initial exploration complete with details about module layout and tests.',
          usage: { input: 5_000, cacheRead: 45_000, cacheWrite: 0 },
        },
        // Turn 2: where the threshold is above 0 -> triggers judge
        {
          text: 'Merged the PR and verified all checks are green.',
          usage: {
            input: 5_000,
            cacheRead: 295_000,
            cacheWrite: 3_000,
            cacheWrite1h: 3_000,
          },
        },
        // Judge call
        {
          text: '{"next":"new task","beta":0.1,"compact":true,"reason":"PR merged"}',
          usage: { input: 200, cacheRead: 300_000 },
        },
        // Compaction summary call
        {
          text: '## Goal\nMerged PR.',
          usage: { input: 10_000, output: 100 },
        },
      ],
    })
    try {
      await ctx.session.prompt(
        'Explore the codebase and summarize the existing architecture. '.repeat(20),
      )
      await ctx.clock.flush()
      await ctx.session.prompt(
        'Now merge the PR and confirm everything passed cleanly. '.repeat(5),
      )
      await ctx.clock.flush()

      // Call 0 = Turn 1, Call 1 = Turn 2, Call 2 = Judge, Call 3 = Compaction summary
      expect(ctx.calls.length).toBe(4)
      const turnCall = ctx.calls[1]!
      const judgeCall = ctx.calls[2]!

      // Judge preserves the exact sessionId, sets disableContinuation, and carries the SystemMessage
      expect(judgeCall.options?.sessionId).toBe(ctx.sessionManager.getSessionId())
      expect(judgeCall.options?.disableContinuation).toBe(true)
      expect(judgeCall.context.messages[0]?.role).toBe('system')
      expect(judgeCall.context.messages.length).toBeGreaterThan(
        turnCall.context.messages.length,
      )
      const lastJudgeMsg = judgeCall.context.messages.at(-1)!
      expect(lastJudgeMsg.role).toBe('user')
      // The question states the threshold, and leaves out what only Claude
      // Code reloads after a compaction.
      expect(String(lastJudgeMsg.content)).toContain(
        'the cost model says to compact when `β < ',
      )
      expect(String(lastJudgeMsg.content)).not.toContain('reloads')

      // Compaction landed in session tree and verdict was logged outside LLM context
      const branch = ctx.sessionManager.getBranch()
      expect(branch.some(e => e.type === 'compaction')).toBe(true)
      expect(branch.some(e => e.type === 'custom' && e.customType === 'sparkjoy')).toBe(
        true,
      )

      const verdict = ctx.events.find(e => e.event === 'verdict')
      expect(verdict?.kind).toBe('Compacting')
      expect(verdict?.model).toBe('test-model')
      expect(verdict?.beta_threshold).toEqual(expect.any(Number))
      expect(verdict?.missed).toBe(false)
      expect(ctx.events.some(e => e.event === 'compaction' && e.phase === 'end')).toBe(
        true,
      )

      // JSONL log written to dataDir/log/<sessionId>/
      const logDir = join(ctx.dataDir, 'log', ctx.sessionManager.getSessionId())
      const files = readdirSync(logDir)
      expect(files.length).toBe(1)
      const lines = readFileSync(join(logDir, files[0]!), 'utf8').trim().split('\n')
      expect(lines.length).toBe(3) // verdict + compaction start + compaction end
      // The verdict's record keeps the model's β and the threshold the
      // question stated; Pi's own compaction is off here, so it names none.
      const logged = JSON.parse(lines[0]!)
      expect(logged.answer).toMatchObject({ beta: 0.1 })
      const stated = /β < ([\d.]+)`/.exec(String(lastJudgeMsg.content))![1]
      expect(logged.beta_threshold).toBe(Number(stated))
      expect(logged.compacts_at).toBeUndefined()
    } finally {
      ctx.cleanup()
    }
  })

  test('the verdict’s record states where the session compacts at the end of its context window: the window less what its settings reserve', async () => {
    const ctx = await setupPi({
      sparkjoy: { settings: { mode: 'classify' } },
      reserveTokens: 50_000,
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
      await ctx.session.prompt('Run work.')
      await ctx.clock.flush()

      const verdict = ctx.events.find(e => e.event === 'verdict')
      expect(verdict?.compacts_at).toBe(950_000)
    } finally {
      ctx.cleanup()
    }
  })

  test("on a router model, /compact and the session's end log the routed model's window", async () => {
    const ctx = await setupPi({
      router: true,
      contextWindow: 400_000,
      reserveTokens: 50_000,
      sparkjoy: { settings: { mode: 'off' } },
      replies: [
        { text: 'Turn 1 details. '.repeat(120), usage: { input: 30_000 } },
        { text: 'Turn 2.', usage: { input: 31_000 } },
        { text: '## Goal\nSummary.', usage: { input: 5_000, output: 80 } },
      ],
    })
    try {
      expect(ctx.session.model?.api).toBe('pi-virtual')
      await ctx.session.prompt('First prompt. '.repeat(80))
      await ctx.session.prompt('Second prompt.')
      await ctx.session.compact()
      await ctx.session.extensionRunner!.emit({
        type: 'session_shutdown',
        reason: 'quit',
      } as never)

      const logDir = join(ctx.dataDir, 'log', ctx.sessionManager.getSessionId())
      const records = readdirSync(logDir).flatMap(f =>
        readFileSync(join(logDir, f), 'utf8')
          .trim()
          .split('\n')
          .map(line => JSON.parse(line)),
      )
      const logged = (event: string) => records.find(r => r.event === event)
      for (const event of ['session.compact', 'session.end']) {
        expect(logged(event)).toMatchObject({ window: 400_000, compacts_at: 350_000 })
      }
    } finally {
      ctx.cleanup()
    }
  })

  test('classify mode records verdicts without compacting', async () => {
    const ctx = await setupPi({
      sparkjoy: { settings: { mode: 'classify' } },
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
      await ctx.session.prompt('Run work.')
      await ctx.clock.flush()

      expect(ctx.calls.length).toBe(2)
      expect(ctx.sessionManager.getBranch().some(e => e.type === 'compaction')).toBe(
        false,
      )
      expect(ctx.events[0]?.kind).toBe('Would compact')
    } finally {
      ctx.cleanup()
    }
  })

  test('asks nothing once idle where a report saved during the wait moves the idle question past the context', async () => {
    const ctx = await setupPi({
      replies: [
        {
          text: 'Working on design.',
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
        // Idle judge, which nothing should ask
        {
          text: '{"compact":true,"reason":"cache expiring"}',
          usage: { input: 200, cacheRead: 300_000 },
        },
      ],
    })
    try {
      await ctx.session.prompt('Design discussion. '.repeat(15))
      await ctx.clock.flush()
      expect(ctx.events.map(e => e.kind)).toEqual(['Kept'])

      // A compaction leaves more than the context holds in these figures.
      writeFileSync(
        join(ctx.dataDir, 'figures.json'),
        JSON.stringify({ K: 320_000, P: 30_000 }),
      )
      await ctx.clock.advance(55 * 60_000)
      expect(ctx.events.map(e => e.kind)).toEqual(['Kept'])
      expect(ctx.calls.length).toBe(2)
    } finally {
      ctx.cleanup()
    }
  })

  test('keeps at turn end, then asks again before cache lapses and compacts', async () => {
    const ctx = await setupPi({
      replies: [
        // Turn 1: where the question's threshold is 0
        {
          text: 'Initial context gathered.',
          usage: { input: 5_000, cacheRead: 45_000, cacheWrite: 0 },
        },
        // Turn 2: 1h cache write, where the threshold is above 0
        {
          text: 'Working on design.',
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
        // Idle judge at 55 minutes: compact, its reply delayed so the test
        // passes only where the clock waits for the idle check
        {
          text: '{"compact":true,"reason":"cache expiring"}',
          usage: { input: 200, cacheRead: 300_000 },
          delayMs: 40,
        },
        // Compaction summary
        {
          text: '## Goal\nIdle summary.',
          usage: { input: 5_000, output: 80 },
        },
      ],
    })
    try {
      await ctx.session.prompt('Gather requirements and list every module. '.repeat(30))
      await ctx.clock.flush()
      await ctx.session.prompt(
        'Design discussion covering API boundaries and persistence layout. '.repeat(15),
      )
      await ctx.clock.flush()

      expect(ctx.events.map(e => e.kind)).toEqual(['Kept'])
      expect(ctx.sessionManager.getBranch().some(e => e.type === 'compaction')).toBe(
        false,
      )

      // Advance 55 minutes -> idle judge fires and compacts (despite the
      // turn-end check's `usage` and `custom` entries advancing the session leaf).
      await ctx.clock.advance(55 * 60_000)
      const verdicts = ctx.events.filter(e => e.event === 'verdict')
      expect(verdicts.length).toBe(2)
      expect(verdicts[1]?.kind).toBe('Compacting')
      expect(verdicts[1]?.idle_minutes).toBe(55)
      expect(ctx.sessionManager.getBranch().some(e => e.type === 'compaction')).toBe(
        true,
      )

      // Both checks recorded their token usage via Pi 1.8.0's `pi.appendUsage`,
      // and session stats include those cached reads alongside the main turns.
      const usageEntries = ctx.sessionManager
        .getEntries()
        .filter(e => e.type === 'usage')
      expect(usageEntries.length).toBe(2)
      for (const entry of usageEntries) {
        expect(entry.kind).toBe('sparkjoy')
        expect(entry.provider).toBe('test-provider')
        expect(entry.model).toBe('test-model')
        expect(entry.usage.cacheRead).toBe(300_000)
      }
      expect(ctx.session.getSessionStats().tokens.cacheRead).toBe(
        45_000 + 295_000 + 300_000 + 300_000,
      )
    } finally {
      ctx.cleanup()
    }
  })

  // A turn end on the test model with a one-hour cache write, its context
  // `tokens`, the reply's 20 output tokens included.
  const turnAt = (tokens: number) => ({
    text: 'Read the module.',
    usage: {
      input: 5_000,
      cacheRead: tokens - 8_020,
      cacheWrite: 3_000,
      cacheWrite1h: 3_000,
    },
  })

  // What `/sparkjoy` bare says in `ctx`'s session.
  const status = async (ctx: Awaited<ReturnType<typeof setupPi>>) => {
    const notes: string[] = []
    await ctx.session.extensionRunner!.getCommand('sparkjoy')!.handler('', {
      hasUI: true,
      model: ctx.session.model,
      thinkingLevel: ctx.session.thinkingLevel,
      sessionManager: ctx.sessionManager,
      modelRegistry: new ModelRegistry(ctx.session.modelRuntime),
      isIdle: () => true,
      getContextUsage: () => undefined,
      compact: () => {},
      ui: { notify: (msg: string) => notes.push(msg) },
    } as never)
    return notes.join('\n')
  }

  test('asks at a turn end only where the question’s threshold is above 0, and says where that starts', async () => {
    // With the test model's figures on a 1M window, the threshold first rises
    // above 0, to 0.01, at 62,777 tokens.
    const ctx = await setupPi({
      replies: [
        turnAt(62_000),
        turnAt(63_000),
        {
          text: '{"compact":false,"reason":"mid-task"}',
          usage: { input: 200, cacheRead: 63_000 },
        },
      ],
    })
    try {
      await ctx.session.prompt('Read the module.')
      await ctx.clock.flush()
      expect(ctx.calls.length).toBe(1)
      expect(ctx.events).toEqual([])

      await ctx.session.prompt('Read the next one.')
      await ctx.clock.flush()
      expect(ctx.calls.length).toBe(3)
      expect(String(ctx.calls[2]!.context.messages.at(-1)!.content)).toContain(
        'the cost model says to compact when `β < 0.01`',
      )
      expect(ctx.events.map(e => [e.tokens, e.beta_threshold])).toEqual([
        [63_000, 0.01],
      ])

      expect(await status(ctx)).toContain(
        'at turn ends from 63k and in idle sessions from 26k, the sizes where compacting can first be worthwhile.',
      )
    } finally {
      ctx.cleanup()
    }
  })

  // Below 62,777 tokens, where the threshold first rises above 0 on any window
  // larger.
  test('on a 50k window, where the question’s threshold is 0 at every size, asks only once the session sits idle', async () => {
    const ctx = await setupPi({
      contextWindow: 50_000,
      replies: [
        turnAt(40_000),
        {
          text: '{"compact":false,"reason":"mid-task"}',
          usage: { input: 200, cacheRead: 40_000 },
        },
      ],
    })
    try {
      await ctx.session.prompt('Read the module.')
      await ctx.clock.flush()
      expect(ctx.calls.length).toBe(1)
      expect(ctx.events).toEqual([])

      await ctx.clock.advance(55 * 60_000)
      expect(ctx.calls.length).toBe(2)
      expect(ctx.events.map(e => e.idle_minutes)).toEqual([55])

      expect(await status(ctx)).toContain(
        'It checks whether to compact only in idle sessions, from 25k, where compacting can first be worthwhile.',
      )
    } finally {
      ctx.cleanup()
    }
  })

  test("on a router model, /sparkjoy just after a compaction works from the routed model's window", async () => {
    const ctx = await setupPi({
      router: true,
      contextWindow: 50_000,
      replies: [
        { text: 'Turn 1 details. '.repeat(120), usage: { input: 30_000 } },
        { text: 'Turn 2.', usage: { input: 31_000 } },
        { text: '## Goal\nSummary.', usage: { input: 5_000, output: 80 } },
      ],
    })
    try {
      await ctx.session.prompt('First prompt. '.repeat(80))
      await ctx.session.prompt('Second prompt.')
      await ctx.session.compact()
      expect(ctx.sessionManager.getBranch().at(-1)?.type).toBe('compaction')

      // As on the 50k window above, not the 1M fallback a router's own
      // undeclared window would give.
      expect(await status(ctx)).toContain('only in idle sessions,')
    } finally {
      ctx.cleanup()
    }
  })

  test('flags a prompt-cache miss on turn-end judge call', async () => {
    const ctx = await setupPi({
      replies: [
        {
          text: 'Reply.',
          usage: {
            input: 5_000,
            cacheRead: 295_000,
            cacheWrite: 3_000,
            cacheWrite1h: 3_000,
          },
        },
        {
          text: '{"compact":false,"reason":"keep"}',
          usage: { input: 270_000, cacheRead: 30_000 },
        },
      ],
    })
    try {
      await ctx.session.prompt('Work.')
      await ctx.clock.flush()

      expect(ctx.events[0]?.missed).toBe(true)
      expect(ctx.events[0]?.line).toContain(
        'after missing the prompt cache (read 30k of 300k; /sparkjoy report lists the misses)',
      )
    } finally {
      ctx.cleanup()
    }
  })

  test('off mode asks nothing and late idle wake skips cleanly', async () => {
    const offCtx = await setupPi({
      sparkjoy: { settings: { mode: 'off' } },
      replies: [
        {
          text: 'Done.',
          usage: { input: 5_000, cacheRead: 300_000, cacheWrite: 3_000 },
        },
      ],
    })
    try {
      await offCtx.session.prompt('Work.')
      await offCtx.clock.flush()
      expect(offCtx.calls.length).toBe(1)
      expect(offCtx.events.length).toBe(0)
    } finally {
      offCtx.cleanup()
    }

    // Late wake (machine slept past due + LATE_MS) skips idle judge
    const sleepCtx = await setupPi({
      contextWindow: 200_000,
      replies: [
        // Where the question's threshold is 0, above where it starts asking in an idle session, 5m cache
        {
          text: 'Done.',
          usage: {
            input: 5_000,
            cacheRead: 42_000,
            cacheWrite: 3_000,
            cacheWrite1h: 0,
          },
        },
      ],
    })
    try {
      await sleepCtx.session.prompt('Work.')
      await sleepCtx.clock.flush()
      expect(sleepCtx.calls.length).toBe(1)

      // Jump 10 minutes at once (> 4m + 1m LATE_MS)
      await sleepCtx.clock.jump(10 * 60_000)
      expect(sleepCtx.calls.length).toBe(1)
      expect(sleepCtx.events.length).toBe(0)
    } finally {
      sleepCtx.cleanup()
    }
  })

  // Pi's own cache warmer runs here on fake timers, as sparkjoy does.
  test.each([
    { failed: false, asks: 'once Pi stops keeping the cache warm' },
    { failed: true, asks: 'nothing where the last refresh failed' },
  ])('asks an idle session $asks', async ({ failed }) => {
    const refresh: ScriptReply = {
      text: 'Done',
      usage: { cacheRead: 303_000, output: 1 },
    }
    const answer: ScriptReply = {
      text: '{"compact":false,"reason":"keep on idle"}',
      usage: { input: 200, cacheRead: 303_000 },
    }
    jest.useFakeTimers({ now: 1_700_000_000_000 })
    const ctx = await setupPi({
      cacheWarming: 'idle',
      promptCache: { short: 300, long: 3_600 },
      sparkjoy: {
        now: Date.now,
        setTimer: (fn, ms) => setTimeout(fn, ms),
        clearTimer: clearTimeout,
      },
      replies: [
        {
          text: 'Done.',
          usage: { cacheRead: 300_000, cacheWrite: 3_000, cacheWrite1h: 0 },
        },
        answer,
        ...Array(5).fill(refresh),
        failed ? { ...refresh, stopReason: 'error' } : refresh,
        answer,
      ],
    })
    const minutes = async (n: number) => {
      for (let i = 0; i < n * 12; i++) {
        jest.advanceTimersByTime(5_000)
        for (let j = 0; j < 50; j++) await Promise.resolve()
      }
    }
    try {
      await ctx.session.prompt('Work.')
      await minutes(30)
      expect(ctx.calls.filter(c => c.options?.maxTokens === 1).length).toBe(6)
      expect(ctx.events.map(e => e.idle_minutes)).toEqual([undefined])

      await minutes(5)
      expect(ctx.events.map(e => e.idle_minutes)).toEqual(
        failed ? [undefined] : [undefined, 31],
      )
    } finally {
      ctx.cleanup()
      jest.useRealTimers()
    }
  })

  test('/sparkjoy command persists mode, bias, and instructions', async () => {
    const ctx = await setupPi({ replies: [] })
    try {
      const cmd = ctx.session.extensionRunner?.getCommand('sparkjoy')
      expect(cmd).toBeDefined()
      const fakeCmdCtx = {
        hasUI: false,
        model: ctx.session.model,
        thinkingLevel: ctx.session.thinkingLevel,
        sessionManager: ctx.sessionManager,
        modelRegistry: ctx.session.modelRuntime,
        isIdle: () => true,
        getContextUsage: () => undefined,
        compact: () => {},
        ui: { notify: () => {} },
      } as never

      await cmd!.handler('classify', fakeCmdCtx)
      await cmd!.handler('compact_bias 1', fakeCmdCtx)
      await cmd!.handler('compact_bias', fakeCmdCtx) // bare `/sparkjoy compact_bias` must not reset to 0
      await cmd!.handler('instructions Keep while PR is open', fakeCmdCtx)

      const saved = JSON.parse(readFileSync(join(ctx.dataDir, 'settings.json'), 'utf8'))
      expect(saved).toEqual({
        mode: 'classify',
        compact_bias: 1,
        instructions: 'Keep while PR is open',
      })
    } finally {
      ctx.cleanup()
    }
  })

  test('/sparkjoy off cancels an already-armed idle timer', async () => {
    const ctx = await setupPi({
      contextWindow: 200_000,
      replies: [
        // Where the question's threshold is 0, above where it starts asking in an idle session, 5m cache -> arms idle timer
        {
          text: 'Mid-task reply.',
          usage: {
            input: 5_000,
            cacheRead: 42_000,
            cacheWrite: 3_000,
            cacheWrite1h: 0,
          },
        },
        // Should never be called once `/sparkjoy off` cancels the timer
        {
          text: '{"compact":true,"reason":"should not fire"}',
          usage: { input: 200, cacheRead: 50_000 },
        },
      ],
    })
    try {
      await ctx.session.prompt('Start work.')
      await ctx.clock.flush()
      expect(ctx.calls.length).toBe(1)
      expect(ctx.clock.pendingCount()).toBe(1)

      const cmd = ctx.session.extensionRunner?.getCommand('sparkjoy')
      expect(cmd).toBeDefined()
      await cmd!.handler('off', {
        hasUI: false,
        model: ctx.session.model,
        thinkingLevel: ctx.session.thinkingLevel,
        sessionManager: ctx.sessionManager,
        modelRegistry: ctx.session.modelRuntime,
        isIdle: () => true,
        getContextUsage: () => undefined,
        compact: () => {},
        ui: { notify: () => {} },
      } as never)

      expect(ctx.clock.pendingCount()).toBe(0)
      await ctx.clock.advance(4 * 60_000)
      expect(ctx.calls.length).toBe(1)
      expect(ctx.events.length).toBe(0)
    } finally {
      ctx.cleanup()
    }
  })

  test('reports compaction error in transcript, arms idle retry, and ignores errored turns', async () => {
    // 1. Single-turn compaction fails with "Nothing to compact", must still emit
    //    the error entry (own `session_before_compact` must not bump `changes`)
    //    and schedule the idle timer.
    const errCompactCtx = await setupPi({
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
      await errCompactCtx.session.prompt('Short turn.')
      await errCompactCtx.clock.flush()

      const customEntries = errCompactCtx.sessionManager
        .getBranch()
        .filter(e => e.type === 'custom' && e.customType === 'sparkjoy')
      expect(
        customEntries.some(
          e =>
            e.type === 'custom' &&
            String((e.data as { text?: string })?.text).includes("Didn't compact"),
        ),
      ).toBe(true)

      // Idle timer must still be armed after failed compaction
      await errCompactCtx.clock.advance(55 * 60_000)
      const verdicts = errCompactCtx.events.filter(e => e.event === 'verdict')
      expect(verdicts.length).toBe(2)
      expect(verdicts[1]?.idle_minutes).toBe(55)
    } finally {
      errCompactCtx.cleanup()
    }

    // 2. Turn ending in `stopReason: 'error'` or `'length'` must not trigger a judge call.
    const failedTurnCtx = await setupPi({
      replies: [
        {
          text: '',
          stopReason: 'error',
          errorMessage: 'invalid_request_error: bad input',
          usage: { input: 5_000, cacheRead: 295_000 },
        },
        {
          text: 'Truncated reply...',
          stopReason: 'length',
          usage: { input: 5_000, cacheRead: 295_000 },
        },
      ],
    })
    try {
      await failedTurnCtx.session.prompt('Trigger error.')
      await failedTurnCtx.clock.flush()
      await failedTurnCtx.session.prompt('Trigger length truncation.')
      await failedTurnCtx.clock.flush()
      expect(failedTurnCtx.calls.length).toBe(2)
      expect(failedTurnCtx.events.length).toBe(0)
    } finally {
      failedTurnCtx.cleanup()
    }
  })

  test('loads cleanly in Pi CLI and plain Node.js from a packed tarball', () => {
    const repoRoot = join(import.meta.dir, '..')
    const dir = mkdtempSync(join(tmpdir(), 'sparkjoy-pi-clean-'))
    const agentDir = join(dir, 'agent')
    try {
      const pack = spawnSync(
        process.execPath,
        ['pm', 'pack', '--destination', dir, '--quiet'],
        { cwd: repoRoot, encoding: 'utf8' },
      )
      expect(pack.status).toBe(0)
      const tarball = pack.stdout.trim()
      const untar = spawnSync('tar', ['-xzf', tarball, '-C', dir], {
        encoding: 'utf8',
      })
      expect(untar.status).toBe(0)
      const pkg = join(dir, 'package')

      const piBin = join(repoRoot, 'node_modules/.bin/pi')
      const res = spawnSync(
        piBin,
        [
          '--offline',
          '--no-session',
          '--no-skills',
          '--no-extensions',
          '-e',
          pkg,
          '--mode',
          'rpc',
        ],
        {
          input: '{"type":"get_commands"}\n',
          encoding: 'utf8',
          env: { ...process.env, PI_CODING_AGENT_DIR: agentDir },
        },
      )
      expect(res.status).toBe(0)
      expect(res.stderr).not.toContain('Failed to load extension')
      expect(res.stdout).toContain('"name":"sparkjoy"')

      const manifest = JSON.parse(readFileSync(join(pkg, 'package.json'), 'utf8')) as {
        name: string
        exports: Record<string, { types: string; default: string }>
      }
      for (const entry of Object.values(manifest.exports)) {
        expect(existsSync(join(pkg, entry.types))).toBe(true)
      }
      for (const asset of [
        'model/report.py',
        'model/report.py.lock',
        'model/fit.py',
        'model/harnesses.py',
        'docs/figures.json',
        'assets/logo-light.svg',
        'assets/icon.svg',
      ]) {
        expect(existsSync(join(pkg, asset))).toBe(true)
      }

      // Import every declared export via its package specifier in plain Node.js
      // from inside `node_modules/` (where Node refuses raw `.ts` stripping).
      const consumer = join(dir, 'consumer')
      const pkgMount = join(consumer, 'node_modules', ...manifest.name.split('/'))
      mkdirSync(join(pkgMount, '..'), { recursive: true })
      renameSync(pkg, pkgMount)
      symlinkSync(
        join(repoRoot, 'node_modules', '@earendil-works'),
        join(consumer, 'node_modules', '@earendil-works'),
      )
      const specifiers = Object.keys(manifest.exports).map(
        sub => `${manifest.name}/${sub.slice(2)}`,
      )
      const nodeRes = spawnSync(
        'node',
        [
          '--input-type=module',
          '-e',
          `for (const s of ${JSON.stringify(specifiers)}) { const m = await import(s); if (!Object.keys(m).length) process.exit(1); }`,
        ],
        { cwd: consumer, encoding: 'utf8' },
      )
      expect(nodeRes.stderr).toBe('')
      expect(nodeRes.status).toBe(0)
    } finally {
      rmSync(dir, { recursive: true, force: true })
    }
  }, 30_000)

  test('skips post-auto-compaction turn ends and handles session dispose cleanly', async () => {
    // 1. Auto-compaction right before agent_settled leaves no post-compaction
    //    assistant message; sparkjoy must not judge on stale pre-compaction usage.
    const autoCtx = await setupPi({
      contextWindow: 200_000,
      reserveTokens: 20_000,
      keepRecentTokens: 100,
      replies: [
        {
          text: 'Turn 1 details. '.repeat(120),
          usage: { input: 1_000, cacheRead: 30_000, cacheWrite: 0 },
        },
        {
          text: 'Turn 2 crosses threshold.',
          usage: { input: 1_000, cacheRead: 189_000, cacheWrite: 0 },
        },
        {
          text: '## Goal\nAuto-compacted summary.',
          usage: { input: 5_000, output: 80 },
        },
      ],
    })
    try {
      await autoCtx.session.prompt('First prompt. '.repeat(80))
      await autoCtx.clock.flush()
      await autoCtx.session.prompt('Second prompt.')
      await autoCtx.clock.flush()
      expect(autoCtx.calls.length).toBe(3)
      expect(autoCtx.events).toEqual([])
    } finally {
      autoCtx.cleanup()
    }

    // 2. Disposing the session mid-judge drops the verdict cleanly without
    //    throwing stale ExtensionContext unhandled rejections.
    const unhandled: unknown[] = []
    const onReject = (reason: unknown) => unhandled.push(reason)
    process.on('unhandledRejection', onReject)
    const disposeCtx = await setupPi({
      replies: [
        {
          text: 'Done.',
          usage: { input: 5_000, cacheRead: 295_000, cacheWrite: 3_000 },
        },
        {
          text: '{"compact":false,"reason":"keep"}',
          usage: { input: 200, cacheRead: 298_000 },
          delayMs: 80,
        },
      ],
    })
    try {
      await disposeCtx.session.prompt('Work.')
      const started = disposeCtx.clock.start()
      while (disposeCtx.calls.length < 2) await new Promise(r => setTimeout(r, 1))
      // Judge call is in flight; dispose the session before it resolves.
      disposeCtx.session.dispose()
      await Promise.all(started)
      expect(unhandled).toEqual([])
      expect(disposeCtx.events.map(e => e.kind)).toEqual(['Dropped the verdict'])
    } finally {
      process.off('unhandledRejection', onReject)
      disposeCtx.cleanup()
    }
  })

  test('merges concurrent settings.json edits and fires idle checks when contextWindow is 0', async () => {
    const ctx = await setupPi({
      contextWindow: 0,
      replies: [
        // 50k on 1M fallback window: threshold 0 at turn end, above idleStart (35k)
        {
          text: 'Read module.',
          usage: {
            input: 5_000,
            cacheRead: 42_000,
            cacheWrite: 3_000,
            cacheWrite1h: 0,
          },
        },
        {
          text: '{"compact":false,"reason":"keep on idle"}',
          usage: { input: 200, cacheRead: 50_000 },
        },
      ],
    })
    try {
      // Another Pi session writes `mode: 'classify'` to settings.json; our
      // `/sparkjoy compact_bias 1` must preserve `mode: 'classify'`.
      mkdirSync(ctx.dataDir, { recursive: true })
      writeFileSync(
        join(ctx.dataDir, 'settings.json'),
        JSON.stringify({ mode: 'classify', compact_bias: 0 }),
      )
      const cmd = ctx.session.extensionRunner!.getCommand('sparkjoy')!
      await cmd.handler('compact_bias 1', {
        hasUI: false,
        model: ctx.session.model,
        thinkingLevel: ctx.session.thinkingLevel,
        sessionManager: ctx.sessionManager,
        modelRegistry: ctx.session.modelRegistry,
        isIdle: () => true,
        getContextUsage: () => undefined,
        compact: () => {},
        ui: { notify: () => {} },
      } as never)
      expect(
        JSON.parse(readFileSync(join(ctx.dataDir, 'settings.json'), 'utf8')),
      ).toEqual({ mode: 'classify', compact_bias: 1 })

      // Switch back to `on` with `compact_bias 0` and verify idle timer fires
      // even when `model.contextWindow === 0` (`getContextUsage()` is undefined).
      writeFileSync(
        join(ctx.dataDir, 'settings.json'),
        JSON.stringify({ mode: 'on', compact_bias: 0 }),
      )
      await ctx.session.prompt('Work.')
      await ctx.clock.flush()
      expect(ctx.clock.pendingCount()).toBe(1)

      await ctx.clock.advance(4 * 60_000)
      expect(ctx.events.map(e => [e.kind, e.idle_minutes])).toEqual([['Kept', 4]])
    } finally {
      ctx.cleanup()
    }
  })

  test('/sparkjoy report runs model/report.py on persisted Pi sessions and saves figures.json', async () => {
    const dir = mkdtempSync(join(tmpdir(), 'sparkjoy-pi-report-e2e-'))
    const agentDir = join(dir, 'agent')
    const sessionsDir = join(dir, 'sessions')
    const dataDir = join(dir, 'data')
    const events: SparkjoyPiVerdict[] = []
    let replyIndex = 0

    const model: Model<Api> = {
      id: 'claude-opus-5-5',
      name: 'Claude Opus 5.5',
      api: 'anthropic-messages',
      provider: 'anthropic',
      baseUrl: 'https://example.invalid',
      reasoning: false,
      input: ['text'],
      cost: { input: 4, output: 20, cacheRead: 0.2, cacheWrite: 8 },
      contextWindow: 1_000_000,
      maxTokens: 16_000,
    }

    const replies: ScriptReply[] = [
      // Turn 1: below turn-end start (~102k), grows context
      {
        text: 'Initial exploration. '.repeat(60),
        usage: {
          input: 100,
          output: 500,
          cacheRead: 50_000,
          cacheWrite: 10_000,
          cacheWrite1h: 10_000,
        },
      },
      // Turn 2: crosses turn-end start; judge misses cache and keeps
      {
        text: 'Middle of implementation. '.repeat(60),
        usage: {
          input: 100,
          output: 600,
          cacheRead: 290_000,
          cacheWrite: 10_000,
          cacheWrite1h: 10_000,
        },
      },
      {
        text: '{"compact":false,"beta":1.2,"reason":"still implementing feature"}',
        usage: {
          input: 200,
          output: 80,
          cacheRead: 20_000,
          cacheWrite: 280_000,
          cacheWrite1h: 280_000,
        },
      },
      // Turn 3: crosses turn-end start; judge hits cache and compacts
      {
        text: 'Finished the feature and verified tests. '.repeat(60),
        usage: {
          input: 100,
          output: 700,
          cacheRead: 440_000,
          cacheWrite: 10_000,
          cacheWrite1h: 10_000,
        },
      },
      {
        text: '{"compact":true,"beta":0.1,"reason":"feature complete"}',
        usage: {
          input: 200,
          output: 80,
          cacheRead: 449_000,
          cacheWrite: 900,
          cacheWrite1h: 900,
        },
      },
      // Compaction summary call
      {
        text: 'Summary of completed feature work.',
        usage: { input: 500, output: 2_500, cacheRead: 449_000, cacheWrite: 0 },
      },
      // Turn 4 (post-compaction)
      {
        text: 'Starting next task.',
        usage: {
          input: 100,
          output: 400,
          cacheRead: 4_000,
          cacheWrite: 24_000,
          cacheWrite1h: 24_000,
        },
      },
    ]

    const provider = createProvider({
      id: 'anthropic',
      name: 'Anthropic',
      baseUrl: 'https://example.invalid',
      auth: {
        apiKey: { name: 'test', resolve: async () => ({ auth: { apiKey: 'test' } }) },
      },
      models: [model],
      api: {
        stream: () => {
          throw new Error('Expected streamSimple()')
        },
        streamSimple: (m, _context) => {
          const reply = replies[replyIndex++] ?? {
            text: 'Summary.',
            usage: { input: 100, output: 100 },
          }
          const usage = makeUsage(reply.usage)
          usage.cost = calculateCost(m, usage)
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
                usage,
                stopReason: 'stop',
                timestamp: Date.now(),
              },
            })
            stream.end()
          })
          return stream
        },
      },
    })

    const modelRuntime = await ModelRuntime.create({
      modelsPath: null,
      refreshOnCreate: false,
    })
    modelRuntime.registerNativeProvider(provider)

    const sessionManager = SessionManager.create(dir, sessionsDir)
    const settingsManager = SettingsManager.inMemory({
      compaction: { enabled: false, keepRecentTokens: 10 },
      cacheWarming: 'off',
    })
    const extension = createSparkjoyExtension({
      dataDir,
      allowHeadless: true,
      onEvent: e => events.push(e),
    })
    const resourceLoader = new DefaultResourceLoader({
      cwd: dir,
      agentDir,
      settingsManager,
      noExtensions: true,
      noSkills: true,
      noPromptTemplates: true,
      noThemes: true,
      extensionFactories: [extension],
    })
    await resourceLoader.reload()

    const { session } = await createAgentSession({
      cwd: dir,
      agentDir,
      model,
      thinkingLevel: 'off',
      modelRuntime,
      sessionManager,
      settingsManager,
      resourceLoader,
    })

    const waitForEvents = async (count: number) => {
      const deadline = Date.now() + 5_000
      while (events.length < count && Date.now() < deadline) {
        await new Promise(r => setTimeout(r, 15))
      }
      expect(events.length).toBeGreaterThanOrEqual(count)
    }

    let htmlPath = ''
    try {
      await session.prompt('Investigate the report pipeline.')
      await new Promise(r => setTimeout(r, 25))
      await session.prompt('Implement the first part.')
      await waitForEvents(1) // Kept (cache miss)
      await session.prompt('Finish up and test.')
      await waitForEvents(4) // Compacting + compaction start + compaction end
      await session.prompt('Start a new unrelated task.')
      await new Promise(r => setTimeout(r, 25))

      const cmd = session.extensionRunner!.getCommand('sparkjoy')!
      // Autocomplete includes `report`.
      const completions = await cmd.getArgumentCompletions?.('rep')
      expect(completions?.map(c => c.value)).toEqual(['report'])

      // Unknown flag surfaces report.py's argparse error cleanly.
      const notices: Array<{ msg: string; level?: string }> = []
      const cmdCtx = {
        hasUI: true,
        model: session.model,
        thinkingLevel: session.thinkingLevel,
        sessionManager,
        modelRegistry: session.extensionRunner!.getModelRegistry(),
        isIdle: () => true,
        getContextUsage: () => undefined,
        compact: () => {},
        signal: undefined,
        ui: {
          notify: (msg: string, level?: string) => notices.push({ msg, level }),
          setStatus: () => {},
        },
      } as never

      await cmd.handler('report --bogus', cmdCtx)
      expect(notices[0]?.level).toBe('error')
      expect(notices[0]?.msg).toContain('unrecognized arguments: --bogus')

      // Missing `uv` on PATH reports the install hint cleanly (CC #4).
      notices.length = 0
      const savedPath = process.env.PATH
      try {
        process.env.PATH = ''
        await cmd.handler('report --no-open', cmdCtx)
      } finally {
        process.env.PATH = savedPath
      }
      expect(notices[0]?.level).toBe('error')
      expect(notices[0]?.msg).toBe(
        'sparkjoy report needs uv (https://docs.astral.sh/uv/).',
      )

      // Real `/sparkjoy report --no-open` runs `uv run --script --locked model/report.py --harness pi`.
      notices.length = 0
      await cmd.handler('report --no-open', cmdCtx)
      expect(notices.length).toBe(1)
      expect(notices[0]?.level).toBe('info')
      const outLines = notices[0]!.msg.split('\n').filter(Boolean)
      htmlPath = outLines.at(-1)!
      expect(htmlPath).toMatch(/sparkjoy-report-.*\.html$/)

      const html = readFileSync(htmlPath, 'utf8')
      expect(html).toContain('Investigate the report pipeline.')
      // A thin window's page compares no costs, and leaves out the bias and the fitted figures.
      expect(html).not.toContain('Without sparkjoy')
      expect(html).not.toContain('400k default')
      expect(html).toContain('Checks that missed the prompt cache')
      expect(html).not.toContain('id="compact-bias"')
      expect(notices[0]!.msg).toContain('Saved figures fitted to these sessions')
      expect(notices[0]!.msg).toContain('1 of 2 missed the prompt cache')

      const savedFigures = readFiguresFile(join(dataDir, 'figures.json'))
      expect(savedFigures).toBeDefined()
      expect(typeof savedFigures?.K).toBe('number')
      expect(typeof savedFigures?.SUMMARY).toBe('number')
      // Price keys stay unset so switching models keeps live per-model pricing.
      expect(savedFigures?.INPUT).toBeUndefined()
      expect(savedFigures?.WRITE).toBeUndefined()
      expect(savedFigures?.OUTPUT).toBeUndefined()
      expect(savedFigures?.PRICE).toBeUndefined()

      // Pi saves figures only where its checks read them, so a file path is rejected.
      await expect(
        generateReport({
          harness: 'pi',
          sourceDir: sessionsDir,
          dataDir,
          figures: join(dir, 'copy', 'figures.json'),
          extraArgs: ['--no-open'],
        }),
      ).rejects.toThrow('A Pi report saves figures only to `figures.json`')
    } finally {
      session.dispose()
      if (htmlPath) rmSync(htmlPath, { force: true })
      rmSync(dir, { recursive: true, force: true })
    }
  }, 30_000)
})
