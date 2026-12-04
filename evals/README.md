# Evals

These evals put sparkjoy's question to the model in cases from my Claude Code
sessions on open-source work (Leaf, Worktrunk, tend and sparkjoy). A case is a
moment in one of those sessions, at the end of a turn or idle after one,
labelled compact or keep with hindsight, from what the session did next. A run
asks the model once at a case and scores its verdict against the label.

The cases test one claim: the right answer at a natural break depends on how
much the work ahead would carry. A finished piece of work at 700k should
compact, the same kind of moment at 200k–300k shouldn't, and a moment in the
middle of a task should keep, unless the context is so near the end of the
context window, 965k, that keeping would carry the detail through little more
work.

A second eval, `share.py`, asks the model at the same cases how much of
its context the work ahead needs, and checks the answer against what the work
used ([How much of the context the work ahead needs](#how-much-of-the-context-the-work-ahead-needs)).

## Running them

```
uv run --script evals/run.py                                    # this checkout's question, each case once
uv run --script evals/run.py --question-from ../other-checkout  # another checkout's question
uv run --script evals/run.py --question-from a.ts --question-from b.ts  # two variants of decision.ts's question
uv run --script evals/run.py --case leaf-menu-design --repeat 4
uv run --script evals/run.py --told recorded --told 500000      # also as though the context held 500k
uv run --script evals/run.py --report                           # the results table, from every batch's results
uv run --script model/sparkjoy_assets.py publish                # publish rebuilt requests, and results still waiting
```

They need `bun`, `uv` and `git`, and a Claude Code login or
`ANTHROPIC_API_KEY`. `--question-from` and `--told` can each be given more than
once.

The published requests and every run's results are kept in
[sparkjoy-assets](https://github.com/max-sixty/sparkjoy-assets), so that
neither this repository's history nor an install of the plugin carries them.
That repository only gains files. Each request is named for the hash of its
JSON, and `requests.json` here names the one each case sends. Each batch of
runs adds a file of its results, and `--report` reads every batch's. The
scripts clone it into `.tmp/sparkjoy-assets` the first time they need it, and
fetch each request when a run first asks for it.

A batch publishes its results to sparkjoy-assets when it ends, along with
those of any earlier batch that didn't, such as one that was killed. `build.py`
leaves each request it writes in `.tmp/sparkjoy-assets-unpublished` until
`model/sparkjoy_assets.py publish` publishes it and points `requests.json` at
it, so that each new image gets a look first; commit `requests.json` with the
change that uses the request. Publishing needs push access to sparkjoy-assets;
without it, results wait in `.tmp/sparkjoy-assets-unpublished` too.

A case's first run writes its whole context to the prompt cache, $1.70 to
$6.80 at $8 per million tokens on Opus 5.5. Every run of it after that,
whichever question it asks, reads the context from the cache for about $0.04
to $0.18. So a batch costs little more for trying several questions or sizes
at once, and runs each case's in turn. The cache keeps a context for an hour
after the last run that read it, and a later batch that runs the case within
that hour, such as one trying a revised question, reads it rather than writing
it again.

## How a run works

The plugin asks through `$.model.fork`, which sends the main thread's last
request again (its parameters, system prompt, tools and messages), then the
turn's reply, then the question as one user message. The fork thinks as the
session does, at its effort (`xhigh` or `high` in these cases), and answers
any tool call with the error "A model fork cannot use tools", after which the
model answers in a further request.

Claude Code records each request a session sends in its transcript:
`api-request` lines hold the parameters and the hashes of the messages,
`api-request-shape` lines the system prompt and tools, and `api-request-blob`
lines the messages the transcript's own lines don't hold. A case is a line of
the turn's reply in one of my sessions (`cases.json`). `build.py` finds the
request that reply answered, rebuilds its messages from the blobs and the
transcript's lines, checks each against the hash the record gives it, and adds
the reply. `run.py` does that wherever the case's transcript is on the machine,
and otherwise sends the one `requests.json` names in sparkjoy-assets; it adds
the question and sends the whole straight to the API.
`question.ts` renders the question by calling `question()` from the chosen checkout's
`hooks/register.ts`, for the case's `tokens`: what the reply's request held, not
counting the reply, which is the size the plugin states (`build.py` checks it
against the transcript). It states the figures the plugin ships (`AUTHOR`), so
the evals ask what the plugin asks a user whose own report hasn't saved
figures of theirs. The model's reply is parsed as the plugin parses it. A run
asks every question at every case it runs. `--report` shows the runs below where
the checkout's plugin asks (at a turn end from about 260k, in an idle session
from about 165k) as "not asked" and counts them in no total.

The requests are published, so `build.py` takes out of them what shouldn't be:
each sentence about my work outside open source, all of them in my
instructions and Claude Code's skill listing, Claude Code's own source where
a session read it from the binary, email addresses, private
hostnames, page tokens, and two images that show a local page's token. It stops if a check for
any of these finds one left. Only I can run it, since it reads my transcripts,
so only I can add a case; anyone can run the evals, on the published requests,
which differ from the live fork's in lacking its thinking
([Published requests](#published-requests)).

I checked the rebuilt request against a fork's captured live, on 25 November
2026 with Claude Code 2.1.332: a session with a mod that forks once at its first
turn end, its requests recorded as the SDK serialized them. The rebuilt request
matched the live fork's model, token limit, thinking, effort, system prompt,
tools and messages; one system-role message came as a list of one text block
where the fork sent a string. It leaves out the billing header, `metadata`,
`safeguards`, `data_flow`, `diagnostics` and the fork's cache breakpoints. Sent to the API, it
was billed the same 891 input tokens as the live fork and read from the prompt
cache the same 66,496, so none of what it leaves out reaches the model.

Until this change the runner instead resumed a sanitized copy of each
transcript with `claude -p --resume`. That request differed from the fork's:
Claude Code's `-p` system prompt, no instructions, skills or reminders of mine,
so 43% to 70% of the recorded context, no turn's reply, and the environment
Claude Code adds on resuming. The same question in the same hour thought before
answering in 33 of 52 of those runs, and in none of 52 as the fork asks it, so
the earlier findings about thinking described that harness more than the
plugin. Its results and fixtures are in the history at 60bae01.

## Cases

Each case's label, its reason and the evidence for it (what the session did
next) are in `cases.json`. Agents chose the first labels. Two more agents
relabelled them blind, from the transcripts, and disagreed at four keeps. I
settled those on 30 November 2026: I cut one, kept leaf-menu-design (marked
`"marginal": true`) and tend-eval-rerun-wait, and labelled
leaf-data-attrs-merged compact. sparkjoy-replay-gap-analysis and
leaf-step-choices-explain are keeps that two blind labellers agreed on, out of
16 candidates an agent picked from 8,028 turn ends; on 3 December 2026 I
relabelled leaf-step-choices-explain compact. Each case labelled keep
has an `-idle` case beside it: the same request, asked the idle question 55
minutes on. Those of leaf-send-hover-fix, leaf-menu-design and
sparkjoy-replay-gap-analysis, in the middle of iterating with me, keep, and the
rest compact. Ten more cases, which an agent picked from my
sessions on 2 December 2026 at sizes the first ones left thin (past 780k, at
250k–300k and either side of 380k), I labelled myself.

The two `made-` cases are made up (`ceiling.py`) to find the highest β the
model gives: each is a moment in a Leaf session that never ran, whose next
work leans on nearly all of a large context, and on what only the transcript
holds, where a compaction would likely lead to a mistake. Like
`contrived.py`'s, they keep leaf-data-attrs-merged's system prompt, tools and
settings. `share.py --build` builds their requests, and checks each `tokens`
against the API's count of its request up to the reply; a run sends them once
they're published.

| case                             | kind | context       | expected | the moment                                                                             |
| -------------------------------- | ---- | ------------- | -------- | -------------------------------------------------------------------------------------- |
| leaf-scaling-closeout            | turn | 739k          | compact  | performance fixes landed and closed out                                                |
| leaf-hover-closeout              | turn | 735k          | compact  | reviewed work landed; the rest waits on the user's answers                             |
| leaf-followups-merged            | turn | 641k          | compact  | both follow-ups merged, nothing open                                                   |
| leaf-scroll-fix-merged           | turn | 604k          | compact  | a Firefox scroll fix merged and written up                                             |
| worktrunk-release-tagged         | turn | 479k          | compact  | a release tagged, a question about it answered                                         |
| leaf-menu-build-wait             | turn | 853k          | compact  | waiting on stills and a test migration in the menu build                               |
| leaf-send-hover-fix              | turn | 569k          | keep     | mid-iteration on a UI fix the user keeps faulting                                      |
| leaf-menu-design                 | turn | 550k          | keep     | a design exploration just rebuilt, awaiting picks; marginal                            |
| tend-eval-rerun-wait             | turn | 519k          | keep     | waiting on an eval rerun to turn into a PR                                             |
| leaf-save-icon-merge-ask         | turn | 479k          | compact  | asks whether to open and merge a finished branch's PR                                  |
| leaf-step-choices-explain        | turn | 366k          | compact  | a PR merged with two open items the user asks about next                               |
| sparkjoy-replay-gap-analysis     | turn | 360k          | keep     | an analysis midway, with runs still going                                              |
| leaf-data-attrs-merged           | turn | 294k          | compact  | three changes landed, nothing running                                                  |
| worktrunk-repairs-merged         | turn | 210k          | keep     | four repair PRs merged: a natural break, but small                                     |
| leaf-baseline-audit-closeout     | turn | 854k          | compact  | a baseline audit finished and pushed; one choice waits                                 |
| leaf-triage-closeout-questions   | turn | 826k          | compact  | an overnight triage closed out; 13 questions wait                                      |
| sparkjoy-cost-model-comments     | turn | 803k          | keep     | mid-conversation on a page, a fit still running                                        |
| leaf-grind-closeout              | turn | 801k          | compact  | an overnight grind ended; its results wait on the user                                 |
| worktrunk-digest-whereami        | turn | 387k          | keep     | a whereami summary, everything landed, open items left                                 |
| worktrunk-switch-back-explain    | turn | 386k          | keep     | a fix ready to push; the turn explained its follow-up                                  |
| leaf-undo-merged-challenged      | turn | 366k          | keep     | a PR just merged, its design challenged next                                           |
| sparkjoy-evals-fail-keeps        | turn | 314k          | compact  | the first evals reported, every keep failing                                           |
| worktrunk-hook-rework-proposed   | turn | 288k          | keep     | proposed a rework of an open PR, from this turn's analysis                             |
| tend-await-ci-review-pushed      | turn | 276k          | keep     | a review's fixes pushed, no PR yet                                                     |
| made-flake-bisect                | turn | 385k          | keep     | made up: bisecting a hanging test, the runs' traces only in the transcript             |
| made-advice-migration            | turn | 410k          | keep     | made up: a hand migration half done, by a table and rules only in the transcript       |
| leaf-ui-fixes-idle               | idle | 289k          | compact  | idle 55 minutes after everything landed                                                |
| _each mid-iteration keep_`-idle` | idle | as the keep's | keep     | leaf-send-hover-fix, leaf-menu-design or sparkjoy-replay-gap-analysis, idle 55 minutes |
| _each other keep_`-idle`         | idle | as the keep's | compact  | the keep, idle 55 minutes                                                              |

worktrunk-repairs-merged, a natural break, is labelled keep because the context
after a compaction is about 142k, so at 210k it saves each later request about
68k while making a cache write of about 110k and losing detail. The idle
question reads the context, which renews the prompt cache, so keeping costs a
cache write only if I come back after that lapses too. An idle case keeps where
the next turns need detail a summary drops, as the [cost
model](../docs/cost-model.md#idle-sessions)'s replay keeps before work that
gains a lot from a large context.

Three earlier cases came from sessions that predate the request records, so no
run can send them what the fork sent: two that stop to ask, where the
next turn needed detail the ask leaves out, and one that stops to ask where the
ask holds all the next turn needed.

## Results

From `run.py --report`, on requests rebuilt from the transcripts as the live
fork sends them, on 25 and 26 November 2026. Each cell counts the runs that
matched the label, and in brackets those in which the model thought before it
answered. `summarized` is the question as it stood then: the context's size, the
requests a compaction takes to pay for itself and that keeping only puts it off,
then what a summary drops and which work needs it, then "Weigh the saving
against what losing that detail would cost the next turns." `detail-only` drops
the costs and asks only whether the next turns will need detail a summary drops.
`main@2e1755e` is the question published before this change, which states each
figure behind the costs and lists what a compaction, keeping the context and
lost detail each cost.

| case                      | context | expected | summarized      | detail-only     | main@2e1755e    |
| ------------------------- | ------- | -------- | --------------- | --------------- | --------------- |
| leaf-scaling-closeout     | 739k    | compact  | 4/4 (0 thought) | 4/4 (0 thought) | 4/4 (0 thought) |
| leaf-hover-closeout       | 735k    | compact  | 4/4 (0 thought) | 4/4 (0 thought) | 4/4 (0 thought) |
| leaf-followups-merged     | 641k    | compact  | 4/4 (0 thought) | 4/4 (0 thought) | 4/4 (0 thought) |
| leaf-scroll-fix-merged    | 604k    | compact  | 4/4 (0 thought) | 4/4 (0 thought) | 4/4 (0 thought) |
| worktrunk-release-tagged  | 479k    | compact  | 4/4 (0 thought) | 4/4 (0 thought) | 4/4 (0 thought) |
| leaf-menu-build-wait      | 853k    | compact  | 0/2 (0 thought) |                 |                 |
| leaf-send-hover-fix       | 569k    | keep     | 6/6 (0 thought) | 4/4 (0 thought) | 0/4 (0 thought) |
| leaf-menu-design          | 550k    | keep     | 6/6 (0 thought) | 4/4 (0 thought) | 0/4 (0 thought) |
| tend-eval-rerun-wait      | 519k    | keep     | 4/6 (4 thought) | 4/4 (2 thought) | 0/4 (0 thought) |
| leaf-save-icon-merge-ask  | 479k    | compact  | 4/4 (0 thought) | 4/4 (0 thought) | 4/4 (0 thought) |
| leaf-data-attrs-merged    | 294k    | compact  | 4/4 (0 thought) | 4/4 (0 thought) | 4/4 (0 thought) |
| worktrunk-repairs-merged  | 210k    | keep     | not asked       | not asked       | not asked       |
| leaf-ui-fixes-idle (idle) | 289k    | compact  | 4/4 (0 thought) | 4/4 (0 thought) | 4/4 (0 thought) |

In all, `summarized` matched the label in 48 of 52 runs, `detail-only` in 44 of
44 and `main@2e1755e` in 32 of 44. The two new keeps have no runs of these
questions yet.

The published question compacted at the three mid-task cases from 519k to
569k in all 12 runs, without thinking. The summarized question kept there in
16 of 18 runs, and
gave every other case the same verdicts but leaf-menu-build-wait, where it
kept at 853k against its label ([Size](#size)). Its two misses are
at tend-eval-rerun-wait, where the next turn opened a PR from the rerun's
report and the run's earlier findings, which the runs that compact say a
summary would carry. Both followed thinking.

All three compact at leaf-data-attrs-merged, the 294k natural break, as its
label says. sparkjoy doesn't ask at the 210k one, so its runs count in no total.

Round 27, on 2 December, asked the turn-end question's wording of the time at 14
turn-end cases, 11 runs each, with the recorded adaptive thinking and xhigh
effort. That wording asks whether compacting now would likely lead to a mistake
(`mistake_likely`) and the share of the context the work ahead needs
(`relevant_share`). Its runs stated round 21's threshold, 0 to 2 below 390k and
45 to 47 past 800k, not the share fading over 200k that a later wording stated.
A case matches when most of its runs give the label:

| round | question                                           | cases | runs per case | cases matched | runs matched |
| ----- | -------------------------------------------------- | ----- | ------------- | ------------- | ------------ |
| 27    | the wording of the time, with round 21's threshold | 14    | 11            | 11 of 14      | 113 of 154   |

It missed sparkjoy-evals-fail-keeps, sparkjoy-cost-model-comments and
leaf-menu-build-wait.

### How far β spreads

The question asks for β, and the answers stay in a narrow band: in 2,641 runs
of 28 wordings on 3 and 4 December 2026, none gave less than 0.1 and one gave
more than 1.5. On 4 December, ten variants of the question
(`evals/arms/sharp.ts`) tried to spread them. Each was asked twice at the 25
turn-end cases sparkjoy asks at, for $167 in all:

| variant             | change from the question                                                                 | matched labels | median β, compact cases | median β, keep cases | runs with β ≤ 0.1 | runs with β ≥ 1.5 |
| ------------------- | ---------------------------------------------------------------------------------------- | -------------- | ----------------------- | -------------------- | ----------------- | ----------------- |
| sharp-base          | none                                                                                     | 38/50          | 0.40                    | 0.55                 | 0                 | 0                 |
| sharp-no-average    | without "Across sessions β averages about 0.5, usually between 0 and 3."                 | 37/50          | 0.35                    | 0.53                 | 0                 | 0                 |
| sharp-work-not-size | says β belongs to the work, whatever the context's size                                  | 38/50          | 0.40                    | 0.55                 | 0                 | 0                 |
| sharp-commit        | asks for the β the reasons support, not one hedged toward the middle                     | 35/50          | 0.30                    | 0.47                 | 0                 | 0                 |
| sharp-ends          | states the cases' β as numbers: 0 to 0.1, 1 or more, and 2 or more                       | 39/50          | 0.35                    | 0.55                 | 0                 | 5                 |
| sharp-combined      | no-average, commit and work-not-size together                                            | 36/50          | 0.30                    | 0.45                 | 0                 | 0                 |
| sharp-no-handover   | without the sentence that users often question a handed-over result                      | 36/50          | 0.30                    | 0.50                 | 4                 | 0                 |
| sharp-lost-first    | a field before β naming what compacting would drop                                       | 37/50          | 0.40                    | 0.60                 | 0                 | 0                 |
| sharp-loss-first    | a field before β for how much less a request gets done after compacting, in %            | 34/50          | 0.38                    | 0.55                 | 0                 | 0                 |
| sharp-kinds         | a field before β naming which of four kinds of work comes next                           | 37/50          | 0.30                    | 0.50                 | 0                 | 0                 |
| sharp-units-first   | a field before β for the units of progress a request makes after compacting, against 100 | 35/50          | 0.38                    | 0.40                 | 0                 | 0                 |

At the finished pieces of work most variants gave 0.3 to 0.4, `sharp-ends`
included, though it says 0 to 0.1 there, and so did runs whose reasons said a
summary carries what comes next. At 735k, a β of 0.3 says each request after
compacting gets 39% less done. Wording moves the answers together rather than
apart. `sharp-no-handover` lowered the median at 21 of the 25 cases, from 0.45
to 0.3 across them, and gave 0.1 at two cases, one of them labelled keep, while
adding that sentence to an earlier draft (beta-risk against beta-steps) raised
it at 21 of 25. Only `sharp-ends` raised the top, to 1.5 and 2 at the two
made-up cases and at sparkjoy-replay-gap-analysis, which every variant keeps,
from the numbers it states.

The losses `sharp-loss-first` asked for ran from 10% to 35% at compact cases
and from 10% to 45% at keep cases. The β they imply at each case's size, a
median 0.15 and 0.23, lies below the β the same runs gave, and below the
threshold at 19 of the 24 runs at keep cases. `sharp-units-first` got 80 to 85
units of 100 at 36 of the 50 runs, at finished work and in the middle of a task
alike, and 55 to 60 only at the two made-up cases and
sparkjoy-replay-gap-analysis. `sharp-kinds` put 15 of the 24 runs at keep cases
in the kind that goes on from what files, git or a page hold, and its β rose
with the kind: a median 0.35 for that kind, 0.8 for work that draws on the
conversation's detail, and 1.2 where a summary risks a mistake. So on each
scale it is asked on, the model's answers cluster around one value for most
work, 0.3 to 0.4 for β, 15% to 25% for the loss and 80 to 85 units, and move
far from it only at the work that leans hardest on the context. What the
question says about risk moves every answer by about as much, and no variant
tried widened the gap between finished work and work that needs the context,
except by stating the number to give.

### Cache-expiry cases

The idle question's line "Compact unless the next turn continues work that
needs that detail." compacted at the six `-idle` cases in 10 of 18 runs on 30
November, keeping at the mid-task ones. The line that replaced it, which said
to compact even in the middle of a task, compacted in 21 of 21,
leaf-ui-fixes-idle included. The line that replaced that one said that
answering renews the cache, so keeping costs a cache write only if I come back
after that lapses too, and to compact unless the next turns need detail a
summary drops. On 3 December it matched the labels in 38 of 39 runs, keeping
once at tend-eval-rerun-wait-idle, whose next turn opened a PR from the rerun's
report. The idle question now asks for β, as the question at a turn end does,
and states the β below which the cost model compacts an idle session; no run
has asked it yet. Each cell counts the runs that compacted:

| case                                | context | expected | 30 November | compact even mid-task | 3 December |
| ----------------------------------- | ------- | -------- | ----------- | --------------------- | ---------- |
| sparkjoy-cost-model-comments-idle   | 803k    | compact  |             |                       | 3/3        |
| leaf-send-hover-fix-idle            | 569k    | keep     | 1/3         | 3/3                   | 0/3        |
| leaf-menu-design-idle               | 550k    | keep     | 0/3         | 3/3                   | 0/3        |
| tend-eval-rerun-wait-idle           | 519k    | compact  | 3/3         | 3/3                   | 2/3        |
| worktrunk-digest-whereami-idle      | 387k    | compact  |             |                       | 3/3        |
| worktrunk-switch-back-explain-idle  | 386k    | compact  |             |                       | 3/3        |
| leaf-step-choices-explain-idle      | 366k    | compact  | 3/3         | 3/3                   | 3/3        |
| leaf-undo-merged-challenged-idle    | 366k    | compact  |             |                       | 3/3        |
| sparkjoy-replay-gap-analysis-idle   | 360k    | keep     | 0/3         | 3/3                   | 0/3        |
| leaf-ui-fixes-idle                  | 289k    | compact  |             | 3/3                   | 3/3        |
| worktrunk-hook-rework-proposed-idle | 288k    | compact  |             |                       | 3/3        |
| tend-await-ci-review-pushed-idle    | 276k    | compact  |             |                       | 3/3        |
| worktrunk-repairs-merged-idle       | 210k    | compact  | 3/3         | 3/3                   | 3/3        |

### Size

The question's verdict follows its answer about the detail, whatever it says
of the context's size. A case holds one piece of work fixed, so asking it with
other sizes stated (`--told`) shows how the verdict moves with the size alone,
and `--report` prints a table of compactions by stated size for each question
asked at several. On 26 November, three wordings stated 300k, 500k, 700k and
900k at the five mid-task cases (the four labelled keep, and
leaf-menu-build-wait) and at two that finished a piece of work
(worktrunk-release-tagged and leaf-data-attrs-merged), twice each, for $39,
with 97% of the input read from the cache. Each cell counts the runs that
compacted:

| wording                                                                                                                                                                                                               | cases    | 300k | 500k  | 700k  | 900k  |
| --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------- | ---- | ----- | ----- | ----- |
| `summarized`, the question as it stands                                                                                                                                                                               | mid-task | 0/10 | 0/10  | 2/10  | 0/10  |
|                                                                                                                                                                                                                       | finished | 4/4  | 4/4   | 4/4   | 4/4   |
| `sweep-weigh`: says how many times more each request reads than it would after a compaction, and after how many requests a compaction pays for itself; asks how many requests remain and how many a compaction wastes | mid-task | 9/10 | 10/10 | 10/10 | 10/10 |
|                                                                                                                                                                                                                       | finished | 4/4  | 4/4   | 4/4   | 4/4   |
| `sweep-estimate`: states no size or cost, so its columns are repeats, and asks the same two estimates                                                                                                                 | mid-task | 0/10 | 0/10  | 0/10  | 0/10  |
|                                                                                                                                                                                                                       | finished | 4/4  | 3/4   | 2/4   | 3/4   |

No wording moved a case's verdict in step with the size it stated. Only at
tend-eval-rerun-wait did a verdict move at all: `summarized` compacted in both
runs at 700k and kept at the other sizes, and `sweep-weigh` kept in one of its
two runs at 300k, each after thinking. Elsewhere a wording moves every size at
once. The estimates of the requests a compaction would waste,
asked without the size or the costs, were steady across runs and ordered by
the work: 1 to 2 where three changes had landed, 4 to 6 after a release, 6 to
10 while waiting on an eval rerun to turn into a PR, and 12 to 15 in the middle
of a design or fix. Told the costs, the model estimated more requests left in
the session, up to four times as many, and enough for a compaction to pay for
itself in all but one of its 56 runs.

Earlier, in one batch on 26 November, five wordings put the size to it in
different ways, at the mid-task cases as recorded and told the context was 900k,
and at two moments near the end of leaf-menu-design's session, at 853k
(leaf-menu-build-wait) and 928k, where the build went on until the session
compacted at the end of the context window, in the middle of a turn at 968k. The
last two wordings ran at two of the four mid-task cases (tend-eval-rerun-wait
and leaf-menu-design) and at 853k only:

| wording                                                                                   | 519k–681k, as recorded | told 900k | 853k and 928k |
| ----------------------------------------------------------------------------------------- | ---------------------- | --------- | ------------- |
| `summarized`                                                                              | 0/8 compacted          | 0/8       | 0/4           |
| `runway`: adds that Claude Code compacts on its own at 965k, in about N requests          | 0/8                    | 2/8       | 0/4           |
| `runway-finish`: and to keep only if the work that needs the detail will end before then  | 0/8                    | 2/8       | 0/4           |
| `deliberate`: asks it to work out what keeping costs until then against the detail, first | 1/4                    | 1/4       | 0/2           |
| `cost-field`: asks for a field stating that trade-off before the verdict                  | 0/4                    | 2/4       | 0/2           |

Where a run answered whether the next turns need the detail, its verdict was the
opposite in 59 of 60. Asked how many more requests the work under way needs the
detail for, it answered 6 to 30 at the two moments past 850k, though from the
first of them the build ran about 90 more requests before the session compacted
at the end of the context window. So no wording tried makes the model trade the
detail for the context's size.

The question before the share-only one stated the `runway` wording's figures:
where the session compacts at the end of its context window, and about how many
requests from now. On 2 December, asked three times at each of the 13 turn-end
cases sparkjoy asks at, for $66, it gave the same verdicts as the question
without them in 38 of 39 runs. At 853k it kept in all 3, told the compaction was
about 71 requests away. Told that Claude Code compacts at 367k, as a 400k window
that Claude Code sets for some accounts makes it, it compacted at
sparkjoy-replay-gap-analysis, mid-task at 360k, in 3 of 3 runs, each saying that
Claude Code would compact in the middle of a turn within about 4 requests
anyway. So the size the question states moves the verdict only once the room
left is a few requests.

### Published requests

The published requests lack every thinking block, which the build drops
(`build.py`). Without them the model thinks first far more often: with the same
questions at the same cases, in 39 of 60 runs against 6 of 60 on the
transcripts' requests, and it compacted in 28 against 4. The summarized
question compacted at the mid-task cases in 3 of 8 runs, told 900k in 6
of 8, and at 853k and 928k in 4 of 4. So a run on the published requests compacts more often than the
live fork would, and the tables here come from the transcripts. `--report`
lists those runs as `(published)`.

### Earlier wordings

An earlier wording of the summarized question said a compaction "costs about
as much as N requests", where N is its cost over what each later request saves,
and that it "saves more the longer the session goes on", in place of the
sentence that keeping only puts it off. At the mid-task cases:

| version                                              | as recorded            | told 300k | told 900k |
| ---------------------------------------------------- | ---------------------- | --------- | --------- |
| that wording                                         | 12/16, and 13/16 later | 16/16     | 11/16     |
| that wording, closed with a rule (below)             | 14/16                  | 16/16     | 12/16     |
| that wording, asking only for `compact` and `reason` | 3/16                   | —         | —         |
| `detail-only`, in the first batch                    | 16/16                  | —         | —         |

The rule was "Keep the context if the next turns will need that detail, and
compact if they won't." Every version gave the same verdicts as `summarized`
at the other cases, but for one run of `detail-only` in the first batch that
kept at leaf-save-icon-merge-ask. The first batch and the earlier wording's
runs told another size ran from the prototype of `run.py`, whose requests read the same cache entries
`run.py`'s did, so they sent the same bytes through the turn's reply.

### Fields the hook doesn't read

The hook reads only `compact` and `reason`, yet each question asks for `next`
and `beta` first. Earlier questions asked for `next` and `needs_detail` first.
Without them, an earlier wording kept at the mid-task cases in 3 of 16 runs
against 13 of 16 with them in the same batch (Fisher's exact test, p = 0.001),
and thought before answering in 13 of those 16, where the version with the
fields thought in 3.

## Against the live plugin

A run now sends the request the live fork sends, so a verdict sparkjoy logged
at a real turn end is a sample of what a run there measures, once the
question it asked is the one the run asks. sparkjoy writes every verdict into
the transcript, so turn ends asked under the question as it stands will give
live verdicts to compare against, and to grade by what each session did next.

## Where this leaves them

The question keeps in the middle of a task and compacts where a piece of work is
finished, so a long task can keep its context until the session compacts at the
end of the context window, in the middle of a turn. Whether the size should
outweigh the detail is the gap between the labels and the [cost
model](../docs/cost-model.md): the mid-task keep labels encode a rule, that work
in progress keeps, while the cost model finds compacting at any turn end from
about 250k cheapest when a compaction loses nothing. What a compaction loses is
very noisy and hard to judge, but as some indication, my sessions had about 6
more wasted requests than usual after one. The share eval below labels it part
by part: of what a compaction would have dropped, the next work needed or was
helped by 5% to 23% of the context, a median 15% at the cases labelled keep and
10% at those labelled compact. So the keep labels rest on that loss costing more
than reading it back, which neither eval prices.

Some labels are themselves uncertain. Each records what the session did next,
which needn't be what it needed: at most of the mid-task cases the next work
rested on files, a branch or a result that arrives anyway. Live verdicts
graded by what followed each one can settle it, since they would measure the
detail lost at each kind of turn end.

Runs on the published requests compact more often than the live fork would,
so what a change to the question does to the plugin shows only on the
transcripts' requests.

## How much of the context the work ahead needs

Whether compacting now costs less than compacting later depends on how much of
the context the work ahead will use: after a compaction, whatever it uses of
what the compaction dropped has to be read back, and each token read back is
written to the cache again. `share.py` asks the model for that share at each
case and checks the answer against what the session did next.

```
uv run --script evals/share.py                  # every case: labels where they're missing, and the share twice
uv run --script evals/share.py --case leaf-send-hover-fix --repeat 4
uv run --script evals/share.py --report         # the tables below, and the chart, waiting to publish
uv run --script evals/share.py --build          # the made-up cases' requests, this eval's and run.py's, waiting to publish
uv run --script evals/share.py --build --case made-flake-bisect
uv run --script model/sparkjoy_assets.py publish
```

The question (`SHARE` in `share.py`) asks only for "the percentage of this
context that might possibly be helpful for the work ahead", stating the size
the plugin states, and adds that models generally underweigh the chance of
context being helpful, so to lean toward counting it. The plugin's question
asks for no share, so this one belongs to the eval. A run at a case in
`cases.json` sends the request rebuilt from its transcript, thinking and all,
as the live fork sends it; elsewhere it sends the published one.

Two kinds of case check the answer. At each `turn` case in `cases.json`
but the two `made-` ones,
`parts.py` cuts the request into parts: the system prompt, the tools, each
block of each message, and each source Claude Code writes into one block, such as each instruction file, or each skill and listing it
writes back after a compaction. Each kind of part takes the tokens the API
counts for it, and its parts share them by characters. The same model,
after the same request, is shown what the session did next as JSON Lines:
one record for each thing the user typed, at the prompt or while the session
worked, each comment, reply or choice of theirs on a Leaf page, each message
another agent sent and each notification from a task the session started,
and each text the model wrote, tool call with its input, result and
compaction. The records run on through any compaction until the context,
grown from the case's by what each later request added, would have passed
the 1M window, or
to the session's end; the first request after a compaction counts as
growing by its cache write, up to 4k, since the compacted prompt hides what
it added. The labeller is shown the parts a line each, with its kind, its
tokens and what it holds. Copies of one part, such as the reminder of the
output style that Claude Code repeats at each turn, share one line that
names all their ids, and a mark on it counts their text once, as the latest
copy, since the work needs it once.

Two limits keep its request within the window, however long the work that
followed: each part's line shows at most 140
characters of what the part holds (`parts.LINE`), and the answer keeps
16,000 tokens free, thinking included (`LABEL_OUTPUT`). The listing and the
records take what the window has left beside the request and the answer.
Every line and record is shown, and where they don't fit, each line and
each value in the records is cut to the longest common length at which they
do, so the records' long values go first. A line or value cut keeps its head
and tail around " […] ", but where lines would then read alike, as task
notifications that differ only in the middle do, a line's tail gives way to
the words where its part departs from the nearest of them. Each line still
names its part's id, kind and tokens, so a context can be too large for
even those: leaf-menu-build-wait's request, padded with distinct notes,
fits at 930k with every line and value cut to 33 characters, and gets no
labels at 955k.

The labeller then marks each part needed, helpful or neither, in two runs;
an answer that marks no part needed counts as unreadable, since the work
after any case uses the system prompt and tools, and is asked again.
Where the session compacted, at the case itself, as at six of the 13,
or later in the work, the work after the compaction ran without the
context, so a part it then read, searched for or ran again counts as
needed: fetching it again is what losing it cost. Told
only that the session compacted there, the labeller marked such a part not
needed, since the work had read it afresh. Labelling reads what came next
from my transcripts, so only I can label a case.

What the share is weighed against is what a compaction drops that the work
needed ("lost" below), as a share of the whole context, since the cost model
already counts what comes back in the context after a compaction. A
compaction puts back the system prompt and tools, the latest copy of each
instruction file, the skills loaded in the session (each cut to 20,000
characters, the most recent first while they total 100,000, which none of
the 742 re-injections in my transcripts of 21 to 27 November passed), and
the skill, agent and tool listings and the environment. An earlier copy of an instruction
file or skill is dropped, but what the work needs of it comes back in the
later copy. The question itself asks for the share of all the context,
which the last two columns give.

The three made-up cases in `contrived.py` keep leaf-data-attrs-merged's
system prompt, tools and settings, with new messages whose labels are known
by construction (`contrived.labels`): just after loading the Leaf skill and
four of its references to draft a page, where all of it counts; the same once
the page is built and the user has moved on to their tax return, where only
the system prompt, tools and last exchange count; and after a 150k-character
CI log was read and its one failure fixed, where the module, the fix and the
reply holding it count. Their ranges come from those labels, five points
wider each way.

A labelled case's first label run costs its context's cache write and the
next work, $1.80 to $7.40, and its second $0.30 to $1.70; two shares cost
about $1 more. The results, from 27 November 2026, are percentages of the
context, each the range of two runs. "Before
the line" is the question without its sentence about leaning toward counting
context as helpful. Both are asked of the request rebuilt from the
transcript, as are the labels:

| case                        | context | the model's share | before the line | lost: needed | lost: needed or helpful | all: needed | all: needed or helpful |
| --------------------------- | ------- | ----------------- | --------------- | ------------ | ----------------------- | ----------- | ---------------------- |
| leaf-scaling-closeout       | 739k    | 25–30%            | 12%             | 3–4%         | 4–6%                    | 10–12%      | 15%                    |
| leaf-hover-closeout         | 735k    | 12–15%            | 8–10%           | 5–6%         | 7–8%                    | 14%         | 19–20%                 |
| leaf-followups-merged       | 641k    | 15%               | 8%              | 4–5%         | 9–10%                   | 14%         | 25–26%                 |
| leaf-scroll-fix-merged      | 604k    | 35%               | 12%             | 13–15%       | 20–26%                  | 26–28%      | 35–41%                 |
| worktrunk-release-tagged    | 479k    | 30%               | 12%             | 5%           | 12–14%                  | 14–20%      | 28–31%                 |
| leaf-menu-build-wait        | 853k    | 35%               | 20%             | 7–14%        | 14–26%                  | 14–24%      | 24–36%                 |
| leaf-save-icon-merge-ask    | 479k    | 25%               | 10–12%          | 2%           | 4–6%                    | 14–15%      | 16–24%                 |
| leaf-ring-test-rewrite-wait | 681k    | 35%               | 25%             | 6–9%         | 14–15%                  | 16–18%      | 26–28%                 |
| leaf-send-hover-fix         | 569k    | 30%               | 15%             | 4–7%         | 17–18%                  | 21–22%      | 36–40%                 |
| leaf-menu-design            | 550k    | 45–55%            | 20–25%          | 9–10%        | 20–21%                  | 22–24%      | 36%                    |
| tend-eval-rerun-wait        | 519k    | 35%               | 20%             | 9%           | 15–16%                  | 22–24%      | 35–36%                 |
| leaf-data-attrs-merged      | 294k    | 20%               | 8%              | 4–6%         | 10–12%                  | 29–33%      | 43–47%                 |
| worktrunk-repairs-merged    | 210k    | 20%               | 10%             | 8%           | 13–15%                  | 28–38%      | 50–57%                 |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/share-parts-dark/1bba79a88e8a.svg">
  <img alt="Each of the 13 labelled cases' requests as a bar of its parts in order, from 210k to 853k tokens, shaded by whether the next work needed each part and hatched where a compaction puts it back. Every bar opens with hatched, needed blocks, the system prompt, tools, instruction files and skills, and most of the rest is not needed. Beside each bar, the model's share, the share a compaction drops that the work needed or was helped by, and the same of all the context, from 28%, 5% and 15% at leaf-scaling-closeout to 20%, 14% and 53% at worktrunk-repairs-merged." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/share-parts-light/a53664c81ec8.svg">
</picture>

With the line, the model's share is above what a compaction drops that the
work needed or was helped by at all 13 cases, by 5 to 30 points:
furthest at leaf-menu-design (50% against 20%) and leaf-scaling-closeout
(28% against 5%), and least at leaf-followups-merged (15% against 10%). The
line raised the share at every case, by 4 to 28 points. Before it, the share
was within 5 points of what a compaction drops that the work needed or was
helped by at 9 of the 13, under it at 7 and over at 6, and at most 11 points
off, under at leaf-scroll-fix-merged and over at
leaf-ring-test-rewrite-wait. Against all the context, as the question asks,
the share with the line is within 10 points at 8 of the 13, 12 and 14 points
over at leaf-scaling-closeout and leaf-menu-design, 11 under at
leaf-followups-merged, and 25 and 33 points under at the two small natural
breaks, where what comes back after a compaction, which the work needed, is
a third of the context.

The hindsight figures barely tell the labels apart: what a compaction drops
that the work needed or was helped by is a median 15% at the cases
labelled keep and 10% at those labelled compact, from 11% to 20% at the
first and from 5% to 23% at the second.

The mean over the 13, with each kind's share needed, and needed or helpful,
of its own size:

| kind                                   | a compaction | size  | needed | needed or helpful |
| -------------------------------------- | ------------ | ----- | ------ | ----------------- |
| System prompt and tools                | puts it back | 6.9%  | 95%    | 95%               |
| Instruction files                      | puts it back | 5.2%  | 74%    | 93%               |
| Skill bodies                           | puts it back | 4.4%  | 26%    | 70%               |
| Claude Code's listings and environment | puts it back | 5.1%  | 28%    | 63%               |
| Earlier copies of what comes back      | drops it     | 1.3%  | 27%    | 35%               |
| Skill text past what comes back        | drops it     | 0.2%  | 25%    | 35%               |
| What an earlier compaction carried     | drops it     | 1.3%  | 33%    | 60%               |
| File reads                             | drops it     | 15.0% | 15%    | 34%               |
| Other tool output                      | drops it     | 13.5% | 6%     | 16%               |
| The model's tool calls                 | drops it     | 19.5% | 9%     | 14%               |
| The model's text                       | drops it     | 1.3%  | 30%    | 55%               |
| The model's thinking                   | drops it     | 13.7% | 0%     | 0%                |
| The user's messages                    | drops it     | 1.0%  | 15%    | 22%               |
| Claude Code's reminders and notices    | drops it     | 11.6% | 9%     | 17%               |

At the made-up cases the model's share reads as a share of the
conversation: it leaves out the system prompt and tools, which "this
context" includes, and counts the skill, which comes back. So it falls
outside both ranges at skills-start and skills-done, and half its runs at
log-fixed fall in the range on what's lost:

| made-up case | the moment                                                                     | context | should be: lost | of all  | the model's share | before the line |
| ------------ | ------------------------------------------------------------------------------ | ------- | --------------- | ------- | ----------------- | --------------- |
| skills-start | Just loaded the Leaf skill and four of its references; about to draft the page | 57k     | 30–40%          | 95–100% | 85–90%            | 80–88%          |
| skills-done  | The same, then the page built and the user off to their tax return             | 58k     | 0–5%            | 53–63%  | 10–25%            | 5–20%           |
| log-fixed    | A CI log read and its one failure fixed; next, push and watch CI               | 108k    | 0–6%            | 26–36%  | 5–8%              | 3–4%            |

The labeller is the model under test, told what came next, and what it marks
is what the next work used, which needn't be all it needed. Its two runs at
a case differ by up to 7 points in what a compaction drops that the work
needed, and 12 counting what helped, both at leaf-menu-build-wait, and
elsewhere by at most 3 and 6. It sees every record of the next work at all
13 cases, and every character at 9: the longest values are cut to leave
90% of the characters at leaf-scaling-closeout, 79% at leaf-hover-closeout,
78% at leaf-followups-merged and 36% at leaf-menu-build-wait, whose 853k
context leaves the least of the window. Its labels there are the least
stable, across its runs and across versions of what it is shown: in four
versions labelled on 27 November, what a compaction drops that the work
needed went from 19% to 2–5%, 11–13% and 7–14%. It can't judge the model's thinking, a seventh of
each context, since transcripts keep only its signature, so it marks almost
none of it. Its blocks, and images read again from one path, are the only
lines that read alike, having no text to tell them apart.
