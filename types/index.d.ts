// What `/sparkjoy` reports: the settings, where sparkjoy asks from, the
// figures its cost model takes, and the session as the command found it. The
// settings, where it asks from and the figures are hooks/decision.ts's
// `Settings`, `Starts` and `Figures`, spelled out since a contract imports
// nothing; the command's `satisfies` holds them together.
//
// `fitted` names the figures `/sparkjoy report` fitted to the user's sessions,
// and `fitAgoMs` is how long before the command it saved them, absent where
// there is no file of them to read.
// `asksFrom` is where it first asks at a turn end (`firstAsked`), and
// `idleFrom` where it first asks in an idle session (`idleStart`): where
// compacting at each can first be worthwhile, absent where it never can.
// `tokens` is the session's context as Claude Code estimates it, as /context
// does, in a model window of `window`. `compactsAt` is where the session
// compacts, at the end of its context window or of Claude Code's smaller
// auto-compact window, and `threshold` where Claude Code's automatic
// compaction stands, both absent where that is off; they differ where sparkjoy
// holds Claude Code's compaction off. `autoWindow` is the auto-compact window
// Claude Code's context percentage counts against, and `holdsBelow` the context
// below which sparkjoy holds Claude Code's compactions off where they reach it,
// absent where it holds none off (`holdsBelow` in hooks/register.ts). `last` is
// the latest verdict in the session, and `idleInMs` how long until its idle
// question, where one is due.
export type Status = {
  settings: {
    mode: 'on' | 'classify' | 'off'
    compact_bias: number
    instructions: string
  }
  asksFrom?: number
  idleFrom?: number
  figures: Record<Figure, number>
  fitted: Figure[]
  fitAgoMs?: number
  tokens: number
  window: number
  compactsAt?: number
  threshold?: number
  autoWindow: number
  holdsBelow?: number
  last?: Last
  idleInMs?: number
}

export type Figure =
  | 'INPUT'
  | 'WRITE'
  | 'OUTPUT'
  | 'PRICE'
  | 'SUMMARY'
  | 'K'
  | 'P'
  | 'READ'
  | 'G'
  | 'OUT'
  | 'IN'
  | 'LAPSED'
  | 'ENDED'

// A verdict as `/sparkjoy` reports it: its kind, past tense once its
// compaction has settled, the context it was asked at, how long before the
// command it came, and, once it has compacted, what the cost model puts the
// compaction at in dollars (`compactionCost`). A verdict reached with no
// question, such as `Failed`, has no `tokens`.
export type Last = {
  kind: string
  reason: string
  tokens?: number
  idleMinutes?: number
  // At a turn end, the β the answer gave, where it gave one, and the β below
  // which the cost model compacts there, as the log records them.
  beta?: unknown
  betaThreshold?: number
  agoMs: number
  cost?: number
}

declare module 'claude-code' {
  interface PluginState {
    sparkjoy: {
      compacting: boolean
      // The latest `/sparkjoy` answers, each with the status it reports, for
      // its row to draw (hooks/status.tsx).
      statuses: { text: string; status: Status }[]
    }
  }
}
