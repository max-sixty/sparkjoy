// What `/sparkjoy` says bare: the status it reports (`Status`,
// types/index.d.ts) as text, which the model reads and the bug report quotes
// (`statusText`), and as the row the person sees in its place (`drawStatus`).
//
// The row draws the session's context window as a bar, colored by what
// sparkjoy does at each size of context: nothing, then a question in an idle
// session, then one at each turn end, then Claude Code's own compaction. The
// filled part is the session's context. Under the bar come the latest verdict,
// when the idle question comes where one is due, the settings, and the
// commands that change them.

import type { EngineInterface, RenderChildren, RenderInput } from 'claude-code'
import type { Last, Status } from '../types'
import {
  excerpt,
  formatStatusLines,
  leanShare,
  SOURCES,
  thousands,
  WINDOW,
} from './decision'

// How to change the settings, the last line of the text.
export const HOW =
  '/sparkjoy on compacts when the model says to, /sparkjoy classify only shows its verdicts, and /sparkjoy off asks nothing. /config sets the floors, lean and instructions.'

// The status's lines of text, quoting the user's instructions whole where
// `isWhole`, as formatStatusLines says.
export function statusText(status: Status, isWhole = false) {
  const { settings, floors, from, asksFrom } = status
  return formatStatusLines(
    settings,
    floors,
    from,
    asksFrom,
    sessionLines(status),
    isWhole,
  )
}

// What the text says of the session: its context and where Claude Code
// compacts it on its own, or that its window leaves sparkjoy nothing to ask,
// then the latest verdict and when the idle question comes. A user whose
// sessions run on a smaller window would otherwise see the mod on and never
// see it act.
function sessionLines({
  tokens,
  window,
  compactsAt,
  heldFrom,
  last,
  idleInMs,
}: Status) {
  if (window < WINDOW)
    return [
      `This session's context window is ${size(window)}, and sparkjoy acts only in sessions with a 1M window, so it asks nothing here.`,
    ]
  const held =
    heldFrom === undefined
      ? ''
      : `: sparkjoy holds off the compaction Claude Code would make at ${thousands(heldFrom)}`
  const own =
    compactsAt === undefined
      ? "Claude Code's automatic compaction is off for this session."
      : `Claude Code compacts this session on its own at ${thousands(compactsAt)}${held}.`
  return [
    tokens === undefined ? own : `This session holds ${thousands(tokens)} tokens. ${own}`,
    last === undefined
      ? 'sparkjoy has asked nothing in this session yet.'
      : `sparkjoy's latest verdict, ${ago(last.agoMs)}: "${last.kind}${at(last)}: ${last.reason}"`,
    ...(idleInMs === undefined
      ? []
      : [`If the session sits idle, sparkjoy asks whether to compact in ${minutes(idleInMs)}.`]),
  ]
}

// The colors of the bar's parts and the latest verdict's kind, as theme keys,
// so they follow the person's theme.
const ZONES = {
  quiet: 'inactive',
  idle: 'suggestion',
  turn: 'claude',
  own: 'error',
} as const

type Zone = keyof typeof ZONES

const MODES = {
  on: { mark: '●', word: 'on', color: 'success', does: 'compacts when the model says to' },
  classify: {
    mark: '◐',
    word: 'classifying',
    color: 'suggestion',
    does: 'shows the model’s verdicts and compacts nothing',
  },
  off: {
    mark: '○',
    word: 'off',
    color: 'inactive',
    does: 'asks nothing and compacts nothing',
  },
} as const

const KINDS: Record<string, string> = {
  Compacted: 'claude',
  Compacting: 'claude',
  'Would compact': 'suggestion',
  Kept: 'success',
  'Dropped the verdict': 'inactive',
}

// The width of the labels down the row's left.
const LABEL = 10

// The cell that ends the bar's filled part, by the eighths of it filled.
const EIGHTHS = ['░', '▏', '▎', '▍', '▌', '▋', '▊', '▉', '█']

// The row `/sparkjoy` draws in place of its text, `e` the row's drawing.
export function drawStatus(
  $: EngineInterface,
  e: RenderInput<'CommandOutput'>,
  status: Status,
) {
  const { Box, Text } = $.ui.resolve(e)
  const { settings, floors, from, asksFrom, tokens, window } = status
  const { compactsAt, heldFrom, last, idleInMs } = status
  const mode = MODES[settings.mode]
  const isActing = window >= WINDOW
  // What sparkjoy does at a context of `x`, and its color, grey while off.
  const zone = (x: number): Zone =>
    compactsAt !== undefined && x >= compactsAt
      ? 'own'
      : !isActing
        ? 'quiet'
        : asksFrom !== undefined && x >= asksFrom
          ? 'turn'
          : x >= floors.IDLE_FLOOR
            ? 'idle'
            : 'quiet'
  const color = (z: Zone) =>
    settings.mode === 'off' && z !== 'own' ? ZONES.quiet : ZONES[z]

  const scale = `${tokens === undefined ? '?' : thousands(tokens)} of ${size(window)}`
  const columns = e.viewport?.columns ?? 80
  const width = Math.max(10, Math.min(80, columns - LABEL - scale.length - 2))
  const filled = ((tokens ?? 0) / window) * width
  const full = Math.floor(filled)
  const cells = Array.from({ length: width }, (_, i) => ({
    glyph: i < full ? '█' : i > full ? '░' : EIGHTHS[Math.round((filled - full) * 8)]!,
    color: color(zone(((i + 0.5) * window) / width)),
  }))
  // Runs of cells of one color, each one Text.
  const runs: { text: string; color: string }[] = []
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
  const swatch = (z: Zone, text: string, note = '') => (
    <Text>
      <Text color={color(z)}>■ </Text>
      {text}
      {note && <Text dimColor>{note}</Text>}
    </Text>
  )
  const legend = isActing ? (
    <Box flexDirection="row" flexWrap="wrap" columnGap={2}>
      {swatch('idle', `idle sessions from ${thousands(floors.IDLE_FLOOR)}`)}
      {asksFrom === undefined ? (
        <Text dimColor>no turn end: compacting never pays</Text>
      ) : (
        swatch(
          'turn',
          `each turn end from ${thousands(asksFrom)}`,
          asksFrom > floors.FLOOR ? ', where compacting can first pay' : '',
        )
      )}
      {compactsAt === undefined ? (
        <Text dimColor>Claude Code never compacts on its own</Text>
      ) : (
        swatch(
          'own',
          `Claude Code at ${thousands(compactsAt)}`,
          heldFrom === undefined ? '' : `, not its ${thousands(heldFrom)}`,
        )
      )}
    </Box>
  ) : (
    <Text dimColor>sparkjoy acts only in sessions with a 1M window, so it asks nothing here</Text>
  )

  const floor = (name: 'FLOOR' | 'IDLE_FLOOR', set: number | undefined) => (
    <Text>
      <Text bold>{thousands(floors[name])}</Text>
      <Text dimColor>
        {' '}
        ({SOURCES[from[name]]}
        {set !== undefined && from[name] !== 'setting'
          ? `, as your ${thousands(set)} is out of range`
          : ''}
        )
      </Text>
    </Text>
  )

  return (
    <Box flexDirection="column">
      <Text>
        <Text color={mode.color} bold>
          {mode.mark} sparkjoy {mode.word}
        </Text>
        <Text dimColor> · {mode.does}</Text>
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
      </Box>
      <Box marginTop={1} flexDirection="column">
        {row(
          'last',
          last === undefined ? (
            <Text dimColor>no question yet in this session</Text>
          ) : (
            <Text>
              <Text color={KINDS[last.kind] ?? 'warning'} bold>
                {last.kind}
              </Text>
              {at(last)}
              <Text dimColor>, {ago(last.agoMs)}</Text>: {last.reason}
            </Text>
          ),
        )}
        {idleInMs !== undefined &&
          row('next', <Text>asks in {minutes(idleInMs)} if the session sits idle</Text>)}
      </Box>
      <Box marginTop={1} flexDirection="column">
        {row(
          'settings',
          <Text>
            turn-end floor {floor('FLOOR', settings.floor)}
            {' · '}idle floor {floor('IDLE_FLOOR', settings.idleFloor)}
            {' · '}lean <Text bold>{settings.lean}</Text>
            {settings.lean !== 0 && (
              <Text dimColor>
                {' '}
                (a compaction counts at {leanShare(settings.lean)} of its cost)
              </Text>
            )}
            {' · '}
            {settings.instructions ? (
              <Text>
                instructions <Text italic>“{excerpt(settings.instructions)}”</Text>
              </Text>
            ) : (
              <Text dimColor>no instructions</Text>
            )}
          </Text>,
        )}
        {row(
          '',
          <Text dimColor>
            /sparkjoy on · classify · off · report · bug{'   '}/config sets the floors,
            lean and instructions
          </Text>,
        )}
      </Box>
    </Box>
  )
}

// Where a verdict was asked, after its kind, as the verdict's line in the
// transcript says it.
function at({ tokens, idleMinutes }: Last) {
  if (tokens === undefined) return ''
  const idle = idleMinutes === undefined ? '' : `, idle ${idleMinutes} minutes`
  return ` at ${thousands(tokens)} tokens${idle}`
}

function ago(ms: number) {
  const m = Math.round(ms / 60_000)
  if (m < 1) return 'just now'
  if (m < 60) return `${m} min ago`
  const h = Math.round(m / 60)
  return h < 48 ? `${h} h ago` : `${Math.round(h / 24)} days ago`
}

function minutes(ms: number) {
  return `${Math.max(1, Math.round(ms / 60_000))} min`
}

// A window in tokens: 1M, or 200k.
function size(tokens: number) {
  return tokens % 1_000_000 === 0 ? `${tokens / 1_000_000}M` : thousands(tokens)
}

