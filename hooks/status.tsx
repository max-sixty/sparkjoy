// What `/sparkjoy` says bare: the status it reports (`Status`,
// types/index.d.ts) as text, which the model reads and the bug report draws
// from (`statusText`), and as the row the person sees in its place
// (`drawStatus`).
//
// The row draws the session's context window as a bar. The filled part is the
// session's context, in the color of what sparkjoy does at that size, and a
// tick marks each size from which it does more: a question in an idle session,
// then one at each turn end, then the compaction at the end of the window. A
// legend under the bar says when each comes. Then come the latest verdict and
// what its compaction cost, what the report measured in the user's sessions,
// the settings, and the commands that change them.

import type { Color, EngineInterface, RenderChildren, RenderInput } from 'claude-code'
import type { Figure, Last, Status } from '../types'
import {
  askedAt,
  betaComparison,
  biasShare,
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

// Why sparkjoy runs no checks in the session, where it runs none for a reason
// other than its mode: a host with no person at a prompt sparkjoy knows of, or
// a window under 1M. A user there would otherwise see the mod on and never see it act.
function inactive({ isInteractive, window }: Status) {
  if (!isInteractive)
    return "sparkjoy acts only where Claude Code runs in a terminal or the desktop app, not in the VS Code extension's panel, claude -p or the Agent SDK"
  if (window < WINDOW)
    return `this session's context window is ${size(window)}, and sparkjoy acts only in sessions with a 1M window`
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

// What `/sparkjoy report` measured in the user's sessions and the cost model
// takes, as the text and the row state it: the words around each value, in
// groups of the figures the report measures together, each shown where the
// report fitted all of it. The prices the report saves are the list prices of the
// model the sessions used, which neither states.
type Part = string | { value: string }

function fittedItems({ figures: f, fitted }: Status): Part[][] {
  const v = (value: string) => ({ value })
  const groups: [Figure[], Part[]][] = [
    [['SUMMARY'], ['compactions output ', v(count(f.SUMMARY))]],
    [
      ['K', 'P'],
      [
        'compactions leave ',
        v(count(f.K)),
        ', ',
        v(count(f.P)),
        ' of it system prompt and tools',
      ],
    ],
    [['G'], ['requests add ', v(count(f.G)), ' to the context']],
    [
      ['OUT', 'IN'],
      ['requests output ', v(count(f.OUT)), ' and read ', v(count(f.IN)), ' uncached'],
    ],
    [
      ['READ'],
      [
        'cache expiries add ',
        v(`${Math.round(100 * (f.READ - 1))}%`),
        ' to the context’s cost',
      ],
    ],
    [
      ['LAPSED', 'ENDED'],
      [
        'you return to ',
        v(`${Math.round(100 * f.LAPSED)}%`),
        ' of idle sessions after their cache expires, and never to ',
        v(`${Math.round(100 * f.ENDED)}%`),
      ],
    ],
  ]
  return groups
    .filter(([names]) => names.every(name => fitted.includes(name)))
    .map(([, parts]) => parts)
}

// The text's line of what the report measured, and when it saved it.
function fittedLine(status: Status) {
  const items = fittedItems(status)
  if (items.length === 0)
    return "Its cost model takes sparkjoy's default figures, which /sparkjoy report fits to your sessions."
  const said = items
    .map(parts =>
      parts.map(part => (typeof part === 'string' ? part : part.value)).join(''),
    )
    .join('; ')
  const when = status.fitAgoMs === undefined ? '' : ` ${ago(status.fitAgoMs)}`
  return `Its cost model takes figures /sparkjoy report fitted to your sessions${when}: ${said}.`
}

// When sparkjoy asks each of its questions, as the text's last line about the
// session and the row's legend say it: the idle question in the minutes left
// before it is due, or from where it starts asking idle sessions and how far
// off that is; the turn-end question at the next turn end, or from where it
// first asks and how far off that is. Where it asks nothing (`isLive` false),
// as while off, only where each starts. A question is undefined where it never
// comes: the turn-end question where it asks at no turn end short of the
// window, and either where the session compacts first. `isTurnFirst` where the
// turn-end question comes first.
function when(status: Status) {
  const { settings, idleFrom, asksFrom, tokens, compactsAt, idleInMs } = status
  const isLive = settings.mode !== 'off' && inactive(status) === undefined
  const comes = (x: number | undefined): x is number =>
    x !== undefined && (compactsAt === undefined || x < compactsAt)
  const from = (x: number) =>
    `from ${thousands(x)}${isLive && tokens < x ? ` (${thousands(x - tokens)} away)` : ''}`
  const idle = !comes(idleFrom)
    ? undefined
    : isLive && idleInMs !== undefined
      ? `in ${minutes(idleInMs)} if the session stays idle`
      : isLive && tokens >= idleFrom
        ? `${from(idleFrom)}, once the session sits idle after a turn`
        : from(idleFrom)
  const isTurnFirst = isLive && comes(asksFrom) && tokens >= asksFrom
  const turn = !comes(asksFrom)
    ? undefined
    : isTurnFirst
      ? 'at the next turn end'
      : from(asksFrom)
  return { idle, turn, isLive, isTurnFirst }
}

// What sparkjoy does at each size of context, which the bar's fill and ticks
// show in these theme keys' colors, so they follow the person's theme. Green
// is sparkjoy acting, at each turn end and in the mode `on`.
const ZONES = {
  idle: 'suggestion',
  turn: 'success',
  end: 'warning',
} as const

type Zone = keyof typeof ZONES

// The color of the bar's empty part, and of what sparkjoy doesn't do.
const MUTED = 'inactive'

const LOOKS = {
  on: { mark: '●', color: 'success', does: 'lets the model decide when to compact' },
  classify: {
    mark: '◐',
    color: 'suggestion',
    does: 'shows verdicts and compacts nothing',
  },
  off: { mark: '○', color: MUTED, does: 'runs no checks and compacts nothing' },
} as const

// The kinds of verdict drawn in a color, which a failure is; any other is
// drawn plain.
const KINDS: Record<string, Color> = {
  'Dropped the verdict': MUTED,
  'No verdict': 'warning',
  "Didn't compact": 'warning',
  Failed: 'error',
  'Unreadable verdict': 'error',
}

// The row's indent, under the command as the text's row is, and the width of
// the labels down its left.
const INDENT = 2
const LABEL = 10

// The cell that ends the bar's filled part, by the eighths of it filled.
const EIGHTHS = ['', '▏', '▎', '▍', '▌', '▋', '▊', '▉', '█']

// The row `/sparkjoy` draws in place of its text, `e` the row's drawing and
// `ui` its resolved elements (`$.ui.resolve(e)`).
export function drawStatus(
  ui: ReturnType<EngineInterface['ui']['resolve']>,
  e: RenderInput<'CommandOutput'>,
  status: Status,
) {
  const { Box, Text } = ui
  const { settings, idleFrom, asksFrom, tokens, window } = status
  const { compactsAt, last, fitAgoMs } = status
  const { idle, turn } = when(status)
  const fits = fittedItems(status)
  const look = LOOKS[settings.mode]
  const why = inactive(status)
  const isActing = why === undefined
  const does =
    isActing || settings.mode === 'off'
      ? look.does
      : status.isInteractive
        ? `inactive in this ${size(window)} session`
        : 'inactive outside a terminal and the desktop app'
  // What sparkjoy does from a context of `x`, and its color: none where it
  // does nothing there, as while off, but for the compaction at the end of
  // the context window.
  const zone = (x: number): Zone | undefined =>
    compactsAt !== undefined && x >= compactsAt
      ? 'end'
      : !isActing
        ? undefined
        : asksFrom !== undefined && x >= asksFrom
          ? 'turn'
          : idleFrom !== undefined && x >= idleFrom
            ? 'idle'
            : undefined
  const tint = (z: Zone | undefined) =>
    z === undefined || (settings.mode === 'off' && z !== 'end') ? undefined : ZONES[z]

  const scale = `${thousands(tokens)} of ${size(window)}`
  const columns = e.viewport?.columns ?? 80
  const width = Math.max(10, Math.min(80, columns - INDENT - LABEL - scale.length - 2))
  const cellOf = (x: number) => Math.min(width - 1, Math.floor((x / window) * width))
  const ticks = new Map<number, Zone>()
  if (isActing && idle !== undefined) ticks.set(cellOf(idleFrom!), 'idle')
  if (isActing && turn !== undefined) ticks.set(cellOf(asksFrom!), 'turn')
  if (compactsAt !== undefined) ticks.set(cellOf(compactsAt), 'end')
  const filled = (Math.min(tokens, window) / window) * width
  const full = Math.floor(filled)
  const tip = EIGHTHS[Math.round((filled - full) * 8)]!
  const fill = tint(zone(tokens)) ?? 'text'
  const cells = Array.from({ length: width }, (_, i) => {
    const tick = ticks.get(i)
    if (tick !== undefined) return { glyph: '┃', color: tint(tick) ?? MUTED }
    if (i < full || (i === full && tip !== ''))
      return { glyph: i < full ? '█' : tip, color: fill }
    return { glyph: '░', color: MUTED }
  })
  // Runs of cells of one color, each one Text.
  const runs: { text: string; color: Color }[] = []
  for (const cell of cells) {
    const run = runs.at(-1)
    if (run?.color === cell.color) run.text += cell.glyph
    else runs.push({ text: cell.glyph, color: cell.color })
  }

  const row = (label: string, body: RenderChildren) => (
    <Box flexDirection="row" alignItems="flex-start">
      <Box width={LABEL} flexShrink={0}>
        <Text dimColor>{label}</Text>
      </Box>
      <Box flexDirection="column" flexGrow={1} flexShrink={1}>
        {body}
      </Box>
    </Box>
  )
  // Items that wrap between each other, never within one.
  const items = (...children: RenderChildren[]) => (
    <Box flexDirection="row" flexWrap="wrap" columnGap={3}>
      {children}
    </Box>
  )
  const swatch = (z: Zone, text: string, aside = '') => (
    <Text>
      <Text color={tint(z) ?? MUTED}>┃ </Text>
      {text}
      {aside && <Text dimColor>{aside}</Text>}
    </Text>
  )
  const checks = [
    idle === undefined ? (
      <Text dimColor>no idle check</Text>
    ) : (
      swatch('idle', `idle check ${idle}`)
    ),
    turn === undefined ? (
      <Text dimColor>no turn-end check</Text>
    ) : (
      swatch('turn', `turn-end check ${turn}`)
    ),
  ]
  const compaction =
    compactsAt === undefined ? (
      <Text dimColor>automatic compaction off</Text>
    ) : (
      swatch(
        'end',
        `compaction at ${thousands(compactsAt)}, the end of ${autoCompactWindow(status) ?? 'the context window'}`,
      )
    )
  // While off, the checks are what sparkjoy would run when on, and the
  // compaction is where the session compacts now, so it comes first.
  const legend = isActing ? (
    settings.mode === 'off' ? (
      items(compaction, <Text dimColor>when on:</Text>, ...checks)
    ) : (
      items(...checks, compaction)
    )
  ) : (
    <Text dimColor>{why}, so it runs no checks here</Text>
  )

  const comparison = last ? betaComparison(last.beta, last.betaThreshold) : ''

  return (
    <Box flexDirection="column" paddingLeft={INDENT}>
      <Text>
        <Text color={look.color} bold>
          {look.mark} sparkjoy {MODES[settings.mode].state}
        </Text>
        <Text dimColor> · {does}</Text>
      </Text>
      <Box marginTop={1} flexDirection="column">
        {row(
          'context',
          <Text wrap="truncate-end">
            {runs.map(run => (
              <Text mono color={run.color}>
                {run.text}
              </Text>
            ))}
            <Text bold> {scale}</Text>
          </Text>,
        )}
        {row('', legend)}
      </Box>
      <Box marginTop={1} flexDirection="column">
        {row(
          'latest',
          last === undefined ? (
            <Text dimColor>no check yet in this session</Text>
          ) : (
            [
              <Text>
                <Text color={KINDS[last.kind] ?? 'text'} bold>
                  {last.kind}
                </Text>
                {last.tokens === undefined
                  ? ''
                  : ` at ${askedAt(last.tokens, last.idleMinutes)}`}
                <Text dimColor> · {ago(last.agoMs)}</Text>
                {last.cost !== undefined && (
                  <Text>
                    {' '}
                    · about {dollars(last.cost)}, counting the cache write after it
                  </Text>
                )}
              </Text>,
              <Text>
                <Text italic>{last.reason}</Text>
                {comparison !== '' && <Text dimColor> · {comparison}</Text>}
              </Text>,
            ]
          ),
        )}
      </Box>
      <Box marginTop={1} flexDirection="column">
        {row(
          'fitted',
          fits.length === 0 ? (
            <Text dimColor>
              nothing yet: /sparkjoy report fits the cost model to your sessions
            </Text>
          ) : (
            items(
              ...fits.map(parts => (
                <Text>
                  {parts.map(part =>
                    typeof part === 'string' ? part : <Text bold>{part.value}</Text>,
                  )}
                </Text>
              )),
              <Text dimColor>
                by /sparkjoy report{fitAgoMs === undefined ? '' : `, ${ago(fitAgoMs)}`}
              </Text>,
            )
          ),
        )}
        {row(
          'settings',
          items(
            <Text>
              bias toward compacting <Text bold>{settings.compact_bias}</Text>
              <Text dimColor>
                {' '}
                (
                {settings.compact_bias === 0
                  ? 'the default'
                  : `a compaction counts at ${biasShare(settings.compact_bias)} of its cost`}
                )
              </Text>
            </Text>,
            settings.instructions ? (
              <Text>
                instructions <Text italic>“{excerpt(settings.instructions)}”</Text>
              </Text>
            ) : (
              <Text dimColor>no custom instructions</Text>
            ),
            <Text>
              mid-turn samples <Text bold>{settings.samples_per_million}</Text>
              <Text dimColor>
                {' '}
                (per 1M tokens a turn grows
                {settings.samples_per_million === 1 ? ', the default' : ''})
              </Text>
            </Text>,
          ),
        )}
        {row(
          '',
          items(
            <Text dimColor>
              /sparkjoy{' '}
              {(status.isTerminal ? WORDS : WORDS.slice(-2)).map((word, i) => (
                <Text>
                  {i > 0 && ' · '}
                  <Text bold={word === settings.mode}>{word}</Text>
                </Text>
              ))}
            </Text>,
            <Text dimColor>
              {status.isTerminal
                ? '/config sets the bias toward compacting, the mid-turn samples and the instructions'
                : how(status)}
            </Text>,
          ),
        )}
      </Box>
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
