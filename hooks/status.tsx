// What `/sparkjoy` says bare: the status it reports (`Status`,
// types/index.d.ts) as text, which the model reads and the bug report draws
// from (`statusText`), and as the row the person sees in its place
// (`drawStatus`).
//
// The row answers where the session stands: whether sparkjoy is on, a list of
// the sizes of context from which it does more, with the session among them,
// and the latest verdict. It leaves what a person rarely asks for to the text,
// where the model can answer from it: the figures the report fitted, the
// settings at their defaults and how to change them.

import type { Color, EngineInterface } from 'claude-code'
import type { Figure, Last, Status } from '../types'
import {
  askedAt,
  excerpt,
  formatStatusLines,
  MODES,
  thousands,
  verdictLine,
  WINDOW,
} from './decision'

// What `/sparkjoy` takes after its name, in the order its hint lists them.
export const WORDS = ['on', 'classify', 'off', 'report', 'bug'] as const

// Where the settings file holds sparkjoy's settings.
export const OPTIONS =
  'under pluginConfigs["sparkjoy@sparkjoy"].options in ~/.claude/settings.json'

// How to change the settings, the last line of the text. Outside a terminal,
// neither `/sparkjoy` nor /config can.
export function how({ isTerminal }: Status) {
  return isTerminal
    ? '/sparkjoy on lets the model decide when to compact, /sparkjoy classify only shows verdicts, and /sparkjoy off runs no checks. /config sets the bias toward compacting, the mid-turn samples and the instructions.'
    : `To change its settings here, ask Claude to set mode (on, classify or off), compact_bias, samples_per_million or instructions ${OPTIONS}.`
}

// The status's lines of text, quoting the user's instructions whole where
// `isWhole`, as formatStatusLines says, then the mid-turn samples where they
// aren't the default (`samplesLines`), then what the report fitted.
export function statusText(status: Status, isWhole = false) {
  return [
    ...formatStatusLines(
      status.settings,
      status,
      sessionLines(status),
      isWhole,
      inactive(status),
    ),
    ...samplesLines(status.settings),
    fittedLine(status),
  ]
}

// What the user's `samples_per_million` sets, said only where it isn't the
// default of 1. Pi samples nothing, so this is the Claude Code status's alone.
function samplesLines({ mode, samples_per_million: n }: Status['settings']) {
  if (n === 1) return []
  return [
    n === 0
      ? 'It samples nothing inside turns, as your mid-turn samples of 0 set.'
      : `${mode === 'off' ? 'When on, inside' : 'Inside'} turns it checks about ${n} times for each 1M tokens the context grows, and logs each verdict without acting on it, as your mid-turn samples of ${n} set.`,
  ]
}

// Why sparkjoy runs no checks in the session, where it runs none though on or
// classifying, as what follows its name: a host with no person at a prompt
// sparkjoy knows of, a window under 1M, or a session that compacts below every
// size sparkjoy checks from. A user there would otherwise see the mod on and
// never see it act.
function inactive(status: Status) {
  const { settings, isInteractive, window, compactsAt } = status
  if (settings.mode === 'off') return
  if (!isInteractive) return 'runs only in a terminal or the desktop app'
  if (window < WINDOW)
    return `needs a 1M context window, and this session's is ${size(window)}`
  const { idleFrom, asksFrom } = starts(status)
  if (compactsAt !== undefined && idleFrom === undefined && asksFrom === undefined)
    return `checks only past ${thousands(compactsAt)}, where this session compacts`
}

// Where sparkjoy starts each check, undefined for one that never comes: the
// turn-end check where it runs at no turn end short of the window, and either
// where the session compacts first.
function starts({ idleFrom, asksFrom, compactsAt }: Status) {
  const comes = (x: number | undefined) =>
    x !== undefined && (compactsAt === undefined || x < compactsAt) ? x : undefined
  return { idleFrom: comes(idleFrom), asksFrom: comes(asksFrom) }
}

// What the text says of the session: its context and where it compacts, at the
// end of which window, then the latest verdict and when sparkjoy asks next;
// nothing where it runs no checks for a reason the first line gives
// (`inactive`).
function sessionLines(status: Status) {
  const { tokens, compactsAt, last } = status
  if (inactive(status) !== undefined) return []
  const end =
    compactsAt === undefined
      ? ", and Claude Code's automatic compaction is off for it."
      : ` and compacts at ${thousands(compactsAt)}, the end of ${autoCompactWindow(status) ?? 'its context window'}.`
  const { idle, turn, isLive, isTurnFirst } = when(status)
  const next = [
    ...(idle === undefined ? [] : [`its idle check ${idle}`]),
    ...(turn === undefined ? [] : [`its turn-end check ${turn}`]),
  ]
  return [
    `This session holds about ${thousands(tokens)} tokens${end}`,
    last === undefined
      ? 'sparkjoy has run no checks in this session yet.'
      : `sparkjoy's latest verdict, ${ago(last.agoMs)}: "${lastLine(last)}"${last.cost === undefined ? '' : `. The cost model puts that compaction at ${dollars(last.cost)}, counting the cache write of the context after it.`}`,
    ...(isLive && next.length > 0
      ? [`Next, sparkjoy runs ${(isTurnFirst ? next.reverse() : next).join(', and ')}.`]
      : []),
  ]
}

// Claude Code's auto-compact window, where the session compacts at its end and
// it is smaller than the model's window, as where the user set a smaller one,
// or sparkjoy, off or classifying, leaves the one an account or experiment
// set. Otherwise the session compacts at the end of its context window.
function autoCompactWindow({ window, compactsAt, autoWindow }: Status) {
  if (compactsAt !== undefined && autoWindow < window)
    return `Claude Code's ${thousands(autoWindow)} auto-compact window`
}

// The text's line of what `/sparkjoy report` measured in the user's sessions and
// the cost model takes, and when it saved it: a clause for each group of the
// figures the report measures together, where the report fitted all of it. The
// prices the report saves are the list prices of the model the sessions used,
// which it leaves out.
function fittedLine({ figures: f, fitted, fitAgoMs }: Status) {
  const share = (x: number) => `${Math.round(100 * x)}%`
  const groups: [Figure[], string][] = [
    [['SUMMARY'], `compactions output ${count(f.SUMMARY)}`],
    [
      ['K', 'P'],
      `compactions leave ${count(f.K)}, ${count(f.P)} of it system prompt and tools`,
    ],
    [['G'], `requests add ${count(f.G)} to the context`],
    [['OUT', 'IN'], `requests output ${count(f.OUT)} and read ${count(f.IN)} uncached`],
    [['READ'], `cache expiries add ${share(f.READ - 1)} to the context’s cost`],
    [
      ['LAPSED', 'ENDED'],
      `you return to ${share(f.LAPSED)} of idle sessions after their cache expires, and never to ${share(f.ENDED)}`,
    ],
  ]
  const said = groups
    .filter(([names]) => names.every(name => fitted.includes(name)))
    .map(([, clause]) => clause)
  if (said.length === 0)
    return "Its cost model takes sparkjoy's default figures, which /sparkjoy report fits to your sessions."
  const when = fitAgoMs === undefined ? '' : ` ${ago(fitAgoMs)}`
  return `Its cost model takes figures /sparkjoy report fitted to your sessions${when}: ${said.join('; ')}.`
}

// When sparkjoy runs each of its checks, as the text says it: the idle check in
// the minutes left before it is due, or from where it starts checking idle
// sessions and how far off that is; the turn-end check at the next turn end, or
// from where it first runs and how far off that is. Where it runs none (`isLive`
// false), as while off, only where each starts. `isTurnFirst` where the turn-end
// check comes first.
function when(status: Status) {
  const { settings, tokens, idleInMs } = status
  const { idleFrom, asksFrom } = starts(status)
  const isLive = settings.mode !== 'off' && inactive(status) === undefined
  const from = (x: number) =>
    `from ${thousands(x)}${isLive && tokens < x ? ` (${thousands(x - tokens)} away)` : ''}`
  const idle =
    idleFrom === undefined
      ? undefined
      : isLive && idleInMs !== undefined
        ? `in ${minutes(idleInMs)} if the session stays idle`
        : isLive && tokens >= idleFrom
          ? `${from(idleFrom)}, once the session sits idle after a turn`
          : from(idleFrom)
  const isTurnFirst = isLive && asksFrom !== undefined && tokens >= asksFrom
  const turn =
    asksFrom === undefined
      ? undefined
      : isTurnFirst
        ? 'at the next turn end'
        : from(asksFrom)
  return { idle, turn, isLive, isTurnFirst }
}

// The row's first line: a mark, the mode, and what sparkjoy does in it, in theme
// keys' colors, so they follow the person's theme.
const LOOKS = {
  on: { mark: '●', color: 'success', does: 'lets the model decide when to compact' },
  classify: {
    mark: '◐',
    color: 'suggestion',
    does: 'shows verdicts and compacts nothing',
  },
  off: { mark: '○', color: 'inactive', does: 'runs no checks until /sparkjoy on' },
} as const

// The kinds of verdict drawn in a color; any other is drawn plain.
const KINDS: Record<string, Color> = {
  Compacted: 'success',
  'Dropped the verdict': 'inactive',
  'No verdict': 'warning',
  "Didn't compact": 'warning',
  Failed: 'error',
  'Unreadable verdict': 'error',
}

// The row `/sparkjoy` draws in place of its text, `ui` the resolved elements of
// the surface drawing it (`$.ui.resolve(e)`). Boxes of a set width align its
// columns, since the desktop app's text isn't monospaced.
export function drawStatus(
  ui: ReturnType<EngineInterface['ui']['resolve']>,
  status: Status,
) {
  const { Box, Text } = ui
  const { settings, tokens, compactsAt, last, idleInMs } = status
  const why = inactive(status)
  const look = LOOKS[settings.mode]
  const heading = (mark: string, color: Color, state: string, does: string) => (
    <Text>
      <Text color={color} bold>
        {mark} sparkjoy {state}
      </Text>
      <Text dimColor> · {does}</Text>
    </Text>
  )
  if (why !== undefined)
    return <Box paddingLeft={2}>{heading('○', 'inactive', 'inactive', why)}</Box>

  // The sizes from which sparkjoy does more, smallest first, with the session
  // where it stands among them. While off, only where the session compacts.
  const { idleFrom, asksFrom } =
    settings.mode === 'off' ? ({} as Partial<Status>) : starts(status)
  const sizes = [
    {
      at: idleFrom,
      what: 'checks whether to compact when the session sits idle',
      next: idleInMs === undefined ? '' : `, next in ${minutes(idleInMs)}`,
    },
    { at: asksFrom, what: 'checks whether to compact when a turn ends' },
    { at: tokens, what: 'this session now', isNow: true },
    {
      at: compactsAt,
      what: `the end of ${autoCompactWindow(status) ?? 'the context window'}, where the session compacts`,
    },
  ]
    .filter((size): size is typeof size & { at: number } => size.at !== undefined)
    .sort((a, b) => a.at - b.at)

  const isDefault = status.fitted.length === 0 && settings.mode !== 'off'
  const { compact_bias: bias, samples_per_million: samples, instructions } = settings
  const changed = [
    ...(bias === 0 ? [] : [`bias toward compacting ${bias}`]),
    ...(samples === 1 ? [] : [`mid-turn samples ${samples}`]),
    ...(instructions ? [`instructions “${excerpt(instructions)}”`] : []),
  ].join(' · ')

  return (
    <Box flexDirection="column" paddingLeft={2} rowGap={1}>
      {heading(look.mark, look.color, MODES[settings.mode].state, look.does)}
      <Box flexDirection="column">
        {sizes.map(({ at, what, next, isNow }) => (
          <Box flexDirection="row" alignItems="flex-start">
            <Box width={2} flexShrink={0}>
              {isNow ? (
                <Text bold>→</Text>
              ) : at <= tokens ? (
                <Text color={look.color}>●</Text>
              ) : (
                <Text color="inactive">○</Text>
              )}
            </Box>
            <Box width={5} flexShrink={0} justifyContent="flex-end">
              <Text bold={isNow}>{thousands(at)}</Text>
            </Box>
            <Box paddingLeft={2} flexShrink={1}>
              <Text bold={isNow}>
                {what}
                {next && <Text dimColor>{next}</Text>}
              </Text>
            </Box>
          </Box>
        ))}
      </Box>
      {last && (
        <Box flexDirection="column">
          <Text>
            <Text dimColor>Latest check · </Text>
            <Text color={KINDS[last.kind] ?? 'text'} bold>
              {last.kind}
            </Text>
            {last.tokens !== undefined &&
              ` at ${askedAt(last.tokens, last.idleMinutes)}`}
            <Text dimColor>
              {' '}
              · {ago(last.agoMs)}
              {last.cost !== undefined && ` · cost about ${dollars(last.cost)}`}
            </Text>
          </Text>
          <Text>{last.reason}</Text>
        </Box>
      )}
      {(isDefault || changed !== '') && (
        <Box flexDirection="column">
          {changed !== '' && <Text dimColor>Your settings: {changed}</Text>}
          {isDefault && (
            <Text dimColor>
              These sizes are defaults. /sparkjoy report fits them to your sessions.
            </Text>
          )}
        </Box>
      )}
    </Box>
  )
}

// A verdict as text, matching its line in the transcript (`verdictLine`).
function lastLine({ kind, reason, tokens, idleMinutes, beta, betaThreshold }: Last) {
  return tokens === undefined
    ? `${kind}: ${reason}`
    : verdictLine(
        kind,
        { at: askedAt(tokens, idleMinutes), betaThreshold },
        '',
        reason,
        { beta },
      )
}

function ago(ms: number) {
  const m = Math.round(ms / 60_000)
  if (m < 1) return 'just now'
  if (m < 60) return `${m} min ago`
  const hours = Math.round(m / 60)
  return hours < 48 ? `${hours} h ago` : `${Math.round(hours / 24)} days ago`
}

// A count of tokens: 142k, 6.9k, 741.
function count(tokens: number) {
  if (tokens >= 10_000) return thousands(tokens)
  if (tokens >= 1_000) return `${Number((tokens / 1000).toFixed(1))}k`
  return `${Math.round(tokens)}`
}

// Dollars, to the cent where they have any: $1, $0.20, $1.02.
function dollars(usd: number) {
  const cents = Math.round(usd * 100)
  return cents % 100 === 0 ? `$${cents / 100}` : `$${(cents / 100).toFixed(2)}`
}

function minutes(ms: number) {
  return `${Math.max(1, Math.round(ms / 60_000))} min`
}

// A window in tokens: 1M, or 200k.
function size(tokens: number) {
  return tokens % 1_000_000 === 0 ? `${tokens / 1_000_000}M` : thousands(tokens)
}
