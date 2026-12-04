# Cost model

This model estimates how compaction timing changes session cost and context
size. It sets when sparkjoy compacts and compares it against Claude Code's full
1M window (the default until December 2026) and its 400K default since. Every
comparison uses the full window as its baseline unless it names the 400K
default.

## The models

Simple formulas show which parameters drive compaction timing, while a session
replay tracks real usage more closely. The sections below build up from a simple
cost formula to a session replay:

- **[Cost alone](#cost-alone).** Assumes context grows by a fixed number of
  tokens per request and every request gets the same work done at any context
  size. An exact formula then gives the threshold with the lowest average cost
  per request.
- **[Cost and context](#cost-and-context).** Assumes larger contexts make
  requests more effective, scaling as context size raised to a power β (one β
  for all work). The most efficient threshold then minimizes cost per unit of
  work.
- **[Idle sessions](#idle-sessions).** Adds sessions left idle. sparkjoy's idle
  check renews the prompt cache, so keeping the context forces a cache write
  only if the user returns after that renewed cache lapses too. Weighing that
  risk against what keeping the context is worth in the previous model, an idle
  session compacts work that gains nothing from more context from 164k, and keeps
  work that gains a lot (β = 1.25) until 826k.
- **[Mid-turn or at a turn end](#mid-turn-or-at-a-turn-end).** Compares
  compacting after any request against compacting only at turn ends, as sparkjoy
  does. Waiting for turn ends lets long turns grow past the most efficient
  threshold.
- **[A classifier](#a-classifier).** Lets β vary across tasks. A classifier
  estimates each stretch of work's β so the session can compact each kind of
  work at its own most efficient threshold.
- **[β at a turn end](#β-at-a-turn-end).** Inverts that threshold, giving the β
  cutoff below which compacting now at a turn end costs less than any later
  compaction. sparkjoy states that cutoff in its prompt and asks the model for
  the upcoming work's β.
- **[A replay of my sessions](#a-replay-of-my-sessions).** Keeps every logged
  request and moves only the compactions, capturing uneven growth, long turns,
  cache lapses, and sessions that end early.

## Results for my sessions

Replays of my sessions from November 18 to 22 on Opus 5.5[^sessions] in the
[base case where work differs](#work-that-differs-in-β), comparing sparkjoy,
Claude Code's full 1M window, and its 400K default:

<!-- What sparkjoy saves -->

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-dark/d2b2248545a5.svg">
  <img alt="Work done against cost in agent view, relative to the full 1M window, in the base case where work differs. The full window sits at 100% on both axes along a diagonal of equal work per dollar, with an arrow pointing toward higher efficiency. The 400K default sits below the diagonal with 4% less work per dollar than the full window. sparkjoy sits above it, with 23% more work per dollar than the 400K default and 18% more than the full window." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-light/9bc689744086.svg">
</picture>

In this case, a larger context helps a lot on the quarter of turns that need a
large context and only a little on the rest. Claude Code compacts both at the
same size. If the model gets every turn's context sensitivity (β) right,
sparkjoy compacts each kind where its checks say to: turns that gain little
from 296k (its most
efficient threshold) or 171k when idle, and keeps turns that gain a lot
until the end of the window or 826k when idle. In agent view, where most of
my sessions ran, that yields 23% more work per dollar than the 400K
default and 18% more than the full window. In a terminal, where Claude
Code also runs idle compaction[^idle], sparkjoy gains less ([Results for my
sessions](#results-for-my-sessions)). If every request gained equally from more
context, sparkjoy would get about as much work per dollar as the default, since
its estimates of β would then have nothing to tell apart.

All three replays serve the same requests, so session length stays fixed and
only compaction frequency and context size change. In agent view, with every β
right, cost and work as shares of the full window are:

|                                      | sparkjoy | 400K default | Full 1M window |
| ------------------------------------ | -------- | ------------ | -------------- |
| Requests per compaction              | 122      | 169          | 949            |
| Mean context, all requests           | 258k     | 244k         | 472k           |
| Mean context, turns that gain little | 210k     | 245k         | 474k           |
| Mean context, turns that gain a lot  | 409k     | 244k         | 466k           |
| Cost                                 | 67%      | 65%          | 100%           |
| Work per request                     | 79%      | 62%          | 100%           |
| Work per dollar                      | 118%     | 96%          | 100%           |

sparkjoy compacts more often than the 400K default while averaging a slightly
larger context. It gets more done by keeping large contexts only for turns that
benefit most and compacting the rest sooner than the default does.

These figures come from replays that let sparkjoy compact after any request
(applying each turn's β to every request in that turn), while charging its check
only at turn ends and idle sessions. In practice, sparkjoy compacts only between
turns. Waiting for turn ends gets about 4% less work per dollar in the
replay, since the replay assigns no penalty to detail lost mid-turn ([Mid-turn
or at a turn end](#mid-turn-or-at-a-turn-end)).

With sparkjoy's live verdicts, the sessions cost 30% less than the full
window and 8% more than the 400K default.

<!-- End of what sparkjoy saves. -->

Against terminal replays with idle compaction active, sparkjoy gets
21% more work per dollar than the 400K default and 10% more
than the full window. With sparkjoy's live verdicts, those sessions cost
18% less than the full window and 11% more than the 400K
default. Idle compaction makes both Claude Code baselines compact more often,
whereas sparkjoy replaces it in sessions it checks, so sparkjoy's own
compactions and contexts match agent view:

|                                      | sparkjoy | 400K default | Full 1M window |
| ------------------------------------ | -------- | ------------ | -------------- |
| Requests per compaction              | 122      | 142          | 353            |
| Mean context, all requests           | 258k     | 240k         | 405k           |
| Mean context, turns that gain little | 210k     | 240k         | 407k           |
| Mean context, turns that gain a lot  | 409k     | 240k         | 399k           |
| Cost                                 | 79%      | 74%          | 100%           |
| Work per request                     | 87%      | 67%          | 100%           |
| Work per dollar                      | 110%     | 91%          | 100%           |

Each range below spans both agent-view and terminal replays. When the model gets
β right 9 times in 10, sparkjoy still gets 17% to 20% more work per dollar than
the default and 7% to 15% more than the full window. If every request gains
equally (with 250k half as effective as 1M), sparkjoy with every β right gets
1% less to 2% more work per dollar compared with the 400K default, and sparkjoy with
its live verdicts gets 1% to 4% less.

sparkjoy beats the full window at any spread between the two kinds of work,
staying 11% ahead at twice the base case's spread, while the 400K default
helps or hurts depending on that spread. The chart replays mixes in agent view
with three quarters of turns at one β and one quarter at another, keeping the
mean β at 0.5:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-spread-dark/0f1fad0e46d0.svg">
  <img alt="Work per dollar in agent view, relative to the full 1M window, against how far the two kinds of work differ in β with mean β held at 0.5: from β = 0.5 for both at the left, through the base case (β = 0.25 for three quarters of turns and 1.25 for the quarter needing a large context), to β = 0 and 2 at the right. The full window is flat at 100%. sparkjoy stays above it at 117% to 118% left of the base case, 118% at the base case, and 111% at the right. The 400K default falls from 114% at the left to 96% at the base case and 56% at the right." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-spread-light/2e378a05f7eb.svg">
</picture>

Across these mixes, sparkjoy beats the full window by 17% to 18% at
narrower spreads than the base case, 18% at the base case, and
11% at the widest spread (one quarter of turns at β = 2 and the
rest gaining nothing from more context). The 400K default swings from
14% more work per dollar when all work is alike to 4%
less at the base case and 44% less at the widest spread, because it
compacts high-β turns at 367k like everything else. So sparkjoy's lead over the
default grows from 2% when work is alike to 23% at the base
case, and at the widest spread sparkjoy gets twice the default's work per
dollar.

The baseline replays price the same requests without sparkjoy's checks or
compactions, compacting after any request near 965k (full window) or starting at
367k (400K default, Claude Code 2.1.334), plus idle sessions at or above 200k
when idle compaction is active[^idle]. When smaller contexts reduce effectiveness,
work-per-dollar gains are smaller than dollar savings. At β = 0.5, sparkjoy's
live verdicts got 13% more work per dollar than the full window ([Cost
and context](#cost-and-context)), compared with 17% at the left of the
chart above, where the replay compacts after any request.

Resampling the sessions under sparkjoy's live verdicts gives 90% intervals of
28% to 32% saved against the full window and 6% to 10% extra cost against
the 400K default. Individual sessions vary more. Among the costliest quarter,
eight in ten saved 16% to 43% against the full window, and cost from
31% more to 3% less than the 400K default.

## Costs

The analytical models treat a session as repeating cycles in which requests grow
the context until compaction resets it. All formulas measure cost in cached
reads (the price of reading one token from the prompt cache).

<details>
<summary>Model symbols</summary>

**Variables**

| Symbol | Definition                                                                                      |
| ------ | ----------------------------------------------------------------------------------------------- |
| x      | Context size of a request, in tokens. Over each cycle between compactions, x grows from K to X. |
| X      | Context size at which the session compacts, in tokens.                                          |

**Functions of the variables**

| Symbol | Definition                                                                                                                                      |
| ------ | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| c(x)   | Request cost at context size x, in cached reads: $`c(x) = h\,x + c_0`$.                                                                         |
| F(X)   | Compaction cost at context size X, in cached reads: $`F(X) = F_0 + X`$, since the compaction request reads the full context.                    |
| η(x)   | Request effectiveness at context size x (work done), relative to the full 1M window: $`\eta(x) = (x / 1\text{M})^\beta`$.                       |
| J(X)   | Cost per unit of effectiveness when compacting at X, in cached reads: a cycle's request and compaction cost divided by its total effectiveness. |

**Parameters**

| Symbol | Definition                                                                                                                                                                                                       |
| ------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| K      | Post-compaction context size, in tokens: the first request after compaction (system prompt, tools, instructions, summary, recent messages, re-attached files) plus files re-read by the next few requests.       |
| g      | Context growth per request, in tokens, from tool results, read files, and model output.                                                                                                                          |
| P      | System prompt and tools, in tokens. Claude Code shares this part of K in cache across sessions, so it stays cached through compaction.                                                                           |
| N      | Compaction request output, in tokens: an analysis (dropped by Claude Code) followed by the summary.                                                                                                              |
| w      | Cache-write price per token, in cached reads.                                                                                                                                                                    |
| o      | Output-token price, in cached reads.                                                                                                                                                                             |
| β      | Sensitivity of request effectiveness to context size: doubling context makes a request $`2^\beta`$ times as effective.                                                                                           |
| h      | Mean per-request cost of holding one context token, in cached reads, blending normal reads and cache-lapse (expired or invalidated) rewrites.                                                                    |
| c₀     | Fixed request cost (independent of context size), in cached reads: output, uncached input, and the cache write for g new tokens, minus (h − 1)(P + g) so P is not charged on lapses and g is not double-counted. |
| F₀     | Fixed compaction cost, in cached reads: compaction output plus the extra cache-write cost for the K − P tokens outside the shared cache, $`F_0 = oN + (w - 1)(K - P)`$.                                          |
| ℓ      | Share of idle checks where the user returns after the renewed cache lapses, forcing a cache write if the context was kept.                                                                                       |
| e      | Share of idle checks where the user never returns, leaving a compaction unused.                                                                                                                                  |

**Result**

| Symbol | Definition                                                                                                                                     |
| ------ | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| X\*(β) | Most efficient threshold: the X that minimizes J for a given β, in tokens. X\*(0) is the cost-only threshold. Written X\* when β is clear.     |
| T(x)   | Turn-end β cutoff at context x: compacting now costs less per unit of effectiveness than any later compaction when the work's β is below T(x). |
| V(x)   | Net value of keeping the context at x over compacting now, in cached reads (0 at X\*(β) and above).                                            |

</details>

Each cycle starts at context size K right after compaction and grows by g tokens
per request until compacting at X. A request at context x costs

```math
c(x) = h\,x + c_0
```

Normally, each context token costs 1 cached read. After a cache lapse (expiry or
invalidation), the request rewrites every context token except P (system prompt
and tools) at w cached reads per token, an extra w − 1 over a read. Averaging
normal reads and lapse rewrites across requests gives h, the mean per-request
cost of holding one token in context. Lapses on the first request after
compaction add nothing to h because the compaction cost already charges that
write.

The fixed term c₀ covers costs that do not grow with context size: output
tokens, uncached input, and the cache write for the g new tokens, minus
(h − 1)(P + g) so P is not charged for lapse rewrites and the g new tokens are
not double-counted by h.

Compacting at context X reads all X tokens and outputs N tokens (an analysis
plus the summary) at o cached reads each. Subsequent requests then write the
post-compaction context K to cache, excluding the P tokens Claude Code keeps
cached across sessions:

```math
F(X) = F_0 + X, \qquad F_0 = o\,N + (w - 1)(K - P)
```

[Parameter values](#parameter-values) lists the figures measured from my
sessions and how each is estimated.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-dark/ae73a93a6b07.svg">
  <img alt="Eight panels (two rows by four columns) in symbols without figures. Columns show compacting early, at X*(0), late, and at the full window's end. Top row: context size as a sawtooth rising from K to X and resetting to K, with many short teeth when compacting early and one long tooth at the full window. Bottom row: cost per request, rising with context, with each request's share of compaction stacked on top (thick early, thin late). A horizontal line marks mean cost per request, lowest at X*(0)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-light/fc633d9d0e73.svg">
</picture>

### What a request and a compaction cost

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-dark/1c807e1b5ea9.svg">
  <img alt="Two panels of dollar cost against context size x from 0 to 965k; parts named in orange are fitted to my sessions. Top: a warm-cache request's fixed parts (output, uncached input, and cache write for new tokens) total about $0.027, with the context cache read growing on top to $0.055 at 139k and $0.167 at 700k. Bottom: a warm compaction F(x) stays near $1 at any context, comprising compaction output ($0.13), post-compaction cache write ($0.82 across three bands: $0.17 summary and remaining context, $0.12 re-attached or re-read files, $0.52 skills, instructions, and memory), and the growing context cache read, totaling $1.09 at 700k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-light/0974f7cb0870.svg">
</picture>

Compacting with a warm cache costs about \$1 at any context size[^parts]. Most
of that cost is writing the rebuilt context back to the cache afterward, and
nearly all of that post-compaction context reloads every time.

Once the prompt cache lapses, compaction must first rewrite the context to
cache, raising a 500k compaction from \$1.05 to \$4.69. That is why sparkjoy
checks idle sessions before their cache expires ([Idle
sessions](#idle-sessions)).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-dark/4b771cce043d.svg">
  <img alt="Dollar cost of a compaction after a cache lapse against context x from 0 to 965k; parts named in orange are fitted to my sessions. At the bottom, matching F(x) above, compaction output and the three post-compaction cache-write bands total about $0.95 at any context. Above them sit the growing lapse cache write and the context cache read. Totals reach $2.29 at 200k (versus $0.99 warm), $4.69 at 500k (versus $1.05), and about $8.41 at 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-light/3d218260be83.svg">
</picture>

Compacting a larger context pays back faster. Compacting at 700k cuts 561k
tokens from every later request and breaks even in 9 requests. Payback takes 18
requests at 400k and 73 at 200k.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-payback-dark/488cb82af32a.svg">
  <img alt="Later requests needed to recover a compaction's cost against compacted context size. The curve drops steeply from above 100 just past 139k (post-compaction size) to 73 requests at 200k (saving 61k per request), 18 at 400k (saving 261k), and 9 at 700k (saving 561k), flattening toward 6 near 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-payback-light/9eaf54ad005c.svg">
</picture>

## Cost alone

Because every request reads the entire context, compacting late pays to re-read
large contexts repeatedly, while compacting early pays for more compactions.
Cycle-average cost per request (including its share of compaction) hits its
minimum where it equals the marginal cost of running one more request before
compacting, as in Harris's economic order quantity model. That threshold,
X\*(0), has an exact formula:

```math
X^*(0) = K + \sqrt{\frac{2g\,(F_0 + K)}{h}}
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-dark/0c6a745c962b.svg">
  <img alt="Cost per request against compaction threshold X, in symbols without figures. Average cost (including compaction) drops steeply from just above K to its minimum at X*(0), then rises slowly to the full window near its end (hollow dot). Marginal cost, a straight grey line from K, crosses the average at its minimum, marked by a filled dot labeled min(cost) at X*(0)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-light/2e22dc540187.svg">
</picture>

For my sessions, X\*(0) is 259k tokens (90% interval: 253–263k):

```math
X^*(0) = 138.7\text{k} + \sqrt{\frac{2 \cdot 1627 \cdot (4.75\text{M} +
138.7\text{k})}{1.107}} = 138.7\text{k} + 119.9\text{k} = 259\text{k}
```

Compacting at 259k cuts average cost per request (including compaction) to
\$0.084, versus \$0.151 under the full window.

## Cost and context

Let η(x) be a request's effectiveness, meaning how much work it completes at
context size x. If larger contexts make requests more effective, compacting
also lowers productivity on the smaller-context requests that follow. The most
efficient threshold then minimizes J, the cycle's cost per unit of
effectiveness:

```math
J(X) = \frac{g\,F(X) + \int_K^X c(x)\,dx}{\int_K^X \eta(x)\,dx}
```

J reaches its minimum at X\*(β), where the marginal cost per unit of work from
one extra request equals the cycle average. That extra request costs c(X) plus
the g tokens it adds to the compaction read:

```math
\frac{c(X^*) + g}{\eta(X^*)} = J(X^*)
```

The model uses a power law normalized to 1 at the full 1M window, so doubling
the context multiplies effectiveness by $`2^\beta`$:

```math
\eta(x) = \left(\frac{x}{1\text{M}}\right)^\beta
```

β measures how heavily the work relies on a larger context. Work that builds on
earlier turns, like an evolving design, has a higher β than work needing only a
summary.

At β = 0, every request does the same work at any context size, and J reduces
to the average cost in [Cost alone](#cost-alone), with threshold X\*(0). That is
an extreme simplification, since it counts a request at 150k as just as
effective as one at 1M. Because transcripts do not measure β directly, this document
uses β = 0.5 as its base case (250k is half as effective as 1M), and
[Sensitivity](#sensitivity) shows how X\* shifts across values of β.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-dark/079c9517a0c6.svg">
  <img alt="Effectiveness η(x), relative to 1M, against context x for β = 0, 0.25, 0.5 (drawn thicker), and 1 in shades of blue. β = 0 stays flat at 100%; the rest rise from 0 to 100% at 1M, with β = 1 rising in a straight line." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-light/72f3930e9a05.svg">
</picture>

Because η depends only on context size, the model treats a request right after
compaction (at K) as having the same effectiveness as one at K before any
compaction. When β > 0, a summary that keeps everything needed leaves later
requests more effective than modeled, so compacting saves more. A summary that
drops needed details costs more because the agent re-reads what it can find and,
when details are gone, makes mistakes, draws user corrections, or repeats work
(none of which the model prices). sparkjoy's prompt asks the model to count both
effects in its β estimate ([β at a turn end](#β-at-a-turn-end)).

### Cost at each threshold

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-dark/ae5c48b07ea8.svg">
  <img alt="Two panels against compaction threshold from 139k to 965k, relative to compacting at the window's end (965k). Top: cycle-averaged cost and effectiveness per request. Cost (including compaction) is identical at every β, falling steeply from 139k to 56% at 259k and rising to 100% at 965k. Effectiveness in blue shades for β = 0, 0.25, 0.5 (thicker), and 1 is flat at 100% for β = 0 and rises from 72%, 52%, and 25% at 139k to 100% at 965k for the rest. Cost drops below effectiveness at 157k, 171k, and 213k for β = 0, 0.25, and 0.5 and stays below to 965k, while staying above β = 1 everywhere. Bottom: cost per unit of effectiveness for the same β values. The first three fall from 139k to marked minima (55.6% at 259k for β = 0, 69.9% at 295k for 0.25, 86.2% at 380k for 0.5) and rise to 100% at 965k; β = 1 stays above 100% and falls to it at 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-light/ce1a043f57c3.svg">
</picture>

At β = 0.5, X\*(0.5) is 380k tokens (90% interval: 372–386k). Compacting there
cuts cost per unit of work by 13.8% versus the full window, and any threshold
between 311k and 476k stays within 1 percentage point of that minimum.

### Sensitivity

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-sensitivity-dark/943cd6164a27.svg">
  <img alt="Horizontal bars at β = 0.5 for each measured parameter and β, spanning the most efficient threshold from halving (open dot) to doubling (filled dot) the parameter. Thick segments mark each measured parameter's 90% interval, and a vertical line marks the 380k baseline. Ranges: β 295k to 965k (window end), K 274k to 582k, g 300k to 512k, P 394k to 347k, h (halving and doubling its excess over 1 read) 390k to 362k, N 373k to 393k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-sensitivity-light/4c3219399277.svg">
</picture>

Across their 90% intervals, the measured parameters shift the most efficient
threshold by at most 10k tokens. The choice of β matters far more. At β = 0.25
the threshold drops to 295k, while at β = 1 no threshold below the full window
beats it on cost per unit of work.

Those intervals cover only my sessions. Across users, K varies much more because
most of K beyond the shared system prompt comes from personal instructions and
skills. A published session with few instructions or skills
([anthropics/claude-code#87602](https://github.com/anthropics/claude-code/issues/87602))
would have a K of roughly 60–70k on a 1M window, putting its most efficient threshold near
270k. That is why `/sparkjoy report` fits K and the other parameters to each
user's own sessions.

## Idle sessions

sparkjoy sends an idle check just before a session's prompt cache lapses, after
55 minutes on the 1-hour cache or 4 minutes on the 5-minute cache. Running that
check reads the cached context and renews it. Keeping the context then has three
outcomes depending on when the user returns:

- **Before the renewed cache lapses.** Keeping costs nothing more.
- **After it lapses.** The next request rewrites all context tokens except P to
  cache, costing w − 1 cached reads per token more than a read.
- **Never.** Keeping costs nothing, while compacting would have read the context
  and written an unused summary, costing x + oN.

On the 1-hour cache, 198 of my turn ends at context size K or larger sat idle
long enough to be checked. The next request arrived before the renewed cache
lapsed 37% of the time, after it lapsed 57% of the time, and never (the session
ended) 7% of the time. On the 5-minute cache, those shares are 22%, 76%, and 2%.
Call the post-lapse return share ℓ and the session-end share e.

Compacting at x starts a new cycle at K, while keeping lets the current cycle
continue to a later compaction ([Cost and context](#cost-and-context)). Pricing
later work at J(X\*), the lowest cost per unit of work any cycle reaches, gives
the net value of keeping the context over compacting now (in cached reads, for a
continuing session that compacts by 965k, where auto-compaction runs):

```math
V(x) = \frac{1}{g} \max_{x \le X \le 965\text{k}} \int_x^X \big(J(X^*)\,\eta(y) - c(y) - g\big)\,dy
```

Each later request produces work worth J(X\*) η(y), costs c(y), and adds g
tokens to the eventual compaction read. When no continuation produces more value
than it costs, V(x) is 0 (with my figures, at X\*(β) and above). An idle session
should compact when the expected cache write risked by keeping is at least the
expected value lost by compacting:

```math
\ell\,(w - 1)(x - P) \ge (1 - e)\,V(x) + e\,(x + oN)
```

When ℓ = e = 0, this compacts once keeping has no net value (with my figures, at
X\*(β) and above, matching [Cost and context](#cost-and-context)). The rule
weighs a single idle check against the cycle it interrupts, pricing later work
at the rate of a session that otherwise compacts only at X\*(β).

At β = 0, when the window does not cut the cycle short of X\*(0), V(x) equals
$`h\,(X^*(0) - x)^2 / 2g`$ below X\*(0), which is the cost of compacting early
in the economic order quantity model ([Cost alone](#cost-alone)). A higher β
makes keeping worth more, so compacting an idle session can first be worthwhile
for work that gains nothing from a larger context. In my sessions, at β = 0, both
sides of the inequality reach \$0.58 at 164k (90% interval: 160–168k), so
sparkjoy starts checking idle sessions there. With
parameters fitted for the 5-minute cache (ℓ = 76% and cache writes at 25 cached
reads), as `/sparkjoy report` fits for users mainly on that cache, the start
drops to 155k.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-dark/9a56155f1411.svg">
  <img alt="Dollar value lost by compacting an idle session versus expected cache-write cost risked by keeping it, against context x in two panels: left from 139k to 250k with a legend, right from 139k to 965k with the left range shaded. The risked cache write, ℓ(w − 1)(x − P), is a green line rising from $0.46 at 139k to $4.11 at 965k. Blue curves (darker for higher β on the light page, lighter on dark, with β = 0.5 thicker) show the value lost by compacting for β = 0, 0.25, 0.5, 1, and 1.25, valued up to 965k where auto-compaction runs. All start at $0.92 at 139k. Curves for β = 0, 0.25, and 0.5 drop below $0.05 by 240k, 270k, and 340k, crossing the line at 164k, 171k, and 185k (marked in the left panel, where β = 1 and 1.25 rise off the top). In the right panel, β = 1 peaks at $3.02 near 510k and crosses at 653k, while β = 1.25 peaks at $5.71 near 575k and crosses at 824k; both drop to $0.02 at 965k. Dots mark each crossing where idle compaction begins." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-light/c611aaa05fdc.svg">
</picture>

For any β, an idle session compacts once that β's curve falls below the green
line. Because X\*(β) is at least 259k, turn-end checks never compact below 259k,
while an idle session at 200k compacts work below β = 0.62, including the base
case. Because the risked cache write grows with context, an idle session
compacts even β = 1 work at 653k or above, whereas a turn end holds it until the
end of the window. At K, compacting leaves context size unchanged, so it gives
up roughly the compaction's own cost (\$0.92) at any β. Like the turn-end
prompt, sparkjoy's idle prompt states the β cutoff for the current context and
asks the model for the upcoming work's β ([The prompt](../README.md#the-prompt)).

The [replay](#a-replay-of-my-sessions) agrees on cost alone. With turn ends
checked from 259k, compacting every idle session at or above 164k costs
1.8% less than compacting none. Across starts tested every 5k from 140k
to 250k, 150k is cheapest, and starts from 140k to 170k land within
about 0.1 percentage points of it. Session variance is too high to place the
start more finely.

In the [base case where work differs](#work-that-differs-in-β), with every β
right, the idle rule compacts work that gains little at or above 171k and
keeps work that gains a lot until 826k (the first sizes where the stated
threshold, to two decimals, exceeds the work's β). The table compares it with
the replay's most efficient thresholds, fitted for working sessions as well as
idle ones, and with three simpler idle policies that keep the turn-end rule's thresholds. Values are
extra work per dollar compared with the full window and Claude Code's 400K
default, without idle compaction (agent view) and with it (terminal):

| Idle policy                                | Idle thresholds (β = 0.25, β = 1.25) | Full window | Full window + idle | 400K default | 400K default + idle |
| ------------------------------------------ | ------------------------------------ | ----------- | ------------------ | ------------ | ------------------- |
| The idle check's rule                      | 171k and 826k                        | 18.0%       | 10.2%              | 23.1%        | 20.6%               |
| The replay's most efficient thresholds     | 190k and 900k                        | 18.4%       | 10.7%              | 23.7%        | 21.1%               |
| Compact only before work that gains little | 164k and never                       | 17.9%       | 10.2%              | 23.1%        | 20.6%               |
| Never compact                              | Never for both                       | 17.3%       | 9.6%               | 22.4%        | 19.9%               |
| Compact every idle session                 | 164k for both                        | 14.9%       | 7.4%               | 20.0%        | 17.5%               |

The rule gets within 0.5 points of the replay's most efficient thresholds, which
the replay fits to its own sessions and which also move the threshold for work
that gains little, which this replay applies after any request, to 340k. Compacting every idle session
performs worse than never compacting idle sessions, because it discards context
that work gaining a lot needs.

## Mid-turn or at a turn end

Without sparkjoy, a session compacts on whichever request fills its window, at
about 367k on Claude Code's 400K default or 965k on the full 1M window, so most
compactions happen mid-turn. sparkjoy checks only at turn ends, assuming
mid-turn work almost always needs its full context. Long turns can grow well
past the most efficient threshold before ending. Setting `/autocompact` above
sparkjoy's starting point caps them, though still compacting mid-turn.

The table below [replays](#a-replay-of-my-sessions) my sessions at the base case
(β = 0.5), using each policy's most efficient thresholds and compacting idle
sessions at or above 164k (where sparkjoy's idle check starts). Savings are
measured against the full window without Claude Code's idle compaction, assuming
compaction drops no needed detail.

| Policy                                          | Thresholds          | Savings | Mid-turn compactions |
| ----------------------------------------------- | ------------------- | ------- | -------------------- |
| After any request                               | 400k                | 15.1%   | 267                  |
| Only at turn ends                               | 350k                | 12.9%   | 0                    |
| At turn ends, with a backstop after any request | 350k, backstop 400k | 15.1%   | 181                  |

The classifier replays in [Work that differs in β](#work-that-differs-in-β) that
produce this document's headline figures also allow compacting after any
request. In the base case where work differs, with every β right, compacting
only at turn ends gets 4% less work per dollar than compacting after any
request. If every request gains equally (β = 0.5), sparkjoy's live turn-end
verdicts get 1% to 4% less work per dollar than the 400K default.

Compacting after any request wins here because no turn overshoots its threshold.
sparkjoy checks only at turn ends anyway, because the replays count nothing for
what a compaction drops. Mid-turn, a summary
must preserve an edit or command under way for the very next request. At a turn
end, the work has reached a stopping point the user saw, and the model can judge
what the next turn needs. So these replays give an upper bound on what mid-turn
compaction (including the 400K default) can gain. My sessions cannot measure the
real mid-turn loss because only 1 of their 478 compactions happened mid-turn.

## A classifier

Earlier sections use one β and one threshold for all work. In practice β varies,
since some tasks lean heavily on history while others need only a summary.

A classifier that separates those kinds of work can compact each at its own most
efficient threshold. At turn ends once context reaches 259k, sparkjoy asks the
model for the upcoming work's β and compacts when that β falls below the
prompt's cutoff, which matches reaching X\*(β) ([β at a turn
end](#β-at-a-turn-end)). A wrong β compacts the work at the threshold for the
predicted β. Each check reads the context as one request, and every saving below
is net of check costs. Below, this classifier is compared against the most
efficient single threshold, the full window, and Claude Code's 400K default.

The gain depends on how widely β varies and how often the classifier is right.
Neither is measured in my sessions yet, so the charts and tables below sweep
both ([What the model needs measured](#what-the-model-needs-measured)).

### Work that differs in β

Here the classifier labels each stretch of work as either high-β (β₁, where a
larger context helps a lot) or low-β (β₀, where it helps only a little), and the
session compacts it at the most efficient threshold of its assigned label.
Letting $`s_k`$ be the share of work of kind k, $`q_k`$ the share of it the
classifier names as β₁, $`J_k`$ its cost per unit of work at its own β (from
[Cost and context](#cost-and-context)), and $`J^q_k`$ the same with the cost of
sparkjoy's checks from where it starts checking, the classifier's cost per unit
of work is

```math
J_\text{classifier} = \sum_k q_k\,s_k\,J^q_k\big(X^*(\beta_1)\big) + \sum_k (1 - q_k)\,s_k\,J^q_k\big(X^*(\beta_0)\big)
```

compared with $`J_\text{full} = \sum_k s_k\,J_k(965\text{k})`$ under the full
window, which the most efficient single threshold,
$`J_\text{single} = \min_X \sum_k s_k\,J_k(X)`$, never exceeds. Below, the
classifier has equal accuracy on both kinds. The chart plots accuracy as a share
of a perfect classifier's mutual information with the true β. A classifier right
9 times in 10 carries about half of that information, and one right 99 times in
100 carries about 90%.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-voi-dark/b3cf6a8fc738.svg">
  <img alt="Classifier savings against the full window, net of check costs, against accuracy as a share of a perfect classifier's mutual information, for 50% of work at β = 1, 25% at β = 2, and 10% at β = 5, with the rest at β = 0. Each stretch compacts at the most efficient threshold of its assigned β. With no information, the lines start at losses of 11%, 85% and 4,499%, the last two below the bottom of the chart, since half the high-β work compacts starting at 259k. A perfect classifier saves 15%, 22% and 25%. The β = 1 line crosses 0 early, β = 2 crosses near half the information, and β = 5 enters only past 90% and crosses 0 near the right edge." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-voi-light/1d2fc0cce73b.svg">
</picture>

Each curve represents a mix with mean β = 0.5 (the base case), where one share
has the labeled β and the rest has β = 0. Because sparkjoy trusts the given β,
mistakes cost most when true β is high. With no information, following the
classifier loses 11%, 85% and 4,499% against the full window. The table adds a second
base case where work differs (mean β = 0.5), with three quarters of work at
β = 0.25 (small gain from context) and one quarter at β = 1.25 (large gain).

| Mix                                                                | Most efficient single threshold | Single-threshold savings | Perfect classifier | 90% accurate classifier | Accuracy needed to beat single threshold |
| ------------------------------------------------------------------ | ------------------------------- | ------------------------ | ------------------ | ----------------------- | ---------------------------------------- |
| 50% at β = 1                                                       | 667k                            | 2.4%                     | 14.5%              | 9.4%                    | 76%                                      |
| 25% at β = 2                                                       | The full window                 | 0                        | 22.0%              | 0.7%                    | 90%                                      |
| 10% at β = 5 (work that stalls without its history)                | The full window                 | 0                        | 25.4%              | −879.5%                 | 99.7%                                    |
| 75% at β = 0.25 and 25% at β = 1.25 (base case where work differs) | 643k                            | 3.3%                     | 18.1%              | 13.0%                   | 71%                                      |

The [replay](#a-replay-of-my-sessions) below applies this classifier to the base
case where work differs (assigning each kind in 5-turn stretches by default,
assuming no detail is lost on compaction). It labels each turn and compacts
after any request past the turn-end rule's threshold for that label, or past the
idle rule's threshold when idle ([Idle sessions](#idle-sessions)). Separate rows
test compacting only at turn ends ([Mid-turn or at a turn
end](#mid-turn-or-at-a-turn-end)) and using the replay's own most efficient
thresholds. Values are extra work per dollar against the full window and Claude
Code's 400K default, without idle compaction (agent view) and with it
(terminal):

| Policy                                                  | Thresholds (β = 0.25, β = 1.25) | Idle thresholds    | Full window | Full window + idle | 400K default | 400K default + idle |
| ------------------------------------------------------- | ------------------------------- | ------------------ | ----------- | ------------------ | ------------ | ------------------- |
| Compact after any request once sparkjoy starts checking | 259k for both                   | 164k for both      | −14.8%      | −20.4%             | −11.1%       | −12.9%              |
| Every β right (base case)                               | 296k and the full window        | 171k and 826k      | 18.0%       | 10.2%              | 23.1%        | 20.6%               |
| β right 9 times in 10                                   | 296k and the full window        | 171k and 826k      | 14.7%       | 7.2%               | 19.8%        | 17.3%               |
| Every β right, 20-turn stretches                        | 296k and the full window        | 171k and 826k      | 20.5%       | 12.8%              | 25.9%        | 23.3%               |
| Every β right, compacting only at turn ends             | 296k and the full window        | 171k and 826k      | 13.9%       | 6.4%               | 18.9%        | 16.4%               |
| Every β right, the replay's most efficient thresholds   | 340k and the full window        | 190k and 900k      | 18.4%       | 10.7%              | 23.7%        | 21.1%               |
| Claude Code's 400K default                              | 367k, after any request         | 200k in a terminal | −4.2%       | −8.6%              |              |                     |

On this mix, the 400K default gets 4% to 9% less work per dollar than the
full window because it compacts β = 1.25 work at 367k, well below its most
efficient threshold. Compacting all work from where sparkjoy starts checking does
worse still, cutting β = 1.25 work starting at 259k.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-accuracy-dark/3034f478b67a.svg">
  <img alt="Extra work per dollar where work differs, against how often the model predicts the next turn's β correctly from 50% to 100%, compacting each kind by the prompt rule for its predicted β. Each line is the mean of the replays without and with Claude Code's idle compaction, with its band spanning both. Against the 400K default it rises from 3.7% at 50% to 21.9% at 100%; against the full window, from −3.0% to 14.1%." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-accuracy-light/4e9cce1f7f4c.svg">
</picture>

Sweeping classifier accuracy from 100% down to a 50% coin flip with the prompt's
thresholds, a classifier right 9 times in 10 gets 17% to 20% more work per
dollar than the 400K default and 7% to 15% more than the full window. At 50%,
a coin flip carries no signal and compacts half of high-β work starting at
296k. That still gets 3% to 5% more work per dollar than the 400K
default, which compacts all high-β work at 367k. Against the full window it gets
6% less to about as much.

### What the model needs measured

| Model input                         | Status in measured sessions                                                                                                                                                                                  |
| ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| How widely β varies across work     | Not measured. Continuing the same task once after compaction and once with full context, then comparing pairs, would measure it.                                                                             |
| Extra loss of a mid-turn compaction | Not measured, since only 1 of my sessions' 478 compactions was mid-turn. The replays omit any penalty for it, so compacting after any request (the 400K default) comes out better than it would in practice. |
| How often the classifier is right   | Not measured. Grading sparkjoy's verdicts against later turns (such as whether post-compaction turns re-read dropped files) would measure it.                                                                |

## β at a turn end

At each turn end, sparkjoy asks the model for the upcoming work's β (the
exponent from [Cost and context](#cost-and-context)) and states a cutoff T(x).
Compacting now at context x costs less per unit of work than any later
compaction when the work's β is below T(x). Because compacting at x becomes
cheapest once x reaches X\*(β), T(x) is the inverse of X\*(β). sparkjoy compacts
when the model's estimated β is below T(x). For my sessions:

| Context | Compact below β of |
| ------- | ------------------ |
| 300k    | 0.27               |
| 350k    | 0.44               |
| 400k    | 0.53               |
| 500k    | 0.64               |
| 600k    | 0.70               |
| 700k    | 0.74               |
| 850k    | 0.78               |
| 965k    | 0.81               |

Below X\*(0) (259k), T(x) is 0 because compacting later always costs less per
unit of work regardless of β, so sparkjoy starts checking turn ends there. At
β = 0.81 and above, X\*(β) hits the end of the window, so no turn end compacts
work with a β that high.

The model prices tokens and request effectiveness, omitting the cost of
mistakes. If a summary drops a decision or the state of a fix that the work ahead needs,
the next turn can
make a wrong edit or return a bad result. So sparkjoy's prompt tells the model
that a significant chance of such a mistake puts β above 1 (past any turn-end
cutoff), while unused context from earlier tasks lowers β ([The
prompt](../README.md#the-prompt)).

T(x) comes from the steady-state model, where every cycle runs whole from K to
X. In the [replay](#a-replay-of-my-sessions), long turns overshoot their
threshold before ending and sessions can end before compacting, pulling the
single-β turn-end threshold down to 280k at β = 0.5 (against X\*(0.5) of
380k). When work differs, the steady-state rule nearly matches the replay's
best. Compacting only at turn ends, the replay's most efficient thresholds
(290k and the full window at turn ends; 200k and 880k when idle) beat the rule by at most 0.2
percentage points of work per dollar. So sparkjoy uses the steady-state cutoff,
which needs only fitted parameters and avoids replaying the user's sessions.

T(x) uses my parameters by default, or those `/sparkjoy report` fits to yours.
The `compact_bias` setting scales each compaction's counted cost by 2^(−bias/2),
so every two steps halve it: a bias of 2 counts it at half its cost, 4 at a
quarter and −2 at twice. Positive bias raises T(x) and negative bias lowers it. With my
figures, each step from −1 to 1 moves T(x) by 0.02 to 0.10 between
350k and 600k.

## A replay of my sessions

The replay reruns my recorded sessions under each policy, keeping every logged
request and moving only the compactions.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-threshold-dark/3df288a2badd.svg">
  <img alt="Most efficient threshold against β from 0 to 1, with 90% bands. The steady-state model, compacting after any request (grey), rises from 259k at β = 0 to 380k at 0.5, crosses 400k at 0.53, and hits 965k (window end) starting at 0.81. The replay's turn-end threshold (black) stays lower: 210k from β = 0 to 0.15, 220k from 0.2 to 0.3, 260k at 0.35, 280k from 0.4 to 0.5, 310k at 0.55, 400k from 0.6 to 0.65, 460k at 0.7, 540k at 0.75, 620k at 0.8, 860k from 0.85 to 0.9, then 890k from 0.95 to 1. Vertical and horizontal lines mark β = 0.5 and 259k (where sparkjoy starts checking turn ends)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-threshold-light/e390bde2568d.svg">
</picture>

Both rows below use β = 0.5 with no idle compaction, measured against the full
window without Claude Code's idle compaction.

| Model                                          | Most efficient threshold | Savings |
| ---------------------------------------------- | ------------------------ | ------- |
| Cost and context, compacting after any request | 380k                     | 13.8%   |
| Replay, compacting only at turn ends           | 280k                     | 11.6%   |

The replay's threshold sits lower because long turns can overshoot it before
ending, and its savings are smaller because sessions often end before filling
the window. Both models assume compaction drops no needed detail. The replay
compacts unconditionally at every turn end past the threshold, whereas sparkjoy
checks at each turn end and compacts only when the model says to.

### Where sparkjoy starts asking

sparkjoy starts checking turn ends where T(x) first rises above 0 (259k for my
sessions), the lowest context size where compacting can lower cost per unit of
work. It checks idle sessions starting at 164k (where [Idle
sessions](#idle-sessions) first compacts) and lets the model decide on each one
past that size. In the replay below, each pair of starts compacts
unconditionally at every turn end and idle session past those sizes:

| Policy (at β = 0.5)                                                                | Savings without Claude Code's idle compaction | Savings with it |
| ---------------------------------------------------------------------------------- | --------------------------------------------- | --------------- |
| Turn ends at or above 259k, idle sessions at or above 164k (where sparkjoy starts) | 11.8%                                         | 3.1%            |
| Turn ends at or above 350k, idle sessions at or above 164k (most efficient)        | 12.5%                                         | 3.9%            |

Compacting idle sessions captures much of the savings of a lower turn-end
threshold. With idle checks starting at 164k, any turn-end start tested
from 259k to 550k lands within 1 percentage point of the most efficient pair.
All savings above include the cost of checking at every turn end and idle
session past those thresholds.

With parameters fitted to the 5-minute cache (where the cache lapses after half
of all turn ends), compacting turn ends at or above 231k (sparkjoy's start
there) saves 18.8%. Adding idle checks after 4 minutes from 155k
raises that to 20.0%.

## Parameter values

<details>
<summary>My sessions' parameter values and sources</summary>

| Parameter                                            | Value                       | Source                                                                                                                                                                                                                                                                                                                                                                             |
| ---------------------------------------------------- | --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| K, context after a compaction                        | 139k                        | Measured[^sessions] (90% interval: 135–142k): 128k tokens on the first request after compaction plus 11k of files re-read over the next few requests.                                                                                                                                                                                                                              |
| g, context growth per request                        | 1,627                       | Measured (1,585–1,667): mean growth per request, excluding the first few requests after compaction because K already counts the files they re-read.                                                                                                                                                                                                                                |
| P, system prompt and tools                           | 33.5k                       | Measured (33.3–33.5k).                                                                                                                                                                                                                                                                                                                                                             |
| h, average per-request cost per context token        | 1.11                        | Measured (1.09–1.12): cache reads blended with lapse rewrites across requests, excluding lapses on the first request after compaction. Most lapses occurred within the 1-hour lifetime, showing invalidation before expiry.                                                                                                                                                        |
| N, output of the compaction request                  | 6.4k                        | Measured (6.3–6.6k from resampling sessions): median 11.9k-character summaries at 0.54 output tokens per character, because the request first generates an analysis that Claude Code drops, and the text runs about 2.5 characters per token. Across 13 compaction requests rebuilt for the evals, that ratio had a 90% interval of 0.49–0.59 (N of 5.8–7.0k); none used thinking. |
| w, price of a cache write                            | 40 cached reads             | List price for the 1-hour cache; 25 cached reads for the 5-minute cache.                                                                                                                                                                                                                                                                                                           |
| o, price of an output token                          | 100 cached reads            | List price.                                                                                                                                                                                                                                                                                                                                                                        |
| β, context-effectiveness exponent                    | 0.5                         | Assumed, since no session measures it; 250k is half as effective as 1M.                                                                                                                                                                                                                                                                                                            |
| ℓ, share of idle checks followed by a cache write    | 57%                         | Measured (51–63%): share of the 198 idle turn ends (at context size K or larger) where the next request came after the renewed cache lapsed. On the 5-minute cache, 76%.                                                                                                                                                                                                           |
| e, share of idle checks after which the session ends | 7%                          | Measured (4–10%): share of those same 198 idle turn ends where no further request came. On the 5-minute cache, 2%.                                                                                                                                                                                                                                                                 |
| c₀, fixed cost of a request                          | 131k cached reads (\$0.026) | Derived.                                                                                                                                                                                                                                                                                                                                                                           |
| F₀, fixed cost of a compaction                       | 4.75M cached reads (\$0.95) | Derived.                                                                                                                                                                                                                                                                                                                                                                           |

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

Prices are for the 1-hour cache. All other sections use Opus 5.5.

</details>

## Fitting it to your sessions

`/sparkjoy report` fits this model to your sessions from the last 14 days. Its
Thresholds section shows your starting points, where T(x) rises above 0 at turn
ends and where your ℓ and e first make compacting an idle session cheaper than
keeping it. From then on, sparkjoy starts checking there and plugs your measured
parameters into its prompt calculations instead of mine. Fitting requires some
compactions to measure K and N, plus some idle sessions at context size K or
larger to measure ℓ and e.

## Questions about the model

<details>
<summary>Has anyone modeled this before?</summary>

The closest cost model is [Cheng's](https://doi.org/10.5281/zenodo.21236704)
(July 2026), which frames restarting a prompt-cached session as an economic
order quantity and ski-rental problem, pricing the rebuild at the cache-write
rate. Both Cheng's model and the closest cost rule,
[Nadir's](https://getnadir.com/blog/mask-dont-summarize-agent-context-cache-cost/),
assume a request gets the same work done at any context size. The closest empirical studies
(August to October 2026) sweep compaction thresholds on benchmarks ([Satish et
al.](https://arxiv.org/abs/2609.32961), [Nguyen et
al.](https://arxiv.org/abs/2609.26779)) or measure details compaction drops
([Salle et al.](https://arxiv.org/abs/2610.31778),
[Liu](https://arxiv.org/abs/2608.16370)); Salle et al. also find similar
accuracy from 160k to 380k. None of them model effectiveness as a function of
context size or limit compaction to turn ends.

</details>

<details>
<summary>Why a power law?</summary>

A power law has one parameter with a plain meaning: doubling context always multiplies
effectiveness by $`2^\beta`$ regardless of starting size. Because J evaluates η
only between about 150k and 965k (fewer than three doublings), a saturating
curve that levels off once context holds what the work needs would serve just as well
over that range. The two forms differ on whether doubling context from 400k to
800k helps an agent as much as doubling from 100k to 200k. Under a power law, both
help by the same factor; under a saturating form, the later doubling helps less.
For comparison, a logarithmic curve η = ln(x / 45k) gives a request at 150k the
same relative effectiveness (versus 1M) as β = 0.5 and puts the most efficient
threshold at 404k (saving 16.1% against the full window), compared with 380k
(saving 13.8%) under the power law.

</details>

<details>
<summary>What would put the most efficient threshold near 700k?</summary>

A request at 700k costs about \$0.18 versus about \$0.06 at 150k, so compacting
there recovers its \$1.09 cost within 9 requests, fewer than a median turn's 11
requests. The most efficient threshold reaches 700k only if post-compaction
requests get much less done, and even then compacting at 700k barely beats the
full window. At β = 0.75, which puts the threshold there, a request right after
compaction gets 23% as much done as one at 1M, and compacting at 700k gets 0.8%
more work per dollar than the full window.

</details>

[^sessions]:
    My 163 sessions from November 18 to 22, 2026, all on the 1-hour cache. Every
    figure here comes from them except those from the 13 compaction requests
    rebuilt for the evals, in N's row of the parameter table, and measured
    parameters carry 90% intervals from resampling sessions.
    [`model/docs.py`](../model/docs.py) writes them all to
    [`docs/figures.json`](../docs/figures.json). Costs use Opus 5.5's 1-hour
    cache list prices unless a figure specifies the 5-minute cache. Formulas
    measure costs in cached reads (the price of reading one token from the
    prompt cache, \$0.20 per million tokens on Opus 5.5; [Prices by
    model](#prices-by-model) lists other models). Replayed with sparkjoy's live
    verdicts, the sessions cost within 3% of what their transcripts log. On a
    subscription, the same tokens count against usage limits instead of a direct
    bill.

[^idle]:
    Claude Code's idle compaction compacts conversations of 200k tokens or more
    just before the 1-hour prompt cache expires. It runs only in interactive
    sessions in a terminal, VS Code's chat panel, or the desktop app's Code tab,
    while
    [`idleCompaction`](https://code.claude.com/docs/en/settings-reference#idlecompaction)
    is enabled (the default). It does not run in sessions started with
    `claude --bg` or from agent view (`claude agents`)
    ([#103866](https://github.com/anthropics/claude-code/issues/103866)). 144 of
    my 163 sessions ran in agent view. sparkjoy replaces idle compaction with
    its own idle check, so enabling idle compaction in the replays changes only
    the baselines without sparkjoy.

[^parts]:
    Every component except the context read is measured across the 67,388
    requests in my sessions. The post-compaction cache write is split by how
    many characters each source contributed to the first request after each of
    the 478 compactions and to the requests following it, converted at
    characters per token fitted to logged usage (`model/context.py`).
