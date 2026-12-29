import type {
  ContextWindowSource,
  ModelForkResult,
  ModelUsage,
  On,
  SessionContextBreakdown,
  TurnUsage,
} from 'claude-code'
import { type Engine, expect, mock, test } from 'claude-code/testing'
import { QUIET_MS, sampleChance } from '../hooks/decision'
import { dataDirOf, messageKey } from '../hooks/register'

const USAGE = {
  input_tokens: 0,
  output_tokens: 0,
  cache_creation_input_tokens: 0,
  cache_read_input_tokens: 0,
}
const COMPACT = '{"beta": 0.1, "compact": true, "reason": "the PR merged"}'
const KEEP = '{"compact": false, "reason": "mid-debug"}'
// A verdict to keep that gives β, as the turn-end question asks.
const KEEP_BETA = '{"beta": 0.9, "compact": false, "reason": "mid-debug"}'
const said = (text: string) => ({ role: 'user' as const, text, toolUses: [] })
const SUMMARY = { messages: [said('summary')] }
// The announcement of a compaction made while the conversation was the one
// message `m0`.
const ANNOUNCED = {
  'compacting:s1': {
    at: '489k tokens',
    tokens: 489_000,
    messages: [messageKey(said('m0'))],
    t: 0,
  },
}

// Settings that sample nothing, for a test whose turn ends fall below where a
// turn end is asked, where the mod would otherwise sample there by chance
// (`sampleChance`).
const NO_SAMPLES = { options: { samples_per_million: 0 } }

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

// The user's home, and sparkjoy's data folder there for a plugin loaded from
// its folder, as `claude plugin test` loads it.
const HOME = '/home/u'
const DATA = `${HOME}/.claude/plugins/data/sparkjoy-inline`

// Stands for the engine beneath the mod: a context of `tokens` until `resize`
// changes it or a compaction leaves it unmeasured, the rate-limit windows
// `rateLimits` (a subscription's five-hour and weekly ones unless told
// otherwise), turns that end reporting `usage` (`HOUR` unless told
// otherwise), a fork that answers `verdict` after a turn and `idleVerdict`
// after an idle wait, each after `forkMs` (`null`: an empty reply) and
// reporting `forkUsage` (the whole context read from the cache unless told
// otherwise), or with `forkResult` where set,
// compactions that take `compactMs` and fail `compactFailures` times before
// one succeeds, a turn whose end settles after `endMs`, a store holding
// `stored` (what an earlier process left) on a machine where sparkjoy has said
// what it does already (`welcomed`), a conversation of user messages
// with the texts `conversation`, which a turn adds a message to and a
// compaction its summary, a data folder at DATA (omitted when `hasData` is
// false, leaving no home or configuration directory in the environment),
// a figures file there holding `saved` (none when undefined),
// settings that take each change the mod makes, Claude Code's auto-compaction
// on a window of `autoWindow` (the model's unless told otherwise, and null
// where it is off) that `autoSource` set, unless CLAUDE_CODE_AUTO_COMPACT_WINDOW
// sets one, as `variable` does at launch, or `inherited` with sparkjoy's mark
// as a parent Claude Code's sparkjoy would, which it refuses to set above
// `refusesAbove`, by a hook's rejection where `rejects`, an `/autocompact` whose picker saves the window `picks` to the
// settings (none when undefined), estimating that the next request adds
// `pending` to the context, on Claude Code `version`, in a terminal or the
// SDK host `entrypoint` names, run by another Claude Code's model where
// `isNested`, attached to `surfaces`, where a `/compact` the
// mod runs waits `queueMs` for its turn, and a record of what it was asked.
function engine(
  on: On,
  {
    tokens = 500_000,
    window = 1_000_000,
    verdict = COMPACT as string | null,
    idleVerdict = COMPACT as string | null,
    forkMs = 0,
    forkUsage = undefined as ModelUsage | undefined,
    forkResult = undefined as ModelForkResult | undefined,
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
    hasData = true,
    saved = undefined as string | undefined,
    autoWindow = undefined as number | null | undefined,
    autoSource = 'model-default' as ContextWindowSource,
    variable = undefined as string | undefined,
    inherited = undefined as string | undefined,
    refusesAbove = Infinity,
    rejects = false,
    picks = undefined as number | undefined,
    pending = 0,
    isUsageBroken = false,
    version = '2.1.332',
    entrypoint = undefined as string | undefined,
    isNested = false,
    surfaces = [] as ('terminal' | 'desktop')[],
    queueMs = 0,
  } = {},
) {
  const clock = mock.clock(on)
  // The test's own engine, which compacts as `/compact` runs.
  let host: Engine | undefined
  let savedAt = clock.now()
  let size: number | undefined = tokens
  let failures = compactFailures
  const messages = [...conversation]
  const forks: string[] = []
  // The instructions of each compaction the mod made, `''` for none.
  const compactions: string[] = []
  // Each of Claude Code's automatic compactions that went ahead, by its trigger.
  const own: string[] = []
  // Each slash command run, with its arguments, and registered.
  const commands: string[] = []
  const registered: string[] = []
  // Each change the mod made to its settings.
  const sets: { key: string; value: unknown }[] = []
  const logs: string[] = []
  // The environment as it stands, each value the mod set
  // CLAUDE_CODE_AUTO_COMPACT_WINDOW to, undefined where it took the variable
  // away, and the value each `/autocompact` found.
  const env: Record<string, string | undefined> = {
    HOME: hasData ? HOME : undefined,
    CLAUDE_CODE_ENTRYPOINT: entrypoint,
    CLAUDECODE: isNested ? '1' : undefined,
    CLAUDE_CODE_AUTO_COMPACT_WINDOW: variable ?? inherited,
    SPARKJOY_AUTO_COMPACT_WINDOW: inherited,
  }
  const windows: (string | undefined)[] = []
  const autocompacts: (string | undefined)[] = []

  // The files the mod wrote, by path.
  const files: Record<string, string> = {}
  // A path as the tests write it: Claude Code on Windows passes `/home/u` as
  // `D:\home\u`.
  const posix = (path: string) => path.replace(/^[A-Z]:/, '').replaceAll('\\', '/')

  mock.store(on, { welcomed: true, ...stored })
  on('env.get', (_, e) => ({ value: env[e.name] }))
  on('env.set', (_, e) => {
    const isWindow = e.name === 'CLAUDE_CODE_AUTO_COMPACT_WINDOW'
    if (isWindow && Number(e.value ?? 0) > refusesAbove) {
      if (rejects) throw new Error('a security plugin refused it')
      return { value: { deny: 'an organization’s rule' } }
    }
    env[e.name] = e.value
    if (isWindow) windows.push(e.value)
    return { value: {} }
  })
  on('session.id', () => ({ value: 's1' }))
  on('session.version', () => ({ value: { version, base: version } }))
  on('fs.read', (_, e) => {
    const written = files[posix(e.path)]
    if (written !== undefined) return { value: written }
    if (posix(e.path) !== `${DATA}/figures.json` || saved === undefined)
      throw new Error(`ENOENT: no such file or directory, open '${e.path}'`)
    return { value: saved }
  })
  on('fs.stat', (_, e) => {
    if (posix(e.path) !== `${DATA}/figures.json` || saved === undefined)
      throw new Error(`ENOENT: no such file or directory, stat '${e.path}'`)
    return {
      value: { kind: 'file', size: saved.length, mtimeMs: savedAt, isLink: false },
    }
  })
  // A folder exists once a file is written in it.
  const within = (folder: string) =>
    Object.keys(files).filter(path => path.startsWith(`${folder}/`))
  on('fs.exists', (_, e) => {
    const path = posix(e.path)
    return { value: path in files || within(path).length > 0 }
  })
  on('fs.list', (_, e) => ({
    value: within(posix(e.path)).map(path => ({
      name: path.slice(posix(e.path).length + 1),
      kind: 'file' as const,
      size: files[path]!.length,
      mtimeMs: 0,
      isLink: false,
    })),
  }))
  on('fs.write', (_, e) => {
    files[posix(e.path)] = e.text
    return { value: undefined }
  })
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.surfaces', () => ({ value: surfaces }))
  on('session.attach', (_, e) => ({ clientId: e.clientId }))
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
  // Claude Code compacts 33k short of its window, as 2.1.334 does, and puts the
  // variable's window, within the model's, above any other.
  on('session.usage', (_, e) => {
    if (isUsageBroken) throw new Error('usage unavailable')
    const held = env.CLAUDE_CODE_AUTO_COMPACT_WINDOW
    const raw =
      held === undefined ? (autoWindow ?? window) : Math.min(window, Number(held))
    const breakdown = {
      totalTokens: (size ?? 0) + pending,
      rawMaxTokens: raw,
      autocompactSource:
        held !== undefined ? 'env' : autoWindow === null ? 'auto' : autoSource,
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
    if (forkResult !== undefined) return { value: forkResult }
    const answer = e.prompt.includes('minutes ago') ? idleVerdict : verdict
    if (answer === null)
      return { value: { isAnswered: false, reason: 'empty-reply', usage } }
    return { value: { isAnswered: true, text: answer, usage } }
  })
  // A plugin's `$.session.compact` reaches here as the plugin made it, with no
  // `trigger`; the engine stamps it `plugin`.
  on('session.compact', async (_, e) => {
    if (entrypoint !== undefined && e.trigger === undefined)
      throw new Error('not available in a headless (-p / SDK) session yet')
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
  on('command.run', async (_, e) => {
    commands.push(e.args ? `${e.command} ${e.args}` : e.command)
    if (e.command === 'compact' && entrypoint !== undefined) {
      if (queueMs > 0) await clock.sleep(queueMs)
      const { skip } = await host!.session.compact({
        trigger: 'manual',
        messages: messages.map(said),
      } as never)
      return skip === undefined ? {} : { text: `Not compacted · ${skip}` }
    }
    if (e.command === 'autocompact') {
      autocompacts.push(env.CLAUDE_CODE_AUTO_COMPACT_WINDOW)
      if (picks !== undefined) [autoWindow, autoSource] = [picks, 'settings']
    }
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
    // The check waits for the turn end to stay quiet.
    await clock.advance(QUIET_MS)
    await clock.settle()
  }

  // Runs request `index` of turn `turnId`, in a subagent's loop where
  // `agentId` names one, after the request before it read the context
  // `resize` last set. Lets what it starts settle.
  async function step($: Engine, turnId: string, index: number, agentId?: string) {
    const stream = $.turn.step({
      turnId,
      index,
      model: 'claude-opus-5-5',
      messageCount: 1,
      agentId,
    })
    while (!(await stream.next()).done);
    await stream.result
    await clock.settle()
  }

  // Starts the session the mod hears, under the REPL unless told otherwise.
  async function begin($: Engine, isInteractive = true) {
    host = $
    await $.session.start({
      cwd: '/',
      surface: isInteractive ? 'terminal' : null,
      isInteractive,
    })
  }

  // The desktop app attaches as it shows the session to a person.
  const attach = ($: Engine) => $.session.attach({ surface: 'desktop', clientId: 'c1' })

  const resize = (to: number | undefined) => (size = to)

  // Saves a figures file, as the report does, or removes it.
  const save = (text: string | undefined) => {
    saved = text
    savedAt = clock.now()
  }

  // Breaks Claude Code's usage reads, or switches to a model of another window.
  const breakUsage = (is = true) => (isUsageBroken = is)
  const switchModel = (to: number) => (window = to)

  // CLAUDE_CODE_AUTO_COMPACT_WINDOW and sparkjoy's mark as they stand.
  const variableNow = () => env.CLAUDE_CODE_AUTO_COMPACT_WINDOW
  const markNow = () => env.SPARKJOY_AUTO_COMPACT_WINDOW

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
    Object.keys(files)
      .filter(path => path.startsWith(`${DATA}/log/s1/${day}`))
      .sort()
      .map(path => files[path])
      .join('')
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
    sets,
    logs,
    windows,
    autocompacts,
    variableNow,
    markNow,
    breakUsage,
    switchModel,
    records,
    files,
    begin,
    attach,
    turn,
    step,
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
// with FITTED's.
const AUTHORS = 'the cost model says to compact when `β < 0.64`'
const FITTEDS = 'the cost model says to compact when `β < 0.73`'

test('a finished turn compacts with no instructions and no /compact row', async ($, on) => {
  const { begin, forks, compactions, commands, logs, turn } = engine(on)
  await begin($)

  await turn($, 't1')

  expect(forks.length).toBe(1)
  expect(compactions).toEqual([''])
  expect(commands).toEqual([])
  expect(logs).toEqual([
    'Compacting at 500k tokens · the PR merged · value of context 0.10 < 0.64 threshold',
  ])
})

test('in the desktop app a finished turn compacts through /compact', async ($, on) => {
  const { begin, attach, own, commands, logs, turn, records } = engine(on, {
    entrypoint: 'claude-desktop',
  })
  await begin($, false)
  await attach($)

  await turn($, 't1')

  expect(commands).toEqual(['compact'])
  expect(own).toEqual(['manual'])
  expect(logs).toEqual([
    'Compacting at 500k tokens · the PR merged · value of context 0.10 < 0.64 threshold',
  ])
  const { skip, error } = records('1970-01-01').find(r => r.phase === 'end')!
  expect([skip, error]).toEqual([undefined, undefined])
})

test('in T3 Code a finished turn compacts through /compact, with nothing attached', async ($, on) => {
  const { begin, commands, turn } = engine(on, { entrypoint: 't3-code' })
  await begin($, false)

  await turn($, 't1')

  expect(commands).toEqual(['compact'])
})

test('a claude -p that the model runs in T3 Code gets no check', async ($, on) => {
  const { begin, forks, turn } = engine(on, { entrypoint: 't3-code', isNested: true })
  await begin($, false)

  await turn($, 't1')

  expect(forks).toEqual([])
})

test('in the desktop app a /compact that waited behind a new turn compacts nothing', async ($, on) => {
  const { begin, attach, clock, own, commands, turn, records } = engine(on, {
    entrypoint: 'claude-desktop',
    queueMs: 1_000,
  })
  await begin($, false)
  await attach($)
  await turn($, 't1')

  // Claude Code started it before the command reached the queue.
  await $.turn.start({ text: 'one more thing', turnId: 't2' })
  await clock.advance(1_000)
  await clock.settle()

  expect(commands).toEqual(['compact'])
  expect(own).toEqual([])
  expect(records('1970-01-01').find(r => r.phase === 'end')?.skip).toBe(
    'Not compacted · the conversation moved on',
  )
})

test('in the desktop app a /compact the user types goes ahead', async ($, on) => {
  const { begin, attach, own, type, turn } = engine(on, {
    entrypoint: 'claude-desktop',
    verdict: KEEP,
  })
  await begin($, false)
  await attach($)
  await turn($, 't1')

  await type($, 'compact')

  expect(own).toEqual(['manual'])
})

test('in the desktop app /sparkjoy off says how to turn sparkjoy off', async ($, on) => {
  const { begin, attach, type } = engine(on, { entrypoint: 'claude-desktop' })
  await begin($, false)
  await attach($)

  const { text: already } = await type($, 'sparkjoy', 'on')
  const { text } = await type($, 'sparkjoy', 'off')

  expect(already).toStartWith('On')
  expect(text).toBe(
    'Still on: Claude Code lets a plugin change its settings only in a terminal. Ask Claude to set mode to "off" under pluginConfigs["sparkjoy@sparkjoy"].options in ~/.claude/settings.json, which applies at once.',
  )
})

test('/sparkjoy as the first message in the desktop app finds sparkjoy on', async ($, on) => {
  // The app attaches only after the command has answered.
  const { begin, attach, type, turn, commands, records } = engine(on, {
    entrypoint: 'claude-desktop',
  })
  await begin($, false)

  const { text } = await type($, 'sparkjoy')
  await attach($)
  await turn($, 't1')

  expect(text).toStartWith('On. It checks')
  expect(records('1970-01-01').filter(r => r.event === 'session.start').length).toBe(1)
  expect(commands).toContain('compact')
})

test('sparkjoy stays on as it reloads in a session the desktop app shows', async ($, on) => {
  // As a change of its settings reloads it, with no new attach.
  const { begin, type } = engine(on, {
    entrypoint: 'claude-desktop',
    surfaces: ['desktop'],
  })
  await begin($, false)

  const { text } = await type($, 'sparkjoy')

  expect(text).toStartWith('On. It checks')
  expect(text).toEndWith(
    'ask Claude to set mode (on, classify or off), compact_bias, samples_per_million or instructions under pluginConfigs["sparkjoy@sparkjoy"].options in ~/.claude/settings.json.',
  )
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
    t: '1970-01-01T00:00:02.000Z',
    session: 's1',
    version: null,
    claude_code: '2.1.332',
    auto_compact_threshold: 967_000,
    auto_compact_window: 1_000_000,
    event: 'verdict',
    kind: 'Compacting',
    reason: 'the PR merged',
    tokens: 500_000,
    compacts_at: 967_000,
    figures: expect.objectContaining({ LAPSED: 0.5657, ENDED: 0.0657, K: 138_730 }),
    beta_threshold: 0.64,
    window: 1_000_000,
    compact_bias: 0,
    usage: { ...USAGE, cache_read_input_tokens: 500_000 },
    missed: false,
    answer: {
      beta: 0.1,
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
  NO_SAMPLES,
  async ($, on) => {
    const { begin, clock, turn, resize, records } = engine(on, {
      tokens: 200_000,
      verdict: KEEP,
    })
    await begin($)

    // Where the question's threshold is 0, so its rule could only keep.
    await turn($, 't1')
    resize(400_000)
    await turn($, 't2')
    await $.turn.start({ text: 'go', turnId: 't3' })
    await $.turn.complete({
      answer: '',
      durationMs: 1,
      isAborted: true,
      turnId: 't3',
      reason: 'aborted',
    })
    await clock.advance(QUIET_MS)
    await clock.settle()
    await $.session.end({ reason: 'clear', sessionId: 's1', resume: { id: '' } })
    await clock.settle()

    const logged = records('1970-01-01').filter(r => r.event !== 'verdict')
    expect(logged).toEqual([
      expect.objectContaining({
        event: 'session.start',
        settings: { mode: 'on', compact_bias: 0, instructions: '' },
      }),
      expect.objectContaining({
        event: 'turn.complete',
        mode: 'on',
        turn_id: 't1',
        reason: 'answer',
        usage: HOUR,
        tokens: 200_000,
        window: 1_000_000,
        idle_from: 164_297,
        idle_wait_minutes: 55,
        skipped: 'threshold 0',
      }),
      expect.objectContaining({ turn_id: 't2', tokens: 400_000, skipped: null }),
      expect.objectContaining({ turn_id: 't3', reason: 'aborted', skipped: 'aborted' }),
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
        mode: 'off',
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

test('sparkjoy logs each compaction that reaches it, held off or not, with what it came to', async ($, on) => {
  const { begin, clock, turn, records } = engine(on, {
    tokens: 300_000,
    pending: 10_000,
    verdict: KEEP,
  })
  await begin($)

  await turn($, 't1')
  // Claude Code's idle compaction, which sparkjoy's idle question covers.
  await auto($)
  await $.turn.start({ text: 'go', turnId: 't2' })
  await auto($, 'auto', 'a1')
  await auto($)
  await clock.settle()

  expect(records('1970-01-01').filter(r => r.event === 'session.compact')).toEqual([
    expect.objectContaining({
      auto_compact_threshold: 967_000,
      trigger: 'auto',
      tokens: 310_000,
      between_turns: true,
      held: true,
      skip: 'sparkjoy decides when to compact, below 967k',
    }),
    expect.objectContaining({ trigger: 'auto', agent_id: 'a1', held: false }),
    expect.objectContaining({ trigger: 'auto', between_turns: false, held: false }),
  ])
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
    expect.objectContaining({ tokens: null, held: false }),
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
// question says to compact below a β of 0.70.
test('the question states the cost model’s threshold at the context it asks about', async ($, on) => {
  const { begin, forks, turn, resize } = engine(on, { verdict: KEEP })
  await begin($)

  await turn($, 't1')
  resize(604_049)
  await turn($, 't2')

  expect(forks[0]).toContain('Your turn just ended with 500k tokens of context.')
  expect(forks[0]).toContain(AUTHORS)
  expect(forks[1]).toContain(
    'At 604k, for a session that is average in everything except β, the cost model says to compact when `β < 0.70` and keep otherwise.',
  )
})

test('the question states the threshold the report’s figures give', async ($, on) => {
  const { begin, forks, turn } = engine(on, { verdict: KEEP, saved: FITTED })
  await begin($)

  await turn($, 't1')

  expect(forks[0]).toContain(FITTEDS)
})

// The threshold at 350k at each bias, with the author's figures. A bias counts
// each compaction at 2^(-bias/2) of its cost, so a positive one compacts at a
// higher β, and an unset one (Claude Code's "") counts it at its whole cost.
// Where the threshold is 0, its rule could only keep, so sparkjoy asks
// nothing. A bias past 20 either way counts as 20: at -2000 a compaction would
// cost more than a number holds, and compacting would seem cheapest at any β.
for (const [bias, threshold] of [
  [2, 0.56],
  [1, 0.51],
  [-2, 0.22],
  [-2000, 0],
  ['', 0.44],
] as const) {
  const name = bias === '' ? 'an unset bias' : `a bias of ${bias}`
  test(
    threshold === 0
      ? `${name} has sparkjoy ask nothing at 350k, where the threshold is 0`
      : `${name} has the question at 350k compact below ${threshold}`,
    { options: { compact_bias: bias, samples_per_million: 0 } },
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
          `the cost model says to compact when \`β < ${threshold.toFixed(2)}\``,
        )
    },
  )
}

test(
  'a bias is logged with each verdict',
  { options: { compact_bias: 1 } },
  async ($, on) => {
    const { begin, turn, records } = engine(on, { verdict: KEEP })
    await begin($)

    await turn($, 't1')

    expect(records('1970-01-01').find(r => r.event === 'verdict')).toEqual(
      expect.objectContaining({ compact_bias: 1 }),
    )
  },
)

test(
  'an idle session’s question states the fitted figures too',
  NO_SAMPLES,
  async ($, on) => {
    const { begin, clock, forks, turn } = engine(on, { tokens: 200_000, saved: FITTED })
    await begin($)

    await turn($, 't1')
    await clock.advance(IDLE)
    await clock.settle()

    expect(forks[0]).toContain(
      'the next request writes all but 20k of the context to the cache again, against about 100k after a compaction',
    )
  },
)

test(
  'the report’s figures decide where sparkjoy asks an idle session',
  NO_SAMPLES,
  async ($, on) => {
    // With every idle question followed by a cache write, compacting an idle
    // session can first be worthwhile from 145k.
    const saved = JSON.stringify({ LAPSED: 1, ENDED: 0 })
    const { begin, clock, forks, turn, resize, type } = engine(on, {
      verdict: KEEP,
      tokens: 350_000,
      saved,
    })
    await begin($)

    // Where the question's threshold is above 0.
    await turn($, 't1')
    expect(forks.length).toBe(1)

    // Below where the author's figures start asking, above where these do.
    resize(155_000)
    await turn($, 't2')
    await clock.advance(IDLE)
    await clock.settle()
    expect(forks.length).toBe(2)

    const { text } = await type($, 'sparkjoy')
    expect(text).toContain(
      'and in idle sessions from 145k, the sizes where compacting can first be worthwhile.',
    )
  },
)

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
  // alone moves the author's threshold at 500k from 0.64 to 0.51.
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

  expect(forks[0]).toContain('the cost model says to compact when `β < 0.51`')
})

for (const [name, options] of [
  ['a figures file that isn’t JSON', { saved: '{"K": 120' }],
  ['a figures file that holds no object', { saved: 'null' }],
  [
    'a context after a compaction no larger than the system prompt and tools in it',
    { saved: JSON.stringify({ K: 10_002, P: 30_000 }) },
  ],
  [
    'a process with no home or configuration directory',
    { saved: FITTED, hasData: false },
  ],
] as const) {
  test(`${name} leaves the question the author’s`, async ($, on) => {
    const { begin, forks, turn } = engine(on, { verdict: KEEP, ...options })
    await begin($)

    await turn($, 't1')

    expect(forks[0]).toContain(AUTHORS)
  })
}

test('the report’s measure of the context after a compaction counts anywhere below the window', async ($, on) => {
  // With this K the question's threshold is 0 until about 484k.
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
  // An idle session is asked from past K, where compacting one can first be
  // worthwhile with this K.
  expect(records('1970-01-01').find(r => r.event === 'turn.complete')).toEqual(
    expect.objectContaining({ idle_from: 338_220 }),
  )
  const { text } = await type($, 'sparkjoy')
  expect(text).toContain(
    'in idle sessions from 338k, the sizes where compacting can first be worthwhile.',
  )
})

// What the question says between what it asks to decide and the answer's
// format.
const INSTRUCTIONS =
  'Keep the context while a pull request awaits review, and compact once it merges.'
const ADDED = `\n\nThe user added these instructions for this decision:\n${INSTRUCTIONS}\n\n`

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
    expect(forks[0]).toContain(`${ADDED}Reply with`)
    expect(forks[1]).toContain(`${ADDED}Reply with`)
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

      expect(forks[0]).toContain('and keep otherwise.\n\nReply with')
    },
  )
}

test('a verdict to keep leaves the conversation alone and says why, comparing β with the threshold', async ($, on) => {
  const { begin, forks, compactions, logs, turn } = engine(on, { verdict: KEEP_BETA })
  await begin($)

  await turn($, 't1')

  expect(forks.length).toBe(1)
  expect(compactions).toEqual([])
  expect(logs).toEqual([
    'Kept at 500k tokens · mid-debug · value of context 0.90 > 0.64 threshold',
  ])
})

test('an exact tie between β and its threshold formats with =', async ($, on) => {
  const { begin, logs, turn } = engine(on, {
    verdict: JSON.stringify({ beta: 0.64, compact: false, reason: 'borderline' }),
  })
  await begin($)

  await turn($, 't1')

  expect(logs).toEqual([
    'Kept at 500k tokens · borderline · value of context 0.64 = 0.64 threshold',
  ])
})

test('a request is sampled with a chance of its growth over the request before, times the samples per 1M tokens', () => {
  expect(sampleChance(500_000, 1)).toBe(0.5)
  expect(sampleChance(1_600, 1)).toBe(0.0016)
  expect(sampleChance(1_600, 10)).toBe(0.016)
  expect(sampleChance(200_000, 10)).toBe(1)
  expect(sampleChance(2_000_000, 1)).toBe(1)
  expect(sampleChance(-40_000, 1)).toBe(0)
  expect(sampleChance(500_000, 0)).toBe(0)
})

// On a 2M window a request can grow by 1M over the one before, which samples
// it whatever the draw: the turn's first request reads 300k, the next 1.3M,
// which the fork reads again before the third goes out.
test('a request the turn goes on from is sampled, said as mid-turn, logged with no line, and never compacts', async ($, on) => {
  const { begin, forks, compactions, logs, records, resize, step } = engine(on, {
    window: 2_000_000,
    tokens: 300_000,
  })
  await begin($)
  await $.turn.start({ text: 'go', turnId: 't1' })

  await step($, 't1', 1)
  resize(1_300_000)
  await step($, 't1', 2)

  expect(forks.length).toBe(1)
  expect(forks[0]).toContain(
    'You are in the middle of your turn, with 1300k tokens of context, and your work goes on after this reply.',
  )
  expect(forks[0]).toContain(
    'It takes about a minute, which pauses the work under way.',
  )
  expect(forks[0]).toContain('the cost model says to compact when `β < 0.85`')
  expect(forks[0]).toContain('In the middle of a turn β averages about 1.2;')
  expect(forks[0]).toContain('that counts toward β')
  expect(compactions).toEqual([])
  expect(logs).toEqual([])
  expect(records('1970-01-01').filter(r => r.event === 'sample')).toEqual([
    expect.objectContaining({
      kind: 'Would compact',
      reason: 'the PR merged',
      turn_end: false,
      interruption: true,
      turn_id: 't1',
      step: 1,
      tokens: 1_300_000,
      grew: 1_000_000,
      chance: 1,
      beta_threshold: 0.85,
      window: 2_000_000,
      missed: false,
      answer: { beta: 0.1, compact: true, reason: 'the PR merged' },
    }),
  ])
})

// Each request below grows by 1M where it grows at all, which would sample it
// whatever the draw but for what the test names.
test('a turn’s first request, a subagent’s, and one after the context lost its measure are not sampled', async ($, on) => {
  const { begin, forks, logs, records, resize, step } = engine(on, {
    window: 2_000_000,
    tokens: 300_000,
  })
  await begin($)
  await $.turn.start({ text: 'go', turnId: 't1' })
  await step($, 't1', 1)

  // The turn before ended at 1.3M, so the next turn's first request asks
  // nothing, at a turn end already asked about.
  resize(1_300_000)
  await $.turn.start({ text: 'go on', turnId: 't2' })
  await step($, 't2', 0)
  resize(300_000)
  await step($, 't2', 1)
  resize(1_300_000)
  await step($, 't2', 2, 'a1')
  // A compaction leaves the context unmeasured until the next request.
  resize(undefined)
  await step($, 't2', 2)
  resize(1_300_000)
  await step($, 't2', 3)

  expect(forks).toEqual([])
  expect(logs).toEqual([])
  expect(records('1970-01-01').filter(r => r.event === 'sample')).toEqual([])
})

// The read before the last fails, so the last request's growth can't be
// counted from the 300k before it, which would sample it whatever the draw.
test('a context it can’t read leaves no baseline, and samples nothing', async ($, on) => {
  const { begin, breakUsage, forks, logs, records, resize, step } = engine(on, {
    window: 2_000_000,
    tokens: 300_000,
  })
  await begin($)
  await $.turn.start({ text: 'go', turnId: 't1' })
  await step($, 't1', 1)

  breakUsage()
  resize(1_290_000)
  await step($, 't1', 2)
  breakUsage(false)
  resize(1_300_000)
  await step($, 't1', 3)

  expect(forks).toEqual([])
  expect(logs).toEqual([])
  expect(records('1970-01-01').filter(r => r.event === 'sample')).toEqual([])
})

test('a sample’s record names the moment it was asked about, however late its answer', async ($, on) => {
  const { begin, clock, records, resize, step } = engine(on, {
    window: 2_000_000,
    tokens: 300_000,
    forkMs: 5_000,
  })
  await begin($)
  await $.turn.start({ text: 'go', turnId: 't1' })
  await step($, 't1', 1)
  resize(1_300_000)
  await step($, 't1', 2)
  await clock.advance(5_000)

  expect(records('1970-01-01').filter(r => r.event === 'sample')).toEqual([
    expect.objectContaining({ t: '1970-01-01T00:00:00.000Z', step: 1 }),
  ])
})

test(
  'at 10 samples per 1M tokens, a request that grew by 100k is sampled whatever the draw',
  { options: { samples_per_million: 10 } },
  async ($, on) => {
    const { begin, forks, resize, step } = engine(on, { tokens: 400_000 })
    await begin($)
    await $.turn.start({ text: 'go', turnId: 't1' })

    await step($, 't1', 1)
    resize(500_000)
    await step($, 't1', 2)

    expect(forks.length).toBe(1)
  },
)

// A growth of 1M would be sampled whatever the draw at the default of 1.
test(
  'at 0 samples per 1M tokens nothing is sampled',
  { options: { samples_per_million: 0 } },
  async ($, on) => {
    const { begin, forks, resize, step } = engine(on, {
      window: 2_000_000,
      tokens: 300_000,
    })
    await begin($)
    await $.turn.start({ text: 'go', turnId: 't1' })

    await step($, 't1', 1)
    resize(1_300_000)
    await step($, 't1', 2)

    expect(forks).toEqual([])
  },
)

// The turn grows from 100k to 200k by a request it goes on from, then to 250k
// by its last, all below the 259,104 tokens from which a turn end is asked
// with the author's figures. At 10 samples per 1M tokens the request's growth
// is sampled whatever the draw, and so is the turn's end, for the 150k the
// whole turn added.
test(
  'a request below where a turn end is asked is sampled, stating a threshold of 0, while the turn end there is only sampled',
  { options: { samples_per_million: 10 } },
  async ($, on) => {
    const { begin, clock, forks, records, resize, step } = engine(on, {
      tokens: 100_000,
    })
    await begin($)
    await $.turn.start({ text: 'go', turnId: 't1' })

    await step($, 't1', 0)
    await step($, 't1', 1)
    resize(200_000)
    await step($, 't1', 2)
    resize(250_000)
    await $.turn.complete({
      answer: 'done',
      durationMs: 1,
      isAborted: false,
      turnId: 't1',
      reason: 'answer',
      usage: HOUR,
    })
    await clock.advance(QUIET_MS)
    await clock.settle()

    expect(forks.length).toBe(2)
    expect(forks[0]).toContain(
      'You are in the middle of your turn, with 200k tokens of context',
    )
    expect(forks[0]).toContain('the cost model says to compact when `β < 0.00`')
    expect(forks[1]).toContain('Your turn just ended with 250k tokens of context.')
    const logged = records('1970-01-01')
    expect(logged.filter(r => r.event === 'sample')).toEqual([
      expect.objectContaining({
        turn_end: false,
        tokens: 200_000,
        grew: 100_000,
        beta_threshold: 0,
      }),
      expect.objectContaining({
        turn_end: true,
        tokens: 250_000,
        grew: 150_000,
        chance: 1,
      }),
    ])
    expect(logged.filter(r => r.event === 'verdict')).toEqual([])
    expect(logged.find(r => r.event === 'turn.complete')).toEqual(
      expect.objectContaining({ tokens: 250_000, skipped: 'threshold 0' }),
    )
  },
)

// 100k and 200k are below the 259,104 tokens from which a turn end is asked
// with the author's figures. The first turn adds nothing the mod measured, so
// its end is never sampled; the second adds 100k, which at 10 samples per 1M
// tokens samples its end whatever the draw.
test(
  'a turn end below where one is asked is sampled with the turn end’s question, logged with no line, and never compacts',
  { options: { samples_per_million: 10 } },
  async ($, on) => {
    const { begin, clock, compactions, forks, logs, records, resize, step, turn } =
      engine(on, { tokens: 100_000 })
    await begin($)
    await turn($, 't0')
    expect(forks).toEqual([])

    await $.turn.start({ text: 'go', turnId: 't1' })
    await step($, 't1', 0)
    resize(200_000)
    await $.turn.complete({
      answer: 'Merged #12. ✅',
      durationMs: 1,
      isAborted: false,
      turnId: 't1',
      reason: 'answer',
      usage: HOUR,
    })
    await clock.advance(QUIET_MS)
    await clock.settle()

    expect(forks.length).toBe(1)
    expect(forks[0]).toContain('Your turn just ended with 200k tokens of context.')
    expect(forks[0]).toContain('the cost model says to compact when `β < 0.00`')
    expect(compactions).toEqual([])
    expect(logs).toEqual([])
    const logged = records('1970-01-01')
    expect(logged.filter(r => r.event === 'turn.complete')).toEqual([
      expect.objectContaining({ tokens: 100_000, skipped: 'threshold 0' }),
      expect.objectContaining({ tokens: 200_000, skipped: 'threshold 0' }),
    ])
    expect(logged.filter(r => r.event === 'sample')).toEqual([
      expect.objectContaining({
        kind: 'Would compact',
        turn_end: true,
        turn_id: 't1',
        grew: 100_000,
        chance: 1,
        tokens: 200_000,
        beta_threshold: 0,
        answer: { beta: 0.1, compact: true, reason: 'the PR merged' },
      }),
    ])
    expect(logged.filter(r => r.event === 'verdict')).toEqual([])
  },
)

// With the author's figures the question's threshold first rises above 0, to
// 0.01, at 259,104 tokens.
test(
  'below where the question’s threshold rises above 0 the mod asks no judge and prints nothing',
  NO_SAMPLES,
  async ($, on) => {
    const { begin, forks, compactions, logs, records, turn, resize } = engine(on)
    await begin($)

    resize(259_000)
    await turn($, 't1')
    expect(forks).toEqual([])
    expect(logs).toEqual([])
    expect(records('1970-01-01').find(r => r.event === 'turn.complete')).toEqual(
      expect.objectContaining({ tokens: 259_000, skipped: 'threshold 0' }),
    )

    resize(260_000)
    await turn($, 't2')
    expect(forks.length).toBe(1)
    expect(forks[0]).toContain('the cost model says to compact when `β < 0.01`')
    expect(compactions).toEqual([''])
  },
)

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
  await clock.advance(QUIET_MS)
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
  expect(logs).toEqual(['No verdict at 500k tokens · the model replied with no text'])
})

test('a fork whose request was refused, and so read nothing, says nothing of the cache', async ($, on) => {
  const { begin, logs, turn } = engine(on, { verdict: null, forkUsage: USAGE })
  await begin($)

  await turn($, 't1')

  expect(logs).toEqual(['No verdict at 500k tokens · the model replied with no text'])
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

  expect(logs).toEqual([
    'Compacting at 500k tokens · the PR merged · value of context 0.10 < 0.64 threshold',
  ])
})

test('a question that read the whole context from the cache hit it, however long the reply after it', async ($, on) => {
  const { begin, logs, turn } = engine(on, {
    forkUsage: { ...USAGE, input_tokens: 80_000, cache_read_input_tokens: 500_000 },
  })
  await begin($)

  await turn($, 't1')

  expect(logs).toEqual([
    'Compacting at 500k tokens · the PR merged · value of context 0.10 < 0.64 threshold',
  ])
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
    'Kept at 920k tokens · mid-debug',
    'Kept at 920k tokens, idle 55 minutes · mid-debug',
  ])
})

// The threshold weighs later compactions up to the session's own window. Were
// they to end at 1M, a turn end at 1M on a 2M window would have no later
// compaction to weigh, and the question would say to compact at any β.
test('on a window past 1M, the threshold weighs later compactions up to it', async ($, on) => {
  const { begin, forks, turn } = engine(on, {
    tokens: 1_000_000,
    window: 2_000_000,
    verdict: KEEP,
  })
  await begin($)

  await turn($, 't1')

  expect(forks[0]).toContain('the cost model says to compact when `β < 0.81`')
})

// Claude Code 2.1.334's 400k window, which an experiment sets for 1M models,
// so that it compacts at 367k.
const EXPERIMENT = { autoWindow: 400_000, autoSource: 'experiment' } as const

// Claude Code's own compaction of the main conversation, or of agent `agentId`'s.
const auto = ($: Engine, trigger: 'auto' | 'precompute' = 'auto', agentId?: string) =>
  $.session.compact({ trigger, messages: [said('m0')], ...(agentId && { agentId }) })

// Where the session compacts at the end of its context window, as each turn
// end's record keeps it.
const TURN_ENDS = (records: (day: string) => Record<string, unknown>[]) =>
  records('1970-01-01')
    .filter(r => r.event === 'turn.complete')
    .map(r => r.auto_compact_threshold)

test('on, sparkjoy sets the auto-compact window to the model’s whole window where an experiment shrank it', async ($, on) => {
  const { begin, clock, turn, variableNow, records, type } = engine(on, {
    ...EXPERIMENT,
    tokens: 300_000,
    verdict: KEEP,
  })
  await begin($)
  await clock.settle()

  const { text } = await type($, 'sparkjoy')
  await turn($, 't1')

  expect(variableNow()).toBe('1000000')
  expect(text?.split('\n')[1]).toBe(
    'This session holds about 300k tokens and compacts at 967k, the end of its context window.',
  )
  expect(TURN_ENDS(records)).toEqual([967_000])
})

test('on, sparkjoy sets no window where the model’s own stands, which it would not move', async ($, on) => {
  const { begin, clock, turn, windows, records } = engine(on, {
    tokens: 300_000,
    verdict: KEEP,
  })
  await begin($)
  await clock.settle()

  await turn($, 't1')

  expect(windows).toEqual([])
  expect(TURN_ENDS(records)).toEqual([967_000])
})

test('on, Claude Code’s compactions within a turn go ahead, as they come only at the end of the context window', async ($, on) => {
  const { begin, own, turn } = engine(on, {
    ...EXPERIMENT,
    tokens: 380_000,
    verdict: KEEP,
  })
  await begin($)

  await turn($, 't1')
  await $.turn.start({ text: 'go', turnId: 't2' })
  await auto($)
  await auto($, 'precompute')

  expect(own).toEqual(['auto', 'precompute'])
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
  const { begin, own, turn, windows } = engine(on, { tokens: 100_000, window: 200_000 })
  await begin($)

  await turn($, 't1')
  await auto($)

  expect(own).toEqual(['auto'])
  expect(windows).toEqual([])
})

test('a subagent’s compaction goes ahead', async ($, on) => {
  const { begin, own } = engine(on, { ...EXPERIMENT, tokens: 380_000 })
  await begin($)

  await auto($, 'auto', 'a1')

  expect(own).toEqual(['auto a1'])
})

for (const [name, options] of [
  [
    'in a settings file or with --autocompact',
    { autoWindow: 400_000, autoSource: 'settings' },
  ],
  ['in CLAUDE_CODE_AUTO_COMPACT_WINDOW', { variable: '400000' }],
] as const) {
  test(`a compaction window the user set ${name} stands`, async ($, on) => {
    const { begin, turn, windows, records } = engine(on, {
      ...options,
      tokens: 300_000,
      verdict: KEEP,
    })
    await begin($)

    await turn($, 't1')

    expect(windows).toEqual([])
    expect(TURN_ENDS(records)).toEqual([367_000])
  })
}

for (const [name, mode, isInteractive] of [
  ['classifying', 'classify', true],
  ['off', 'off', true],
  ['with nobody at the prompt', 'on', false],
] as const) {
  test(
    `${name}, Claude Code compacts where it would without sparkjoy`,
    { options: { mode } },
    async ($, on) => {
      const { begin, own, windows } = engine(on, { ...EXPERIMENT, tokens: 380_000 })
      await begin($, isInteractive)

      await $.turn.start({ text: 'go', turnId: 't1' })
      await auto($)

      expect(own).toEqual(['auto'])
      expect(windows).toEqual([])
    },
  )
}

test('sparkjoy takes its window away as it is turned off, even where it can’t read the context', async ($, on) => {
  const { begin, clock, breakUsage, variableNow } = engine(on, EXPERIMENT)
  await begin($)
  await clock.settle()
  breakUsage()

  await $.session.end({ reason: 'unload', sessionId: 's1', resume: { id: '' } })

  expect(variableNow()).toBeUndefined()
})

// The session's `$.state` goes with it, while the mark in the environment
// outlasts it.
test('after a /clear the window stays sparkjoy’s', async ($, on) => {
  const { begin, clock, turn, variableNow, records } = engine(on, {
    ...EXPERIMENT,
    tokens: 300_000,
    verdict: KEEP,
  })
  await begin($)
  await clock.settle()

  await $.session.end({ reason: 'clear', sessionId: 's1', resume: { id: '' } })
  await turn($, 't1')

  expect(variableNow()).toBe('1000000')
  expect(TURN_ENDS(records)).toEqual([967_000])
})

// A Claude Code started from a session where sparkjoy is on inherits its
// window with the mark.
for (const [name, mode, isInteractive, expected] of [
  [
    'with nobody at the prompt, as a `claude -p` run, takes it away',
    'on',
    false,
    undefined,
  ],
  ['classifying takes it away', 'classify', true, undefined],
  ['on keeps it', 'on', true, '1000000'],
] as const) {
  test(
    `a window a parent’s sparkjoy set is decided anew: ${name}`,
    { options: { mode } },
    async ($, on) => {
      const { begin, clock, variableNow } = engine(on, {
        ...EXPERIMENT,
        inherited: '1000000',
      })
      await begin($, isInteractive)
      await clock.settle()

      expect(variableNow()).toBe(expected)
    },
  )
}

test('a window the user set where a session starts stands over one a parent’s sparkjoy set', async ($, on) => {
  const { begin, clock, variableNow } = engine(on, {
    autoWindow: 500_000,
    autoSource: 'settings',
    inherited: '1000000',
  })
  await begin($)
  await clock.settle()

  expect(variableNow()).toBeUndefined()
})

for (const command of ['autocompact', 'config']) {
  test(`/${command} runs without sparkjoy’s window, which comes back as it closes where the person set none`, async ($, on) => {
    const { begin, clock, type, variableNow, autocompacts, windows } = engine(
      on,
      EXPERIMENT,
    )
    await begin($)
    await clock.settle()

    await type($, command)

    if (command === 'autocompact') expect(autocompacts).toEqual([undefined])
    expect(windows).toEqual(['1000000', undefined, '1000000'])
    expect(variableNow()).toBe('1000000')
  })
}

for (const command of ['autocompact', 'config']) {
  test(`/${command} opened during a turn leaves the window as it is`, async ($, on) => {
    const { begin, clock, type, windows } = engine(on, EXPERIMENT)
    await begin($)
    await clock.settle()

    await $.turn.start({ text: 'go', turnId: 't1' })
    await type($, command)

    expect(windows).toEqual(['1000000'])
  })
}

test('a window the person sets with /autocompact stands', async ($, on) => {
  const { begin, clock, turn, type, variableNow, records } = engine(on, {
    ...EXPERIMENT,
    tokens: 300_000,
    verdict: KEEP,
    picks: 500_000,
  })
  await begin($)
  await clock.settle()

  await type($, 'autocompact')
  await turn($, 't1')

  expect(variableNow()).toBeUndefined()
  expect(TURN_ENDS(records)).toEqual([467_000])
})

test('a turn start leaves sparkjoy’s window where the context can’t be read', async ($, on) => {
  const { begin, clock, breakUsage, variableNow } = engine(on, EXPERIMENT)
  await begin($)
  await clock.settle()
  breakUsage()

  await $.turn.start({ text: 'go', turnId: 't1' })

  expect(variableNow()).toBe('1000000')
})

for (const [name, rejects] of [
  ['refused', false],
  ['rejected by a hook', true],
] as const) {
  test(`a switch to a larger window ${name} leaves the window and its mark as they were, for sparkjoy to take away`, async ($, on) => {
    const { begin, clock, switchModel, variableNow, markNow } = engine(on, {
      ...EXPERIMENT,
      refusesAbove: 1_000_000,
      rejects,
    })
    await begin($)
    await clock.settle()

    switchModel(2_000_000)
    await $.turn.start({ text: 'go', turnId: 't1' })
    const during = [variableNow(), markNow()]
    await $.session.end({ reason: 'unload', sessionId: 's1', resume: { id: '' } })

    expect(during).toEqual(['1000000', '1000000'])
    expect([variableNow(), markNow()]).toEqual([undefined, undefined])
  })
}

test('where Claude Code refuses the window, sparkjoy leaves Claude Code’s', async ($, on) => {
  const { begin, turn, records } = engine(on, {
    ...EXPERIMENT,
    tokens: 300_000,
    verdict: KEEP,
    refusesAbove: 0,
  })
  await begin($)

  await turn($, 't1')

  expect(TURN_ENDS(records)).toEqual([367_000])
})

// Where the session compacts at the end of its context window, as each
// verdict's record keeps it.
const COMPACTS_AT = (records: (day: string) => Record<string, unknown>[]) =>
  records('1970-01-01')
    .filter(r => r.event === 'verdict')
    .map(r => r.compacts_at)

test('each verdict’s record says where the session compacts at the end of its context window', async ($, on) => {
  const { begin, turn, records } = engine(on, {
    ...EXPERIMENT,
    tokens: 350_000,
    verdict: KEEP,
  })
  await begin($)

  await turn($, 't1')

  expect(COMPACTS_AT(records)).toEqual([967_000])
})

test(
  'classifying, the record states Claude Code’s own threshold',
  { options: { mode: 'classify' } },
  async ($, on) => {
    const { begin, turn, records } = engine(on, {
      ...EXPERIMENT,
      tokens: 350_000,
      verdict: KEEP,
    })
    await begin($)

    await turn($, 't1')

    expect(COMPACTS_AT(records)).toEqual([367_000])
  },
)

test('with Claude Code’s automatic compaction off, the record names no compaction at the end of the window', async ($, on) => {
  const { begin, turn, records } = engine(on, { autoWindow: null, verdict: KEEP })
  await begin($)

  await turn($, 't1')

  expect(COMPACTS_AT(records)).toEqual([undefined])
})

test(
  '/sparkjoy says where Claude Code compacts the session while it only classifies',
  { options: { mode: 'classify' } },
  async ($, on) => {
    const { begin, type } = engine(on, EXPERIMENT)
    await begin($)

    const { text } = await type($, 'sparkjoy')

    expect(text?.split('\n').slice(1, 3)).toEqual([
      "This session holds about 500k tokens and compacts at 367k, the end of Claude Code's 400k auto-compact window.",
      'sparkjoy has run no checks in this session yet.',
    ])
  },
)

// The line sparkjoy adds after one reporting a bug.
const BUG = 'That looks like a bug: /sparkjoy bug drafts a report of it.'

test('a question at a turn’s end that missed the prompt cache says so and points to the report, not to a bug', async ($, on) => {
  const { begin, compactions, logs, turn } = engine(on, { forkUsage: MISS })
  await begin($)

  await turn($, 't1')

  expect(compactions).toEqual([''])
  expect(logs).toEqual([
    'Compacting at 500k tokens, after missing the prompt cache (read 30k of 502k; /sparkjoy report lists the misses) · the PR merged · value of context 0.10 < 0.64 threshold',
  ])
})

test('an unreadable verdict from a question that missed the prompt cache calls it a bug once', async ($, on) => {
  const { begin, logs, turn } = engine(on, { forkUsage: MISS, verdict: 'compact it' })
  await begin($)

  await turn($, 't1')

  expect(logs).toEqual([
    'Unreadable verdict at 500k tokens, after missing the prompt cache (read 30k of 502k; /sparkjoy report lists the misses) · compact it',
    BUG,
  ])
})

test('an unreadable verdict says so and calls it a bug', async ($, on) => {
  const { begin, compactions, logs, turn } = engine(on, { verdict: 'compact it' })
  await begin($)

  await turn($, 't1')

  expect(compactions).toEqual([])
  expect(logs).toEqual(['Unreadable verdict at 500k tokens · compact it', BUG])
})

test('an unreadable verdict caps a long raw reply without splitting an emoji, in both its line and log record', async ($, on) => {
  const head = `${'x'.repeat(399)}🎉`
  const { begin, logs, records, turn } = engine(on, {
    verdict: `${head}SECRET_TAIL`,
  })
  await begin($)

  await turn($, 't1')

  expect(logs).toEqual([`Unreadable verdict at 500k tokens · ${head}…`, BUG])
  expect(records('1970-01-01').find(r => r.event === 'verdict')?.reason).toBe(
    `${head}…`,
  )
})

test('a valid verdict caps a long reason in both its line and log record', async ($, on) => {
  const head = 'x'.repeat(400)
  const { begin, logs, records, turn } = engine(on, {
    verdict: JSON.stringify({
      beta: 0.9,
      compact: false,
      reason: `${head}SECRET_TAIL`,
    }),
  })
  await begin($)

  await turn($, 't1')

  expect(logs).toEqual([
    `Kept at 500k tokens · ${head}… · value of context 0.90 > 0.64 threshold`,
  ])
  expect(records('1970-01-01').find(r => r.event === 'verdict')?.reason).toBe(
    `${head}…`,
  )
})

test('an idle question that missed the prompt cache says so in its verdict’s line and points to the report', async ($, on) => {
  const { begin, clock, logs, turn } = engine(on, {
    tokens: 200_000,
    forkUsage: { ...MISS, cache_creation_input_tokens: 170_000 },
  })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE)
  await clock.settle()

  expect(logs).toEqual([
    'Compacting at 200k tokens, idle 55 minutes, after missing the prompt cache (read 30k of 202k; /sparkjoy report lists the misses) · the PR merged · value of context 0.10 < 0.62 threshold',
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
  expect(logs[0]).toBe(
    'Compacting at 500k tokens · the PR merged · value of context 0.10 < 0.64 threshold',
  )
  expect(logs[1]).toStartWith("Didn't compact at 500k tokens · ")
  // The log's end of the compaction carries the same error.
  const refused = logs[1] ?? ''
  const end = records('1970-01-01').find(r => r.phase === 'end')
  expect(end?.error).toEndWith(refused.slice(refused.indexOf(' · ') + 3))

  await clock.advance(IDLE)
  await clock.settle()
  expect(compactions).toEqual([''])
})

test('a fork the API refused says which error, and the log keeps its kind and status', async ($, on) => {
  const { begin, logs, records, turn } = engine(on, {
    forkResult: {
      isAnswered: false,
      reason: 'api-error',
      status: 529,
      error: 'overloaded',
      usage: USAGE,
    },
  })
  await begin($)

  await turn($, 't1')

  expect(logs).toEqual(['No verdict at 500k tokens · API error: overloaded, HTTP 529'])
  expect(records('1970-01-01').find(r => r.event === 'verdict')).toEqual(
    expect.objectContaining({ api_status: 529, api_error: 'overloaded' }),
  )
})

test('a compaction by another plugin while the judge runs drops its verdict', async ($, on) => {
  const { begin, clock, compactions, logs } = engine(on, { forkMs: 1_000 })
  await begin($)

  await $.turn.start({ text: 'go', turnId: 't1' })
  await $.turn.complete({
    answer: 'Merged #12. ✅',
    durationMs: 1,
    isAborted: false,
    turnId: 't1',
    reason: 'answer',
    usage: HOUR,
  })
  await clock.advance(QUIET_MS + 500)
  // Another plugin compacts between turns, raising no turn start.
  await $.session.compact({ trigger: 'plugin', messages: [said('m0')] } as never)
  await clock.advance(1_000)
  await clock.settle()

  expect(compactions).toEqual([''])
  expect(logs).toEqual([
    'Dropped the verdict at 500k tokens · the conversation moved on · value of context 0.10 < 0.64 threshold',
  ])
})

test('the first session on a machine says what sparkjoy does, once', async ($, on) => {
  const { begin, clock, logs } = engine(on, { stored: { welcomed: undefined } })

  await begin($)
  await clock.settle()
  await begin($)
  await clock.settle()

  expect(logs).toEqual([
    'sparkjoy is on. It asks the model whether to compact at turn ends from 259k and in idle sessions from 164k, the sizes where compacting can first be worthwhile, and compacts when the model says to. /sparkjoy shows where a session stands.',
  ])
})

// Claude Code before 2.1.326 doesn't say how long a turn's cache lasts, so
// sparkjoy can't time an idle check there.
for (const [version, where] of [
  [
    '2.1.326',
    'at turn ends from 259k and in idle sessions from 164k, the sizes where compacting can first be worthwhile',
  ],
  ['2.1.325', 'at turn ends from 259k, where compacting can first be worthwhile'],
] as const) {
  test(`on Claude Code ${version} the first session and /sparkjoy say where sparkjoy checks`, async ($, on) => {
    const { begin, clock, logs, type } = engine(on, {
      stored: { welcomed: undefined },
      version,
    })

    await begin($)
    await clock.settle()
    const { text } = await type($, 'sparkjoy')

    expect(logs).toEqual([
      `sparkjoy is on. It asks the model whether to compact ${where}, and compacts when the model says to. /sparkjoy shows where a session stands.`,
    ])
    expect(text).toContain(where)
    expect(text!.includes('idle')).toBe(version === '2.1.326')
  })
}

test('the first session on a machine, on a 200k window, says sparkjoy is inactive there', async ($, on) => {
  const { begin, clock, logs } = engine(on, {
    stored: { welcomed: undefined },
    tokens: 20_000,
    window: 200_000,
  })

  await begin($)
  await clock.settle()

  expect(logs).toEqual([
    "sparkjoy is installed, but inactive here: it needs a 1M context window, and this session's is 200k. /sparkjoy shows where a session stands.",
  ])
})

test('an announcement older than any restart takes is dropped, not finished', async ($, on) => {
  // As a person leaves it by closing a session during its compaction.
  const { begin, clock, compactions, logs } = engine(on, {
    stored: { 'compacting:s1': { ...ANNOUNCED['compacting:s1'], t: -11 * 60_000 } },
  })

  await begin($)
  await clock.settle()

  expect(compactions).toEqual([])
  expect(logs).toEqual([])
})

test('a compaction whose process ended first is finished when the next process starts', async ($, on) => {
  // What a process left that ended mid-compaction, as one does when Claude
  // Code's background daemon restarts it after an update.
  const { begin, clock, compactions, forks, logs, records } = engine(on, {
    stored: ANNOUNCED,
  })

  await begin($)
  await clock.settle()

  expect(forks).toEqual([])
  expect(compactions).toEqual([''])
  expect(logs).toEqual([
    'Finishing the compaction at 489k tokens · Claude Code restarted before it landed',
  ])
  // The log has the context the announcement held when it was made.
  expect(records('1970-01-01').filter(r => r.event === 'compaction')).toEqual([
    expect.objectContaining({
      event: 'compaction',
      phase: 'start',
      tokens: 489_000,
      resumed: true,
    }),
    expect.objectContaining({ event: 'compaction', phase: 'end' }),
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
  expect(logs[1]).toStartWith("Didn't compact at 489k tokens · ")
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

test(
  'a session left idle is asked again before its prompt cache lapses',
  NO_SAMPLES,
  async ($, on) => {
    const { begin, clock, compactions, forks, logs, turn } = engine(on, {
      tokens: 200_000,
    })
    await begin($)

    await turn($, 't1')
    await clock.advance(IDLE - QUIET_MS - 1)
    expect(forks).toEqual([])

    await clock.advance(1)
    await clock.settle()
    expect(forks.length).toBe(1)
    expect(forks[0]).toContain(
      'the next request writes all but 33k of the context to the cache again, against about 105k after a compaction',
    )
    expect(forks[0]).toContain('compact when `β < 0.62`')
    expect(compactions).toEqual([''])
    expect(logs).toEqual([
      'Compacting at 200k tokens, idle 55 minutes · the PR merged · value of context 0.10 < 0.62 threshold',
    ])
  },
)

test(
  'an idle question whose threshold fell to 0 during its wait asks nothing',
  NO_SAMPLES,
  async ($, on) => {
    const { begin, clock, forks, logs, records, save, turn } = engine(on, {
      tokens: 200_000,
    })
    await begin($)

    await turn($, 't1')
    // A report saves figures that start the idle question from 214k.
    save(JSON.stringify({ LAPSED: 0.1, ENDED: 0 }))
    await clock.advance(IDLE)
    await clock.settle()

    expect(forks).toEqual([])
    expect(logs).toEqual([])
    expect(records('1970-01-01').find(r => r.event === 'idle')).toEqual(
      expect.objectContaining({ tokens: 200_000, skipped: 'threshold 0' }),
    )
  },
)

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
  expect(logs).toEqual(['Kept at 200k tokens, idle 55 minutes · mid-debug'])
})

test('a session kept at its turn’s end is asked again once it sits idle', async ($, on) => {
  const { begin, clock, compactions, logs, turn } = engine(on, { verdict: KEEP })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE)
  await clock.settle()

  expect(compactions).toEqual([''])
  expect(logs).toEqual([
    'Kept at 500k tokens · mid-debug',
    'Compacting at 500k tokens, idle 55 minutes · the PR merged · value of context 0.10 < 0.91 threshold',
  ])
})

test('a compaction while the idle question runs drops its verdict', async ($, on) => {
  const { begin, clock, compactions, logs, turn, resize } = engine(on, {
    tokens: 200_000,
    forkMs: 1_000,
  })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE - QUIET_MS + 500)
  resize(undefined)
  await clock.advance(500)
  await clock.settle()

  expect(compactions).toEqual([])
  expect(logs).toEqual([
    'Dropped the verdict at 200k tokens, idle 55 minutes · the conversation moved on · value of context 0.10 < 0.62 threshold',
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
  await clock.advance(IDLE - QUIET_MS - 1)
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
  await clock.advance(IDLE - QUIET_MS - 1)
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

test('an idle session below 164k is left as it is', async ($, on) => {
  const { begin, clock, compactions, turn, resize } = engine(on, { tokens: 164_000 })
  await begin($)

  await turn($, 't1')
  await clock.advance(IDLE)
  await clock.settle()
  expect(compactions).toEqual([])

  resize(165_000)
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

test(
  'an idle session on a five-minute cache is asked after 4 minutes',
  NO_SAMPLES,
  async ($, on) => {
    const { begin, clock, forks, logs, turn } = engine(on, {
      tokens: 200_000,
      usage: FIVE_MINUTES,
      idleVerdict: KEEP,
    })
    await begin($)

    await turn($, 't1')
    await clock.advance(IDLE_5M - QUIET_MS - 1)
    expect(forks).toEqual([])

    await clock.advance(1)
    await clock.settle()
    expect(forks.length).toBe(1)
    expect(forks[0]).toContain('Your turn ended 4 minutes ago')
    expect(forks[0]).toContain(
      'Answering this reads the context from the cache, which refreshes it,',
    )

    // Kept, the context stays as it was, and nothing asks again at 55 minutes.
    await clock.advance(IDLE)
    await clock.settle()
    expect(forks.length).toBe(1)
    expect(logs).toEqual(['Kept at 200k tokens, idle 4 minutes · mid-debug'])
  },
)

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
  test(
    `an idle session whose turn ${name} is left as it is, and /sparkjoy says so`,
    NO_SAMPLES,
    async ($, on) => {
      const { begin, clock, forks, turn, type } = engine(on, { tokens: 200_000, usage })
      await begin($)

      await turn($, 't1')
      await clock.advance(IDLE)
      await clock.settle()

      expect(forks).toEqual([])
      const { text } = await type($, 'sparkjoy')
      expect(text).toContain('at turn ends from 259k')
      expect(text).not.toContain('idle')
    },
  )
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
      'Would compact at 500k tokens · the PR merged · value of context 0.10 < 0.64 threshold',
      'Would compact at 500k tokens, idle 55 minutes · the PR merged · value of context 0.10 < 0.91 threshold',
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

    expect(logs).toEqual(['Kept at 500k tokens · mid-debug'])
  },
)

test('/sparkjoy off sets the mode off', async ($, on) => {
  const { begin, sets, type } = engine(on)
  await begin($)

  const { text } = await type($, 'sparkjoy', 'off')

  expect(sets).toEqual([{ key: 'sparkjoy.mode', value: 'off' }])
  expect(text).toBe('Off. It runs no checks and compacts nothing until /sparkjoy on.')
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

// Where `/sparkjoy` says sparkjoy asks from with the author's figures.
const STARTS =
  'at turn ends from 259k and in idle sessions from 164k, the sizes where compacting can first be worthwhile'

test('/sparkjoy says where each question starts and why', async ($, on) => {
  const { begin, type, save } = engine(on, {
    saved: JSON.stringify({ LAPSED: 1, ENDED: 0 }),
  })
  await begin($)

  const { text } = await type($, 'sparkjoy')
  save(undefined)
  const authors = await type($, 'sparkjoy')

  expect(text).toBe(
    'On. It checks whether to compact at turn ends from 259k and in idle sessions from 145k, the sizes where compacting can first be worthwhile.\n' +
      'This session holds about 500k tokens and compacts at 967k, the end of its context window.\n' +
      'sparkjoy has run no checks in this session yet.\n' +
      'Next, sparkjoy runs its turn-end check at the next turn end, and its idle check from 145k, once the session sits idle after a turn.\n' +
      'Its checks carry no instructions of yours.\n' +
      'Its cost model takes figures /sparkjoy report fitted to your sessions just now: you return to 100% of idle sessions after their cache expires, and never to 0%.\n' +
      '/sparkjoy on lets the model decide when to compact, /sparkjoy classify only shows verdicts, and /sparkjoy off runs no checks. /config sets the bias toward compacting, the samples per 1M tokens and the instructions.',
  )
  expect(authors.text).toContain(`${STARTS}.`)
})

for (const [bias, share] of [
  [2, '50%'],
  [1, '71%'],
  [-2, '200%'],
] as const) {
  test(
    `/sparkjoy states a bias of ${bias} as the share of its cost a compaction counts at`,
    { options: { compact_bias: bias } },
    async ($, on) => {
      const { begin, type } = engine(on)
      await begin($)

      const { text } = await type($, 'sparkjoy')

      expect(text?.split('\n')[1]).toBe(
        `With your bias toward compacting at ${bias}, its checks count a compaction at ${share} of its cost.`,
      )
    },
  )
}

for (const [mode, perMillion, line] of [
  [
    'on',
    10,
    'Samples per 1M tokens is set to 10. It checks about 10 times for each 1M tokens the context grows, inside a turn and at turn ends below 259k, and logs each verdict without acting on it.',
  ],
  [
    'on',
    2,
    'Samples per 1M tokens is set to 2. It checks about 2 times for each 1M tokens the context grows, inside a turn and at turn ends below 259k, and logs each verdict without acting on it.',
  ],
  [
    'off',
    10,
    'Samples per 1M tokens is set to 10. When on, it checks about 10 times for each 1M tokens the context grows, inside a turn and at turn ends below 259k, and logs each verdict without acting on it.',
  ],
  ['on', 0, 'Samples per 1M tokens is set to 0, so it samples nothing.'],
] as const) {
  test(
    `/sparkjoy ${mode} states samples per 1M tokens of ${perMillion} after the instructions`,
    { options: { mode, samples_per_million: perMillion } },
    async ($, on) => {
      const { begin, type } = engine(on)
      await begin($)

      const { text } = await type($, 'sparkjoy')

      const lines = text?.split('\n') ?? []
      const at = lines.indexOf('Its checks carry no instructions of yours.')
      expect(lines[at + 1]).toBe(line)
    },
  )
}

test('/sparkjoy says when the session’s window leaves it nothing to ask', async ($, on) => {
  const { begin, type } = engine(on, { tokens: 180_000, window: 200_000 })
  await begin($)

  const { text } = await type($, 'sparkjoy')

  expect(text?.split('\n')[0]).toBe(
    "On, but inactive here: sparkjoy needs a 1M context window, and this session's is 200k. Where active, it checks whether to compact at turn ends from 259k and in idle sessions from 164k, the sizes where compacting can first be worthwhile.",
  )
  expect(text?.split('\n')[1]).toBe('Its checks carry no instructions of yours.')
  const ui = await row($, 'terminal', text!)
  expect((await ui.findAll({ type: 'Text' })).map(found => found.text)).toContain(
    "sparkjoy inactive · needs a 1M context window, and this session's is 200k",
  )
  await ui.unmount()
})

test('/sparkjoy says when the session compacts below every size sparkjoy checks from', async ($, on) => {
  const { begin, type } = engine(on, {
    tokens: 100_000,
    autoWindow: 150_000,
    autoSource: 'settings',
  })
  await begin($)

  const { text } = await type($, 'sparkjoy')

  expect(text).toStartWith(
    "On, but inactive here: sparkjoy has no check due before this session compacts at 117k, the end of Claude Code's 150k auto-compact window.\n",
  )
})

test(
  '/sparkjoy’s row shows the settings the user changed',
  { options: { compact_bias: 2, instructions: INSTRUCTIONS } },
  async ($, on) => {
    const { begin, type } = engine(on)
    await begin($)

    const { text } = await type($, 'sparkjoy')

    const ui = await row($, 'terminal', text!)
    expect(await ui.find({ type: 'Text', text: /^Your settings/ })).toMatchObject({
      text: 'Your settings: bias toward compacting 2 · instructions “Keep the context while a pull request awaits review, and…”',
    })
    await ui.unmount()
  },
)

test(
  '/sparkjoy says sparkjoy is classifying',
  { options: { mode: 'classify' } },
  async ($, on) => {
    const { begin, type } = engine(on)
    await begin($)

    const { text } = await type($, 'sparkjoy')

    expect(text?.split('\n')[0]).toBe(
      `Classifying. It checks whether to compact ${STARTS}, and shows each verdict without compacting.`,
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
      `Off, so it runs no checks and compacts nothing. When on, it checks ${STARTS}.\n` +
        'This session holds about 500k tokens and compacts at 967k, the end of its context window.\n' +
        'sparkjoy has run no checks in this session yet.\n' +
        'Its checks carry your instructions: "Keep the context while a pull request awaits review, and…"\n' +
        `${DEFAULT_FIGURES}\n` +
        '/sparkjoy on lets the model decide when to compact, /sparkjoy classify only shows verdicts, and /sparkjoy off runs no checks. /config sets the bias toward compacting, the samples per 1M tokens and the instructions.',
    )
  },
)

test('/sparkjoy report runs the report skill with what the user typed', async ($, on) => {
  const { begin, clock, commands, type } = engine(on)
  await begin($)

  const { text } = await type($, 'sparkjoy', 'report since Monday')
  await clock.settle()

  expect(text).toBe('Asking the model to run the report.')
  expect(commands).toEqual(['sparkjoy:report since Monday'])
})

test(
  '/sparkjoy bug runs the bug skill with what the user typed and the settings, instructions whole',
  { options: { instructions: INSTRUCTIONS } },
  async ($, on) => {
    const { begin, clock, commands, type } = engine(on)
    await begin($)

    const { text } = await type($, 'sparkjoy', 'bug it compacted mid-debug')
    await clock.settle()

    expect(text).toBe('Asking the model to draft a bug report.')
    expect(commands).toEqual([
      'sparkjoy:bug it compacted mid-debug\n\n' +
        "/sparkjoy states sparkjoy's settings as:\n" +
        `> On. It checks whether to compact ${STARTS}.\n` +
        '> This session holds about 500k tokens and compacts at 967k, the end of its context window.\n' +
        '> sparkjoy has run no checks in this session yet.\n' +
        '> Next, sparkjoy runs its turn-end check at the next turn end, and its idle check from 164k, once the session sits idle after a turn.\n' +
        `> Its checks carry your instructions: "${INSTRUCTIONS}"\n` +
        `> ${DEFAULT_FIGURES}`,
    ])
  },
)

test('/sparkjoy:bug typed with no words gets the settings and nothing else', async ($, on) => {
  const { begin, commands, type } = engine(on)
  await begin($)

  await type($, 'sparkjoy:bug')

  // The settings block alone: one of it, and no words of the user's before it.
  expect(commands).toHaveLength(1)
  expect(
    commands[0]!.startsWith("sparkjoy:bug /sparkjoy states sparkjoy's settings as:\n"),
  ).toBe(true)
  expect(commands[0]!.split('/sparkjoy states').length).toBe(2)
})

// What /sparkjoy says of the cost model's figures where the report has fitted
// none.
const DEFAULT_FIGURES =
  "Its cost model takes sparkjoy's default figures, which /sparkjoy report fits to your sessions."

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

// The sizes a row lists, each with what comes at it, the session's after its
// arrow.
const sizesOf = (drawn: string[]) =>
  drawn.flatMap((text, i) =>
    /^(from )?\d+k$/.test(text)
      ? [`${drawn[i - 1] === '→' ? '→ ' : ''}${text}: ${drawn[i + 1]}`]
      : [],
  )

test('/sparkjoy says what sparkjoy last decided and when it asks the idle session, and draws it', async ($, on) => {
  const { begin, clock, turn, type } = engine(on, { verdict: KEEP_BETA })
  await begin($)
  await turn($, 't1')
  await clock.advance(5 * 60_000)

  const { text } = await type($, 'sparkjoy')

  expect(text?.split('\n').slice(1, 4)).toEqual([
    'This session holds about 500k tokens and compacts at 967k, the end of its context window.',
    `sparkjoy's latest verdict, 5 min ago: "Kept at 500k tokens · mid-debug · value of context 0.90 > 0.64 threshold"`,
    'Next, sparkjoy runs its turn-end check at the next turn end, and its idle check in 50 min if the session stays idle.',
  ])
  for (const surface of ['terminal', 'desktop'] as const) {
    const ui = await row($, surface, text!)
    const drawn = (await ui.findAll({ type: 'Text' })).map(found => found.text)
    expect(drawn).toContain('sparkjoy on · checks whether to compact')
    // The session stands among the sizes sparkjoy does more from.
    expect(sizesOf(drawn)).toEqual([
      'from 164k: if the session stays idle another 50 min',
      'from 259k: whenever a turn ends',
      '→ 500k: this session now',
      '967k: compacts anyway, at the end of its 1M context window',
    ])
    expect(drawn).toContain('Latest check · Kept at 500k tokens · 5 min ago')
    expect(drawn).toContain('mid-debug')
    expect(drawn).toContain(
      'Run /sparkjoy report to fit these checks to your own sessions.',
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
    `sparkjoy's latest verdict, just now: "Compacted at 500k tokens · the PR merged · value of context 0.10 < 0.64 threshold". The cost model puts that compaction at $1.05, counting the cache write of the context after it.`,
    'Next, sparkjoy runs its idle check from 164k (164k away), and its turn-end check from 259k (259k away).',
  ])
  const ui = await row($, 'terminal', text!)
  const drawn = (await ui.findAll({ type: 'Text' })).map(found => found.text)
  expect(drawn).toContain(
    'Latest check · Compacted at 500k tokens · just now · cost about $1.05',
  )
  expect(drawn).toContain('the PR merged')
  await ui.unmount()
})

test('/sparkjoy states what the report measured and when, leaving out what it couldn’t', async ($, on) => {
  const { begin, clock, save, type } = engine(on)
  await begin($)
  // Fitted to sessions with no request the report could measure the
  // context's growth at.
  save(
    JSON.stringify({
      K: 120_000,
      P: 20_000,
      SUMMARY: 8_000,
      OUT: 500,
      IN: 3,
      READ: 1.24,
      INPUT: 20,
      WRITE: 25,
      OUTPUT: 100,
      PRICE: 0.2e-6,
    }),
  )
  await clock.advance(2 * 60 * 60_000)

  const { text } = await type($, 'sparkjoy')

  expect(text?.split('\n').at(-2)).toBe(
    'Its cost model takes figures /sparkjoy report fitted to your sessions 2 h ago: compactions output 8k; compactions leave 120k, 20k of it system prompt and tools; requests output 500 and read 3 uncached; cache expiries add 24% to the context’s cost.',
  )
  // The row leaves them to the text, and no longer calls its sizes defaults.
  const ui = await row($, 'terminal', text!)
  expect(await ui.find({ type: 'Text', text: /compactions|report/ })).toBeUndefined()
  await ui.unmount()
})

test('/sparkjoy promises no question that comes only past where the session compacts', async ($, on) => {
  const { begin, type } = engine(on, {
    tokens: 200_000,
    autoWindow: 280_000,
    autoSource: 'settings',
  })
  await begin($)

  const { text } = await type($, 'sparkjoy')

  expect(text?.split('\n').slice(0, 4)).toEqual([
    'On. It checks whether to compact only in idle sessions, from 164k, where compacting can first be worthwhile.',
    "This session holds about 200k tokens and compacts at 247k, the end of Claude Code's 280k auto-compact window.",
    'sparkjoy has run no checks in this session yet.',
    'Next, sparkjoy runs its idle check from 164k, once the session sits idle after a turn.',
  ])
  const ui = await row($, 'terminal', text!)
  const drawn = (await ui.findAll({ type: 'Text' })).map(found => found.text)
  expect(sizesOf(drawn)).toEqual([
    'from 164k: if the session sits idle',
    '→ 200k: this session now',
    "247k: compacts anyway, at the end of Claude Code's 280k auto-compact window",
  ])
  await ui.unmount()
})

test('/sparkjoy says a compaction the engine refused, as its line did', async ($, on) => {
  const { begin, logs, turn, type } = engine(on, { compactFailures: 1 })
  await begin($)
  await turn($, 't1')

  const { text } = await type($, 'sparkjoy')

  // The reason its line in the transcript gave, without the error's class.
  const reason = logs[1]!.slice(logs[1]!.indexOf(' · ') + 3)
  expect(reason).not.toMatch(/^\w*Error: /)
  expect(text?.split('\n')[2]).toBe(
    `sparkjoy's latest verdict, just now: "Didn't compact at 500k tokens · ${reason} · value of context 0.10 < 0.64 threshold"`,
  )
})

test('/sparkjoy says how sparkjoy stands where no data folder can be found', async ($, on) => {
  const { begin, type } = engine(on, { hasData: false })
  await begin($)

  const { text } = await type($, 'sparkjoy')

  expect(text?.split('\n')[2]).toBe('sparkjoy has run no checks in this session yet.')
})

test('dataDirOf matches Claude Code’s plugin data folder for marketplace and folder loads', () => {
  expect(
    dataDirOf('/home/u/.claude/cowork_plugins/cache/sparkjoy/sparkjoy/55178b59fec8', {
      home: '/home/u',
    }),
  ).toBe('/home/u/.claude/cowork_plugins/data/sparkjoy-sparkjoy')
  expect(
    dataDirOf('/shared/seed/cache/my.org/sparkjoy/1.2.0/', {
      configDir: '/work/claude/',
      seedDir: '/other:/shared/seed/',
    }),
  ).toBe('/work/claude/plugins/data/sparkjoy-my-org')
  expect(
    dataDirOf('C:\\Users\\u\\.claude\\plugins\\cache\\mine\\sparkjoy\\55178b59fec8', {
      home: '/c/msys',
      userProfile: 'C:\\Users\\u',
    }),
  ).toBe('C:\\Users\\u\\.claude\\plugins/data/sparkjoy-mine')
  expect(
    dataDirOf('C:\\Users\\u\\workspace\\sparkjoy', {
      home: '/c/msys',
      userProfile: 'C:\\Users\\u',
    }),
  ).toBe('C:\\Users\\u/.claude/plugins/data/sparkjoy-inline')
  expect(dataDirOf('/home/u/workspace/sparkjoy', { home: '/home/u' })).toBe(
    '/home/u/.claude/plugins/data/sparkjoy-inline',
  )
  expect(
    dataDirOf('/home/u/workspace/sparkjoy', {
      cacheDir: '~/plugins/',
      configDir: '/work/claude',
      home: '/home/u',
    }),
  ).toBe('/home/u/plugins/data/sparkjoy-inline')
  expect(dataDirOf('/home/u/workspace/sparkjoy', {})).toBeNull()
})

test('dataDirOf matches Claude Code’s plugin data folder for synced installs', () => {
  expect(
    dataDirOf('/home/u/.claude/plugins/synced/bucket-1/sparkjoy', {
      home: '/home/u',
    }),
  ).toBe('/home/u/.claude/plugins/data/sparkjoy-synced')
  expect(
    dataDirOf('c:\\Users\\u\\.claude\\plugins\\synced\\bucket-1\\sparkjoy', {
      home: '/c/msys',
      userProfile: 'C:\\Users\\u',
    }),
  ).toBe('C:\\Users\\u/.claude/plugins/data/sparkjoy-synced')
  expect(
    dataDirOf('/home/u/.claude-work/plugins/synced/bucket-1/sparkjoy', {
      configDir: '~/.claude-work/',
      home: '/home/u',
    }),
  ).toBe('/home/u/.claude-work/plugins/data/sparkjoy-synced')
  expect(
    dataDirOf('/home/u/.claude/plugins/synced/bucket-1/sparkjoy', {
      cacheDir: '~/plugins/',
      home: '/home/u',
    }),
  ).toBe('/home/u/plugins/data/sparkjoy-synced')
  expect(dataDirOf('/home/u/synced/sparkjoy', { home: '/home/u' })).toBe(
    '/home/u/.claude/plugins/data/sparkjoy-inline',
  )
  expect(
    dataDirOf('/home/u/.claude/plugins/synced-other/sparkjoy', { home: '/home/u' }),
  ).toBe('/home/u/.claude/plugins/data/sparkjoy-inline')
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

test('each record goes to the file for its session and hour, in UTC', async ($, on) => {
  const { begin, clock, files } = engine(on)
  await begin($)
  await clock.settle()

  expect(Object.keys(files).filter(path => path.includes('/log/'))).toEqual([
    `${DATA}/log/s1/1970-01-01T00.jsonl`,
  ])
})

test('/sparkjoy says sparkjoy is inactive where nobody is at a prompt', async ($, on) => {
  const { begin, type } = engine(on)
  await begin($, false)

  const { text } = await type($, 'sparkjoy')

  expect(text?.split('\n')[0]).toStartWith(
    'On, but inactive here: sparkjoy runs only in a terminal, the desktop app or T3 Code. Where active,',
  )
})

test('a turn that starts within the quiet spell after a turn end costs no check', async ($, on) => {
  const { begin, clock, forks, records } = engine(on)
  await begin($)

  await $.turn.start({ text: 'go', turnId: 't1' })
  await $.turn.complete({
    answer: 'Waiting on CI.',
    durationMs: 1,
    isAborted: false,
    turnId: 't1',
    reason: 'answer',
    usage: HOUR,
  })
  // A background task's notification starts the next turn a second later.
  await clock.advance(1_000)
  await $.turn.start({ text: 'CI passed', turnId: 't2' })
  await clock.advance(QUIET_MS)
  await clock.settle()

  expect(forks).toEqual([])
  expect(records('1970-01-01').find(r => r.turn_id === 't1')).toEqual(
    expect.objectContaining({ skipped: 'moved on' }),
  )
})
