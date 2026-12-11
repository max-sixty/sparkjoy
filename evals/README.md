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
context window, 967k, that keeping would carry the detail through little more
work.

## Running them

```
uv run --script evals/run.py                                    # this checkout's question, each case once
uv run --script evals/run.py --question-from ../other-checkout  # another checkout's question
uv run --script evals/run.py --question-from a.ts --question-from b.ts  # two variants of decision.ts's question
uv run --script evals/run.py --case leaf-menu-design --repeat 4
uv run --script evals/run.py --told recorded --told 500000      # also as though the context held 500k
uv run --script evals/run.py --report                           # the results table, from every batch's results
uv run --script evals/build.py                                  # rebuild scrubbed JSONL transcripts, waiting to publish
uv run --script model/sparkjoy_assets.py publish                # publish rebuilt transcripts, and results still waiting
```

They need `bun`, `uv` and `git`, and a Claude Code login or
`ANTHROPIC_API_KEY`. `--question-from` and `--told` can each be given more than
once. Only I can run `build.py`, since it reads my raw transcripts and takes out
the terms in a file of mine; everyone runs the evals on the published set.

The published transcripts, frozen made-up requests, and every run's results are
kept in [sparkjoy-assets](https://github.com/max-sixty/sparkjoy-assets), so that
neither this repository's history nor an installation of the plugin carries
them. That repository only gains files. Each real session's scrubbed transcript
is named for the hash of its JSONL (`evals/transcripts.json`), each frozen
made-up case's request for the hash of its JSON (`evals/requests.json`), and
each batch of runs adds a file of its results (`--report` reads every batch's).
The scripts clone it into `.tmp/sparkjoy-assets` the first time they need it,
and fetch each transcript or request when a run first asks for it.

A batch publishes its results to sparkjoy-assets when it ends, along with
those of any earlier batch that didn't, such as one that was killed. `build.py`
leaves each scrubbed transcript it writes in `.tmp/sparkjoy-assets-unpublished`
until `model/sparkjoy_assets.py publish` publishes it and points
`transcripts.json` at it, so that any new image kept in a case's request gets a
look first; commit `transcripts.json` with the change that uses the transcript.
Publishing needs push access to sparkjoy-assets; without it, results wait in
`.tmp/sparkjoy-assets-unpublished` too.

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
lines the messages the transcript's own lines don't hold. A real case in
`cases.json` names a session and the `uuid` of its turn's reply. `build.py`
slices each session through its latest case and scrubs it for publishing.
`run.py` reads each real case's published transcript from `transcripts.json`,
slices it to the case's `uuid`, rebuilds the fork request via
`build.fork_request` (or reads `requests.json` for the two frozen made-up
fixtures), adds the question, and sends the whole straight to the API.
`question.ts` renders the question by calling `question()` from the chosen checkout's
`hooks/decision.ts`, for the case's `tokens`: what the reply's request held, not
counting the reply, which is the size the plugin states (`build.py` checks it
against the transcript). It states the figures the plugin ships (`AUTHOR`), so
the evals ask what the plugin asks a user whose own report hasn't saved
figures of theirs. The model's reply is parsed as the plugin parses it. A run
asks every question at every case it runs. `--report` shows the runs below where
the checkout's plugin asks (at a turn end from about 260k, in an idle session
from about 165k) as "not asked" and counts them in no total.

The transcripts are published, so `build.py` takes out of them what shouldn't
be: each sentence about my work outside open source, all of them in my
instructions and Claude Code's skill listing, Claude Code's own source where
a session read it from the binary, email addresses, private
hostnames, page tokens, Claude Code's copies of tool results, images outside
the cases' rebuilt requests, and two images that show a local page's token. It
stops if a check for any of these finds one left. Only I can run it, since it
reads my transcripts, so only I can add a case; the published transcripts lack
thinking blocks ([Published transcripts](#published-transcripts)).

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
relabelled them blind, from the transcripts, and disagreed at four cases
labelled keep. I settled those on 30 November 2026: I cut one, kept
leaf-menu-design (marked `"marginal": true`) and tend-eval-rerun-wait, and
labelled leaf-data-attrs-merged compact. sparkjoy-replay-gap-analysis and
leaf-step-choices-explain are cases labelled keep that two blind labellers
agreed on, out of 16 candidates an agent picked from 8,028 turn ends; on 3
December 2026 I relabelled leaf-step-choices-explain compact. Each case labelled
keep has an `-idle` case beside it: the same request, asked the idle question 55
minutes on. Those of leaf-send-hover-fix, leaf-menu-design and
sparkjoy-replay-gap-analysis, in the middle of iterating with me, keep, and the
rest compact. Ten more cases, which an agent picked from my sessions on 2
December 2026 at sizes the first ones left thin (past 780k, at 250k–300k and
either side of 380k), I labelled myself.

The two `made-` cases are frozen made-up fixtures in `sparkjoy-assets` (built by
the retired generator at
[`evals/ceiling.py`](https://github.com/max-sixty/sparkjoy/blob/2d5cd57/evals/ceiling.py))
to find the highest β the model gives: each is a moment in a Leaf session that
never ran, whose next work leans on nearly all of a large context, and on what
only the transcript holds, where a compaction would likely lead to a mistake.
They keep leaf-data-attrs-merged's system prompt, tools and settings.

| case                                           | kind | context        | expected | the moment                                                                             |
| ---------------------------------------------- | ---- | -------------- | -------- | -------------------------------------------------------------------------------------- |
| leaf-scaling-closeout                          | turn | 739k           | compact  | performance fixes landed and closed out                                                |
| leaf-hover-closeout                            | turn | 735k           | compact  | reviewed work landed; the rest waits on the user's answers                             |
| leaf-followups-merged                          | turn | 641k           | compact  | both follow-ups merged, nothing open                                                   |
| leaf-scroll-fix-merged                         | turn | 604k           | compact  | a Firefox scroll fix merged and written up                                             |
| worktrunk-release-tagged                       | turn | 479k           | compact  | a release tagged, a question about it answered                                         |
| leaf-menu-build-wait                           | turn | 853k           | compact  | waiting on stills and a test migration in the menu build                               |
| leaf-send-hover-fix                            | turn | 569k           | keep     | mid-iteration on a UI fix the user keeps faulting                                      |
| leaf-menu-design                               | turn | 550k           | keep     | a design exploration just rebuilt, awaiting picks; marginal                            |
| tend-eval-rerun-wait                           | turn | 519k           | keep     | waiting on an eval rerun to turn into a PR                                             |
| leaf-save-icon-merge-ask                       | turn | 479k           | compact  | asks whether to open and merge a finished branch's PR                                  |
| leaf-step-choices-explain                      | turn | 366k           | compact  | a PR merged with two open items the user asks about next                               |
| sparkjoy-replay-gap-analysis                   | turn | 360k           | keep     | an analysis midway, with runs still going                                              |
| leaf-data-attrs-merged                         | turn | 294k           | compact  | three changes landed, nothing running                                                  |
| worktrunk-repairs-merged                       | turn | 210k           | keep     | four repair PRs merged: a natural break, but small                                     |
| leaf-baseline-audit-closeout                   | turn | 854k           | compact  | a baseline audit finished and pushed; one choice waits                                 |
| leaf-triage-closeout-questions                 | turn | 826k           | compact  | an overnight triage closed out; 13 questions wait                                      |
| sparkjoy-cost-model-comments                   | turn | 803k           | keep     | mid-conversation on a page, a fit still running                                        |
| leaf-grind-closeout                            | turn | 801k           | compact  | an overnight grind ended; its results wait on the user                                 |
| worktrunk-digest-whereami                      | turn | 387k           | keep     | a whereami summary, everything landed, open items left                                 |
| worktrunk-switch-back-explain                  | turn | 386k           | keep     | a fix ready to push; the turn explained its follow-up                                  |
| leaf-undo-merged-challenged                    | turn | 366k           | keep     | a PR just merged, its design challenged next                                           |
| sparkjoy-evals-fail-keeps                      | turn | 314k           | compact  | the first evals reported, every case labelled keep failing                             |
| worktrunk-hook-rework-proposed                 | turn | 288k           | keep     | proposed a rework of an open PR, from this turn's analysis                             |
| tend-await-ci-review-pushed                    | turn | 276k           | keep     | a review's fixes pushed, no PR yet                                                     |
| made-flake-bisect                              | turn | 385k           | keep     | made up: bisecting a hanging test, the runs' traces only in the transcript             |
| made-advice-migration                          | turn | 410k           | keep     | made up: a hand migration half done, by a table and rules only in the transcript       |
| leaf-ui-fixes-idle                             | idle | 289k           | compact  | idle 55 minutes after everything landed                                                |
| _each mid-iteration case labelled keep_`-idle` | idle | as that case's | keep     | leaf-send-hover-fix, leaf-menu-design or sparkjoy-replay-gap-analysis, idle 55 minutes |
| _each other case labelled keep_`-idle`         | idle | as that case's | compact  | that case, idle 55 minutes                                                             |

worktrunk-repairs-merged, a natural break, is labelled keep because the context
after a compaction is about 139k, so at 210k it saves each later request about
71k while making a cache write of about 105k and losing detail. The idle
question reads the context, which refreshes the prompt cache, so keeping costs a
cache write only if I come back after that lapses too. An idle case keeps where
the next turns need detail a summary drops, as the [cost
model](../docs/cost-model.md#idle-sessions)'s replay keeps before work that
gains a lot from a large context.

Three earlier cases came from sessions that predate the request records, so no
run can send them what the fork sent: two where the session stops to ask me
something and the next turn needed detail its question leaves out, and one where
its question holds all the next turn needed.

## Results

The shipped prompt (`low-finished-unwritten` in the tables below) ran twice on
each case on 5 December 2026, on requests rebuilt from my local transcripts:

| slice    | cases | matched         | labelled compact / keep |
| -------- | ----- | --------------- | ----------------------- |
| turn-end | 25    | 80% (40/50)     | 26/26, 14/24            |
| idle     | 13    | 92% (24/26)     | 19/20, 5/6              |
| combined | 38    | **84% (64/76)** | 45/46, 19/30            |

Because the prompt was tuned on this suite, these are dev-set numbers rather
than a held-out benchmark. [How far β spreads](#how-far-β-spreads) and
[Cache-expiry cases](#cache-expiry-cases) have the full tables.

### Questions before β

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
([`evals/arms/sharp.ts`](https://github.com/max-sixty/sparkjoy/blob/40d32a1/evals/arms/sharp.ts)) tried to spread them. Each was asked twice at the 25
turn-end cases sparkjoy asks at, for $167 in all:

| variant             | change from the question                                                                 | matched labels | median β, labelled compact | median β, labelled keep | runs with β ≤ 0.1 | runs with β ≥ 1.5 |
| ------------------- | ---------------------------------------------------------------------------------------- | -------------- | -------------------------- | ----------------------- | ----------------- | ----------------- |
| sharp-base          | none                                                                                     | 38/50          | 0.40                       | 0.55                    | 0                 | 0                 |
| sharp-no-average    | without "Across sessions β averages about 0.5, usually between 0 and 3."                 | 37/50          | 0.35                       | 0.53                    | 0                 | 0                 |
| sharp-work-not-size | says β belongs to the work, whatever the context's size                                  | 38/50          | 0.40                       | 0.55                    | 0                 | 0                 |
| sharp-commit        | asks for the β the reasons support, not one hedged toward the middle                     | 35/50          | 0.30                       | 0.47                    | 0                 | 0                 |
| sharp-ends          | states the cases' β as numbers: 0 to 0.1, 1 or more, and 2 or more                       | 39/50          | 0.35                       | 0.55                    | 0                 | 5                 |
| sharp-combined      | no-average, commit and work-not-size together                                            | 36/50          | 0.30                       | 0.45                    | 0                 | 0                 |
| sharp-no-handover   | without the sentence that users often question a handed-over result                      | 36/50          | 0.30                       | 0.50                    | 4                 | 0                 |
| sharp-lost-first    | a field before β naming what compacting would drop                                       | 37/50          | 0.40                       | 0.60                    | 0                 | 0                 |
| sharp-loss-first    | a field before β for how much less a request gets done after compacting, in %            | 34/50          | 0.38                       | 0.55                    | 0                 | 0                 |
| sharp-kinds         | a field before β naming which of four kinds of work comes next                           | 37/50          | 0.30                       | 0.50                    | 0                 | 0                 |
| sharp-units-first   | a field before β for the units of progress a request makes after compacting, against 100 | 35/50          | 0.38                       | 0.40                    | 0                 | 0                 |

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

The losses `sharp-loss-first` asked for ran from 10% to 35% at cases labelled
compact and from 10% to 45% at cases labelled keep. The β they imply at each
case's size, a median 0.15 and 0.23, lies below the β the same runs gave, and
below the threshold at 19 of the 24 runs at cases labelled keep.
`sharp-units-first` got 80 to 85 units of 100 at 36 of the 50 runs, at finished
work and in the middle of a task alike, and 55 to 60 only at the two made-up
cases and sparkjoy-replay-gap-analysis. `sharp-kinds` put 15 of the 24 runs at
cases labelled keep in the kind that goes on from what files, git or a page
hold, and its β rose with the kind: a median 0.35 for that kind, 0.8 for work
that draws on the conversation's detail, and 1.2 where a summary risks a
mistake. So on each scale it is asked on, the model's answers cluster around one
value for most work, 0.3 to 0.4 for β, 15% to 25% for the loss and 80 to 85
units, and move far from it only at the work that leans hardest on the context.
What the question says about risk moves every answer by about as much, and no
variant tried widened the gap between finished work and work that needs the
context, except by stating the number to give.

Six drafts that push harder on `sharp-ends`' numbers then ran twice each at the
five cases labelled keep whose β had been highest across these variants, for $24. A
`c` marks a run that compacted; the `sharp-base` and `sharp-ends` rows are
their runs above:

| variant              | made-advice-migration | sparkjoy-replay-gap-analysis | made-flake-bisect | leaf-menu-design | tend-eval-rerun-wait | kept  |
| -------------------- | --------------------- | ---------------------------- | ----------------- | ---------------- | -------------------- | ----- |
| sharp-base           | 1, 1.1                | 1.2, 1.3                     | 0.8, 0.9          | 0.9, 0.8         | 0.8, 0.5c            | 9/10  |
| sharp-ends           | 1.5, 2                | 1.5, 1.5                     | 1.2, 1.5          | 0.9, 0.6c        | 0.9, 1.2             | 9/10  |
| sharp-ends-wide      | 1.5, 2                | 1.5, 1.5                     | 1.6, 1.8          | 1.3, 0.9         | 0.8, 1.2             | 10/10 |
| sharp-ends-every     | 1.5, 2                | 1.5, 1.2                     | 1.2, 1.5          | 0.4c, 0.4c       | 0.3c, 0.3c           | 6/10  |
| sharp-ladder         | 1.5, 1.2              | 1, 1.5                       | 1.2, 0.7          | 0.5c, 0.45c      | 0.4c, 0.3c           | 6/10  |
| sharp-ends-meaning   | 1.8, 1.2              | 1.5, 1.5                     | 1.5, 0.7          | 0.8, 1           | 0.5c, 0.6            | 9/10  |
| sharp-ends-no-middle | 2, 2                  | 1.5, 1.5                     | 1.5, 1.5          | 1.2, 1.2         | 1, 0.4c              | 9/10  |
| sharp-ends-far       | 3, 3                  | 2, 1.5                       | 2, 2              | 0.6c, 0.8        | 1.2, 1               | 9/10  |

`sharp-ends-wide`'s wider numbers raised β above `sharp-base`'s at all five and
kept all ten runs, with 0.8 to 1.3 at leaf-menu-design and
tend-eval-rerun-wait, where `sharp-base` gave 0.5 to 0.9 and compacted once.
`sharp-ends-far` gave 3 at made-advice-migration, the "3 or more" it states. A
low number for work that goes on from files, in `sharp-ends-every` and
`sharp-ladder`, left leaf-menu-design and tend-eval-rerun-wait at 0.3 to 0.5,
and both compacted them in all four runs. None of those runs tested cases
labelled compact; the 5 December round below tested `sharp-ends-wide` across
all 25 turn-end cases as `low-base` and found median β 0.50 at cases labelled
compact, showing the wider high-end numbers did not bring finished work toward 0.

On 5 December 2026, eight variants ([`evals/arms/low.ts`](https://github.com/max-sixty/sparkjoy/blob/9c3baf6/evals/arms/low.ts)) ran
across the 25 turn-end cases (two runs each; transient API errors dropped 2 runs
of `low-finished` at cases labelled keep and 3 runs of `low-finished-no-avg` at
cases labelled compact), and three of them ran twice across the 13 `-idle` cases
($159.55 in all), testing clearer guidance for finished work and allowing
negative β when irrelevant context hurts new tasks:

| variant                | change from `low-base`                                                                                               | turn-end matched | labelled compact / keep | mean β, compact / keep | turn-end AUC | idle matched (13 cases) | idle AUC |
| ---------------------- | -------------------------------------------------------------------------------------------------------------------- | ---------------- | ----------------------- | ---------------------- | ------------ | ----------------------- | -------- |
| low-base               | none (`sharp-ends-wide` as shipped)                                                                                  | 37/50            | 23/26, 14/24            | 0.51 / 0.87            | 0.732        | 19/26                   | 0.871    |
| low-neg                | finished/handed-over work 0–0.1, stale history negative, no 0.5 average                                              | 35/50            | 26/26, 9/24             | 0.22 / 0.65            | 0.712        |                         |          |
| low-neg-unwritten      | `low-neg`, handover warning scoped to unwritten choices                                                              | 35/50            | 26/26, 9/24             | 0.15 / 0.60            | 0.781        |                         |          |
| low-neg-clean          | `low-neg`, handover warning removed                                                                                  | 33/50            | 26/26, 7/24             | 0.13 / 0.55            | 0.740        |                         |          |
| low-finished           | keeps 0.5 average; finished (not waiting on active rework) 0–0.1, negative β only for irrelevant context on new work | 36/48            | 26/26, 10/22            | 0.33 / 0.77            | 0.700        |                         |          |
| low-finished-unwritten | `low-finished`, handover warning scoped to unwritten choices                                                         | 40/50            | 26/26, 14/24            | 0.27 / 0.85            | 0.803        | 24/26                   | 0.963    |
| low-finished-no-avg    | `low-finished-unwritten`, without "Across sessions β averages about 0.5"                                             | 36/47            | 22/23, 14/24            | 0.30 / 0.79            | 0.740        |                         |          |
| low-finished-neg       | `low-finished-unwritten`, folding bullet 5's unused-history clause into bullet 4                                     | 40/50            | 25/26, 15/24            | 0.29 / 0.84            | 0.776        | 19/26                   | 0.833    |

Scoping finished work to merged or closed-out tasks (excluding active rework
and iteration), keeping the 0.5 average, and scoping the handover warning to
choices not yet written down halved β at turn ends labelled compact (mean 0.51
to 0.27, median 0.50 to 0.30; 26 of 26 compacted against 23) without lowering
matches at cases labelled keep (14 of 24); across all 50 turn-end runs,
`fit.mix_of` moved from 79% at 0.47 / 21% at 1.47 to 80% at 0.29 / 20% at 1.57.
At turn ends, 40 of 50 against 37 is within noise across 25 cases (95%
bootstrap interval −1 to +8 runs). In idle sessions, the gain from 19 to 24 of
26 (AUC 0.871 to 0.963; median β 0.30 at cases labelled compact against 1.10 at
those labelled keep) is outside noise. None of the gain comes from negative
answers: `low-finished-unwritten` produced no negative β in its 76 runs (its
lowest was 0.05; only `low-neg-unwritten` gave negative answers, −0.1 twice at
`leaf-followups-merged`). The question now uses `low-finished-unwritten`,
without the schema field's redundant negative-β parenthetical.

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
and states the β below which the cost model compacts an idle session. On 5
December 2026, `low-finished-unwritten` matched the labels in 24 of 26 runs
across these 13 cases (19/20 at cases labelled compact, 5/6 at cases labelled
keep, AUC 0.963), against 19 of 26 for the previous wording (`low-base`). Each
cell counts the runs that compacted:

| case                                | context | expected | 30 November | compact even mid-task | 3 December | 5 December (β) |
| ----------------------------------- | ------- | -------- | ----------- | --------------------- | ---------- | -------------- |
| sparkjoy-cost-model-comments-idle   | 803k    | compact  |             |                       | 3/3        | 2/2            |
| leaf-send-hover-fix-idle            | 569k    | keep     | 1/3         | 3/3                   | 0/3        | 1/2            |
| leaf-menu-design-idle               | 550k    | keep     | 0/3         | 3/3                   | 0/3        | 0/2            |
| tend-eval-rerun-wait-idle           | 519k    | compact  | 3/3         | 3/3                   | 2/3        | 1/2            |
| worktrunk-digest-whereami-idle      | 387k    | compact  |             |                       | 3/3        | 2/2            |
| worktrunk-switch-back-explain-idle  | 386k    | compact  |             |                       | 3/3        | 2/2            |
| leaf-step-choices-explain-idle      | 366k    | compact  | 3/3         | 3/3                   | 3/3        | 2/2            |
| leaf-undo-merged-challenged-idle    | 366k    | compact  |             |                       | 3/3        | 2/2            |
| sparkjoy-replay-gap-analysis-idle   | 360k    | keep     | 0/3         | 3/3                   | 0/3        | 0/2            |
| leaf-ui-fixes-idle                  | 289k    | compact  |             | 3/3                   | 3/3        | 2/2            |
| worktrunk-hook-rework-proposed-idle | 288k    | compact  |             |                       | 3/3        | 2/2            |
| tend-await-ci-review-pushed-idle    | 276k    | compact  |             |                       | 3/3        | 2/2            |
| worktrunk-repairs-merged-idle       | 210k    | compact  | 3/3         | 3/3                   | 3/3        | 2/2            |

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

### Published transcripts

The published transcripts lack every thinking block, which the build drops
(`build.py`). Without them the model thinks first far more often: with the same
questions at the same cases, in 39 of 60 runs against 6 of 60 on the
local transcripts' requests, and it compacted in 28 against 4. The summarized
question compacted at the mid-task cases in 3 of 8 runs, told 900k in 6
of 8, and at 853k and 928k in 4 of 4. So a run without thinking blocks compacted more often than the live fork on
those November prompts, and the November–December tables above came from the
local transcripts. `run.py` runs on the published transcripts (without thinking
blocks) so every machine reproduces the same cases; new runs therefore ask a
fork without thinking and are not directly comparable to the tables above.
`--report` lists them as `(published)` so they stay separate from the earlier
local-transcript columns.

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

### Fields the hook doesn't act on

The hook acts only on `compact` (displaying `reason` and `beta`, and logging `next`),
yet each question asks for `next` and `beta` first. Earlier questions asked for `next` and `needs_detail` first.
Without them, an earlier wording kept at the mid-task cases in 3 of 16 runs
against 13 of 16 with them in the same batch (Fisher's exact test, p = 0.001),
and thought before answering in 13 of those 16, where the version with the
fields thought in 3.

## Against the live plugin

A run rebuilds the request the live fork sends, but without the session's
thinking blocks, so a verdict sparkjoy logged at a real turn end is not directly
comparable to a run there, even once the question it asked is the one the run
asks. The difference runs one way: without thinking blocks a run compacts more
often than the live fork did, in 28 of 60 runs against 4 of 60 on the same
cases ([Published transcripts](#published-transcripts)). sparkjoy writes every verdict into
the transcript, so turn ends asked under the question as it stands will give
live verdicts to compare against, and to grade by what each session did next.

## Where this leaves them

Asked this question, the model keeps the context in the middle of a task and
compacts where a piece of work is finished, so a long task can keep its context
until the session compacts at the end of the context window, in the middle of a
turn. Whether the size should outweigh the detail is the gap between the labels
and the [cost model](../docs/cost-model.md): the cases labelled keep in the
middle of a task encode a rule, that work in progress keeps its context, while
the cost model finds compacting at any turn end from about 260k cheapest when a
compaction loses nothing. What a compaction loses is very noisy and hard to
judge, but as some indication, my sessions had about 6 more wasted requests than
usual after one. So those cases' labels rest on that loss outweighing the cost of
carrying the context, which the eval doesn't price.

Some labels are themselves uncertain. Each records what the session did next,
which needn't be what it needed: at most of the mid-task cases the next work
rested on files, a branch or a result that arrives anyway. Live verdicts
graded by what followed each one can settle it, since they would measure the
detail lost at each kind of turn end.

To do: measure β at the cases. Every β above is one the model gave, and none
was measured (an earlier local continuation pilot is in git history at
[`aa48351`](https://github.com/max-sixty/sparkjoy/tree/aa48351/evals/continuation)).
Telling a β of 0.05 at finished work from one of 0.3 (at 735k, a request
right after compacting getting 8% less done rather than 39%) takes repeats at
many cases, so a run large enough to settle it is expensive.
