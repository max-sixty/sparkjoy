// Compacts the conversation where the work ahead stops needing most of it,
// rather than only where the context fills.
//
// After each main-loop turn that answered with the context where the cost
// model's threshold for the share is above 0, where compacting can first be
// worthwhile (`turnEnd`), so from 318k with sparkjoy's own figures, the
// session's own model judges, over its prompt-cached
// transcript (`$.model.fork`), whether to compact, weighing what a compaction
// costs against the parts of the transcript the work ahead no longer needs, and
// the mod compacts if it says to. A session left idle where compacting one can
// first be worthwhile or past it (`idleStart`), so from 166k with sparkjoy's
// own figures, is asked again just before its prompt cache lapses, whether the
// cache lives an hour or five minutes, told that the next request would
// otherwise write the whole context to the cache again. Each decision shows in the transcript as a
// dim line the model never reads, so a session that stays large says why.
//
// While on, the mod holds off Claude Code's automatic compactions of the main
// conversation where it decides instead, through a `session.compact` hook. It
// holds off Claude Code's idle compaction in an idle session it asks about
// itself. Where an account or experiment shrank the window, as 2.1.334's 400k
// window for 1M models does, so that Claude Code compacts at 367k, it holds off
// the compactions within a turn up to the end of the model's whole context
// window, 967k (`autoCompaction`). There the session still compacts a context
// the judge keeps, or one that fills within a turn. A window the user set
// stands, as do subagents' compactions, which the mod can't judge. `/sparkjoy`
// states where the session will compact, and at the end of which window
// (`windowEnd`), and the log records it at each turn end and with each verdict.
// Where Claude Code compacts without passing the compaction to the mod, as on
// Team and Enterprise plans, the mod says so once (`tellUnheard`).
//
// The judge is the session's model over the whole transcript rather than a
// small model over the last reply: which parts the work ahead still needs
// depends on the work, and the fork reads it from cache. The question asks the
// judge whether compacting now would likely lead to a mistake and what share
// of the context the work ahead needs, states the cost model's threshold for
// the share at the context it holds. Its figures
// are the user's own once `/sparkjoy report` has fitted them. The mod runs
// only where a person is at the prompt: a `-p` run or an SDK host keeps the
// engine's own compaction, so sparkjoy never adds a judge's request to a
// script's cost or changes its conversation.
//
// The user's settings (`userConfig` in .claude-plugin/plugin.json) set the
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
  ContextWindowSource,
  EngineInterface,
  ModelUsage,
  Register,
  SessionCompactInput,
  SessionMessage,
  TurnCompleteInput,
} from 'claude-code'
import type { Last, Status } from '../types'
import {
  type Ask,
  askedAt,
  betaThreshold,
  classifyVerdict,
  compactionCost,
  firstAsked,
  IDLE_MS,
  idleStart,
  LATE_MS,
  type Miss,
  missing as missingCache,
  MODES,
  question,
  resolveFigures,
  type Settings,
  settingsOf,
  thousands,
  turnEnd,
  verdictLine,
  WINDOW,
} from './decision'
import { drawStatus, HOW, statusText, WORDS } from './status'
import { checkForUpdate, installOf } from './update'

// Set while this process compacts. `$.state` outlives a reload of the mod but
// not the process, so a reload that finds a compaction announced leaves it to
// the copy already making it.
const COMPACTING = { plugin: 'sparkjoy', key: 'compacting' } as const

// The latest of `/sparkjoy`'s answers, each with the status it reports, which
// its row draws (`drawStatus`). A row whose answer isn't among them, as after
// Claude Code restarts, shows the answer's text.
const STATUSES = { plugin: 'sparkjoy', key: 'statuses' } as const

// Who set a compaction window smaller than the model's, which the mod
// replaces with the model's whole window while on (`ContextWindowSource`):
// Claude Code's account (`clientdata`) or an experiment. A window the user set
// with `/autocompact` (`settings`) or CLAUDE_CODE_AUTO_COMPACT_WINDOW (`env`)
// stands.
const IMPOSED: ReadonlySet<ContextWindowSource> = new Set(['clientdata', 'experiment'])

// Set in `$.store`, which outlives the session, once one of Claude Code's
// automatic compactions reaches the mod's `session.compact` hook. Where
// cc-plugin-sec-default@builtin is seated, for organization accounts such as
// Team and Enterprise plans and on machines whose managed settings seat it,
// Claude Code passes that event by every user plugin. There the mod can't hold
// Claude Code's compaction off, and `/sparkjoy` and the log state Claude Code's
// threshold. Only such a compaction reaching the hook tells the mod which case
// it is in, so until one does, such as Claude Code's first at its threshold,
// they state that threshold too. The flag stands for every account on the
// machine, since Claude Code tells a user's plugin nothing of the account
// (`$.session.identity`), so a switch to an account where sec-default is seated
// leaves them stating 967k where the session compacts at 367k.
const HEARS = 'hears-compactions'

// Set in `$.store` once the mod has told the person that Claude Code compacted
// the conversation without passing the compaction to the mod (`tellUnheard`),
// so that it says so once on the machine; `/sparkjoy` and `/sparkjoy report`
// keep the advice.
const TOLD = 'told-unheard'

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
// in a file a session and a day, `<LOG>/<session>/<day>.jsonl`, the day in
// UTC. A record's `event` says what it reports:
//
// - `session.start`: the settings the mod runs with, at each start or reload.
//   Its `auto_compact_*` fields can predate the window an account sets, which
//   Claude Code applies once the session is under way.
// - `turn.complete`: each main-loop turn's end, with its usage, the context's
//   size (null before Claude Code has measured it, as right after a
//   compaction), where the main conversation compacts as `/sparkjoy` states it
//   (`compacts_at`, null where Claude Code's automatic compaction is off or
//   can't be read, as right after a compaction), the context below which the
//   mod holds Claude Code's compactions off within a turn, where Claude Code
//   passes them to it (`holds_below`, null where it holds none off or can't
//   read where the session compacts), whether Claude Code compacted the
//   conversation during it without passing the compaction to the mod
//   (`unheard_compaction`, `turn.step`), where the mod asks an idle session
//   from (`idle_from`, null where it asks none), how many of Claude Code's
//   compactions the mod held off during it, by trigger (`holds`), the wait the
//   mod set before its idle question (`idle_wait_minutes`, null for none), and
//   why it asked nothing (`skipped`, null where it asked).
// - `idle`: each idle question's wait ending, and why it asked nothing.
// - `verdict`: each question's answer, with what the transcript's line drops:
//   the figures the question took, at a turn end the share threshold it
//   stated (`share_threshold`) and the context window that threshold took
//   (`window`), the model's whole answer, with its
//   mistake_likely and relevant_share there, and what its fork read. Its `kind`
//   is the line's word for the verdict, and one without `usage` was reached
//   with no request. At a turn end it also has the β below which the cost
//   model compacts there (`beta_threshold`), which the line sets beside the β
//   of an answer that gives one.
// - `compaction`: the start and end of each compaction the mod makes, which
//   model/fit.py tells from another by the time between them. Its end carries
//   `error` where the engine refused it, or `skip` where a hook held it off.
// - `session.compact`: each compaction that reaches the mod's hook, Claude
//   Code's automatic one, a subagent's, a typed `/compact` or a plugin's,
//   whether it came between turns (`between_turns`), as Claude Code's idle
//   compaction does, whether the mod held it off (`held`), and what it came to,
//   or the error it failed with. Claude Code asks again before each request, so
//   of the holds of each trigger within a turn only the first has a record of
//   its own, and the turn's record counts them all.
// - `session.end`: each end, with its reason.
//
// `$.fs` writes only whole files, so each record reads its file and writes it
// back a line longer, one record at a time; a day's records stay under the 4
// MiB a read returns.
const LOG = 'log'

// sparkjoy's data folder, ${CLAUDE_PLUGIN_DATA}, which Claude Code keeps across
// updates and deletes with the plugin. Rejects where it can't be made.
async function dataDir($: EngineInterface) {
  return (await $.process.hookEnv()).CLAUDE_PLUGIN_DATA
}

// What a record says beside when, which session, which release, where
// Claude Code's threshold stands (`auto_compact_threshold`, null where
// its automatic compaction is off), which a compaction the mod holds off no
// longer shows, and the auto-compact window it lies in
// (`auto_compact_window`).
type Facts = Record<string, unknown>

// The records waiting to be written, in order, since each rewrites the file.
let logging = Promise.resolve()

// Appends a record of `facts` to the session's log, with what held when it was
// asked for rather than when its turn to be written came, such as the session
// a `session.end` record ends. A failure goes to the debug log, since the
// transcript's line already says what happened.
function record($: EngineInterface, facts: Facts) {
  // A read that fails, as one can while a session ends, leaves its field null.
  const optional = <T>(read: Promise<T>) => read.catch(() => undefined)
  const asked = Promise.all([
    $.clock.now(),
    $.session.id(),
    optional($.session.info()),
    optional($.session.version()),
    optional(autoCompaction($)),
  ])
  // Rejects when written, not before.
  asked.catch(() => undefined)
  logging = logging
    .then(async () => {
      const [now, session, info, version, auto] = await asked
      const data = await dataDir($)
      const t = new Date(now).toISOString()
      const path = `${data}/${LOG}/${session}/${t.slice(0, 10)}.jsonl`
      const line = JSON.stringify({
        t,
        session,
        transcript: info?.transcriptPath ?? null,
        version: installOf($.plugin.root)?.commit ?? null,
        claude_code: version?.version ?? null,
        auto_compact_threshold: auto?.threshold ?? null,
        auto_compact_window: auto?.autoWindow ?? null,
        ...facts,
      })
      const before = (await $.fs.exists(path)) ? await $.fs.read(path) : ''
      await $.fs.write(path, `${before}${line}\n`)
    })
    .catch(error => $.ui.log(`Logging failed: ${error}`, { to: 'debug' }))
  return logging
}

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

// Claude Code's compactions the mod held off, counted by trigger.
type Holds = { auto: number; precompute: number }

type Watch = {
  // Whether a person is at the prompt, which the log (LOG) needs.
  isInteractive: boolean
  // Whether the mod asks in this session: it is on or classifying, and a
  // person is at the prompt.
  isActive: boolean
  // Counts what extended or replaced the main conversation: a turn begun, a
  // `/compact`, a /clear or resume. A verdict stands only while the count is
  // the one its turn ended at.
  changes: number
  // Whether this copy of the mod has set HEARS.
  hears: boolean
  // The main-loop turn running, by its id, cleared when that turn completes,
  // so a completion that lands after the next turn's start leaves it set.
  turn?: string
  // How many of Claude Code's compactions the mod has held off since the
  // main-loop turn began, by trigger.
  holds: Holds
  // The idle question the mod set last: while its count of changes stands,
  // the idle session is the mod's to compact.
  idle?: Idle
  // The main conversation's latest request, by its turn and how many messages
  // it carried, cleared when one of Claude Code's compactions reaches the mod.
  step?: { turnId: string; messages: number }
  // The latest main-loop turn in which Claude Code compacted the conversation
  // without passing the compaction to the mod, by its id.
  unheard?: string
}

// An idle question: the count of changes and the context's size at the turn
// end that set it, and when it is due.
type Idle = { changes: number; tokens: number; due: number }

export const register: Register = (on, options) => {
  const settings = settingsOf(options)
  const watch: Watch = {
    isInteractive: false,
    isActive: false,
    changes: 0,
    holds: { auto: 0, precompute: 0 },
    hears: false,
  }

  on('session.start', async ($, e, next) => {
    watch.isInteractive = e.isInteractive
    watch.isActive = settings.mode !== 'off' && e.isInteractive
    const result = await next(e)
    if (e.isInteractive) void record($, { event: 'session.start', settings })
    if (watch.isActive && settings.mode === 'on') $.clock.after(0, () => void resume($))
    if (e.isInteractive) $.clock.after(0, () => void checkForUpdate($))
    await $.command.register(COMMAND)
    return result
  })

  on('command.run', { command: 'sparkjoy' }, ($, e) =>
    command($, e.args, settings, watch),
  )

  on(
    'ui.render',
    { component: 'CommandOutput', props: { command: 'sparkjoy' } },
    async ($, e, next) => {
      // The row's text is the answer's after the plugin's name.
      const { value = [] } = await $.state.get(STATUSES)
      const shown = value.filter(one => e.props.text.endsWith(one.text))
      const status = shown.at(-1)?.status
      return status === undefined ? next(e) : drawStatus($, e, status)
    },
  )

  on('turn.start', ($, e, next) => {
    if (e.agentId === undefined) {
      watch.changes++
      watch.turn = e.turnId
      watch.holds = { auto: 0, precompute: 0 }
    }
    return next(e)
  })

  // A `/compact` typed while the judge runs. An auto-compaction runs inside a
  // turn, which `turn.start` has counted. `session.compact` would name each
  // compaction itself, but it never reaches the mod where
  // cc-plugin-sec-default@builtin is seated (HEARS).
  on('command.run', { command: 'compact' }, ($, e, next) => {
    watch.changes++
    return next(e)
  })

  // Each request of the main conversation carries the conversation so far, so
  // within a turn the count of messages it carries only grows, unless a
  // compaction replaced them with its summary: Claude Code's, as no other can
  // run within a turn. One that reached the mod clears the request before it
  // (`session.compact`), so a count that falls between two requests of a turn
  // shows one that never reached it (HEARS).
  on('turn.step', async function* ($, e, next) {
    if (e.agentId === undefined) {
      const { step } = watch
      if (step?.turnId === e.turnId && e.messageCount < step.messages)
        watch.unheard = e.turnId
      watch.step = { turnId: e.turnId, messages: e.messageCount }
    }
    return yield* next(e)
  })

  // Claude Code's automatic compactions of the main conversation, before a
  // request (`auto`) or ahead of one (`precompute`). While on and asking in a
  // 1M session, the mod holds off, below the limit (`autoCompaction`), those it
  // decides in place of. Between turns, Claude Code compacts only when the
  // session sits idle, and the mod holds that compaction off while its own idle
  // question covers the session (`watch.idle`). Within a turn, or ahead of one,
  // it holds off every compaction where the limit lies past Claude Code's
  // threshold, leaving it to the question at the turn's end. Claude Code asks
  // again before each request and shows the latest skip's reason under the
  // turn. The event doesn't say why Claude Code compacts, so there the mod also
  // holds off the rare compaction Claude Code needs: the one auto mode asks for
  // when its classifier's transcript outgrows the classifier's window, or one
  // where Claude Code counts a context past what the window holds while its
  // estimate (`tokens`) stays below the limit. Any of these that reaches this
  // hook shows that Claude Code lets the mod hold it off (HEARS). Each
  // compaction that reaches it is logged (LOG), with its outcome.
  on('session.compact', async ($, e, next) => {
    if (e.agentId === undefined) watch.step = undefined
    if ((e.trigger === 'auto' || e.trigger === 'precompute') && !watch.hears) {
      watch.hears = true
      await $.store.set(HEARS, true)
    }
    if (!watch.isInteractive) return next(e)
    // A read that fails holds nothing off, and leaves the record's sizes null.
    const auto = await autoCompaction($).catch(() => undefined)
    const held = auto && holds(e, watch, settings, auto)
    const isMain = e.agentId === undefined
    const log = (outcome: Facts) =>
      void record($, {
        event: 'session.compact',
        trigger: e.trigger,
        agent_id: e.agentId,
        // The main conversation's, which a subagent's compaction leaves as
        // they were.
        tokens: isMain ? (auto?.tokens ?? null) : undefined,
        between_turns: isMain ? watch.turn === undefined : undefined,
        limit: auto?.limit ?? null,
        held: held !== undefined,
        ...outcome,
      })
    if (held !== undefined) {
      const trigger = e.trigger === 'precompute' ? 'precompute' : 'auto'
      if (watch.turn === undefined || watch.holds[trigger]++ === 0) log({ skip: held })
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

  on('session.end', ($, e, next) => {
    watch.changes++
    if (watch.isInteractive) void record($, { event: 'session.end', reason: e.reason })
    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    // Counted before the hooks beneath run: the engine can start queued work,
    // such as a notification's turn, while they do.
    const changes = watch.changes
    // Null where the next turn began before this one's end reached the mod.
    const holds = watch.turn === e.turnId ? watch.holds : null
    const isUnheard = watch.unheard === e.turnId
    if (e.agentId === undefined && watch.turn === e.turnId) watch.turn = undefined
    const result = await next(e)
    // The judge runs outside the turn, on a timer of its own, so the turn
    // ends without waiting for it.
    if (watch.isInteractive && e.agentId === undefined) {
      $.clock.after(
        0,
        () => void afterTurn($, settings, watch, changes, e, holds, isUnheard),
      )
    }
    return result
  })
}

// The reason the mod holds off compaction `e`, as Claude Code shows it, or
// undefined where it lets the compaction go ahead (`session.compact`).
function holds(
  e: SessionCompactInput,
  watch: Watch,
  settings: Settings,
  { tokens, window, threshold, limit }: Awaited<ReturnType<typeof autoCompaction>>,
) {
  const isClaudeCodes = e.trigger === 'auto' || e.trigger === 'precompute'
  const isAsking = watch.isActive && settings.mode === 'on' && e.agentId === undefined
  if (!isClaudeCodes || !isAsking) return
  if (window < WINDOW || limit === undefined || tokens >= limit) return
  const isIdle = e.trigger === 'auto' && watch.turn === undefined
  const isDecided = isIdle
    ? watch.idle?.changes === watch.changes
    : holdsBelow(settings, { threshold, limit }) !== undefined
  if (isDecided) return `sparkjoy decides when to compact, below ${thousands(limit)}`
}

// The context below which the mod holds Claude Code's compactions of the main
// conversation off within a turn, where Claude Code passes them to it
// (`holds`): the limit, where the mod is on and the limit lies past Claude
// Code's threshold.
function holdsBelow(
  settings: Settings,
  { threshold, limit }: { threshold?: number; limit?: number },
) {
  return settings.mode === 'on' && limit !== threshold ? limit : undefined
}

// Decides what follows a main-loop turn's end, `turn`, during which the mod
// held off `holds` of Claude Code's compactions, and logs it (LOG): whether to
// ask at the turn end, and whether to ask again once the session has sat idle.
async function afterTurn(
  $: EngineInterface,
  settings: Settings,
  watch: Watch,
  changes: number,
  turn: TurnCompleteInput,
  holds: Holds | null,
  isUnheard: boolean,
) {
  // A line about a conversation that has moved on would land inside the turn
  // now running, so it goes to the debug log.
  const isCurrent = () => watch.changes === changes
  const say = (text: string) =>
    $.ui.log(text, isCurrent() ? undefined : { to: 'debug' })
  try {
    const { context } = await $.session.usage()
    const tokens = context.tokens
    const { figures } = await fitted($)
    const end = await windowEnd($, settings).catch(() => undefined)
    // No later compaction comes past where the conversation compacts on its own.
    const idleFrom = idleStart(
      figures,
      settings.compact_bias,
      end?.at ?? context.window,
    )
    const facts = {
      event: 'turn.complete',
      turn_id: turn.turnId,
      reason: turn.reason,
      duration_ms: turn.durationMs,
      usage: turn.usage,
      tokens: tokens ?? null,
      window: context.window,
      compacts_at: end?.at ?? null,
      holds_below: end?.holdsBelow ?? null,
      unheard_compaction: isUnheard,
      idle_from: idleFrom ?? null,
      holds,
      idle_wait_minutes: null as number | null,
    }
    if (isUnheard && end !== undefined && isCurrent()) await tellUnheard($, end)
    const skip = (why: string) => void record($, { ...facts, skipped: why })
    if (!watch.isActive) return skip('off')
    if (turn.reason !== 'answer') return skip(turn.reason)
    if (tokens === undefined) return skip('no size')
    if (context.window < WINDOW) return skip('window')
    if (!isCurrent()) return skip('moved on')

    // An idle session is asked after a turn whose cache writes all had one
    // lifetime, an hour or five minutes, once it has sat idle for the wait
    // IDLE_MS sets for that lifetime. Claude Code caches for an hour on a
    // subscription, and on an API key or Bedrock where the user opts in;
    // otherwise, under usage credits and behind gateways, it caches for five
    // minutes. A turn that wrote nothing to the cache, wrote for both
    // lifetimes, or whose provider names no lifetime, leaves the session
    // alone. The wait starts at the turn's end, whatever the judge does
    // meanwhile.
    const usage = turn.usage
    const hour = usage?.ephemeral_1h_input_tokens ?? 0
    const fiveMinutes = usage?.ephemeral_5m_input_tokens ?? 0
    const wait =
      hour > 0 && fiveMinutes === 0
        ? IDLE_MS['1h']
        : fiveMinutes > 0 && hour === 0
          ? IDLE_MS['5m']
          : undefined
    if (idleFrom !== undefined && tokens >= idleFrom && wait !== undefined) {
      facts.idle_wait_minutes = wait / 60_000
      const due = (await $.clock.now()) + wait
      const pending = { changes, due, tokens }
      watch.idle = pending
      $.clock.after(
        wait,
        () => void idle($, settings, watch, pending, say, wait / 60_000),
      )
    }
    const { threshold, skipped } = turnEnd(
      tokens,
      figures,
      settings.compact_bias,
      context.window,
    )
    if (skipped !== undefined) return skip(skipped)
    void record($, { ...facts, skipped: null })
    const ask: Ask = {
      at: askedAt(tokens),
      tokens,
      compactsAt: facts.compacts_at ?? undefined,
      figures,
      betaThreshold: betaThreshold(
        tokens,
        figures,
        settings.compact_bias,
        context.window,
      ),
      shareThreshold: threshold,
      window: context.window,
    }
    const prompt = question(
      tokens,
      undefined,
      figures,
      settings.instructions,
      settings.compact_bias,
      'Claude Code',
      context.window,
      ask.shareThreshold,
    )
    // A turn that wrote to the cache left it seconds old, so a question that
    // misses it had a prompt that differed from the turn's, which is a bug. A
    // turn that wrote nothing left nothing to read.
    const miss = (usage?.cache_creation_input_tokens ?? 0) > 0 ? 'bug' : 'plain'
    await judge($, settings, say, async () => isCurrent(), ask, prompt, miss)
  } catch (error) {
    // At a turn end the mod asks nothing about, it only logs, so a failure
    // there is the log's (`record`).
    if (watch.isActive && turn.reason === 'answer') fail($, say, error)
    else $.ui.log(`Logging failed: ${error}`, { to: 'debug' })
  }
}

// Whether nobody has touched the session since the turn that set its idle
// question `pending`: no turn has begun since, and the context is the size it
// was then. After any compaction, the judge's or Claude Code's own idle one,
// the context has no size until the next request.
async function isUntouched($: EngineInterface, watch: Watch, pending: Idle) {
  return (
    watch.changes === pending.changes &&
    (await $.session.usage()).context.tokens === pending.tokens
  )
}

// Asks the session again, now that its prompt cache is about to lapse, where
// nobody has touched it since the turn that set `pending` (`isUntouched`).
// `minutes` is how long it has sat idle.
async function idle(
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
    const skipped =
      (await $.clock.now()) > due + LATE_MS
        ? 'late'
        : !(await stands())
          ? 'moved on'
          : null
    void record($, { event: 'idle', tokens, idle_minutes: minutes, skipped })
    if (skipped !== null) return
    const { figures } = await fitted($)
    const { at: compactsAt } = await windowEnd($, settings)
    const at = askedAt(tokens, minutes)
    const ask: Ask = { at, tokens, compactsAt, idleMinutes: minutes, figures }
    const prompt = question(
      tokens,
      minutes,
      figures,
      settings.instructions,
      settings.compact_bias,
    )
    await judge($, settings, say, stands, ask, prompt, 'idle')
  } catch (error) {
    fail($, say, error)
  }
}

// Asks the session's model whether to compact at `ask`, and compacts if it
// says to and the mod is on. The verdict stands only while `stands` holds once
// the model has answered. `miss` says what the question's line makes of a miss
// of the prompt cache.
async function judge(
  $: EngineInterface,
  { mode, compact_bias: bias }: Settings,
  say: (text: string) => void,
  stands: () => Promise<boolean>,
  ask: Ask,
  prompt: string,
  miss: Miss,
) {
  const answer = await $.model.fork({ prompt })
  // A fork that made no request reports no usage.
  const usage = 'usage' in answer ? answer.usage : undefined
  const missed = usage ? missing(usage, ask.tokens, miss) : ''
  const outcome = classifyVerdict(
    mode,
    answer.isAnswered,
    answer.isAnswered ? answer.text : '',
    answer.isAnswered ? '' : answer.reason,
  )
  // Says what came of the question in one line (`verdictLine`). When the line
  // reports a bug, or the question's miss is one, the line saying how to
  // report it follows. Each
  // line is also recorded in the log (LOG), with the user's bias and what the
  // question's fork answered and read.
  const line = (kind: string, reason: string, isBug = false) => {
    const text = verdictLine(kind, ask, missed, reason, outcome.verdict)
    if (isBug || (missed !== '' && miss === 'bug')) sayBug(say, text)
    else say(text)
    void record($, {
      event: 'verdict',
      kind,
      reason,
      tokens: ask.tokens,
      compacts_at: ask.compactsAt,
      idle_minutes: ask.idleMinutes,
      figures: ask.figures,
      beta_threshold: ask.betaThreshold,
      share_threshold: ask.shareThreshold,
      window: ask.window,
      compact_bias: bias,
      usage,
      missed: missed !== '',
      // The whole answer: at a turn end its mistake_likely and relevant_share,
      // in an idle session `needs_detail`, with `next` and what the mod reads.
      answer: outcome.verdict,
    })
  }
  if (!(await stands())) return line('Dropped the verdict', 'the conversation moved on')
  line(outcome.kind, outcome.reason, outcome.isBug)
  if (outcome.shouldCompact) {
    // `$.session.compact` draws no `/compact` row, so neither the user nor
    // the model reads the compaction as one the user typed. A hook's veto
    // draws its own line.
    await compact($, say, ask)
  }
}

function missing(usage: ModelUsage, tokens: number, miss: Miss) {
  return missingCache(
    {
      input: usage.input_tokens,
      cacheRead: usage.cache_read_input_tokens,
      cacheWrite: usage.cache_creation_input_tokens,
    },
    tokens,
    miss,
  )
}

// A compaction under way, as `$.store` keeps it for the next process: `at`
// names the moment, `tokens` the context then, and `messages` the keys of the
// conversation's messages then (`messageKey`). One an earlier release stored
// has no `tokens`.
type Announcement = { at: string; tokens?: number; messages: string[] }

// Compacts, keeping the announcement in `$.store` under the session's id until
// the compaction settles, for `resume` to finish if the process ends first.
// The flag goes up before the announcement and down after it, so a reload in
// between never finds an announcement unflagged. A reload during the
// compaction stops this copy before it clears either, so the flag stays up
// until the process ends, and the announcement until `resume` clears it.
//
// The engine rejects a compaction while a turn runs, and a turn can begin
// after the caller checked that none had: a queued notification starts one
// some tenths of a second before its `turn.start` reaches this mod. That is no
// bug, since the next turn end asks again, so `say` gives the engine's reason
// without calling it one.
//
// `$.session.compact` takes instructions for the summary, and this passes
// none. The summary is written from the same transcript the judge read, so
// anything the mod could tell it, such as the verdict's `next` or `reason`, is
// the judge's reading of what the summarizer already sees.
//
// The log (LOG) records the compaction's start and end, so model/fit.py tells
// it from another by the time between them; `resumed` marks one a new process
// finishes, `error` one the engine refused, and `skip` one a hook held off,
// which draws its own line.
async function compact(
  $: EngineInterface,
  say: (text: string) => void,
  { at, tokens }: { at: string; tokens?: number },
  resumed = false,
) {
  const key = `compacting:${await $.session.id()}`
  await $.state.set(COMPACTING, true)
  try {
    const announcement: Announcement = { at, tokens, messages: await messageKeys($) }
    await $.store.set(key, announcement)
    void record($, { event: 'compaction', phase: 'start', tokens, resumed })
    const end = await $.session.compact().then(
      result => ({ skip: result.skip }),
      error => {
        say(`Didn't compact at ${at}: ${error}`)
        return { error: `${error}` }
      },
    )
    void record($, { event: 'compaction', phase: 'end', ...end })
  } finally {
    await $.store.delete(key)
    await $.state.set(COMPACTING, false)
  }
}

// Tells the person, once on the machine (TOLD), that Claude Code compacted the
// conversation within a turn without passing the compaction to the mod, where
// the mod would hold such compactions off (`holdsBelow`) but has never heard
// one of Claude Code's (HEARS), and how to let sparkjoy decide. Bare
// `/sparkjoy` gives the same advice under the same conditions (hooks/status.tsx,
// `windowNote`).
async function tellUnheard(
  $: EngineInterface,
  { threshold, holdsBelow, autoWindow }: Awaited<ReturnType<typeof windowEnd>>,
) {
  if (holdsBelow === undefined || threshold === undefined) return
  if ((await $.store.get(HEARS)) === true || (await $.store.get(TOLD)) === true) return
  await $.store.set(TOLD, true)
  const [at, below] = [thousands(threshold), thousands(holdsBelow)]
  $.ui.log(
    `This conversation compacted at ${at}, the end of Claude Code's ${thousands(autoWindow)} auto-compact window, where sparkjoy would have held the compaction off. On Team and Enterprise plans, and on some machines with managed settings, Claude Code doesn't let sparkjoy hold its compactions off. /autocompact 1M moves the end of that window to ${below} for this model, so sparkjoy decides at turn ends before then, and subagents on it then compact at ${below} instead of ${at}. This line shows once; /sparkjoy repeats the advice.`,
  )
}

// Finishes a compaction announced in a process that ended before it settled,
// while every message of the conversation is one it held then. A turn adds
// messages, and so does a compaction, whose summary is a message even where it
// keeps the newest ones. An announcement the conversation has moved past, such
// as one a reload left, is only cleared.
async function resume($: EngineInterface) {
  try {
    const key = `compacting:${await $.session.id()}`
    const announced = (await $.store.get(key)) as Announcement | undefined
    if (announced === undefined || (await $.state.get(COMPACTING)).value) return
    const held = new Set(announced.messages)
    const now = await messageKeys($)
    if (now.length === 0 || !now.every(message => held.has(message)))
      return await $.store.delete(key)
    $.ui.log(
      `Finishing the compaction at ${announced.at}: Claude Code restarted before it landed`,
    )
    await compact($, text => $.ui.log(text), announced, true)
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
  sayBug(say, `Failed: ${error}`)
  void record($, { event: 'verdict', kind: 'Failed', reason: `${error}` })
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
// TODO: key by the id a read naming `last` gives, once every release CI tests
// takes `last`.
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

// Where Claude Code's automatic compaction stands for the main conversation, by
// the breakdown `$.session.usage` estimates without a request. `threshold` is
// where it compacts, at the end of the auto-compact window, absent where
// automatic compaction is off, in which case a context that fills the window
// stops the session. `limit` is where the mod lets it compact while on. Where
// an account or experiment set a smaller window (IMPOSED), that is the end of
// the model's context window, the threshold's margin below the window's size;
// otherwise it is the threshold. 2.1.334's 400k window puts the threshold of a
// 1M model at 367k and its limit at 967k. `autoWindow` is the auto-compact
// window Claude Code applies, whoever set it: the account, an experiment, the
// user or the model. Claude Code's context percentage, in /context and a status
// line, counts against it. `tokens` is Claude Code's estimate of the context
// with what the next request adds, which `context.tokens`, what the last
// request read, leaves out.
async function autoCompaction($: EngineInterface) {
  const { context } = await $.session.usage({ breakdown: 'summary' })
  const {
    autoCompactThreshold: threshold,
    rawMaxTokens,
    autocompactSource,
    totalTokens,
  } = context.breakdown!
  const limit =
    threshold !== undefined && IMPOSED.has(autocompactSource)
      ? context.window - (rawMaxTokens - threshold)
      : threshold
  return {
    tokens: totalTokens,
    window: context.window,
    autoWindow: rawMaxTokens,
    threshold,
    limit,
  }
}

// Where the main conversation compacts (`at`): at the limit, the end of its
// context window, where the mod holds Claude Code's compactions off below it
// (`holdsBelow`) and Claude Code passes them to it (`isHeld`, HEARS); otherwise
// at Claude Code's threshold, the end of its auto-compact window; and nowhere
// where Claude Code's automatic compaction is off.
async function windowEnd($: EngineInterface, settings: Settings) {
  const auto = await autoCompaction($)
  const below = holdsBelow(settings, auto)
  const isHeld = below !== undefined && (await $.store.get(HEARS)) === true
  return {
    ...auto,
    at: isHeld ? auto.limit : auto.threshold,
    holdsBelow: below,
    isHeld,
  }
}

// Read for each question, so a report run mid-session counts from the next one;
// a data folder (`dataDir`) or file that can't be made or read leaves the
// figures at `AUTHOR`'s.
async function fitted($: EngineInterface) {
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
// Claude Code then reloads the mod with it. `report` and `bug` ask the model to
// run the skill of that name, which its frontmatter keeps out of the slash
// menu, so this is the skill's one entry there while the model still runs it
// when the user asks for it in their own words. The bug report's skill is told
// the session's id, which finds its transcript, and the status as text, whose
// settings no one file holds. A prompt submitted while the command's hook runs
// would wait on that hook, so it goes on a timer. Claude Code shows each
// answer's text after the plugin's name, `sparkjoy:`, so no text names it
// again.
async function command(
  $: EngineInterface,
  args: string,
  settings: Settings,
  watch: Watch,
): Promise<CommandRunResult> {
  const word = args.trim().split(/\s+/)[0]
  if (word === '') {
    const shown = await status($, settings, watch)
    const text = [...statusText(shown), HOW].join('\n')
    const { value = [] } = await $.state.get(STATUSES)
    await $.state.set(STATUSES, [...value, { text, status: shown }].slice(-20))
    return { text }
  }
  if (word === 'on' || word === 'classify' || word === 'off') {
    // `$.config` names a plugin's field `<plugin>.<field>`.
    const { deny } = await $.config.set({ key: 'sparkjoy.mode', value: word })
    if (deny) return { text: `Still ${MODES[settings.mode].state}: ${deny}` }
    return { text: MODES[word].set }
  }
  if (word === 'report' || word === 'bug') {
    const context =
      word === 'bug'
        ? ` The session's id is ${await $.session.id()}. /sparkjoy states its settings as:\n${statusText(
            await status($, settings, watch),
            true,
          )
            .map(line => `> ${line}`)
            .join('\n')}`
        : ''
    const text = `The user typed /sparkjoy ${args.trim()}. Run the sparkjoy:${word} skill for them.${context}`
    $.clock.after(
      0,
      () => void $.prompt.submit({ text }).catch(error => $.ui.log(`Failed: ${error}`)),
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

// How the mod stands for `/sparkjoy` (`Status`): its settings, where it asks
// from at a turn end on a 1M window or this session's larger one, and in an
// idle session, with where that comes from, the figures its cost model takes,
// which of them the report fitted and when, the session's context and where it
// compacts, the latest verdict, and when the idle question comes.
async function status($: EngineInterface, settings: Settings, watch: Watch) {
  const { figures, fitted: fit } = await fitted($)
  const savedAt = await fittedAt($)
  const { tokens, window, at, threshold, autoWindow, holdsBelow } = await windowEnd(
    $,
    settings,
  )
  const now = await $.clock.now()
  const pending = watch.idle
  const isDue =
    pending !== undefined && pending.due > now && (await isUntouched($, watch, pending))
  return {
    settings,
    asksFrom: firstAsked(
      () => figures,
      settings.compact_bias,
      Math.max(window, WINDOW),
    ),
    idleFrom: idleStart(figures, settings.compact_bias, at ?? Math.max(window, WINDOW)),
    figures,
    fitted: fit,
    fitAgoMs: savedAt === undefined ? undefined : now - savedAt,
    tokens,
    window,
    compactsAt: at,
    threshold,
    autoWindow,
    holdsBelow,
    // A log that can't be read, as where the data folder can't be made, leaves
    // the verdict out.
    last: await lastVerdict($, now).catch(() => undefined),
    idleInMs: isDue ? pending.due - now : undefined,
  } satisfies Status
}

// The latest verdict in the session's log (LOG), named for what came of it:
// `Compacting` becomes `Compacted`, or `Didn't compact` with the engine's or a
// hook's reason, once its compaction has ended. A compaction is priced with the
// figures its question took, which its record keeps. The session's days are read
// from the latest back until one holds a verdict, so a compaction that ended
// the day after its verdict counts. The records written so far are waited for
// first, so a verdict just given counts.
async function lastVerdict($: EngineInterface, now: number): Promise<Last | undefined> {
  await logging
  const folder = `${await dataDir($)}/${LOG}/${await $.session.id()}`
  if (!(await $.fs.exists(folder))) return
  const days = (await $.fs.list(folder)).map(entry => entry.name).sort()
  let records: Record<string, any>[] = []
  for (const day of days.reverse()) {
    const lines = (await $.fs.read(`${folder}/${day}`)).split('\n')
    records = [
      ...lines.filter(line => line !== '').map(line => JSON.parse(line)),
      ...records,
    ]
    const i = records.map(record => record.event).lastIndexOf('verdict')
    if (i === -1) continue
    const verdict = records[i]!
    const end =
      verdict.kind === 'Compacting'
        ? records
            .slice(i + 1)
            .find(record => record.event === 'compaction' && record.phase === 'end')
        : undefined
    const failure = end?.error ?? end?.skip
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
