import type {
  ContextWindowSource,
  ModelUsage,
  On,
  SessionContextBreakdown,
  TurnUsage,
} from 'claude-code'
import { type Engine, expect, mock, test } from 'claude-code/testing'
import { messageKey } from '../hooks/register'

const USAGE = {
  input_tokens: 0,
  output_tokens: 0,
  cache_creation_input_tokens: 0,
  cache_read_input_tokens: 0,
}
const COMPACT =
  '{"mistake_likely": false, "relevant_share": 10, "compact": true, "reason": "the PR merged"}'
const KEEP = '{"compact": false, "reason": "mid-debug"}'
const said = (text: string) => ({ role: 'user' as const, text, toolUses: [] })
const SUMMARY = { messages: [said('summary')] }
// The announcement of a compaction made while the conversation was the one
// message `m0`.
const ANNOUNCED = {
  'compacting:s1': { at: '489k tokens', messages: [messageKey(said('m0'))] },
}

// How long a session sits idle before it is asked, on a one-hour cache and on
// a five-minute one.
const IDLE = 55 * 60_000
const IDLE_5M = 4 * 60_000

// What a turn's requests wrote to the prompt cache: all of it for an hour, as
// on a subscription.
const HOUR = {
  ...USAGE,
  cache_creation_input_tokens: 3_000,
  ephemeral_5m_input_tokens: 0,
  ephemeral_1h_input_tokens: 3_000,
  model: 'claude-opus-5-5',
}

// All of it for five minutes, as on an API key.
const FIVE_MINUTES = {
  ...HOUR,
  ephemeral_5m_input_tokens: 3_000,
  ephemeral_1h_input_tokens: 0,
}

// The user's home, and sparkjoy's data folder there.
const HOME = '/home/u'
const DATA = `${HOME}/.claude/plugins/data/sparkjoy-sparkjoy`
const TRANSCRIPT = `${HOME}/.claude/projects/-work/s1.jsonl`

// Stands for the engine beneath the mod: a context of `tokens` until `resize`
// changes it or a compaction leaves it unmeasured, the rate-limit windows
// `rateLimits` (a subscription's five-hour and weekly ones unless told
// otherwise), turns that end reporting `usage` (`HOUR` unless told
// otherwise), a fork that answers `verdict` after a turn and `idleVerdict`
// after an idle wait, each after `forkMs` (`null`: an empty reply) and
// reporting `forkUsage` (the whole context read from the cache unless told
// otherwise),
// compactions that take `compactMs` and fail `compactFailures` times before
// one succeeds, a turn whose end settles after `endMs`, a store holding
// `stored` (what an earlier process left), a conversation of user messages
// with the texts `conversation`, which a turn adds a message to and a
// compaction its summary, a data folder at `data` (`DATA` unless told
// otherwise, and null for one Claude Code can't make), a figures file there
// holding `saved` (none when undefined), saved when the test starts or `save`
// last saved it,
// settings that take each change the mod makes, Claude Code's auto-compaction
// on a window of `autoWindow` (the model's unless told otherwise, and null
// where it is off) that `autoSource` set, estimating that the next request
// adds `pending` to the context, and a record of what it was asked.
function engine(
  on: On,
  {
    tokens = 500_000,
    window = 1_000_000,
    verdict = COMPACT as string | null,
    idleVerdict = COMPACT as string | null,
    forkMs = 0,
    forkUsage = undefined as ModelUsage | undefined,
    endMs = 0,
    compactMs = 0,
    compactFailures = 0,
    stored = {} as Record<string, unknown>,
    conversation = ['m0'],
    rateLimits = [
      { kind: 'five_hour', percentUsed: 10 },
      { kind: 'seven_day', percentUsed: 30 },
    ],
    usage = HOUR as TurnUsage,
    data = DATA as string | null,
    saved = undefined as string | undefined,
    autoWindow = undefined as number | null | undefined,
    autoSource = 'model-default' as ContextWindowSource,
    pending = 0,
    isUsageBroken = false,
  } = {},
) {
  const clock = mock.clock(on)
  let savedAt = clock.now()
  let size: number | undefined = tokens
  let failures = compactFailures
  const messages = [...conversation]
  const forks: string[] = []
  // The instructions of each compaction the mod made, `''` for none.
  const compactions: string[] = []
  // Each of Claude Code's own compactions that went ahead, by its trigger.
  const own: string[] = []
  // Each slash command run, registered, and prompt submitted.
  const commands: string[] = []
  const registered: string[] = []
  const prompts: string[] = []
  // Each change the mod made to its settings.
  const sets: { key: string; value: unknown }[] = []
  const logs: string[] = []

  // The files the mod wrote, by path.
  const files: Record<string, string> = {}

  mock.store(on, stored)
  on('session.id', () => ({ value: 's1' }))
  on('session.info', () => ({ value: { transcriptPath: TRANSCRIPT } }))
  on('session.version', () => ({ value: { version: '2.1.332', base: '2.1.332' } }))
  on('process.hookEnv', () => {
    if (data === null) throw new Error('EACCES: permission denied, mkdir')
    return { value: { CLAUDE_PLUGIN_DATA: data } }
  })
  on('fs.read', (_, e) => {
    const written = files[e.path]
    if (written !== undefined) return { value: written }
    if (e.path !== `${data}/figures.json` || saved === undefined)
      throw new Error(`ENOENT: no such file or directory, open '${e.path}'`)
    return { value: saved }
  })
  on('fs.stat', (_, e) => {
    if (e.path !== `${data}/figures.json` || saved === undefined)
      throw new Error(`ENOENT: no such file or directory, stat '${e.path}'`)
    return {
      value: { kind: 'file', size: saved.length, mtimeMs: savedAt, isLink: false },
    }
  })
  // A folder exists once a file is written in it.
  const within = (folder: string) =>
    Object.keys(files).filter(path => path.startsWith(`${folder}/`))
  on('fs.exists', (_, e) => ({ value: e.path in files || within(e.path).length > 0 }))
  on('fs.list', (_, e) => ({
    value: within(e.path).map(path => ({
      name: path.slice(e.path.length + 1),
      kind: 'file' as const,
      size: files[path]!.length,
      mtimeMs: 0,
      isLink: false,
    })),
  }))
  on('fs.write', (_, e) => {
    files[e.path] = e.text
    return { value: undefined }
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('turn.start', (_, e) => {
    messages.push(e.turnId)
    return { turnId: e.turnId }
  })
  on('session.messages', () => ({ value: messages.map(said) }))
  // A request whose response asks for nothing more, and streams no chunks.
  // oxlint-disable-next-line require-yield
  on('turn.step', async function* (_, e) {
    return {
      turnId: e.turnId,
      index: e.index,
      answer: '',
      toolUses: [],
      stopReason: 'end_turn' as const,
      usage: null,
    }
  })
  on('turn.complete', async (_, e) => {
    // A held wait resolves only on an advance, so a turn the test awaits
    // whole takes none.
    if (endMs > 0) await clock.sleep(endMs)
    return { text: e.answer }
  })
  on('session.end', (_, e) => ({ sessionId: e.sessionId }))
  on('ui.log', (_, e) => {
    if (e.to !== 'debug') logs.push(e.text)
    return { value: undefined }
  })
  // Claude Code compacts 33k short of its window, as 2.1.334 does.
  on('session.usage', (_, e) => {
    if (isUsageBroken) throw new Error('usage unavailable')
    const raw = autoWindow ?? window
    const breakdown = {
      totalTokens: (size ?? 0) + pending,
      rawMaxTokens: raw,
      autocompactSource: autoWindow === null ? 'auto' : autoSource,
      autoCompactThreshold: autoWindow === null ? undefined : raw - 33_000,
      isAutoCompactEnabled: autoWindow !== null,
    } as SessionContextBreakdown
    const context = { tokens: size, window, ...(e.breakdown && { breakdown }) }
    return { value: { startedAt: 0, rateLimits, context } }
  })
  on('model.fork', async (_, e) => {
    forks.push(e.prompt)
    // What the fork read: the context as it was sent.
    const usage = forkUsage ?? { ...USAGE, cache_read_input_tokens: size ?? 0 }
    await clock.sleep(forkMs)
    const answer = e.prompt.includes('minutes ago') ? idleVerdict : verdict
    if (answer === null)
      return { value: { isAnswered: false, reason: 'empty-reply', usage } }
    return { value: { isAnswered: true, text: answer, usage } }
  })
  // A plugin's `$.session.compact` reaches here as the plugin made it, with no
  // `trigger`; the engine stamps it `plugin`.
  on('session.compact', async (_, e) => {
    if (compactMs > 0) await clock.sleep(compactMs)
    if (failures-- > 0) throw new Error('a turn is in flight')
    if (e.trigger === undefined || e.trigger === 'plugin')
      compactions.push(e.instructions ?? '')
    else own.push(e.agentId === undefined ? e.trigger : `${e.trigger} ${e.agentId}`)
    // Claude Code measures the context again only at the next request.
    size = undefined
    messages.push(`summary ${compactions.length}`)
    return SUMMARY
  })
  on('command.run', (_, e) => {
    commands.push(e.command)
    return { text: '' }
  })
  on('command.register', (_, e) => {
    registered.push(e.name)
    return { value: { command: e.name } }
  })
  on('config.set', (_, e) => {
    sets.push({ key: e.key, value: e.value })
    return { value: e.value }
  })
  on('prompt.submit', (_, e) => {
    prompts.push(e.text)
    return { text: e.text }
  })

  // Runs one main-loop turn to its answer and lets what it starts settle.
  async function turn($: Engine, turnId: string, answer = 'Merged #12. ✅') {
    await $.turn.start({ text: 'go', turnId })
    await $.turn.complete({
      answer,
      durationMs: 1,
      isAborted: false,
      turnId,
      reason: 'answer',
      usage,
    })
    await clock.settle()
  }

  // Starts the session the mod hears, under the REPL unless told otherwise.
  async function begin($: Engine, isInteractive = true) {
    await $.session.start({
      cwd: '/',
      surface: isInteractive ? 'terminal' : null,
      isInteractive,
    })
  }

  const resize = (to: number | undefined) => (size = to)

  // Saves a figures file, as the report does, or removes it.
  const save = (text: string | undefined) => {
    saved = text
    savedAt = clock.now()
  }

  // Runs a slash command as the person typing it at the prompt would.
  const type = ($: Engine, command: string, args = '') =>
    $.command.run({
      command,
      args,
      origin: { kind: 'composer' },
      presentation: { isFullscreen: false, columns: 80 },
    })

  // The records the mod logged on each day, as it wrote them.
  const records = (day: string) =>
    (files[`${DATA}/log/s1/${day}.jsonl`] ?? '')
      .split('\n')
      .filter(line => line !== '')
      .map(line => JSON.parse(line))

  return {
    clock,
    forks,
    compactions,
    own,
    commands,
    registered,
    prompts,
    sets,
    logs,
    records,
    begin,
    turn,
    resize,
    save,
    type,
  }
}

// Figures the report fitted to a user on a five-minute cache, whose
// context after a compaction is smaller, whose summary is longer, and whose
// requests add more and output less, than the author's.
const FITTED = JSON.stringify({
  WRITE: 25,
  OUTPUT: 100,
  SUMMARY: 8_000,
  K: 120_000,
  P: 20_000,
  READ: 1.24,
  G: 2_000,
  OUT: 500,
})

// The threshold the question states at 500k with the author's figures, and
// with FITTED's. With FITTED's but the author's G and OUT it would be 44.
const AUTHORS = 'our cost model says to compact when `relevant_share < 34`'
const FITTEDS = 'our cost model says to compact when `relevant_share < 42`'

test('a finished turn compacts with no instructions and no /compact row', async ($, on) => {
  const { begin, forks, compactions, commands, logs, turn } = engine(on)
  await begin($)

  await turn($, 't1')

  expect(forks.length).toBe(1)
  expect(compactions).toEqual([''])
  expect(commands).toEqual([])
  expect(logs).toEqual(['Compacting at 500k tokens: the PR merged'])
})

test('each verdict and compaction is logged outside the transcript, with what its line drops', async ($, on) => {
  const { begin, turn, resize, records } = engine(on)
  await begin($)

  await turn($, 't1')
  resize(400_000)
  await turn($, 't2')

  const [kept, start, end, ...rest] = records('1970-01-01').filter(
    r => r.event === 'verdict' || r.event === 'compaction',
  )
  expect(rest.length).toBe(3)
  expect(kept).toEqual({
    t: '1970-01-01T00:00:00.000Z',
    session: 's1',
    transcript: TRANSCRIPT,
    version: null,
    claude_code: '2.1.332',
    auto_compact_threshold: 967_000,
    auto_compact_window: 1_000_000,
    event: 'verdict',
    kind: 'Compacting',
    reason: 'the PR merged',
    tokens: 500_000,
    compacts_at: 967_000,
    figures: expect.objectContaining({ IDLE_FLOOR: 175_000, K: 138_730 }),
    share_threshold: 34,
    lean: 0,
    usage: { ...USAGE, cache_read_input_tokens: 500_000 },
    missed: false,
    answer: {
      mistake_likely: false,
      relevant_share: 10,
      compact: true,
      reason: 'the PR merged',
    },
  })
  expect(start).toEqual(
    expect.objectContaining({
      auto_compact_threshold: 967_000,
      event: 'compaction',
      phase: 'start',
      tokens: 500_000,
      resumed: false,
    }),
  )
  expect(end).toEqual(expect.objectContaining({ event: 'compaction', phase: 'end' }))
  expect(end.error).toBeUndefined()
  expect(rest[0]).toEqual(
    expect.objectContaining({ kind: 'Compacting', tokens: 400_000 }),
  )
})

test(
  'sparkjoy logs each session start and turn end, with why it asked nothing',
  { options: { floor: 350_000 } },
  async ($, on) => {
    const { begin, clock, turn, resize, records } = engine(on, {
      tokens: 200_000,
      verdict: KEEP,
    })
    await begin($)

    // Where the question's threshold is 0, so its rule could only keep.
    await turn($, 't1')
    // Where the threshold is above 0, below the user's floor.
    resize(330_000)
    await turn($, 't2')
    resize(400_000)
    await turn($, 't3')
    await $.turn.start({ text: 'go', turnId: 't4' })
    await $.turn.complete({
      answer: '',
      durationMs: 1,
      isAborted: true,
      turnId: 't4',
      reason: 'aborted',
    })
    await clock.settle()
    await $.session.end({ reason: 'clear', sessionId: 's1', resume: { id: '' } })
    await clock.settle()

    const logged = records('1970-01-01').filter(r => r.event !== 'verdict')
    expect(logged).toEqual([
      expect.objectContaining({
        event: 'session.start',
        settings: { mode: 'on', floor: 350_000, lean: 0, instructions: '' },
      }),
      expect.objectContaining({
        event: 'turn.complete',
        turn_id: 't1',
        reason: 'answer',
        usage: HOUR,
        tokens: 200_000,
        window: 1_000_000,
        idle_floor: 175_000,
        idle_wait_minutes: 55,
        skipped: 'threshold 0',
      }),
      expect.objectContaining({
        turn_id: 't2',
        tokens: 330_000,
        skipped: 'below floor',
      }),
      expect.objectContaining({ turn_id: 't3', tokens: 400_000, skipped: null }),
      expect.objectContaining({ turn_id: 't4', reason: 'aborted', skipped: 'aborted' }),
      expect.objectContaining({ event: 'session.end', reason: 'clear' }),
    ])
  },
)

test('sparkjoy logs each idle question as its wait ends, with why it asked nothing', async ($, on) => {
  const { begin, clock, turn, resize, records } = engine(on, {
    tokens: 200_000,
    verdict: KEEP,
  })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE)
  await clock.settle()
  // t2's idle question finds t3 has ended since.
  resize(200_000)
  await turn($, 't2')
  await turn($, 't3')
  await clock.advance(IDLE)
  await clock.settle()

  const idles = records('1970-01-01').filter(r => r.event === 'idle')
  expect(idles).toEqual([
    expect.objectContaining({ tokens: 200_000, idle_minutes: 55, skipped: null }),
    expect.objectContaining({ skipped: 'moved on' }),
    expect.objectContaining({ skipped: null }),
  ])
})

test(
  'off, sparkjoy logs each turn end and asks nothing',
  { options: { mode: 'off' } },
  async ($, on) => {
    const { begin, turn, records } = engine(on)
    await begin($)

    await turn($, 't1')

    expect(records('1970-01-01')[1]).toEqual(
      expect.objectContaining({
        event: 'turn.complete',
        tokens: 500_000,
        skipped: 'off',
      }),
    )
  },
)

test('with nobody at the prompt, sparkjoy logs nothing', async ($, on) => {
  const { begin, clock, turn, records } = engine(on, { ...EXPERIMENT, tokens: 380_000 })
  await begin($, false)

  await turn($, 't1')
  await auto($)
  await clock.settle()

  expect(records('1970-01-01')).toEqual([])
})

test('a turn end right after a compaction logs that the context has no size', async ($, on) => {
  const { begin, turn, records } = engine(on)
  await begin($)

  await turn($, 't1')
  await turn($, 't2')

  expect(records('1970-01-01').find(r => r.turn_id === 't2')).toEqual(
    expect.objectContaining({
      event: 'turn.complete',
      tokens: null,
      skipped: 'no size',
    }),
  )
})

test('sparkjoy logs each compaction that reaches it, held off or not, with what it came to, and where the session compacts', async ($, on) => {
  const { begin, clock, resize, records } = engine(on, {
    ...EXPERIMENT,
    tokens: 380_000,
    pending: 10_000,
  })
  await begin($)

  // Claude Code asks before each request while the context is past its
  // threshold.
  await $.turn.start({ text: 'go', turnId: 't1' })
  await auto($)
  await auto($, 'precompute')
  await auto($)
  await auto($, 'auto', 'a1')
  resize(960_000)
  await auto($)
  await $.turn.complete({
    answer: 'done',
    durationMs: 1,
    isAborted: false,
    turnId: 't1',
    reason: 'answer',
    usage: HOUR,
  })
  await clock.settle()

  const logged = records('1970-01-01')
  expect(logged.filter(r => r.event === 'session.compact')).toEqual([
    expect.objectContaining({
      auto_compact_threshold: 367_000,
      trigger: 'auto',
      tokens: 390_000,
      between_turns: false,
      limit: 967_000,
      held: true,
      skip: 'sparkjoy decides when to compact, below 967k',
    }),
    expect.objectContaining({ trigger: 'precompute', held: true }),
    expect.objectContaining({ trigger: 'auto', agent_id: 'a1', held: false }),
    expect.objectContaining({ trigger: 'auto', tokens: 970_000, held: false }),
  ])
  // Claude Code's context percentage counts against the account's 400k
  // window, while the session compacts on its own at 967k.
  expect(logged.find(r => r.event === 'turn.complete')).toEqual(
    expect.objectContaining({
      turn_id: 't1',
      holds: { auto: 2, precompute: 1 },
      auto_compact_threshold: 367_000,
      auto_compact_window: 400_000,
      compacts_at: 967_000,
      holds_below: 967_000,
    }),
  )
})

test('where the context’s size can’t be read, Claude Code’s compaction goes ahead and is logged', async ($, on) => {
  const { begin, clock, own, records } = engine(on, {
    ...EXPERIMENT,
    tokens: 380_000,
    isUsageBroken: true,
  })
  await begin($)

  await $.turn.start({ text: 'go', turnId: 't1' })
  await auto($)
  await clock.settle()

  expect(own).toEqual(['auto'])
  expect(records('1970-01-01').find(r => r.event === 'session.compact')).toEqual(
    expect.objectContaining({ tokens: null, limit: null, held: false }),
  )
})

test(
  'off, a turn end whose size can’t be read says nothing in the transcript',
  { options: { mode: 'off' } },
  async ($, on) => {
    const { begin, logs, records, turn } = engine(on, { isUsageBroken: true })
    await begin($)

    await turn($, 't1')

    expect(logs).toEqual([])
    expect(records('1970-01-01').map(r => r.event)).toEqual(['session.start'])
  },
)

test('a compaction that fails is logged with its error', async ($, on) => {
  const { begin, clock, records } = engine(on, { compactFailures: 1 })
  await begin($)

  await auto($).catch(() => undefined)
  await clock.settle()

  expect(records('1970-01-01').find(r => r.event === 'session.compact')).toEqual(
    expect.objectContaining({
      trigger: 'auto',
      between_turns: true,
      held: false,
      // The test engine skips a hook that throws and rejects with its own error.
      error: expect.any(String),
    }),
  )
})

// At 604,049 tokens, the size of the case leaf-scroll-fix-merged, the
// question says to compact below 38.
test('the question states the cost model’s threshold at the context it asks about', async ($, on) => {
  const { begin, forks, turn, resize } = engine(on, { verdict: KEEP })
  await begin($)

  await turn($, 't1')
  resize(604_049)
  await turn($, 't2')

  expect(forks[0]).toContain('Your turn just ended, with 500k tokens of context.')
  expect(forks[0]).toContain(AUTHORS)
  expect(forks[1]).toContain(
    'At 604k, for a session that is average apart from these two estimates, our cost model says to compact when `relevant_share < 38` and mistake_likely is false, and to keep otherwise.',
  )
})

test('the question states the threshold the report’s figures give', async ($, on) => {
  const { begin, forks, turn } = engine(on, { verdict: KEEP, saved: FITTED })
  await begin($)

  await turn($, 't1')

  expect(forks[0]).toContain(FITTEDS)
})

// The threshold at 350k at each lean, with the author's figures. A lean counts
// each compaction at 2^-lean of its cost, so a positive one compacts on more
// of the context, and an unset one (Claude Code's "") counts it at its whole
// cost. Where the threshold is 0, its rule could only keep, so sparkjoy asks
// nothing. A lean past 20 either way counts as 20: at -2000 a compaction would
// cost more than a number holds, and compacting would seem cheapest at any share.
for (const [lean, threshold] of [
  [1, 31],
  [0.5, 23],
  [-1, 0],
  [-2000, 0],
  ['', 14],
] as const) {
  const name = lean === '' ? 'an unset lean' : `a lean of ${lean}`
  test(
    threshold === 0
      ? `${name} has sparkjoy ask nothing at 350k, where the threshold is 0`
      : `${name} has the question at 350k compact below ${threshold}`,
    { options: { lean } },
    async ($, on) => {
      const { begin, forks, turn, records } = engine(on, {
        verdict: KEEP,
        tokens: 350_000,
      })
      await begin($)

      await turn($, 't1')

      if (threshold === 0) {
        expect(forks).toEqual([])
        expect(records('1970-01-01').find(r => r.event === 'turn.complete')).toEqual(
          expect.objectContaining({ skipped: 'threshold 0' }),
        )
      } else
        expect(forks[0]).toContain(
          `our cost model says to compact when \`relevant_share < ${threshold}\``,
        )
    },
  )
}

test('a lean is logged with each verdict', { options: { lean: 1 } }, async ($, on) => {
  const { begin, turn, records } = engine(on, { verdict: KEEP })
  await begin($)

  await turn($, 't1')

  expect(records('1970-01-01').find(r => r.event === 'verdict')).toEqual(
    expect.objectContaining({ lean: 1 }),
  )
})

test('an idle session’s question states the fitted figures too', async ($, on) => {
  const { begin, clock, forks, turn } = engine(on, { tokens: 200_000, saved: FITTED })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE)
  await clock.settle()

  expect(forks[0]).toContain(
    'the next request writes all but 20k of the context to the cache again, against about 100k after a compaction',
  )
})

test('the idle floor the report fitted decides where sparkjoy asks an idle session', async ($, on) => {
  const saved = JSON.stringify({ IDLE_FLOOR: 150_000 })
  const { begin, clock, forks, turn, resize, type } = engine(on, {
    verdict: KEEP,
    tokens: 350_000,
    saved,
  })
  await begin($)

  // Where the question's threshold is above 0.
  await turn($, 't1')
  expect(forks.length).toBe(1)

  // Below the author's idle floor, above the fitted one.
  resize(160_000)
  await turn($, 't2')
  await clock.advance(IDLE)
  await clock.settle()
  expect(forks.length).toBe(2)

  const { text } = await type($, 'sparkjoy')
  expect(text).toContain(
    'and in an idle session from 150k, where compacting can first be worthwhile in your sessions, as the report estimates it.',
  )
})

test('a report saved mid-session counts from the next question', async ($, on) => {
  const { begin, forks, turn, save } = engine(on, { verdict: KEEP })
  await begin($)

  await turn($, 't1')
  save(FITTED)
  await turn($, 't2')

  expect(forks[0]).toContain(AUTHORS)
  expect(forks[1]).toContain(FITTEDS)
})

test('each figure the file lacks, or holds where the threshold can’t use it, stays the author’s', async ($, on) => {
  // K at the window, which leaves no room to compact; P above the author's K;
  // the summary as text; a token held for more than a cache write; a negative
  // count of a request's output tokens; the growth per request kept, which
  // alone moves the author's threshold at 500k from 34 to 23.
  const saved = JSON.stringify({
    K: 1_000_000,
    P: 150_000,
    SUMMARY: '8k',
    READ: 100,
    OUT: -1,
    G: 3_000,
  })
  const { begin, forks, turn } = engine(on, { verdict: KEEP, saved })
  await begin($)

  await turn($, 't1')

  expect(forks[0]).toContain(
    'our cost model says to compact when `relevant_share < 23`',
  )
})

for (const [name, options] of [
  ['a figures file that isn’t JSON', { saved: '{"K": 120' }],
  ['a figures file that holds no object', { saved: 'null' }],
  ['a data folder Claude Code can’t make', { saved: FITTED, data: null }],
] as const) {
  test(`${name} leaves the question the author’s`, async ($, on) => {
    const { begin, forks, turn } = engine(on, { verdict: KEEP, ...options })
    await begin($)

    await turn($, 't1')

    expect(forks[0]).toContain(AUTHORS)
  })
}

test(
  'a floor the user set holds turn-end questions past where compacting can first be worthwhile, and their idle floor wins over the report’s',
  { options: { floor: 400_000, idle_floor: 250_000 } },
  async ($, on) => {
    const saved = JSON.stringify({ IDLE_FLOOR: 150_000 })
    const { begin, clock, forks, turn, resize, type } = engine(on, {
      verdict: KEEP,
      idleVerdict: KEEP,
      tokens: 350_000,
      saved,
    })
    await begin($)

    // Where the question's threshold is above 0, below the set floor; above
    // the set idle floor.
    await turn($, 't1')
    expect(forks).toEqual([])
    await clock.advance(IDLE)
    await clock.settle()
    expect(forks.length).toBe(1)

    // Above the fitted idle floor, below the set one.
    resize(240_000)
    await turn($, 't2')
    await clock.advance(IDLE)
    await clock.settle()
    expect(forks.length).toBe(1)

    const { text } = await type($, 'sparkjoy')
    expect(text).toContain(
      'at a turn end from 400k, your floor, though compacting can first be worthwhile from 318k, and in an idle session from 250k, your idle floor.',
    )
  },
)

test(
  'a floor the user set below where compacting can first be worthwhile changes nothing',
  { options: { floor: 135_000 } },
  async ($, on) => {
    const { begin, forks, turn, type } = engine(on, { verdict: KEEP, tokens: 350_000 })
    await begin($)

    // Where the question's threshold is above 0, as it would ask with no floor.
    await turn($, 't1')
    expect(forks.length).toBe(1)
    const { text } = await type($, 'sparkjoy')
    expect(text).toContain(
      'at a turn end from 318k, where compacting can first be worthwhile, so your floor of 135k changes nothing,',
    )
  },
)

test('the report’s measure of the context after a compaction counts anywhere below the window', async ($, on) => {
  // With this K the question's threshold is 0 until about 522k.
  const saved = JSON.stringify({ K: 300_000, P: 30_000 })
  const { begin, turn, records, type } = engine(on, {
    verdict: KEEP,
    saved,
    tokens: 600_000,
  })
  await begin($)

  await turn($, 't1')

  expect(records('1970-01-01').find(r => r.event === 'verdict')).toEqual(
    expect.objectContaining({ figures: expect.objectContaining({ K: 300_000 }) }),
  )
  // An idle session is asked from K, not from the idle floor below it, where a
  // compaction would leave the context larger.
  expect(records('1970-01-01').find(r => r.event === 'turn.complete')).toEqual(
    expect.objectContaining({ idle_floor: 300_000 }),
  )
  const { text } = await type($, 'sparkjoy')
  expect(text).toContain(
    'in an idle session from 300k, where compacting can first shrink the context.',
  )
})

// What the question says between what it asks to decide and the answer's
// format.
const INSTRUCTIONS =
  'Keep the context while a pull request awaits review, and compact once it merges.'
const ADDED = `\n\nThe user added these instructions for this decision:\n${INSTRUCTIONS}\n\nAnswer with`

test(
  'the user’s instructions join both questions before the answer’s format',
  { options: { instructions: INSTRUCTIONS } },
  async ($, on) => {
    const { begin, clock, forks, turn } = engine(on, {
      verdict: KEEP,
      idleVerdict: KEEP,
    })
    await begin($)

    await turn($, 't1')
    await clock.advance(IDLE)
    await clock.settle()

    expect(forks.length).toBe(2)
    for (const fork of forks) expect(fork).toContain(ADDED)
  },
)

for (const [name, options] of [
  ['unset', {}],
  ['empty', { instructions: '' }],
] as const) {
  test(
    `instructions ${name} leave the question as it was`,
    { options },
    async ($, on) => {
      const { begin, forks, turn } = engine(on, { verdict: KEEP })
      await begin($)

      await turn($, 't1')

      expect(forks[0]).toContain('bears on it.\n\nAnswer with')
    },
  )
}

test('a verdict to keep leaves the conversation alone and says why', async ($, on) => {
  const { begin, forks, compactions, logs, turn } = engine(on, { verdict: KEEP })
  await begin($)

  await turn($, 't1')

  expect(forks.length).toBe(1)
  expect(compactions).toEqual([])
  expect(logs).toEqual(['Kept at 500k tokens: mid-debug'])
})

// With the author's figures the question's threshold first rises above 0, to
// 1, at 317,607 tokens.
test('below where the question’s threshold rises above 0 the mod asks no judge and prints nothing', async ($, on) => {
  const { begin, forks, compactions, logs, records, turn, resize } = engine(on)
  await begin($)

  resize(317_000)
  await turn($, 't1')
  expect(forks).toEqual([])
  expect(logs).toEqual([])
  expect(records('1970-01-01').find(r => r.event === 'turn.complete')).toEqual(
    expect.objectContaining({ tokens: 317_000, skipped: 'threshold 0' }),
  )

  resize(318_000)
  await turn($, 't2')
  expect(forks.length).toBe(1)
  expect(forks[0]).toContain('our cost model says to compact when `relevant_share < 1`')
  expect(compactions).toEqual([''])
})

test('the judge waits for every hook of the turn’s end', async ($, on) => {
  const { begin, clock, forks, compactions } = engine(on, { endMs: 500 })
  await begin($)

  await $.turn.start({ text: 'go', turnId: 't1' })
  const ended = $.turn.complete({
    answer: 'done',
    durationMs: 1,
    isAborted: false,
    turnId: 't1',
    reason: 'answer',
  })
  await clock.advance(499)
  expect(forks).toEqual([])

  await clock.advance(1)
  await ended
  await clock.settle()
  expect(compactions).toEqual([''])
})

test('a turn begun while the turn’s end hooks run asks no judge', async ($, on) => {
  const { begin, clock, forks, compactions } = engine(on, { endMs: 500 })
  await begin($)

  await $.turn.start({ text: 'go', turnId: 't1' })
  const ended = $.turn.complete({
    answer: 'done',
    durationMs: 1,
    isAborted: false,
    turnId: 't1',
    reason: 'answer',
  })
  await clock.advance(100)
  await $.turn.start({ text: 'a notification', turnId: 't2' })
  await clock.advance(400)
  await ended
  await clock.settle()

  expect(forks).toEqual([])
  expect(compactions).toEqual([])
})

test('a turn begun while the judge runs drops its verdict without a line in that turn', async ($, on) => {
  const { begin, clock, compactions, logs, turn } = engine(on, { forkMs: 1_000 })
  await begin($)

  await turn($, 't1')
  await $.turn.start({ text: 'next', turnId: 't2' })
  await clock.advance(1_000)

  expect(compactions).toEqual([])
  expect(logs).toEqual([])
})

test('a fork with no answer says so', async ($, on) => {
  const { begin, compactions, logs, turn } = engine(on, { verdict: null })
  await begin($)

  await turn($, 't1')

  expect(compactions).toEqual([])
  expect(logs).toEqual(['No verdict at 500k tokens: empty-reply'])
})

test('a fork whose request was refused, and so read nothing, says nothing of the cache', async ($, on) => {
  const { begin, logs, turn } = engine(on, { verdict: null, forkUsage: USAGE })
  await begin($)

  await turn($, 't1')

  expect(logs).toEqual(['No verdict at 500k tokens: empty-reply'])
})

// What the question at 500k read and wrote: on a hit, all but the question
// itself from the cache; on a miss, only the system prompt and tools, which
// sit in a cache shared across sessions, writing the rest again.
const HIT = { ...USAGE, input_tokens: 1_500, cache_read_input_tokens: 500_000 }
const MISS = {
  ...USAGE,
  input_tokens: 1_500,
  cache_read_input_tokens: 30_000,
  cache_creation_input_tokens: 470_000,
}

test('a question read from the prompt cache says nothing of it', async ($, on) => {
  const { begin, logs, turn } = engine(on, { forkUsage: HIT })
  await begin($)

  await turn($, 't1')

  expect(logs).toEqual(['Compacting at 500k tokens: the PR merged'])
})

test('a question that read the whole context from the cache hit it, however long the reply after it', async ($, on) => {
  const { begin, logs, turn } = engine(on, {
    forkUsage: { ...USAGE, input_tokens: 80_000, cache_read_input_tokens: 500_000 },
  })
  await begin($)

  await turn($, 't1')

  expect(logs).toEqual(['Compacting at 500k tokens: the PR merged'])
})

test('near the context window the model still decides, at a turn end and in an idle session', async ($, on) => {
  const { begin, clock, compactions, forks, logs, turn } = engine(on, {
    tokens: 920_000,
    verdict: KEEP,
    idleVerdict: KEEP,
  })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE)
  await clock.settle()

  expect(forks.length).toBe(2)
  expect(compactions).toEqual([])
  expect(logs).toEqual([
    'Kept at 920k tokens: mid-debug',
    'Kept at 920k tokens, idle 55 minutes: mid-debug',
  ])
})

// The threshold weighs later compactions up to the session's own window. Were
// they to end at 1M, a turn end at 1M on a 2M window would have no later
// compaction to weigh, and the question would say to compact at any share.
test('on a window past 1M, the threshold weighs later compactions up to it', async ($, on) => {
  const { begin, forks, turn } = engine(on, {
    tokens: 1_000_000,
    window: 2_000_000,
    verdict: KEEP,
  })
  await begin($)

  await turn($, 't1')

  expect(forks[0]).toContain(
    'our cost model says to compact when `relevant_share < 41`',
  )
})

// Claude Code 2.1.334's 400k window, which an experiment sets for 1M models,
// so that it compacts at 367k, and the store once a compaction has reached the
// mod's `session.compact` hook.
const EXPERIMENT = { autoWindow: 400_000, autoSource: 'experiment' } as const
const HEARD = { 'hears-compactions': true }

// Claude Code's own compaction of the main conversation, or of agent `agentId`'s.
const auto = ($: Engine, trigger: 'auto' | 'precompute' = 'auto', agentId?: string) =>
  $.session.compact({ trigger, messages: [said('m0')], ...(agentId && { agentId }) })

test('on, Claude Code’s compaction of the main conversation waits for the turn end, up to where it would compact on the model’s whole window', async ($, on) => {
  const { begin, own, resize } = engine(on, {
    ...EXPERIMENT,
    tokens: 380_000,
    pending: 10_000,
  })
  await begin($)

  await $.turn.start({ text: 'go', turnId: 't1' })
  const held = await auto($)
  await auto($, 'precompute')
  // With what the next request adds, 970k.
  resize(960_000)
  await auto($)

  expect(held).toEqual({ skip: 'sparkjoy decides when to compact, below 967k' })
  expect(own).toEqual(['auto'])
})

test('on, Claude Code’s idle compaction waits for sparkjoy’s idle question, and its other compactions go ahead', async ($, on) => {
  const { begin, own, turn } = engine(on, { tokens: 300_000, verdict: KEEP })
  await begin($)

  await turn($, 't1')
  const held = await auto($)
  await $.turn.start({ text: 'go', turnId: 't2' })
  await auto($)
  await auto($, 'precompute')

  expect(held).toEqual({ skip: 'sparkjoy decides when to compact, below 967k' })
  expect(own).toEqual(['auto', 'precompute'])
})

for (const [name, options] of [
  ['', {}],
  [', where an experiment set the window too', EXPERIMENT],
] as const) {
  test(`after an interrupted turn, which sparkjoy asks nothing of, Claude Code’s idle compaction goes ahead${name}`, async ($, on) => {
    const { begin, clock, own } = engine(on, { ...options, tokens: 300_000 })
    await begin($)

    await $.turn.start({ text: 'go', turnId: 't1' })
    await $.turn.complete({
      answer: '',
      durationMs: 1,
      isAborted: true,
      turnId: 't1',
      reason: 'aborted',
    })
    await clock.settle()
    await auto($)

    expect(own).toEqual(['auto'])
  })
}

test('a session with a window under 1M, where sparkjoy asks nothing, compacts as Claude Code would', async ($, on) => {
  const { begin, own } = engine(on, { tokens: 100_000, window: 200_000 })
  await begin($)

  await auto($)

  expect(own).toEqual(['auto'])
})

test('a subagent’s compaction goes ahead', async ($, on) => {
  const { begin, own } = engine(on, { ...EXPERIMENT, tokens: 380_000 })
  await begin($)

  await auto($, 'auto', 'a1')

  expect(own).toEqual(['auto a1'])
})

test('a compaction window the user set stands', async ($, on) => {
  const { begin, turn, own, records } = engine(on, {
    autoWindow: 400_000,
    autoSource: 'settings',
    tokens: 380_000,
    verdict: KEEP,
  })
  await begin($)

  await turn($, 't1')
  await auto($)

  expect(own).toEqual(['auto'])
  expect(TURN_ENDS(records)).toEqual([[367_000, null]])
})

for (const [name, mode, isInteractive] of [
  ['classifying', 'classify', true],
  ['off', 'off', true],
  ['with nobody at the prompt', 'on', false],
] as const) {
  test(
    `${name}, Claude Code compacts where it would without sparkjoy`,
    { options: { mode } },
    async ($, on) => {
      const { begin, own } = engine(on, { ...EXPERIMENT, tokens: 380_000 })
      await begin($, isInteractive)

      await auto($)

      expect(own).toEqual(['auto'])
    },
  )
}

// Where Claude Code compacts on its own, as each verdict's record keeps it.
const COMPACTS_AT = (records: (day: string) => Record<string, unknown>[]) =>
  records('1970-01-01')
    .filter(r => r.event === 'verdict')
    .map(r => r.compacts_at)

// Where the session compacts on its own, and below what the mod holds Claude
// Code's compactions off, as each turn end's record keeps them.
const TURN_ENDS = (records: (day: string) => Record<string, unknown>[]) =>
  records('1970-01-01')
    .filter(r => r.event === 'turn.complete')
    .map(r => [r.compacts_at, r.holds_below])

test('each verdict’s record says where Claude Code compacts on its own', async ($, on) => {
  const { begin, turn, records } = engine(on, {
    ...EXPERIMENT,
    tokens: 350_000,
    verdict: KEEP,
  })
  await begin($)

  await turn($, 't1')

  expect(COMPACTS_AT(records)).toEqual([367_000])
})

test('once a compaction has reached sparkjoy, the record states where it lets Claude Code compact', async ($, on) => {
  const { begin, turn, records } = engine(on, {
    ...EXPERIMENT,
    tokens: 350_000,
    verdict: KEEP,
  })
  await begin($)

  await turn($, 't1')
  await auto($)
  await turn($, 't2')

  expect(COMPACTS_AT(records)).toEqual([367_000, 967_000])
  // Before then too, the mod would have held Claude Code's compactions off
  // below 967k.
  expect(TURN_ENDS(records)).toEqual([
    [367_000, 967_000],
    [967_000, 967_000],
  ])
})

test('a compaction sparkjoy or the person starts leaves the record at Claude Code’s threshold', async ($, on) => {
  const { begin, turn, resize, records } = engine(on, {
    ...EXPERIMENT,
    tokens: 350_000,
    verdict: KEEP,
  })
  await begin($)

  const messages = [said('m0')]
  await $.session.compact({ trigger: 'plugin', messages })
  await $.session.compact({ trigger: 'manual', messages })
  resize(350_000)
  await turn($, 't1')

  expect(COMPACTS_AT(records)).toEqual([367_000])
})

test(
  'classifying, the record states Claude Code’s own threshold',
  { options: { mode: 'classify' } },
  async ($, on) => {
    const { begin, turn, records } = engine(on, {
      ...EXPERIMENT,
      tokens: 350_000,
      verdict: KEEP,
      stored: HEARD,
    })
    await begin($)

    await turn($, 't1')

    expect(COMPACTS_AT(records)).toEqual([367_000])
    expect(TURN_ENDS(records)).toEqual([[367_000, null]])
  },
)

// What the mod says once Claude Code has compacted the conversation within a
// turn without passing the compaction to it.
const UNHEARD =
  "Claude Code compacted this conversation on its own at 367k, where sparkjoy would have held the compaction off. On Team and Enterprise plans, and on some machines with managed settings, Claude Code doesn't let sparkjoy hold its compactions off. /autocompact 1M moves Claude Code's compaction to 967k for this model, so sparkjoy decides at turn ends before then, and subagents on it then compact at 967k instead of 367k. This line shows once; /sparkjoy repeats the advice."

// Runs main-loop turn `turnId`, whose requests carry `counts` messages, and
// `between` after its first, then lets what it starts settle.
async function stepped(
  $: Engine,
  e: ReturnType<typeof engine>,
  turnId: string,
  counts: number[],
  between: ($: Engine) => Promise<unknown> = async () => undefined,
) {
  await $.turn.start({ text: 'go', turnId })
  for (const [index, messageCount] of counts.entries()) {
    if (index === 1) await between($)
    for await (const _ of $.turn.step({
      turnId,
      index,
      model: 'claude-opus-5-5',
      messageCount,
    }));
  }
  await $.turn.complete({
    answer: 'Done.',
    durationMs: 1,
    isAborted: false,
    turnId,
    reason: 'answer',
    usage: HOUR,
  })
  await e.clock.settle()
}

test('once Claude Code compacts within a turn without passing the compaction to sparkjoy, sparkjoy says so, once', async ($, on) => {
  const e = engine(on, { ...EXPERIMENT, tokens: 350_000, verdict: KEEP })
  await e.begin($)

  // A request sent again carries as many messages as the one before.
  await stepped($, e, 't1', [40, 42, 42])
  // Claude Code compacts between the requests, while a subagent makes one of
  // its own, and the mod never hears it.
  await stepped($, e, 't2', [44, 3, 5], async $ => {
    const step = { turnId: 'a1-t1', index: 0, model: 'claude-opus-5-5', agentId: 'a1' }
    for await (const _ of $.turn.step({ ...step, messageCount: 60 }));
  })
  // A compaction between turns, which the line leaves to the report.
  await stepped($, e, 't3', [2, 4])
  await stepped($, e, 't4', [6, 1])

  expect(e.logs.filter(line => line.startsWith('Claude Code compacted'))).toEqual([
    UNHEARD,
  ])
  expect(
    e
      .records('1970-01-01')
      .filter(r => r.event === 'turn.complete')
      .map(r => r.unheard_compaction),
  ).toEqual([false, true, false, true])
})

for (const [name, mode, stored] of [
  // A compaction that reached the mod shows Claude Code passes them to it.
  ['once one of Claude Code’s compactions has reached it', 'on', HEARD],
  ['classifying', 'classify', {}],
] as const) {
  test(
    `${name}, sparkjoy says nothing of a compaction within a turn`,
    { options: { mode } },
    async ($, on) => {
      const e = engine(on, { ...EXPERIMENT, tokens: 350_000, verdict: KEEP, stored })
      await e.begin($)

      await stepped($, e, 't1', [40, 3])

      expect(e.logs.filter(line => line.startsWith('Claude Code compacted'))).toEqual(
        [],
      )
    },
  )
}

test('a compaction within a turn that reached sparkjoy isn’t logged as one it never heard', async ($, on) => {
  const e = engine(on, { ...EXPERIMENT, tokens: 350_000, verdict: KEEP })
  await e.begin($)

  await stepped($, e, 't1', [40, 3], $ => auto($))

  expect(e.records('1970-01-01').find(r => r.event === 'turn.complete')).toEqual(
    expect.objectContaining({ unheard_compaction: false }),
  )
})

test('with Claude Code’s automatic compaction off, the record names no compaction of its own', async ($, on) => {
  const { begin, turn, records } = engine(on, { autoWindow: null, verdict: KEEP })
  await begin($)

  await turn($, 't1')

  expect(COMPACTS_AT(records)).toEqual([undefined])
})

test('/sparkjoy says where Claude Code compacts the session, where sparkjoy holds it off, and what its percentage counts against', async ($, on) => {
  const { begin, type } = engine(on, { ...EXPERIMENT, stored: HEARD })
  await begin($)

  const { text } = await type($, 'sparkjoy')

  expect(text?.split('\n').slice(1, 3)).toEqual([
    'This session holds about 500k tokens, and Claude Code compacts it on its own at 967k: sparkjoy holds off the compaction Claude Code would make at 367k.',
    "Claude Code's context percentage counts against its 400k auto-compact window, though sparkjoy lets this session grow to 967k. From 400k on, a status line reads 100%, and /context reads past 100% and suggests /compact. /autocompact 1M makes both count against the full 1M for this model. Subagents on it, which sparkjoy leaves to Claude Code, then compact at 967k instead of 367k.",
  ])
})

test('/sparkjoy says Claude Code compacts at its threshold until a compaction has reached sparkjoy, and how to move it', async ($, on) => {
  const { begin, type } = engine(on, EXPERIMENT)
  await begin($)

  const { text } = await type($, 'sparkjoy')

  expect(text?.split('\n').slice(1, 3)).toEqual([
    'This session holds about 500k tokens, and Claude Code compacts it on its own at 367k.',
    "sparkjoy can hold off Claude Code's compactions only where they reach it, and none has yet. On Team and Enterprise plans, and on some machines with managed settings, none ever does; there, /autocompact 1M lets sparkjoy decide up to 967k.",
  ])
})

test(
  '/sparkjoy gives no /autocompact advice while it only classifies',
  { options: { mode: 'classify' } },
  async ($, on) => {
    const { begin, type } = engine(on, EXPERIMENT)
    await begin($)

    const { text } = await type($, 'sparkjoy')

    expect(text?.split('\n').slice(1, 3)).toEqual([
      'This session holds about 500k tokens, and Claude Code compacts it on its own at 367k.',
      'sparkjoy has asked nothing in this session yet.',
    ])
  },
)

// The line sparkjoy adds after one reporting a bug.
const BUG = 'That looks like a bug: /sparkjoy bug drafts a report of it.'

test('a question at a turn’s end that missed the prompt cache says so in its verdict’s line and calls it a bug', async ($, on) => {
  const { begin, compactions, logs, turn } = engine(on, { forkUsage: MISS })
  await begin($)

  await turn($, 't1')

  expect(compactions).toEqual([''])
  expect(logs).toEqual([
    'Compacting at 500k tokens, after missing the prompt cache the turn had just written to (read 30k of 502k): the PR merged',
    BUG,
  ])
})

test('an unreadable verdict from a question that missed the prompt cache calls it a bug once', async ($, on) => {
  const { begin, logs, turn } = engine(on, { forkUsage: MISS, verdict: 'compact it' })
  await begin($)

  await turn($, 't1')

  expect(logs).toEqual([
    'Unreadable verdict at 500k tokens, after missing the prompt cache the turn had just written to (read 30k of 502k): compact it',
    BUG,
  ])
})

test('a question after a turn that wrote nothing to the cache says it missed, but not that it’s a bug', async ($, on) => {
  const { begin, logs, turn } = engine(on, {
    forkUsage: MISS,
    usage: { ...HOUR, cache_creation_input_tokens: 0, ephemeral_1h_input_tokens: 0 },
  })
  await begin($)

  await turn($, 't1')

  expect(logs).toEqual([
    'Compacting at 500k tokens, after missing the prompt cache (read 30k of 502k): the PR merged',
  ])
})

test('an unreadable verdict says so and calls it a bug', async ($, on) => {
  const { begin, compactions, logs, turn } = engine(on, { verdict: 'compact it' })
  await begin($)

  await turn($, 't1')

  expect(compactions).toEqual([])
  expect(logs).toEqual(['Unreadable verdict at 500k tokens: compact it', BUG])
})

test('an idle question that missed the prompt cache says so in its verdict’s line, and not that it’s a bug', async ($, on) => {
  const { begin, clock, logs, turn } = engine(on, {
    tokens: 200_000,
    forkUsage: { ...MISS, cache_creation_input_tokens: 170_000 },
  })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE)
  await clock.settle()

  expect(logs).toEqual([
    'Compacting at 200k tokens, idle 55 minutes, after missing the prompt cache (read 30k of 202k; /sparkjoy report lists the misses): the PR merged',
  ])
})

test('a compaction the engine refuses says why, and is tried again once the session sits idle', async ($, on) => {
  const { begin, clock, compactions, logs, records, turn } = engine(on, {
    compactFailures: 1,
  })
  await begin($)

  await turn($, 't1')

  // The test engine skips a hook that throws and rejects with its own error.
  expect(logs.length).toBe(2)
  expect(logs[0]).toBe('Compacting at 500k tokens: the PR merged')
  expect(logs[1]).toStartWith("Didn't compact at 500k tokens: ")
  // The log's end of the compaction carries the same error.
  const refused = logs[1] ?? ''
  const end = records('1970-01-01').find(r => r.phase === 'end')
  expect(end?.error).toBe(refused.slice(refused.indexOf(': ') + 2))

  await clock.advance(IDLE)
  await clock.settle()
  expect(compactions).toEqual([''])
})

test('a compaction whose process ended first is finished when the next process starts', async ($, on) => {
  // What a process left that ended mid-compaction, as one does when Claude
  // Code's background daemon restarts it after an update.
  const { begin, clock, compactions, forks, logs } = engine(on, { stored: ANNOUNCED })

  await begin($)
  await clock.settle()

  expect(forks).toEqual([])
  expect(compactions).toEqual([''])
  expect(logs).toEqual([
    'Finishing the compaction at 489k tokens: Claude Code restarted before it landed',
  ])

  // Settled, it leaves nothing for a later start to finish.
  await begin($)
  await clock.settle()
  expect(compactions).toEqual([''])
})

test('a compaction to finish that the engine refuses says why', async ($, on) => {
  const { begin, clock, logs } = engine(on, { stored: ANNOUNCED, compactFailures: 1 })

  await begin($)
  await clock.settle()

  expect(logs.length).toBe(2)
  expect(logs[1]).toStartWith("Didn't compact at 489k tokens: ")
})

test('an announcement a turn has moved past is dropped', async ($, on) => {
  const { begin, clock, compactions, logs } = engine(on, {
    stored: ANNOUNCED,
    conversation: ['m0', 't1'],
  })

  await begin($)
  await clock.settle()

  expect(compactions).toEqual([])
  expect(logs).toEqual([])
})

test('an announcement whose compaction landed is dropped, though it kept the newest message', async ($, on) => {
  // As a reload of the mod during a compaction leaves it: the next process
  // reads the compaction's summary and the message it kept.
  const { begin, clock, compactions, logs } = engine(on, {
    stored: ANNOUNCED,
    conversation: ['summary', 'm0'],
  })

  await begin($)
  await clock.settle()

  expect(compactions).toEqual([])
  expect(logs).toEqual([])
})

test('a start while the mod compacts, as a reload of the mod raises, starts no second compaction', async ($, on) => {
  const { begin, clock, compactions, turn } = engine(on, { compactMs: 1_000 })
  await begin($)

  // The kit reruns the same registration rather than reloading it; across a
  // real reload only `$.state` carries the flag.
  await turn($, 't1')
  await begin($)
  await clock.advance(1_000)
  await clock.settle()

  expect(compactions).toEqual([''])
})

test('a session with nobody at the prompt leaves an unfinished compaction alone', async ($, on) => {
  const { begin, clock, compactions } = engine(on, { stored: ANNOUNCED })

  await begin($, false)
  await clock.settle()

  expect(compactions).toEqual([])
})

test('a /compact typed while the judge runs drops its verdict', async ($, on) => {
  const { begin, clock, compactions, turn, type } = engine(on, { forkMs: 1_000 })
  await begin($)

  await turn($, 't1')
  await type($, 'compact')
  await clock.advance(1_000)

  expect(compactions).toEqual([])
})

test('another slash command while the judge runs leaves its verdict standing', async ($, on) => {
  const { begin, clock, compactions, turn, type } = engine(on, { forkMs: 1_000 })
  await begin($)

  await turn($, 't1')
  await type($, 'context')
  await clock.advance(1_000)

  expect(compactions).toEqual([''])
})

test('a /clear while the judge runs drops its verdict', async ($, on) => {
  const { begin, clock, compactions, turn } = engine(on, { forkMs: 1_000 })
  await begin($)

  await turn($, 't1')
  await $.session.end({ reason: 'clear', sessionId: 's1', resume: { id: '' } })
  await clock.advance(1_000)

  expect(compactions).toEqual([])
})

test('an interrupted turn and a subagent’s turn ask no judge', async ($, on) => {
  const { begin, clock, forks } = engine(on)
  await begin($)

  await $.turn.start({ text: 'go', turnId: 't1' })
  await $.turn.complete({
    answer: '',
    durationMs: 1,
    isAborted: true,
    turnId: 't1',
    reason: 'aborted',
  })
  await $.turn.start({ text: 'go', turnId: 's1', agentId: 'a1' })
  await $.turn.complete({
    answer: 'done',
    durationMs: 1,
    isAborted: false,
    turnId: 's1',
    agentId: 'a1',
    reason: 'answer',
  })
  await clock.settle()

  expect(forks).toEqual([])
})

test('a session with nobody at the prompt asks no judge', async ($, on) => {
  const { begin, forks, turn } = engine(on)
  await begin($, false)

  await turn($, 't1')

  expect(forks).toEqual([])
})

test('a session left idle is asked again before its prompt cache lapses', async ($, on) => {
  const { begin, clock, compactions, forks, logs, turn } = engine(on, {
    tokens: 200_000,
  })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE - 1)
  expect(forks).toEqual([])

  await clock.advance(1)
  await clock.settle()
  expect(forks.length).toBe(1)
  expect(forks[0]).toContain(
    'the next request writes all but 33k of the context to the cache again, against about 105k after a compaction',
  )
  expect(forks[0]).not.toContain('relevant_share')
  expect(compactions).toEqual([''])
  expect(logs).toEqual(['Compacting at 200k tokens, idle 55 minutes: the PR merged'])
})

test('an idle session the model keeps is left as it is', async ($, on) => {
  const { begin, clock, compactions, logs, turn } = engine(on, {
    tokens: 200_000,
    idleVerdict: KEEP,
  })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE)
  await clock.settle()

  expect(compactions).toEqual([])
  expect(logs).toEqual(['Kept at 200k tokens, idle 55 minutes: mid-debug'])
})

test('a session kept at its turn’s end is asked again once it sits idle', async ($, on) => {
  const { begin, clock, compactions, logs, turn } = engine(on, { verdict: KEEP })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE)
  await clock.settle()

  expect(compactions).toEqual([''])
  expect(logs).toEqual([
    'Kept at 500k tokens: mid-debug',
    'Compacting at 500k tokens, idle 55 minutes: the PR merged',
  ])
})

test('a compaction while the idle question runs drops its verdict', async ($, on) => {
  const { begin, clock, compactions, logs, turn, resize } = engine(on, {
    tokens: 200_000,
    forkMs: 1_000,
  })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE + 500)
  resize(undefined)
  await clock.advance(500)
  await clock.settle()

  expect(compactions).toEqual([])
  expect(logs).toEqual([
    'Dropped the verdict at 200k tokens, idle 55 minutes: the conversation moved on',
  ])
})

test('a compaction at the turn’s end leaves nothing for idleness to do', async ($, on) => {
  const { begin, clock, compactions, turn } = engine(on)
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE)
  await clock.settle()

  expect(compactions).toEqual([''])
})

test('a turn begun meanwhile restarts the wait', async ($, on) => {
  const { begin, clock, compactions, turn } = engine(on, { tokens: 200_000 })
  await begin($)

  await turn($, 't1')
  await clock.advance(30 * 60_000)
  await turn($, 't2')
  await clock.advance(IDLE - 1)
  expect(compactions).toEqual([])

  await clock.advance(1)
  await clock.settle()
  expect(compactions).toEqual([''])
})

test('a turn still running at the deadline is left alone', async ($, on) => {
  const { begin, clock, compactions, logs, turn } = engine(on, { tokens: 200_000 })
  await begin($)

  await turn($, 't1')
  await clock.advance(30 * 60_000)
  await $.turn.start({ text: 'go', turnId: 't2' })
  await clock.advance(30 * 60_000)
  await clock.settle()

  expect(compactions).toEqual([])
  expect(logs).toEqual([])
})

test('the idle wait runs from the turn’s end, however long the judge takes', async ($, on) => {
  const { begin, clock, forks, turn } = engine(on, {
    verdict: KEEP,
    forkMs: 10 * 60_000,
  })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE - 1)
  expect(forks.length).toBe(1)

  await clock.advance(1)
  await clock.settle()
  expect(forks.length).toBe(2)
})

test('a compaction meanwhile, such as Claude Code’s own idle one, is not repeated', async ($, on) => {
  const { begin, clock, compactions, turn, resize } = engine(on, { tokens: 200_000 })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE - 60_000)
  resize(undefined)
  await clock.advance(60_000)
  await clock.settle()

  expect(compactions).toEqual([])
})

test('an idle session below 175k is left as it is', async ($, on) => {
  const { begin, clock, compactions, turn, resize } = engine(on, { tokens: 174_000 })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE)
  await clock.settle()
  expect(compactions).toEqual([])

  resize(175_000)
  await turn($, 't2')
  await clock.advance(IDLE)
  await clock.settle()
  expect(compactions).toEqual([''])
})

test('an idle session on a one-hour cache is asked without a subscription', async ($, on) => {
  // An API key that opted in to the one-hour cache reports no rate limits.
  const { begin, clock, compactions, turn } = engine(on, {
    tokens: 200_000,
    rateLimits: [],
  })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE)
  await clock.settle()

  expect(compactions).toEqual([''])
})

test('an idle session on a five-minute cache is asked after 4 minutes', async ($, on) => {
  const { begin, clock, forks, logs, turn } = engine(on, {
    tokens: 200_000,
    usage: FIVE_MINUTES,
    idleVerdict: KEEP,
  })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE_5M - 1)
  expect(forks).toEqual([])

  await clock.advance(1)
  await clock.settle()
  expect(forks.length).toBe(1)
  expect(forks[0]).toContain('Your turn ended 4 minutes ago')
  expect(forks[0]).toContain(
    'Answering this reads them from the prompt cache, which renews it.',
  )

  // Kept, the context stays as it was, and nothing asks again at 55 minutes.
  await clock.advance(IDLE)
  await clock.settle()
  expect(forks.length).toBe(1)
  expect(logs).toEqual(['Kept at 200k tokens, idle 4 minutes: mid-debug'])
})

for (const [name, usage] of [
  // A turn that ran onto usage credits partway, whose later requests cached
  // for five minutes.
  [
    'wrote to the cache for both lifetimes',
    { ...HOUR, ephemeral_5m_input_tokens: 1_000, ephemeral_1h_input_tokens: 2_000 },
  ],
  ['wrote nothing to the cache', { ...USAGE, model: HOUR.model }],
  // A provider that names no lifetime reports only the whole write.
  [
    'named no cache lifetime',
    { ...USAGE, cache_creation_input_tokens: 3_000, model: HOUR.model },
  ],
] as const) {
  test(`an idle session whose turn ${name} is left as it is`, async ($, on) => {
    const { begin, clock, forks, turn } = engine(on, { tokens: 200_000, usage })
    await begin($)

    await turn($, 't1')
    await clock.advance(IDLE)
    await clock.settle()

    expect(forks).toEqual([])
  })
}

test('a session with a 200k context window is left as it is, idle or not', async ($, on) => {
  const { begin, clock, forks, logs, turn } = engine(on, {
    tokens: 180_000,
    window: 200_000,
  })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE)
  await clock.settle()

  expect(forks).toEqual([])
  expect(logs).toEqual([])
})

test(
  'off, sparkjoy asks nothing and compacts nothing, and /sparkjoy still answers',
  { options: { mode: 'off' } },
  async ($, on) => {
    const { begin, clock, compactions, forks, logs, registered, turn } = engine(on, {
      stored: ANNOUNCED,
    })
    await begin($)
    await clock.settle()

    await turn($, 't1')
    await clock.advance(IDLE)
    await clock.settle()

    expect(forks).toEqual([])
    expect(compactions).toEqual([])
    expect(logs).toEqual([])
    expect(registered).toEqual(['sparkjoy'])
  },
)

test(
  'classifying, sparkjoy asks at turn ends and in idle sessions and shows each verdict, but compacts nothing',
  { options: { mode: 'classify' } },
  async ($, on) => {
    const { begin, clock, compactions, forks, logs, turn } = engine(on, {
      stored: ANNOUNCED,
    })
    await begin($)
    await clock.settle()

    await turn($, 't1')
    await clock.advance(IDLE)
    await clock.settle()

    expect(forks.length).toBe(2)
    expect(compactions).toEqual([])
    expect(logs).toEqual([
      'Would compact at 500k tokens: the PR merged',
      'Would compact at 500k tokens, idle 55 minutes: the PR merged',
    ])
  },
)

test(
  'classifying, a verdict to keep reads as it does when on',
  { options: { mode: 'classify' } },
  async ($, on) => {
    const { begin, logs, turn } = engine(on, { verdict: KEEP })
    await begin($)

    await turn($, 't1')

    expect(logs).toEqual(['Kept at 500k tokens: mid-debug'])
  },
)

test('/sparkjoy off sets the mode off', async ($, on) => {
  const { begin, sets, type } = engine(on)
  await begin($)

  const { text } = await type($, 'sparkjoy', 'off')

  expect(sets).toEqual([{ key: 'sparkjoy.mode', value: 'off' }])
  expect(text).toBe('Off. It asks nothing and compacts nothing until /sparkjoy on.')
})

test('/sparkjoy classify sets the mode to classify', async ($, on) => {
  const { begin, sets, type } = engine(on)
  await begin($)

  const { text } = await type($, 'sparkjoy', 'classify')

  expect(sets).toEqual([{ key: 'sparkjoy.mode', value: 'classify' }])
  expect(text).toBe(
    'Classifying from the next turn end: it shows each verdict and compacts nothing until /sparkjoy on.',
  )
})

test('/sparkjoy on sets the mode on', { options: { mode: 'off' } }, async ($, on) => {
  const { begin, sets, type } = engine(on)
  await begin($)

  const { text } = await type($, 'sparkjoy', 'on')

  expect(sets).toEqual([{ key: 'sparkjoy.mode', value: 'on' }])
  expect(text).toBe('On from the next turn end.')
})

// Where `/sparkjoy` says sparkjoy asks from with the author's figures and no
// floors set.
const STARTS =
  'at a turn end from 318k, where compacting can first be worthwhile, and in an idle session from 175k, where compacting can first be worthwhile, as sparkjoy estimates it'

test(
  '/sparkjoy says where each question starts and why',
  { options: { floor: 400_000 } },
  async ($, on) => {
    const { begin, type, save } = engine(on, {
      saved: JSON.stringify({ IDLE_FLOOR: 150_000 }),
    })
    await begin($)

    const { text } = await type($, 'sparkjoy')
    save(undefined)
    const authors = await type($, 'sparkjoy')

    expect(text).toBe(
      'On. It asks whether to compact at a turn end from 400k, your floor, though compacting can first be worthwhile from 318k, and in an idle session from 150k, where compacting can first be worthwhile in your sessions, as the report estimates it.\n' +
        'This session holds about 500k tokens, and Claude Code compacts it on its own at 967k.\n' +
        'sparkjoy has asked nothing in this session yet.\n' +
        'Next, sparkjoy asks its turn-end question at the next turn end and its idle question from 150k, once the session sits idle after a turn.\n' +
        'Its question carries no instructions of yours.\n' +
        `${DEFAULT_FIGURES}\n` +
        '/sparkjoy on lets Claude decide when to compact, /sparkjoy classify only shows Claude’s verdicts, and /sparkjoy off asks nothing. /config sets the floors, lean and instructions.',
    )
    expect(authors.text).toContain(
      'in an idle session from 175k, where compacting can first be worthwhile, as sparkjoy estimates it.',
    )
  },
)

test(
  '/sparkjoy says an idle floor out of range gives way to sparkjoy’s estimate',
  { options: { idle_floor: 2_000_000 } },
  async ($, on) => {
    const { begin, type } = engine(on)
    await begin($)

    const { text } = await type($, 'sparkjoy')

    expect(text?.split('\n')[0]).toBe(
      'On. It asks whether to compact at a turn end from 318k, where compacting can first be worthwhile, and in an idle session from 175k, where compacting can first be worthwhile, as sparkjoy estimates it; your idle floor of 2000k is out of range.',
    )
  },
)

for (const [lean, share] of [
  [1, '50%'],
  [0.5, '71%'],
  [-1, '200%'],
] as const) {
  test(
    `/sparkjoy states a lean of ${lean} as the share of its cost a compaction counts at`,
    { options: { lean } },
    async ($, on) => {
      const { begin, type } = engine(on)
      await begin($)

      const { text } = await type($, 'sparkjoy')

      expect(text?.split('\n')[1]).toBe(
        `Its question at a turn end counts a compaction at ${share} of its cost, as your lean of ${lean} sets.`,
      )
    },
  )
}

test('/sparkjoy says when the session’s window leaves it nothing to ask', async ($, on) => {
  const { begin, type } = engine(on, { tokens: 180_000, window: 200_000 })
  await begin($)

  const { text } = await type($, 'sparkjoy')

  expect(text?.split('\n')[1]).toBe(
    "This session's context window is 200k, and sparkjoy acts only in sessions with a 1M window, so it asks nothing here.",
  )
})

test(
  '/sparkjoy says sparkjoy is classifying',
  { options: { mode: 'classify' } },
  async ($, on) => {
    const { begin, type } = engine(on)
    await begin($)

    const { text } = await type($, 'sparkjoy')

    expect(text?.split('\n')[0]).toBe(
      `Classifying. It asks whether to compact ${STARTS}, and shows each verdict without compacting.`,
    )
  },
)

test(
  '/sparkjoy says sparkjoy is off and quotes the start of the user’s instructions',
  { options: { mode: 'off', instructions: INSTRUCTIONS } },
  async ($, on) => {
    const { begin, type } = engine(on)
    await begin($)

    const { text } = await type($, 'sparkjoy')

    expect(text).toBe(
      `Off, so it asks nothing and compacts nothing. When on, it asks ${STARTS}.\n` +
        'This session holds about 500k tokens, and Claude Code compacts it on its own at 967k.\n' +
        'sparkjoy has asked nothing in this session yet.\n' +
        'Its question carries your instructions: "Keep the context while a pull request awaits review, and…"\n' +
        `${DEFAULT_FIGURES}\n` +
        '/sparkjoy on lets Claude decide when to compact, /sparkjoy classify only shows Claude’s verdicts, and /sparkjoy off asks nothing. /config sets the floors, lean and instructions.',
    )
  },
)

test('/sparkjoy report asks the model to run the report skill with what the user typed', async ($, on) => {
  const { begin, clock, prompts, type } = engine(on)
  await begin($)

  const { text } = await type($, 'sparkjoy', 'report since Monday')
  await clock.settle()

  expect(text).toBe('Asking the model to run the report.')
  expect(prompts).toEqual([
    'The user typed /sparkjoy report since Monday. Run the sparkjoy:report skill for them.',
  ])
})

test(
  '/sparkjoy bug asks the model to run the bug skill with the session and its settings, instructions whole',
  { options: { instructions: INSTRUCTIONS } },
  async ($, on) => {
    const { begin, clock, prompts, type } = engine(on)
    await begin($)

    const { text } = await type($, 'sparkjoy', 'bug it compacted mid-debug')
    await clock.settle()

    expect(text).toBe('Asking the model to draft a bug report.')
    expect(prompts).toEqual([
      "The user typed /sparkjoy bug it compacted mid-debug. Run the sparkjoy:bug skill for them. The session's id is s1. /sparkjoy states its settings as:\n" +
        `> On. It asks whether to compact ${STARTS}.\n` +
        '> This session holds about 500k tokens, and Claude Code compacts it on its own at 967k.\n' +
        '> sparkjoy has asked nothing in this session yet.\n' +
        '> Next, sparkjoy asks its turn-end question at the next turn end and its idle question from 175k, once the session sits idle after a turn.\n' +
        `> Its question carries your instructions: "${INSTRUCTIONS}"\n` +
        `> ${DEFAULT_FIGURES}`,
    ])
  },
)

// What /sparkjoy says of the figures its question takes where the report has
// fitted none.
const DEFAULT_FIGURES =
  "Its cost model takes sparkjoy's default figures, which /sparkjoy report fits to your sessions: after a compaction 139k, 33k of it system prompt and tools; summary 6.4k; per request +1.6k context, 713 output, 2 uncached input; context reads +11% for cache lapses; per 1M $4 input, $20 output, $8 cache write, $0.20 cache read."

// The row a surface draws for `/sparkjoy`'s answer `text`, which Claude Code
// passes after the plugin's name.
const row = ($: Engine, surface: 'terminal' | 'desktop', text: string) =>
  $.ui.mount({
    plugin: 'sparkjoy',
    surface,
    component: 'CommandOutput',
    requestId: 'm1',
    props: {
      command: 'sparkjoy',
      args: '',
      text: `sparkjoy: ${text}`,
      isErrored: false,
    },
  })

test('/sparkjoy says what sparkjoy last decided and when it asks the idle session, and draws it', async ($, on) => {
  const { begin, clock, turn, type } = engine(on, { verdict: KEEP })
  await begin($)
  await turn($, 't1')
  await clock.advance(5 * 60_000)

  const { text } = await type($, 'sparkjoy')

  expect(text?.split('\n').slice(1, 4)).toEqual([
    'This session holds about 500k tokens, and Claude Code compacts it on its own at 967k.',
    `sparkjoy's latest verdict, 5 min ago: "Kept at 500k tokens: mid-debug"`,
    'Next, sparkjoy asks its turn-end question at the next turn end and its idle question in 50 min, if the session sits idle.',
  ])
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await row($, surface, text!)
    const drawn = (await ui.findAll({ type: 'Text' })).map(found => found.text)
    expect(drawn).toContain('● sparkjoy on')
    expect(drawn).toContain(' 500k of 1M')
    expect(drawn).toContain('Kept at 500k tokens, 5 min ago')
    // The reason, on a line of its own in italics.
    expect(await ui.find({ type: 'Text', text: 'mid-debug' })).toMatchObject({
      props: { italic: true },
      text: 'mid-debug',
    })
    expect(drawn).toContain('┃ turn-end question at the next turn end')
    expect(drawn).toContain('┃ idle question in 50 min, if the session sits idle')
    expect(drawn).toContain(
      'turn ends from 318k (where compacting can first be worthwhile)',
    )
    expect(drawn).toContain(
      'idle sessions from 175k (where compacting can first be worthwhile, as sparkjoy estimates it)',
    )
    await ui.unmount()
  }
  // A row whose answer an earlier process gave shows the answer's text.
  const earlier = await row($, 'terminal', 'On. It asks whether to compact.')
  expect(await earlier.find({ type: 'Text', text: /sparkjoy on/ })).toBeUndefined()
  await earlier.unmount()
})

test('/sparkjoy says a compaction sparkjoy made, what it cost, and no idle question after it', async ($, on) => {
  const { begin, turn, type } = engine(on)
  await begin($)
  await turn($, 't1')

  const { text } = await type($, 'sparkjoy')

  // Claude Code measures the compacted context only at the next request. The
  // cost model prices compacting at 500k, with the author's figures, at 5.25M
  // cached reads: reading the context, a 6.4k summary at 100 reads a token,
  // and the next requests writing 105k to the cache at 39 reads more a token.
  expect(text?.split('\n').slice(2, 4)).toEqual([
    `sparkjoy's latest verdict, just now: "Compacted at 500k tokens: the PR merged" The cost model puts that compaction at $1.05.`,
    'Next, sparkjoy asks its idle question from 175k (175k away) and its turn-end question from 318k (318k away).',
  ])
  const ui = await row($, 'terminal', text!)
  const drawn = (await ui.findAll({ type: 'Text' })).map(found => found.text)
  expect(drawn).toContain('Compacted at 500k tokens, just now, about $1.05')
  await ui.unmount()
})

test('/sparkjoy states the figures the report fitted, when, and those it left at their defaults', async ($, on) => {
  const { begin, clock, save, type } = engine(on)
  await begin($)
  // Fitted to a user on a five-minute cache, before the report saved a price.
  save(
    JSON.stringify({
      K: 120_000,
      P: 20_000,
      SUMMARY: 8_000,
      G: 2_000,
      OUT: 500,
      IN: 3,
      READ: 1.24,
      INPUT: 20,
      WRITE: 25,
      OUTPUT: 100,
    }),
  )
  await clock.advance(2 * 60 * 60_000)

  const { text } = await type($, 'sparkjoy')

  expect(text?.split('\n').at(-2)).toBe(
    'Its cost model takes figures /sparkjoy report fitted to your sessions 2 h ago: after a compaction 120k, 20k of it system prompt and tools; summary 8k; per request +2k context, 500 output, 3 uncached input; context reads +24% for cache lapses; per 1M $4 (default) input, $20 (default) output, $5 (default) cache write, $0.20 (default) cache read.',
  )
  const ui = await row($, 'terminal', text!)
  const drawn = await ui.findAll({ type: 'Text' })
  const texts = drawn.map(found => found.text)
  expect(texts).toContain('fitted')
  expect(texts).toContain('by /sparkjoy report, 2 h ago')
  // A fitted value in bold, a default one dim.
  const value = (text: string) => drawn.find(found => found.text === text)?.props
  expect(value('120k')).toMatchObject({ bold: true, dimColor: false })
  expect(value('$5')).toMatchObject({ bold: false, dimColor: true })
  await ui.unmount()
})

test('/sparkjoy promises no question that comes only past where Claude Code compacts', async ($, on) => {
  const { begin, type } = engine(on, {
    tokens: 200_000,
    autoWindow: 280_000,
    autoSource: 'settings',
  })
  await begin($)

  const { text } = await type($, 'sparkjoy')

  expect(text?.split('\n').slice(1, 4)).toEqual([
    'This session holds about 200k tokens, and Claude Code compacts it on its own at 247k.',
    'sparkjoy has asked nothing in this session yet.',
    'Next, sparkjoy asks its idle question from 175k, once the session sits idle after a turn.',
  ])
  const ui = await row($, 'terminal', text!)
  const drawn = (await ui.findAll({ type: 'Text' })).map(found => found.text)
  expect(drawn).toContain('no turn-end question')
  expect(drawn).toContain(
    'no turn ends (the session compacts at the end of its context window, 247k, before reaching 318k)',
  )
  await ui.unmount()
})

test('/sparkjoy says a compaction the engine refused', async ($, on) => {
  const { begin, turn, type } = engine(on, { compactFailures: 1 })
  await begin($)
  await turn($, 't1')

  const { text } = await type($, 'sparkjoy')

  expect(text?.split('\n')[2]).toMatch(
    /^sparkjoy's latest verdict, just now: "Didn't compact at 500k tokens: \w*Error: /,
  )
})

test('/sparkjoy says how sparkjoy stands where its data folder can’t be made', async ($, on) => {
  const { begin, type } = engine(on, { data: null })
  await begin($)

  const { text } = await type($, 'sparkjoy')

  expect(text?.split('\n')[2]).toBe('sparkjoy has asked nothing in this session yet.')
})

test('/sparkjoy with another word says what it takes', async ($, on) => {
  const { begin, sets, type } = engine(on)
  await begin($)

  const { text } = await type($, 'sparkjoy', 'disable')

  expect(sets).toEqual([])
  expect(text).toBe(
    '/sparkjoy takes on, classify, off, report or bug, not "disable", or nothing to show its settings.',
  )
})
