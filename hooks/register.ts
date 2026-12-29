// Compacts the conversation where the work ahead stops needing most of it,
// rather than only where the context fills.
//
// After each main-loop turn that answered with the context where the cost
// model's threshold on β is above 0, where compacting can first be
// worthwhile (`turnEnd`), so from 259k with sparkjoy's own figures, the
// session's own model judges, over its prompt-cached
// transcript (`$.model.fork`), whether to compact, weighing what a compaction
// costs against the parts of the transcript the work ahead no longer needs, and
// the mod compacts if it says to. A session left idle where compacting one can
// first be worthwhile or past it (`idleStart`), so from 164k with sparkjoy's
// own figures, is asked again just before its prompt cache lapses, whether the
// cache lives an hour or five minutes, told that keeping the context costs a
// cache write of all but its system prompt and tools if the user returns after
// the cache lapses again. Each decision shows in the transcript as a
// dim line the model never reads, so a session that stays large says why.
//
// Inside a turn the engine refuses a compaction, so the mod only samples there:
// a request the turn goes on from, at any context size, including below where a
// turn end is asked, is asked the turn-end question worded for the middle of a
// turn, with a chance that grows with the tokens the context gained since the
// request before, at the user's `samples_per_million` (`sampleChance` in
// hooks/decision.ts). The fork goes out before the turn's next request, so it
// repeats the sampled one and reads it from the cache, and the turn doesn't
// wait for its answer, which goes to the log alone. The mod acts on none. It
// samples a turn end below where one is asked by the same rule, with a chance
// that grows with the tokens the turn added, asking the turn end's own
// question.
//
// While on, the mod sets Claude Code's auto-compact window to the model's whole
// window where an account or experiment shrank it, as 2.1.334's 400k window for
// 1M models does (`setWindow`), so a 1M session compacts at the end of its
// context window, 967k, rather than at 367k. It sets the window in the
// environment of Claude Code's process, which no file holds, so it lasts as
// long as the process and applies as `/autocompact 1M` would: to subagents,
// whose compactions the mod can't judge, and to the context percentage in
// /context and a status line. A window the user set stands. A context the
// judge keeps, or one that fills within a turn, still compacts at the end of
// the context window. The mod also holds off Claude Code's idle compaction in
// an idle session it asks about itself, through a `session.compact` hook.
// `/sparkjoy` states where the session compacts at the end of its context
// window, and each record in the log carries it.
//
// The judge is the session's model over the whole transcript rather than a
// small model over the last reply: which parts the work ahead still needs
// depends on the work, and the fork reads it from cache. The question asks the
// judge for β, how much the work ahead gains from a larger context, and states
// the β below which the cost model compacts at the context it holds. Its figures
// are the user's own once `/sparkjoy report` has fitted them. The mod runs
// only where a person is at the prompt, in a terminal, the desktop app or T3
// Code: a `-p` run or another SDK host keeps the engine's own compaction, so
// sparkjoy never adds a judge's request to a script's cost or changes its
// conversation.
//
// The user's settings (`userConfig` in the plugin manifest) set the
// mod's mode, its bias toward compacting, and instructions of their own
// for the question. In the mode `classify` the mod asks as it does when on and
// shows each verdict, but compacts nothing, so a user can watch what it would
// do before letting it act. `/sparkjoy` shows the settings with the session's
// context and latest verdict (hooks/status.tsx), sets the mode, runs the
// report, and drafts a bug report, which the line after any bug the mod logs
// suggests.
//
// A compaction the mod announces still happens if the process ends before it
// finishes. Claude Code's background daemon restarts a session's process when
// the session looks idle and runs an older version than the daemon, as every
// background session does after an update. A busy session first looks idle at
// the end of a turn, which is when the mod compacts. So the mod keeps the
// announcement in `$.store` until the compaction settles, and the next process
// finishes it if the conversation hasn't moved on.

import type {
  CommandRunResult,
  EngineInterface,
  ModelForkResult,
  ModelUsage,
  Register,
  SessionCompactInput,
  SessionMessage,
  TurnCompleteInput,
  TurnStepInput,
} from 'claude-code'
import type { Last, Status } from '../types'
import {
  type Ask,
  askedAt,
  classifyVerdict,
  compactionCost,
  type Figures,
  firstAsked,
  IDLE_MS,
  idleDue,
  idleStart,
  LATE_MS,
  missing as missingCache,
  MODES,
  QUIET_MS,
  question,
  resolveFigures,
  sampleChance,
  type Settings,
  settingsOf,
  startsClause,
  thousands,
  turnEnd,
  verdictLine,
  WINDOW,
} from './decision'
import { drawStatus, how, inactive, OPTIONS, statusText, WORDS } from './status'
import {
  cachedPluginOf,
  type Installation,
  installationOf,
  isOwnRepository,
  type MarketplaceEntry,
  REPOSITORY,
} from './update'

// Set while this process compacts. `$.state` outlives a reload of the mod but
// not the process, so a reload that finds a compaction announced leaves it to
// the copy already making it.
const COMPACTING = { plugin: 'sparkjoy', key: 'compacting' } as const

// The latest of `/sparkjoy`'s answers, each with the status it reports, which
// its row draws (`drawStatus`). A row whose answer isn't among them, as after
// Claude Code restarts, shows the answer's text.
const STATUSES = { plugin: 'sparkjoy', key: 'statuses' } as const

// Where sparkjoy asks an idle session from and the figures the question's
// threshold takes live in `AUTHOR` (hooks/decision.ts), which says where each
// comes from. `/sparkjoy report` fits the same figures to the user's own
// sessions and saves them (`FIGURES`), and sparkjoy uses those instead
// (`fitted`), falling back figure by figure. Each key is the name
// model/report.py saves its figure under: a figure whose meaning changes takes
// a new name, so a file an older report saved falls back for it.
const FIGURES = 'figures.json'

// sparkjoy's log, beside FIGURES: a JSON line for each event the mod sees and
// each decision it makes in a session a person is at, whether or not it acts,
// in a file a session and an hour, `<LOG>/<session>/<YYYY-MM-DDTHH>.jsonl`, in
// UTC. A record's `event` says what it reports:
//
// - `session.start`: the settings the mod runs with, at each start or reload.
//   Its `auto_compact_*` fields can predate the window an account sets, which
//   Claude Code applies once the session is under way.
// - `turn.complete`: each main-loop turn's end, with its usage, the context's
//   size (null before Claude Code has measured it, as right after a
//   compaction), where the mod asks an idle session from (`idle_from`, null
//   where it asks none), the wait the mod set before its idle question
//   (`idle_wait_minutes`, null for none), and why it asked nothing
//   (`skipped`, null where it asked).
// - `idle`: each idle question's wait ending, and why it asked nothing.
// - `verdict`: each question's answer, with what the transcript's line drops:
//   the figures the question took, the β threshold it stated
//   (`beta_threshold`), which the line sets beside the answer's β, the
//   context window (`window`), the model's whole answer, and what its fork
//   read. Its `kind` is the line's word for the verdict, and one without
//   `usage` was reached with no request.
// - `sample`: each answer to a question the mod asks only to log, with what a
//   verdict's record carries, its `kind` as in the mode `classify`, whether
//   it was asked at a turn end (`turn_end`) rather than in the middle of a
//   turn, the turn (`turn_id`) and the chance that drew it (`chance`). One in
//   the middle of a turn also carries its request (`step`, from 0), the
//   tokens the context gained since the request before (`grew`), and that its
//   question counts the interruption toward β (`interruption`), as the
//   questions logged without it didn't.
// - `compaction`: the start and end of each compaction the mod makes, which
//   model/fit.py tells from another by the time between them. Its end carries
//   `error` where the engine refused it, or `skip` where a hook held it off.
// - `session.compact`: each compaction that reaches the mod's hook, Claude
//   Code's automatic one, a subagent's, a typed `/compact` or a plugin's,
//   whether it came between turns (`between_turns`), as Claude Code's idle
//   compaction does, whether the mod held it off (`held`), and what it came to,
//   or the error it failed with.
// - `session.end`: each end, with its reason.
//
// `$.fs` writes only whole files, so each record reads its file and writes it
// back a line longer, one record at a time. An hour's records stay far under
// the 4 MiB `$.fs` returns from one file, which a day's of a session whose
// turns end every few seconds, as one waiting on background work, can pass.
const LOG = 'log'

const trimSlash = (path: string | undefined) =>
  path?.replace(/[\\/]+$/, '') || undefined

// sparkjoy's data folder, ${CLAUDE_PLUGIN_DATA}, which Claude Code keeps
// across updates and deletes with the plugin. Derived from `root` and the
// process environment as Claude Code computes it (<plugins>/data/<id>), since
// Claude Code before 2.1.326 refuses at load a hooks module that calls
// `$.process.hookEnv()`. For a marketplace install, the plugins folder is the
// one in `root`, as Claude Code resolved it, except where `root` is in a
// folder `CLAUDE_CODE_PLUGIN_SEED_DIR` names: a seeded plugin keeps its data
// in the user's own plugins folder. A plugin synced from claude.ai lives under
// `<config>/plugins/synced/` even when `CLAUDE_CODE_PLUGIN_CACHE_DIR` moves
// the plugins root, and keeps its data in `<plugins>/data/sparkjoy-synced`.
// Null for a plugin loaded from a folder where no home, configuration or cache
// directory is set.
// TODO: read `(await $.process.hookEnv()).CLAUDE_PLUGIN_DATA` once every
// release CI tests has `process.hookEnv`.
export function dataDirOf(
  root: string,
  env: {
    cacheDir?: string
    configDir?: string
    home?: string
    userProfile?: string
    seedDir?: string
  },
) {
  const isWindows = root.includes('\\')
  const norm = (path: string) =>
    (isWindows ? path.toLowerCase() : path).replaceAll('\\', '/')
  const home = trimSlash(
    isWindows ? env.userProfile || env.home : env.home || env.userProfile,
  )
  const expand = (path: string | undefined) =>
    trimSlash(
      path && home !== undefined && path.startsWith('~/')
        ? `${home}${path.slice(1)}`
        : path,
    )
  const config =
    expand(env.configDir) ?? (home !== undefined ? `${home}/.claude` : undefined)
  const fromEnv =
    expand(env.cacheDir) ?? (config !== undefined ? `${config}/plugins` : undefined)
  if (
    config !== undefined &&
    fromEnv !== undefined &&
    norm(trimSlash(root) ?? '').startsWith(`${norm(config)}/plugins/synced/`)
  )
    return `${fromEnv}/data/sparkjoy-synced`
  const cached = cachedPluginOf(root)
  if (cached !== null) {
    const seeds = (env.seedDir ?? '')
      .split(isWindows ? ';' : ':')
      .map(expand)
      .filter((dir): dir is string => dir !== undefined)
      .map(norm)
    const plugins = seeds.includes(norm(trimSlash(cached.plugins) ?? ''))
      ? (fromEnv ?? cached.plugins)
      : cached.plugins
    const id = `${cached.plugin}@${cached.marketplace}`.replace(/[^a-zA-Z0-9\-_]/g, '-')
    return `${plugins}/data/${id}`
  }
  return fromEnv !== undefined ? `${fromEnv}/data/sparkjoy-inline` : null
}

// What a record says beside when, which session, which release, where the
// main conversation compacts at the end of its context window
// (`auto_compact_threshold`, null where Claude Code's automatic compaction is
// off or can't be read), and the auto-compact window that lies in
// (`auto_compact_window`).
type Facts = Record<string, unknown>

// The records waiting to be written, in order, since each rewrites the file.
let logging = Promise.resolve()

type AutoCompaction = {
  tokens: number
  window: number
  autoWindow: number
  threshold: number | undefined
}

type Stamp = Promise<
  [number, string, { version: string } | undefined, AutoCompaction | undefined]
>

// `/sparkjoy`, registered at each session's start whether the mod is on or off.
const COMMAND = {
  name: 'sparkjoy',
  description:
    "Show sparkjoy's settings, set its mode (on, classify or off), open its report, or draft a bug report",
  argumentHint: `[${WORDS.join('|')}]`,
}

// What the line after one reporting a bug, in sparkjoy or in the Claude Code
// it runs on, says.
const BUG = 'That looks like a bug: /sparkjoy bug drafts a report of it.'

type Watch = {
  // Whether a person is at the prompt, in a terminal, the desktop app or T3
  // Code, which the log (LOG) needs.
  isInteractive: boolean
  // Whether that prompt is a terminal's, where `$.session.compact` works
  // (`compact`).
  isTerminal: boolean
  // Whether the mod asks in this session: it is on or classifying, and a
  // person is at the prompt.
  isActive: boolean
  // Counts what extended or replaced the main conversation: a turn begun, a
  // `/compact`, a /clear or resume. A verdict stands only while the count is
  // the one its turn ended at.
  changes: number
  // The main-loop turn running, by its id, cleared when that turn completes,
  // so a completion that lands after the next turn's start leaves it set.
  turn?: string
  // The idle question the mod set last: while its count of changes stands,
  // the idle session is the mod's to compact.
  idle?: Idle
  // Whether the verdict behind a `/compact` the mod has run still stands, set
  // until that command settles (`compact`).
  stands?: () => Promise<boolean>
  // The context the main loop's latest request read, as Claude Code measures
  // it, which the next one's growth counts from (`sample`); undefined where
  // it had no measure, as after a compaction or a /clear.
  size?: number
  // The tokens the context grew by over the main loop's running turn, from the
  // request that ended the turn before to the request before the latest
  // (`sample`), which a sample at the turn's end counts from (`afterTurn`).
  grown: number
  // Whether the latest turn's cache writes all had one lifetime, which an
  // idle question needs (`afterTurn`); undefined before the first turn ends.
  hasLifetime?: boolean
}

// An idle question: the count of changes and the context's size at the turn
// end that set it, and when it is due.
type Idle = { changes: number; tokens: number; due: number }

export const register: Register = (on, options) => {
  const settings = settingsOf(options)
  const watch: Watch = {
    isInteractive: false,
    isTerminal: false,
    isActive: false,
    changes: 0,
    grown: 0,
  }
  // Whether the mod sets the auto-compact window (`setWindow`): while on, with
  // a person at the prompt.
  const isSetting = () => watch.isActive && settings.mode === 'on'

  on('session.start', async ($, e, next) => {
    watch.isTerminal = e.isInteractive
    const result = await next(e)
    // A window a sparkjoy set, this one before a reload or one in the process
    // that started this one, is decided anew (`setWindow`). Taking it away is
    // awaited, so a `claude -p` run started from a session where sparkjoy is on
    // sends its first request on its own window.
    await setWindow($, false)
    // A reload of the mod starts it again in a session the desktop app attached
    // to before.
    if (
      e.isInteractive ||
      (await $.session.surfaces()).includes('desktop') ||
      (await isT3($))
    )
      attend($, settings, watch)
    await $.command.register(COMMAND)
    return result
  })

  // The desktop app runs Claude Code as an SDK host does, with no terminal
  // prompt, and attaches once it shows the session to a person.
  on('session.attach', { surface: 'desktop' }, ($, e, next) => {
    attend($, settings, watch)
    return next(e)
  })

  on('command.run', { command: 'sparkjoy' }, async ($, e) => {
    await attendCommand($, settings, watch)
    return runCommand($, e.args, settings, watch)
  })

  on('command.run', { command: 'sparkjoy:bug' }, async ($, e, next) => {
    await attendCommand($, settings, watch)
    return next({ ...e, args: await bugArgs($, e.args, settings, watch) })
  })

  on(
    'ui.render',
    { component: 'CommandOutput', props: { command: 'sparkjoy' } },
    async ($, e, next) => {
      // The row's text is the answer's after the plugin's name.
      const { value = [] } = await $.state.get(STATUSES)
      const shown = value.filter(one => e.props.text.endsWith(one.text))
      const current = shown.at(-1)?.status
      return current === undefined ? next(e) : drawStatus($.ui.resolve(e), current)
    },
  )

  // Each main-loop turn starts with the window as the mod's mode and the
  // session's model now call for (`setWindow`).
  on('turn.start', async ($, e, next) => {
    if (e.agentId === undefined) {
      watch.changes++
      watch.turn = e.turnId
      if (watch.isInteractive) await setWindow($, isSetting())
    }
    return next(e)
  })

  // Each request of the main loop, just before it goes out, when the one
  // before it is the latest a fork repeats (`sample`).
  on('turn.step', async function* ($, e, next) {
    if (watch.isActive && e.agentId === undefined && settings.samples_per_million > 0)
      await sample($, settings, watch, e)
    return yield* next(e)
  })

  // A `/compact` typed while the judge runs. An auto-compaction runs inside a
  // turn, which `turn.start` has counted. `session.compact` would name each
  // compaction itself, but it never reaches the mod where
  // cc-plugin-sec-default@builtin is seated, for organization accounts such as
  // Team and Enterprise plans and on machines whose managed settings seat it.
  on('command.run', { command: 'compact' }, ($, e, next) => {
    watch.changes++
    return next(e)
  })

  // Claude Code refuses `/autocompact`, and locks /config's Auto-compact window
  // row, while CLAUDE_CODE_AUTO_COMPACT_WINDOW is set, so between turns the mod
  // takes away the window it set while either runs, which lasts until its
  // picker closes. Then it leaves a window the person set there, and sets its
  // own again where they set none. Either opened during a turn leaves the
  // window as it is, since the turn's requests would otherwise compact on
  // Claude Code's own window while the picker stays open: Claude Code then
  // refuses `/autocompact` and keeps the row locked until the turn ends.
  on('command.run', { command: 'autocompact' }, async ($, e, next) => {
    if (watch.turn !== undefined) return next(e)
    await setWindow($, false)
    try {
      return await next(e)
    } finally {
      await setWindow($, isSetting())
    }
  })

  on('command.run', { command: 'config' }, async ($, e, next) => {
    if (watch.turn !== undefined) return next(e)
    await setWindow($, false)
    try {
      return await next(e)
    } finally {
      await setWindow($, isSetting())
    }
  })

  // Claude Code's own compactions of the main conversation, before a request
  // (`auto`) or ahead of one (`precompute`). Between turns, Claude Code
  // compacts on its own only when the session sits idle, and while on and
  // asking in a 1M session, the mod holds that compaction off below Claude
  // Code's threshold while its own idle question covers the session
  // (`watch.idle`). It also holds off its own `/compact` where the conversation
  // moved on while the command waited (`watch.stands`). Each compaction that
  // reaches this hook is logged (LOG), with its outcome. None reaches it where
  // cc-plugin-sec-default@builtin is seated, so there both go ahead.
  on('session.compact', async ($, e, next) => {
    if (!watch.isInteractive) return next(e)
    // Where reading the context's usage fails, nothing holds the compaction off,
    // and the record's sizes are null.
    const auto = await autoCompaction($).catch(() => undefined)
    const hasMovedOn = e.trigger === 'manual' && (await watch.stands?.()) === false
    const held = hasMovedOn
      ? 'the conversation moved on'
      : auto && holds(e, watch, settings, auto)
    const isMain = e.agentId === undefined
    const log = (outcome: Facts) =>
      void writeLog($, {
        event: 'session.compact',
        trigger: e.trigger,
        agent_id: e.agentId,
        // The main conversation's, which a subagent's compaction leaves as
        // they were.
        tokens: isMain ? (auto?.tokens ?? null) : undefined,
        between_turns: isMain ? watch.turn === undefined : undefined,
        held: held !== undefined,
        ...outcome,
      })
    if (held !== undefined) {
      log({ skip: held })
      return { skip: held }
    }
    const result = await next(e).catch(error => {
      log({ error: `${error}` })
      throw error
    })
    log(
      result.skip === undefined
        ? { tokens_before: result.tokensBefore, tokens_after: result.tokensAfter }
        : { skip: result.skip },
    )
    return result
  })

  // A mod turned off takes away the window it set, since no turn start of its
  // will.
  on('session.end', async ($, e, next) => {
    watch.changes++
    if (watch.isInteractive)
      void writeLog($, { event: 'session.end', reason: e.reason })
    if (e.reason === 'unload') await setWindow($, false)
    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    // Counted before the hooks beneath run: the engine can start queued work,
    // such as a notification's turn, while they do.
    const changes = watch.changes
    if (e.agentId === undefined && watch.turn === e.turnId) watch.turn = undefined
    const result = await next(e)
    // The judge runs outside the turn, on a timer of its own, so the turn
    // ends without waiting for it, and only once the turn end has stayed
    // quiet (QUIET_MS), so a turn that starts at once costs no check.
    if (watch.isInteractive && e.agentId === undefined) {
      $.clock.after(QUIET_MS, () => void afterTurn($, settings, watch, changes, e))
    }
    return result
  })
}

// Starts what the mod does only in a session with a person at the prompt, once.
function attend($: EngineInterface, settings: Settings, watch: Watch) {
  if (watch.isInteractive) return
  watch.isInteractive = true
  watch.isActive = settings.mode !== 'off'
  void writeLog($, { event: 'session.start', settings })
  $.clock.after(0, () => void setWindow($, settings.mode === 'on'))
  if (settings.mode === 'on') $.clock.after(0, () => void resume($, watch))
  $.clock.after(0, () => void checkForUpdate($))
  $.clock.after(0, () => void welcome($, settings, watch))
}

// Whether T3 Code (https://github.com/pingdotgg/t3code) runs the session. It is
// an SDK host with a person at its prompt, and attaches no surface to say so,
// only naming itself in the environment. A `claude -p` that the model runs there
// inherits the name, and has CLAUDECODE too, which Claude Code sets for the
// commands it runs and T3 Code takes from its own sessions.
async function isT3($: EngineInterface) {
  const [entrypoint, parent] = await Promise.all([
    $.env.get('CLAUDE_CODE_ENTRYPOINT'),
    $.env.get('CLAUDECODE'),
  ])
  return entrypoint === 't3-code' && parent === undefined
}

// Attends a session of the desktop app as the person runs a sparkjoy command in
// it. Where that is the session's first message, the app attaches only after
// the command has answered.
async function attendCommand($: EngineInterface, settings: Settings, watch: Watch) {
  if ((await $.env.get('CLAUDE_CODE_ENTRYPOINT')) === 'claude-desktop')
    attend($, settings, watch)
}

// Rejects for a plugin loaded from a folder where no home, configuration or
// cache directory is set.
async function dataDir($: EngineInterface) {
  const [cacheDir, configDir, home, userProfile, seedDir] = await Promise.all([
    $.env.get('CLAUDE_CODE_PLUGIN_CACHE_DIR'),
    $.env.get('CLAUDE_CONFIG_DIR'),
    $.env.get('HOME'),
    $.env.get('USERPROFILE'),
    $.env.get('CLAUDE_CODE_PLUGIN_SEED_DIR'),
  ])
  const dir = dataDirOf($.plugin.root, {
    cacheDir,
    configDir,
    home,
    userProfile,
    seedDir,
  })
  if (dir === null) throw new Error('no home or configuration directory')
  return dir
}

// What a record says beside its facts (`Facts`), as it holds now. Where reading
// one fails, as it can while a session ends, its field is null; the promise
// rejects when the record is written, not before.
function stamp($: EngineInterface) {
  const optional = <T>(read: Promise<T>) => read.catch(() => undefined)
  const asked = Promise.all([
    $.clock.now(),
    $.session.id(),
    optional($.session.version()),
    optional(autoCompaction($)),
  ])
  asked.catch(() => undefined)
  return asked
}

// Appends a record of `facts` to the session's log, stamped now (or with
// `asked`, such as when a mid-turn sample was asked about) rather than when
// its turn to be written comes, such as the session a `session.end` record
// ends. A failure goes to the debug log, since the transcript's line already
// says what happened.
async function writeLog($: EngineInterface, facts: Facts, asked?: Stamp) {
  const stamped = asked ?? stamp($)
  const previous = logging
  let release = () => {}
  logging = new Promise<void>(resolve => {
    release = resolve
  })
  try {
    await previous
    const [now, session, version, auto] = await stamped
    const data = await dataDir($)
    const t = new Date(now).toISOString()
    const path = `${data}/${LOG}/${session}/${t.slice(0, 13)}.jsonl`
    const line = JSON.stringify({
      t,
      session,
      version: installationOf($.plugin.root)?.commit ?? null,
      claude_code: version?.version ?? null,
      auto_compact_threshold: auto?.threshold ?? null,
      auto_compact_window: auto?.autoWindow ?? null,
      ...facts,
    })
    const before = (await $.fs.exists(path)) ? await $.fs.read(path) : ''
    await $.fs.write(path, `${before}${line}\n`)
  } catch (error) {
    $.ui.log(`Logging failed: ${error}`, { to: 'debug' })
  } finally {
    release()
  }
}

// Sets Claude Code's auto-compact window to the model's whole window where
// `isOn`, in a session on a 1M model whose window Claude Code's account
// (`clientdata`) or an experiment shrank, and otherwise takes away a window a
// sparkjoy set, leaving Claude Code's own. Where the model's own window stands,
// setting the variable would move nothing, yet every process started from the
// session would inherit it.
//
// The window is CLAUDE_CODE_AUTO_COMPACT_WINDOW in the environment of Claude
// Code's process. Claude Code reads the variable each time it resolves a
// window, and puts it above a window in any settings file; every command, MCP
// server and Claude Code started from the process afterwards inherits it, and
// on 2.1.336 nothing in the engine's API keeps it from them. The mod doesn't
// answer `autoCompactWindow` from a `settings.read` hook: on 2.1.336 that
// changes the merged settings but not the window, which Claude Code reads from
// each settings file.
//
// The mod marks the window it set with SPARKJOY_AUTO_COMPACT_WINDOW, holding the
// same value, and treats a window so marked as a sparkjoy's to change, whether
// its own or one it inherited from a parent Claude Code whose sparkjoy set it.
// So a Claude Code that runs sparkjoy, started from a session where it is on,
// such as a `claude -p` script or a background session, decides its window by
// its own mode and settings (`session.start`). The mark lasts exactly as long
// as the window, in the same process and the ones it starts, which `$.state`,
// cleared with each session, wouldn't. A child launched with the variable set
// explicitly to the very value it inherited reads as inheriting it.
//
// A window the user set stands: a variable without the mark, as set at launch
// or by the settings' `env`, or a window that Claude Code says came from
// settings (`autocompactSource`), as from a settings file, a model's own entry
// there or `--autocompact`. While a marked window stands nothing beneath it
// shows, so the mod decides anew only where no marked window stands: at a
// session's start or a reload of the mod, which take a marked window away
// first, and around `/autocompact` and `/config` between turns. A turn start keeps a marked
// window, follows a switch to a model with another window, and takes it away
// where the mod isn't on or the model's window is under 1M; a window the user
// gives a model in their settings mid-session waits for one of those points.
// A failure, or a refusal by an organization's rule or a security plugin,
// leaves Claude Code's window as it was, and goes to the debug log.
async function setWindow($: EngineInterface, isOn: boolean) {
  try {
    const held = await $.env.get('CLAUDE_CODE_AUTO_COMPACT_WINDOW')
    const mark = await $.env.get('SPARKJOY_AUTO_COMPACT_WINDOW')
    if (held !== undefined && held !== mark) return
    const isMarked = held !== undefined
    if (!isOn) return isMarked ? await putWindow($, mark) : undefined
    const { context } = await $.session.usage(isMarked ? {} : { breakdown: 'summary' })
    const window = `${context.window}`
    if (context.window < WINDOW) return isMarked ? await putWindow($, mark) : undefined
    if (isMarked) return held === window ? undefined : await putWindow($, mark, window)
    const source = context.breakdown?.autocompactSource
    if (source === 'clientdata' || source === 'experiment')
      await putWindow($, mark, window)
  } catch (error) {
    $.ui.log(`Left the auto-compact window as it was: ${error}`, { to: 'debug' })
  }
}

// Sets the window to `window` with its mark, or takes both away where
// undefined, keeping the mark equal to a window a sparkjoy set, which would
// otherwise pass for the user's. A write can resolve `{ deny }`, reject where
// a hook denies it, or be answered by a hook without being made, so each is
// read back. The mark goes up first and comes down last; a window that doesn't
// land, or a mark that doesn't, puts back the mark the window had (`mark`).
async function putWindow(
  $: EngineInterface,
  mark: string | undefined,
  window?: string,
) {
  const lands = async (
    write: Promise<{ deny?: string }>,
    read: () => Promise<unknown>,
  ) =>
    (await write.then(
      ({ deny }) => deny === undefined,
      () => false,
    )) && (await read()) === window
  const isWindowSet = () =>
    lands($.env.set('CLAUDE_CODE_AUTO_COMPACT_WINDOW', window), () =>
      $.env.get('CLAUDE_CODE_AUTO_COMPACT_WINDOW'),
    )
  if (window === undefined) {
    if (!(await isWindowSet())) throw new Error('the window stayed')
    await $.env.set('SPARKJOY_AUTO_COMPACT_WINDOW', undefined)
    return
  }
  const isMarked = await lands($.env.set('SPARKJOY_AUTO_COMPACT_WINDOW', window), () =>
    $.env.get('SPARKJOY_AUTO_COMPACT_WINDOW'),
  )
  if (isMarked && (await isWindowSet())) return
  await $.env.set('SPARKJOY_AUTO_COMPACT_WINDOW', mark)
  throw new Error(`the window stayed short of ${window}`)
}

// The reason the mod holds off compaction `e`, as Claude Code shows it, or
// undefined where it lets the compaction go ahead (`session.compact`): Claude
// Code's idle compaction of the main conversation, below its threshold, while
// the mod's own idle question covers the session.
function holds(
  e: SessionCompactInput,
  watch: Watch,
  settings: Settings,
  { tokens, window, threshold }: AutoCompaction,
) {
  const isIdle = e.trigger === 'auto' && watch.turn === undefined
  const isAsking = watch.isActive && settings.mode === 'on' && e.agentId === undefined
  if (!isIdle || !isAsking) return
  if (window < WINDOW || threshold === undefined || tokens >= threshold) return
  if (watch.idle?.changes === watch.changes)
    return `sparkjoy decides when to compact, below ${thousands(threshold)}`
}

// Decides what follows a main-loop turn's end, `turn`, and logs it (LOG):
// whether to ask at the turn end, or only sample it, and whether to ask again
// once the session has sat idle.
async function afterTurn(
  $: EngineInterface,
  settings: Settings,
  watch: Watch,
  changes: number,
  turn: TurnCompleteInput,
) {
  // A line about a conversation that has moved on would land inside the turn
  // now running, so it goes to the debug log.
  const isCurrent = () => watch.changes === changes
  const say = (text: string) =>
    $.ui.log(text, isCurrent() ? undefined : { to: 'debug' })
  // An idle session is asked after a turn whose cache writes all had one
  // lifetime, an hour or five minutes, once it has sat idle for the wait
  // IDLE_MS sets for that lifetime. Claude Code caches for an hour on a
  // subscription, and on an API key or Bedrock where the user opts in;
  // otherwise, under usage credits and behind gateways, it caches for five
  // minutes. A turn that wrote nothing to the cache, wrote for both
  // lifetimes, or whose provider or Claude Code release (before 2.1.326)
  // names no lifetime, leaves the session alone, and /sparkjoy stops saying
  // an idle session is asked (`readStatus`). The wait starts at the turn's
  // end, whatever the judge does meanwhile.
  const hour = turn.usage?.ephemeral_1h_input_tokens ?? 0
  const fiveMinutes = turn.usage?.ephemeral_5m_input_tokens ?? 0
  const wait =
    hour > 0 && fiveMinutes === 0
      ? IDLE_MS['1h']
      : fiveMinutes > 0 && hour === 0
        ? IDLE_MS['5m']
        : undefined
  watch.hasLifetime = wait !== undefined
  try {
    const { context } = await $.session.usage()
    const tokens = context.tokens
    const { figures } = await readFitted($)
    // No later compaction comes past where the conversation compacts on its own.
    const compactsAt = (await autoCompaction($).catch(() => undefined))?.threshold
    const idleFrom = idleStart(
      figures,
      settings.compact_bias,
      compactsAt ?? context.window,
    )
    const facts = {
      event: 'turn.complete',
      mode: settings.mode,
      turn_id: turn.turnId,
      reason: turn.reason,
      duration_ms: turn.durationMs,
      usage: turn.usage,
      tokens: tokens ?? null,
      window: context.window,
      idle_from: idleFrom ?? null,
      idle_wait_minutes: null as number | null,
    }
    const skip = (why: string) => void writeLog($, { ...facts, skipped: why })
    if (!watch.isActive) return skip('off')
    if (turn.reason !== 'answer') return skip(turn.reason)
    if (tokens === undefined) return skip('no size')
    if (context.window < WINDOW) return skip('window')
    if (!isCurrent()) return skip('moved on')

    if (idleFrom !== undefined && tokens >= idleFrom && wait !== undefined) {
      facts.idle_wait_minutes = wait / 60_000
      // The wait counts from the turn's end, QUIET_MS before now.
      const due = (await $.clock.now()) + wait - QUIET_MS
      const pending = { changes, due, tokens }
      watch.idle = pending
      $.clock.after(
        wait - QUIET_MS,
        () => void checkIdle($, settings, watch, pending, say, wait / 60_000),
      )
    }
    const { skipped, ask, prompt } = atTurnEnd(
      tokens,
      figures,
      settings,
      context.window,
      compactsAt,
    )
    if (skipped !== undefined) {
      skip(skipped)
      // Below where a turn end is asked, sometimes asked anyway, only to log
      // the answer, with the chance the tokens the turn added give
      // (`sampleChance`): those its requests before the last added, and the
      // last's own.
      const grew = watch.grown + Math.max(0, tokens - (watch.size ?? tokens))
      const chance = sampleChance(grew, settings.samples_per_million)
      if (skipped === 'threshold 0' && Math.random() < chance) {
        const sampled = { turn_end: true, turn_id: turn.turnId, grew, chance }
        void runSample($, settings, ask, prompt, sampled, stamp($))
      }
      return
    }
    void writeLog($, { ...facts, skipped: null })
    // The verdict stands while nothing has touched the conversation, which a
    // compaction by another plugin does without a turn start.
    const stands = () => isUntouched($, watch, { changes, tokens })
    await judge($, settings, watch, say, stands, ask, prompt)
  } catch (error) {
    // At a turn end the mod asks nothing about, it only logs, so a failure
    // there is the log's (`writeLog`).
    if (watch.isActive && turn.reason === 'answer') fail($, say, error)
    else $.ui.log(`Logging failed: ${error}`, { to: 'debug' })
  }
}

// Whether nobody has touched the session since the turn that set its idle
// question `pending`: no turn has begun since, and the context is the size it
// was then. After any compaction, the judge's or Claude Code's own idle one,
// the context has no size until the next request.
async function isUntouched(
  $: EngineInterface,
  watch: Watch,
  pending: { changes: number; tokens: number },
) {
  return (
    watch.changes === pending.changes &&
    (await $.session.usage()).context.tokens === pending.tokens
  )
}

// Asks the session again, now that its prompt cache is about to lapse, where
// nobody has touched it since the turn that set `pending` (`isUntouched`).
// `minutes` is how long it has sat idle.
async function checkIdle(
  $: EngineInterface,
  settings: Settings,
  watch: Watch,
  pending: Idle,
  say: (text: string) => void,
  minutes: number,
) {
  const { due, tokens } = pending
  const stands = () => isUntouched($, watch, pending)
  try {
    const log = (skipped: string | null) =>
      void writeLog($, { event: 'idle', tokens, idle_minutes: minutes, skipped })
    const early =
      (await $.clock.now()) > due + LATE_MS
        ? 'late'
        : !(await stands())
          ? 'moved on'
          : undefined
    if (early !== undefined) return log(early)
    const { figures } = await readFitted($)
    const { threshold: compactsAt, window } = await autoCompaction($)
    // No later compaction comes past where the conversation compacts on its
    // own, as where the idle question starts (`idleStart`) takes it.
    const until = compactsAt ?? window
    const { threshold, skipped } = idleDue(
      tokens,
      figures,
      settings.compact_bias,
      until,
    )
    log(skipped ?? null)
    if (skipped !== undefined) return
    const ask: Ask = {
      at: askedAt(tokens, minutes),
      tokens,
      compactsAt,
      idleMinutes: minutes,
      figures,
      betaThreshold: threshold,
      window,
    }
    const prompt = question(
      tokens,
      minutes,
      figures,
      settings.instructions,
      settings.compact_bias,
      'Claude Code',
      until,
      ask.betaThreshold,
    )
    await judge($, settings, watch, say, stands, ask, prompt)
  } catch (error) {
    fail($, say, error)
  }
}

// The question at a turn end with `tokens` of context on a model window of
// `window`, said as in the middle of a turn where `midTurn`, with where it is
// asked (`Ask`), and why it is asked nowhere (`skipped`, from `turnEnd`).
function atTurnEnd(
  tokens: number,
  figures: Figures,
  settings: Settings,
  window: number,
  compactsAt?: number,
  midTurn = false,
) {
  const bias = settings.compact_bias
  const { threshold, skipped } = turnEnd(tokens, figures, bias, window)
  const ask: Ask = {
    at: askedAt(tokens),
    tokens,
    compactsAt,
    figures,
    betaThreshold: threshold,
    window,
  }
  const prompt = question(
    tokens,
    undefined,
    figures,
    settings.instructions,
    bias,
    'Claude Code',
    window,
    threshold,
    midTurn,
  )
  return { skipped, ask, prompt }
}

// Notes the context the main loop's latest request read, as Claude Code
// measures it, and samples that request with the chance its growth over the
// one before gives (`sampleChance`) where the turn went on from it, so where
// `step`, about to go out, is no turn's first, on a 1M window. It samples at
// any context, including below where a turn end is asked, where the question
// states a threshold of 0 (`turnEnd`), so the log holds the model's β at every
// size a turn passes through. Where reading the context fails, no baseline is
// noted, so the next request's growth isn't counted from a stale one. The fork,
// asked before `step` goes out, repeats that request. Its answer comes later,
// as a record (LOG) of the session and moment it was asked about, whatever
// followed meanwhile, and shows nowhere in the transcript. A sample compacts
// nothing, in any mode.
async function sample(
  $: EngineInterface,
  settings: Settings,
  watch: Watch,
  step: TurnStepInput,
) {
  let context
  try {
    context = (await $.session.usage()).context
  } catch (error) {
    watch.size = undefined
    return $.ui.log(`Couldn't read the context to sample: ${error}`, { to: 'debug' })
  }
  const { tokens, window } = context
  const grew =
    tokens === undefined || watch.size === undefined ? 0 : tokens - watch.size
  watch.size = tokens
  // Before a turn's first request, the latest request ended the turn before,
  // which counted its own growth.
  watch.grown = step.index === 0 ? 0 : watch.grown + Math.max(0, grew)
  const chance = sampleChance(grew, settings.samples_per_million)
  if (tokens === undefined || step.index === 0 || window < WINDOW) return
  if (!(Math.random() < chance)) return
  const asked = stamp($)
  const facts = {
    turn_end: false,
    interruption: true,
    turn_id: step.turnId,
    step: step.index - 1,
    grew,
    chance,
  }
  try {
    const { figures } = await readFitted($)
    const { ask, prompt } = atTurnEnd(
      tokens,
      figures,
      settings,
      window,
      undefined,
      true,
    )
    void runSample($, settings, ask, prompt, facts, asked)
  } catch (error) {
    failSample($, facts, asked, error)
  }
}

async function runSample(
  $: EngineInterface,
  settings: Settings,
  ask: Ask,
  prompt: string,
  facts: Facts,
  asked: Stamp,
) {
  try {
    const answer = await $.model.fork({ prompt })
    const { outcome, facts: read } = reading(answer, 'classify', settings, ask)
    const kind = { event: 'sample', kind: outcome.kind, reason: outcome.reason }
    void writeLog($, { ...kind, ...facts, ...read }, asked)
  } catch (error) {
    failSample($, facts, asked, error)
  }
}

function failSample($: EngineInterface, facts: Facts, asked: Stamp, error: unknown) {
  $.ui.log(`Failed to sample: ${error}`, { to: 'debug' })
  void writeLog(
    $,
    { event: 'sample', kind: 'Failed', reason: `${error}`, ...facts },
    asked,
  )
}

// Reads the fork's `answer` to a question at `ask`: what it comes to in `mode`
// (`classifyVerdict`), the clause its line adds on a miss of the prompt cache,
// and what its record carries beside its kind and reason, the user's bias and
// what the fork answered and read among them.
function reading(
  answer: ModelForkResult,
  mode: Settings['mode'],
  { compact_bias: bias }: Settings,
  ask: Ask,
) {
  // A fork that made no request reports no usage.
  const usage = 'usage' in answer ? answer.usage : undefined
  const missed = usage ? missing(usage, ask.tokens) : ''
  const outcome = classifyVerdict(
    mode,
    answer.isAnswered,
    answer.isAnswered ? answer.text : '',
    answer.isAnswered ? '' : unanswered(answer),
  )
  const facts = {
    ...(!answer.isAnswered &&
      answer.reason === 'api-error' && {
        api_status: answer.status,
        api_error: answer.error,
      }),
    tokens: ask.tokens,
    compacts_at: ask.compactsAt,
    idle_minutes: ask.idleMinutes,
    figures: ask.figures,
    beta_threshold: ask.betaThreshold,
    window: ask.window,
    compact_bias: bias,
    usage,
    missed: missed !== '',
    // The whole answer: its β, with `next` and what the mod reads.
    answer: outcome.verdict,
  }
  return { outcome, missed, facts }
}

// Asks the session's model whether to compact at `ask`, and compacts if it
// says to and the mod is on. The verdict stands only while `stands` holds once
// the model has answered.
async function judge(
  $: EngineInterface,
  settings: Settings,
  watch: Watch,
  say: (text: string) => void,
  stands: () => Promise<boolean>,
  ask: Ask,
  prompt: string,
) {
  const answer = await $.model.fork({ prompt })
  const { outcome, missed, facts } = reading(answer, settings.mode, settings, ask)
  // Says what came of the question in one line (`verdictLine`). When the line
  // reports a bug, the line saying how to report it follows. Each line is also
  // recorded in the log (LOG).
  const line = (kind: string, reason: string, isBug = false) => {
    const text = verdictLine(kind, ask, missed, reason, outcome.verdict)
    if (isBug) sayBug(say, text)
    else say(text)
    void writeLog($, { event: 'verdict', kind, reason, ...facts })
  }
  if (!(await stands())) return line('Dropped the verdict', 'the conversation moved on')
  line(outcome.kind, outcome.reason, outcome.isBug)
  if (outcome.shouldCompact) {
    await runCompact($, watch, say, stands, ask)
  }
}

// Why the fork brought no answer, in words: an API error by its kind and
// HTTP status, which tells a rate limit or an outage from a fault of the mod's.
// A reason a later Claude Code adds shows as its own name.
function unanswered(answer: Extract<ModelForkResult, { isAnswered: false }>) {
  if (answer.reason === 'api-error')
    return `API error: ${answer.error.replaceAll('_', ' ')}, ${answer.status === null ? 'no response' : `HTTP ${answer.status}`}`
  const words: Record<string, string> = {
    'empty-reply': 'the model replied with no text',
    aborted: 'the check was cut off',
    'nothing-to-fork': 'no conversation to check yet',
  }
  return words[answer.reason] ?? answer.reason
}

function missing(usage: ModelUsage, tokens: number) {
  return missingCache(
    {
      input: usage.input_tokens,
      cacheRead: usage.cache_read_input_tokens,
      cacheWrite: usage.cache_creation_input_tokens,
    },
    tokens,
  )
}

// A compaction under way, as `$.store` keeps it for the next process: `at`
// names the moment, `tokens` the context then, `messages` the keys of the
// conversation's messages then (`messageKey`), and `t` when it began.
type Announcement = { at: string; tokens: number; messages: string[]; t: number }

// How long an announcement waits for a process to finish its compaction. Claude
// Code's daemon restarts a session within seconds (14 to 29 in my sessions), so
// one older than this was left by a person who closed the session while it
// compacted, and finishing it later would compact a cold cache on a verdict
// priced on a warm one.
const STALE_MS = 10 * 60_000

// Compacts, keeping the announcement in `$.store` under the session's id until
// the compaction settles, for `resume` to finish if the process ends first.
// The flag goes up before the announcement and down after it, so a reload in
// between never finds an announcement unflagged. A reload during the
// compaction stops this copy before it clears either, so the flag stays up
// until the process ends, and the announcement until `resume` clears it.
//
// The engine rejects a compaction while a turn runs, and a turn can begin
// after the caller checked that none had (`stands`): a queued notification
// starts one some tenths of a second before its `turn.start` reaches this mod.
// That is no bug, since the next turn end asks again, so `say` gives the
// engine's reason without calling it one.
//
// The log (LOG) records the compaction's start and end, so model/fit.py tells
// it from another by the time between them; `resumed` marks one a new process
// finishes, `error` one the engine refused, and `skip` one a hook held off,
// which draws its own line.
async function runCompact(
  $: EngineInterface,
  watch: Watch,
  say: (text: string) => void,
  stands: () => Promise<boolean>,
  { at, tokens }: { at: string; tokens: number },
  resumed = false,
) {
  const key = `compacting:${await $.session.id()}`
  await $.state.set(COMPACTING, true)
  try {
    const announcement: Announcement = {
      at,
      tokens,
      messages: await messageKeys($),
      t: await $.clock.now(),
    }
    await $.store.set(key, announcement)
    void writeLog($, { event: 'compaction', phase: 'start', tokens, resumed })
    const end = await compact($, watch, stands).then(
      skip => ({ skip }),
      async error => {
        // A turn that began after the verdict stood, as a queued notification's
        // does, is why the engine refuses most compactions it refuses. Claude
        // Code 2.1.321 has no `$.session.info`.
        const isBusy = await Promise.resolve()
          .then(() => $.session.info())
          .then(
            info => info.state?.status === 'busy',
            () => false,
          )
        const reason = isBusy ? 'a new turn started first' : said(error)
        say(`Didn't compact at ${at} · ${reason}`)
        return { error: `${error}`, reason }
      },
    )
    void writeLog($, { event: 'compaction', phase: 'end', ...end })
  } finally {
    await $.store.delete(key)
    await $.state.set(COMPACTING, false)
  }
}

// Compacts the conversation, and resolves to the reason it didn't where a hook
// held it off, which draws a line of its own.
//
// `$.session.compact` draws no `/compact` row, so neither the user nor the
// model reads the compaction as one the user typed. Claude Code refuses it
// outside a terminal as of 2.1.345 ("not available in a headless (-p / SDK)
// session yet"), so elsewhere the mod runs the `/compact` command,
// which shows as one the user typed. The command waits for a running turn
// rather than being refused, and then finds a conversation the verdict wasn't
// about, so the `session.compact` hook holds it off unless the verdict still
// `stands`.
//
// Both take instructions for the summary, and this passes none. The summary is
// written from the same transcript the judge read, so anything the mod could
// tell it, such as the verdict's `next` or `reason`, is the judge's reading of
// what the summarizer already sees.
async function compact(
  $: EngineInterface,
  watch: Watch,
  stands: () => Promise<boolean>,
) {
  if (watch.isTerminal) return (await $.session.compact()).skip
  watch.stands = stands
  try {
    // It answers with text only where it compacted nothing.
    return (await $.command.run({ command: 'compact' })).text
  } finally {
    watch.stands = undefined
  }
}

// Finishes a compaction announced in a process that ended before it settled,
// while every message of the conversation is one it held then. A turn adds
// messages, and so does a compaction, whose summary is a message even where it
// keeps the newest ones. An announcement the conversation has moved past, such
// as one a reload left, is only cleared, and so is every stale one (STALE_MS),
// this session's or another's, which `$.store` would otherwise keep for good.
async function resume($: EngineInterface, watch: Watch) {
  try {
    const key = `compacting:${await $.session.id()}`
    const at = await $.clock.now()
    for (const other of await $.store.keys()) {
      if (!other.startsWith('compacting:')) continue
      const { t } = ((await $.store.get(other)) ?? {}) as Partial<Announcement>
      if (t === undefined || at - t > STALE_MS) await $.store.delete(other)
    }
    const announced = (await $.store.get(key)) as Announcement | undefined
    if (announced === undefined || (await $.state.get(COMPACTING)).value) return
    const held = new Set(announced.messages)
    const stands = async () => {
      const now = await messageKeys($)
      return now.length > 0 && now.every(message => held.has(message))
    }
    if (!(await stands())) return await $.store.delete(key)
    $.ui.log(
      `Finishing the compaction at ${announced.at} · Claude Code restarted before it landed`,
    )
    await runCompact($, watch, text => $.ui.log(text), stands, announced, true)
  } catch (error) {
    fail($, text => $.ui.log(text), error)
  }
}

// Says `text`, a line reporting a bug, and how to report it.
function sayBug(say: (text: string) => void, text: string) {
  say(text)
  say(BUG)
}

// Says that the mod failed with `error`, as a bug, and records it.
function fail($: EngineInterface, say: (text: string) => void, error: unknown) {
  sayBug(say, `Failed: ${said(error)}`)
  void writeLog($, { event: 'verdict', kind: 'Failed', reason: `${error}` })
}

// An error's message, without the "Error: " its string form starts with.
function said(error: unknown) {
  return error instanceof Error ? error.message : `${error}`
}

// The keys of the conversation's messages, of the newest 4096, the most
// `$.session.messages` returns. A process reads the conversation from the
// latest compaction before it started, and keeps what it read through its own
// compactions. So until a message is added, the messages a new process reads
// are among those the process before it read.
async function messageKeys($: EngineInterface) {
  return (await $.session.messages()).map(messageKey)
}

// A message's key, the same in each process that reads it, whichever release
// it runs. Claude Code before 2.1.326 gives no message its id, and refuses the
// `last` argument that makes a later release give it. So a message with tool
// calls or their results is keyed by the ids the Messages API gave the calls,
// and any other by a hash of its role and text. A turn whose messages all
// match earlier ones in role and text, such as a second "ok" answered word for
// word as the first was, leaves the announcement standing, and the next
// process finishes the compaction.
// TODO: key by the id that `$.session.messages` gives when called with `last`,
// once every release CI tests takes `last`.
export function messageKey(message: SessionMessage) {
  const calls = [...message.toolUses, ...(message.toolResults ?? [])].map(
    call => call.tool_use_id,
  )
  return calls.length > 0
    ? `${message.role} ${calls.join(' ')}`
    : hash(`${message.role} ${message.text}`)
}

// FNV-1a. At 32 bits, a new message takes the key of one of 4096 held about
// once in a million.
function hash(text: string) {
  let h = 0x811c9dc5
  for (let i = 0; i < text.length; i++)
    h = Math.imul(h ^ text.charCodeAt(i), 0x01000193)
  return (h >>> 0).toString(36)
}

// Where the main conversation compacts at the end of its context window, by
// the breakdown `$.session.usage` estimates without a request. `threshold` is
// where Claude Code's automatic compaction stands, its margin short of the
// auto-compact window, absent where that is off: then nothing compacts the
// session at the end of its window, and a context that fills the window stops
// it. On a 1M model it stands at 967k, or at 367k where an account or
// experiment set a 400k window and the mod hasn't replaced it (`setWindow`).
// `autoWindow` is that auto-compact window, which Claude Code's context
// percentage, in /context and a status line, counts against. `tokens` is
// Claude Code's estimate of the context with what the next request adds, which
// `context.tokens`, what the last request read, leaves out.
async function autoCompaction($: EngineInterface) {
  const { context } = await $.session.usage({ breakdown: 'summary' })
  const {
    autoCompactThreshold: threshold,
    rawMaxTokens,
    totalTokens,
  } = context.breakdown!
  return {
    tokens: totalTokens,
    window: context.window,
    autoWindow: rawMaxTokens,
    threshold,
  }
}

// Read for each question, so a report run mid-session counts from the next one;
// a data folder (`dataDir`) or file that can't be found or read leaves the
// figures at `AUTHOR`'s.
async function readFitted($: EngineInterface) {
  let saved: Record<string, unknown> | undefined
  try {
    saved = JSON.parse(await $.fs.read(`${await dataDir($)}/${FIGURES}`))
  } catch {
    saved = undefined
  }
  return resolveFigures(saved)
}

// When `/sparkjoy report` last saved its figures, undefined where there is no
// file of them to read.
async function fittedAt($: EngineInterface) {
  try {
    return (await $.fs.stat(`${await dataDir($)}/${FIGURES}`)).mtimeMs
  } catch {
    return undefined
  }
}

// Answers `/sparkjoy`. Bare, it says how the mod stands, in text the model
// reads, and keeps the status that text reports (STATUSES) for the row the
// person sees in its place. `on`, `classify` and `off` set the mode, and
// Claude Code then reloads the mod with it. `report` and `bug` run the skill of
// that name as a command, with the words the user typed after it, as though
// they typed `/sparkjoy:report`, so the scripts its frontmatter allows run
// without asking, in dontAsk mode too: the model can call a skill that allows
// commands only once the person agrees, and in dontAsk mode not at all. The
// model still runs the skill when the user asks for it in their own words. The
// skill's command goes on a timer, to start once this hook has returned. Claude
// Code shows each answer's text after the plugin's name, `sparkjoy:`, so no
// text names it again.
async function runCommand(
  $: EngineInterface,
  args: string,
  settings: Settings,
  watch: Watch,
): Promise<CommandRunResult> {
  const word = args.trim().split(/\s+/)[0]!.toLowerCase()
  if (word === '') {
    const shown = await readStatus($, settings, watch)
    const text = [...statusText(shown), how(shown)].join('\n')
    const { value = [] } = await $.state.get(STATUSES)
    await $.state.set(STATUSES, [...value, { text, status: shown }].slice(-20))
    return { text }
  }
  if (word === 'on' || word === 'classify' || word === 'off') {
    if (word === settings.mode) return { text: MODES[word].set }
    // Outside a terminal, Claude Code as of 2.1.345 lists no plugin's settings
    // for `$.config` or /config to set, though it applies a change to the
    // settings file at once.
    if (!watch.isTerminal)
      return {
        text: `Still ${MODES[settings.mode].state}: Claude Code lets a plugin change its settings only in a terminal. Ask Claude to set mode to "${word}" ${OPTIONS}, which applies at once.`,
      }
    // `$.config` names a plugin's field `<plugin>.<field>`.
    const { deny } = await $.config.set({ key: 'sparkjoy.mode', value: word })
    if (deny) return { text: `Still ${MODES[settings.mode].state}: ${deny}` }
    return { text: MODES[word].set }
  }
  if (word === 'report' || word === 'bug') {
    const words = args.trim().replace(/^\S+\s*/, '')
    // The mod's own command run passes none of its hooks, so `/sparkjoy bug`
    // adds what `/sparkjoy:bug`'s hook would.
    const passed = word === 'bug' ? await bugArgs($, words, settings, watch) : words
    $.clock.after(
      0,
      () =>
        void $.command
          .run({ command: `sparkjoy:${word}`, args: passed })
          .catch(error => $.ui.log(`Failed: ${said(error)}`)),
    )
    return {
      text:
        word === 'bug'
          ? 'Asking the model to draft a bug report.'
          : 'Asking the model to run the report.',
    }
  }
  return {
    text: `/sparkjoy takes ${WORDS.slice(0, -1).join(', ')} or ${WORDS.at(-1)}, not "${word}", or nothing to show its settings.`,
  }
}

// What the bug report's skill is told, whether typed as `/sparkjoy:bug` or run
// by `/sparkjoy bug`: the words the user typed after it, and then sparkjoy's
// settings as `/sparkjoy` states them, which no one file holds. The skill finds
// the session's id itself.
async function bugArgs(
  $: EngineInterface,
  words: string,
  settings: Settings,
  watch: Watch,
) {
  const stated = statusText(await readStatus($, settings, watch), true)
    .map(line => `> ${line}`)
    .join('\n')
  return [words.trim(), `/sparkjoy states sparkjoy's settings as:\n${stated}`]
    .filter(Boolean)
    .join('\n\n')
}

// How the mod stands for `/sparkjoy` (`Status`): its settings, where it asks
// from at a turn end on a 1M window or this session's larger one, and in an
// idle session, with where that comes from, the figures its cost model takes,
// which of them the report fitted and when, the session's context and where it
// compacts, the latest verdict, and when the idle question comes.
async function readStatus($: EngineInterface, settings: Settings, watch: Watch) {
  const { figures, fitted: fit } = await readFitted($)
  const savedAt = await fittedAt($)
  const { tokens, window, autoWindow, threshold } = await autoCompaction($)
  const now = await $.clock.now()
  // The first Claude Code release whose turns say how long their cache lasts,
  // which sets the idle question's wait (`afterTurn`).
  const { version } = await $.session.version()
  // An idle question also needs the latest turn's cache writes to have had one
  // lifetime, which a session's first turn may yet show.
  const hasIdle =
    version.localeCompare('2.1.326', 'en', { numeric: true }) >= 0 &&
    watch.hasLifetime !== false
  const pending = watch.idle
  const isDue =
    pending !== undefined && pending.due > now && (await isUntouched($, watch, pending))
  // Where the session compacts, short of which each question starts if it comes
  // at all; where the session's window is under 1M, the end of a 1M one.
  const end = window < WINDOW ? WINDOW : (threshold ?? window)
  return {
    settings,
    isInteractive: watch.isInteractive,
    isTerminal: watch.isTerminal,
    asksFrom: firstAsked(
      () => figures,
      settings.compact_bias,
      Math.max(window, WINDOW),
      end,
    ),
    idleFrom: hasIdle ? idleStart(figures, settings.compact_bias, end) : undefined,
    figures,
    fitted: fit,
    fitAgoMs: savedAt === undefined ? undefined : now - savedAt,
    tokens,
    window,
    compactsAt: threshold,
    autoWindow,
    // A log that can't be read, as where no data folder can be found, leaves
    // the verdict out.
    last: await lastVerdict($, now).catch(() => undefined),
    idleInMs: isDue ? pending.due - now : undefined,
  } satisfies Status
}

// The latest verdict in the session's log (LOG), named for what came of it:
// `Compacting` becomes `Compacted`, or `Didn't compact` with the engine's or a
// hook's reason, once its compaction has ended. A compaction is priced with the
// figures its question took, which its record keeps. The session's files are
// read from the latest back until one holds a verdict, so a compaction that
// ended in the hour after its verdict counts. The records written so far are waited for
// first, so a verdict just given counts.
async function lastVerdict($: EngineInterface, now: number): Promise<Last | undefined> {
  await logging
  const folder = `${await dataDir($)}/${LOG}/${await $.session.id()}`
  if (!(await $.fs.exists(folder))) return
  const hours = (await $.fs.list(folder)).map(entry => entry.name).sort()
  let records: Record<string, any>[] = []
  for (const hour of hours.reverse()) {
    const lines = (await $.fs.read(`${folder}/${hour}`)).split('\n')
    records = [
      ...lines.filter(line => line !== '').map(line => JSON.parse(line)),
      ...records,
    ]
    const i = records.map(entry => entry.event).lastIndexOf('verdict')
    if (i === -1) continue
    const verdict = records[i]!
    const end =
      verdict.kind === 'Compacting'
        ? records
            .slice(i + 1)
            .find(entry => entry.event === 'compaction' && entry.phase === 'end')
        : undefined
    const failure = end?.reason ?? end?.error ?? end?.skip
    const isCompacted = end !== undefined && !failure
    const cost = isCompacted ? compactionCost(verdict.tokens, verdict.figures) : NaN
    return {
      kind: end === undefined ? verdict.kind : failure ? "Didn't compact" : 'Compacted',
      reason: failure ?? verdict.reason,
      tokens: verdict.tokens,
      idleMinutes: verdict.idle_minutes,
      beta: verdict.answer?.beta,
      betaThreshold: verdict.beta_threshold,
      agoMs: now - Date.parse(verdict.t),
      // A record without a price leaves the cost out.
      cost: Number.isFinite(cost) ? cost : undefined,
    }
  }
}

// Whether sparkjoy has said what it does, in `$.store`: once on a machine, at
// the first session a person starts after installing it.
const WELCOMED = 'welcomed'

// Says once what sparkjoy does and when it first acts, since its first verdict
// can be hours of work away, or never come (`inactive`), and a user who sees
// nothing happen takes it for broken.
async function welcome($: EngineInterface, settings: Settings, watch: Watch) {
  try {
    if (settings.mode === 'off' || (await $.store.get(WELCOMED)) !== undefined) return
    const status = await readStatus($, settings, watch)
    const how = '/sparkjoy shows where a session stands.'
    const does =
      settings.mode === 'on'
        ? 'and compacts when the model says to'
        : 'and shows each verdict without compacting'
    const why = inactive(status)
    $.ui.log(
      why !== undefined
        ? `sparkjoy is installed, but inactive here: it ${why}. ${how}`
        : `sparkjoy is ${MODES[settings.mode].state}. It asks the model whether to compact ${startsClause(status)}, ${does}. ${how}`,
    )
    await $.store.set(WELCOMED, true)
  } catch (error) {
    $.ui.log(`Welcoming failed: ${error}`, { to: 'debug' })
  }
}

// When sparkjoy last asked GitHub for a newer commit, in `$.store`, as
// milliseconds since the epoch. A request that fails is not tried again until
// the next day either.
const UPDATE_CHECK = 'update-check'

const DAY = 24 * 60 * 60_000

// Says when a newer sparkjoy is out that Claude Code won't install on its own,
// once a day. Claude Code leaves auto-update off by default for a marketplace
// added from GitHub, so an installation with auto-update off stays at the
// commit it was installed at
// (https://code.claude.com/docs/en/plugins/loading.md, "When auto-update runs").
// When an interactive session starts on such an install, sparkjoy asks GitHub
// for the first commit on the default branch that the installed commit lacks;
// if it is at least a day old, it logs a notice with the update command. Two
// sessions starting within a few milliseconds can both ask, as `$.store` has no
// write that only one can win.
async function checkForUpdate($: EngineInterface) {
  try {
    const installation = installationOf($.plugin.root)
    if (installation === null || (await isQuiet($))) return
    if (!(await isUpdatedByHand($, installation))) return
    const now = await $.clock.now()
    const asked = await $.store.get(UPDATE_CHECK)
    if (typeof asked === 'number' && now - asked < DAY) return
    await $.store.set(UPDATE_CHECK, now)
    const since = await firstNewerCommit($, installation.commit)
    if (since === null) return
    const days = Math.floor((now - since) / DAY)
    if (days === 0) return
    $.ui.log(
      `This version is ${days === 1 ? '1 day' : `${days} days`} out of date. /plugin marketplace update ${installation.marketplace} updates it. To keep it up to date, ask Claude to turn on auto-update for sparkjoy.`,
    )
  } catch (error) {
    $.ui.log(`Checking for a newer version failed: ${error}`, { to: 'debug' })
  }
}

// Whether the user has told Claude Code not to look for updates
// (DISABLE_UPDATES, DISABLE_AUTOUPDATER) or not to make requests it doesn't need
// (CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC). Claude Code reads the last as set
// at any value; sparkjoy reads all three that way.
async function isQuiet($: EngineInterface) {
  return Boolean(
    (await $.env.get('DISABLE_UPDATES')) ||
    (await $.env.get('DISABLE_AUTOUPDATER')) ||
    (await $.env.get('CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC')),
  )
}

// Whether the installation comes from sparkjoy's own marketplace on its default
// branch, with auto-update off where the user can turn it on. Claude Code takes
// `autoUpdate` from the marketplace's entry in the settings, then from its entry
// in known_marketplaces.json, which the item in /plugin writes, and otherwise
// leaves it off (https://code.claude.com/docs/en/plugins/loading.md, "Which
// marketplaces and plugins auto-update"). It is false where Claude Code may
// install a commit other than the default branch's: a marketplace from another
// repository, such as a fork or a mirror, or one that names a branch or tag. It
// is false too where managed settings or `--settings` set `autoUpdate`, which
// /plugin can't change.
async function isUpdatedByHand(
  $: EngineInterface,
  { plugins, marketplace }: Installation,
) {
  const entry = (marketplaces: unknown) =>
    (marketplaces as Record<string, MarketplaceEntry> | undefined)?.[marketplace]
  const autoUpdate = (e: MarketplaceEntry) =>
    typeof e?.autoUpdate === 'boolean' ? e.autoUpdate : undefined
  for (const source of ['policy', 'flag'] as const) {
    const settings = await $.settings.read({ source })
    if (autoUpdate(entry(settings.extraKnownMarketplaces)) !== undefined) return false
  }
  const declared = entry(await $.settings.read({ key: 'extraKnownMarketplaces' }))
  const known = entry(JSON.parse(await $.fs.read(`${plugins}/known_marketplaces.json`)))
  return (
    isOwnRepository(known?.source) &&
    (declared === undefined || isOwnRepository(declared.source)) &&
    !(autoUpdate(declared) ?? autoUpdate(known) ?? false)
  )
}

// When the first commit on the repository's default branch that `commit` lacks
// was made, in milliseconds since the epoch. Null when it lacks none. GitHub's
// API refuses a request with no User-Agent, and it lists a comparison's commits
// oldest first, so a page of one holds the first.
async function firstNewerCommit($: EngineInterface, commit: string) {
  const response = await $.http.fetch(
    `https://api.github.com/repos/${REPOSITORY}/compare/${commit}...HEAD?per_page=1`,
    { headers: { accept: 'application/vnd.github+json', 'user-agent': 'sparkjoy' } },
  )
  if (!response.ok)
    throw new Error(
      `GitHub answered ${response.status}: ${response.text.slice(0, 200)}`,
    )
  const { commits } = JSON.parse(response.text) as {
    commits: { commit: { committer: { date: string } } }[]
  }
  const first = commits[0]
  return first === undefined ? null : Date.parse(first.commit.committer.date)
}
