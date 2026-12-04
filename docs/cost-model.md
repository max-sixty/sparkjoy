# Cost model

This model tracks how a compaction policy affects session cost and context size.
It determines when to compact and compares sparkjoy against Claude Code's full
1M window (the default until December 2026) and its 400K default since. Unless a
figure names the 400K default, the baseline is the full window.

## The models

As with any model, there is a trade-off between simplicity and realism. A simple
model yields a closed-form formula showing which parameters matter; a fuller one
tracks real sessions more closely. The sections below work through a sequence of
models, adding detail the earlier ones leave out:

- **[Cost alone](#cost-alone).** Assumes a request gets the same amount done at
  any context size, so only token cost counts, and that context grows by a fixed
  number of tokens per request. The most efficient threshold, where average cost
  per request is lowest, then has a closed form.
- **[Cost and context](#cost-and-context).** Assumes larger contexts make each
  request more effective, proportional to context size raised to a power β
  (using one β for all work). The most efficient threshold then minimizes cost
  per unit of work done.
- **[Idle sessions](#idle-sessions).** Adds sessions that go idle. sparkjoy's
  idle question renews the prompt cache, so keeping an idle session's context
  costs a cache write only if the user returns after the renewed cache lapses
  too. Weighing that write against what keeping the context is worth in the
  previous model, an idle session first compacts at 164k, for work that gains
  nothing from a larger context, and keeps the context until 824k for work
  that gains a lot (β = 1.25).
- **[Mid-turn or at a turn end](#mid-turn-or-at-a-turn-end).** Compares
  compacting after any request with compacting only at turn ends, as sparkjoy
  does. Waiting for turn ends lets long turns grow past the most efficient
  threshold.
- **[A classifier](#a-classifier).** Lets β vary across tasks. A classifier that
  distinguishes high-β work from low-β work lets the session compact each kind
  of work at its own most efficient threshold.
- **[The share at a turn end](#the-share-at-a-turn-end).** Evaluates a single
  turn end based on the share of context the upcoming work will need to read
  back after compaction, giving the share below which compacting now costs less
  than any later compaction. sparkjoy's question states that share.
- **[A replay of my sessions](#a-replay-of-my-sessions).** Keeps every logged
  request and moves only the compactions, capturing what the analytical models
  leave out: uneven growth, long turns, cache lapses, and sessions that end.

## Results for my sessions

What my sessions from November 18 to 22 would get done and cost on Opus
5.5[^sessions] in the cost model's [base case where work
differs](#work-that-differs-in-β), replayed with sparkjoy and at Claude Code's
full 1M window and 400K default:

<!-- What sparkjoy saves -->

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-dark/76bbb4ab64df.svg">
  <img alt="Work done against cost in agent view, each as a share of the full window's, in the cost model's base case where work differs. The full 1M window sits at 100% of both, on a diagonal of equal work per dollar, with an arrow pointing away from it toward more efficient. The 400K default sits below the diagonal, with 4% less work per dollar than the full window. sparkjoy sits above it, with 24% more work per dollar than the 400K default and 19% more than the full window." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-light/46305850daa4.svg">
</picture>

In this case, the work a request gets done grows with its context: a lot for the
quarter of turns that need a large context, and a little for the rest. Claude
Code compacts both kinds at the same size. sparkjoy, if it judges every turn's
work right, compacts work that gains little once the context passes 318k, where
it starts asking, or 220k when the session goes idle, and keeps the context for
work that gains a lot until near the full window, idle or not. In agent view,
where most of my sessions ran, that gets 24% more work done per dollar than the
400K default and 19% more than the full window. In a terminal, where Claude
Code also compacts idle sessions[^idle], sparkjoy gains less ([Results for my
sessions](#results-for-my-sessions)). If every request gains alike from a larger
context, sparkjoy gets about as much work per dollar as the default, since its
judgment then has nothing to tell apart.

Each replay serves the same requests, so a session is as long under all three.
What differs is how often each compacts and how much context a request carries.
In agent view, with sparkjoy judging every turn right, and cost and work as
shares of the full window's:

|                                      | sparkjoy | 400K default | Full 1M window |
| ------------------------------------ | -------- | ------------ | -------------- |
| Requests per compaction              | 147      | 169          | 949            |
| Mean context, all requests           | 267k     | 244k         | 472k           |
| Mean context, turns that gain little | 219k     | 245k         | 474k           |
| Mean context, turns that gain a lot  | 417k     | 244k         | 466k           |
| Cost                                 | 67%      | 65%          | 100%           |
| Work per request                     | 80%      | 62%          | 100%           |
| Work per dollar                      | 119%     | 96%          | 100%           |

sparkjoy compacts more often than the 400K default, and its requests carry a
little more context on average. They get more done because sparkjoy keeps a
large context only in the turns that gain a lot from it, and compacts the rest
sooner than the default does.

The replays behind these figures let sparkjoy compact after any request, though
it compacts only between turns. Waiting for a turn to end gets about 4% less
work per dollar than that, since the replays count nothing for what a compaction
in the middle of a turn drops ([Mid-turn or at a turn
end](#mid-turn-or-at-a-turn-end)).

As the sessions ran, sparkjoy cost 30% less than the full window and 8% more
than the 400K default.

<!-- End of what sparkjoy saves. -->

Against replays with idle compaction, as in a terminal, sparkjoy gets 22% more
work per dollar than the 400K default and 11% more than the full window, and
sparkjoy as it ran costs 18% less than the full window and 11% more than the
400K default. Idle compaction makes both windows compact more often. sparkjoy holds it off in the sessions it asks about, so its compactions
and contexts match agent view's:

|                                      | sparkjoy | 400K default | Full 1M window |
| ------------------------------------ | -------- | ------------ | -------------- |
| Requests per compaction              | 147      | 142          | 353            |
| Mean context, all requests           | 267k     | 240k         | 405k           |
| Mean context, turns that gain little | 219k     | 240k         | 407k           |
| Mean context, turns that gain a lot  | 417k     | 240k         | 399k           |
| Cost                                 | 80%      | 74%          | 100%           |
| Work per request                     | 88%      | 67%          | 100%           |
| Work per dollar                      | 111%     | 91%          | 100%           |

In both replays, sparkjoy compacts before work that gains little from 318k, or
from 220k in an idle session. Before work that gains a lot, it keeps the context
until the end of the context window, 965k, or until 900k in an idle session. Each range
below spans the agent-view and terminal replays. Right 9 times in 10, sparkjoy
still gets 18% to 21% more work per dollar than the default and 8% to 16% more
than the full window. If every request gains alike (with 250k half as effective
as 1M), sparkjoy judging every turn right gets about as much to 3% more work per
dollar than the 400K default, and sparkjoy as it ran gets 1% to 4% less.

sparkjoy stays ahead of the full window however far the two kinds of work
differ, by 12% at twice the base case's spread, while the 400K default gains
or loses depending on how far they differ. The chart below
keeps three quarters of turns at one β and the quarter that need a large context
at another, with the mean at 0.5, and replays each mix in agent view as above:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-spread-dark/558e8785c11d.svg">
  <img alt="Work per dollar in agent view, as a share of the full window's, against how far the two kinds of work differ in β, with the mean β held at 0.5: from β = 0.5 for both at the left, through the base case (β = 0.25 for three quarters of turns and 1.25 for the quarter that need a large context), to β = 0 and 2 at the right. The full 1M window is a flat line at 100%. sparkjoy stays above it: 117% to 119% where the two kinds differ less than in the base case, 119% at the base case and 112% at the right. The 400K default falls from 114% at the left to 96% at the base case and 56% at the right." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-spread-light/fba9b9c54095.svg">
</picture>

Across every mix, sparkjoy gets more work per dollar than the full window: 17%
to 19% where the two kinds differ less than in the base case, 19% at the base
case, and 12% at the right. The 400K default ranges from
14% more, where every request gains alike,
to 4% less at the base case and 44% less where the quarter of turns is at β = 2
and the rest gain nothing from a larger context. The default does well only
while work is alike, because it compacts the quarter that needs a large context
at 367k as readily as the rest. So sparkjoy's lead over the default grows from
3% where every request gains alike to 24% at the base case, and at the right of
the chart sparkjoy gets twice the default's work per dollar.

The replays at the full window and the 400K default price the same requests
without sparkjoy's checks or compactions. They compact after any request near 965k (full window) or
from 367k (400K default, Claude Code 2.1.334), and compact idle sessions from
200k where idle compaction is active[^idle]. If smaller contexts reduce request
effectiveness, the gain in work per dollar is smaller than the dollar saving. At
β = 0.5, sparkjoy got 13% more work per dollar than the full window as the
sessions ran ([Cost and context](#cost-and-context)), against 17% at the left of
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
| s      | Share of the context beyond K that the work after a turn end needs, as a fraction.              |

**Functions of the variables**

| Symbol | Definition                                                                                                                                                                                                |
| ------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| c(x)   | Cost of a request at context size x, in cached reads: $`c(x) = h\,x + c_0`$.                                                                                                                              |
| F(X)   | Cost of compacting at context size X, in cached reads: $`F(X) = F_0 + X`$, since the compaction request reads the entire context.                                                                         |
| η(x)   | Effectiveness of a request at context size x (how much work it gets done), relative to a request with the full 1M window: $`\eta(x) = (x / 1\text{M})^\beta`$.                                            |
| J(X)   | Cost per unit of effectiveness when compacting at X, in cached reads (a cost-effectiveness ratio): the total cost of a cycle's requests and compaction divided by the sum of its requests' effectiveness. |

**Parameters**

| Symbol | Definition                                                                                                                                                                                                                                                     |
| ------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| K      | Post-compaction context size, in tokens: the first request after compaction (system prompt, tools, instructions, summary, recent messages, and re-attached files) plus files re-read by the next few requests.                                                 |
| g      | Context growth per request, in tokens, from tool results, read files, and model output.                                                                                                                                                                        |
| P      | Size of the system prompt and tools, in tokens. Claude Code keeps this part of K in a cache shared across sessions, so it stays cached through compaction.                                                                                                     |
| N      | Output of the compaction request, in tokens: an analysis (which Claude Code drops) followed by the summary.                                                                                                                                                    |
| w      | Price of writing one token to the cache, in cached reads.                                                                                                                                                                                                      |
| o      | Price of one output token, in cached reads.                                                                                                                                                                                                                    |
| β      | Elasticity of request effectiveness with respect to context size: doubling the context makes a request $`2^\beta`$ times as effective.                                                                                                                         |
| h      | Average per-request cost of holding one token in context, in cached reads: a blend of normal cache reads and cache-lapse rewrites across requests. The cache lapses when it expires or is invalidated.                                                         |
| c₀     | Fixed cost of a request (the part that doesn't scale with context size), in cached reads: output, uncached input, and the cache write for the g new tokens, minus (h − 1)(P + g) so that P isn't charged on lapses and the g new tokens aren't double-counted. |
| F₀     | Fixed cost of a compaction, in cached reads: the compaction request's output plus the extra cache-write cost for the K − P tokens outside the shared cache, $`F_0 = oN + (w - 1)(K - P)`$.                                                                     |
| s̄      | Mean share of the context beyond K that the work after a turn end needs.                                                                                                                                                                                       |
| τ      | How fast the share a later compaction reads back drifts from s to s̄: the gap between them shrinks by a factor of e every τ tokens of new context.                                                                                                              |
| ℓ      | Share of idle questions after which the user returns once the cache the question renewed has lapsed, so that keeping the context costs a cache write.                                                                                                          |
| e      | Share of idle questions after which the user never returns, so that a compaction would go unused.                                                                                                                                                              |

**Result**

| Symbol | Definition                                                                                                                                                                          |
| ------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| X\*(β) | Most efficient threshold: the value of X that minimizes J at a given β, in tokens. X\*(0) is the most efficient threshold when only token cost counts. Written X\* when β is clear. |
| T(x)   | Share threshold at a turn end with context x: compacting there costs less per unit of effectiveness than any later compaction when s < T(x).                                        |
| V(x)   | What keeping the context at x is worth over compacting there, in cached reads: 0 from X\*(β) on.                                                                                    |

</details>

Each cycle starts at context size K right after a compaction and grows by g
tokens per request until the session compacts at X. A request with context x
costs

```math
c(x) = h\,x + c_0
```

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

```math
F(X) = F_0 + X, \qquad F_0 = o\,N + (w - 1)(K - P)
```

See [Parameter values](#parameter-values) for the measured values from my
sessions and how each is estimated.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-dark/ae73a93a6b07.svg">
  <img alt="Eight panels, two rows by four columns, in symbols without figures. Columns: compact early, compact at X*(0), compact late, and the full window, where the session compacts at the window's end. Top row, the context: a sawtooth rising from K to the column's X and dropping back to K, with many short teeth when compacting early and one long tooth under the full window. Bottom row, cost per request: the request's own cost, rising with the context, with its share of the compaction ending its cycle on top, thick when compacting early and thin when late. A line marks each column's mean cost per request, lowest at X*(0)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-light/fc633d9d0e73.svg">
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
([Idle sessions](#idle-sessions)):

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

```math
X^*(0) = K + \sqrt{\frac{2g\,(F_0 + K)}{h}}
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-dark/0c6a745c962b.svg">
  <img alt="Cost per request against the compaction threshold X, in symbols without figures. The average, a request's cost with its share of the compaction included, falls steeply from just above K to its minimum at X*(0), then rises slowly to the full window near its end, where a hollow dot marks it. The marginal cost, a straight grey line from K, rises through the minimum, where a filled dot labelled min(cost) at X*(0) marks the crossing." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-light/2e22dc540187.svg">
</picture>

For my sessions, X\*(0) is 259k tokens (90% interval: 253–263k):

```math
X^*(0) = 138.7\text{k} + \sqrt{\frac{2 \cdot 1627 \cdot (4.75\text{M} +
138.7\text{k})}{1.107}} = 138.7\text{k} + 119.9\text{k} = 259\text{k}
```

Compacting at 259k brings the average cost per request (including compaction)
down to \$0.084, compared with \$0.151 under the full window.

## Cost and context

Let η(x) be a request's effectiveness: how much work it gets done with context
size x. If larger contexts make requests more effective, compacting carries a
productivity cost beyond raw tokens, because the requests afterward run with
less context. The most efficient threshold then minimizes J, the cycle's cost
per unit of effectiveness:

```math
J(X) = \frac{g\,F(X) + \int_K^X c(x)\,dx}{\int_K^X \eta(x)\,dx}
```

J reaches its minimum at X\*(β), where the marginal cost per unit of work from
one more request equals the cycle average. That extra request costs c(X) plus
the g tokens it adds to the compaction read:

```math
\frac{c(X^*) + g}{\eta(X^*)} = J(X^*)
```

The model treats η as a power law in context size, normalized to 1 at the full
1M window, so doubling the context multiplies effectiveness by $`2^\beta`$:

```math
\eta(x) = \left(\frac{x}{1\text{M}}\right)^\beta
```

Here β measures how heavily the work relies on a larger context. Work that
builds continuously on earlier history, like an evolving design across many
turns, has a higher β than work that only needs a summary of what came before.

When β = 0, a request gets the same amount done at any context size, J reduces
to the average cost in [Cost alone](#cost-alone), and the condition above gives
the closed form X\*(0). That is an extreme simplification: it assumes a request
at 150k is just as effective as one at 1M. Because transcripts don't directly
measure β, the figures in this document use a base case of β = 0.5 (where a
request at 250k is half as effective as one at 1M), and
[Sensitivity](#sensitivity) shows how the most efficient threshold shifts across
values of β.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-dark/079c9517a0c6.svg">
  <img alt="Effectiveness η(x), relative to a request at 1M, against the context x, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker. β = 0 is flat at 100%; the others rise from 0 to 100% at 1M, β = 1 in a straight line." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-light/72f3930e9a05.svg">
</picture>

Because η depends only on context size, a request right after compaction (at K)
is modeled as having the same effectiveness as a request at K before any
compaction. When β > 0, a summary that preserves everything the task needs leaves
post-compaction requests more effective than the model assumes, so compacting
saves more than modeled. A summary that drops details needed in the next
turns costs more. The work reads back what it can find again, which [The share
at a turn end](#the-share-at-a-turn-end) prices. Where the detail is gone, it
makes mistakes, draws user corrections, or repeats work, which the model doesn't
price.

### Cost at each threshold

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-dark/ae5c48b07ea8.svg">
  <img alt="Two panels against the compaction threshold from 139k to 965k, each relative to the full window, where the session compacts at its end, 965k. Top, a request's cost and its effectiveness, each averaged over a cycle. The cost, its share of the compaction included, is the same at any β: it falls steeply from 139k to its lowest, 56% at 259k, and rises to 100% at 965k. The effectiveness, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker, is flat at 100% for β = 0, and for the others rises from 72%, 52% and 25% at 139k to 100% at 965k. The cost line drops below the lines for β of 0, 0.25 and 0.5 at 157k, 171k and 213k and stays below them to 965k, and it is above the line for β = 1 everywhere. Bottom, their ratio, cost per unit of effectiveness, for the same β. The first three fall steeply from 139k to a minimum and rise to 100% at 965k; dots mark the minima: 55.6% at 259k for β = 0, 69.9% at 295k for 0.25 and 86.2% at 380k for 0.5. β = 1 stays above 100% and falls to it at 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-light/ce1a043f57c3.svg">
</picture>

At β = 0.5, the most efficient threshold X\*(0.5) is 380k tokens (90% interval:
372–386k). Compacting there cuts cost per unit of work by 13.8% compared with
the full window, and any threshold between 311k and 476k lands within 1
percentage point of that minimum.

### Sensitivity

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-sensitivity-dark/943cd6164a27.svg">
  <img alt="Horizontal bars at β = 0.5, one for each parameter measured in the sessions and one for β, from the most efficient threshold with the parameter halved (open dot) to the threshold with it doubled (filled dot), with a thick segment where the threshold lies across a measured parameter's 90% interval, and a vertical line at the most efficient threshold with every parameter as measured, 380k. β: 295k to 965k, the end of the context window. K: 274k to 582k. g: 300k to 512k. P: 394k to 347k. h, with what it adds to one read halved and doubled: 390k to 362k. N: 373k to 393k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-sensitivity-light/4c3219399277.svg">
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
threshold near 270k. That is why `/sparkjoy report` fits K, with the rest of
the model's figures, to each user's own sessions.

## Idle sessions

sparkjoy asks an idle session whether to compact a few minutes before its prompt
cache lapses: after 55 minutes on the 1-hour cache, or 4 on the 5-minute cache.
Answering reads the context from the cache, which renews it. What keeping the
context then costs depends on when the user returns:

- **Before the renewed cache lapses.** Keeping costs nothing more.
- **After it lapses.** The next request writes all but P of the context to the
  cache again, at w − 1 cached reads per token more than reading it.
- **Never.** Keeping costs nothing, while a compaction would have read the
  context and written a summary that no request uses, x + oN.

On the 1-hour cache, a session sat idle long enough to be asked after 198 of my
turn ends from K. After 37% of them the next request came before the renewed
cache lapsed, after 57% it came later, and after the other 7% the session ended.
On the 5-minute cache, the shares are 22%, 76% and 2%. Call the share after
which the cache write comes ℓ, and the share after which the session ends e.

Compacting at x starts a new cycle at K, while keeping the context lets the
current cycle run on to a later compaction, as in [Cost and
context](#cost-and-context). With the work each later request gets done priced
at J(X\*), the least cost per unit of work of any cycle, keeping is worth

```math
V(x) = \frac{1}{g} \max_{x \le X \le 965\text{k}} \int_x^X \big(J(X^*)\,\eta(y) - c(y) - g\big)\,dy
```

more than compacting, in cached reads, in a session that goes on to compact by
965k, where it compacts on its own. Each later request gets work worth
J(X\*) η(y) done, costs c(y), and adds g tokens to the later compaction's
read. V(x) is 0 where no stretch of later requests gets more done than it
costs: with my figures, from X\*(β) on. An idle session compacts where the
cache write that keeping risks costs at least what compacting gives up:

```math
\ell\,(w - 1)(x - P) \ge (1 - e)\,V(x) + e\,(x + oN)
```

At ℓ = e = 0 this compacts where keeping is worth nothing; with my figures,
from X\*(β), as a session does in [Cost and context](#cost-and-context). The
rule weighs a single idle question against the
cycle it interrupts, whose later work is priced at the rate of a session that
otherwise compacts only at its most efficient threshold. Where idle questions
come often, the cheapest start for work at β = 0 moves later: with one after 1%
of requests it is about 165k, and after 5%, about 172k.

At β = 0, and where the window doesn't end the cycle short of X\*(0), V(x) is
$`h\,(X^*(0) - x)^2 / 2g`$ below X\*(0): what a cycle loses by compacting that
far short of its most efficient threshold, in the economic order quantity model
of [Cost alone](#cost-alone). A larger β makes keeping worth
more, so compacting an idle session can first be worthwhile where the work gains
nothing from a larger context. For my sessions that is 164k (90% interval:
159–168k), where the cache write that keeping risks and what compacting gives up
both come to \$0.58. sparkjoy asks idle sessions from there. With figures
fitted at the 5-minute cache, where ℓ is 76% and a cache write costs 25 cached
reads, as `/sparkjoy report` fits them for a user whose sessions mostly use it,
it is 155k.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-dark/9a56155f1411.svg">
  <img alt="What compacting an idle session gives up, and what keeping its context risks, in dollars, against the context x when the session goes idle, in two panels: on the left from 139k to 250k, with a key, and on the right from 139k to 965k, where the left panel's range is shaded. The cache write that keeping risks, ℓ(w − 1)(x − P), is a green line rising from $0.46 at 139k to $4.11 at 965k. What compacting gives up is a curve for each β of 0, 0.25, 0.5, 1 and 1.25, on one blue ramp, darker for a larger β on the light page and lighter on the dark one, with the base case, β = 0.5, drawn thicker; each is valued to 965k, where the session compacts on its own. Each starts at $0.92 at 139k. The curves for β of 0, 0.25 and 0.5 fall below $0.05 by 240k, 270k and 340k, and cross the line at 164k, 171k and 185k, marked and named in the left panel, where the curves for β = 1 and 1.25 rise off its top. In the right panel the curve for β = 1 rises to $3.02 near 510k and crosses the line at 653k, and the curve for β = 1.25 rises to $5.71 near 575k and crosses the line at 824k; both fall to $0.02 at 965k. A dot marks each crossing, from which an idle session compacts work at that β." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-light/c611aaa05fdc.svg">
</picture>

For work at each β, an idle session compacts from where that β's curve falls
below the line. X\*(β) is at least 259k, so at a turn end the model compacts no
work below 259k, while an idle session at 200k compacts work below β = 0.62, the
base case's included. The cache write grows with the context, so from 653k an
idle session compacts even work at β = 1, which a turn end compacts only at the
end of the window. At K, compacting would leave the context where it is, so it
gives up about what the compaction itself costs, \$0.92, whatever the β.
sparkjoy's idle question states the β below which an idle session compacts at
its context, and asks the model for the work's β, as its question at a turn end
does ([The prompt](../README.md#the-prompt)).

The [replay](#a-replay-of-my-sessions) agrees by cost alone. With turn ends
asked from 318k, compacting every idle session from 164k costs 2.3% less than
compacting none. Of the starts tested every 5k from 140k to 250k, the cheapest
is 145k, and those within about 0.1 points of it run from 140k to 200k. The
replay's sessions vary too much to place the start more finely than that.

In the [base case where work differs](#work-that-differs-in-β), with the
classifier's turn-end thresholds fitted alongside, the replay compacts an idle
session from 220k before work that gains little from a large context, and keeps
its context until 900k before work that gains a lot. The table compares this
with three simpler idle policies, each with its own most efficient turn-end
threshold. The replay's thresholds for the two kinds of work lie above the
model's, 171k and 824k; the replay also counts what the model leaves out ([A
replay of my sessions](#a-replay-of-my-sessions)). Values are extra work done per dollar compared with the full window
and Claude Code's 400K default, without idle compaction (agent view) and with it
(terminal):

| Idle policy                                | Idle thresholds (β = 0.25, β = 1.25) | Full window | Full window + idle | 400K default | 400K default + idle |
| ------------------------------------------ | ------------------------------------ | ----------- | ------------------ | ------------ | ------------------- |
| Most efficient                             | 220k and 900k                        | 18.9%       | 11.1%              | 24.1%        | 21.6%               |
| Compact only before work that gains little | 164k and never                       | 18.8%       | 11.0%              | 24.0%        | 21.5%               |
| Never compact                              | Never for both                       | 17.8%       | 10.2%              | 23.0%        | 20.5%               |
| Compact every idle session                 | 164k for both                        | 15.6%       | 8.1%               | 20.7%        | 18.2%               |

sparkjoy asks from 164k and states the model's threshold to two decimals, so if
the model always judged β right, it would compact the two kinds of work from
171k and 826k. Compacting every idle session gets less than never compacting
one, since it cuts the context that work gaining a lot needs.

## Mid-turn or at a turn end

Without sparkjoy, a session compacts on whichever request reaches the end of
its window: about 367k on Claude Code's 400K default, and 965k at the full 1M
window. So most of these compactions happen mid-turn. sparkjoy only checks at
turn ends, assuming mid-turn work almost always needs the full context. Long turns can therefore grow far past the most
efficient threshold before ending; setting `/autocompact` above where sparkjoy
starts asking caps them, though still compacting mid-turn.

The table below [replays](#a-replay-of-my-sessions) my sessions at the base case
(β = 0.5), using each policy's most efficient thresholds and compacting idle
sessions from 164k, where sparkjoy's idle question starts. Savings are measured against
the full window without Claude Code's idle compaction, and count nothing for
what a compaction drops.

| Policy                                          | Thresholds          | Savings | Mid-turn compactions |
| ----------------------------------------------- | ------------------- | ------- | -------------------- |
| After any request                               | 400k                | 15.1%   | 267                  |
| Only at turn ends                               | 350k                | 12.8%   | 0                    |
| At turn ends, with a backstop after any request | 350k, backstop 400k | 15.0%   | 181                  |

The classifier replays in [Work that differs in β](#work-that-differs-in-β), which
give this document's headline figures, let the session compact after any
request too. On the base case where work differs, a classifier that is always
right but compacts only at turn ends, as sparkjoy does, gets 4% less work per
dollar than one that compacts after any request. sparkjoy as it ran, with its own
verdicts at turn ends, gets 1% to 4% less work per dollar than the 400K default
if every request gains alike (β = 0.5).

Compacting after any request saves the most in these replays, because no turn
grows past its threshold. sparkjoy asks at turn ends anyway, because the replays
count nothing for what a compaction drops. In the middle of a turn, the summary
has to carry the state of the edit or command under way, and the next request
carries on from it. At a turn end, the work has reached a point the user saw,
and the model can judge what the next turn needs. So what compacting mid-turn
gains in these replays, the 400K default's included, is the most it could gain.
My sessions don't measure what a mid-turn compaction loses: only 1 of their 478
compactions happened mid-turn, too few to estimate its cost.

## A classifier

The sections above treat β as constant across all work, leaving one threshold
for everything. In practice it varies: some work leans heavily on its history,
and some needs no more than a summary of it.

A classifier that tells these kinds of work apart can compact each at its own
most efficient threshold. sparkjoy works this way. At turn ends from about
320k, it asks the model to read the context and decide whether to keep or
compact it. Each check is a request reading the context, and every saving below
is net of check costs. Because an uninformative classifier can do no better than
a single threshold for all work, the sections below compare it with single
thresholds: the most efficient one, the full window, or Claude Code's 400K
default.

This model takes two inputs: how widely β varies, and how often the classifier
is right. Neither is measured in my sessions yet, so the sections below show
savings across a range of values ([What the model needs
measured](#what-the-model-needs-measured)).

### Work that differs in β

Because β sets how much work requests get done between compactions, here the
classifier sorts stretches of work into two groups (work where a larger context
helps a lot versus work where it helps only a little), and the session compacts
each group at its own most efficient threshold. Letting $`s_k`$ be the share of
work of kind k, $`q_k`$ the share of it the classifier chooses to compact, and
$`J_k`$ its cost per unit of work at its own β (from [Cost and
context](#cost-and-context)), the classifier's cost per unit of work is

```math
J_\text{classifier} = \min_{X_1} \sum_k q_k\,s_k\,J_k(X_1) + \min_{X_0} \sum_k (1 - q_k)\,s_k\,J_k(X_0)
```

compared with $`J_\text{full} = \sum_k s_k\,J_k(965\text{k})`$ under the
full window, which the most efficient single threshold,
$`J_\text{single} = \min_X \sum_k s_k\,J_k(X)`$, never exceeds. Below, the classifier has the same
accuracy in both groups. The chart plots accuracy as a share of a perfect
classifier's mutual information with the true β: a classifier right 9 times in
10 carries about half a perfect classifier's information, and one right 99 times
in 100 carries about 90%.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-voi-dark/e2ca71a4abe4.svg">
  <img alt="What a classifier saves against the full window, after what its questions cost, by its accuracy as a share of a perfect classifier's information, for 50% of the work at β = 1, 25% at β = 2 and 10% at β = 5, the rest at β = 0. With no information the β = 1 line starts at 0.8%, what the most efficient single threshold saves less the questions, and the other two at −1.6%, the questions' cost alone, since for them that threshold is Claude Code's own. A perfect classifier saves 14%, 21% and 25%. The β = 1 line climbs fastest at first, the β = 2 line crosses 0 at 16% of the information and then rises nearly straight, and the β = 5 line stays below 0 until about 46% of the information and reaches half its saving only at about 90%." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-voi-light/42769eef6b90.svg">
</picture>

Each curve in the chart shows a mix of work with mean β = 0.5 (the base case),
where one share has the β labeled and the rest has β = 0. The table adds a
second base case where work differs (also with mean β = 0.5): three quarters of
the work is at β = 0.25 (gaining only a little from more context) and one
quarter is at β = 1.25 (gaining a lot from it).

| Mix                                                                | Most efficient single threshold | Single-threshold savings | Perfect classifier | 90% accurate classifier | Accuracy needed to beat single threshold |
| ------------------------------------------------------------------ | ------------------------------- | ------------------------ | ------------------ | ----------------------- | ---------------------------------------- |
| 50% at β = 1                                                       | 667k                            | 2.4%                     | 14.1%              | 10.1%                   | 66%                                      |
| 25% at β = 2                                                       | The full window                 | 0                        | 21.4%              | 8.5%                    | 74%                                      |
| 10% at β = 5 (work that stalls without its history)                | The full window                 | 0                        | 24.7%              | 0.0%                    | 91%                                      |
| 75% at β = 0.25 and 25% at β = 1.25 (base case where work differs) | 643k                            | 3.3%                     | 18.2%              | 13.4%                   | 64%                                      |

The [replay](#a-replay-of-my-sessions) below applies that classifier on the
base case where work differs (5-turn stretches by default, no detail lost on
compaction). The classifier names each turn's kind, and the session compacts
after any request once the context passes the threshold for the kind of work
that follows, with each classifier row using its most efficient pair. One row
compacts only at turn ends instead, as sparkjoy does ([Mid-turn or at a turn
end](#mid-turn-or-at-a-turn-end)). Each classifier row also fits a pair of
thresholds for idle sessions, one for each kind of work that follows ([Idle
sessions](#idle-sessions)). Values are extra work done per dollar compared with
the full window and Claude Code's 400K default, without idle compaction (agent
view) and with it (terminal):

| Policy                                                | Thresholds (β = 0.25, β = 1.25) | Idle thresholds    | Full window | Full window + idle | 400K default | 400K default + idle |
| ----------------------------------------------------- | ------------------------------- | ------------------ | ----------- | ------------------ | ------------ | ------------------- |
| Compact after any request from where sparkjoy asks    | 318k for both                   | 164k for both      | −6.4%       | −12.5%             | −2.3%        | −4.3%               |
| Classifier always right (base case)                   | 318k and the full window        | 220k and 900k      | 18.9%       | 11.1%              | 24.1%        | 21.6%               |
| Classifier right 9 times in 10                        | 318k and the full window        | 164k and 790k      | 15.6%       | 8.1%               | 20.7%        | 18.3%               |
| Classifier always right, 20-turn stretches            | 318k and the full window        | 220k and 840k      | 21.2%       | 13.5%              | 26.7%        | 24.1%               |
| Classifier always right, compacting only at turn ends | 320k and the full window        | 210k and 880k      | 14.1%       | 6.6%               | 19.1%        | 16.7%               |
| Claude Code's 400K default                            | 367k, after any request         | 200k in a terminal | −4.2%       | −8.6%              |              |                     |

On this mix, the 400K default gets 4% to 9% less work per dollar than the full
window because it compacts β = 1.25 work at 367k, far below that work's most
efficient threshold.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-accuracy-dark/4bfe67294127.svg">
  <img alt="More work per dollar where work differs, against how often the classifier names the next turn's kind right, from 50% to 100%, each point with its own most efficient pair of thresholds; each line is the mean of the replays without and with Claude Code's idle compaction, its band the two. Against the 400K default it rises from 9.9% at 50% to 22.9% at 100%; against the full window, from 2.9% to 15.0%." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-accuracy-light/b432a86ad9b1.svg">
</picture>

The chart sweeps accuracy from 100% down to a 50% coin flip, finding the most
efficient threshold pair at each point. Right 9 times in 10, the classifier gets
18% to 21% more work per dollar than the 400K default and 8% to 16% more than
the full window. At 50%, a coin flip carries no signal, and the most efficient
pair is 610k and the full window, with idle sessions compacting from about 225k
whatever work follows. Even that stays 9% to 11% ahead of the 400K default
because it avoids compacting β = 1.25 work at 367k. Each point uses the best
thresholds for that accuracy, whereas sparkjoy asks from the same size whatever
its accuracy.

### What the model needs measured

| Model input                         | Status in measured sessions                                                                                                                                                                           |
| ----------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| How widely β varies across work     | Not measured. Continuing the same task once from a compaction and once from the full context, then comparing pairs, would measure it.                                                                 |
| Extra loss of a mid-turn compaction | Not measured: only 1 of my sessions' 478 compactions was mid-turn. The replays count nothing for it, so compacting after any request, the 400K default's way, comes out better in them than it would. |
| How often the classifier is right   | Not measured. Grading sparkjoy's verdicts against what happened next (such as whether post-compaction turns re-read dropped files) would measure it.                                                  |

## The share at a turn end

At each turn end, sparkjoy asks the model what share s of the context beyond K
the work ahead needs. A compaction there drops the rest, and the work reads that
share back once, writing it to the cache again, so the cycle after the
compaction restarts at K + s (x − K) rather than at K. Compacting at a turn end
with context x costs less per unit of effectiveness (J at β = 0.5) than the
cheapest later compaction when s is below T(x), the share at which the two cost
the same. For my sessions:

| Context | Compact below |
| ------- | ------------- |
| 300k    | 0%            |
| 350k    | 14%           |
| 400k    | 25%           |
| 479k    | 33%           |
| 550k    | 37%           |
| 600k    | 38%           |
| 700k    | 40%           |
| 853k    | 41%           |

Below about 318k, T(x) is 0: even where the work needs none of the context, a
later compaction, nearer the most efficient threshold of 380k, costs less per
unit of work after reading back more. No answer could have sparkjoy compact
there, so it asks at a turn end only from where T(x) rises above 0, where
compacting can first be worthwhile.

What a later compaction reads back depends on what the work needs then, which no
turn end can see. T(x) assumes that the share starts at s and drifts toward its
mean, s̄, over τ tokens of new context, so a compaction at a later X reads back

```math
R(X) = \left[\bar s + (s - \bar s)\,e^{-(X - x)/\tau}\right](X - K)
```

of its context, the context added since x included. s̄ is 26%, the mean share
Claude estimated across the evals' turn ends, and τ is 200k tokens, a guess that
nothing measures yet. A longer τ keeps the current share for longer, which
raises T(x) past about 400k and lowers it below. With J(X; k) the cost per unit
of effectiveness of a cycle that restarts at k and compacts at X, the read-back
k − K written to the cache once, compacting at x costs no more than the cheapest
later compaction when

```math
J\big(x;\ K + s\,(x - K)\big) \le \min_{x < X \le 1\text{M}} J\big(X;\ K + R(X)\big)
```

The model prices no mistakes. A summary can drop a decision or the state of a
fix that the work ahead needs, and what that costs is a wrong edit or result,
not the tokens read back. So sparkjoy's question also asks whether compacting
now would likely lead to such a mistake, and says to compact below T(x) only
where it wouldn't ([The prompt](../README.md#the-prompt)).

The share sparkjoy asks for covers everything upcoming work might draw on,
including the instruction files and recent files Claude Code reloads
automatically after compaction, whereas K already counts those reloads. That
choice is deliberate: what Claude Code reloads won't always match what the work
needs, so the broader share stands in for the cost of reloading equivalent
material. Counting reloads twice makes T(x) slightly low: K includes E, the 11k
tokens of files re-read right after a compaction, which s can count again.

T(x) takes the parameters of my sessions, or those `/sparkjoy report` fits to
yours. The `compact_bias` setting counts each compaction at 2^(−bias/2) of its
cost, so every two steps of bias halve it: a bias of 2 counts it at half its
cost, 4 at a quarter and −2 at twice. That raises T(x) for a positive bias and
lowers it for a negative one. With my parameters, two steps to a halving keep
each step to 4 to 9 points of the share between 350k and 600k, about as fine as
Claude's estimates of the share, which mostly come in steps of 5.

## A replay of my sessions

The replay reruns my recorded sessions under each compaction policy, keeping
every logged request and moving only the compactions.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-threshold-dark/726266e5b1f3.svg">
  <img alt="Most efficient threshold against β from 0 to 1, with 90% bands. The steady-state model's, compacting after any request (grey), rises from 259k at β = 0 to 380k at 0.5, crosses 400k at 0.54 and reaches 965k, the end of the context window, from 0.81. The replay's most efficient turn-end threshold (black) stays lower: 210k at β = 0, 220k from 0.1 to 0.3, 270k to 280k from 0.35 to 0.5, 330k at 0.6 and 860k at 0.85 and 0.9, then 890k. A vertical line marks the base case, β = 0.5, and a horizontal one 318k, where sparkjoy starts asking at turn ends." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-threshold-light/03524e2d75e1.svg">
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

### Where sparkjoy starts asking

sparkjoy asks at a turn end from where T(x) first rises above 0, where
compacting can first be worthwhile: 318k for my sessions. It asks an idle
session from where the model of [Idle sessions](#idle-sessions) first compacts
one, 164k, and the model decides which idle sessions past it to compact. In the
replay, each pair of starts compacts at every turn end and idle session past
them:

| Policy (at β = 0.5)                                                | Savings without Claude Code's idle compaction | Savings with it |
| ------------------------------------------------------------------ | --------------------------------------------- | --------------- |
| Turn ends from 318k, idle sessions from 164k (where sparkjoy asks) | 12.2%                                         | 3.7%            |
| Turn ends from 350k, idle sessions from 164k (most efficient pair) | 12.5%                                         | 3.9%            |

Compacting idle sessions captures much of the savings of a lower turn-end
threshold: asking idle sessions from 164k, sparkjoy could start asking at any
turn-end start tested from 318k to 550k and land within 1 percentage point of
the most efficient pair. All savings above include the cost of checking at every turn end
and idle session where sparkjoy asks.

With figures fitted at the 5-minute cache, where the cache lapses after half of
all turn ends, compacting at turn ends from 277k, where sparkjoy then starts
asking, saves 18.4%, and adding idle questions after 4 minutes from 155k raises
that to 20.2%.

## Parameter values

<details>
<summary>My sessions' parameter values and sources</summary>

| Parameter                                               | Value                       | Source                                                                                                                                                                                                                                                                                                                                                                                                       |
| ------------------------------------------------------- | --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| K, context after a compaction                           | 139k                        | Measured[^sessions] (90% interval: 135–142k): the first request after compaction holds 128k tokens, and the next few requests re-read 11k of files.                                                                                                                                                                                                                                                          |
| g, context growth per request                           | 1,627                       | Measured (1,585–1,667): mean growth across requests, excluding the first few after compaction (since K already counts the files those re-read).                                                                                                                                                                                                                                                              |
| P, system prompt and tools                              | 33.5k                       | Measured (33.3–33.5k).                                                                                                                                                                                                                                                                                                                                                                                       |
| h, average per-request cost per context token           | 1.11                        | Measured (1.09–1.12): cache reads blended with cache-lapse rewrites across requests, excluding lapses on the first request after compaction. Most lapses happened within the 1-hour cache lifetime, meaning the cache was invalidated rather than expired.                                                                                                                                                   |
| N, output of the compaction request                     | 6.4k                        | Measured (6.3–6.6k from resampling sessions): summaries are a median 11.9k characters at 0.54 output tokens per character, because the request first generates an analysis that Claude Code drops and the text runs about 2.5 characters per token. Across 13 compaction requests rebuilt at the eval cases, that ratio had a 90% interval of 0.49–0.59 (putting N at 5.8–7.0k); none of them used thinking. |
| w, price of a cache write                               | 40 cached reads             | List price for the 1-hour cache; a 5-minute cache write costs 25 cached reads.                                                                                                                                                                                                                                                                                                                               |
| o, price of an output token                             | 100 cached reads            | List price.                                                                                                                                                                                                                                                                                                                                                                                                  |
| β, context-effectiveness exponent                       | 0.5                         | Assumed, since no session measures it: a request at 250k is half as effective as one at 1M.                                                                                                                                                                                                                                                                                                                  |
| s̄, mean share the work after a turn end needs           | 26%                         | The mean relevant_share Claude gave across 65 eval runs at 13 turn ends from my sessions, each labelled compact or keep from what the session did next, in the evals.                                                                                                                                                                                                                                        |
| τ, drift of the share a later compaction reads back     | 200k tokens                 | Assumed, since nothing measures it yet.                                                                                                                                                                                                                                                                                                                                                                      |
| ℓ, share of idle questions followed by a cache write    | 57%                         | Measured (51–62%): of the 198 turn ends from K after which a session sat idle long enough to be asked, those after which the next request came once the cache the question renewed had lapsed. On the 5-minute cache, 76%.                                                                                                                                                                                   |
| e, share of idle questions after which the session ends | 7%                          | Measured (4–10%): of the same 198 turn ends, those after which no request came. On the 5-minute cache, 2%.                                                                                                                                                                                                                                                                                                   |
| c₀, fixed cost of a request                             | 131k cached reads (\$0.026) | Derived.                                                                                                                                                                                                                                                                                                                                                                                                     |
| F₀, fixed cost of a compaction                          | 4.75M cached reads (\$0.95) | Derived.                                                                                                                                                                                                                                                                                                                                                                                                     |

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
its Fitted figures section shows each figure beside its default, with where
sparkjoy would start asking with your figures: at turn ends where T(x) rises
above 0, and in idle sessions where your ℓ and e first make compacting one
cheaper than keeping it. From then on, sparkjoy asks from there and plugs your
measured parameters into its prompt calculations instead of mine. Fitting
requires some compactions in those sessions to measure K and N, and some idle
sessions from K to measure ℓ and e.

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
the full window. At β = 0.75, which puts the threshold there, a request right
after a compaction gets 23% as much done as one at 1M, and compacting at 700k
gets 0.8% more done per dollar than the full window.

</details>

[^sessions]:
    My 163 sessions from November 18 to 22, 2026, all on the 1-hour cache. Every
    figure here comes from them except s̄, which comes from the evals, and
    measured parameters carry 90% intervals from resampling sessions.
    [`model/docs.py`](../model/docs.py) writes them all to
    [`docs/figures.json`](../docs/figures.json). All costs use Opus 5.5's 1-hour cache list prices unless a figure
    specifies the 5-minute cache. The formulas measure costs in cached reads (the price of reading one token from the prompt cache, \$0.20 per
    million tokens on Opus 5.5; [Prices by model](#prices-by-model) lists other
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
