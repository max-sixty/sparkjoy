// Pi Durable (`@earendil-works/pi-durable`) extension for sparkjoy.
//
// Hooks `GenerationTask.afterRun` to run a durable `SparkjoyJudgeTask` over the
// conversation's warm prompt cache (replaying `runtime.context().messages` with
// `ProviderDoc`'s `sessionId` and `disableContinuation: true`). Verdict
// recording, `UsageDoc` accounting, compaction/idle scheduling, and task
// termination happen in a single atomic `runtime.commit()` so a crash/restart
// can never duplicate verdicts or compactions.

import type { Context } from '@earendil-works/chord/context'
import type {
  Api,
  AssistantMessage,
  Model,
  ModelThinkingLevel,
  Usage,
} from '@earendil-works/pi-ai'
import {
  AssistantEntry,
  type CompactionResult,
  CompactionTask,
  type ConversationId,
  defineDoc,
  defineExtension,
  defineSignal,
  defineTask,
  type Entry,
  type EntryId,
  type Extension,
  GenerationTask,
  hook,
  hookTask,
  InboxDoc,
  LiveDoc,
  ProviderDoc,
  recordUsage,
  type TaskId,
  type TaskOutcome,
  type TaskRuntime,
  type Tx,
  UsageDoc,
  type UsageState,
} from '@earendil-works/pi-durable'
import {
  askedAt,
  classifyVerdict,
  type Figures,
  idleDue,
  idleStart,
  LATE_MS,
  MISSED,
  type Mode,
  question,
  resolveFigures,
  type Settings,
  settingsOf,
  turnEnd,
  type Verdict,
  verdictLine,
} from '../hooks/decision.js'
import {
  contextTokensOf,
  effectiveWindow,
  extractText,
  type IdlePlan,
  idleAt,
  idlePlan,
  judgeStreamOptions,
  missedCache,
  modelFigures,
  promptTokens,
  type TurnEnd,
} from './shared.js'

export type SparkjoyVerdictRecord = {
  t: number
  kind: string
  reason: string
  tokens: number
  idleMinutes?: number
  missed: boolean
  compacted: boolean
  compactionTaskId?: TaskId
  summaryTokens?: number
  cacheRead?: number
  cacheWrite?: number
  input?: number
  output?: number
  // Where the conversation compacts at the end of its context window, its
  // context window, the figures and bias used, the β below which the question
  // said to compact, and the model's whole answer, with the model that gave it.
  compactsAt?: number
  window?: number
  figures?: Figures
  compactBias?: number
  betaThreshold?: number
  answer?: Verdict
  model?: string
}

export type SparkjoyDocState = {
  verdicts: SparkjoyVerdictRecord[]
  mode?: Mode
  compact_bias?: number
  instructions?: string
}

// Per-conversation durable state: stores recent verdicts and optional
// per-conversation settings overrides alongside the transcript. Uses
// `fork: 'current'` so forked conversations inherit per-conversation overrides
// (even those set after the last turn) rather than resetting to defaults.
export const SparkjoyDoc = defineDoc<SparkjoyDocState>({
  kind: 'sparkjoy.state',
  version: 1,
  scope: 'conversation',
  history: 'latest',
  fork: 'current',
  initial: () => ({ verdicts: [] }),
  checkpointWhen: (_value, _ops, { deltasSinceBase }) => deltasSinceBase >= 100,
})

const SparkjoyIdleCancel = defineSignal({
  name: 'sparkjoy.idle.cancel',
  version: 1,
  schema: { type: 'boolean' as const },
})
const IDLE_CANCEL_KEY = SparkjoyIdleCancel.key('cancel')

export interface SparkjoyDurableOptions {
  /** The mode, or a function that reads it at each turn end and idle check. */
  mode?: Mode | (() => Mode)
  compact_bias?: number
  instructions?: string
  /** Fitted figures (or loader, e.g. `() => readFiguresFile(path)`) overriding defaults. */
  figures?: Record<string, unknown> | (() => Record<string, unknown> | undefined)
  /**
   * Whether the host keeps an idle conversation's prompt cache warm on this
   * model provider, recording each refresh in the conversation's usage, as Pi
   * Roam does. Pi Durable itself doesn't.
   */
  keepsWarm?: (provider: string) => boolean
  /** Optional observer invoked whenever a verdict is recorded. */
  onVerdict?: (record: SparkjoyVerdictRecord) => void
  /**
   * An entry kind to add each verdict's line to the conversation as, for a host
   * that draws it in its transcript. The model never sees these entries.
   */
  verdictEntry?: Entry<{ text: string }>
}

type ModelRef = { provider: string; modelId: string }

type JudgeInput = {
  answerEntryId: EntryId
}

type IdleInput = {
  tailEntryId: EntryId
  tokens: number
  due: number
  idleMinutes: number
  // The cache reads the conversation will have spent by then, where the host
  // keeps its cache warm until then.
  cacheReads: number
  // The usage of the turn end's last request, which prices the figures the
  // idle question takes, as it priced those that set where it starts.
  usage?: Usage
  // Pinned physical model and thinking level that populated the prompt cache,
  // plus the configured agent state to detect `conversation.configure()` drift.
  provider?: string
  modelId?: string
  thinkingLevel?: ModelThinkingLevel | 'off'
  agentModel?: ModelRef
  agentThinkingLevel?: ModelThinkingLevel | 'off'
}

type IdleDraft = Omit<
  IdleInput,
  'tailEntryId' | 'due' | 'idleMinutes' | 'cacheReads'
> & { plan: IdlePlan }

type JudgeCheckpoint =
  | { phase: 'judge' }
  | {
      phase: 'afterCompact'
      compactionTaskId: TaskId<CompactionResult>
      record: SparkjoyVerdictRecord
      anchorEntryId: EntryId
      usageOutputBefore: number
      pendingIdle?: IdleDraft
    }

type JudgeResult = {
  kind: string
  compacted: boolean
  compactionTaskId?: TaskId
}

type IdleCheckpoint =
  | { phase: 'sleep' }
  | { phase: 'judge' }
  | {
      phase: 'afterCompact'
      compactionTaskId: TaskId<CompactionResult>
      record: SparkjoyVerdictRecord
      anchorEntryId: EntryId
      usageOutputBefore: number
    }

type IdleResult = {
  kind: string
  compacted: boolean
  compactionTaskId?: TaskId
}

type EvaluatedJudge = {
  line: string
  kind: string
  reason: string
  shouldCompact: boolean
  missed: boolean
  usage?: Usage
  modelKey?: string
  compactsAt?: number
  window?: number
  figures?: Figures
  compactBias?: number
  betaThreshold?: number
  answer?: Verdict
  model?: string
}

async function scheduleCompaction(
  tx: Tx,
  conversationId: ConversationId,
  ownerTaskId?: TaskId,
): Promise<TaskId<CompactionResult>> {
  const ownership =
    ownerTaskId === undefined
      ? ({ kind: 'conversation' } as const)
      : ({ kind: 'task', taskId: ownerTaskId } as const)
  const taskId = await tx.createTask(
    CompactionTask,
    { reason: 'manual' },
    { ownership, conversationId, background: false },
  )
  const live = await tx.doc(LiveDoc, conversationId)
  live.compactions ??= []
  live.compactions.push({
    taskId,
    trigger: 'manual',
    blocking: ownerTaskId !== undefined,
    attempt: 1,
  })
  return taskId
}

// Reads the conversation fields that determine whether a check or retry is
// still at the same turn end with no queued input or running compaction.
async function conversationState(tx: Tx, conversationId: ConversationId) {
  const latest = await tx.latestEntryId(conversationId)
  const inbox = await tx.doc(InboxDoc, conversationId)
  const live = await tx.doc(LiveDoc, conversationId)
  return {
    latest,
    hasRun: live.run !== undefined,
    hasQueuedInput: inbox.items.length > 0,
    hasRunningCompaction: (live.compactions?.length ?? 0) > 0,
  }
}

async function isStillCurrent(
  tx: Tx,
  conversationId: ConversationId,
  tailEntryId: EntryId,
  requireIdle = false,
) {
  const state = await conversationState(tx, conversationId)
  return (
    state.latest === tailEntryId &&
    !state.hasQueuedInput &&
    !state.hasRunningCompaction &&
    (!requireIdle || !state.hasRun)
  )
}

// Finds sleeping `sparkjoy.idle` tasks for `conversationId` before any table
// write; `cancelSleeping` then signals them in parallel before other writes
// (`ReadAfterWrite`).
async function sleepingIdleIds(
  tx: Tx,
  conversationId: ConversationId,
): Promise<TaskId[]> {
  const page = await tx.scanTasks(
    { conversationId, kind: 'sparkjoy.idle', status: 'sleeping' },
    100,
  )
  return page.items.map(task => task.id)
}

async function cancelSleeping(tx: Tx, ids: readonly TaskId[]) {
  if (ids.length === 0) return
  await Promise.all(ids.map(id => tx.signal(id, SparkjoyIdleCancel, 'cancel', true)))
}

function finalizeVerdict(
  record: SparkjoyVerdictRecord,
  outcome: TaskOutcome<CompactionResult> | undefined,
): { finalRecord: SparkjoyVerdictRecord; compacted: boolean } {
  const compacted =
    outcome?.status === 'completed' &&
    (outcome.result.entryId !== undefined || outcome.result.submissionId !== undefined)
  if (compacted) return { finalRecord: { ...record, compacted: true }, compacted: true }
  const reason =
    outcome?.status === 'failed'
      ? outcome.error.message
      : outcome?.status === 'aborted'
        ? 'Compaction aborted'
        : 'Nothing to compact'
  return {
    finalRecord: { ...record, kind: "Didn't compact", reason, compacted: false },
    compacted: false,
  }
}

function totalTokens(
  doc: Pick<UsageState, 'models'> | undefined,
  kind: 'output' | 'cacheRead',
): number {
  if (!doc) return 0
  let sum = 0
  for (const usage of Object.values(doc.models)) sum += usage[kind] ?? 0
  return sum
}

function effectiveSettings(
  defaults: Settings,
  doc: SparkjoyDocState | undefined,
): Settings {
  if (!doc) return defaults
  return settingsOf({
    mode: doc.mode ?? defaults.mode,
    compact_bias: doc.compact_bias ?? defaults.compact_bias,
    instructions: doc.instructions ?? defaults.instructions,
  })
}

// The conversation's compaction policy, as pi-durable resolves it field by
// field: the conversation's override for its model, the harness's, the
// conversation's own field, then the harness's. A conversation that turns
// compaction off has it off whatever the harness's override for the model says.
async function resolveCompactionPolicy<
  I,
  S extends { phase: string },
  R,
  H extends object,
>(runtime: TaskRuntime<I, S, R, H>, context: Context) {
  const agent = await runtime.agent(context)
  const ref = agent.model
  const key = ref ? `${ref.provider}/${ref.modelId}` : undefined
  const conv = agent.compaction
  const { modelOverrides, ...harness } = runtime.settings.compaction
  const convModel = key ? conv?.modelOverrides?.[key] : undefined
  const layers = [convModel, key ? modelOverrides?.[key] : undefined, conv]
  const field = <F extends keyof typeof harness>(name: F) =>
    layers.find(layer => layer?.[name] !== undefined)?.[name] ?? harness[name]
  return {
    enabled: convModel?.enabled ?? (conv?.enabled === false ? false : field('enabled')),
    reserveTokens: field('reserveTokens'),
    keepRecentTokens: field('keepRecentTokens'),
    backgroundTokens: field('backgroundTokens'),
  }
}

// The figures for `model`, priced at turn end `at` where there is one, its
// window, and where the conversation compacts at the end of its context window:
// where its background compaction starts, `backgroundTokens` below where
// generation blocks to compact (the window less what the policy reserves), and
// nowhere with compaction off.
async function resolveFor<I, S extends { phase: string }, R, H extends object>(
  runtime: TaskRuntime<I, S, R, H>,
  context: Context,
  model: Model<Api>,
  at?: TurnEnd,
  savedFigures?: Record<string, unknown>,
) {
  const policy = await resolveCompactionPolicy(runtime, context)
  const defaults = modelFigures(model, policy.keepRecentTokens, at)
  const window = effectiveWindow(model)
  const { figures } = resolveFigures(savedFigures, defaults, window)
  const hasWindow = model.contextWindow > 0
  const compactsAt =
    policy.enabled &&
    hasWindow &&
    window > policy.reserveTokens + policy.backgroundTokens
      ? window - policy.reserveTokens - policy.backgroundTokens
      : undefined
  return { figures, window, compactsAt }
}

// Performs the read-only snapshot and cache-warm judge call without committing,
// so the caller can persist verdict, usage, compaction/idle scheduling, and
// task termination in one atomic commit. The question states `threshold`,
// the β the caller asked by, and the record keeps it.
async function evaluateJudgeCall<I, S extends { phase: string }, R, H extends object>(
  runtime: TaskRuntime<I, S, R, H>,
  context: Context,
  settings: Settings,
  model: Model<Api>,
  { figures, window, compactsAt }: Awaited<ReturnType<typeof resolveFor>>,
  tokens: number,
  idleMinutes: number | undefined,
  threshold: number,
  anchorEntryId: EntryId,
  turnUsage: Usage | undefined,
  thinkingLevel: ModelThinkingLevel | 'off',
): Promise<EvaluatedJudge> {
  const { conversationId } = runtime
  const ask = { at: askedAt(tokens, idleMinutes), betaThreshold: threshold }

  const prompt = question(
    tokens,
    idleMinutes,
    figures,
    settings.instructions,
    settings.compact_bias,
    'Pi',
    window,
    threshold,
  )

  const view = await runtime.context(conversationId, context, { at: anchorEntryId })
  const provider = await runtime.snapshot(ProviderDoc, conversationId, context)

  const { deferred: _deferred, ...streamBase } = runtime.settings.stream
  let answer: AssistantMessage
  try {
    answer = await runtime.models.completeSimple(
      model,
      {
        messages: [
          ...view.messages,
          {
            role: 'user',
            content: [{ type: 'text', text: prompt }],
            timestamp: runtime.now(),
          },
        ],
      },
      {
        ...judgeStreamOptions(
          model,
          streamBase,
          provider?.sessionId,
          thinkingLevel,
          runtime.signal,
        ),
        telemetry: context.telemetry,
      },
    )
  } catch (error) {
    // Let cancellation/abort propagate to the task's abort handler instead of
    // recording a bogus failure verdict.
    runtime.signal.throwIfAborted()
    context.abortSignal?.throwIfAborted()
    const reason = error instanceof Error ? error.message : String(error)
    return {
      line: verdictLine('Failed', ask, '', reason),
      kind: 'Failed',
      reason,
      shouldCompact: false,
      missed: false,
      compactsAt,
      window,
      figures,
      compactBias: settings.compact_bias,
      betaThreshold: threshold,
    }
  }

  runtime.signal.throwIfAborted()
  context.abortSignal?.throwIfAborted()

  const usage = answer.usage
  const missedClause = missedCache(turnUsage, usage, tokens, model, streamBase)
  const isAnswered = answer.stopReason !== 'error' && answer.stopReason !== 'aborted'
  const text = isAnswered ? extractText(answer) : ''
  const outcome = classifyVerdict(
    settings.mode,
    isAnswered,
    text,
    answer.errorMessage || answer.stopReason,
  )

  return {
    line: verdictLine(outcome.kind, ask, missedClause, outcome.reason, outcome.verdict),
    kind: outcome.kind,
    reason: outcome.reason,
    shouldCompact: outcome.shouldCompact,
    missed: missedClause !== '',
    usage,
    modelKey: `${answer.provider}/${answer.model}`,
    compactsAt,
    window,
    figures,
    compactBias: settings.compact_bias,
    betaThreshold: threshold,
    answer: outcome.verdict,
    model: answer.model,
  }
}

function buildVerdictRecord(
  nowMs: number,
  evaluated: EvaluatedJudge,
  tokens: number,
  idleMinutes: number | undefined,
  opts: {
    dropped?: boolean
    compacted?: boolean
    compactionTaskId?: TaskId
  } = {},
): SparkjoyVerdictRecord {
  const usage = evaluated.usage
  return {
    t: nowMs,
    kind: opts.dropped ? 'Dropped the verdict' : evaluated.kind,
    reason: opts.dropped ? 'the conversation moved on' : evaluated.reason,
    tokens,
    ...(idleMinutes !== undefined ? { idleMinutes } : {}),
    missed: evaluated.missed,
    compacted: opts.compacted ?? false,
    ...(opts.compactionTaskId !== undefined
      ? { compactionTaskId: opts.compactionTaskId }
      : {}),
    ...(usage
      ? {
          cacheRead: usage.cacheRead,
          cacheWrite: usage.cacheWrite,
          input: usage.input,
          output: usage.output,
        }
      : {}),
    ...(evaluated.compactsAt !== undefined ? { compactsAt: evaluated.compactsAt } : {}),
    ...(evaluated.window !== undefined ? { window: evaluated.window } : {}),
    ...(evaluated.figures !== undefined ? { figures: evaluated.figures } : {}),
    ...(evaluated.compactBias !== undefined
      ? { compactBias: evaluated.compactBias }
      : {}),
    ...(evaluated.betaThreshold !== undefined
      ? { betaThreshold: evaluated.betaThreshold }
      : {}),
    ...(evaluated.answer ? { answer: evaluated.answer } : {}),
    ...(evaluated.model !== undefined ? { model: evaluated.model } : {}),
  }
}

export function createSparkjoyDurableExtension(
  options: SparkjoyDurableOptions = {},
): Extension {
  const { mode } = options
  const defaults = settingsOf(options as Record<string, unknown>)
  const defaultSettings = (): Settings =>
    typeof mode === 'function' ? { ...defaults, mode: mode() } : defaults
  const readSavedFigures = () =>
    typeof options.figures === 'function' ? options.figures() : options.figures

  // Adds a verdict's line to the conversation, where the host draws them, and
  // returns the conversation's last entry after it: `tail` where none was added.
  // The entry holds no model message, so the context and its prompt cache stay
  // as they were.
  const appendLine = async (
    tx: Tx,
    conversationId: ConversationId,
    tail: EntryId,
    text: string,
  ) =>
    options.verdictEntry === undefined
      ? tail
      : (await tx.appendEntry(options.verdictEntry, conversationId, { data: { text } }))
          .id

  const SparkjoyIdleTask = defineTask<IdleInput, IdleCheckpoint, IdleResult>({
    name: 'sparkjoy.idle',
    version: 1,
    initial: () => ({ phase: 'sleep' }),
    phases: {
      sleep: async (task, runtime, context) => {
        const { due } = task.input
        if (runtime.now() < due) {
          await runtime.commit(
            () => ({
              status: 'sleeping',
              until: due,
              signals: [IDLE_CANCEL_KEY],
              checkpoint: { phase: 'judge' },
            }),
            context,
          )
          return
        }
        await runtime.commit(
          () => ({ status: 'running', checkpoint: { phase: 'judge' } }),
          context,
        )
      },
      judge: async (task, runtime, context) => {
        const { conversationId } = runtime
        const {
          tailEntryId,
          tokens,
          due,
          idleMinutes,
          cacheReads,
          usage,
          provider,
          modelId,
          thinkingLevel,
          agentModel,
          agentThinkingLevel,
        } = task.input

        if (task.state.wake?.reason === 'signal') {
          await runtime.commit(
            () => ({
              status: 'terminal',
              outcome: {
                status: 'completed',
                result: { kind: 'Cancelled', compacted: false },
              },
            }),
            context,
          )
          return
        }

        if (runtime.now() < due) {
          await runtime.commit(
            () => ({
              status: 'sleeping',
              until: due,
              signals: [IDLE_CANCEL_KEY],
              checkpoint: { phase: 'judge' },
            }),
            context,
          )
          return
        }

        if (runtime.now() > due + LATE_MS) {
          await runtime.commit(
            () => ({
              status: 'terminal',
              outcome: {
                status: 'completed',
                result: { kind: 'Skipped (late)', compacted: false },
              },
            }),
            context,
          )
          return
        }

        const spent = await runtime.snapshot(UsageDoc, conversationId, context)
        const cooled = totalTokens(spent, 'cacheRead') < cacheReads

        const doc = await runtime.snapshot(SparkjoyDoc, conversationId, context)
        const settings = effectiveSettings(defaultSettings(), doc)
        const agent = await runtime.agent(context)

        // If the conversation's model or thinking level changed during the
        // idle wait via `conversation.configure()`, the prompt cache is no
        // longer valid for the active configuration.
        const agentUnchanged =
          (agentModel === undefined ||
            (agent.model?.provider === agentModel.provider &&
              agent.model?.modelId === agentModel.modelId)) &&
          (agentThinkingLevel === undefined ||
            agent.thinkingLevel === agentThinkingLevel)

        const model =
          provider !== undefined && modelId !== undefined
            ? runtime.models.getModel(provider, modelId)
            : agent.model
              ? runtime.models.getModel(agent.model.provider, agent.model.modelId)
              : undefined

        let untouched = false
        await runtime.commit(async tx => {
          untouched = await isStillCurrent(tx, conversationId, tailEntryId, true)
          return undefined
        }, context)

        if (
          !untouched ||
          cooled ||
          !agentUnchanged ||
          settings.mode === 'off' ||
          !model
        ) {
          await runtime.commit(
            () => ({
              status: 'terminal',
              outcome: {
                status: 'completed',
                result: { kind: 'Skipped', compacted: false },
              },
            }),
            context,
          )
          return
        }

        const resolved = await resolveFor(
          runtime,
          context,
          model,
          { tokens, usage },
          readSavedFigures(),
        )
        // No later compaction comes past where the conversation compacts on its
        // own, as where the idle question starts (`idleStart`) takes it.
        const { threshold, skipped } = idleDue(
          tokens,
          resolved.figures,
          settings.compact_bias,
          resolved.compactsAt ?? resolved.window,
        )
        if (skipped !== undefined) {
          await runtime.commit(
            () => ({
              status: 'terminal',
              outcome: {
                status: 'completed',
                result: { kind: `Skipped (${skipped})`, compacted: false },
              },
            }),
            context,
          )
          return
        }

        const evaluated = await evaluateJudgeCall(
          runtime,
          context,
          settings,
          model,
          resolved,
          tokens,
          idleMinutes,
          threshold,
          tailEntryId,
          usage,
          thinkingLevel ?? agent.thinkingLevel,
        )

        let record: SparkjoyVerdictRecord | undefined
        let waitingCompaction = false
        await runtime.commit(async tx => {
          const stillUntouched = await isStillCurrent(
            tx,
            conversationId,
            tailEntryId,
            true,
          )
          if (evaluated.usage && evaluated.modelKey) {
            await recordUsage(
              tx,
              conversationId,
              'models',
              evaluated.modelKey,
              evaluated.usage,
            )
          }

          if (stillUntouched) {
            await appendLine(tx, conversationId, tailEntryId, evaluated.line)
          }

          if (stillUntouched && evaluated.shouldCompact) {
            const usageOutputBefore = totalTokens(
              await tx.doc(UsageDoc, conversationId),
              'output',
            )
            const compactionTaskId = await scheduleCompaction(tx, conversationId)
            const pendingRecord = buildVerdictRecord(
              runtime.now(),
              evaluated,
              tokens,
              idleMinutes,
              { compacted: false, compactionTaskId },
            )
            waitingCompaction = true
            return {
              status: 'waiting',
              on: [compactionTaskId],
              policy: 'allSettled',
              checkpoint: {
                phase: 'afterCompact',
                compactionTaskId,
                record: pendingRecord,
                anchorEntryId: tailEntryId,
                usageOutputBefore,
              },
            }
          }

          record = buildVerdictRecord(runtime.now(), evaluated, tokens, idleMinutes, {
            dropped: !stillUntouched,
            compacted: false,
          })
          ;(await tx.doc(SparkjoyDoc, conversationId)).verdicts.push(record)

          return {
            status: 'terminal',
            outcome: {
              status: 'completed',
              result: { kind: record.kind, compacted: false },
            },
          }
        }, context)

        if (!waitingCompaction && record) options.onVerdict?.(record)
      },
      afterCompact: async (task, runtime, context) => {
        const { compactionTaskId, record, anchorEntryId, usageOutputBefore } =
          task.state.checkpoint
        await finishCompaction(
          runtime,
          context,
          compactionTaskId,
          record,
          anchorEntryId,
          usageOutputBefore,
        )
      },
    },
    abort: (_task, runtime, context) =>
      runtime.commit(
        () => ({ status: 'terminal', outcome: { status: 'aborted' } }),
        context,
      ),
  })

  const scheduleIdle = async (
    tx: Tx,
    conversationId: ConversationId,
    nowMs: number,
    tailEntryId: EntryId,
    draft: IdleDraft | undefined,
  ) => {
    if (!draft) return
    const { plan, ...rest } = draft
    const { due, refreshes } = idleAt(plan, nowMs)
    const { usage } = rest
    const spent = totalTokens(await tx.doc(UsageDoc, conversationId), 'cacheRead')
    const refreshed = usage ? refreshes * (1 - MISSED) * promptTokens(usage) : 0
    await tx.createTask(
      SparkjoyIdleTask,
      {
        ...rest,
        tailEntryId,
        due,
        idleMinutes: Math.max(1, Math.round((due - nowMs) / 60_000)),
        cacheReads: spent + refreshed,
      },
      {
        ownership: { kind: 'conversation' },
        conversationId,
        background: true,
      },
    )
  }

  const finishCompaction = async <
    I,
    S extends { phase: string },
    R extends { kind: string; compacted: boolean; compactionTaskId?: TaskId },
    H extends object,
  >(
    runtime: TaskRuntime<I, S, R, H>,
    context: Context,
    compactionTaskId: TaskId<CompactionResult>,
    record: SparkjoyVerdictRecord,
    anchorEntryId: EntryId,
    usageOutputBefore: number,
    pendingIdle?: IdleDraft,
  ) => {
    const { conversationId } = runtime
    const [outcome] = await runtime.outcomes([compactionTaskId], context)
    const { finalRecord, compacted } = finalizeVerdict(record, outcome)
    let storedRecord = finalRecord

    await runtime.commit(async tx => {
      const stillCurrent =
        !compacted && pendingIdle
          ? await isStillCurrent(tx, conversationId, anchorEntryId)
          : false
      let summaryTokens: number | undefined
      if (compacted) {
        const after = await tx.scanEntries(
          {
            conversationId,
            minEntryId: (anchorEntryId + 1) as EntryId,
            order: 'ascending',
          },
          10,
        )
        if (!after.items.some(e => e.kind === 'pi.assistant')) {
          const delta =
            totalTokens(await tx.doc(UsageDoc, conversationId), 'output') -
            usageOutputBefore
          if (delta > 0) summaryTokens = delta
        }
      }
      storedRecord =
        summaryTokens !== undefined ? { ...finalRecord, summaryTokens } : finalRecord
      ;(await tx.doc(SparkjoyDoc, conversationId)).verdicts.push(storedRecord)
      if (!compacted) {
        const { kind, reason, tokens, idleMinutes } = finalRecord
        const line = verdictLine(kind, { at: askedAt(tokens, idleMinutes) }, '', reason)
        const tail = await appendLine(tx, conversationId, anchorEntryId, line)
        if (stillCurrent) {
          await scheduleIdle(tx, conversationId, runtime.now(), tail, pendingIdle)
        }
      }
      return {
        status: 'terminal',
        outcome: {
          status: 'completed',
          result: {
            kind: storedRecord.kind,
            compacted,
            compactionTaskId,
          } as R,
        },
      }
    }, context)

    options.onVerdict?.(storedRecord)
  }

  const SparkjoyJudgeTask = defineTask<JudgeInput, JudgeCheckpoint, JudgeResult>({
    name: 'sparkjoy.judge',
    version: 1,
    initial: () => ({ phase: 'judge' }),
    phases: {
      judge: async (task, runtime, context) => {
        const { conversationId } = runtime
        const { answerEntryId } = task.input
        const doc = await runtime.snapshot(SparkjoyDoc, conversationId, context)
        const settings = effectiveSettings(defaultSettings(), doc)

        if (settings.mode === 'off') {
          await runtime.commit(
            () => ({
              status: 'terminal',
              outcome: {
                status: 'completed',
                result: { kind: 'Off', compacted: false },
              },
            }),
            context,
          )
          return
        }

        let isSubagent = false
        let answerMsg: AssistantMessage | undefined
        let tailEntryId: EntryId | undefined
        let hasQueuedInput = false
        let hasRunningCompaction = false
        await runtime.commit(async tx => {
          const conv = await tx.conversation(conversationId)
          isSubagent = conv?.owner !== undefined
          if (isSubagent) return undefined
          const entry = await tx.entry(AssistantEntry, answerEntryId)
          const msg = entry?.model?.[0]
          if (msg?.role === 'assistant') answerMsg = msg
          const state = await conversationState(tx, conversationId)
          tailEntryId = state.latest
          hasQueuedInput = state.hasQueuedInput
          hasRunningCompaction = state.hasRunningCompaction
          return undefined
        }, context)

        if (isSubagent) {
          await runtime.commit(
            () => ({
              status: 'terminal',
              outcome: {
                status: 'completed',
                result: { kind: 'Skipped (subagent)', compacted: false },
              },
            }),
            context,
          )
          return
        }

        const agent = await runtime.agent(context)
        const ref = agent.model
        const model =
          (answerMsg
            ? runtime.models.getModel(answerMsg.provider, answerMsg.model)
            : undefined) ??
          (ref ? runtime.models.getModel(ref.provider, ref.modelId) : undefined)
        if (!model) {
          await runtime.commit(
            () => ({
              status: 'terminal',
              outcome: {
                status: 'completed',
                result: { kind: 'No model', compacted: false },
              },
            }),
            context,
          )
          return
        }

        const stopReason = answerMsg?.stopReason
        const isUnfinished =
          stopReason === 'error' ||
          stopReason === 'aborted' ||
          stopReason === 'length' ||
          stopReason === 'toolUse'
        const usage = answerMsg?.usage
        const tokens = contextTokensOf(usage)
        if (
          isUnfinished ||
          tokens === undefined ||
          tailEntryId === undefined ||
          hasQueuedInput ||
          hasRunningCompaction
        ) {
          await runtime.commit(async tx => {
            const prevIdle = await sleepingIdleIds(tx, conversationId)
            await cancelSleeping(tx, prevIdle)
            return {
              status: 'terminal',
              outcome: {
                status: 'completed',
                result: {
                  kind: isUnfinished
                    ? `Skipped (${stopReason})`
                    : hasQueuedInput
                      ? 'Skipped (queued input)'
                      : hasRunningCompaction
                        ? 'Skipped (compacting)'
                        : 'No usage',
                  compacted: false,
                },
              },
            }
          }, context)
          return
        }

        const anchorEntryId = tailEntryId
        const thinkingLevel = answerMsg?.thinkingLevel ?? agent.thinkingLevel
        const resolved = await resolveFor(
          runtime,
          context,
          model,
          { tokens, usage },
          readSavedFigures(),
        )
        const { figures } = resolved
        const plan = idlePlan(
          answerMsg?.timestamp ?? runtime.now(),
          usage,
          model,
          runtime.settings.stream,
          thinkingLevel,
          options.keepsWarm?.(model.provider) ?? false,
        )
        const pendingIdle: IdleDraft | undefined =
          plan !== undefined &&
          tokens >=
            (idleStart(
              figures,
              settings.compact_bias,
              resolved.compactsAt ?? resolved.window,
            ) ?? Infinity)
            ? {
                tokens,
                usage,
                plan,
                provider: model.provider,
                modelId: model.id,
                thinkingLevel,
                agentModel: ref
                  ? { provider: ref.provider, modelId: ref.modelId }
                  : undefined,
                agentThinkingLevel: agent.thinkingLevel,
              }
            : undefined

        const { threshold, skipped } = turnEnd(
          tokens,
          figures,
          settings.compact_bias,
          resolved.window,
        )

        let evaluated: EvaluatedJudge | undefined
        if (skipped === undefined) {
          evaluated = await evaluateJudgeCall(
            runtime,
            context,
            settings,
            model,
            resolved,
            tokens,
            undefined,
            threshold,
            anchorEntryId,
            usage,
            thinkingLevel,
          )
        }

        let record: SparkjoyVerdictRecord | undefined
        let waitingCompaction = false
        await runtime.commit(async tx => {
          const stillCurrent = await isStillCurrent(tx, conversationId, anchorEntryId)
          const prevIdle = await sleepingIdleIds(tx, conversationId)

          // Cancel any prior sleeping idle tasks after table reads and before
          // other table writes (`ReadAfterWrite`).
          await cancelSleeping(tx, prevIdle)

          if (evaluated?.usage && evaluated.modelKey) {
            await recordUsage(
              tx,
              conversationId,
              'models',
              evaluated.modelKey,
              evaluated.usage,
            )
          }

          const tail =
            evaluated && stillCurrent
              ? await appendLine(tx, conversationId, anchorEntryId, evaluated.line)
              : anchorEntryId

          if (evaluated && stillCurrent && evaluated.shouldCompact) {
            const usageOutputBefore = totalTokens(
              await tx.doc(UsageDoc, conversationId),
              'output',
            )
            const compactionTaskId = await scheduleCompaction(
              tx,
              conversationId,
              runtime.taskId,
            )
            const pendingRecord = buildVerdictRecord(
              runtime.now(),
              evaluated,
              tokens,
              undefined,
              { compacted: false, compactionTaskId },
            )
            waitingCompaction = true
            return {
              status: 'waiting',
              on: [compactionTaskId],
              policy: 'allSettled',
              checkpoint: {
                phase: 'afterCompact',
                compactionTaskId,
                record: pendingRecord,
                anchorEntryId: tail,
                usageOutputBefore,
                pendingIdle,
              },
            }
          }

          // A turn end asked nothing ends the task saying why (`turnEnd`).
          let result: JudgeResult = { kind: `Skipped (${skipped})`, compacted: false }
          if (evaluated) {
            record = buildVerdictRecord(runtime.now(), evaluated, tokens, undefined, {
              dropped: !stillCurrent,
              compacted: false,
            })
            ;(await tx.doc(SparkjoyDoc, conversationId)).verdicts.push(record)
            result = { kind: record.kind, compacted: false }
          }

          // Schedule a background idle task if we didn't compact and the model
          // has a known prompt-cache TTL. `background: true` keeps `waitForIdle()`
          // unblocked while surviving restarts via durable sleep.
          if (stillCurrent) {
            await scheduleIdle(tx, conversationId, runtime.now(), tail, pendingIdle)
          }

          return {
            status: 'terminal',
            outcome: { status: 'completed', result },
          }
        }, context)

        if (!waitingCompaction && record) options.onVerdict?.(record)
      },
      afterCompact: async (task, runtime, context) => {
        const {
          compactionTaskId,
          record,
          anchorEntryId,
          usageOutputBefore,
          pendingIdle,
        } = task.state.checkpoint
        await finishCompaction(
          runtime,
          context,
          compactionTaskId,
          record,
          anchorEntryId,
          usageOutputBefore,
          pendingIdle,
        )
      },
    },
    abort: (_task, runtime, context) =>
      runtime.commit(
        () => ({ status: 'terminal', outcome: { status: 'aborted' } }),
        context,
      ),
  })

  return defineExtension({
    name: 'sparkjoy',
    tasks: [SparkjoyJudgeTask, SparkjoyIdleTask],
    hooks: [
      hook(GenerationTask, {
        afterRun: async (run, api, context) => {
          if (run.reason !== 'answer') return undefined
          const doc = await api.snapshot(SparkjoyDoc, api.conversationId, context)
          const effective = effectiveSettings(defaultSettings(), doc)
          if (effective.mode === 'off') return undefined
          const inbox = await api.snapshot(InboxDoc, api.conversationId, context)
          if ((inbox?.items.length ?? 0) > 0) return undefined
          const live = await api.snapshot(LiveDoc, api.conversationId, context)
          if ((live?.compactions?.length ?? 0) > 0) return undefined
          return {
            tasks: [hookTask(SparkjoyJudgeTask, { answerEntryId: run.answer })],
          }
        },
      }),
    ],
  })
}
