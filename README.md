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

sparkjoy is a Claude Code plugin that lets Claude decide when to compact,
keeping the full 1M window available for work that needs it. Since Dec 1, Claude
Code defaults to compacting once the context passes about 370k tokens, almost
always while Claude is still working[^window]. Against that default, sparkjoy
gets [20% more work done per dollar](#work-per-dollar), though as my sessions
ran it cost 8% more _per request_.

The ways a Claude Code session gets compacted, with and without sparkjoy:

|                     | When it compacts                                                 |
| ------------------- | ---------------------------------------------------------------- |
| `/compact`          | when you run it                                                  |
| Claude Code         | at ~370k tokens (~965k with `/autocompact 1M`), usually mid-turn |
| Claude Code (idle)  | from 200k, just before the 1-hour cache expires[^idle]           |
| **sparkjoy**        | at a turn end from 250k, if the model says to                    |
| **sparkjoy** (idle) | from 175k, just before the cache expires, if the model says to   |

Context size over a session with sparkjoy, compared
with what the same requests would have carried under Claude Code's 400K default
and its full 1M window:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-dark/6e60eb9ed929.svg">
  <img alt="Context per request over the first 1,169 of one session's 3,506 requests, in two panels that share the line with sparkjoy. Dots on it mark the 34 times sparkjoy asked whether to compact; 24 times the session kept going, 16 of them in a row as it grew from 445k to 700k, and 10 times it compacted, at sizes from 206k to 713k. Top, a replay at the 400K default compacts each time the context reaches about 370k, 9 times. Bottom, a replay at the full 1M window climbs to about 965k before each of Claude Code's two compactions. A dot in the line's colour marks each compaction." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-light/b5bb1b377ff7.svg">
</picture>

Every request reads the full context, so the area under each line is total
tokens read. Over the whole session, the 400K default compacted mid-turn 24
times and sparkjoy never did. sparkjoy kept context past 370k while the model
judged the work still needed it.

[^window]:
    Claude Code 2.1.334 set the auto-compact window on most models to about
    400K tokens (compacting at ~370k), and is rolling the change out across
    accounts. `/config` shows it as Auto-compact window.

## Install

At the Claude Code prompt:

```
/plugin install sparkjoy --marketplace max-sixty/sparkjoy
```

Or in a terminal:

```
claude plugin install sparkjoy --marketplace max-sixty/sparkjoy
```

To preview sparkjoy's verdicts without compacting anything, run
`/sparkjoy classify`. Turn sparkjoy compaction back on anytime with
`/sparkjoy on`.

sparkjoy decides when to compact, up to the full window. If you set a window
with `/autocompact`, Claude Code still compacts when the context reaches it.
`/sparkjoy off` hands compaction back to Claude Code. Subagents keep Claude
Code's compaction ([FAQ](#faq)).

On Team and Enterprise plans, Claude Code doesn't let plugins stop its
compactions, so run `/autocompact 1M` too ([Limits](#limits)).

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

Use `/sparkjoy` inside Pi to view or change settings (`on`, `classify`, `off`, `floor`, `idle-floor`, `lean`, `instructions`). Settings and logs are stored in `~/.pi/agent/sparkjoy/`.

#### Pi Durable (`@earendil-works/pi-durable`)

```ts
import { createSparkjoyDurableExtension } from 'sparkjoy/durable'

registry.install(
  createSparkjoyDurableExtension({
    mode: 'on', // 'on' | 'classify' | 'off'
  }),
)
```

Verdicts and optional per-conversation overrides are persisted in `SparkjoyDoc`, and idle checks run as background durable tasks so `waitForIdle()` stays unblocked.

</details>

## What it does

- **Asks the session's model whether to compact now**, and compacts if the model
  says yes. It checks at the end of a turn, and when a session sits idle just
  before its prompt cache expires (after 55 minutes on the 1-hour cache, or 4
  minutes on the 5-minute cache). Claude Code keeps the session marked `Working`
  until compaction finishes, so the session is ready for the next prompt.
- **Prints each verdict** in the transcript as a dim line with its reason. In
  the session plotted above, sparkjoy kept the context while a README move was
  half done:

  ```
  sparkjoy: Kept at 362k tokens: The README move is half done: unpushed files, a helper still running, and a page rebuild that hasn't been run yet
  ```

  Once the changes landed on `main`, it compacted:

  ```
  sparkjoy: Compacting at 404k tokens: Move is finished and pushed; file paths, commands and conventions fit in a summary, and files can be re-read
  ```

- **Logs what it sees and decides locally**, outside the transcript, as JSON
  lines in `log/<session>/<day>.jsonl` inside its data folder
  (`~/.claude/plugins/data/sparkjoy-sparkjoy/`): each turn end and idle check,
  with why it asked nothing where it didn't, each verdict, and each compaction
  it sees, including Claude Code's own and those sparkjoy holds off. Each verdict
  entry records what the dim transcript line leaves out: context size in
  tokens, the figures shown in the prompt, the model's full answer, and how much
  the check read from the prompt cache. `/sparkjoy report` reads these logs,
  and uninstalling sparkjoy deletes the data folder along with them.

- **`/sparkjoy report`** opens a local page for your sessions over the last 14
  days: the context they kept past Claude Code's 400K default, what that cost
  against the default and against the full window, and every verdict. It also
  fits the [cost model](#cost-model) to those sessions and saves the parameters
  for future checks. Everything runs locally via
  [uv](https://docs.astral.sh/uv/), and transcripts never leave the machine.

<details>
<summary>Sample report</summary>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/report-dark/c7ac8b35bf2f.png">
  <img alt="A sparkjoy report for 18 November to 2 December, under the sparkjoy logo: the sessions kept more than 367k of context for 27,396 requests, up to 958k, where Claude Code's 400K default would have compacted the context first, 903 times in the middle of a turn; sparkjoy compacted 1,180 times, and the sessions cost $7,278 (33%) less than keeping the full window and $678 (5%) more than at the default; 1,709 verdicts, 1,196 compacted and 468 kept; the floors that cost least for these sessions; then a table of sessions, each with its context per request with and without sparkjoy's compactions, its verdicts and its cost." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/report-light/38a44b709c2a.png">
</picture>

</details>

- **`/sparkjoy bug`** drafts a bug report from the session transcript,
  sparkjoy's settings, and a description of what went wrong, then files an issue
  here once approved. Whenever a sparkjoy line reports a bug (such as a failed
  check), the next line suggests running `/sparkjoy bug`.

## Surprising facts about compactions

Building the [cost model](#cost-model) turned up a few things about compaction
costs that surprised me[^prices]:

- Compacting while the cache is warm is cheap. Even at the full window's 965k
  tokens, a warm compaction costs \$1.14.
- Missing the cache is very expensive. Once the cache lapses, that same 965k
  compaction jumps to \$8.41.
- Generating the summary is a small part of the cost. The summary is about 5k
  tokens, so the compaction request's output (including the analysis the model
  produces first, which Claude Code drops) accounts for \$0.13 of the \$1.14.
- Most of the cost (\$0.82) is the cache write on the next request after
  compaction, mostly reloading files, skills, instructions, and memory.
- Because that cache write dominates, other ways to shrink the context, like
  dropping old tool results, are rarely cheaper. Prompt caching only reuses the
  prefix before the first change, so dropping old tool results forces the next
  request to write everything after the earliest dropped result back to the
  cache. Once that rewritten tail reaches about 130k tokens, it costs as much as
  a full compaction.
- Asking with the full context is cheap next to what compaction timing costs.
  Across my sessions, checks cost \$43 (under 1% of spend). Net of check costs,
  sparkjoy saved \$2,892 against the full window and cost \$467 more than the
  400K default, which compacts earlier and mid-turn.
- Recent cache-read price cuts made this cost shape much sharper: Fable 5.2 and
  Opus 5.5 cut cache-read prices by 80% and 60% respectively.

[^prices]:
    Prices throughout are Opus 5.5 API rates. On a subscription, the same usage
    costs a small fraction of these dollar amounts, though the ratios between
    cache reads, cache writes, and output remain broadly the same.

## Work per dollar

What my sessions from November 18 to 22 would get done and cost[^sessions] in
the cost model's [base case where work
differs](docs/cost-model.md#work-that-differs-in-β), replayed with sparkjoy and
at Claude Code's full 1M window and 400K default:

<!-- Generated from docs/cost-model.md's Results by docs/embed.py; edit that file. -->

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-dark/5bd2fb290ac2.svg">
  <img alt="Work done against cost in agent view, each as a share of the full window's, in the cost model's base case where work differs. The full 1M window sits at 100% of both, on a diagonal of equal work per dollar, with an arrow pointing away from it toward more efficient. The 400K default sits below the diagonal, with 4% less work per dollar than the full window. sparkjoy sits above it, with 20% more work per dollar than the 400K default and 15% more than the full window." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-light/70e5c20f1e59.svg">
</picture>

In this case, the work a request gets done grows with its context: a lot for the
quarter of turns that need a large context, and a little for the rest. Claude
Code compacts both kinds at the same size. sparkjoy, if it judges every turn's
work right, compacts work that gains little once the context passes 310k, and
leaves work that gains a lot to Claude Code's compaction near the full window
unless the session goes idle, when it compacts from 175k.
In agent view, where most of my
sessions ran, that gets 20% more work done per dollar than the 400K default and
15% more than the full window. In a terminal, where Claude Code also compacts
idle sessions[^idle], sparkjoy gains less ([Results for my
sessions](docs/cost-model.md#results-for-my-sessions)). If every request gains alike from a larger
context, sparkjoy gets about as much work per dollar as the default, since its
judgment then has nothing to tell apart.

Each replay serves the same requests, so a session is as long under all three.
What differs is how often each compacts and how much context a request carries.
In agent view, with sparkjoy judging every turn right, and cost and work as
shares of the full window's:

|                                      | sparkjoy | 400K default | Full 1M window |
| ------------------------------------ | -------- | ------------ | -------------- |
| Requests per compaction              | 125      | 169          | 949            |
| Mean context, all requests           | 251k     | 244k         | 472k           |
| Mean context, turns that gain little | 215k     | 245k         | 474k           |
| Mean context, turns that gain a lot  | 361k     | 244k         | 466k           |
| Cost                                 | 65%      | 65%          | 100%           |
| Work per request                     | 75%      | 62%          | 100%           |
| Work per dollar                      | 115%     | 96%          | 100%           |

sparkjoy compacts more often than the 400K default, and its requests carry a
little more context on average. They get more done because sparkjoy keeps a
large context only in the turns that gain a lot from it, and compacts the rest
sooner than the default does.

The replays behind these figures let sparkjoy compact after any request, though
it compacts only between turns. Waiting for a turn to end gets about 4% less
work per dollar than that. It comes out ahead once a compaction in the middle of
a turn loses an extra 8% of the context, beyond what one between turns loses
([Mid-turn or at a turn end](docs/cost-model.md#mid-turn-or-at-a-turn-end)).

As the sessions ran, sparkjoy cost 30% less than the full window and 8% more
than the 400K default.

<!-- End of what sparkjoy saves. -->

`/sparkjoy report` replays your own sessions the same way, against both
windows.

## How it decides

sparkjoy asks the session's model whether now is a good time to compact at the
end of every turn once the context reaches 250k tokens, and just before an idle
session's prompt cache expires from 175k tokens. Turn boundaries are when
earlier details in the context are most likely no longer needed.

To check, sparkjoy forks the conversation for a single request. Because the
conversation is already in the prompt cache, the fork reads it cheaply and gets
back a verdict and a one-line reason in about 100 tokens. Claude Code sends the
fork to the same model running the session, so the conversation never goes to
another model or external service.

The prompt asks whether the next turns are likely to need details a summary
would drop (such as failed attempts or a design still taking shape), and tells
the model how many requests a compaction will take to pay for itself at the
current context size.

### The prompt

<details>
<summary>At the end of a turn, for a 500k context, with default params</summary>

<!-- Generated from question() in hooks/decision.ts, at a turn end, by docs/embed.py; edit that function. -->

````
Decide whether to compact this session now. This request comes from the sparkjoy plugin, not from the user, and a program reads your answer.

Your turn just ended, with 500k tokens of context. A compaction would cut it to about 142k, and pays for itself once the session runs 14 more requests that need nothing it dropped (a turn runs a median of 9). Keeping only puts the compaction off: Claude Code compacts on its own at 967k, about 287 requests from now, in the middle of a turn.

A summary drops detail: exact output, what was tried and failed, what the user objected to and why, the state of a design or fix still taking shape. Work that iterates with the user on something just shown, or takes up a half-done fix or design, needs that detail; after a compaction it re-reads and re-runs what it can and loses the rest. Work that only reports a result, or starts something new, needs no more than a summary. Nearly every long transcript is mostly finished work, so that alone is no reason to compact.

Weigh the saving against what losing that detail would cost the next turns.

The user added these instructions for this decision:
$CUSTOM_INSTRUCTIONS

Answer with nothing but one JSON object that matches this schema, filling its fields in the order listed:

```json
{
  "type": "object",
  "properties": {
    "next": {"type": "string", "description": "what most likely comes next, in a few words"},
    "needs_detail": {"type": "boolean", "description": "whether the next turns will need detail a summary drops"},
    "compact": {"type": "boolean", "description": "whether to compact now"},
    "reason": {"type": "string", "description": "one short line saying why"}
  },
  "required": ["next", "needs_detail", "compact", "reason"],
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
Decide whether to compact this session now, before its prompt cache lapses. This request comes from the sparkjoy plugin, not from the user, and a program reads your answer.

Your turn ended 55 minutes ago, and nothing has happened since. The context holds 500k tokens, and the prompt cache holding it lapses within a few minutes, so the next request will write all but 30k of it to the cache again, against about 112k after a compaction.

A summary drops detail: exact output, what was tried and failed, what the user objected to and why, the state of a design or fix still taking shape. Work that iterates with the user on something just shown, or takes up a half-done fix or design, needs that detail; after a compaction it re-reads and re-runs what it can and loses the rest. Work that only reports a result, or starts something new, needs no more than a summary. Nearly every long transcript is mostly finished work, so that alone is no reason to compact.

Compact: once the cache lapses, keeping makes the next request write the whole context to the cache again, which costs more than recovering what a summary drops, even in the middle of a task.

The user added these instructions for this decision:
$CUSTOM_INSTRUCTIONS

Answer with nothing but one JSON object that matches this schema, filling its fields in the order listed:

```json
{
  "type": "object",
  "properties": {
    "next": {"type": "string", "description": "what most likely comes next, in a few words"},
    "needs_detail": {"type": "boolean", "description": "whether the next turns will need detail a summary drops"},
    "compact": {"type": "boolean", "description": "whether to compact now"},
    "reason": {"type": "string", "description": "one short line saying why"}
  },
  "required": ["next", "needs_detail", "compact", "reason"],
  "additionalProperties": false
}
```
````

<!-- End of the generated question. -->

</details>

Running `/sparkjoy report` fits these parameters to your own sessions.

### Evals

<details>
<summary>Verdicts in cases from my sessions</summary>

Each case is labeled from what the session did next. Every eval run rebuilds
the exact forked request sparkjoy would have sent at that point from the
session's records, using the prompts above (turn-end runs from November 25–26,
2026; idle runs from November 30)[^evals]:

| Cases                                                                                | Context   | Label   | Matching runs |
| ------------------------------------------------------------------------------------ | --------- | ------- | ------------- |
| Six that finished a piece of work                                                    | 294k–739k | compact | 24 of 24      |
| One that paused to ask a question containing everything the next turn needed         | 479k      | compact | 4 of 4        |
| Three in the middle of a task                                                        | 519k–569k | keep    | 16 of 18      |
| One in the middle of a task, 112k short of Claude Code's compaction limit            | 853k      | compact | 0 of 2        |
| Seven idle for 55 minutes (the six cases labeled keep, plus one after a task landed) | 210k–569k | compact | 21 of 21      |

Because sparkjoy only checks turn ends starting at 250k tokens, the table leaves
out a natural break at 210k labeled keep. Two keep cases added on November 30
(at 360k and 366k) don't have turn-end runs yet. Some labels are also uncertain,
since they record what the session did next rather than what it needed
([Where this leaves them](evals/README.md#where-this-leaves-them)).

An earlier prompt version that itemized every figure behind the costs compacted
in all 12 mid-task runs. Dropping that breakdown gets the model to keep context
mid-task, though its verdict then tracks its judgment about needed detail
regardless of the stated context size. Across three prompt wordings, telling the
model the context was 300k, 500k, 700k, or 900k never shifted a case's verdict
in step with size, and across five wordings the model kept context in all 16
runs at two moments whose context really held 853k and 928k tokens
([Size](evals/README.md#size)).

Although the hook only reads `compact` and `reason`, the schema asks for `next`
and `needs_detail` first because without them the model rarely keeps context. On
mid-task cases, an earlier wording kept context in 13 of 16 runs with those two
fields versus 3 of 16 without them (p = 0.001). Adding them costs about 20
output tokens per check.

</details>

[^evals]:
    The [evals](evals/README.md) test the prompt on recorded cases from my
    sessions.

## Settings

```
/sparkjoy on         ask and compact when the model says to (default)
/sparkjoy classify   ask and show each verdict without compacting
/sparkjoy off        disable sparkjoy checks
/sparkjoy            show the current mode, floors, and any lean
```

| Setting        | Default                     | What it controls                                                                                                                  |
| -------------- | --------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| `mode`         | `on`                        | `on`, `classify`, or `off`, matching the commands above                                                                           |
| `floor`        | fitted by report, else 250k | Minimum context (in tokens) before sparkjoy checks at a turn end                                                                  |
| `idle_floor`   | fitted by report, else 175k | Minimum context (in tokens) before sparkjoy checks an idle session                                                                |
| `lean`         | `0`                         | Divides the compaction cost used in the turn-end prompt by 2^lean (so `1` halves it and `-1` doubles it), without changing floors |
| `instructions` | none                        | Custom guidance appended to the prompt ([The prompt](#the-prompt))                                                                |

These appear under sparkjoy in `/config`, or in `~/.claude/settings.json`:

```json
{
  "pluginConfigs": {
    "sparkjoy@sparkjoy": {
      "options": {
        "mode": "classify",
        "floor": 300000,
        "idle_floor": 200000,
        "lean": 1,
        "instructions": "Keep the context while a pull request awaits review."
      }
    }
  }
}
```

## Limits

- sparkjoy only runs in interactive sessions with a 1M-token context window (the
  window size its defaults are fitted to). It stays inactive in `-p` runs and
  SDK hosts.
- The default floors (250k tokens at turn ends and 175k when idle) are fitted to
  my sessions ([Floors](docs/cost-model.md#floors)), which still hold about 139k
  tokens after a compaction, much of it from my instructions and skills. If your
  sessions hold less after compaction, lower floors will save more. Run
  `/sparkjoy report` to fit the floors to your own usage, or set them manually
  in [Settings](#settings).
- sparkjoy holds off Claude Code's idle compaction[^idle] in a session it checks
  when idle itself, so the model decides before the cache lapses. On accounts
  where Claude Code compacts a 1M session from 367k, sparkjoy also holds off its
  compactions within a turn until 967k, where Claude Code compacts a whole 1M
  window, so the model decides at turn ends. From there Claude Code
  still compacts, mid-turn if a turn fills the window. A threshold you set with
  `/autocompact` stands, and subagents compact as they would without sparkjoy.
- Claude Code doesn't tell plugins why it compacts, so on those accounts, below
  967k, sparkjoy also holds off the rare compaction Claude Code needs within a
  turn, such as the one auto mode asks for when the transcript outgrows its
  safety check. If tool calls are refused for that check, or Claude Code says
  the context limit is reached, run `/compact`.
- On organization accounts (Team, Enterprise) and some machines with managed
  settings, Claude Code doesn't let plugins hold off its compaction, so it still
  compacts on its own (at about 370k unless you raise the window with
  `/autocompact`).
- I run sparkjoy without `/autocompact`. If you enable it, keep its threshold
  above sparkjoy's turn-end floor; at or below the floor, Claude Code compacts
  mid-turn whenever the context hits that limit, so the context is always below
  the floor when a turn ends and sparkjoy never gets to ask.

## FAQ

<details>
<summary>Isn't it expensive to ask with the whole context at every turn end?</summary>

No. Because the context is already cached, appending a short prompt to it is
cheap. On Opus 5.5, reading a full 1M-token window from the cache costs \$0.20,
and reading at sparkjoy's 250k floor costs \$0.05. Across my sessions from
November 18 to 22, sparkjoy's checks came to less than 1% of total session cost.

</details>

<details>
<summary>Why does a verdict say sparkjoy missed the prompt cache?</summary>

That message means the check read less than 90% of the session context from the
cache. In `read 31k of 162k`, the 31k is roughly the system prompt and tools
(which Claude Code caches across sessions), and 162k is the check's total input.

If the preceding turn just wrote to the cache, a miss is a bug. In that case the
verdict says `after missing the prompt cache the turn had just written to`,
followed by a line suggesting `/sparkjoy bug`.

For an idle check, which fires just before the cache expires, the cache can
already be gone for two normal reasons:

- Prompt caches belong to an account's organization, so signing in to another
  account while a session sits idle causes a cache miss in every session that
  runs after the sign-in.
- sparkjoy waits 4 minutes on the 5-minute cache and 55 minutes on the 1-hour
  cache from the end of the turn, whereas the cache lifetime starts when the
  turn's last request was sent. If that last request took more than a minute (or
  over five minutes on the 1-hour cache) to finish, the cache can expire before
  sparkjoy checks.

Because Claude Code doesn't tell plugins which account a session is using,
sparkjoy can't tell those two causes apart, so the verdict ends with
`/sparkjoy report lists the misses`. The report's misses table shows how many
other active sessions lost their cache at the same time, which makes account
switches easy to spot. For recurring unexplained idle misses, run
`/sparkjoy bug idle questions keep missing the cache` in an affected session.

</details>

<details>
<summary>sparkjoy compacts once my work is finished, just before I close the session. Isn't that a waste?</summary>

It is, though a very small one. Most of a compaction's cost is the cache write
on the request that follows it: at 500k tokens, that accounts for \$0.82 of the
\$1.05 total ([What a request and a compaction
cost](docs/cost-model.md#what-a-request-and-a-compaction-cost)). Closing the
session right afterward avoids that \$0.82. The compaction itself costs just
\$0.23: \$0.10 to read the cached context (cheap because sparkjoy only compacts
while the cache is warm) and \$0.13 to generate the summary.

Continuing the session after its cache expires forces the first request to write
the entire uncompacted context back to the cache. At 500k tokens, that costs
\$3.73, which is \$2.89 more than the first request after a compaction.
Compacting at the end of a task therefore comes out ahead if even 1 session in
12 continues later.

Across my sessions from November 18 to 22, 7 of sparkjoy's 470 compactions had
no further requests after them, while 131 were followed by a request after the
cache had expired. `/sparkjoy report` tracks both numbers for your own sessions.

</details>

<details>
<summary>What if I didn't want the compaction?</summary>

Press Esc twice, select the last prompt before the compaction, and choose
Restore conversation. Because Claude Code doesn't create a rewind point at the
compaction itself, this steps one turn further back and drops Claude's reply to
that prompt. Follow
[anthropics/claude-code#112303](https://github.com/anthropics/claude-code/issues/112303)
for a rewind point at compaction.

To keep sparkjoy from compacting in similar situations, add guidance to its
[`instructions`](#settings) setting.

</details>

<details>
<summary>Does sparkjoy work in subagents?</summary>

No. sparkjoy owns compaction only in the main conversation; subagents keep
Claude Code's compaction (at about 370k by default).

Claude Code tells plugins when a subagent's turn ends. But the three plugin
calls sparkjoy is built on reach only the main conversation, so it has no way to
measure, ask about, or compact a subagent's context. To work in subagents,
sparkjoy needs Claude Code to let each of those calls name a subagent:

- `$.session.usage()`, to read the subagent's context size;
- `$.model.fork`, to fork the subagent's conversation for the question;
- `$.session.compact`, to compact the subagent's conversation.

Until then, a subagent type you define can compact earlier: `autoCompactWindow`
in its definition (100k tokens or more) lowers the window for that type.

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
sparkjoy asks the session's own model, which reads the full cached transcript,
and gives it both costs at the current context size.

</details>

<details>
<summary>How do I keep sparkjoy up to date?</summary>

Claude Code leaves auto-update disabled for plugins installed from GitHub. Ask
Claude to turn it on for sparkjoy, or open `/plugin`, select sparkjoy in the
Marketplaces tab, and enable it there. Until then, sparkjoy checks GitHub once a
day, and when a newer commit has been out for at least a day, it prints a notice
in the transcript with the update command. It skips this check if Claude Code's
updates or nonessential traffic are disabled.

</details>

# Cost model

sparkjoy's default floors come from a model comparing the cost of keeping a
growing context against the cost of compacting it, fitted to my sessions.

<!-- Generated from docs/cost-model.md by docs/embed.py; edit that file. -->
<details>
<summary>The cost model</summary>

This model tracks how a compaction policy affects session cost and context size.
It determines when to compact and compares sparkjoy against Claude Code's full
1M window (the default until December 2026) and its 400K default since. Unless a
figure names the 400K default, the baseline is the full window.

## The models

As with any model, there is a trade-off between simplicity and realism. A simple
model yields a closed-form formula showing which parameters matter; a fuller one
tracks real sessions more closely. The sections below work through a sequence of
models, adding detail the earlier ones leave out:

- **[Cost alone](docs/cost-model.md#cost-alone).** Assumes a request gets the same amount done at
  any context size, so only token cost counts, and that context grows by a fixed
  number of tokens per request. The most efficient threshold, where average cost
  per request is lowest, then has a closed form.
- **[Cost and context](docs/cost-model.md#cost-and-context).** Assumes larger contexts make each
  request more effective, proportional to context size raised to a power β
  (using one β for all work). The most efficient threshold then minimizes cost
  per unit of work done.
- **[Idle sessions](docs/cost-model.md#idle-sessions).** Adds sessions that go idle. Compacting an
  idle session just before its prompt cache expires pays off at a smaller
  context size than in an active session.
- **[Mid-turn or at a turn end](docs/cost-model.md#mid-turn-or-at-a-turn-end).** Adds the cost of
  losing unfinished state that a summary can't carry (a share u of the context),
  which is larger mid-turn than at a turn end. Waiting for turn ends avoids that
  extra loss, at the cost of letting long turns grow past the most efficient
  threshold.
- **[A classifier](docs/cost-model.md#a-classifier).** Lets β vary across work, and u with how
  much of a task is in progress. A classifier that tells high-β work from low-β
  work, or a task just finished from one in progress, as sparkjoy's prompt aims
  to do, lets the session compact each at its own most efficient threshold.
- **[The share at a turn end](docs/cost-model.md#the-share-at-a-turn-end).** Evaluates a single
  turn end based on the share of context the upcoming work will need to read
  back after compaction, giving the break-even share below which compacting
  pays off.
- **[A replay of my sessions](docs/cost-model.md#a-replay-of-my-sessions).** Keeps every logged
  request and moves only the compactions, capturing what the analytical models
  leave out: uneven growth, long turns, cache lapses, and sessions that end.

## Results for my sessions

What my sessions from November 18 to 22 would get done and cost on Opus
5.5[^sessions] in the cost model's [base case where work
differs](docs/cost-model.md#work-that-differs-in-β), replayed with sparkjoy and at Claude Code's
full 1M window and 400K default:

<!-- What sparkjoy saves -->

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-dark/5bd2fb290ac2.svg">
  <img alt="Work done against cost in agent view, each as a share of the full window's, in the cost model's base case where work differs. The full 1M window sits at 100% of both, on a diagonal of equal work per dollar, with an arrow pointing away from it toward more efficient. The 400K default sits below the diagonal, with 4% less work per dollar than the full window. sparkjoy sits above it, with 20% more work per dollar than the 400K default and 15% more than the full window." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-light/70e5c20f1e59.svg">
</picture>

In this case, the work a request gets done grows with its context: a lot for the
quarter of turns that need a large context, and a little for the rest. Claude
Code compacts both kinds at the same size. sparkjoy, if it judges every turn's
work right, compacts work that gains little once the context passes 310k, and
leaves work that gains a lot to Claude Code's compaction near the full window
unless the session goes idle, when it compacts from 175k.
In agent view, where most of my
sessions ran, that gets 20% more work done per dollar than the 400K default and
15% more than the full window. In a terminal, where Claude Code also compacts
idle sessions[^idle], sparkjoy gains less ([Results for my
sessions](docs/cost-model.md#results-for-my-sessions)). If every request gains alike from a larger
context, sparkjoy gets about as much work per dollar as the default, since its
judgment then has nothing to tell apart.

Each replay serves the same requests, so a session is as long under all three.
What differs is how often each compacts and how much context a request carries.
In agent view, with sparkjoy judging every turn right, and cost and work as
shares of the full window's:

|                                      | sparkjoy | 400K default | Full 1M window |
| ------------------------------------ | -------- | ------------ | -------------- |
| Requests per compaction              | 125      | 169          | 949            |
| Mean context, all requests           | 251k     | 244k         | 472k           |
| Mean context, turns that gain little | 215k     | 245k         | 474k           |
| Mean context, turns that gain a lot  | 361k     | 244k         | 466k           |
| Cost                                 | 65%      | 65%          | 100%           |
| Work per request                     | 75%      | 62%          | 100%           |
| Work per dollar                      | 115%     | 96%          | 100%           |

sparkjoy compacts more often than the 400K default, and its requests carry a
little more context on average. They get more done because sparkjoy keeps a
large context only in the turns that gain a lot from it, and compacts the rest
sooner than the default does.

The replays behind these figures let sparkjoy compact after any request, though
it compacts only between turns. Waiting for a turn to end gets about 4% less
work per dollar than that. It comes out ahead once a compaction in the middle of
a turn loses an extra 8% of the context, beyond what one between turns loses
([Mid-turn or at a turn end](docs/cost-model.md#mid-turn-or-at-a-turn-end)).

As the sessions ran, sparkjoy cost 30% less than the full window and 8% more
than the 400K default.

<!-- End of what sparkjoy saves. -->

Against replays with idle compaction, as in a terminal, sparkjoy gets 18% more
work per dollar than the 400K default and 8% more than the full window, and
sparkjoy as it ran costs 18% less than the full window and 11% more than the
400K default. Idle compaction makes Claude Code's two windows compact more
often. sparkjoy holds it off in the sessions it asks about, so its compactions
and contexts match agent view's:

|                                      | sparkjoy | 400K default | Full 1M window |
| ------------------------------------ | -------- | ------------ | -------------- |
| Requests per compaction              | 125      | 142          | 353            |
| Mean context, all requests           | 251k     | 240k         | 405k           |
| Mean context, turns that gain little | 215k     | 240k         | 407k           |
| Mean context, turns that gain a lot  | 361k     | 240k         | 399k           |
| Cost                                 | 77%      | 74%          | 100%           |
| Work per request                     | 83%      | 67%          | 100%           |
| Work per dollar                      | 108%     | 91%          | 100%           |

In both replays, sparkjoy compacts from 310k before work that gains little,
leaves work that gains a lot to Claude Code's compaction at 965k, and compacts
any idle session from 175k. Each range
below spans the agent-view and terminal replays. Right 9 times in 10, sparkjoy
still gets 15% to 18% more work per dollar than the default and 5% to 13% more
than the full window. If every request gains alike (with 250k half as effective
as 1M), sparkjoy judging every turn right gets 1% less to 2% more work per
dollar than the 400K default, and sparkjoy as it ran gets 1% to 4% less.

sparkjoy stays ahead of the full window however far the two kinds of work
differ, by only 1% at twice the base case's spread, while the 400K default gains
or loses depending on how far they differ. The chart below
keeps three quarters of turns at one β and the quarter that need a large context
at another, with the mean at 0.5, and replays each mix in agent view as above:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-spread-dark/3fb67349a9e6.svg">
  <img alt="Work per dollar in agent view, as a share of the full window's, against how far the two kinds of work differ in β, with the mean β held at 0.5: from β = 0.5 for both at the left, through the base case (β = 0.25 for three quarters of turns and 1.25 for the quarter that need a large context), to β = 0 and 2 at the right. The full 1M window is a flat line at 100%. sparkjoy stays above it: 116% to 117% where the two kinds differ less than in the base case, 115% at the base case and 101% at the right. The 400K default falls from 114% at the left to 96% at the base case and 56% at the right." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-spread-light/0e5fe086ec7a.svg">
</picture>

Across every mix, sparkjoy gets more work per dollar than the full window: 16%
to 17% where the two kinds differ less than in the base case, 15% at the base
case, and 1% at the right, where its idle compactions from 175k cut the
context that the quarter of work at β = 2 needs. The 400K default ranges from
14% more, where every request gains alike,
to 4% less at the base case and 44% less where the quarter of turns is at β = 2
and the rest gain nothing from a larger context. The default does well only
while work is alike, because it compacts the quarter that needs a large context
at 367k as readily as the rest. So sparkjoy's lead over the default grows from
2% to 20% at the base case and 80% at the right of the chart.

The replays at Claude Code's windows price the same requests without sparkjoy's
checks or compactions. They compact after any request near 965k (full window) or
from 367k (400K default, Claude Code 2.1.334), and compact idle sessions from
200k where idle compaction is active[^idle]. If smaller contexts reduce request
effectiveness, the gain in work per dollar is smaller than the dollar saving. At
β = 0.5, sparkjoy got 13% more work per dollar than the full window as the
sessions ran ([Cost and context](docs/cost-model.md#cost-and-context)), against 16% at the left of
the chart above, where it compacts after any request.

Resampling sessions as they ran gives 90% intervals of 28% to 32% saved against
the full window and 6% to 10% extra cost against the 400K default. Individual
sessions vary more. Among the costliest quarter, eight in ten saved 16% to 43%
against the full window, and cost from 32% more to 3% less against the 400K
default.

## Costs

The analytical models treat a session as a series of cycles, each consisting of
a run of requests ended by a compaction. This section defines what a request and
a compaction cost, first in symbols and then using figures from my sessions.

<details>
<summary>Model symbols</summary>

**Variables**

| Symbol | Definition                                                                                      |
| ------ | ----------------------------------------------------------------------------------------------- |
| x      | Context size of a request, in tokens. Over each cycle between compactions, x grows from K to X. |
| X      | Context size at which the session compacts, in tokens.                                          |

**Functions of the variables**

| Symbol | Definition                                                                                                                                                                                                |
| ------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| c(x)   | Cost of a request at context size x, in cached reads: $`c(x) = h\,x + c_0`$.                                                                                                                              |
| F(X)   | Cost of compacting at context size X, in cached reads: $`F(X) = F_0 + X`$, since the compaction request reads the entire context.                                                                         |
| η(x)   | Effectiveness of a request at context size x (how much work it gets done), relative to a request with the full 1M window: $`\eta(x) = (x / 1\text{M})^\beta`$.                                            |
| J(X)   | Cost per unit of effectiveness when compacting at X, in cached reads (a cost-effectiveness ratio): the total cost of a cycle's requests and compaction divided by the sum of its requests' effectiveness. |

**Parameters**

| Symbol | Definition                                                                                                                                                                                                                                                                                                                                                       |
| ------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| K      | Post-compaction context size, in tokens: the first request after compaction (system prompt, tools, instructions, summary, recent messages, and re-attached files) plus files re-read by the next few requests.                                                                                                                                                   |
| g      | Context growth per request, in tokens, from tool results, read files, and model output.                                                                                                                                                                                                                                                                          |
| P      | Size of the system prompt and tools, in tokens. Claude Code keeps this part of K in a cache shared across sessions, so it stays cached through compaction.                                                                                                                                                                                                       |
| N      | Output of the compaction request, in tokens: an analysis (which Claude Code drops) followed by the summary.                                                                                                                                                                                                                                                      |
| w      | Price of writing one token to the cache, in cached reads.                                                                                                                                                                                                                                                                                                        |
| o      | Price of one output token, in cached reads.                                                                                                                                                                                                                                                                                                                      |
| β      | Elasticity of request effectiveness with respect to context size: doubling the context makes a request $`2^\beta`$ times as effective.                                                                                                                                                                                                                           |
| u      | Share of context lost by a compaction: unfinished state the summary can't carry, which subsequent work has to redo. With t the share of context taken by the unfinished task, f the probability the task is finished, and q the share of needed state a summary preserves, $`u = (1 - f)(1 - q)\,t`$. Compacting at X then costs $`F(X) + \rho\,u\,X`$ in total. |
| h      | Average per-request cost of holding one token in context, in cached reads: a blend of normal cache reads and cache-lapse rewrites across requests. The cache lapses when it expires or is invalidated.                                                                                                                                                           |
| c₀     | Fixed cost of a request (the part that doesn't scale with context size), in cached reads: output, uncached input, and the cache write for the g new tokens, minus (h − 1)(P + g) so that P isn't charged on lapses and the g new tokens aren't double-counted.                                                                                                   |
| F₀     | Fixed cost of a compaction, in cached reads: the compaction request's output plus the extra cache-write cost for the K − P tokens outside the shared cache, $`F_0 = oN + (w - 1)(K - P)`$.                                                                                                                                                                       |
| ρ      | Cost of redoing one token of work lost to compaction, in cached reads. Since a request just after compaction costs c(K) and adds g tokens, $`\rho = c(K) / g`$.                                                                                                                                                                                                  |

**Result**

| Symbol | Definition                                                                                                                                                                          |
| ------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| X\*(β) | Most efficient threshold: the value of X that minimizes J at a given β, in tokens. X\*(0) is the most efficient threshold when only token cost counts. Written X\* when β is clear. |

</details>

Each cycle starts at context size K right after a compaction and grows by g
tokens per request until the session compacts at X. A request with context x
costs

$`\displaystyle c(x) = h\,x + c_0`$

Normally, each token in the context costs 1 cached read. When a request hits a
lapsed cache, it rewrites the context to the cache (everything except the P
tokens of system prompt and tools) at w cached reads per token, which is w − 1
more than a read. The parameter h blends normal reads and cache-lapse rewrites
across requests, giving the average per-request cost of holding one token in
context. A lapse on the first request after a compaction adds nothing to h,
since the compaction cost already includes that request's cache write.

The fixed term c₀ covers everything that doesn't scale with context size: output
tokens, uncached input, and the cache write for the g new tokens, minus
(h − 1)(P + g) so that P isn't charged as rewritten after a lapse and the g new
tokens aren't double-counted by h.

A compaction at context X reads all X tokens and outputs N tokens (an analysis
followed by the summary) at o cached reads per token. The subsequent requests
then write the post-compaction context K to the cache, excluding the P tokens of
system prompt and tools that Claude Code keeps cached across sessions:

$`\displaystyle F(X) = F_0 + X, \qquad F_0 = o\,N + (w - 1)(K - P)`$

See [Parameter values](docs/cost-model.md#parameter-values) for the measured values from my
sessions and how each is estimated.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-dark/14706f69bf31.svg">
  <img alt="Eight panels, two rows by four columns, in symbols without figures. Columns: compact early, compact at X*(0), compact late, and the full window, where Claude Code compacts near its end. Top row, the context: a sawtooth rising from K to the column's X and dropping back to K, with many short teeth when compacting early and one long tooth under the full window. Bottom row, cost per request: the request's own cost, rising with the context, with its share of the compaction ending its cycle on top, thick when compacting early and thin when late. A line marks each column's mean cost per request, lowest at X*(0)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-light/7ef2b08629de.svg">
</picture>

### What a request and a compaction cost

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-dark/1c807e1b5ea9.svg">
  <img alt="Two panels against the context x, from 0 to 965k, in dollars; parts named in orange are fitted to the sessions. Top, a request's cost by part with the cache warm, the fixed parts at the bottom: output and uncached input, and the cache write of the new tokens, about $0.027 together; above them the cache read of the context, the only part that grows; $0.055 in all at 139k and $0.167 at 700k. Bottom, F(x), a compaction's cost by part, about $1 at any context: the compaction request's output, $0.13; the cache write of the context after it, $0.82, in three bands by source, the summary and the rest of the context $0.17, files re-attached or read again $0.12, and skills, instructions and memory $0.52; and the cache read of the context, the only part that grows; $1.09 at 700k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-light/0974f7cb0870.svg">
</picture>

A warm compaction costs about \$1 regardless of how large the context has
grown[^parts]. Most of that cost is the cache write for the context rebuilt
afterward, and nearly all of that post-compaction context gets reloaded every
time.

Once the prompt cache lapses, the compaction first has to rewrite the context to
the cache. At 500k tokens, that raises the compaction cost from \$1.05 to
\$4.69. That is why sparkjoy checks idle sessions before their cache expires
([Idle sessions](docs/cost-model.md#idle-sessions)):

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-dark/4b771cce043d.svg">
  <img alt="A compaction's cost by part after the prompt cache lapses, against the context x, from 0 to 965k, in dollars; parts named in orange are fitted to the sessions. At the bottom, as in the chart of F(x) above, the compaction request's output and the cache write of the context after it, in three bands, about $0.95 together at any context. Above them, the cache write of the context after a lapse grows with the context, and the cache read of the context lies on top. In all, $2.29 at 200k against $0.99 while the cache holds the context, $4.69 at 500k against $1.05, and about $8.41 at 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-light/3d218260be83.svg">
</picture>

The larger the context, the faster a compaction pays for itself. Compacting at
700k saves 561k tokens on every subsequent request, paying back its cost within
9 requests. At 400k, payback takes 18 requests; at 200k, it takes 73:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-payback-dark/488cb82af32a.svg">
  <img alt="Later requests until a compaction pays for itself, against the context it compacts. The curve falls steeply from above 100 just past 139k, the context after a compaction, to 73 requests at 200k, where each later request reads 61k less, 18 at 400k, reading 261k less, and 9 at 700k, reading 561k less, then flattens toward 6 near 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-payback-light/9eaf54ad005c.svg">
</picture>

## Cost alone

Because every request reads the full context, compacting late means paying to
read a large context over and over, while compacting early means paying for more
compactions. Average cost per request over a cycle (including its share of the
compaction) is minimized where it equals the marginal cost of running one more
request before compacting, just as in Harris's economic order quantity model.
That threshold, X\*(0), has a closed form:

$`\displaystyle X^*(0) = K + \sqrt{\frac{2g\,(F_0 + K)}{h}}`$

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-dark/0c6a745c962b.svg">
  <img alt="Cost per request against the compaction threshold X, in symbols without figures. The average, a request's cost with its share of the compaction included, falls steeply from just above K to its minimum at X*(0), then rises slowly to the full window near its end, where a hollow dot marks it. The marginal cost, a straight grey line from K, rises through the minimum, where a filled dot labelled min(cost) at X*(0) marks the crossing." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-light/2e22dc540187.svg">
</picture>

For my sessions, X\*(0) is 259k tokens (90% interval: 253–263k):

$`\displaystyle X^*(0) = 138.7\text{k} + \sqrt{\frac{2 \cdot 1627 \cdot (4.75\text{M} +
138.7\text{k})}{1.107}} = 138.7\text{k} + 119.9\text{k} = 259\text{k}`$

Compacting at 259k brings the average cost per request (including compaction)
down to \$0.084, compared with \$0.151 under the full window.

## Cost and context

Let η(x) be a request's effectiveness: how much work it gets done with context
size x. If larger contexts make requests more effective, compacting carries a
productivity cost beyond raw tokens, because the requests afterward run with
less context. The most efficient threshold then minimizes J, the cycle's cost
per unit of effectiveness:

$`\displaystyle J(X) = \frac{g\,F(X) + \int_K^X c(x)\,dx}{\int_K^X \eta(x)\,dx}`$

J reaches its minimum at X\*(β), where the marginal cost per unit of work from
one more request equals the cycle average. That extra request costs c(X) plus
the g tokens it adds to the compaction read:

$`\displaystyle \frac{c(X^*) + g}{\eta(X^*)} = J(X^*)`$

The model treats η as a power law in context size, normalized to 1 at the full
1M window, so doubling the context multiplies effectiveness by $`2^\beta`$:

$`\displaystyle \eta(x) = \left(\frac{x}{1\text{M}}\right)^\beta`$

Here β measures how heavily the work relies on a larger context. Work that
builds continuously on earlier history, like an evolving design across many
turns, has a higher β than work that only needs a summary of what came before.

When β = 0, a request gets the same amount done at any context size, J reduces
to the average cost in [Cost alone](docs/cost-model.md#cost-alone), and the condition above gives
the closed form X\*(0). That is an extreme simplification: it assumes a request
at 150k is just as effective as one at 1M. Because transcripts don't directly
measure β, the figures in this document use a base case of β = 0.5 (where a
request at 250k is half as effective as one at 1M), and
[Sensitivity](docs/cost-model.md#sensitivity) shows how the most efficient threshold shifts across
values of β.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-dark/079c9517a0c6.svg">
  <img alt="Effectiveness η(x), relative to a request at 1M, against the context x, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker. β = 0 is flat at 100%; the others rise from 0 to 100% at 1M, β = 1 in a straight line." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-light/72f3930e9a05.svg">
</picture>

Because η depends only on context size, a request right after compaction (at K)
is modeled as having the same effectiveness as a request at K before any
compaction. When β > 0, a summary that preserves everything the task needs leaves
post-compaction requests more effective than the model assumes, so compacting
pays off more than modeled. A summary that drops details needed in the next
turns costs more, through mistakes, user corrections, or repeated work. [Mid-turn
or at a turn end](docs/cost-model.md#mid-turn-or-at-a-turn-end) models that loss as u, the share
of context a compaction drops.

### Cost at each threshold

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-dark/ae5c48b07ea8.svg">
  <img alt="Two panels against the compaction threshold from 139k to 965k, each relative to the full window, where Claude Code compacts at 965k. Top, a request's cost and its effectiveness, each averaged over a cycle. The cost, its share of the compaction included, is the same at any β: it falls steeply from 139k to its lowest, 56% at 259k, and rises to 100% at 965k. The effectiveness, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker, is flat at 100% for β = 0, and for the others rises from 72%, 52% and 25% at 139k to 100% at 965k. The cost line drops below the lines for β of 0, 0.25 and 0.5 at 157k, 171k and 213k and stays below them to 965k, and it is above the line for β = 1 everywhere. Bottom, their ratio, cost per unit of effectiveness, for the same β. The first three fall steeply from 139k to a minimum and rise to 100% at 965k; dots mark the minima: 55.6% at 259k for β = 0, 69.9% at 295k for 0.25 and 86.2% at 380k for 0.5. β = 1 stays above 100% and falls to it at 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-light/ce1a043f57c3.svg">
</picture>

At β = 0.5, the most efficient threshold X\*(0.5) is 380k tokens (90% interval:
372–386k). Compacting there cuts cost per unit of work by 13.8% compared with
the full window, and any threshold between 311k and 476k lands within 1
percentage point of that minimum.

### Sensitivity

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-sensitivity-dark/87498fe2066f.svg">
  <img alt="Horizontal bars at β = 0.5, one for each parameter measured in the sessions and one for β, from the most efficient threshold with the parameter halved (open dot) to the threshold with it doubled (filled dot), with a thick segment where the threshold lies across a measured parameter's 90% interval, and a vertical line at the most efficient threshold with every parameter as measured, 380k. β: 295k to 965k, where Claude Code compacts. K: 274k to 582k. g: 300k to 512k. P: 394k to 347k. h, with what it adds to one read halved and doubled: 390k to 362k. N: 373k to 393k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-sensitivity-light/67a4ed519b69.svg">
</picture>

Across their 90% intervals, the measured parameters shift the most efficient
threshold by at most 10k tokens. The choice of β has a far larger effect: at
β = 0.25 the threshold drops to 295k, while at β = 1 no threshold below the full
window beats it on cost per unit of work.

Those intervals reflect only my own sessions, and K varies much more across
users because most of K beyond the shared system prompt comes from personal
instructions and skills. A published session with few instructions or skills
([anthropics/claude-code#87602](https://github.com/anthropics/claude-code/issues/87602))
would have a K of roughly 60–70k on a 1M window, putting the most efficient
threshold near 270k. That is why `/sparkjoy report` fits K and the floors to
each user's own sessions.

## Idle sessions

Once the cache lapses, an idle session's next request has to write the entire
context to the cache again, compacted or not. Keeping the context means that
request costs P + w(x − P). Compacting beforehand, while the cache is still
warm, costs x + oN for the compaction request plus P + w(K − P) for the next
request. Even counting only that single next request (which understates the full
saving), compacting first is cheaper whenever

$`\displaystyle x > \frac{o\,N + w\,K}{w - 1}`$

For my sessions, compacting before expiry pays off starting at about 159k tokens
on the 1-hour cache, or 171k on the 5-minute cache (where a cache write costs 25
cached reads).

## Mid-turn or at a turn end

Claude Code compacts on whichever request reaches its window (about 367k on the
400K default, 965k at the full window), so most of its compactions happen
mid-turn. sparkjoy only checks at turn ends, assuming mid-turn work almost
always needs the full context. Long turns can therefore grow far past the most
efficient threshold before ending; setting `/autocompact` above sparkjoy's floor
caps them, though still compacting mid-turn.

To model this, assume a compaction at context x loses a share u of the context
(unfinished state the summary can't carry), and that redoing that work costs
ρ u x. The share u is largest mid-turn, smaller at a turn end in the middle of a
task, and close to 0 once a piece of work is finished. Here, each mid-turn
compaction loses Δu more of its context than one at a turn end. Both this
section and the next hold u constant across thresholds, so compacting a larger
context loses proportionally more tokens of work.

β and u affect different requests. Through β, every request until the next
compaction gets less done, and the more a compaction shrinks the context, the
less each gets done. The cost u represents is a one-time recovery paid right
after compaction, so u can differ between two moments in the same task (mid-turn
versus a turn end a few requests later) even while β stays the same.

The table below [replays](docs/cost-model.md#a-replay-of-my-sessions) my sessions at the base case
(β = 0.5), using each policy's most efficient thresholds and compacting idle
sessions from 175k, as sparkjoy's idle check does. Savings are measured against
the full window without Claude Code's idle compaction.

| Policy                                          | Thresholds          | Savings at Δu = 0 | Mid-turn compactions | Δu where policy matches compacting after any request |
| ----------------------------------------------- | ------------------- | ----------------- | -------------------- | ---------------------------------------------------- |
| After any request                               | 400k                | 15.1%             | 267                  |                                                      |
| Only at turn ends                               | 350k                | 12.8%             | 0                    | 5.5%                                                 |
| At turn ends, with a backstop after any request | 350k, backstop 400k | 15.0%             | 181                  | 0.5%                                                 |

The classifier replays in [Work that differs in β](docs/cost-model.md#work-that-differs-in-β), which
give this document's headline figures, let the session compact after any
request, as if Δu were 0. On the base case where work differs, a classifier that
is always right but compacts only at turn ends, as sparkjoy does, gets 4% less
work per dollar than one that compacts after any request, and comes out ahead
once Δu passes 8%. sparkjoy as it ran, with its own verdicts at turn ends, gets
1% to 4% less work per dollar than the 400K default if every request gains alike
(β = 0.5), and beats it once Δu passes 1.5% to 5.5%.

My sessions don't measure Δu: only 1 of their 478 compactions happened mid-turn,
too few to estimate its cost.

## A classifier

The sections above treat β and u as constant across all work, leaving one
threshold for everything. In practice, both vary: some work leans heavily on its
history (a difference in β), and compacting in the middle of a task drops far
more useful detail than compacting just after one finishes (a difference in u).

A classifier that tells these kinds of work apart can compact each at its own
most efficient threshold. sparkjoy works this way. At every turn end past its
250k floor, it asks the model to read the context and decide whether to keep or
compact it. Each check is a request reading the context, and every saving below
is net of check costs. Because an uninformative classifier can do no better than
a single threshold for all work, the sections below compare it with single
thresholds: the most efficient one, or Claude Code's own.

This model takes three inputs: how widely β varies, how much of a task in
progress a compaction loses, and how often the classifier is right. Only the
second is measured in my sessions, and only roughly, so the sections below show
savings across a range of values ([What the model needs
measured](docs/cost-model.md#what-the-model-needs-measured)).

### Work that differs in β

Because β sets how much work requests get done between compactions, here the
classifier sorts stretches of work into two groups (work where a larger context
helps a lot versus work where it helps only a little), and the session compacts
each group at its own most efficient threshold. Letting $`s_k`$ be the share of
work of kind k, $`q_k`$ the share of it the classifier chooses to compact, and
$`J_k`$ its cost per unit of work at its own β (from [Cost and
context](docs/cost-model.md#cost-and-context)), the classifier's cost per unit of work is

$`\displaystyle J_\text{classifier} = \min_{X_1} \sum_k q_k\,s_k\,J_k(X_1) + \min_{X_0} \sum_k (1 - q_k)\,s_k\,J_k(X_0)`$

compared with $`J_\text{full} = \sum_k s_k\,J_k(965\text{k})`$ under the
full window, which the most efficient single threshold,
$`J_\text{single} = \min_X \sum_k s_k\,J_k(X)`$, never exceeds. Below, the classifier has the same
accuracy in both groups. The chart plots accuracy as a share of a perfect
classifier's mutual information with the true β: a classifier right 9 times in
10 carries about half a perfect classifier's information, and one right 99 times
in 100 carries about 90%.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-voi-dark/039b7ff4c9ac.svg">
  <img alt="What a classifier saves against the full window, after what its questions cost, by its accuracy as a share of a perfect classifier's information, for 50% of the work at β = 1, 25% at β = 2 and 10% at β = 5, the rest at β = 0. With no information the β = 1 line starts at 0.6%, what the most efficient single threshold saves less the questions, and the other two at −1.7%, the questions' cost alone, since for them that threshold is Claude Code's own. A perfect classifier saves 15%, 22% and 25%. The β = 1 line climbs fastest at first, the β = 2 line crosses 0 at 16% of the information and then rises nearly straight, and the β = 5 line stays below 0 until about 46% of the information and reaches half its saving only at about 90%." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-voi-light/3b0a428b4dea.svg">
</picture>

Each curve in the chart shows a mix of work with mean β = 0.5 (the base case),
where one share has the β labeled and the rest has β = 0. The table adds a
second base case where work differs (also with mean β = 0.5): three quarters of
the work is at β = 0.25 (gaining only a little from more context) and one
quarter is at β = 1.25 (gaining a lot from it).

| Mix                                                                | Most efficient single threshold | Single-threshold savings | Perfect classifier | 90% accurate classifier | Accuracy needed to beat single threshold |
| ------------------------------------------------------------------ | ------------------------------- | ------------------------ | ------------------ | ----------------------- | ---------------------------------------- |
| 50% at β = 1                                                       | 667k                            | 2.4%                     | 14.5%              | 9.9%                    | 66%                                      |
| 25% at β = 2                                                       | The full window                 | 0                        | 22.0%              | 8.3%                    | 75%                                      |
| 10% at β = 5 (work that stalls without its history)                | The full window                 | 0                        | 25.4%              | −0.1%                   | 91%                                      |
| 75% at β = 0.25 and 25% at β = 1.25 (base case where work differs) | 643k                            | 3.3%                     | 18.0%              | 13.1%                   | 64%                                      |

The [replay](docs/cost-model.md#a-replay-of-my-sessions) below applies that classifier on the
base case where work differs (5-turn stretches by default, no detail lost on
compaction). The classifier names each turn's kind, and the session compacts
after any request once the context passes the threshold for the kind of work
that follows, with each classifier row using its most efficient pair. One row
compacts only at turn ends instead, as sparkjoy does ([Mid-turn or at a turn
end](docs/cost-model.md#mid-turn-or-at-a-turn-end)). Idle sessions compact from 175k whatever
work comes next, as sparkjoy's idle check does. Values are extra
work done per dollar compared with Claude Code's full window and 400K default,
without idle compaction (agent view) and with it (terminal):

| Policy                                                | Thresholds (β = 0.25, β = 1.25) | Full window | Full window + idle | 400K default | 400K default + idle |
| ----------------------------------------------------- | ------------------------------- | ----------- | ------------------ | ------------ | ------------------- |
| Compact after any request past sparkjoy's floors      | 250k for both                   | −16.4%      | −21.8%             | −12.7%       | −14.5%              |
| Classifier always right (base case)                   | 310k and the full window        | 15.1%       | 7.6%               | 20.2%        | 17.7%               |
| Classifier right 9 times in 10                        | 340k and the full window        | 12.6%       | 5.2%               | 17.5%        | 15.1%               |
| Classifier always right, 20-turn stretches            | 310k and the full window        | 17.1%       | 9.6%               | 22.4%        | 19.9%               |
| Classifier always right, compacting only at turn ends | 290k and 950k                   | 11.0%       | 3.8%               | 15.9%        | 13.5%               |
| Claude Code's 400K default                            | 367k, after any request         | −4.2%       | −8.6%              |              |                     |

On this mix, the 400K default gets 4% to 9% less work per dollar than the full
window because it compacts β = 1.25 work at 367k, far below that work's most
efficient threshold.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-accuracy-dark/a14a2d10e7f2.svg">
  <img alt="More work per dollar where work differs, against how often the classifier names the next turn's kind right, from 50% to 100%, each point with its own most efficient pair of thresholds; each line is the mean of the replays without and with Claude Code's idle compaction, its band the two. Against the 400K default it rises from 9.4% at 50% to 18.9% at 100%; against the full window, from 2.4% to 11.3%." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-accuracy-light/a18a3cd74d14.svg">
</picture>

The chart sweeps accuracy from 100% down to a 50% coin flip, finding the most
efficient threshold pair at each point. Right 9 times in 10, the classifier gets
15% to 18% more work per dollar than the 400K default and 5% to 13% more than
the full window. At 50%, a coin flip carries no signal, and the most efficient
pair is 610k and the full window. Even that stays 8% to 11% ahead of the 400K
default because it avoids compacting β = 1.25 work at 367k. Each point uses the best thresholds for
that accuracy, whereas sparkjoy asks from its 250k floor regardless.

### Work that differs in lost detail

Where work differs only in how much detail a compaction loses, the classifier
gets 3% more work per dollar than the 400K default in agent view at the losses
my sessions measure, against 20% where work differs in β as the base case
assumes. At that assumed spread, most of what a classifier gains comes from β
differing across work; nothing measures the spread yet ([What the model needs
measured](docs/cost-model.md#what-the-model-needs-measured)).

Here β is 0.5 for every request. Work comes in tasks, and a compaction loses a
share 1 − q of the task in progress: the T tokens of work since the task started
or since the last compaction, whichever is later. Just after a task ends, it
loses nothing. As a share of its context x, a compaction loses

$`\displaystyle u = (1 - q)\,\frac{T}{x}`$

which costs ρ u x to redo. In the replay, tasks end at random, at a constant
rate per token the context grows. The classifier sees each task end, and the
session compacts after any request once the context passes one threshold where a
task has just ended and another elsewhere, using the most efficient pair. Idle sessions compact from 175k whatever the task's progress, as
sparkjoy's idle check does. Claude Code compacts at its window whatever
the moment, so its compactions mostly fall in the middle of a task. Values are
extra work done per dollar compared with Claude Code's full window and 400K
default, without idle compaction (agent view) and with it (terminal), each the
mean of five draws of where tasks end. The bold row is measured from my
sessions:

| Mean task length      | Share of the task in progress a compaction loses (1 − q) | u at a 400K default compaction | Full window | Full window + idle | 400K default | 400K default + idle |
| --------------------- | -------------------------------------------------------- | ------------------------------ | ----------- | ------------------ | ------------ | ------------------- |
| 50k                   | 0                                                        | 0                              | 16.5%       | 6.2%               | 2.2%         | −0.6%               |
| 50k                   | 50%                                                      | 6.6%                           | 14.4%       | 5.5%               | 5.1%         | 3.2%                |
| 50k                   | 100%                                                     | 13.3%                          | 12.7%       | 5.2%               | 8.4%         | 7.3%                |
| **57k (my sessions)** | **18%**                                                  | **2.7%**                       | **15.3%**   | **5.6%**           | **3.1%**     | **0.7%**            |
| 150k                  | 25%                                                      | 7.9%                           | 12.7%       | 4.2%               | 4.3%         | 2.3%                |
| 150k                  | 50%                                                      | 15.9%                          | 11.0%       | 4.1%               | 7.9%         | 6.6%                |
| 150k                  | 100%                                                     | 31.8%                          | 8.0%        | 3.9%               | 14.9%        | 14.9%               |

The lead over the 400K default grows with what each of the default's
compactions loses, but by less than half as much. Compacting just after a task
ends avoids that loss, at about the size where the default compacts, while
sparkjoy's own idle compactions from 175k fall in the middle of tasks as often
as the default's. In the measured row, the pair is 340k where a task has just
ended and 740k elsewhere. Against the full window, the classifier's lead in
agent view falls from 17% with nothing lost to 8% where a summary loses whole
150k tasks. With nothing lost, the classifier compacts near 390k whatever the
moment, and the 17% is what that gains over 965k at β = 0.5. As the loss grows, sparkjoy's idle compactions cost more,
while the full window compacts too rarely for what it loses to matter.

The measured row's task length is how long sparkjoy kept a context before
compacting it, from the first verdict that kept it to the verdict that
compacted: 57k tokens on average over 54 such stretches. For tasks that end at a
constant rate, the rest of a task in progress is as long as a task on average.
Its share lost comes from the 2.3% of context my sessions' compactions lost
([Parameter values](docs/cost-model.md#parameter-values)), about 6 wasted requests or 10k tokens:
that is 18% of a task in progress, with a 90% interval up to 55%. Those 702 compactions were mostly mine: 663 typed /compact,
and the rest Claude Code's, with none of sparkjoy's. Since I choose when to compact,
they may lose less than a compaction at an arbitrary moment. Claude Code's own
compactions near 367k fall at arbitrary moments and show no sign of more loss:
in the 20 requests after each of its 16 in my sessions on December 1 and 2,
0.9% of requests read a file the context had read before compacting, the same
share as in stretches past 250k with no compaction. That is about 3 of 320
requests, so it rules out only a large difference.

Even the last row, tasks of 150k tokens that a summary loses entirely, gets 15%
more work per dollar than the default, short of the β model's 20%. Each of the default's
compactions there loses 32% of its context, about 117k tokens or 72 requests'
work, where my sessions' compactions wasted 6 (90% interval up to 19). Tasks
that long also don't fit how long sparkjoy keeps a context: more than 101k
tokens only one time in ten.

A compaction can also cause a substantial mistake, such as work built on a
constraint the summary dropped or a fixed bug brought back, which costs as much
however short the task. Opus read what followed 56 compactions in my sessions
against a written rubric
([`model/mistake_rubric.md`](model/mistake_rubric.md)): all 16 of Claude
Code's near 367k, 20 of sparkjoy's and 20 of my /compact. It found 1 mistake a
compaction caused, and the costliest mistake of any cause cost 40 requests.
Suppose each compaction that loses work in progress causes a mistake at that
rate, 2.6% (1 in 56, smoothed), and each mistake costs a whole session grown to
400k, about 225 requests. The classifier then gets 5% more work per dollar than
the 400K default in agent view. Some of sparkjoy's 20 fell where a task had just
ended, which loses nothing here, so counting them understates the chance where a
compaction does lose work; leaving all 20 out gives 4.1% and 5.4%. Matching the
β model's 20% would take 3 in 10 of the default's compactions causing a mistake.

Although sparkjoy's prompt also states how much a compaction saves at the
current context size, the evals show that the model's verdict tracks its
judgment about needed detail regardless of the stated size
([Size](evals/README.md#size)). In practice, sparkjoy behaves like this
classifier, compacting after finished work and leaving history-heavy work to the
compaction near the full window, where the replay's most efficient pairs also
leave it.

### What the model needs measured

| Model input                                       | Status in measured sessions                                                                                                                                                                                                                                        |
| ------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| How widely β varies across work                   | Not measured. Continuing the same task once from a compaction and once from the full context, then comparing pairs, would measure it.                                                                                                                              |
| How much of a task in progress a compaction loses | sparkjoy kept a context for 57k tokens on average before compacting it, and my sessions' compactions lost 2.3% of context, which puts a compaction's loss at 18% of the task in progress (90% interval up to 55%). The same paired runs would measure it directly. |
| Extra loss of a mid-turn compaction (Δu)          | Not measured (only 1 of my sessions' 478 compactions was mid-turn). Where work differs, compacting only at turn ends pays off once Δu passes 8%. At β = 0.5, sparkjoy as it ran gets more work per dollar than the 400K default once Δu passes 1.5% to 5.5%.       |
| How often the classifier is right                 | Not measured. Grading sparkjoy's verdicts against what happened next (such as whether post-compaction turns re-read dropped files) would measure it.                                                                                                               |

## The share at a turn end

Compacting at a turn end pays off when the share s of context that upcoming work
will need to read back is below a break-even threshold s\*(x). If compaction
loses nothing beyond what gets read back (u = 0), my sessions put s\*(x) at 11%
at 230k tokens, 23% at 300k, 39% at 600k, and 44% at 800k. Including unfinished
state u that the summary can't carry tightens the rule to s + λ u < s\*(x), with
λ ranging from 1.3 at 230k to 1.7 at 800k.

A candidate rule for sparkjoy's prompt, 0.25 (1 − 212k / x), sits 9 to 26
percentage points below s\*(x). That stricter threshold would only fit these
prices if u ranged from 7% at 230k to 15% at 800k, whereas my sessions'
compactions averaged u = 2.3% (90% interval up to 7%). At these prices, a
share-based prompt should therefore use s\*(x); justifying a stricter threshold
requires directly measuring the cost of lost detail ([What the model needs
measured](docs/cost-model.md#what-the-model-needs-measured)).

The share `evals/share.py` asks Claude to estimate covers everything upcoming
work might draw on, including the instruction files and recent files Claude Code
reloads automatically after compaction, whereas the model only charges for what
the work reads back beyond those reloads. That choice is deliberate: what Claude
Code reloads won't always match what the work needs, so the broader share stands
in for the cost of reloading equivalent material.

Suppose n requests remain after the turn end before the next reset (the next
compaction or the end of the session). Keeping the context means each of those n
requests reads x tokens. Compacting instead costs F(x), after which each request
reads K plus the s x tokens read back (written to the cache once), and the work
redoes the u x lost tokens at ρ each. Compacting is therefore cheaper when

$`\displaystyle x + F_0 + n\,h\,K + s\,x\,(n\,h + w - 1) + \rho\,u\,x < n\,h\,x`$

Rearranging gives s + λ u < s\*(x), where

$`\displaystyle s^*(x) = \frac{n\,h\,(x - K) - x - F_0}{x\,(n\,h + w - 1)}, \qquad \lambda = \frac{\rho}{n\,h + w - 1}`$

Here λ is the ratio of what redoing a lost token costs (ρ) to what reading a
token back costs across the remaining n requests (n h + w − 1). Because both
sides of the inequality are linear in n, the threshold uses the mean n at
context x. For a fixed n, s\*(x) takes the form A (1 − FLOOR / x):

$`\displaystyle A = \frac{n\,h - 1}{n\,h + w - 1}, \qquad \mathrm{FLOOR} = \frac{n\,h\,K + F_0}{n\,h - 1}`$

At the overall mean of n = 72 across my turn ends, A is 0.66, FLOOR is 201k, and
λ is 1.5. To avoid double-counting, u covers only losses beyond the re-reads
priced by s x: when `model/calibrate.py` estimates u, it counts a lookup as
repeated only if the same lookup already ran since the last compaction, so
re-reading something dropped by compaction never enters u.

Across 13,270 turn ends past 200k in 767 of my sessions (September 17 to
November 15), mean n declines with context size: 83 at 200–300k, 68 at 300–450k,
60 at 450–650k, and 57 at 650–965k. Resampling sessions gives s\*(x) a 90%
interval of 14–17% at 250k, widening to 31–47% at 700k. The table below
interpolates n between those band means and uses ρ = 175 cached reads (the
\$0.057 cost of a request right after compaction divided by the 1,627 tokens it
adds):

| Context | n   | s\*(x) | λ    | s\*(x) − λ u (at measured u = 2.3%) | 0.25 (1 − 212k / x) | Implied u     |
| ------- | --- | ------ | ---- | ----------------------------------- | ------------------- | ------------- |
| 230k    | 83  | 11%    | 1.33 | 8%                                  | 2%                  | 7.1%, \$0.57  |
| 300k    | 77  | 23%    | 1.41 | 20%                                 | 7%                  | 11.2%, \$1.18 |
| 400k    | 66  | 31%    | 1.56 | 28%                                 | 12%                 | 12.4%, \$1.73 |
| 600k    | 59  | 39%    | 1.68 | 36%                                 | 16%                 | 13.8%, \$2.90 |
| 800k    | 57  | 44%    | 1.71 | 41%                                 | 18%                 | 15.3%, \$4.28 |

Each dollar figure in the last column is the cost of redoing that share of the
context.

Two effects bias s\*(x). First, K includes E (the 11k tokens of files re-read
right after compaction), which s also counts; removing E from K would raise
s\*(x) by E / x (4 percentage points at 300k and 2 at 600k). Second, n is
measured under the reset frequency of these sessions, so a policy that compacts
more often reduces n and lowers the threshold.

## A replay of my sessions

The replay reruns my recorded sessions under each compaction policy, keeping
every logged request and moving only the compactions.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-threshold-dark/95f1db7dd3bd.svg">
  <img alt="Most efficient threshold against β from 0 to 1, with 90% bands. The steady-state model's, compacting after any request (grey), rises from 259k at β = 0 to 380k at 0.5, crosses 400k at 0.54 and reaches 965k, where Claude Code compacts, from 0.81. The replay's most efficient turn-end threshold (black) stays lower: 210k at β = 0, 220k from 0.1 to 0.3, 270k to 280k from 0.35 to 0.5, 330k at 0.6 and 860k at 0.85 and 0.9, then 890k. A vertical line marks the base case, β = 0.5, and a horizontal one 250k, sparkjoy's default floor." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-threshold-light/ba4f42368416.svg">
</picture>

The table below uses the base case (β = 0.5) with no idle compaction, measured
against the full window without Claude Code's idle compaction.

| Model                                          | Most efficient threshold | Savings |
| ---------------------------------------------- | ------------------------ | ------- |
| Cost and context, compacting after any request | 380k                     | 13.8%   |
| Replay, compacting only at turn ends           | 280k                     | 11.6%   |

The replay's threshold is lower because a long turn can grow far past the
threshold before finishing. Its savings are also smaller because real sessions
often end before filling the context window. Both models assume compactions lose
no needed detail, and the replay compacts unconditionally at every turn end past
the threshold; sparkjoy instead asks at each turn end and only compacts when the
model says to.

### Floors

| Policy (at β = 0.5)                                                        | Savings without Claude Code's idle compaction | Savings with it |
| -------------------------------------------------------------------------- | --------------------------------------------- | --------------- |
| Turn ends from 250k, idle sessions from 175k (sparkjoy's default floors)   | 11.4%                                         | 2.7%            |
| Turn ends from 250k, idle sessions from 150k (floors fitted by cost alone) | 11.4%                                         | 2.7%            |
| Turn ends from 350k, idle sessions from 150k (most efficient pair)         | 12.5%                                         | 3.9%            |

Compacting idle sessions captures much of the savings of a lower turn-end
threshold: with an idle floor of 150k, every turn-end floor from 300k to 550k
lands within 1 percentage point of the most efficient pair. All savings above
include the cost of checking at every turn end and idle session past the floors.

A floor is where sparkjoy starts asking; the model decides which turn ends above
that floor to compact. sparkjoy therefore places its floors at the most
efficient thresholds under cost alone, since any β > 0 only raises them. Its
default floors (250k and 175k) come from fitting cost alone to an earlier set of
my sessions, and on these sessions they save just as much as the pair fitted
directly to them by cost alone (250k and 150k).

On the 5-minute cache, where the cache lapses after half of all turn ends,
compacting at turn ends from 250k saves 18.7%, and adding idle checks after 4
minutes from 175k raises that to 20.2%.

## Parameter values

<details>
<summary>My sessions' parameter values and sources</summary>

| Parameter                                     | Value                        | Source                                                                                                                                                                                                                                                                                                                                                                                                            |
| --------------------------------------------- | ---------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| K, context after a compaction                 | 139k                         | Measured[^sessions] (90% interval: 135–142k): the first request after compaction holds 128k tokens, and the next few requests re-read 11k of files.                                                                                                                                                                                                                                                               |
| g, context growth per request                 | 1,627                        | Measured (1,585–1,667): mean growth across requests, excluding the first few after compaction (since K already counts the files those re-read).                                                                                                                                                                                                                                                                   |
| P, system prompt and tools                    | 33.5k                        | Measured (33.3–33.5k).                                                                                                                                                                                                                                                                                                                                                                                            |
| h, average per-request cost per context token | 1.11                         | Measured (1.09–1.12): cache reads blended with cache-lapse rewrites across requests, excluding lapses on the first request after compaction. Most lapses happened within the 1-hour cache lifetime, meaning the cache was invalidated rather than expired.                                                                                                                                                        |
| N, output of the compaction request           | 6.4k                         | Measured (6.3–6.6k from resampling sessions): summaries are a median 11.9k characters at 0.54 output tokens per character, because the request first generates an analysis that Claude Code drops and the text runs about 2.5 characters per token. Across 13 compaction requests rebuilt at the eval cases, that ratio had a 90% interval of 0.49–0.59 (putting N at 5.8–7.0k); none of them used thinking.      |
| w, price of a cache write                     | 40 cached reads              | List price for the 1-hour cache; a 5-minute cache write costs 25 cached reads.                                                                                                                                                                                                                                                                                                                                    |
| o, price of an output token                   | 100 cached reads             | List price.                                                                                                                                                                                                                                                                                                                                                                                                       |
| β, context-effectiveness exponent             | 0.5                          | Assumed, since no session measures it: a request at 250k is half as effective as one at 1M.                                                                                                                                                                                                                                                                                                                       |
| u, share of context lost to compaction        | 2.3%                         | Measured very noisily across two months of my sessions through November 15 (estimating u takes many compactions): after user and Claude Code compactions (nearly always at turn ends or when idle), sessions averaged about 6 more wasted requests than usual (failed tool calls, repeated lookups, and corrections), equivalent to redoing 2.3% of the 420k average compacted context (90% interval: −1% to 7%). |
| n, requests from a turn end to the next reset | 83 at 200–300k, 57 from 650k | Measured over the same two months as u: mean across turn ends past 200k, excluding turn ends immediately followed by a compaction. The share at a turn end lists every band.                                                                                                                                                                                                                                      |
| c₀, fixed cost of a request                   | 131k cached reads (\$0.026)  | Derived.                                                                                                                                                                                                                                                                                                                                                                                                          |
| F₀, fixed cost of a compaction                | 4.75M cached reads (\$0.95)  | Derived.                                                                                                                                                                                                                                                                                                                                                                                                          |
| ρ, cost of redoing one lost token             | 175 cached reads             | Derived.                                                                                                                                                                                                                                                                                                                                                                                                          |

</details>

## Prices by model

<details>
<summary>Model prices, fixed compaction costs, and most efficient thresholds</summary>

| Model                 | Cached read (per 1M tokens) | Cache write (in cached reads) | Output token (in cached reads) | Fixed compaction cost | Most efficient threshold, X\*(0.5) |
| --------------------- | --------------------------- | ----------------------------- | ------------------------------ | --------------------- | ---------------------------------- |
| Opus 5.5              | \$0.20                      | 40                            | 100                            | \$0.95                | 380k                               |
| Sonnet 5.5            | \$0.10                      | 40                            | 100                            | \$0.47                | 380k                               |
| Fable 5.2             | \$0.20                      | 80                            | 200                            | \$1.92                | 533k                               |
| Haiku 5.5, above 100k | \$0.05                      | 20                            | 50                             | \$0.12                | 292k                               |

Prices are for the 1-hour cache. Figures in all other sections use Opus 5.5.

</details>

## Fitting it to your sessions

`/sparkjoy report` fits this model to your sessions from the last 14 days, and
its Thresholds section reports the pair of floors that minimizes their cost.
From then on, sparkjoy uses those floors (unless you set your own) and plugs
your measured parameters into its prompt calculations instead of mine. Fitting
requires some compactions in those sessions to measure K and N.

## Questions about the model

<details>
<summary>Has anyone modeled this before?</summary>

The closest cost model, [Cheng's](https://doi.org/10.5281/zenodo.21236704) from
July 2026, frames restarting a prompt-cached session as an economic order
quantity and ski-rental problem, pricing the rebuild at the cache-write rate.
Both it and the closest cost rule,
[Nadir's](https://getnadir.com/blog/mask-dont-summarize-agent-context-cache-cost/),
assume a request gets the same amount done at any context size. The closest
empirical studies (from August to October 2026) sweep compaction thresholds on
benchmarks ([Satish et al.](https://arxiv.org/abs/2609.32961), [Nguyen et
al.](https://arxiv.org/abs/2609.26779)) or measure what compaction drops
([Salle et al.](https://arxiv.org/abs/2610.31778),
[Liu](https://arxiv.org/abs/2608.16370)); Salle et al. also find similar
accuracy across thresholds from 160k to 380k. None of them model effectiveness
as a function of context size or limit compaction to turn ends.

</details>

<details>
<summary>Why a power law?</summary>

A power law has a single parameter with a plain meaning: doubling the context
multiplies a request's effectiveness by $`2^\beta`$, regardless of starting
size. Because J only evaluates η between about 150k and 965k (fewer than three
doublings), a saturating curve that levels off once the context holds what the
work needs would serve just as well over that range. The two forms differ on one
question: does doubling context from 400k to 800k help an agent's next steps as
much as doubling it from 100k to 200k? Under a power law, both doublings help by
the same factor; under a saturating form, the later doubling helps less. For
comparison, a logarithmic curve η = ln(x / 45k) gives a request at 150k the same
relative effectiveness (versus 1M) as β = 0.5 and puts the most efficient
threshold at 404k (saving 16.1% against the full window), compared with
380k (saving 13.8%) under the power law.

</details>

<details>
<summary>What would put the most efficient threshold near 700k?</summary>

A request at 700k costs about \$0.18 versus about \$0.06 at 150k, so compacting
there pays back its \$1.09 cost within 9 requests, fewer than a median turn's 11
requests. The most efficient threshold reaches 700k only if post-compaction
requests get much less done, and even then compacting at 700k barely beats
the full window:

| Assumption putting the most efficient threshold at 700k               | Effectiveness right after compaction (vs. 1M) | Effectiveness per dollar vs. the full window |
| --------------------------------------------------------------------- | --------------------------------------------- | -------------------------------------------- |
| β = 0.75, with no detail lost                                         | 23%                                           | +0.8%                                        |
| β = 0.5, with each compaction losing 55% of context (\$13.54 at 700k) | 37%                                           | +1.8%                                        |

</details>

[^sessions]:
    My 163 sessions from November 18 to 22, 2026, all on the 1-hour cache. Every
    figure here comes from them except u, the requests from a turn end to the
    next reset (n), the 56 compactions judged for mistakes (September 17 to
    December 2) and the re-reads after Claude Code's compactions near 367k
    (December 1 and 2). Measured parameters carry 90% intervals from resampling
    sessions. [`model/docs.py`](model/docs.py) writes them all to
    [`docs/figures.json`](docs/figures.json) except the re-reads, and
    `model/calibrate.py` adds u. All costs use Opus 5.5's 1-hour cache list prices unless a figure
    specifies the 5-minute cache. The formulas measure costs in cached reads (the price of reading one token from the prompt cache, \$0.20 per
    million tokens on Opus 5.5; [Prices by model](docs/cost-model.md#prices-by-model) lists other
    models). Replayed as sparkjoy ran, the sessions cost within 3% of what their
    transcripts log. On a subscription, the same tokens count against usage
    limits rather than a direct bill.

[^idle]:
    Claude Code's idle compaction compacts a conversation of 200k tokens or more
    just before its 1-hour prompt cache expires. It runs only in interactive
    sessions in a terminal, VS Code's chat panel, or the desktop app's Code tab,
    and only while
    [`idleCompaction`](https://code.claude.com/docs/en/settings-reference#idlecompaction)
    is enabled (the default). It doesn't run in sessions started with
    `claude --bg` or from agent view (`claude agents`)
    ([#103866](https://github.com/anthropics/claude-code/issues/103866)). 144 of
    my 163 sessions ran in agent view. sparkjoy replaces idle
    compaction with its own idle check, so replaying sessions with idle
    compaction active changes only the baselines without sparkjoy.

[^parts]:
    Every component except the context read is measured across the 67,388
    requests in my sessions. The post-compaction cache write is broken down by
    how many characters each source contributed to the first request after each
    of the 478 compactions and to the requests following it, converted at
    characters per token fitted to logged usage (`model/context.py`).

</details>
<!-- End of the generated copy. -->
