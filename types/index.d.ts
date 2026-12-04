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
// Claude Code's automatic compaction stands, absent where it is off, short of
// the auto-compact window `autoWindow`: at the end of the session's context
// window where that is the model's whole window. `last` is the latest verdict
// in the session, and `idleInMs` how long until its idle question, where one
// is due.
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
  autoWindow: number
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
