// What `/sparkjoy` reports: the settings, the floors sparkjoy asks from and
// the figures its question takes, with where each comes from, and the session
// as the command found it. The settings, figures and sources are
// hooks/decision.ts's `Settings`, `Figures` and `Source`, spelled out since a
// contract imports nothing; the command's `satisfies` holds them together.
// `fitAgoMs` is how long before the command `/sparkjoy report` saved the
// figures it fitted, absent where none are saved.
//
// `asksFrom` is where it first asks at a turn end (`firstAsked`), absent where
// it asks at none. `tokens` is the session's context as Claude Code estimates
// it, as /context does, in a model window of `window`. `compactsAt` is where
// the session compacts on its own, and `threshold` where Claude Code's
// automatic compaction stands, both absent where that is off; they differ
// where sparkjoy holds Claude Code's compaction off. `autoWindow` is the
// auto-compact window Claude Code's context percentage counts against, and
// `holdsBelow` the context below which sparkjoy holds Claude Code's
// compactions off where they reach it, absent where it holds none off
// (`holdsBelow` in hooks/register.ts). `last` is the latest verdict in the
// session, and `idleInMs` how long until its idle question, where one is due.
export type Status = {
  settings: {
    mode: 'on' | 'classify' | 'off'
    floor?: number
    idleFloor?: number
    lean: number
    instructions: string
  }
  figures: Record<Figure, number>
  from: Record<Figure, 'setting' | 'report' | 'author'>
  fitAgoMs?: number
  asksFrom?: number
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
  | 'FLOOR'
  | 'IDLE_FLOOR'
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

// A verdict as `/sparkjoy` reports it: its kind, past tense once its
// compaction has settled, the context it was asked at, how long before the
// command it came, and, once it has compacted, what the compaction cost in
// dollars by the cost model (`compactionCost`). A verdict reached with no
// question, such as `Failed`, has no `tokens`.
export type Last = {
  kind: string
  reason: string
  tokens?: number
  idleMinutes?: number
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
