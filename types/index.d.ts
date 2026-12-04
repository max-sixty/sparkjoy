// What `/sparkjoy` reports: the settings, where sparkjoy asks from, and the
// session as the command found it. The settings, sources and where it asks
// from are hooks/decision.ts's `Settings`, `Source` and `Starts`, spelled out
// since a contract imports nothing; the command's `satisfies` holds them
// together.
//
// `asksFrom` is where it first asks at a turn end (`firstAsked`), absent where
// it asks at none, and `worthwhileFrom` where compacting at one can first be
// worthwhile, absent where it never can; the user's floor can hold `asksFrom`
// past `worthwhileFrom`.
// `idleFrom` is where it asks an idle session from, and `idleSource` where
// that comes from. `tokens` is the session's context as Claude Code estimates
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
  asksFrom?: number
  worthwhileFrom?: number
  idleFrom: number
  idleSource: 'setting' | 'report' | 'author' | 'context'
  tokens: number
  window: number
  compactsAt?: number
  threshold?: number
  autoWindow: number
  holdsBelow?: number
  last?: Last
  idleInMs?: number
}

// A verdict as `/sparkjoy` reports it: its kind, past tense once its
// compaction has settled, the context it was asked at, and how long before
// the command it came. A verdict reached with no question, such as `Failed`,
// has no `tokens`.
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
