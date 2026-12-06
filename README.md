<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <img alt="sparkjoy" src="assets/logo-light.svg">
  </picture>
</h1>

[![License: MIT](https://img.shields.io/badge/license-MIT-blue?style=for-the-badge)](https://opensource.org/licenses/MIT)
[![CI](https://img.shields.io/github/actions/workflow/status/max-sixty/sparkjoy/ci.yaml?event=push&branch=main&style=for-the-badge&logo=github)](https://github.com/max-sixty/sparkjoy/actions?query=branch%3Amain+workflow%3Aci)
[![maintained with tend](https://img.shields.io/badge/maintained_with-tend-bba580?style=for-the-badge&logo=data:image/svg%2bxml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAxNiAxNiI+PGcgdHJhbnNmb3JtPSJ0cmFuc2xhdGUoMCwxNikgc2NhbGUoMC4wMTI1LC0wLjAxMjUpIiBmaWxsPSIjZmZmIiBzdHJva2U9Im5vbmUiPjxwYXRoIGQ9Ik02ODAgMTEyOCBjNjIgLTk2IDY5IC0xNzggMjAgLTI0MSAtMTcgLTIyIC0yMCAtNDAgLTIwIC0xMzQgbDEgLTEwOCAyMSAyOCBjMTEgMTYgMzAgNDcgNDIgNzAgMTIgMjIgMzIgNDkgNDYgNTkgMzcgMjcgMTE0IDM4IDE4NCAyNyA5MyAtMTUgOTQgLTE4IDQ0IC03OSAtNzIgLTg4IC0xMDkgLTExMyAtMTc2IC0xMTcgLTMxIC0yIC02NCAxIC03MiA2IC0yMyAxNSAyMSA1NiAxMDcgOTggNDAgMjAgNzEgMzggNjkgNDAgLTYgNyAtODggLTE3IC0xMjYgLTM3IC00OSAtMjUgLTEwMCAtNzggLTEyMSAtMTI1IC0xNSAtMzMgLTE5IC02NiAtMTkgLTE4OCAwIC0xNTcgOCAtMTk1IDUwIC0yMzIgMTcgLTE2IDM2IC0yMCA4NSAtMTkgNjIgMSA2MyAxIDczIC0zMiA5IC0zMiA5IC0zMyAtMjIgLTQwIC01MCAtMTIgLTEzMiAtNyAtMTY0IDEwIC00MCAyMSAtNzkgNjkgLTkyIDExNCAtNSAyMCAtMTAgMTAyIC0xMCAxODIgMCA4MCAtNSAxNjIgLTExIDE4NCAtMjIgNzkgLTEzNSAxNjYgLTIzNCAxODEgLTM3IDYgLTM1IDMgMzAgLTI4IDc4IC0zOSAxNDQgLTkxIDEzMiAtMTA0IC01IC00IC0zNyAtOCAtNzEgLTggLTc3IDAgLTExNyAyNCAtMTgyIDEwOSAtNTIgNjggLTUxIDcwIDQyIDg1IDcxIDExIDE0MyAwIDE4MyAtMjkgMTYgLTExIDQwIC00MyA1NCAtNzMgMTMgLTI5IDMyIC01OSA0MSAtNjYgMTQgLTEyIDE2IC03IDE2IDU4IDAgNTkgNCA3NyAyMyAxMDIgMTkgMjYgMjMgNDYgMjUgMTMwIDMgNjcgMCA5OSAtNyA5OSAtNyAwIC0xMSAtMjMgLTEyIC01NyAwIC0zMiAtNiAtNzYgLTEyIC05NyBsLTEyIC00MCAtMjcgMzIgYy0zNCA0MSAtNDMgOTYgLTI0IDE1MSAxNCA0MSA3NSAxNDEgODYgMTQxIDMgMCAyMSAtMjQgNDAgLTUyeiIvPjwvZz48L3N2Zz4K)](https://github.com/max-sixty/tend)
[![Claude Code plugin](https://img.shields.io/badge/Claude_Code-plugin-D97757?style=for-the-badge&logo=claude&logoColor=white)](#install)

> To truly cherish the things that are important to you, you must first discard
> those that have outlived their purpose.
>
> — Marie Kondo, _The Life-Changing Magic of Tidying Up_

sparkjoy is a Claude Code plugin that lets the model decide when to compact,
keeping the full 1M window available for work that needs it. By default, Claude
Code compacts once context passes ~367k tokens[^window], almost always mid-turn.
Because sparkjoy waits for turn ends and compacts routine work earlier, you get
near-1M effectiveness at roughly the cost of a 400K window: [19% more work per
dollar](#work-per-dollar) than the 400K default and 23% more than the full 1M
window in the cost model, replayed across 14 days of sessions.

|                    | When it compacts                                                                       |
| ------------------ | -------------------------------------------------------------------------------------- |
| `/compact`         | when you run it                                                                        |
| Claude Code        | at ~367k tokens, almost always mid-turn                                                |
| Claude Code (idle) | from 200k, just before the 1-hour cache expires[^idle]                                 |
| **sparkjoy**       | when the model decides to, at turn ends or just before an idle session's cache expires |

Context size over a session with sparkjoy, compared with replaying the same
requests under Claude Code's 400K default and its full 1M window:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-dark/038d47c6c496.svg">
  <img alt="Context per request over the first 1,169 of one session's 3,506 requests, in two panels that share the bold pink line with sparkjoy. Dots on it mark the 34 times sparkjoy checked whether to compact; 24 times the session kept going, 16 of them in a row as it grew from 445k to 700k, and 10 times it compacted, at sizes from 206k to 713k. Top, a pale blue replay at the 400K default compacts each time the context reaches about 370k, 9 times. Bottom, a pale orange replay at the full 1M window climbs to about 965k, the end of the context window, and compacts there twice. Solid dots mark sparkjoy compactions and hollow dots mark replayed compactions." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-light/6e0e4c4ac3b9.svg">
</picture>

Every request reads the full context, so the area under each line is total
tokens read. Over the whole session, the 400K default compacted mid-turn 24
times and sparkjoy never did, keeping context past 367k while the work still
needed it.

[^window]:
    Claude Code 2.1.334 (December 1, 2026) set the default auto-compact window
    to about 400K tokens, compacting at ~367k. `/config` shows it as
    Auto-compact window.

## Install

At the Claude Code prompt:

```
/plugin install sparkjoy --marketplace max-sixty/sparkjoy
```

Or in a terminal:

```
claude plugin install sparkjoy --marketplace max-sixty/sparkjoy
```

sparkjoy requires Claude Code 2.1.321 or later. `/sparkjoy report` and
`/sparkjoy bug` also require [uv](https://docs.astral.sh/uv/).

To preview verdicts without compacting, run `/sparkjoy classify`. Turn
compaction back on with `/sparkjoy on`, or hand compaction back to Claude Code
with `/sparkjoy off`.

<details>
<summary>Pi and Pi Durable</summary>

#### Pi (`@earendil-works/pi-coding-agent`)

```bash
pi install git:github.com/max-sixty/sparkjoy
```

Or try it for one session:

```bash
pi -e git:github.com/max-sixty/sparkjoy
```

Use `/sparkjoy` inside Pi to view or change settings (`on`, `classify`, `off`, `compact_bias`, `instructions`, `report`). Settings, logs, and fitted parameters are stored in `~/.pi/agent/sparkjoy/`. Run `/sparkjoy report` (requires [uv](https://docs.astral.sh/uv/)) to open a page of what sparkjoy did in your Pi sessions and what it cost. It also tunes where sparkjoy checks to how your sessions run, and saves the result to `figures.json`. Pi keeps less of the conversation after compacting than Claude Code does, so sparkjoy starts checking sooner: at about 75k tokens at a turn end and 50k in an idle session with Pi's default settings. `/sparkjoy` shows the sizes for the model in use. sparkjoy runs in interactive and RPC sessions, not in `pi -p`.

#### Pi Durable (`@earendil-works/pi-durable`)

Install sparkjoy from GitHub. It ships as TypeScript source, so your app needs to run under Bun or `tsx`, or go through a bundler that compiles TypeScript.

```bash
bun add github:max-sixty/sparkjoy
```

```ts
import { createSparkjoyDurableExtension } from 'sparkjoy/durable'
import { generateReport, readFiguresFile } from 'sparkjoy/report'

const figuresPath = './storage/sparkjoy-figures.json'

registry.install(
  createSparkjoyDurableExtension({
    mode: 'on', // 'on' | 'classify' | 'off'
    figures: () => readFiguresFile(figuresPath),
  }),
)

// Open a page of what sparkjoy did from a Pi Durable JSONL storage directory
// (requires uv) and save fitted parameters:
await generateReport({
  harness: 'durable',
  sourceDir: './storage',
  figures: figuresPath,
})
```

`generateReport` requires [uv](https://docs.astral.sh/uv/). sparkjoy stores its verdicts and any per-conversation settings in `SparkjoyDoc`, and a forked conversation starts with its parent's settings. Turn-end checks run in `GenerationTask`'s `afterRun` hook, so `waitForIdle()` returns once the check and any compaction it starts have finished. Idle checks run in a background task that `waitForIdle()` does not wait for. sparkjoy skips conversations that belong to a task, such as subagents.

</details>

## What it does

- **Asks the model [whether to compact](#how-it-decides), and compacts when it
  decides to.** sparkjoy checks at turn ends and when a session sits idle just
  before its prompt cache expires (after 55 minutes on the 1-hour cache, or 4
  minutes on the 5-minute cache). It checks only when compacting could cost less
  than keeping the context (by default from ~260k tokens at a turn end and ~165k
  in an idle session). Claude Code keeps the session marked `Working` until
  compaction finishes, so the session is ready for your next prompt.
- **Prints each verdict** in the transcript as a dim line with its reason:

  ```
  sparkjoy: Kept at 362k tokens, β 1.2 against 0.47: The README move is half done: unpushed files, a helper still running, and a page rebuild that hasn't been run yet
  sparkjoy: Compacting at 404k tokens, β 0.1 against 0.54: Move is finished and pushed; file paths, commands and conventions fit in a summary, and files can be re-read
  ```

  The `β` number estimates how much the work ahead needs this context; sparkjoy
  compacts when it falls below the threshold beside it
  ([how it decides](#how-it-decides)).

- **Fits its parameters to your sessions** and saves them for future checks.
  Running `/sparkjoy report` fits the [cost model](docs/cost-model.md) to your
  last 14 days of transcripts and opens a local report showing each parameter
  beside its default. The report compares cost, work per dollar, and mid-turn
  compactions across sparkjoy, Claude Code's 400K default, and the full 1M
  window. It also lists where sparkjoy fell short and each session with its
  checks. Everything runs locally via [uv](https://docs.astral.sh/uv/);
  transcripts never leave your machine.

<details>
<summary>Sample report</summary>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/report-dark/c7ac8b35bf2f.png">
  <img alt="A sparkjoy report for 18 November to 2 December, under the sparkjoy logo: the sessions kept more than 367k of context for 27,396 requests, up to 958k, where Claude Code's 400K default would have compacted the context first, 903 times in the middle of a turn; sparkjoy compacted 1,180 times, and the sessions cost $7,278 (33%) less than keeping the full window and $678 (5%) more than at the default; 1,709 verdicts, 1,196 compacted and 468 kept; the floors that cost least for these sessions; then a table of sessions, each with its context per request with and without sparkjoy's compactions, its verdicts and its cost." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/report-light/38a44b709c2a.png">
</picture>

</details>

- **`/sparkjoy bug`** has Claude draft a bug report from sparkjoy's settings
  and what it did in your session, without attaching the transcript. Claude
  tries to leave out personal details, and shows you the draft to check before
  filing a public issue here.

## Surprising facts about compactions

While building sparkjoy and its [cost model](#cost-model), I found some things
about compaction costs[^prices] surprisingly interesting (!):

- **Warm compaction is cheap (\~\$1); cold compaction is expensive (\~\$8).**
  Even at a full 965k context, compacting while the cache is warm costs \$1.14.
  Once the cache lapses, the same compaction jumps to \$8.41.
- **Most of a compaction's cost is reloading context, not writing the summary.**
  Generating the summary costs ~\$0.13; the cache write on the next request
  (reloading files, skills, instructions, and memory) accounts for ~\$0.82.
- **Dropping old tool results is rarely cheaper than compacting.** Prompt
  caching only reuses the prefix before the first change, so removing an old
  tool result forces the next request to rewrite everything after it. Once that
  tail passes ~130k tokens, rewriting it costs as much as a full compaction.
- **Checking with the full context costs about 1% of total session cost.**
  Across my 14 days of sessions, checks cost \$132 (1.1%). Including them,
  sparkjoy saved \$6,197 against the full 1M window and cost \$469 more than the
  400K default.
- **Recent cache-read price cuts widened the gap between reads and writes.**
  Anthropic cut cache-read prices by 80% on Fable 5.2 and 60% on Opus 5.5,
  making cache writes an even larger share of compaction cost.

[^prices]:
    Example costs above and the cost-model parameter fit use Opus 5.5 API rates;
    the 14-day comparison below prices each session at its own model's API
    rates. On a subscription, tokens count against usage limits rather than a
    direct bill, and the relative cost ratios are approximate.

## Work per dollar

Replaying my 234 sessions from November 22 to December 6, 2026 (125,891
requests) as they ran with sparkjoy's verdicts, using the same [cost
model](docs/cost-model.md#my-sessions) as `/sparkjoy report`:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-dark/b2b5a40f9b74.svg">
  <img alt="Work done against cost across 234 sessions as they ran, each as a share of the full window's. The full 1M window sits at 100% of both, on a diagonal of equal work per dollar, with an arrow pointing away from it toward more efficient. The 400K default sits slightly above the diagonal at 64% cost and 67% work done, and sparkjoy sits higher above it at 67% cost and 82% work done, labelled +19% work per dollar vs. 400K." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-light/dc68efff3509.svg">
</picture>

Across those 234 sessions (207 in agent view, where Claude Code's built-in idle
compaction does not run[^idle]), sparkjoy kept larger contexts on turns the
model chose to keep, compacted earlier when the model said to compact, and cut
mid-turn compactions from 750 to 18:

|                                               | sparkjoy | 400K default | Full 1M window |
| --------------------------------------------- | -------- | ------------ | -------------- |
| Mean context, turns after Claude said keep    | 363k     | 259k         | 520k           |
| Mean context, turns after Claude said compact | 224k     | 254k         | 559k           |
| Mid-turn compactions                          | 18       | 750          | 147            |
| Cost                                          | 67%      | 64%          | 100%           |
| Work done                                     | 82%      | 67%          | 100%           |
| Work per dollar                               | 123%     | 103%         | 100%           |

Priced at each session's own model rates, sparkjoy cost \$12,541 including \$132
(1.1%) for checks. That is 33% less than the full 1M window's \$18,738 and 4%
more than the 400K default's \$12,072, for 19% more work per dollar than the
400K default and 23% more than the full 1M window. Most of the gain over the
400K default comes from avoiding its 750 mid-turn compactions, which the cost
model prices at β = 1.5 (the median of 11 mid-turn estimates from Claude);
without that mid-turn loss, sparkjoy and the 400K default get about the same
work per dollar. See [My sessions](docs/cost-model.md#my-sessions) for terminal
replays, how mid-turn compactions are priced, and how results move with
classifier accuracy and variation in β; `/sparkjoy report` runs this same replay
on your sessions.

## How it decides

To check whether to compact, sparkjoy forks the conversation for a single
request at turn ends (where compacting is least likely to interrupt work in
progress) or just before an idle session's prompt cache expires. Because the
conversation is already in the prompt cache, the fork reads it cheaply and
returns a verdict and one-line reason in a few hundred output tokens. The fork
runs on the same model as the session, so the conversation never goes to another
model or external service.

At turn ends and in idle sessions, the prompt asks the model how much the
upcoming work gains from a larger context and gives the threshold from the [cost
model](docs/cost-model.md#the-β-threshold-at-a-turn-end) for the current context
size. The threshold is higher in an [idle
session](docs/cost-model.md#idle-sessions): if the user returns after the
renewed cache lapses, keeping the context means rewriting all of it to the cache.

### The prompt

<details>
<summary>At the end of a turn, for a 500k context, with default params</summary>

<!-- Generated from question() in hooks/decision.ts, at a turn end, by docs/embed.py; edit that function. -->

````
This message is from the sparkjoy plugin, not the user, and a program reads your reply. Your turn just ended with 500k tokens of context. Decide whether to compact the session now.

Compacting replaces the conversation with a summary of about 5k tokens. It keeps your last reply and the few messages before it word for word, so a next step written there survives. Your system prompt and tools stay, and Claude Code reloads instruction files, skills loaded so far, and up to five recently read or edited files. It takes about a minute, which delays the next turn if the user is waiting.

In sparkjoy's cost model, how much a request gets done is proportional to context size raised to the power β, so doubling the context makes a request 2^β times as effective. At β = 0.5, a request with 250k tokens gets half as much done as one with 1M. Across sessions β averages about 0.5; it can be negative when irrelevant context hurts new work, 0 when extra context adds nothing, and up to 2–3 when compacting risks a mistake.

**Estimate β** for the work you can reasonably foresee from here, weighing these:

- A significant chance that compacting now leads to a substantive mistake, because the summary drops something you need: a wrong edit, a missed decision or constraint, heading down the wrong path. That puts β at 2 to 3, since the cost model counts lost context only as slower progress. Watch for it when your last reply hands over a result whose choices aren't written down yet: users often question a choice next, and the reasons behind it are lost if they live only in context.
- Complex work that depends on detail a summary drops, such as exact output, failed attempts, what the user objected to, or a fix or design still taking shape, puts β at 1 to 2.
- If the current task needs only a few more requests, estimate β for those. Compacting once it is done means the summary only has to cover finished work.
- When the current task is finished (merged or closed out, not waiting on active rework or iteration), or the next step only reports a result or starts something new, extra context adds little or nothing: β is 0 to 0.1. If the existing context is mostly irrelevant to that new work, it can actively hurt performance on new tasks, making β negative (for example, -0.5 to -0.1).
- What re-reading files or checking git recovers adds little to β. If much of the context belongs to earlier tasks the work ahead won't use, compacting mostly drops unused history, which lowers β.

At 500k, for a session that is average in everything except β, the cost model says to compact when `β < 0.64` and keep otherwise.

The user added these instructions for this decision:
$CUSTOM_INSTRUCTIONS

Reply with only one JSON object matching this schema:

```json
{
  "type": "object",
  "properties": {
    "next": {"type": "string", "description": "what most likely comes next, in a few words"},
    "beta": {"type": "number", "description": "how much the work ahead gets out of a larger context: doubling the context makes a request 2^β times as effective"},
    "compact": {"type": "boolean", "description": "whether to compact now"},
    "reason": {"type": "string", "description": "one short line saying why"}
  },
  "required": ["next", "beta", "compact", "reason"],
  "additionalProperties": false
}
```
````

<!-- End of the generated question. -->

</details>

<details>
<summary>In a session idle for 55 minutes, for a 500k context</summary>

<!-- Generated from question() in hooks/decision.ts, in an idle session, by docs/embed.py; edit that function. -->

````
This message is from the sparkjoy plugin, not the user, and a program reads your reply. Your turn ended 55 minutes ago with 500k tokens of context, and nothing has happened since. Decide whether to compact the session now.

Compacting replaces the conversation with a summary of about 5k tokens. It keeps your last reply and the few messages before it word for word, so a next step written there survives. Your system prompt and tools stay, and Claude Code reloads instruction files, skills loaded so far, and up to five recently read or edited files. It takes about a minute, which delays the next turn if the user is waiting.

In sparkjoy's cost model, how much a request gets done is proportional to context size raised to the power β, so doubling the context makes a request 2^β times as effective. At β = 0.5, a request with 250k tokens gets half as much done as one with 1M. Across sessions β averages about 0.5; it can be negative when irrelevant context hurts new work, 0 when extra context adds nothing, and up to 2–3 when compacting risks a mistake.

**Estimate β** for the work you can reasonably foresee from here, weighing these:

- A significant chance that compacting now leads to a substantive mistake, because the summary drops something you need: a wrong edit, a missed decision or constraint, heading down the wrong path. That puts β at 2 to 3, since the cost model counts lost context only as slower progress. Watch for it when your last reply hands over a result whose choices aren't written down yet: users often question a choice next, and the reasons behind it are lost if they live only in context.
- Complex work that depends on detail a summary drops, such as exact output, failed attempts, what the user objected to, or a fix or design still taking shape, puts β at 1 to 2.
- If the current task needs only a few more requests, estimate β for those. Compacting once it is done means the summary only has to cover finished work.
- When the current task is finished (merged or closed out, not waiting on active rework or iteration), or the next step only reports a result or starts something new, extra context adds little or nothing: β is 0 to 0.1. If the existing context is mostly irrelevant to that new work, it can actively hurt performance on new tasks, making β negative (for example, -0.5 to -0.1).
- What re-reading files or checking git recovers adds little to β. If much of the context belongs to earlier tasks the work ahead won't use, compacting mostly drops unused history, which lowers β.

The session's prompt cache is about to lapse. Answering this reads the context from the cache, which renews it, so keeping costs nothing more if the user returns before it lapses again. If they return after that, the next request writes all but 33k of the context to the cache again, against about 105k after a compaction. The threshold below weighs that write by how often a user returns after the cache lapses.

At 500k, for a session that is average in everything except β, the cost model says to compact when `β < 0.91` and keep otherwise.

The user added these instructions for this decision:
$CUSTOM_INSTRUCTIONS

Reply with only one JSON object matching this schema:

```json
{
  "type": "object",
  "properties": {
    "next": {"type": "string", "description": "what most likely comes next, in a few words"},
    "beta": {"type": "number", "description": "how much the work ahead gets out of a larger context: doubling the context makes a request 2^β times as effective"},
    "compact": {"type": "boolean", "description": "whether to compact now"},
    "reason": {"type": "string", "description": "one short line saying why"}
  },
  "required": ["next", "beta", "compact", "reason"],
  "additionalProperties": false
}
```
````

<!-- End of the generated question. -->

</details>

The prompt is evaluated against recorded cases from real sessions; see
[evals/README.md](evals/README.md) for the case list, prompt comparisons, and
schema ablations.

## Settings

```
/sparkjoy on         let Claude decide when to compact (default)
/sparkjoy classify   check and show Claude's verdicts without compacting
/sparkjoy off        disable sparkjoy checks
/sparkjoy            show settings, current context vs. thresholds, latest verdict, compaction cost, and fitted figures
```

| Setting               | Default | What it controls                                                                                                                                                                                                                                                                    |
| --------------------- | ------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `mode`                | `on`    | `on`, `classify`, or `off`, matching the commands above                                                                                                                                                                                                                             |
| `compact_bias`        | `0`     | Compacts more often when positive and less often when negative (`2` halves the modeled compaction cost, `4` quarters it, `-2` doubles it); `/sparkjoy report` previews values                                                                                                       |
| `instructions`        | none    | Custom guidance appended to the prompt ([The prompt](#the-prompt))                                                                                                                                                                                                                  |
| `samples_per_million` | `1`     | How many times sparkjoy checks per 1M tokens the context grows inside a turn, past where it checks at turn ends (~260k by default). It logs each verdict for `/sparkjoy report` without acting on it or printing it; in my sessions this costs about \$0.50 a day. `0` turns it off |

These appear under sparkjoy in `/config`, or in `~/.claude/settings.json`:

```json
{
  "pluginConfigs": {
    "sparkjoy@sparkjoy": {
      "options": {
        "mode": "classify",
        "compact_bias": 1,
        "instructions": "Keep the context while a pull request awaits review."
      }
    }
  }
}
```

## Limits

- **Interactive 1M sessions only.** sparkjoy stays inactive on smaller context
  windows, in `-p` runs, and in SDK hosts.
- **Defaults are fitted to my sessions.** My sessions still hold ~140k tokens
  after a compaction (mostly instructions and skills), so by default sparkjoy
  starts checking from ~260k tokens at a turn end and ~165k in an idle session. If
  your sessions hold less after a compaction, run `/sparkjoy report` to fit your
  own parameters or set a positive `compact_bias` in [Settings](#settings).
- **Auto-compact window override.** Where Claude Code's 400K auto-compact cap is
  active, sparkjoy sets `CLAUDE_CODE_AUTO_COMPACT_WINDOW` to the full 1M window
  in Claude Code's process environment without modifying any settings file. The
  main session and subagents on the same model then compact at ~965k, the end of
  the full window, and `/context` and a status line show percentages of that
  window. Child processes inherit the variable (a nested Claude Code session
  with sparkjoy installed resets its own window; a nested `claude -p` without
  sparkjoy keeps the full window). Any window set via `/autocompact`, `/config`,
  a settings file, or `CLAUDE_CODE_AUTO_COMPACT_WINDOW` takes precedence. Use
  `/autocompact` or `/config`'s Auto-compact window between turns; mid-turn,
  Claude Code blocks both.
- **Managed accounts.** On Team/Enterprise accounts and some machines with
  managed settings, Claude Code prevents plugins from suppressing its built-in
  idle compaction, so Claude Code's idle compaction still runs even when the
  model decides to keep the context.
- **Local logs.** sparkjoy writes session logs inside Claude Code's plugin data
  folder (see [Data and network access](#data-and-network-access)) and does not
  prune old files.

## FAQ

<details>
<summary>Isn't it expensive to check with the whole context at every turn end?</summary>

Not really! Because the context is already cached, appending a short prompt is cheap. On
Opus 5.5, reading a full 1M-token window from the cache costs \$0.20, and
reading 250k costs \$0.05. Across my 234 sessions from November 22 to December 6,
sparkjoy's checks cost \$132 (1.1% of total session cost).

</details>

<details>
<summary>What if I didn't want the compaction?</summary>

Press Esc twice, select the last prompt before the compaction, and choose
Restore conversation. Because Claude Code does not create a rewind point at the
compaction itself, this steps one turn back and drops Claude's reply to that
prompt (follow
[anthropics/claude-code#112303](https://github.com/anthropics/claude-code/issues/112303)).

To stop sparkjoy from compacting in similar situations, add a rule to
[`instructions`](#settings).

</details>

<details>
<summary>How does sparkjoy differ from other compaction plugins?</summary>

Two other plugins also compact before the context window fills and avoid
interrupting mid-turn:

- [Compactly](https://github.com/swapnildahiphale/compactly) asks Sonnet on
  every user prompt past 150k tokens whether the work has reached a natural
  break, and compacts before sending the prompt if so. After a turn that
  commits, pushes, or opens a pull request, it also compacts if no new prompt
  arrives within 55 minutes.
- [claude-smart-compact](https://github.com/mdseyam-as/claude-smart-compact)
  compacts at every turn end past 180k tokens unless another message arrives
  first. It asks Haiku whether the task is finished to pick the wait time (60
  seconds or up to 8 minutes), and compacts immediately at turn ends once the
  context reaches 350k.

Both plugins base their decision on fewer than 8,000 characters of the
transcript, and neither tells the model what keeping or compacting costs.
sparkjoy asks the session's own model over the full cached transcript and gives
it the threshold from the cost model for the current context size.

</details>

<details>
<summary>Does sparkjoy work in subagents?</summary>

No. sparkjoy only manages compaction in the main conversation; subagents keep
Claude Code's built-in compaction (at ~965k on a 1M model while sparkjoy is on).
Claude Code's plugin APIs for reading usage, forking a conversation, and
triggering compaction currently target only the main thread. Until subagents
are exposed, you can set `autoCompactWindow` in a custom subagent
definition to cap its window earlier.

</details>

<details>
<summary>sparkjoy compacts once my work is finished, just before I close the session. Isn't that a waste?</summary>

Only a tiny one. Most of a compaction's cost is the cache write on the request
that follows it: at 500k tokens, that accounts for \$0.82 of the \$1.05 total
([Costs](docs/cost-model.md#costs)). Closing the
session right afterward avoids that \$0.82; the compaction itself costs \$0.23
(\$0.10 to read the warm cached context plus \$0.13 for the summary).

Continuing the session after its cache expires forces the next request to
rewrite the entire uncompacted context to the cache: \$3.73 at 500k tokens, or
\$2.89 more than resuming after a compaction. Compacting at the end of a task
therefore costs less on average if at least 1 in 12 sessions resumes later.
`/sparkjoy report` tracks how often a session never resumes after a compaction
and how often it resumes after the cache expires (across my November 18–22
sessions, all 470 of sparkjoy's compactions were followed by another request,
107 after the cache expired).

</details>

<details>
<summary>Why does a session waiting on background work show a verdict every few minutes?</summary>

Claude's turn ends each time it stops to wait, whether for you or for a
background command, subagent or monitor it started. When that work finishes,
Claude Code starts a new turn with its result. A session waiting on long runs
therefore ends many short turns, and sparkjoy checks at each one after the
context passes ~260k tokens (the default). Claude
usually decides to keep the context while the work is mid-task, and to compact
once the work is finished, even while CI or another background run continues,
since no one waits for that compaction.

</details>

<details>
<summary>Why does a verdict say sparkjoy missed the prompt cache?</summary>

That message means the check read less than 90% of the session context from the
cache (in `read 31k of 162k`, the 31k is roughly the shared system prompt and
tools).

The usual cause is signing in to another account, at a turn end or while the
session sat idle: the cache belongs to the account's organization, so a switch
empties it for every session at once. An idle check can also miss when a slow
final request used up the 1-minute margin on the 5-minute cache or the 5-minute
margin on the 1-hour cache before sparkjoy fired.

`/sparkjoy report` lists each miss beside how many other sessions lost their
cache at the same time, which makes an account switch easy to spot. For misses
that no other session shared, run `/sparkjoy bug checks keep missing the
cache`.

</details>

<details>
<summary>How do I keep sparkjoy up to date?</summary>

Claude Code leaves auto-update disabled for plugins installed from GitHub. Ask
Claude to turn it on for sparkjoy, or open `/plugin`, select sparkjoy in the
Marketplaces tab, and enable it there. Until then, sparkjoy checks GitHub once a
day and prints an update notice when a newer commit has been out for at least 24
hours (skipped if Claude Code updates or nonessential traffic are disabled).

</details>

## Data and network access

sparkjoy sends your conversation only to the model your session already uses,
through your Claude Code account or model provider. Outside that, it asks GitHub
once a day whether a newer version is out, and files a bug report there only
when you approve the draft.

<details>
<summary>Files, commands, and network requests</summary>

- **Model checks.** Checks at turn ends, when idle, and during a turn ask your
  session's own model. During a turn, sparkjoy watches context growth before
  each request and occasionally runs a check; it never changes a request, a
  reply, or a tool call.
- **Local files.** Logs and fitted figures (`figures.json`) live in Claude
  Code's plugin data folder, `~/.claude/plugins/data/sparkjoy-<marketplace>/`
  (`sparkjoy-sparkjoy` for this repository). Each JSONL log records timestamps,
  token counts, your settings including your instructions, and each verdict with
  Claude's reason and note on the work ahead. `/sparkjoy report` reads local
  transcripts in `~/.claude/projects` (or `$CLAUDE_CONFIG_DIR/projects`), writes
  an HTML report to your temp folder, and saves `figures.json`. `/sparkjoy
  report` and `/sparkjoy bug` run locally through `uv` (which may download
  Python and `numpy` on first use) and never upload your transcripts; `/sparkjoy
  bug` files a report only after you approve the draft.
- **Commands and settings.** `/sparkjoy on`, `classify`, and `off` update
  sparkjoy's `mode` setting; `/sparkjoy report` and `/sparkjoy bug` ask Claude
  to run that skill (`bug` includes the session ID and current `/sparkjoy`
  settings). sparkjoy watches `/compact` so an in-flight check drops its verdict
  instead of compacting twice. Where it raises Claude Code's 400K auto-compact
  cap (see [Limits](#limits)), it sets `CLAUDE_CODE_AUTO_COMPACT_WINDOW` and
  `SPARKJOY_AUTO_COMPACT_WINDOW` in Claude Code's process environment, clearing
  them while `/autocompact` or `/config` is open so you can still change that
  setting.
- **GitHub access.** When installed from this repository's default branch with
  auto-update off, sparkjoy asks `api.github.com` once a day whether a newer
  commit is out
  (`GET https://api.github.com/repos/max-sixty/sparkjoy/compare/<commit>...HEAD?per_page=1`,
  sending only the installed commit hash and a `sparkjoy` user-agent). Two
  sessions starting at the same moment can both ask. sparkjoy skips this when
  `DISABLE_UPDATES`, `DISABLE_AUTOUPDATER`, or
  `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` is set, when auto-update is on or
  controlled by managed settings or `--settings`, or when installed from a fork,
  mirror, branch, tag, local folder, or versioned package. `/sparkjoy bug`
  writes a local draft and files a public issue on `max-sixty/sparkjoy` only
  after you review and approve it.

</details>

## Cost model

sparkjoy's defaults come from a model comparing the cost of keeping a growing
context against the cost of compacting it, fitted to my sessions.

<!-- Generated from docs/cost-model.md by docs/embed.py; edit that file. -->
<details>
<summary>The cost model</summary>

This model weighs the cost of keeping a growing context against the cost of
compacting it, and derives sparkjoy's turn-end and idle thresholds. Its figures
compare sparkjoy with Claude Code's 400K default (auto-compacting at 367k) and
the full 1M window (auto-compacting at 965k, the default until December 2026).

Concrete figures use Opus 5.5 1-hour cache list prices and parameters fitted to
my 163 sessions from November 18 to 22, 2026[^sessions], except the 14-day
replay under [My sessions](docs/cost-model.md#my-sessions), which prices each session at its own
model's list prices. Relative figures compare against the full 1M window unless
they name the 400K default.

The model builds in steps, adding one piece at a time:

- **[Costs](docs/cost-model.md#costs):** steady context growth and equal effectiveness per
  request, giving the cost-only floor.
- **[Cost and effectiveness](docs/cost-model.md#cost-and-effectiveness):** adds context-dependent
  effectiveness $`\beta`$, giving the turn-end threshold.
- **[Varying β across turns](docs/cost-model.md#varying-β-across-turns):** lets $`\beta`$ vary
  across turns with a per-turn classifier.
- **[Idle sessions](docs/cost-model.md#idle-sessions):** adds prompt-cache expiry when a session
  sits idle.
- **[My sessions](docs/cost-model.md#my-sessions):** replays 14 days of sessions with sparkjoy's
  verdicts and checks how results move with classifier accuracy and variation in
  $`\beta`$ on the 163 November 18–22 sessions.

### Costs

The analytical model treats a session as repeating cycles: after a compaction,
context starts at $`K`$ and grows by $`g`$ tokens per request until the next
compaction at $`X`$. Costs are in cached reads (the price of reading one token
from the prompt cache, \$0.20 per million tokens on Opus 5.5).

<details>
<summary>Model symbols</summary>

**Variables**

| Symbol | Definition                                                                                                  |
| ------ | ----------------------------------------------------------------------------------------------------------- |
| $`x`$  | Context size of a request, in tokens. Over each cycle between compactions, $`x`$ grows from $`K`$ to $`X`$. |
| $`X`$  | Context size at which the session compacts, in tokens.                                                      |

**Functions**

| Symbol      | Definition                                                                                                                                 |
| ----------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| $`c(x)`$    | Cost of a request at context size $`x`$, in cached reads: $`c(x) = h\,x + c_0`$.                                                           |
| $`F(X)`$    | Cost of compacting at context size $`X`$, in cached reads: $`F(X) = F_0 + X`$.                                                             |
| $`\eta(x)`$ | Effectiveness of a request at context size $`x`$: $`\eta(x) = (x / 1\text{M})^\beta`$.                                                     |
| $`J(X)`$    | Cost per unit of effectiveness when compacting at $`X`$: total cycle cost (requests plus compaction) divided by total cycle effectiveness. |

**Parameters**

| Symbol    | Definition                                                                                                                                                                                  |
| --------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| $`K`$     | Post-compaction context size (tokens): first request after compaction (system prompt, tools, instructions, summary, recent messages, re-attached files) plus files re-read right afterward. |
| $`g`$     | Context growth per request (tokens) from tool results, read files, and output.                                                                                                              |
| $`P`$     | System prompt and tools (tokens), kept in a cross-session cache so compaction does not rewrite them.                                                                                        |
| $`N`$     | Output of the compaction request (tokens): an analysis (dropped by Claude Code) plus the summary.                                                                                           |
| $`w`$     | Price of writing one token to the cache, in cached reads.                                                                                                                                   |
| $`o`$     | Price of one output token, in cached reads.                                                                                                                                                 |
| $`\beta`$ | Elasticity of request effectiveness with respect to context size: doubling context multiplies effectiveness by $`2^\beta`$.                                                                 |
| $`h`$     | Average per-request cost of holding one token in context (cached reads), blending normal reads (1) with cache-lapse rewrites ($`w`$).                                                       |
| $`c_0`$   | Fixed per-request cost (cached reads): output, uncached input, and cache write for $`g`$ new tokens, minus $`(h - 1)(P + g)`$ to avoid charging lapses on $`P`$ or double-counting $`g`$.   |
| $`F_0`$   | Fixed compaction cost (cached reads): compaction output plus cache-write premium for $`K - P`$ rebuilt tokens, $`F_0 = oN + (w - 1)(K - P)`$.                                               |
| $`\ell`$  | Probability that an idle check is followed by a user return after the renewed cache has lapsed, causing a cache write.                                                                      |
| $`e`$     | Probability that an idle check is followed by no further requests (session ends).                                                                                                           |

**Results**

| Symbol         | Definition                                                                                                                                          |
| -------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| $`X^*(\beta)`$ | Most efficient threshold (tokens) minimizing $`J`$ at a given $`\beta`$. $`X^*(0)`$ minimizes raw token cost alone.                                 |
| $`\beta^*(x)`$ | Turn-end $`\beta`$ threshold at context $`x`$: compacting at $`x`$ beats any later compaction when $`\beta < \beta^*(x)`$ (the inverse of $`X^*`$). |
| $`V(x)`$       | Value of keeping the context at $`x`$ over compacting there, in cached reads (0 from $`X^*(\beta)`$ onward).                                        |

</details>

A request at context $`x`$ costs $`c(x) = h\,x + c_0`$. Here $`c_0`$ is the
fixed per-request cost covering output, uncached input, and writing the $`g`$
new tokens, while $`h`$ blends normal cache reads, 1 cached read per token, with
occasional cache-lapse rewrites at $`w`$ per token outside the shared
$`P`$-token system prompt and tools. A warm compaction at $`X`$ reads $`X`$
tokens and writes $`N`$ output tokens at $`o`$ cached reads each; the next
request then writes the rebuilt $`K - P`$ tokens to the cache, paying $`w - 1`$
above a normal read per token:

$`\displaystyle F(X) = F_0 + X, \qquad F_0 = o\,N + (w - 1)(K - P)`$

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-dark/8ebeffabc02a.svg">
  <img alt="Two panels on the same $0 to $1.20 scale against the context x, from 0 to 965k; parts named in orange are fitted to the sessions. Top, a request's cost by part with the cache warm, the fixed parts at the bottom: output and uncached input, and the cache write of the new tokens, about $0.027 together; above them the cache read of the context, the only part that grows; $0.055 in all at 139k and $0.167 at 700k. Bottom, F(x), a compaction's cost by part, about $1 at any context: the compaction request's output, $0.13; the cache write of the context after it, $0.82, in three bands by source, the summary and the rest of the context $0.17, files re-attached or read again $0.12, and skills, instructions and memory $0.52; and the cache read of the context, the only part that grows; $1.09 at 700k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-light/fb8ab447643b.svg">
</picture>

A warm compaction costs about \$1 at most sizes[^parts], rising to \$1.14 at
965k. Its fixed part, $`F_0 = 4.75\text{M}`$ cached reads, is \$0.13 for the
summary and \$0.82 for the next request's cache write rebuilding reloaded files,
skills, instructions, and memory. Larger contexts recover that cost in fewer
requests: 9 at 700k, 18 at 400k, and 73 at 200k.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-payback-dark/488cb82af32a.svg">
  <img alt="Later requests until a compaction pays for itself, against the context it compacts. The curve falls steeply from above 100 just past 139k, the context after a compaction, to 73 requests at 200k, where each later request reads 61k less, 18 at 400k, reading 261k less, and 9 at 700k, reading 561k less, then flattens toward 6 near 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-payback-light/9eaf54ad005c.svg">
</picture>

When every request is equally effective regardless of context size, the
$`\beta = 0`$ case below, compacting early spends too much on compactions and
compacting late spends too much reading context. Average cost per request
reaches its minimum where it equals the marginal cost of one more request,
giving the cost-only floor $`X^*(0)`$:

$`\displaystyle X^*(0) = K + \sqrt{\frac{2g\,(F_0 + K)}{h}}`$

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-dark/ae73a93a6b07.svg">
  <img alt="Eight panels, two rows by four columns, in symbols without figures. Columns: compact early, compact at X*(0), compact late, and the full window, where the session compacts at the window's end. Top row, the context: a sawtooth rising from K to the column's X and dropping back to K, with many short teeth when compacting early and one long tooth under the full window. Bottom row, cost per request: the request's own cost, rising with the context, with its share of the compaction ending its cycle on top, thick when compacting early and thin when late. A line marks each column's mean cost per request, lowest at X*(0)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-light/fc633d9d0e73.svg">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-dark/0c6a745c962b.svg">
  <img alt="Cost per request against the compaction threshold X, in symbols without figures. The average, a request's cost with its share of the compaction included, falls steeply from just above K to its minimum at X*(0), then rises slowly to the full window near its end, where a hollow dot marks it. The marginal cost, a straight grey line from K, rises through the minimum, where a filled dot labelled min(cost) at X*(0) marks the crossing." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-light/2e22dc540187.svg">
</picture>

Below $`X^*(0)`$, compacting costs more than keeping the context even when extra
context adds zero value, so sparkjoy never checks at turn ends below $`X^*(0)`$.

With [my sessions' parameters](docs/cost-model.md#parameter-values), $`X^*(0)`$ is 259k tokens,
cutting average cost per request from \$0.151 under the full 1M window
to \$0.084:

$`\displaystyle X^*(0) = 138.7\text{k} + \sqrt{\frac{2 \cdot 1627 \cdot (4.75\text{M} + 138.7\text{k})}{1.107}} = 138.7\text{k} + 119.9\text{k} = 259\text{k}`$

### Cost and effectiveness

When a larger context makes requests more effective, compacting also lowers
effectiveness on the smaller-context requests afterward. The cost model treats a
request's effectiveness as a power law in its context size $`x`$, so doubling
context multiplies effectiveness by $`2^\beta`$:

$`\displaystyle \eta(x) = \left(\frac{x}{1\text{M}}\right)^\beta`$

Higher $`\beta`$ represents work that depends on earlier conversation detail,
and $`\beta = 0`$ reduces to [Costs](docs/cost-model.md#costs). Transcripts do not measure
$`\beta`$ directly, so comparisons that assume one $`\beta`$ for all work use a
base case of $`\beta = 0.5`$, where a request at 250k is half as effective as
one at 1M:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-dark/079c9517a0c6.svg">
  <img alt="Effectiveness η(x), relative to a request at 1M, against the context x, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker. β = 0 is flat at 100%; the others rise from 0 to 100% at 1M, β = 1 in a straight line." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-light/72f3930e9a05.svg">
</picture>

Over a cycle from $`K`$ to $`X`$ at $`1/g`$ requests per token, the most
efficient threshold $`X^*(\beta)`$ minimizes cost per unit of effectiveness
$`J(X)`$, which is the same as maximizing work per dollar:

$`\displaystyle J(X) = \frac{g\,F(X) + \int_K^X c(x)\,dx}{\int_K^X \eta(x)\,dx}`$

At $`\beta = 0.5`$, $`X^*(0.5)`$ is 380k tokens, cutting cost per unit of
effectiveness by 13.8% against the full 1M window, and the optimum is flat: any
threshold from 311k to 476k stays within 1 percentage point:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-dark/ae5c48b07ea8.svg">
  <img alt="Two panels against the compaction threshold from 139k to 965k, each relative to the full window, where the session compacts at its end, 965k. Top, a request's cost and its effectiveness, each averaged over a cycle. The cost, its share of the compaction included, is the same at any β: it falls steeply from 139k to its lowest, 56% at 259k, and rises to 100% at 965k. The effectiveness, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker, is flat at 100% for β = 0, and for the others rises from 72%, 52% and 25% at 139k to 100% at 965k. The cost line drops below the lines for β of 0, 0.25 and 0.5 at 157k, 171k and 213k and stays below them to 965k, and it is above the line for β = 1 everywhere. Bottom, their ratio, cost per unit of effectiveness, for the same β. The first three fall steeply from 139k to a minimum and rise to 100% at 965k; dots mark the minima: 55.6% at 259k for β = 0, 69.9% at 295k for 0.25 and 86.2% at 380k for 0.5. β = 1 stays above 100% and falls to it at 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-light/ce1a043f57c3.svg">
</picture>

#### The β threshold at a turn end

Inverting $`X^*(\beta)`$ gives $`\beta^*(x)`$: the largest $`\beta`$ for which
compacting at a turn end with context $`x`$ costs no more per unit of
effectiveness than any later compaction up to the end of the 1M window. Below
$`X^*(0) = 259\text{k}`$, $`\beta^*(x)`$ is 0; above 259k, $`\beta^*(x)`$ rises
with context:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-dark/3e1f0e4fec42.svg">
  <img alt="The turn-end β threshold β*(x) against context size x from 0 to 965k. Below 259k, sparkjoy does not check. From 259k, β*(x) rises steeply from 0 through 0.50 at 380k (the base case) and 0.64 at 500k, then flattens toward 0.81 at 965k, the window limit. The shaded region below the curve compacts (β < β*(x)); the region above keeps the context (β ≥ β*(x))." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-light/bfd1bc89abfe.svg">
</picture>

At each turn end past $`X^*(0)`$, [sparkjoy's prompt](README.md#the-prompt)
asks the session's model to estimate $`\beta`$ for the upcoming work and gives
$`\beta^*(x)`$ as the decision threshold. Because $`\eta(x)`$ prices lost
context only as slower progress rather than outright mistakes, the prompt
tells the model to set $`\beta > 1`$ whenever compacting risks a substantive
error.

To compact more or less often, the `compact_bias` setting scales modeled
compaction cost by $`2^{-\text{bias}/2}`$ (`2` halves it, `4` quarters it, `-2`
doubles it). A positive bias raises $`\beta^*(x)`$, so sparkjoy compacts more
often; a negative bias lowers it.

<details>
<summary>Optimality condition and modeling assumptions</summary>

$`J`$ reaches its minimum at $`X^*(\beta)`$, where the marginal cost per unit of
effectiveness from one extra request (its cost $`c(X)`$ plus the $`g`$ tokens
it adds to the compaction read) equals the cycle average:

$`\displaystyle \frac{c(X^*) + g}{\eta(X^*)} = J(X^*)`$

Because $`\eta`$ depends only on context size, the cost model treats a
post-compaction request at $`K`$ as equally effective to an uncompacted request
at $`K`$.

</details>

### Varying β across turns

A single threshold compacts every kind of work at the same size: the 400K
default compacts context-heavy turns at 367k just like routine ones, and the
full 1M window keeps routine turns on a large context they gain little from. A
per-turn classifier compacts each stretch of work at its own threshold
$`X^*(\beta)`$: early for routine turns, and late or at the window limit for
context-heavy turns. The cached reads for the classifier's checks come to about 1% of session cost.

How much classification gains over a single cap depends on two unmeasured
inputs: how widely $`\beta`$ varies across turns, and how accurately the
session's model separates routine from context-heavy work. Misclassifying
context-heavy work as routine compacts it early, so accuracy matters more as
high-$`\beta`$ work becomes more sensitive to lost context.
[My sessions](docs/cost-model.md#my-sessions) replays both.

### Idle sessions

Once the prompt cache lapses, compacting must rewrite the full context to the
cache first: at 500k tokens, compaction jumps from \$1.05 warm to \$4.69 cold,
and at 965k from \$1.14 to \$8.41:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-dark/b99efb49c28e.svg">
  <img alt="A compaction's cost by part after the prompt cache lapses, against the context x, from 0 to 965k, in dollars; parts named in orange are fitted to the sessions. At the bottom, as in the chart of F(x) above, the compaction request's output and the cache write of the context after it, in three bands, about $0.95 together at any context. Above them, the cache write of the context after a lapse grows with the context, and the cache read of the context lies on top. In all, $2.29 at 200k against $0.99 while the cache holds the context, $4.69 at 500k against $1.05, and about $8.41 at 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-light/12331fd6f485.svg">
</picture>

To avoid cold rewrites, sparkjoy checks an idle session once before its cache
expires: at 55 minutes on the 1-hour cache, or 4 minutes on the 5-minute cache.
Because running that check reads the context, it also renews the cache for
another full lifetime, so keeping the context risks a cold write only if you
return after the renewed cache expires. In my sessions, past idle pauses split
into three outcomes:

- **Return within the renewed window** (37% on 1-hour; 22% on 5-minute): the
  renewed cache is still warm, so keeping the context avoids an extra cache write.
- **Return after the renewed cache lapses** (probability $`\ell`$: 57% on 1-hour;
  76% on 5-minute): the next request rewrites all $`x - P`$ tokens outside the
  shared system prompt, paying $`w - 1`$ cached reads per token above a read.
- **Never return** (probability $`e`$: 7% on 1-hour; 2% on 5-minute): keeping
  the context is free, whereas compacting wastes $`x + oN`$ on an unused
  summary.

An idle session compacts when the expected cold-write cost of keeping the
context is at least what compacting gives up: the remaining value $`V(x)`$ of
continuing the current cycle if the session resumes, plus the wasted summary if
it ends.

$`\displaystyle \ell\,(w - 1)(x - P) \ge (1 - e)\,V(x) + e\,(x + oN)`$

Because that cold-write risk rises with context size, idle sessions compact
earlier than active turn ends: even at $`\beta = 0`$, compacting costs less than
keeping from 164k tokens on the 1-hour cache and 155k on the 5-minute cache,
where sparkjoy starts [checking idle sessions](README.md#the-prompt). For each
$`\beta`$, an idle session compacts once its curve drops below the green
cold-write risk line: from 164k at $`\beta = 0`$, 185k at $`\beta = 0.5`$, and
653k at $`\beta = 1`$, work that a turn end would keep until the window fills.
At 200k, that means compacting whenever $`\beta < 0.62`$:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-dark/6d892c562e17.svg">
  <img alt="What compacting an idle session gives up, and what keeping its context risks, in dollars, against the context x when the session goes idle, in two panels: on the left from 139k to 250k, with a key, and on the right from 139k to 965k, where the left panel's range is shaded. The cache write that keeping risks, ℓ(w − 1)(x − P), is a green line rising from $0.46 at 139k to $4.11 at 965k. What compacting gives up is a curve for each β of 0, 0.25, 0.5 and 1, on one blue ramp, darker for a larger β on the light page and lighter on the dark one, with the base case, β = 0.5, drawn thicker; each is valued to 965k, where the session compacts on its own. Each starts at $0.92 at 139k. The curves for β of 0, 0.25 and 0.5 fall below $0.05 by 240k, 270k and 340k, and cross the line at 164k, 171k and 185k, marked and named in the left panel, where the curve for β = 1 rises off its top. In the right panel the curve for β = 1 rises to $3.02 near 510k, crosses the line at 653k, and falls to $0.02 at 965k. A dot marks each crossing, from which an idle session compacts work at that β." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-light/92ccf1b85d72.svg">
</picture>

<details>
<summary>Derivation of V(x) and cost-only idle replay</summary>

Compacting at $`x`$ starts a new cycle at $`K`$, while keeping lets the current
cycle run on to a later compaction. When each later request's effectiveness is
priced at $`J(X^*)`$, keeping the context is worth $`V(x)`$ cached reads more
than compacting in a session that continues to compact by 965k:

$`\displaystyle V(x) = \frac{1}{g} \max_{x \le X \le 965\text{k}} \int_x^X \big(J(X^*)\,\eta(y) - c(y) - g\big)\,dy`$

$`V(x)`$ is 0 from $`X^*(\beta)`$ onward; at $`\beta = 0`$ below $`X^*(0)`$,
$`V(x) = h\,(X^*(0) - x)^2 / 2g`$. At $`\ell = e = 0`$, the idle inequality
reduces to compacting from $`X^*(\beta)`$ as at a turn end. At $`x = K`$,
compacting gives up about \$0.92, roughly the compaction's own cost, for any
$`\beta`$; at 164k, the cache-write risk and what compacting gives up at
$`\beta = 0`$ both equal \$0.58.

In a cost-only replay of my sessions, with sparkjoy checking at turn ends from
259k, compacting idle sessions from 164k cuts total cost by 1.8% compared with
never compacting them, and starting idle checks anywhere from 140k to 170k comes
within 0.1 percentage points of the replay's best start at 150k.

</details>

### My sessions

Direct transcript replay keeps every logged request fixed and moves only the
compactions, capturing uneven turn growth, long turns, cache lapses, and
sessions that end early. In **agent view**, Claude Code's built-in idle
compaction does not run[^idle]; interactive **terminal** sessions run it at 200k
before the 1-hour cache expires, so baselines are reported for both.

#### Last 14 days

The README's headline comparison replays my 234 sessions from November 22 to
December 6, 2026 (125,891 requests; 207 in agent view, 1,834 verdicts, 1,007
sparkjoy compactions) as they ran, using the same replay as `/sparkjoy report`
and pricing each session at its own model's list prices. Each turn after a
verdict that recorded $`\beta`$ (125 turns in this window) uses that $`\beta`$;
every other turn uses the base case $`\beta = 0.5`$.

Mid-turn compactions are priced the same way for every policy (sparkjoy, 400K
default, and full 1M window). After a mid-turn compaction from context
$`x_{\text{pre}}`$, each remaining request in that turn at context
$`x \le x_{\text{pre}}`$ does
$`(x / x_{\text{pre}})^{\max(\beta, \beta_{\text{mid}})}`$ of what a request at
$`x_{\text{pre}}`$ would have done, returning to $`\eta(x)`$ if context grows
past $`x_{\text{pre}}`$. Across the 11 mid-turn samples logged in this window,
the median is $`\beta_{\text{mid}} = 1.50`$; `/sparkjoy report` uses the median
of your own logged mid-turn samples once at least 5 are logged, falling back to
`1.5`.

Work at different values of $`\beta`$ cannot be added directly, because $`\eta`$
measures each $`\beta`$'s work against a 1M request at that same $`\beta`$. So
the replays compare two policies request by request: each request's work under
one policy divided by its work under the other, weighted by an ordinary
request's cost (its cached context read plus input and output, excluding
compaction summaries and cache writes). That weighted ratio is a Fisher index.
Because three pairwise Fisher indexes need not agree, the GEKS index scores each
policy by the geometric mean of its Fisher indexes against all three, so any two
policies compare directly by their scores. Cost and work below are relative to
the full 1M window:

| Metric                                         | sparkjoy       | 400K default   | Full 1M window  |
| ---------------------------------------------- | -------------- | -------------- | --------------- |
| Requests per compaction                        | 122            | 157            | 728             |
| Mid-turn compactions                           | 18             | 750            | 147             |
| Mean context (turns after Claude said keep)    | 363k           | 259k           | 520k            |
| Mean context (turns after Claude said compact) | 224k           | 254k           | 559k            |
| Cost                                           | 67% (\$12,541) | 64% (\$12,072) | 100% (\$18,738) |
| Work done                                      | 82%            | 67%            | 100%            |
| Work per dollar                                | 123%           | 103%           | 100%            |

As the sessions ran, sparkjoy gets 19% more work per dollar than 400K and 23%
more than 1M, spending \$132 (1.1%) on checks and keeping 13% of requests above
400k (versus 0% under 400K). Replayed as if all 234 sessions ran in interactive
terminal, where Claude Code's idle compaction runs on both baselines, sparkjoy
gets 13% more work per dollar than 400K and 7% more than 1M (78% cost and 84%
work done, versus 73% cost and 69% work for 400K; 18 mid-turn compactions
against 655 and 72).

#### Mixed-β replays

To test sensitivity to how widely $`\beta`$ varies across turns and how
accurately the model classifies turns, I also replayed all 67,388 requests from
my 163 sessions of November 18–22, 2026[^sessions] (144 in agent view) with
5-turn stretches of two kinds of work: 75% at $`\beta = 0.25`$ and 25% at
$`\beta = 1.25`$, for a mean $`\beta = 0.5`$. sparkjoy compacts only at turn
ends and when idle (as it runs), and every arm prices mid-turn compactions
identically at $`\beta_{\text{mid}} = 1.5`$.

On that base mix with a perfect classifier in agent view, sparkjoy costs 75% and
gets 101% work done (30% more work per dollar than 400K and 35% more than 1M),
versus 65% cost and 67% work done for 400K. Modeled work exceeds 100% of the
full 1M window because the full window hits 965k mid-turn 66 times while
turn-end sparkjoy rarely hits 965k mid-turn. In
terminal sessions, sparkjoy gets 24% more work per dollar than 400K and 15% more
than 1M (88% cost and 101% work done, versus 74% cost and 68% work for 400K).

#### Across spreads of β

Holding mean $`\beta = 0.5`$, the agent-view replays vary, in 5-turn stretches,
how far $`\beta`$ differs between the 75% of low- and 25% of high-$`\beta`$
turns:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-spread-dark/cce08f78532a.svg">
  <img alt="Work per dollar in agent view, as a share of the full window's, against how far the two kinds of work differ in β, with the mean β held at 0.5: from β = 0.5 for both at the left, through the base case (β = 0.25 for three quarters of turns and 1.25 for the quarter that need a large context), to β = 0 and 2 at the right. The full 1M window is a flat line at 100%. sparkjoy rises across the spread from 128% at the left through 135% at the base case to 146% at the right. The 400K default stays near 104% from the left through the base case, then drops to 97% at the right." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-spread-light/b182fc307961.svg">
</picture>

Across every spread, sparkjoy gets 28% to 46% more work per dollar than the full
1M window and 23% to 49% more than 400K, rising as the two kinds of work
diverge. The 400K default gets 4% more than 1M at uniform $`\beta = 0.5`$ and at
the base case above, then drops to 3% less than 1M at the widest spread
($`\beta = 0`$ and $`\beta = 2`$), where sparkjoy gets 49% more work per dollar
than 400K. Even when all turn-end work has uniform $`\beta = 0.5`$, sparkjoy
still gets 23% more work per dollar than 400K in agent view (and 18% more in
terminal) because sparkjoy waits for turn ends while 400K compacts mid-turn.

#### Classifier accuracy

On the same mix, a classifier right 90% of the time gets 22% to 28% more work
per dollar than 400K and 13% to 33% more than 1M. Even one that guesses at
chance (50%) gets 13% to 19% more than 400K and 5% to 24% more than 1M because
compacting only at turn ends keeps mid-turn compactions rare:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-accuracy-dark/1c99381ac3e0.svg">
  <img alt="More work per dollar where work differs, against how often the model gives the next turn's β right, from 50% to 100%, each kind of work compacting at turn ends and when idle where the check's rule compacts the β it is given; each line is the mean of the replays without and with Claude Code's idle compaction, its band the two. Against the 400K default it rises from 16.0% at 50% to 27.1% at 100%; against the full window, from 14.4% at 50% to 24.9% at 100%." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-accuracy-light/0ce8ce4b33d3.svg">
</picture>

#### Turn-end timing

Because long turns overshoot their threshold before ending and sessions often
end before filling the window, the replay's most efficient turn-end threshold at
a single $`\beta`$ sits below the steady-state formula's: at $`\beta = 0.5`$
with no idle compaction, the replay does best at 280k (saving 15.4%), while the
steady-state formula puts the optimum at 380k (saving 13.8% in the analytical
model).
Plotting both against Claude Code's 400K default, which compacts at 367k, shows
why the default works well near $`\beta = 0.5`$ yet compacts too early once
$`\beta`$ passes about 0.65. The replay's optimum is 460k at 0.7 and 620k at 0.8:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-threshold-dark/ee35d6b2de24.svg">
  <img alt="Most efficient threshold against β from 0 to 1, with 90% bands. The steady-state model's, compacting after any request (grey), rises from 259k at β = 0 to 380k at 0.5, crosses 400k at 0.53 and reaches 965k, the end of the context window, from 0.81. The replay's most efficient turn-end threshold (black) stays lower: 210k from β = 0 to 0.15, 220k from 0.2 to 0.3, 260k at 0.35, 280k from 0.4 to 0.5, 310k from 0.55 to 0.6, 400k at 0.65, 460k at 0.7, 470k at 0.75, 620k from 0.8 to 0.85, then 860k from 0.9 to 1. A vertical line marks the base case, β = 0.5; horizontal lines mark 259k (where sparkjoy starts checking at turn ends), 367k (Claude Code's 400K default, dashed blue), and 965k (the window limit)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-threshold-light/b7ef17029263.svg">
</picture>

Even so, using the steady-state $`\beta^*(x)`$ and idle rules comes within
0.2–0.3 percentage points of the replay's own fitted optima on mixed work, so
sparkjoy computes thresholds from the steady-state formulas rather than
replaying transcripts.

<details>
<summary>Mid-turn timing breakdown and unmeasured inputs</summary>

At uniform $`\beta = 0.5`$ with idle checks from 164k, no Claude Code idle
compaction, and mid-turn compactions priced at $`\beta_{\text{mid}} = 1.5`$:

- Compacting after any request at 400k saves 9.6% with 267 mid-turn
  compactions (the best any-request threshold, 630k, saves 12.9% with 95
  mid-turn compactions). Compacting only at turn ends at 350k saves 16.6%
  with 0 mid-turn compactions, and adding a mid-turn backstop adds no gain.
- Starting checks anywhere from 259k to 500k at turn ends stays within 1
  percentage point of the best pair (350k at turn ends and 164k in idle
  sessions), which saves 16.2% in agent view and 5.5% in terminal (including
  checks); 259k / 164k saves 15.5% and 4.7%. On the 5-minute cache, idle
  checks from 155k raise savings from 22.3% to 23.4%.

| Model input                             | Status in measured sessions                                                                                                                                                                                   |
| --------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| How widely $`\beta`$ varies across work | Estimated by verdicts that recorded $`\beta`$ (125 turns in the 14-day window), not measured by A/B outcome. Continuing the same task once from a compaction and once from the full context would measure it. |
| Extra loss of a mid-turn compaction     | Estimated by mid-turn samples (median $`\beta_{\text{mid}} = 1.50`$ across 11 samples in the 14-day window), not measured by A/B outcome. Priced identically across all arms in every replay.                 |
| Classifier accuracy                     | Not measured. Grading verdicts against subsequent turns (such as whether post-compaction turns re-read dropped files) would measure it.                                                                       |

</details>

#### Parameter values

Across parameters, $`\beta`$ moves $`X^*`$ most, from 295k at $`\beta = 0.25`$
to the full window at $`\beta = 1`$, followed by $`K`$ and $`g`$: a [setup with
few instructions or skills](https://github.com/anthropics/claude-code/issues/87602)
has $`K`$ ≈ 60k–70k, putting $`X^*(0.5)`$ at 260k–275k. Across their 90%
intervals in my sessions, no measured parameter shifts $`X^*(0.5)`$ across more
than a 10k-token span:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-sensitivity-dark/943cd6164a27.svg">
  <img alt="Horizontal bars at β = 0.5, one for each parameter measured in the sessions and one for β, from the most efficient threshold with the parameter halved (open dot) to the threshold with it doubled (filled dot), with a thick segment where the threshold lies across a measured parameter's 90% interval, and a vertical line at the most efficient threshold with every parameter as measured, 380k. β: 295k to 965k, the end of the context window. K: 274k to 582k. g: 300k to 512k. P: 394k to 347k. h, with what it adds to one read halved and doubled: 390k to 362k. N: 373k to 393k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-sensitivity-light/4c3219399277.svg">
</picture>

<details>
<summary>My sessions' parameter values, thresholds, and 90% intervals</summary>

| Parameter                                                  | Value                       | Source                                                                                                                                                                                                                                                                                                                               |
| ---------------------------------------------------------- | --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| $`K`$, context after a compaction                          | 139k                        | Measured[^sessions] (90% interval: 135k–142k): 128k on the first request after compaction plus 11k of files re-read in the next few requests.                                                                                                                                                                                        |
| $`g`$, context growth per request                          | 1,627                       | Measured (1,585–1,667): mean growth per request, excluding the first few requests after compaction (already counted in $`K`$).                                                                                                                                                                                                       |
| $`P`$, system prompt and tools                             | 33.5k                       | Measured (33.3k–33.5k).                                                                                                                                                                                                                                                                                                              |
| $`h`$, average per-request cost per token                  | 1.11                        | Measured (1.09–1.12): cache reads blended with cache-lapse rewrites (excluding lapses on the first request after compaction). Most lapses happened within 1 hour, indicating cache invalidation rather than expiry.                                                                                                                  |
| $`N`$, output of the compaction request                    | 6.4k                        | Measured (6.3k–6.6k): median 11.9k-character summaries at 0.54 output tokens per character of summary, more than text's ~0.4 per character, because the request first writes an analysis that Claude Code drops. Across 13 rebuilt eval compactions, the ratio's 90% interval was 0.49–0.59 ($`N`$ = 5.8k–7.0k); none used thinking. |
| $`w`$, cache-write price                                   | 40 cached reads             | List price for 1-hour cache (25 cached reads for 5-minute cache).                                                                                                                                                                                                                                                                    |
| $`o`$, output-token price                                  | 100 cached reads            | List price.                                                                                                                                                                                                                                                                                                                          |
| $`\beta`$, context-effectiveness exponent                  | 0.5                         | Assumed base case (250k is half as effective as 1M).                                                                                                                                                                                                                                                                                 |
| $`\ell`$, probability of a cache write after an idle check | 57%                         | Measured (51%–63%): of 198 turn ends at context $`K`$ or larger after which the session sat idle long enough for an idle check, those where the next request came after the renewed cache lapsed (76% on 5-minute cache).                                                                                                            |
| $`e`$, probability a session ends after an idle check      | 7%                          | Measured (4%–10%): of those same 198 turn ends, those with no further requests (2% on 5-minute cache).                                                                                                                                                                                                                               |
| $`c_0`$, fixed cost of a request                           | 131k cached reads (\$0.026) | Derived.                                                                                                                                                                                                                                                                                                                             |
| $`F_0`$, fixed cost of a compaction                        | 4.75M cached reads (\$0.95) | Derived.                                                                                                                                                                                                                                                                                                                             |

**Derived thresholds and actual-run 90% intervals**, by resampling sessions:

| Derived figure                                                          | Point estimate | 90% interval | Notes                                                    |
| ----------------------------------------------------------------------- | -------------- | ------------ | -------------------------------------------------------- |
| $`X^*(0)`$, where turn-end checks start ($`\beta = 0`$)                 | 259k           | 253k–263k    | Cost-only floor                                          |
| $`X^*(0.5)`$, steady-state base case                                    | 380k           | 372k–386k    | Steady-state optimum at $`\beta = 0.5`$                  |
| Replay turn-end optimum ($`\beta = 0.5`$)                               | 280k           | 270k–320k    | Single-$`\beta`$ turn-end replay without idle checks     |
| Where idle checks start ($`\beta = 0`$, 1-hour cache)                   | 164k           | 160k–168k    | 155k on the 5-minute cache                               |
| Actual-run cost savings vs. 1M (Nov 18–22, as sessions ran)             | 30%            | 28%–32%      | Costliest quarter of sessions: 16%–43% (median 33%)      |
| Actual-run cost savings vs. 400K (Nov 18–22, as sessions ran)           | −8%            | −10% to −6%  | Costliest quarter of sessions: −31% to +3% (median −10%) |
| Actual-run cost savings vs. 1M (Nov 18–22, terminal, idle compaction)   | 18%            | 16%–20%      | Costliest quarter of sessions: 4%–30% (median 20%)       |
| Actual-run cost savings vs. 400K (Nov 18–22, terminal, idle compaction) | −11%           | −14% to −10% | Costliest quarter of sessions: −35% to −2% (median −12%) |

</details>

#### Fitting it to your sessions

`/sparkjoy report` fits this model to your last 14 days of transcripts and saves
your parameters so sparkjoy uses them instead of mine. Turn-end checks then
start at your $`X^*(0)`$ and idle checks start where your $`\ell`$ and $`e`$
first make compacting cheaper than keeping. Fitting needs at least a few compactions in the 14-day window to estimate $`K`$
and $`N`$, and some idle sessions above $`K`$ to estimate $`\ell`$ and $`e`$.

### Prices by model

<details>
<summary>Model prices, fixed compaction costs, and most efficient thresholds</summary>

| Model                 | Cached read (per 1M tokens) | Cache write (in cached reads) | Output token (in cached reads) | Fixed compaction cost | Most efficient threshold, $`X^*(0.5)`$ |
| --------------------- | --------------------------- | ----------------------------- | ------------------------------ | --------------------- | -------------------------------------- |
| Opus 5.5              | \$0.20                      | 40                            | 100                            | \$0.95                | 380k                                   |
| Sonnet 5.5            | \$0.10                      | 40                            | 100                            | \$0.47                | 380k                                   |
| Fable 5.2             | \$0.20                      | 80                            | 200                            | \$1.92                | 533k                                   |
| Haiku 5.5, above 100k | \$0.05                      | 20                            | 50                             | \$0.12                | 292k                                   |

Prices are for the 1-hour cache. Other sections use Opus 5.5, except the 14-day
replay in [My sessions](docs/cost-model.md#my-sessions), which uses each session's own model.

</details>

### Questions about the model

<details>
<summary>Has anyone modeled this before?</summary>

The closest cost model, [Cheng's](https://doi.org/10.5281/zenodo.21236704) from
July 2026, frames restarting a prompt-cached session as an economic order
quantity and ski-rental problem, pricing the rebuild at the cache-write rate.
Both it and [Nadir's cost
rule](https://getnadir.com/blog/mask-dont-summarize-agent-context-cache-cost/)
assume a request gets the same amount done at any context size. Empirical
studies from August to October 2026 sweep compaction thresholds on benchmarks
([Satish et al.](https://arxiv.org/abs/2609.32961), [Nguyen et
al.](https://arxiv.org/abs/2609.26779)) or measure what compaction drops
([Salle et al.](https://arxiv.org/abs/2610.31778),
[Liu](https://arxiv.org/abs/2608.16370)); Salle et al. find similar accuracy
across thresholds from 160k to 380k. None model effectiveness as a function of
context size or restrict compaction to turn ends.

</details>

<details>
<summary>Why a power law?</summary>

A power law has a single parameter with a plain meaning: doubling context
multiplies effectiveness by $`2^\beta`$, regardless of starting size. Because
$`J`$ only evaluates $`\eta`$ between 139k and 965k (fewer than three doublings),
a saturating curve behaves similarly over that range. The two forms differ on
whether doubling from 400k to 800k helps as much as doubling from 150k to 300k.
For comparison, a logarithmic curve $`\eta = \ln(x / 45\text{k})`$ matched to
$`\beta = 0.5`$ at 150k puts the most efficient threshold at 404k, saving 16.1%
against 1M, compared with 380k saving 13.8% under the power law.

</details>

<details>
<summary>What would put the most efficient threshold near 700k?</summary>

A request at 700k costs about \$0.18 versus about \$0.06 at 150k, so compacting
there recovers its \$1.09 cost within 9 requests, fewer than a median turn's 11
requests. Reaching a most efficient threshold of 700k requires $`\beta = 0.75`$,
where a post-compaction request gets only 23% as much done as one at 1M, and
even then compacting at 700k gets only 0.8% more work per dollar than the full
1M window.

</details>

<details>
<summary>Why check at every turn end, even minutes after a decision to keep the context?</summary>

A session waiting on background commands, subagents, or monitors ends a turn
each time one reports, so sparkjoy can check several times in a few minutes.
Skipping a check saves a cached context read, but when the model would have
compacted, skipping leaves subsequent turns on the larger context until the next
check or an idle pause.

Replaying the 221 turn-end checks from my 50 sessions on December 3–4, 2026,
totaling \$1,300 in turn cost, under four skip rules:

| Skip a check when                                            | Skipped | Compactions put off | Saves   | Costs    | Net       |
| ------------------------------------------------------------ | ------- | ------------------- | ------- | -------- | --------- |
| a background task the session started is still running       | 126     | 29                  | \$12.34 | \$162.67 | −\$150.33 |
| it comes under 5 minutes after a decision to keep            | 49      | 8                   | \$4.75  | \$5.15   | −\$0.40   |
| the context grew under 10k since a decision to keep          | 54      | 11                  | \$5.24  | \$14.61  | −\$9.37   |
| it follows a decision to keep and a turn of under 4 requests | 44      | 3                   | \$4.07  | \$1.44   | +\$2.63   |

Time and small context growth do not indicate whether work has finished: turns
that merge a PR or read passing CI are short and often trigger compaction. Even
the best rule saves only 0.2% of session cost while adding a cutoff that drifts
as sessions change, so sparkjoy checks at every turn end past $`X^*(0)`$.

</details>

[^sessions]:
    My 163 sessions from November 18 to 22, 2026, all on the 1-hour cache.
    Measured parameters carry 90% intervals from resampling sessions.
    [`model/docs.py`](model/docs.py) writes every figure to
    [`docs/figures.json`](docs/figures.json). Costs use Opus 5.5 1-hour cache
    list prices unless noted; on a subscription, tokens count against usage
    limits rather than a direct bill, and the relative cost ratios are
    approximate. Replayed as sparkjoy ran, the sessions match logged transcript
    costs within 3%.

[^idle]:
    Claude Code's idle compaction compacts conversations of 200k+ tokens just
    before the 1-hour cache expires, in interactive terminal, VS Code, and
    desktop Code-tab sessions (when
    [`idleCompaction`](https://code.claude.com/docs/en/settings-reference#idlecompaction)
    is enabled, the default). It [does not
    run](https://github.com/anthropics/claude-code/issues/103866) in
    `claude --bg` or agent-view (`claude agents`) sessions, where 207 of my 234
    sessions in the 14-day window (and 144 of 163 in the parameter fit) ran. Because sparkjoy replaces idle compaction with its own idle
    check, enabling idle compaction in replay changes only the baselines without
    sparkjoy.

[^parts]:
    Every component except the context read is measured across all 67,388
    requests in my sessions. The post-compaction cache write is broken down by
    characters contributed per source to the first request after each of the 478
    compactions and the requests following it, converted at characters per token
    fitted to logged usage (`model/context.py`).

</details>
<!-- End of the generated copy. -->
