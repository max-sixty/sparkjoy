// What `/sparkjoy` says bare: the status it reports (`Status`,
// types/index.d.ts) as text, which the model reads and the bug report quotes
// (`statusText`), and as the row the person sees in its place (`drawStatus`).
//
// The row draws the session's context window as a bar. The filled part is the
// session's context, in the color of what sparkjoy does at that size, and a
// tick marks each size from which it does more: a question in an idle session,
// then one at each turn end, then Claude Code's own compaction. A legend under
// the bar says when each comes. Then come the latest verdict and what its
// compaction cost, the figures the question takes, the settings, and the
// commands that change them.

import type { Color, EngineInterface, RenderChildren, RenderInput } from 'claude-code'
import type { Figure, Last, Status } from '../types'
import {
  askedAt,
  excerpt,
  floorSource,
  formatStatusLines,
  leanShare,
  MODES,
  thousands,
  WINDOW,
} from './decision'

// What `/sparkjoy` takes after its name, in the order its hint lists them.
export const WORDS = ['on', 'classify', 'off', 'report', 'bug'] as const

// How to change the settings, the last line of the text.
export const HOW =
  '/sparkjoy on lets Claude decide when to compact, /sparkjoy classify only shows Claude’s verdicts, and /sparkjoy off asks nothing. /config sets the floors, lean and instructions.'

// The status's lines of text, quoting the user's instructions whole where
// `isWhole`, as formatStatusLines says, then the figures the question takes.
export function statusText(status: Status, isWhole = false) {
  const { settings, figures, from, asksFrom } = status
  return [
    ...formatStatusLines(settings, figures, from, asksFrom, sessionLines(status), isWhole),
    figuresLine(status),
  ]
}

// What the text says of the session: its context and where Claude Code
// compacts it on its own, or that its window leaves sparkjoy nothing to ask,
// then the latest verdict and when sparkjoy asks next. A user whose sessions
// run on a smaller window would otherwise see the mod on and never see it act.
function sessionLines(status: Status) {
  const { tokens, window, compactsAt, threshold, last } = status
  if (window < WINDOW)
    return [
      `This session's context window is ${size(window)}, and sparkjoy acts only in sessions with a 1M window, so it asks nothing here.`,
    ]
  const held =
    compactsAt === threshold
      ? ''
      : `: sparkjoy holds off the compaction Claude Code would make at ${thousands(threshold!)}`
  const own =
    compactsAt === undefined
      ? "Claude Code's automatic compaction is off for it"
      : `Claude Code compacts it on its own at ${thousands(compactsAt)}${held}`
  const note = windowNote(status)
  const { idle, turn, isLive, isTurnFirst } = when(status)
  const next = [
    ...(idle === undefined ? [] : [`its idle question ${idle}`]),
    ...(turn === undefined ? [] : [`its turn-end question ${turn}`]),
  ]
  return [
    `This session holds about ${thousands(tokens)} tokens, and ${own}.`,
    ...(note === undefined ? [] : [note]),
    last === undefined
      ? 'sparkjoy has asked nothing in this session yet.'
      : `sparkjoy's latest verdict, ${ago(last.agoMs)}: "${last.kind}${at(last)}: ${last.reason}"${last.cost === undefined ? '' : ` The cost model puts that compaction at ${dollars(last.cost)}.`}`,
    ...(isLive && next.length > 0
      ? [`Next, sparkjoy asks ${(isTurnFirst ? next.reverse() : next).join(' and ')}.`]
      : []),
  ]
}

// The figures the question takes beside the floors, in the items the text and
// the row state them in: the words around each value, and whether
// `/sparkjoy report` fitted every figure the value shows (`isFitted`), or it
// shows one of sparkjoy's defaults (`AUTHOR` in hooks/decision.ts).
type Part = string | { value: string; isFitted: boolean }

function figureItems({ figures: f, from }: Status): Part[][] {
  const v = (value: string, ...names: Figure[]) => ({
    value,
    isFitted: names.every(name => from[name] === 'report'),
  })
  const usd = (cost: number, ...names: Figure[]) =>
    v(dollars(cost * f.PRICE * 1e6), 'PRICE', ...names)
  return [
    [
      'after a compaction ',
      v(count(f.K), 'K'),
      ', ',
      v(count(f.P), 'P'),
      ' of it system prompt and tools',
    ],
    ['summary ', v(count(f.SUMMARY), 'SUMMARY')],
    [
      'per request ',
      v(`+${count(f.G)}`, 'G'),
      ' context, ',
      v(count(f.OUT), 'OUT'),
      ' output, ',
      v(count(f.IN), 'IN'),
      ' uncached input',
    ],
    ['context reads ', v(`+${Math.round(100 * (f.READ - 1))}%`, 'READ'), ' for cache lapses'],
    [
      'per 1M ',
      usd(f.INPUT, 'INPUT'),
      ' input, ',
      usd(f.OUTPUT, 'OUTPUT'),
      ' output, ',
      usd(f.WRITE, 'WRITE'),
      ' cache write, ',
      usd(1),
      ' cache read',
    ],
  ]
}

// Whether the report fitted any of the figures the items show.
function isAnyFitted(items: Part[][]) {
  return items.flat().some(part => typeof part !== 'string' && part.isFitted)
}

// The text's line of the figures: those the report fitted and when, marking
// sparkjoy's defaults among them, or that every one is a default.
function figuresLine(status: Status) {
  const items = figureItems(status)
  const isMixed = isAnyFitted(items)
  const said = items
    .map(parts =>
      parts
        .map(part =>
          typeof part === 'string'
            ? part
            : `${part.value}${isMixed && !part.isFitted ? ' (default)' : ''}`,
        )
        .join(''),
    )
    .join('; ')
  if (!isMixed)
    return `Its question takes sparkjoy's default figures, which /sparkjoy report fits to your sessions: ${said}.`
  const when = status.fitAgoMs === undefined ? '' : ` ${ago(status.fitAgoMs)}`
  return `Its question takes figures /sparkjoy report fitted to your sessions${when}: ${said}.`
}

// What the text and the row add where sparkjoy holds Claude Code's
// compactions off below a limit past Claude Code's threshold, as in a session
// whose smaller auto-compact window an account or experiment set. Where it
// does, Claude Code's context percentage still counts against that window, as
// the report also says (model/report.py, `summary`). Until one of Claude
// Code's compactions has reached sparkjoy (HEARS in hooks/register.ts), it
// can't tell whether it may hold them off. `/autocompact 1M` settles both.
function windowNote({ window, compactsAt, threshold, autoWindow, holdsBelow }: Status) {
  if (holdsBelow === undefined) return
  const limit = thousands(holdsBelow)
  if (compactsAt === threshold)
    return `sparkjoy can hold off Claude Code's compactions only where they reach it, and none has yet. On Team and Enterprise plans, and on some machines with managed settings, none ever does; there, /autocompact 1M lets sparkjoy decide up to ${limit}.`
  const small = thousands(autoWindow)
  return `Claude Code's context percentage counts against its ${small} auto-compact window, though sparkjoy lets this session grow to ${limit}. From ${small} on, a status line reads 100%, and /context reads past 100% and suggests /compact. /autocompact 1M makes both count against the full ${size(window)} for this model. Subagents on it, which sparkjoy leaves to Claude Code, then compact at ${limit} instead of ${thousands(threshold!)}.`
}

// When sparkjoy asks each of its questions, as the text's last line about the
// session and the row's legend say it: the idle question in the minutes left
// before it is due, or from the idle floor and how far off that is; the
// turn-end question at the next turn end, or from where it first asks and how
// far off that is. Where it asks nothing (`isLive` false), as while off, only
// where each starts. A question is undefined where it never comes: the
// turn-end question where no answer could have sparkjoy compact short of the
// window, and either where Claude Code compacts on its own first. `isTurnFirst`
// where the turn-end question comes first.
function when({
  settings,
  figures,
  asksFrom,
  tokens,
  window,
  compactsAt,
  idleInMs,
}: Status) {
  const isLive = settings.mode !== 'off' && window >= WINDOW
  const comes = (x: number | undefined): x is number =>
    x !== undefined && (compactsAt === undefined || x < compactsAt)
  const from = (x: number) =>
    `from ${thousands(x)}${isLive && tokens < x ? ` (${thousands(x - tokens)} away)` : ''}`
  const idle = !comes(figures.IDLE_FLOOR)
    ? undefined
    : isLive && idleInMs !== undefined
      ? `in ${minutes(idleInMs)}, if the session sits idle`
      : isLive && tokens >= figures.IDLE_FLOOR
        ? `${from(figures.IDLE_FLOOR)}, once the session sits idle after a turn`
        : from(figures.IDLE_FLOOR)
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
  own: 'warning',
} as const

type Zone = keyof typeof ZONES

// The color of the bar's empty part, and of what sparkjoy doesn't do.
const MUTED = 'inactive'

const LOOKS = {
  on: { mark: '●', color: 'success', does: 'lets Claude decide when to compact' },
  classify: {
    mark: '◐',
    color: 'suggestion',
    does: 'shows Claude’s verdicts and compacts nothing',
  },
  off: { mark: '○', color: MUTED, does: 'asks nothing and compacts nothing' },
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

// The row `/sparkjoy` draws in place of its text, `e` the row's drawing.
export function drawStatus(
  $: EngineInterface,
  e: RenderInput<'CommandOutput'>,
  status: Status,
) {
  const { Box, Text } = $.ui.resolve(e)
  const { settings, figures, from, asksFrom, tokens, window } = status
  const { compactsAt, threshold, last, fitAgoMs } = status
  const note = windowNote(status)
  const { idle, turn } = when(status)
  const figureRow = figureItems(status)
  const isFitted = isAnyFitted(figureRow)
  const look = LOOKS[settings.mode]
  const isActing = window >= WINDOW
  // What sparkjoy does from a context of `x`, and its color: none where it
  // does nothing there, as while off, but for Claude Code's own compaction.
  const zone = (x: number): Zone | undefined =>
    compactsAt !== undefined && x >= compactsAt
      ? 'own'
      : !isActing
        ? undefined
        : asksFrom !== undefined && x >= asksFrom
          ? 'turn'
          : x >= figures.IDLE_FLOOR
            ? 'idle'
            : undefined
  const tint = (z: Zone | undefined) =>
    z === undefined || (settings.mode === 'off' && z !== 'own') ? undefined : ZONES[z]

  const scale = `${thousands(tokens)} of ${size(window)}`
  const columns = e.viewport?.columns ?? 80
  const width = Math.max(10, Math.min(80, columns - INDENT - LABEL - scale.length - 2))
  const cellOf = (x: number) => Math.min(width - 1, Math.floor((x / window) * width))
  const ticks = new Map<number, Zone>()
  if (isActing && idle !== undefined) ticks.set(cellOf(figures.IDLE_FLOOR), 'idle')
  if (isActing && turn !== undefined) ticks.set(cellOf(asksFrom!), 'turn')
  if (compactsAt !== undefined) ticks.set(cellOf(compactsAt), 'own')
  const filled = (Math.min(tokens, window) / window) * width
  const full = Math.floor(filled)
  const end = EIGHTHS[Math.round((filled - full) * 8)]!
  const fill = tint(zone(tokens)) ?? 'text'
  const cells = Array.from({ length: width }, (_, i) => {
    const tick = ticks.get(i)
    if (tick !== undefined) return { glyph: '┃', color: tint(tick) ?? MUTED }
    if (i < full || (i === full && end !== ''))
      return { glyph: i < full ? '█' : end, color: fill }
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
    <Box flexDirection="row">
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
  const legend = isActing ? (
    items(
      settings.mode === 'off' && <Text dimColor>when on:</Text>,
      idle === undefined ? (
        <Text dimColor>no idle question: Claude Code compacts first</Text>
      ) : (
        swatch('idle', `idle question ${idle}`)
      ),
      turn === undefined ? (
        <Text dimColor>
          no turn-end question:{' '}
          {asksFrom === undefined
            ? 'the cost model says to keep the context at every size'
            : 'Claude Code compacts first'}
        </Text>
      ) : (
        swatch('turn', `turn-end question ${turn}`)
      ),
      compactsAt === undefined ? (
        <Text dimColor>Claude Code never compacts on its own</Text>
      ) : (
        swatch(
          'own',
          `Claude Code compacts at ${thousands(compactsAt)}`,
          compactsAt === threshold ? '' : `, not its ${thousands(threshold!)}`,
        )
      ),
    )
  ) : (
    <Text dimColor>
      sparkjoy acts only in sessions with a 1M window, so it asks nothing here
    </Text>
  )

  // A floor and where it comes from, and where the turn-end question starts
  // past its floor.
  const floor = (name: 'FLOOR' | 'IDLE_FLOOR', set: number | undefined) => {
    const starts =
      name === 'FLOOR' && asksFrom !== undefined && asksFrom > figures.FLOOR
        ? `; below ${thousands(asksFrom)} the cost model says to keep the context however little of it the work ahead needs, so sparkjoy asks from ${thousands(asksFrom)}`
        : ''
    return (
      <Text>
        <Text bold>{thousands(figures[name])}</Text>
        <Text dimColor={from[name] === 'author'}>
          {' '}
          ({floorSource(from[name], set)}
          {starts})
        </Text>
      </Text>
    )
  }

  return (
    <Box flexDirection="column" paddingLeft={INDENT}>
      <Text>
        <Text color={look.color} bold>
          {look.mark} sparkjoy {MODES[settings.mode].state}
        </Text>
        <Text dimColor> · {look.does}</Text>
      </Text>
      <Box marginTop={1} flexDirection="column">
        {row(
          'context',
          <Text wrap="truncate-end">
            {runs.map(run => (
              <Text color={run.color}>{run.text}</Text>
            ))}
            <Text bold> {scale}</Text>
          </Text>,
        )}
        {row('', legend)}
        {note !== undefined && row('note', <Text>{note}</Text>)}
      </Box>
      <Box marginTop={1} flexDirection="column">
        {row(
          'latest',
          last === undefined ? (
            <Text dimColor>no question yet in this session</Text>
          ) : (
            [
              <Text>
                <Text color={KINDS[last.kind] ?? 'text'} bold>
                  {last.kind}
                </Text>
                {at(last)}
                <Text dimColor>, {ago(last.agoMs)}</Text>
                {last.cost !== undefined && <Text>, about {dollars(last.cost)}</Text>}
              </Text>,
              <Text italic>{last.reason}</Text>,
            ]
          ),
        )}
      </Box>
      <Box marginTop={1} flexDirection="column">
        {row(
          isFitted ? 'fitted' : 'figures',
          items(
            ...figureRow.map(parts => (
              <Text dimColor={!isFitted}>
                {parts.map(part =>
                  typeof part === 'string' ? (
                    part
                  ) : (
                    <Text bold={part.isFitted} dimColor={!part.isFitted}>
                      {part.value}
                    </Text>
                  ),
                )}
              </Text>
            )),
            <Text dimColor>
              {isFitted
                ? `by /sparkjoy report${fitAgoMs === undefined ? '' : `, ${ago(fitAgoMs)}`}`
                : 'the defaults: /sparkjoy report fits them to your sessions'}
            </Text>,
          ),
        )}
        {row(
          'settings',
          items(
            <Text>turn-end floor {floor('FLOOR', settings.floor)}</Text>,
            <Text>idle floor {floor('IDLE_FLOOR', settings.idleFloor)}</Text>,
            <Text>
              lean <Text bold>{settings.lean}</Text>
              <Text dimColor>
                {' '}
                (
                {settings.lean === 0
                  ? 'the default'
                  : `a compaction counts at ${leanShare(settings.lean)} of its cost`}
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
          ),
        )}
        {row(
          '',
          items(
            <Text dimColor>
              /sparkjoy{' '}
              {WORDS.map((word, i) => (
                <Text>
                  {i > 0 && ' · '}
                  <Text bold={word === settings.mode}>{word}</Text>
                </Text>
              ))}
            </Text>,
            <Text dimColor>/config sets the floors, lean and instructions</Text>,
          ),
        )}
      </Box>
    </Box>
  )
}

// Where a verdict was asked, after its kind, as its line in the transcript
// says it.
function at({ tokens, idleMinutes }: Last) {
  return tokens === undefined ? '' : ` at ${askedAt(tokens, idleMinutes)}`
}

function ago(ms: number) {
  const m = Math.round(ms / 60_000)
  if (m < 1) return 'just now'
  if (m < 60) return `${m} min ago`
  const h = Math.round(m / 60)
  return h < 48 ? `${h} h ago` : `${Math.round(h / 24)} days ago`
}

// A count of tokens: 142k, 6.9k, 741.
function count(tokens: number) {
  if (tokens >= 10_000) return thousands(tokens)
  if (tokens >= 1_000) return `${Number((tokens / 1000).toFixed(1))}k`
  return `${Math.round(tokens)}`
}

// Dollars, to the cent where they have any: $4, $0.20, $1.02.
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
