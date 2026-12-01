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

A small Claude Code plugin that lets Claude decide when to compact. It [cuts the
total cost of long sessions by 15% to 35%](#cost-saving), depending on your usage patterns and configs.

At the end of each turn, sparkjoy asks the model whether to compact and, if so, compacts the session, leaving it ready for your next prompt when you return. The question is [a small prompt](#how-it-decides) appended to the cached context, so asking is [very cheap](#faq).

Without sparkjoy, you need to judge the best time to compact and wait for `/compact` to run. Or Claude Code defaults to compacting at a set size or once the session sits idle, whether or not the context is still valuable:

|                | When it compacts                                                    |
| -------------- | ------------------------------------------------------------------- |
| `/compact`     | you type it                                                         |
| Claude Code    | at ~965k                                                            |
| Claude Code    | when idle, just before the one-hour cache expires, from 200k[^idle] |
| `/autocompact` | at a set size, even mid-turn                                        |
| **sparkjoy**   | at a turn end, on the model's decision (min 250k)                   |
| **sparkjoy**   | just before the cache expires, on the model's decision (min 175k)   |

A comparison of context lengths of a real session, with sparkjoy vs. modeled without:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-dark/7835ff6ecb7f.svg">
  <img alt="Context per request across one session of 3,506 requests over four days. With sparkjoy, dots mark the 68 times the plugin asked whether to compact, 62 at turn ends and 6 when idle. At 32 of them the session kept going, 16 times in a row as it grew from 445k to 700k, and at the other 36 it compacted, at sizes from 154k to 713k tokens. In a replay without it, the context climbs to about 960k each time before Claude Code compacts, seven times in all." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-light/973c3d48eead.svg">
</picture>

Every request reads the whole context, so the area under each line is the number of tokens read during the session. Each dot marks a time the plugin asked the session's
model whether to compact; the larger dots mark the times the session compacted.

## Install

### Claude Code

At the Claude Code prompt:

```
/plugin install sparkjoy --marketplace max-sixty/sparkjoy
```

Or in a terminal:

```
claude plugin install sparkjoy --marketplace max-sixty/sparkjoy
```

To see its verdicts without compacting anything, run
`/sparkjoy classify`; then later turn on compaction with `/sparkjoy on`.

### Pi (`@earendil-works/pi-coding-agent`)

```bash
pi install git:github.com/max-sixty/sparkjoy
```

Or try it for one session:

```bash
pi -e git:github.com/max-sixty/sparkjoy
```

Use `/sparkjoy` inside Pi to view or change settings (`on`, `classify`, `off`, `floor`, `idle-floor`, `lean`, `instructions`). Settings and logs are stored in `~/.pi/agent/sparkjoy/`.

### Pi Durable (`@earendil-works/pi-durable`)

```ts
import { createSparkjoyDurableExtension } from 'sparkjoy/durable'

registry.install(
  createSparkjoyDurableExtension({
    mode: 'on', // 'on' | 'classify' | 'off'
  }),
)
```

Verdicts and optional per-conversation overrides are persisted in `SparkjoyDoc`, and idle checks run as background durable tasks so `waitForIdle()` stays unblocked.

## What it does

- **It asks the session's model whether to compact now**, compacting if
  the model says to. It asks when a turn ends, and in an idle session just
  before the prompt cache expires: after 55 minutes on the one-hour cache, or 4
  minutes on the 5-minute cache. Claude Code keeps the session tagged as `Working` until the compaction is complete, so a session is ready for the next prompt on your return.
- **It prints each verdict** in the transcript, as a dim line with its reason.
  In the session above, it kept the context while a move was half done:

  ```
  sparkjoy: Kept at 362k tokens: The README move is half done: unpushed files, a helper still running, and a page rebuild that hasn't been run yet
  ```

  ...and then once the changes were on main, it compacted the session:

  ```
  sparkjoy: Compacting at 404k tokens: Move is finished and pushed; file paths, commands and conventions fit in a summary, and files can be re-read
  ```

- **It logs each verdict and compaction** outside the transcript, as a JSON line
  in `log/<session>/<day>.jsonl` in its data folder,
  `~/.claude/plugins/data/sparkjoy-sparkjoy/`, with what the line leaves out: the
  context in tokens, the figures its question stated, the model's whole answer,
  and what the question read from the prompt cache. The report reads it.
  Uninstalling sparkjoy deletes the folder, and the log with it.

- **`/sparkjoy report`** opens a page on your sessions of the last 14 days,
  with every verdict and what the compactions saved. It fits the [cost
  model](#cost-model) to those sessions, and sparkjoy uses the fit from then on.
  It runs on your machine and doesn't send your transcripts anywhere. It needs
  [uv](https://docs.astral.sh/uv/).

<details>
<summary>Sample report</summary>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/report-dark/ae8f1f0ff57e.png">
  <img alt="A sparkjoy report for 8 to 22 November, under the sparkjoy logo: saved $5,243, 26% of what the sessions would have cost without its compactions; 969 verdicts, 727 compacted and 238 kept; the floors that cost least for these sessions; then a table of sessions, each with its context per request with and without sparkjoy's compactions, its verdicts and its cost." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/report-light/ab1d9a9907e2.png">
</picture>

</details>

- **`/sparkjoy bug`** drafts a bug report from the session's transcript, with
  sparkjoy's settings and what you say went wrong, and files it here once you
  agree. When one of sparkjoy's lines reports a bug, such as a question that
  failed, the next line suggests running `/sparkjoy bug`.

## Surprising facts about compactions

The [cost model](#cost-model) has a lot of detail about compactions. In doing this work, some points that I found interesting[^prices]:

- Compacting while the cache is warm is cheap. Even at Claude Code's default of 965k, a cache-warm compaction costs \$1.14.
- But missing the cache is very expensive. After the cache lapses, the same compaction
  costs \$8.41.
- The compaction's produced summary is small, about 5k tokens, so the compaction
  request's output, with the analysis it writes first, contributes only \$0.13 of the \$1.14.
- Most of a compaction's cost, \$0.82, is the cache write of the subsequent request after compaction, mostly files, skills, instructions and
  memory read again.
- Because the cache write is most of a compaction's cost, other ways to shrink
  the context, such as dropping old tool results, are rarely cheaper. A request
  reads from the cache only the context before its first change, so after old
  tool results are dropped, the next request writes everything after the
  earliest of them to the cache again. Once that is about 130k tokens, the write
  costs as much as a compaction.
- When to compact makes a large difference to cost, particularly in long
  sessions, so it's worth asking the model with the session's whole context. In
  my sessions, the questions cost \$43, and sparkjoy saved \$2,893 after paying
  for them.
- This shape of costs is particularly prominent since the recent changes in Opus & Fable cache-read costs; where Fable 5.2 and Opus 5.5 cut their cache-read costs by 80% & 60% respectively.

[^prices]:
    Prices are Opus 5.5's API prices throughout. On a subscription, the same
    usage costs a small fraction of that, but the proportions between cache
    reads, cache writes and output are broadly the same.

## Cost saving

What my sessions of
18 to 22 November cost[^sessions], with sparkjoy and in a replay without it:

<!-- Generated from docs/cost-model.md's Results by docs/embed.py; edit that file. -->

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/savings-dark/1bab68762b60.svg">
  <img alt="What 163 sessions cost, as three bars: $9,541 under Claude Code's default in a replay without its idle compaction, $8,056 in a replay with it, and $6,610 with sparkjoy as the sessions ran, 31% and 18% less." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/savings-light/65c09ddcc3ad.svg">
</picture>

The replay prices the same requests without sparkjoy's compactions or its
questions, so Claude Code compacts on its own near 965k, and where its idle
compaction runs[^idle], also an idle context from 200k. If a request gets less
done with a smaller context, sparkjoy saves less per unit of work than it saves
in cost, as modeled below in [Cost and context](docs/cost-model.md#cost-and-context).

Resampling my sessions puts the saving between 16% and 32%, whether or not
Claude Code's idle compaction runs.

<!-- End of what sparkjoy saves. -->

`/sparkjoy report` replays your own sessions the same way. In mine, the context
each request carried, as sparkjoy ran and in a replay without it:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/context-dark/06205e73ada5.svg">
  <img alt="Share of requests at each context size. With the plugin, most requests carry 100k to 350k tokens; without it, a long tail runs to 1M." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/context-light/c52accb0f277.svg">
</picture>

## How it decides

sparkjoy asks the session's own model whether now is a good time to compact, at
each turn end from 250k and again just before an idle session's prompt cache
lapses. It asks at the end of a turn because that's the most likely point where the prior details in the context are likely to no longer be needed.

To ask, it forks the conversation for one
request. The fork reads the whole conversation, which is already in the prompt
cache. The model answers in about 100 tokens, a verdict and a one-line
reason. Claude Code sends the fork to the session's own model, so the
conversation isn't sent to any other model or service.

The question asks whether the next turns are likely to need the details which a summary would drop (such
as failed attempts or a design still taking shape), and states how many
requests a compaction takes to pay for itself at the context's current size.

### The prompt

<details>
<summary>At the end of a turn, for a 500k context, with default params</summary>

<!-- Generated from question() in hooks/register.ts, at a turn end, by docs/embed.py; edit that function. -->

````
Decide whether to compact this session now. This request comes from the sparkjoy plugin, not from the user, and a program reads your answer.

Your turn just ended, with 500k tokens of context. A compaction would cut it to about 142k, and pays for itself once the session runs 14 more requests that need nothing it dropped (a turn runs a median of 9). Keeping only puts the compaction off: Claude Code compacts on its own, in the middle of a turn, once the context nears its limit.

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

<!-- Generated from question() in hooks/register.ts, in an idle session, by docs/embed.py; edit that function. -->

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

Parameters are fitted to your own sessions by running `/sparkjoy report`.

### Evals

<details>
<summary>The question's verdicts at turn ends from my sessions</summary>

Each turn end's label is chosen from what the session did next, and each run
sends the request the plugin's fork would have sent there, rebuilt from the
session's own records, with the questions above: at the end of a turn on 25
and 26 November 2026, and idle on 30 November[^evals]:

| turn ends                                                                                   | context   | label   | runs that matched it |
| ------------------------------------------------------------------------------------------- | --------- | ------- | -------------------- |
| six that finished a piece of work                                                           | 294k–739k | compact | 24 of 24             |
| one that stops to ask, where the ask holds all the next turn needed                         | 479k      | compact | 4 of 4               |
| three in the middle of a task                                                               | 519k–569k | keep    | 16 of 18             |
| one in the middle of a task, 112k short of Claude Code's compaction                         | 853k      | compact | 0 of 2               |
| seven idle for 55 minutes: the six turn ends labelled keep, and one after everything landed | 210k–569k | compact | 21 of 21             |

sparkjoy asks at the end of a turn only from 250k, so the table leaves out a
natural break at 210k labelled keep. Two keeps added on 30 November, at 360k
and 366k, have no runs of the turn-end question yet. Some labels are
uncertain, since each records what the session did next rather than what it
needed ([Where this leaves them](evals/README.md#where-this-leaves-them)).

In the middle of a task, an earlier question that listed each figure behind
the costs compacted in all 12 runs. Without that list the model keeps there,
and its verdict follows its answer about the detail whatever the question says
of the context's size. Telling it the context held 300k, 500k, 700k or 900k
moved no turn end's verdict in step with the size under any of three wordings,
and five wordings kept in all 16 runs at real turn ends at 853k and 928k
([Size](evals/README.md#size)).

The hook reads only `compact` and `reason`, yet the question asks for `next` and
`needs_detail` first, because without them the model seldom keeps the context:
at the mid-task turn ends an earlier wording kept in 13 of 16 runs with the two
fields and in 3 of 16 without them (p = 0.001). The two fields cost about 20
output tokens a question.

</details>

[^evals]:
    The [evals](evals/README.md) put the question to the model at turn
    ends from my sessions.

## Settings

```
/sparkjoy on         ask, and compact when the model says to (the default)
/sparkjoy classify   ask and show each verdict, but compact nothing
/sparkjoy off        ask nothing
/sparkjoy            show the mode, the floors it asks from, and any lean
```

| setting        | default                     | what it sets                                                                                                                                          |
| -------------- | --------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| `mode`         | `on`                        | `on`, `classify` or `off`, as the commands above set it                                                                                               |
| `floor`        | the report's fit, else 250k | the context, in tokens, from which sparkjoy asks at a turn end                                                                                        |
| `idle_floor`   | the report's fit, else 175k | the context from which it asks in an idle session                                                                                                     |
| `lean`         | 0                           | how much cheaper its question at a turn end counts a compaction: 2^lean times, so 1 halves its cost and -1 doubles it; the floors stay where they are |
| `instructions` | none                        | your own guidance, added to its question ([The prompt](#the-prompt))                                                                                  |

`/config` lists them under sparkjoy. In `~/.claude/settings.json`, they look
like this:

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

- It acts only in sessions with a 1M-token context window, the size its defaults
  are fitted to, and only in interactive ones, not in `-p` runs or SDK hosts.
- Its default floors, 250k at a turn end and 175k in an idle session, are
  fitted to my sessions ([Floors](docs/cost-model.md#floors)). My sessions hold
  about 139k after a compaction, much of it my own instructions and skills, and if
  your sessions hold less after a compaction, lower floors would cost them less. `/sparkjoy report`
  fits the floors to your own sessions, and you can set them yourself
  ([Settings](#settings)).
- It leaves Claude Code's own compaction on, so Claude Code still compacts when
  a turn fills the window. Where Claude Code's idle compaction runs[^idle], it
  also compacts an idle context of 200k or more itself, before sparkjoy would
  ask.
- I run sparkjoy without `/autocompact`. If you set it, keep it above sparkjoy's
  turn-end floor. With `/autocompact` at or below the floor, Claude Code compacts
  in the middle of a turn whenever the context reaches that setting, so the
  context is below the floor at every turn end and sparkjoy never asks there.

## FAQ

<details>
<summary>Isn't it expensive to ask with the whole context at every turn end?</summary>

Because the context is cached, it's really cheap to send another request with
the existing context and a short prompt added on. On Opus 5.5, reading a full
context window of 1M tokens from the cache costs \$0.20, or \$0.05 at
sparkjoy's 250k floor. In my sessions of 18 to 22 November, the questions came
to less than 1% of what the sessions cost.

</details>

<details>
<summary>Why does a verdict say sparkjoy missed the prompt cache?</summary>

The question behind it read less than nine tenths of the session's context
from the cache. In `read 31k of 162k`, the 31k is about the size of the system
prompt and tools, which Claude Code caches across sessions, and the 162k is all
the question's input.

When the turn before the question has just written to the cache, a miss is a
bug. The line then says `after missing the prompt cache the turn had just
written to`, and the next line suggests `/sparkjoy bug`.

An idle session's question comes just before the cache expires, and can find it
gone already:

- The cache belongs to the account's organization, so signing in to another
  account while the session sits idle drops it, in every session that follows
  the sign-in.
- sparkjoy waits 4 minutes on the 5-minute cache and 55 on the one-hour cache,
  counting from the turn's end, while the cache's lifetime counts from when the
  turn's last request was sent. So a last request that ran for minutes can leave
  the cache expired when the question comes.

Claude Code doesn't tell the plugins you install which account a session runs
under, so the line can't say which happened, and ends
`/sparkjoy report lists the misses`. The report's table of misses shows, beside
each one, how many of the other sessions active then lost their cache too, as a
sign-in makes them do. If idle misses keep coming that you can't account for,
run `/sparkjoy bug idle questions keep missing the cache` in a session that
had one.

</details>

<details>
<summary>sparkjoy compacts once my work is finished, just before I close the session. Isn't that a waste?</summary>

It is, but a small one. Most of a compaction's cost is the cache write of the
request after it: at 500k, \$0.82 of the \$1.05 ([What a request and a compaction
cost](docs/cost-model.md#what-a-request-and-a-compaction-cost)). So if you close the
session right after a compaction, the compaction costs only \$0.23: \$0.10 to read
the context from the cache, and \$0.13 to write the summary. The read is cheap
because sparkjoy compacts only while the cache holds the context.

If you continue the session after its cache has expired, its first request writes
the whole context to the cache again. At 500k that costs \$3.73, \$2.89 more than
the first request after a compaction. So the compaction reduces costs if you
continue even one session in 12.

In my sessions of 18 to 22 November, 7 of sparkjoy's 470 compactions ended a
session, while 131 were followed by a request after the cache had expired.
`/sparkjoy report` counts both for your sessions.

</details>

<details>
<summary>What if I didn't want the compaction?</summary>

Press Esc twice, pick the last prompt before the compaction, and choose Restore
conversation. This rewinds one turn too far, dropping Claude's reply to that
prompt, because Claude Code has no rewind point at the compaction itself. Follow
[anthropics/claude-code#112303](https://github.com/anthropics/claude-code/issues/112303),
which asks for one.

To have the model keep the context in cases like yours, describe them in
sparkjoy's [`instructions`](#settings).

</details>

<details>
<summary>How does sparkjoy differ from other compaction plugins?</summary>

Two other plugins also compact before the window fills, and never in the middle
of a turn:

- [Compactly](https://github.com/swapnildahiphale/compactly) asks Sonnet, at
  each prompt you send from 150k, whether the work has reached a natural break,
  and if so compacts before sending the prompt. After a turn that commits,
  pushes or opens a pull request, it also compacts if no prompt comes within 55
  minutes.
- [claude-smart-compact](https://github.com/mdseyam-as/claude-smart-compact)
  compacts at every turn end from 180k unless you send a message first. Haiku
  says whether the task is done, and its answer sets how long the plugin waits,
  60 seconds or up to 8 minutes. From 350k it compacts as soon as the turn ends.

Both decide from under 8,000 characters of the transcript, and neither gives its
model the cost of keeping or compacting. sparkjoy asks the session's own model,
which reads the whole transcript, and gives it both costs at the context's
current size.

</details>

<details>
<summary>How do I keep sparkjoy up to date?</summary>

Claude Code leaves auto-update off for plugins installed from GitHub. Ask
Claude to turn it on for sparkjoy, or open `/plugin`, select sparkjoy in the
Marketplaces tab, and turn it on there. Until then, sparkjoy checks GitHub once
a day, and when a newer version has been out for a day or more, says so in the
transcript with the command that updates it. It doesn't check where Claude
Code's updates or nonessential traffic are turned off.

</details>

# Cost model

sparkjoy's default floors come from a model of the cost of keeping a context
and the cost of compacting it, fitted to my sessions.

<!-- Generated from docs/cost-model.md by docs/embed.py; edit that file. -->
<details>
<summary>The cost model</summary>

To understand what makes a good compaction policy, we can model how a policy
affects what a session costs and how much context its requests have. The model
finds when a session should compact, and what sparkjoy saves against Claude
Code's default.

## The models

As with any model, there's a trade-off between simplicity and completeness. A
simple model gives a formula that shows which parameters matter, and a fuller
one follows real sessions more closely. There are a few models, each in a
section below, and each adds something the one before it leaves out:

- **[Cost alone](docs/cost-model.md#cost-alone).** It assumes a request gets as much done at any
  context, so only tokens count, and that the context grows by the same number
  of tokens with each request. The most efficient threshold, where a request
  costs least on average, then has a closed form.
- **[Cost and context](docs/cost-model.md#cost-and-context).** It assumes a request gets more done
  with a larger context, in proportion to a power β of the context's size, with
  one β for all work. The most efficient threshold is then the one where the
  cost per unit of work done is lowest.
- **[Idle sessions](docs/cost-model.md#idle-sessions).** It adds sessions that go idle. An idle
  session is worth compacting just before its prompt cache lapses, at a smaller
  context than a session in use.
- **[Mid-turn or at a turn end](docs/cost-model.md#mid-turn-or-at-a-turn-end).** It assumes a
  compaction also loses a share u of the context, the unfinished state its
  summary can't carry, more in the middle of a turn than at its end. Asking only
  at turn ends avoids the larger u, but during a long turn the context can grow
  past the most efficient threshold.
- **[A classifier](docs/cost-model.md#a-classifier).** It assumes β and u vary with the work
  ahead. A classifier that tells work with a high β or u from work with a low
  one, as sparkjoy's question aims to, lets the session compact each kind of
  work where it costs least.
- **[The share at a turn end](docs/cost-model.md#the-share-at-a-turn-end).** It decides at one
  turn end from the share of the context the work ahead needs, which it has to
  read back after a compaction, and gives the share under which compacting
  pays.
- **[A replay of my sessions](docs/cost-model.md#a-replay-of-my-sessions).** It keeps every logged
  request and moves only the compactions, so it includes what the other models
  leave out: uneven growth, long turns, cache lapses and sessions that end.

## Results for my sessions

What my sessions of 18 to 22 November cost on Opus 5.5[^sessions], with sparkjoy
and in a replay without it:

<!-- What sparkjoy saves -->

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/savings-dark/1bab68762b60.svg">
  <img alt="What 163 sessions cost, as three bars: $9,541 under Claude Code's default in a replay without its idle compaction, $8,056 in a replay with it, and $6,610 with sparkjoy as the sessions ran, 31% and 18% less." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/savings-light/65c09ddcc3ad.svg">
</picture>

The replay prices the same requests without sparkjoy's compactions or its
questions, so Claude Code compacts on its own near 965k, and where its idle
compaction runs[^idle], also an idle context from 200k. If a request gets less
done with a smaller context, sparkjoy saves less per unit of work than it saves
in cost, as modeled below in [Cost and context](docs/cost-model.md#cost-and-context).

Resampling my sessions puts the saving between 16% and 32%, whether or not
Claude Code's idle compaction runs.

<!-- End of what sparkjoy saves. -->

That range joins two 90% intervals: 28–32% without Claude Code's idle
compaction and 16–20% with it. A single session's saving varies more: of the
quarter of sessions that cost the most, eight in ten saved 22% to 43%, or 4%
to 34% where Claude Code's idle compaction runs.

<!-- TODO: Work through the cost model to give sparkjoy's saving per unit of work beside its saving in cost.
If a request at 250k gets half as much done as one at 1M (β = 0.5), sparkjoy as it ran saves 11.2% per unit
of work without Claude Code's idle compaction and 3.1% with it, against 30.5% and 18.4% in cost; model/docs.py
doesn't compute these yet. -->

## Costs

The models before the replay price a session as cycles, each a run of requests
and the compaction that ends it. This section gives what a request and a
compaction cost, in symbols and then in my sessions' figures.

<details>
<summary>The model's symbols</summary>

**Variables**

| symbol | what it is                                                                                  |
| ------ | ------------------------------------------------------------------------------------------- |
| x      | Context of a request, in tokens. Over each cycle between compactions, it grows from K to X. |
| X      | Context at which the session compacts, in tokens.                                           |

**Functions of the variables**

| symbol | what it is                                                                                                                                                                                                              |
| ------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| c(x)   | Cost of a request with context x, in cached reads: $`c(x) = h\,x + c_0`$.                                                                                                                                               |
| F(X)   | Cost of a compaction at context X, in cached reads: $`F(X) = F_0 + X`$, since the compaction request reads the whole context.                                                                                           |
| η(x)   | Effectiveness of a request with context x, how much it gets done, relative to a request with the full 1M window: $`\eta(x) = (x / 1\text{M})^\beta`$.                                                                   |
| J(X)   | Cost per unit of effectiveness when the session compacts at X, in cached reads, a cost-effectiveness ratio. It is the cost of a cycle's requests and its compaction, divided by the sum of its requests' effectiveness. |

**Parameters**

| symbol | what it is                                                                                                                                                                                                                                                                                                                                                                                 |
| ------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| K      | Context after a compaction, in tokens. It is the first request's context (the system prompt and tools, instructions, the summary, and recent messages and files), plus the files the next few requests read again.                                                                                                                                                                         |
| g      | Growth of the context per request, in tokens, from tool results, files read and the model's own output.                                                                                                                                                                                                                                                                                    |
| P      | Size of the system prompt and tools, in tokens. Claude Code keeps this part of K in a cache shared across sessions, so it stays cached through a compaction.                                                                                                                                                                                                                               |
| N      | Output of the compaction request, in tokens: an analysis, which Claude Code drops, then the summary.                                                                                                                                                                                                                                                                                       |
| w      | Price of one token's cache write, in cached reads.                                                                                                                                                                                                                                                                                                                                         |
| o      | Price of one output token, in cached reads.                                                                                                                                                                                                                                                                                                                                                |
| β      | Growth of a request's effectiveness with its context: each doubling of the context makes a request $`2^\beta`$ times as effective.                                                                                                                                                                                                                                                         |
| u      | Share of the context a compaction loses: the unfinished state its summary can't carry, which the work after it redoes. With t the share of the context the unfinished task has taken, f the chance the task is finished, and q the share of what continuing the task needs that a summary can carry, $`u = (1 - f)(1 - q)\,t`$. A compaction at X then costs $`F(X) + \rho\,u\,X`$ in all. |
| h      | Cost per request of one token in the context, in cached reads: one read, or a cache write where the request finds the cache lapsed and writes its context again, blended over the requests. The cache lapses when it expires or is invalidated.                                                                                                                                            |
| c₀     | Fixed cost of a request, the part that doesn't grow with its context, in cached reads. It is the request's output, its uncached input, and the cache write of its g new tokens, less (h − 1)(P + g), the part of h's cache writes that a request after a lapse doesn't add.                                                                                                                |
| F₀     | Fixed cost of a compaction, in cached reads. It is the compaction request's output, plus the extra cost of the cache write of the K − P tokens outside the shared cache: $`F_0 = oN + (w - 1)(K - P)`$.                                                                                                                                                                                    |
| ρ      | Cost of redoing one token of the work a compaction lost, in cached reads. A request just after a compaction costs c(K) and adds g tokens: $`\rho = c(K) / g`$.                                                                                                                                                                                                                             |

**Result**

| symbol | what it is                                                                                                                                                                                   |
| ------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| X\*(β) | Most efficient threshold, the value of X that makes J lowest at a given β, in tokens. X\*(0) is the most efficient threshold when only cost counts. Where the β is clear, it is written X\*. |

</details>

The models take each cycle to start at K, right after a compaction, and to grow
by g tokens with each request until the session compacts at X. A request with
context x costs

$`\displaystyle c(x) = h\,x + c_0`$

Each token in the context costs one cached read. A request that finds the cache
lapsed writes its context to the cache again, all but the P tokens of system
prompt and tools, at w cached reads a token, w − 1 more than the read. h blends
the read and the write over the requests, so it is what one token in the context
costs a request on average. A lapse at the first request after a compaction
adds nothing, since the compaction's cost already counts that request's cache
write.
c₀ is the part that doesn't grow with the context: the request's output, its
uncached input, and the cache write of its g new tokens, less (h − 1)(P + g).
A request after a lapse doesn't write P again, and h would otherwise count its
g new tokens twice.

A compaction at X reads the whole context and outputs N tokens, an analysis and
then the summary, at o cached reads each. The requests after it make a cache write of
the K tokens of context after it, all but the P tokens of system prompt and tools,
which Claude Code keeps in a cache shared across sessions:

$`\displaystyle F(X) = F_0 + X, \qquad F_0 = o\,N + (w - 1)(K - P)`$

[Parameter values](docs/cost-model.md#parameter-values) gives my sessions' value for each
parameter and where it comes from.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-dark/90f6ce91bb58.svg">
  <img alt="Eight panels, two rows by four columns, in symbols without figures. Columns: compact early, compact at X*(0), compact late, and Claude Code's default, which compacts near the window's end. Top row, the context: a sawtooth rising from K to the column's X and dropping back to K, with many short teeth when compacting early and one long tooth under Claude Code's default. Bottom row, cost per request: the request's own cost, rising with the context, with its share of the compaction ending its cycle on top, thick when compacting early and thin when late. A line marks each column's mean cost per request, lowest at X*(0)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-light/dbd81c7ccf95.svg">
</picture>

### What a request and a compaction cost

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-dark/1c807e1b5ea9.svg">
  <img alt="Two panels against the context x, from 0 to 965k, in dollars; parts named in orange are fitted to the sessions. Top, a request's cost by part with the cache warm, the fixed parts at the bottom: output and uncached input, and the cache write of the new tokens, about $0.027 together; above them the cache read of the context, the only part that grows; $0.055 in all at 139k and $0.167 at 700k. Bottom, F(x), a compaction's cost by part, about $1 at any context: the compaction request's output, $0.13; the cache write of the context after it, $0.82, in three bands by source, the summary and the rest of the context $0.17, files re-attached or read again $0.12, and skills, instructions and memory $0.52; and the cache read of the context, the only part that grows; $1.09 at 700k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-light/0974f7cb0870.svg">
</picture>

A compaction costs about \$1 whatever the context it compacts[^parts], since
most of it is the cache write of the context after it, and nearly all of that
context is loaded again.

Once the prompt cache lapses, the compaction first writes the context to the
cache again, so a compaction at 500k costs \$4.69 rather than \$1.05. sparkjoy
asks an idle session whether to compact before its cache lapses
([Idle sessions](docs/cost-model.md#idle-sessions)):

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-dark/4b771cce043d.svg">
  <img alt="A compaction's cost by part after the prompt cache lapses, against the context x, from 0 to 965k, in dollars; parts named in orange are fitted to the sessions. At the bottom, as in the chart of F(x) above, the compaction request's output and the cache write of the context after it, in three bands, about $0.95 together at any context. Above them, the cache write of the context after a lapse grows with the context, and the cache read of the context lies on top. In all, $2.29 at 200k against $0.99 while the cache holds the context, $4.69 at 500k against $1.05, and about $8.41 at 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-light/3d218260be83.svg">
</picture>

The larger the context, the sooner a compaction pays for itself. After a
compaction at 700k, each later request reads 561k fewer tokens, and the
compaction pays for itself within 9 requests; at 400k within 18, and at 200k
within 73:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-payback-dark/488cb82af32a.svg">
  <img alt="Later requests until a compaction pays for itself, against the context it compacts. The curve falls steeply from above 100 just past 139k, the context after a compaction, to 73 requests at 200k, where each later request reads 61k less, 18 at 400k, reading 261k less, and 9 at 700k, reading 561k less, then flattens toward 6 near 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-payback-light/9eaf54ad005c.svg">
</picture>

## Cost alone

Every request reads the whole context, so a session that compacts late pays to
read a large context on every request, and one that compacts early pays for more
compactions. A request's average cost over a cycle, its share of the compaction
included, is lowest where it equals the marginal cost, the cost of one more
request before compacting, as in Harris's economic order quantity. That
threshold, X\*(0), has a closed form:

$`\displaystyle X^*(0) = K + \sqrt{\frac{2g\,(F_0 + K)}{h}}`$

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-dark/3dd1013849e9.svg">
  <img alt="Cost per request against the compaction threshold X, in symbols without figures. The average, a request's cost with its share of the compaction included, falls steeply from just above K to its minimum at X*(0), then rises slowly to Claude Code's default near the window's end, where a hollow dot marks it. The marginal cost, a straight grey line from K, rises through the minimum, where a filled dot labelled min(cost) at X*(0) marks the crossing." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-light/217eddcf6acb.svg">
</picture>

For my sessions, X\*(0) is 259k, with a 90% interval of 253–263k:

$`\displaystyle X^*(0) = 138.7\text{k} + \sqrt{\frac{2 \cdot 1627 \cdot (4.75\text{M} +
138.7\text{k})}{1.107}} = 138.7\text{k} + 119.9\text{k} = 259\text{k}`$

Compacting there, a request costs \$0.084 on average, its share of the
compaction included, against \$0.151 under Claude Code's default.

## Cost and context

A request's effectiveness η(x) is how much it gets done with context x. If a
request gets more done with a larger context, compacting costs more than tokens,
since the requests after a compaction work with less context. The most efficient
threshold then minimizes J, a cycle's cost per unit of its effectiveness:

$`\displaystyle J(X) = \frac{g\,F(X) + \int_K^X c(x)\,dx}{\int_K^X \eta(x)\,dx}`$

J is lowest at X\*(β), where one more request costs as much per unit of what it
gets done as the cycle's average. That request's cost is c(X) plus the g tokens
it adds to the compaction's read:

$`\displaystyle \frac{c(X^*) + g}{\eta(X^*)} = J(X^*)`$

The model takes η to be a power of the context, relative to a request with the
full 1M window, so each doubling of the context multiplies it by $`2^\beta`$:

$`\displaystyle \eta(x) = \left(\frac{x}{1\text{M}}\right)^\beta`$

β sets how much the work gets from a larger context. Work that builds on its
history, such as a design that takes shape over many turns, has a larger β than
work that needs only a summary of what came before.

At β = 0, where a request gets as much done at any context, J is the average
cost under [Cost alone](docs/cost-model.md#cost-alone), and the condition above gives its closed
form, X\*(0). That is an extreme simplification: it says a request at 150k gets
as much done as one at 1M. No session measures β, so this document's figures
take a base case of β = 0.5, where a request at 250k gets half as much done as
one at 1M, and [Sensitivity](docs/cost-model.md#sensitivity) shows how the most efficient
threshold moves with β.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-dark/079c9517a0c6.svg">
  <img alt="Effectiveness η(x), relative to a request at 1M, against the context x, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker. β = 0 is flat at 100%; the others rise from 0 to 100% at 1M, β = 1 in a straight line." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-light/72f3930e9a05.svg">
</picture>

η depends only on the context's size, so a request right after a compaction, at
K, counts as getting as much done as one at K before any compaction. At β above
0, the requests after a summary that keeps everything the work needs get more
done than requests at K before any compaction, so compacting pays more than the
model says. A summary that drops detail the next turns need costs more, in a
mistake, a correction from the user or a step run again, which [Mid-turn or at a
turn end](docs/cost-model.md#mid-turn-or-at-a-turn-end) adds as u, the share of the context a
compaction loses.

### Cost at each threshold

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-dark/f38d49830002.svg">
  <img alt="Two panels against the compaction threshold from 139k to 965k, each relative to Claude Code's default, compacting at 965k. Top, a request's cost and its effectiveness, each averaged over a cycle. The cost, its share of the compaction included, is the same at any β: it falls steeply from 139k to its lowest, 56% at 259k, and rises to 100% at 965k. The effectiveness, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker, is flat at 100% for β = 0, and for the others rises from 72%, 52% and 25% at 139k to 100% at 965k. The cost line drops below the lines for β of 0, 0.25 and 0.5 at 157k, 171k and 213k and stays below them to 965k, and it is above the line for β = 1 everywhere. Bottom, their ratio, cost per unit of effectiveness, for the same β. The first three fall steeply from 139k to a minimum and rise to 100% at 965k; dots mark the minima: 55.6% at 259k for β = 0, 69.9% at 295k for 0.25 and 86.2% at 380k for 0.5. β = 1 stays above 100% and falls to it at 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-light/9d6867829cef.svg">
</picture>

At β = 0.5, the most efficient threshold X\*(0.5) is 380k, with a 90% interval
of 372–386k. Compacting there costs 13.8% less per unit of work than Claude
Code's default, and compacting anywhere from 311k to 476k comes within a point
of that.

### Sensitivity

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-sensitivity-dark/87498fe2066f.svg">
  <img alt="Horizontal bars at β = 0.5, one for each parameter measured in the sessions and one for β, from the most efficient threshold with the parameter halved (open dot) to the threshold with it doubled (filled dot), with a thick segment where the threshold lies across a measured parameter's 90% interval, and a vertical line at the most efficient threshold with every parameter as measured, 380k. β: 295k to 965k, where Claude Code compacts. K: 274k to 582k. g: 300k to 512k. P: 394k to 347k. h, with what it adds to one read halved and doubled: 390k to 362k. N: 373k to 393k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-sensitivity-light/67a4ed519b69.svg">
</picture>

Across their 90% intervals, the measured parameters move the most efficient
threshold by 10k at most. β moves it much further. At β = 0.25 it is 295k, and at
β = 1 no threshold below Claude Code's default costs less per unit of work than
the default.

That interval covers only my sessions, and K differs more between users, since
most of it beyond the shared system prompt is the user's own instructions and
skills. A published session with few of them
([anthropics/claude-code#87602](https://github.com/anthropics/claude-code/issues/87602))
would have a K of roughly 60–70k on a 1M window, which puts the most efficient
threshold near 270k. So `/sparkjoy report` fits K and the floors to each user's
sessions.

## Idle sessions

Once the cache lapses, an idle session's next request makes a cache write of the
whole context, compacted or not. If the session keeps its context, that request
costs P + w(x − P). Compacting first, while the cache still holds the context,
costs x + oN for the compaction request and then P + w(K − P). Counting only the
next request, which understates the saving, compacting first is cheaper when

$`\displaystyle x > \frac{o\,N + w\,K}{w - 1}`$

For my sessions, compacting first pays from about 159k, or from 171k on the
five-minute cache, where a cache write costs 25 cached reads.

## Mid-turn or at a turn end

Claude Code compacts after whichever request fills the window, and
`/autocompact` after whichever request reaches its threshold, so most of their
compactions fall in the middle of a turn. sparkjoy asks only at turn ends, on
the assumption that in the middle of a turn the work ahead nearly always needs
the context's detail. During a long turn, the context can then grow far past the
most efficient threshold before the turn ends. `/autocompact` set above
sparkjoy's floor would compact during those long turns as a backstop, but in the
middle of a turn.

The model assumes a compaction at x loses a share u of the context, the
unfinished state its summary can't carry, and that redoing that work costs
ρ u x. u is largest while the work ahead continues what the context holds, as in
the middle of a turn, smaller at a turn end in the middle of a task, and close
to 0 once a piece of work is finished. Here each compaction in the middle of a
turn loses Δu more of its context than one at a turn end. This section and the
next hold u the same at every threshold, so a compaction at a larger context
loses more tokens of work.

β and u describe costs that fall on different requests. Through β, every request
until the next compaction gets less done, and the more a compaction shrinks the
context, the less each gets done. The work u stands for is redone right after a
compaction. So u can differ between two moments in one piece of work, such as
the middle of a turn and the turn end a few requests later, while β is the same
at both.

The table below [replays](docs/cost-model.md#a-replay-of-my-sessions) my sessions at the base
case, β = 0.5, with each policy at its most efficient thresholds and also
compacting idle sessions from 175k. Its savings are against Claude Code's
default without its idle compaction.

| policy                                          | thresholds          | saves, at Δu = 0 | compactions mid-turn | costs as much as compacting after any request once Δu reaches |
| ----------------------------------------------- | ------------------- | ---------------- | -------------------- | ------------------------------------------------------------- |
| after any request                               | 400k                | 15.1%            | 267                  |                                                               |
| only at turn ends                               | 350k                | 12.8%            | 0                    | 5.5%                                                          |
| at turn ends, with a backstop after any request | 350k, backstop 400k | 15.0%            | 181                  | 0.5%                                                          |

No session of mine measures Δu: only 1 of their 478 compactions came in the
middle of a turn, too few to measure what one costs.

## A classifier

The sections above take β and u to be the same for all work, so one threshold
suits all of it. Here they vary with the work. The model assumes some work leans
on its history more than other work, a difference in β, and that a compaction at
a turn end in the middle of a task drops more of what the next turns need than
one at a turn end that finishes a piece of work, a difference in u.

A classifier that tells these kinds of work apart can compact each where it
costs least. sparkjoy is such a classifier. At each turn end past its 250k
floor, it asks a model to read the context and say whether to keep it or compact
it. Each question is a request that reads the context, and every saving below
counts what the questions cost. With no information, a classifier can do no
better than one threshold for all the work, so each table below gives that case
too.

The model takes as inputs how widely β and u differ across work, and how often
the classifier is right. No session of mine measures them yet, so the sections
below give what a classifier saves across a range of each ([What the model needs
measured](docs/cost-model.md#what-the-model-needs-measured)).

### Work that differs in β

β sets how much the requests between two compactions get done. So the classifier
sorts the work between compactions into two groups, by whether it judges that a
larger context lets the requests get much more done or only a little more, and
the session compacts each group's work at that group's own most efficient
threshold. With $`s_k`$ the share of the work of kind k, $`q_k`$ the share of it
the classifier says to compact, and $`J_k`$ the cost per unit of work of kind k
at its own β, from [Cost and context](docs/cost-model.md#cost-and-context), the classifier's cost
per unit of work is

$`\displaystyle J_\text{classifier} = \min_{X_1} \sum_k q_k\,s_k\,J_k(X_1) + \min_{X_0} \sum_k (1 - q_k)\,s_k\,J_k(X_0)`$

against $`J_\text{default} = \sum_k s_k\,J_k(965\text{k})`$ under Claude Code's
default, which the most efficient single threshold, $`J_\text{single} = \min_X
\sum_k s_k\,J_k(X)`$, never exceeds. Below, the classifier is right the same
share of the time in each group. The chart measures its accuracy by its
information: the mutual information between its verdict and which β the work
has, as a share of a perfect classifier's. A classifier right 9 times in 10 has
about half a perfect classifier's information, and one right 99 times in 100 has
about 90%.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-voi-dark/488f4c5cadd6.svg">
  <img alt="What a classifier saves against Claude Code's default, after what its questions cost, by its accuracy as a share of a perfect classifier's information, for 50% of the work at β = 1, 25% at β = 2 and 10% at β = 5, the rest at β = 0. With no information the β = 1 line starts at 0.6%, what the most efficient single threshold saves less the questions, and the other two at −1.7%, the questions' cost alone, since for them that threshold is Claude Code's own. A perfect classifier saves 15%, 22% and 25%. The β = 1 line climbs fastest at first, the β = 2 line crosses 0 at 16% of the information and then rises nearly straight, and the β = 5 line stays below 0 until about 46% of the information and reaches half its saving only at about 90%." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-voi-light/a11146f61833.svg">
</picture>

Each line of the chart shows a mix of work with mean β 0.5, the base case, in
which one share of the work is at the β shown and the rest at β = 0. The table
adds the base case where work differs, which also has mean β 0.5. In it, three
quarters of the work is at β = 0.25, work that gets only a little more done with
a larger context, and a quarter is at β = 1.25, work that gets much more done
with one.

| mix                                                                   | most efficient single threshold | it saves | a perfect classifier saves | right 9 times in 10, a classifier saves | a classifier saves more than the single threshold once right |
| --------------------------------------------------------------------- | ------------------------------- | -------- | -------------------------- | --------------------------------------- | ------------------------------------------------------------ |
| 50% at β = 1                                                          | 667k                            | 2.4%     | 14.5%                      | 9.9%                                    | 66% of the time                                              |
| 25% at β = 2                                                          | Claude Code's default           | 0        | 22.0%                      | 8.3%                                    | 75%                                                          |
| 10% at β = 5, work that stalls without its history                    | Claude Code's default           | 0        | 25.4%                      | −0.1%                                   | 91%                                                          |
| 75% at β = 0.25 and 25% at β = 1.25, the base case where work differs | 643k                            | 3.3%     | 18.0%                      | 13.1%                                   | 64%                                                          |

The [replay](docs/cost-model.md#a-replay-of-my-sessions) asks the classifier at turn ends, as
sparkjoy does, on the base case where work differs. Each session's turns come in
stretches of one kind of work, 5 turns long on average unless a row says
otherwise. At each turn end the classifier names the next turn's kind, and the
session compacts if its context has passed that kind's threshold. Each row that
compacts where the judgment says uses the pair of thresholds that costs least
for that row. An idle session compacts from 175k, or from the higher threshold
when the classifier expects β = 1.25 work next. The replay assumes that no
compaction loses detail the work needs.

| against Claude Code's default                                                     | thresholds for β = 0.25 and β = 1.25 work | without Claude Code's idle compaction | with it |
| --------------------------------------------------------------------------------- | ----------------------------------------- | ------------------------------------- | ------- |
| compacting at every turn end past sparkjoy's floors                               | 250k for both                             | −0.1%                                 | −7.4%   |
| compacting where its judgment says, right 9 times in 10                           | 280k and 900k                             | 10.0%                                 | 2.2%    |
| compacting where its judgment says, right every time                              | 260k and 900k                             | 12.2%                                 | 4.3%    |
| compacting where its judgment says, right 9 times in 10, in stretches of 20 turns | 270k and 930k                             | 10.9%                                 | 3.0%    |

### Turn ends that differ in lost detail

u depends on whether the work right after a compaction continues what the
context holds, so here the classifier picks the turn end to compact at, rather
than sorting the work into groups. A share m of turn ends fall in the middle of
a task, where a compaction loses a share u of its context. The rest finish a
piece of work, where a compaction loses none. Without a classifier, a compaction
falls at a turn end of either kind and loses $`m\,u`$ on average. A classifier right
at a share $`a`$ of the turn ends of each kind compacts only at turn ends it
calls finished, so each of its compactions loses

$`\displaystyle \bar u(a) = u\,\frac{m\,(1-a)}{m\,(1-a) + (1-m)\,a}`$

and the session compacts at the threshold where J, with $`\rho\,\bar u(a)\,X`$
added to each compaction at X, is lowest. Waiting for a turn end the classifier calls finished
moves each compaction later. A lower floor makes up for the average wait. The
wait also varies around that average, but J changes little near its lowest
point, so the variation costs little, and the model leaves the wait out.

The table below takes the base case, with half of turn ends in the middle of a
task. Its savings are against Claude Code's default, whose compactions fall
mid-turn and each lose u. Each row's dollars are what a compaction at a turn end
in the middle of a task loses at that row's single threshold.

| u, at a turn end in the middle of a task | most efficient single threshold | it saves | a perfect classifier saves | right 9 times in 10, a classifier saves | a classifier saves more than the single threshold once right |
| ---------------------------------------- | ------------------------------- | -------- | -------------------------- | --------------------------------------- | ------------------------------------------------------------ |
| 5%, \$0.69                               | 397k                            | 13.7%    | 14.5%                      | 14.0%                                   | 81% of the time                                              |
| 10%, \$1.45                              | 413k                            | 13.5%    | 16.3%                      | 15.4%                                   | 67%                                                          |
| 20%, \$3.11                              | 445k                            | 13.5%    | 19.7%                      | 18.1%                                   | 60%                                                          |
| 40%, \$7.07                              | 505k                            | 14.0%    | 25.7%                      | 22.8%                                   | 56%                                                          |

At u = 5%, a compaction loses 2.5% of its context on average, about as much as
my sessions' compactions did ([Parameter values](docs/cost-model.md#parameter-values)). A perfect
classifier's compactions lose none of it. So the more a compaction loses, the
more a classifier saves over the single threshold, since the session avoids the
whole loss at each turn end the classifier judges right, and pays for a question
at every turn end where it asks. The single threshold saves about as much at
every u, since Claude Code's own compactions, at 965k, lose the most.

sparkjoy's question also states what a compaction saves at the context's size,
but in the evals its verdict follows its answer about the detail whatever size
it states ([Size](evals/README.md#size)), so it acts as this classifier
does. It leaves work that needs its history to Claude Code's own compaction,
which in the [replay](docs/cost-model.md#a-replay-of-my-sessions) saves about as much as the 900k
threshold there.

### What the model needs measured

| what the model takes as input                         | in the measured sessions                                                                                                                                                                                |
| ----------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| how widely β varies across work                       | Not measured. Continuing the same work once from a compaction and once from the whole context, and comparing each pair, would measure it.                                                               |
| the share of turn ends in the middle of a task, and u | My sessions' compactions lost 2.3% of their context on average, but nothing separates turn ends in the middle of a task from those that finish a piece of work. The same pairs would measure u at each. |
| how often the classifier is right                     | Not measured. Grading sparkjoy's verdicts by what happened next, such as whether the turns after a compaction re-read files it dropped, would measure it.                                               |

## The share at a turn end

Compacting at a turn end pays when the share of the context that the work
ahead needs is under s\*(x), which for my sessions is 11% at 230k, 23% at 300k,
39% at 600k and 44% at 800k, where the compaction loses nothing beyond what the
work reads back. A compaction that also loses u, the share of the context that
is unfinished state its summary can't carry, pays when s + λ u < s\*(x), with λ
from 1.3 at 230k to 1.7 at 800k. The threshold 0.25 (1 − 212k / x), which a
proposed wording of sparkjoy's question states, is 9 to 26 points lower. It
would be right only if u were 7% at 230k to 15% at 800k, and my sessions'
compactions lost 2.3% of their context, with a 90% interval up to 7%. So by
these prices the
question should state s\*(x). A lower threshold needs a measured cost for the
detail a compaction loses ([What the model needs
measured](docs/cost-model.md#what-the-model-needs-measured)).

The share `evals/share.py` asks Claude for counts everything the work ahead
might draw on, the instruction files and recent files Claude Code reloads
after a compaction included, where the model charges only what the work reads
back beyond those reloads. That is deliberate: what Claude Code reloads won't
be exactly what the work needs, so the share stands in for the cost of
reloading things like it.

If the session keeps its context, each of the n requests until its next reset,
its next compaction or its end reads x. If it compacts, it pays F(x), and each
request then reads K and the s x read back, which is written to the cache once.
The work also redoes the u x tokens the compaction lost, at ρ each. So
compacting pays when

$`\displaystyle x + F_0 + n\,h\,K + s\,x\,(n\,h + w - 1) + \rho\,u\,x < n\,h\,x`$

that is, when s + λ u < s\*(x), with

$`\displaystyle s^*(x) = \frac{n\,h\,(x - K) - x - F_0}{x\,(n\,h + w - 1)}, \qquad \lambda = \frac{\rho}{n\,h + w - 1}`$

λ is what redoing a lost token costs, ρ, over what a token read back costs
across the n requests, n h + w − 1. Both sides are linear in n, so the
threshold takes n's mean at x. With one n, s\*(x) is A (1 − FLOOR / x):

$`\displaystyle A = \frac{n\,h - 1}{n\,h + w - 1}, \qquad \mathrm{FLOOR} = \frac{n\,h\,K + F_0}{n\,h - 1}`$

At my turn ends' mean n, 72, A is 0.66, FLOOR 201k and λ 1.5. u counts only
what a compaction loses beyond the reading back that s x prices. When
`model/calibrate.py` measures u, it counts a lookup as repeated only if the
same lookup came since the last compaction, so reading back what a compaction
dropped is never in u.

For my sessions, n is the mean over 13,270 turn ends from 200k in 767 of them,
17 September to 15 November: 83 at 200–300k, 68 at 300–450k, 60 at 450–650k
and 57 at 650–965k. Resampling sessions gives the threshold a 90% interval of 14–17% at
250k, widening to 31–47% at 700k. The table takes n between the bands' means,
and ρ as 175 cached reads, a request just after a compaction, \$0.057, over the
1,627 tokens it adds:

| context | n   | s\*(x) | λ    | s\*(x) − λ u, at the measured 2.3% | 0.25 (1 − 212k / x) | the u it implies |
| ------- | --- | ------ | ---- | ---------------------------------- | ------------------- | ---------------- |
| 230k    | 83  | 11%    | 1.33 | 8%                                 | 2%                  | 7.1%, \$0.57     |
| 300k    | 77  | 23%    | 1.41 | 20%                                | 7%                  | 11.2%, \$1.18    |
| 400k    | 66  | 31%    | 1.56 | 28%                                | 12%                 | 12.4%, \$1.73    |
| 600k    | 59  | 39%    | 1.68 | 36%                                | 16%                 | 13.8%, \$2.90    |
| 800k    | 57  | 44%    | 1.71 | 41%                                | 18%                 | 15.3%, \$4.28    |

Each dollar figure in the last column is what redoing that share of the context
costs.

Two terms bias s\*(x). K holds E, the 11k the first requests after a compaction
read again, which s also counts, so taking E out of K would raise s\*(x) by
E / x, 4 points at 300k and 2 at 600k. And n counts the resets these sessions
had, so a policy that compacts more often makes n, and the threshold, smaller.

## A replay of my sessions

The replay runs my sessions again under each compaction policy. It keeps every
logged request and moves only the compactions.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-threshold-dark/6182f392ced6.svg">
  <img alt="Most efficient threshold against β from 0 to 1, with 90% bands. The steady-state model's, compacting after any request (grey), rises from 259k at β = 0 to 380k at 0.5, crosses 400k at 0.54 and reaches 965k, where Claude Code compacts, from 0.81. The replay's most efficient turn-end threshold (black) stays lower: 210k at β = 0, 220k from 0.1 to 0.3, 270k to 280k from 0.35 to 0.5, 330k at 0.6 and 860k at 0.85 and 0.9, then 890k. A vertical line marks the base case, β = 0.5, and a horizontal one 250k, sparkjoy's default floor." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-threshold-light/856850d731f8.svg">
</picture>

The table below takes the base case and compacts no idle sessions. Its savings
are against Claude Code's default without its idle compaction.

| model                                          | most efficient threshold | saves |
| ---------------------------------------------- | ------------------------ | ----- |
| Cost and context, compacting after any request | 380k                     | 13.8% |
| the replay, compacting only at turn ends       | 280k                     | 11.6% |

The replay's threshold is lower, since during a long turn the context can grow
far past the threshold before the turn ends and the session can compact. It
saves less, since real sessions often end before their context fills the window.
Both assume a compaction loses no detail the work needs, and the replay compacts
at every turn end past the threshold with no question asked; sparkjoy instead
asks at each of them, and its answer decides where to compact.

### Floors

| policy, at the base case                                                         | saved without Claude Code's idle compaction | with it |
| -------------------------------------------------------------------------------- | ------------------------------------------- | ------- |
| turn ends from 250k and idle sessions from 175k, sparkjoy's default floors       | 11.4%                                       | 2.7%    |
| turn ends from 250k and idle sessions from 150k, the floors fitted by cost alone | 11.4%                                       | 2.7%    |
| turn ends from 350k and idle sessions from 150k, the most efficient pair         | 12.5%                                       | 3.9%    |

Compacting idle sessions gets much of the saving of a lower turn-end threshold:
with idle sessions from 150k, every turn-end floor from 300k to 550k comes
within a point of the most efficient pair. Each saving counts the cost of a
question at every turn end and idle session past the floors.

A floor is where sparkjoy starts asking, and its question decides at which turn
ends above the floor to compact. So sparkjoy puts its floors at the most
efficient thresholds that cost alone gives, since a β above 0 only raises them.
Its default floors, 250k and 175k, come from fitting cost alone to earlier
sessions of mine, and in these sessions they save as much as the pair fitted to
these sessions by cost alone, 250k and 150k.

On the five-minute cache, where the cache lapses after half of turn ends,
compacting at turn ends from 250k saves 18.7%, and also asking after 4 minutes
idle from 175k saves 20.2%.

## Parameter values

<details>
<summary>My sessions' value for each parameter, and its source</summary>

| parameter                                     | value                        | source                                                                                                                                                                                                                                                                                                                                                                                                                           |
| --------------------------------------------- | ---------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| K, context after a compaction                 | 139k                         | measured[^sessions], 90% interval 135–142k: the first request after a compaction holds 128k, and the next few requests read 11k of files again                                                                                                                                                                                                                                                                                   |
| g, growth of the context per request          | 1,627                        | measured, 1,585–1,667: the mean over the sessions' requests except the first few after a compaction, since K counts the files those read again                                                                                                                                                                                                                                                                                   |
| P, system prompt and tools                    | 33.5k                        | measured, 33.3–33.5k                                                                                                                                                                                                                                                                                                                                                                                                             |
| h, cost per request of a token in the context | 1.11                         | measured, 1.09–1.12: a read, blended with a cache write at the share of requests that found the cache lapsed, counting a lapse at the first request after a compaction as none. Most of those lapses came within the hour the cache lives, so the cache was invalidated rather than expired                                                                                                                                      |
| N, output of the compaction request           | 6.4k                         | measured, 6.3–6.6k from resampling sessions: the summary is a median 11.9k characters, at 0.54 output tokens a character, since the request first writes an analysis that Claude Code drops and its text runs about 2.5 characters a token. 13 compaction requests rebuilt at the evals' turn ends measured that ratio, with a 90% interval of 0.49–0.59 that puts N at 5.8–7.0k; none of them used thinking                     |
| w, price of a token's cache write             | 40 cached reads              | list price, for the one-hour cache; a write to the five-minute cache costs 25                                                                                                                                                                                                                                                                                                                                                    |
| o, price of an output token                   | 100 cached reads             | list price                                                                                                                                                                                                                                                                                                                                                                                                                       |
| β, growth of effectiveness with the context   | 0.5                          | assumed, since no session measures it: a request at 250k gets half as much done as one at 1M                                                                                                                                                                                                                                                                                                                                     |
| u, share of the context a compaction loses    | 2.3%                         | measured, very noisily, over two months of my sessions to 15 November, since it needs many: after the user's and Claude Code's compactions, nearly always at a turn end or in an idle session, they had about 6 more wasted requests than usual, such as failed tool calls, repeated lookups and corrections. Those cost as much as redoing 2.3% of the 420k a compaction compacted on average, with a 90% interval of −1% to 7% |
| n, requests from a turn end to the next reset | 83 at 200–300k, 57 from 650k | measured over the same two months as u: the mean over the turn ends from 200k, but those a compaction ended at once; The share at a turn end gives each band                                                                                                                                                                                                                                                                     |
| c₀, fixed cost of a request                   | 131k cached reads, \$0.026   | derived                                                                                                                                                                                                                                                                                                                                                                                                                          |
| F₀, fixed cost of a compaction                | 4.75M cached reads, \$0.95   | derived                                                                                                                                                                                                                                                                                                                                                                                                                          |
| ρ, cost of redoing a token                    | 175 cached reads             | derived                                                                                                                                                                                                                                                                                                                                                                                                                          |

</details>

## Prices by model

<details>
<summary>Each model's prices, its fixed cost of a compaction, and its most efficient threshold</summary>

| model                 | a cached read, per 1M tokens | a cache write, in cached reads | an output token, in cached reads | a compaction's fixed cost | most efficient threshold, X\*(0.5) |
| --------------------- | ---------------------------- | ------------------------------ | -------------------------------- | ------------------------- | ---------------------------------- |
| Opus 5.5              | \$0.20                       | 40                             | 100                              | \$0.95                    | 380k                               |
| Sonnet 5.5            | \$0.10                       | 40                             | 100                              | \$0.47                    | 380k                               |
| Fable 5.2             | \$0.20                       | 80                             | 200                              | \$1.92                    | 533k                               |
| Haiku 5.5, above 100k | \$0.05                       | 20                             | 50                               | \$0.12                    | 292k                               |

Prices for the one-hour cache. Every other section's figures are for Opus 5.5.

</details>

## Fitting it to your sessions

`/sparkjoy report` fits the model to your sessions of the last 14 days, and its
Thresholds section gives the pair of floors that minimizes their cost. From then
on, sparkjoy asks once the context reaches those floors, unless you set floors
of your own, and its question's sums use the parameters the report measured
in place of mine. The fit needs some compactions in those sessions, to measure K
and N.

## Questions about the model

<details>
<summary>Has anyone modelled this before?</summary>

The closest cost model, [Cheng's](https://doi.org/10.5281/zenodo.21236704) from
July 2026, treats when to restart a prompt-cached session as an economic order
quantity and as ski rental, and prices the rebuild at the cache-write rate. It
and the closest cost rule,
[Nadir's](https://getnadir.com/blog/mask-dont-summarize-agent-context-cache-cost/),
assume a request gets as much done at any context. The closest studies, from
August to October 2026, sweep the threshold on benchmarks ([Satish et
al.](https://arxiv.org/abs/2609.32961), [Nguyen et
al.](https://arxiv.org/abs/2609.26779)) or measure what a compaction drops
([Salle et al.](https://arxiv.org/abs/2610.31778),
[Liu](https://arxiv.org/abs/2608.16370)). Salle et al. also find accuracy
similar across thresholds from 160k to 380k. None lets a request's effectiveness
depend on its context or limits compaction to turn ends.

</details>

<details>
<summary>Why a power law?</summary>

It has one parameter with a plain meaning: each doubling of the context makes a
request $`2^\beta`$ times as effective, wherever it starts. J depends on η only
from about 150k to 965k, a range of under three doublings. Over that range a
saturating form, levelling off once the context holds what the work needs, could
serve as well. The two differ on one question: does doubling an agent's context
from 400k to 800k improve its next steps about as much as doubling it from 100k
to 200k? Under the power law, both doublings improve them by the same factor.
Under a saturating form, the later doubling improves them less. A logarithm, η =
ln(x / 45k), gives a request at 150k the same effectiveness, relative to one at
1M, as β = 0.5 does, and puts the most efficient threshold at 404k, saving 16.1%
against Claude Code's default, where the power law puts it at 380k, saving
13.8%.

</details>

<details>
<summary>What would put the most efficient threshold near 700k?</summary>

A request at 700k costs about \$0.18, against about \$0.06 at 150k, so a
compaction there pays for its \$1.09 within 9 requests, fewer than a median
turn's 11. The most efficient threshold reaches 700k only if the requests after
a compaction get much less done, and even then compacting at 700k barely beats
Claude Code's default:

| what puts the most efficient threshold at 700k                         | effectiveness right after a compaction, against 1M | effectiveness per dollar against Claude Code's default |
| ---------------------------------------------------------------------- | -------------------------------------------------- | ------------------------------------------------------ |
| β = 0.75, with no detail lost                                          | 23%                                                | +0.8%                                                  |
| β = 0.5, and each compaction loses 55% of its context, \$13.54 at 700k | 37%                                                | +1.8%                                                  |

</details>

[^sessions]:
    My 163 sessions of 18 to 22 November 2026, all on the one-hour cache.
    Every figure here comes from them except u's and the requests from a turn
    end to the next reset, and the measured parameters have 90% intervals from
    resampling sessions.
    [`model/docs.py`](model/docs.py) writes them all to
    [`docs/figures.json`](docs/figures.json), and `model/calibrate.py` adds
    u's. Every cost is at Opus 5.5's
    list prices for the one-hour cache, unless a figure names the five-minute
    cache. The formulas count costs in cached reads, the price of reading one
    token from the prompt cache, \$0.20 per million tokens on Opus 5.5
    ([Prices by model](docs/cost-model.md#prices-by-model) gives other models'). Replayed as
    sparkjoy ran, the sessions cost within 3% of what their transcripts log.
    On a subscription, the same tokens count against usage limits rather than
    a bill.

[^idle]:
    Claude Code's idle compaction compacts a conversation of 200k tokens or more
    just before its one-hour prompt cache expires. It runs only in an
    interactive session in a terminal, in VS Code's chat panel or in the
    desktop app's Code tab, and only while
    [`idleCompaction`](https://code.claude.com/docs/en/settings-reference#idlecompaction)
    is on, as it is by default. It doesn't run in a session started with
    `claude --bg` or from agent view (`claude agents`)
    ([#103866](https://github.com/anthropics/claude-code/issues/103866)). 144 of
    my 163 sessions ran in agent view.

[^parts]:
    Every part except the read of the context is measured from the 67,388
    requests of my sessions. The cache write after a compaction is split by
    the characters each source put into the first request after each of the
    478 compactions and into the requests after it, at characters per token
    fitted to their logged usage (`model/context.py`).

</details>
<!-- End of the generated copy. -->
