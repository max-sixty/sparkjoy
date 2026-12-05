# Cost model

This model tracks how a compaction policy affects session cost and request
effectiveness, derives sparkjoy's compaction thresholds, and compares sparkjoy
against Claude Code's full 1M window (default until December 2026) and its 400K
default since. Unless a figure names the 400K default, it is relative to the
full 1M window.

## The models

The model builds in steps, from a closed-form cost formula to a replay of
recorded sessions:

- **[Results for my sessions](#results-for-my-sessions):** Headline replay
  comparison of sparkjoy, the 400K default, and the full 1M window.
- **[Costs](#costs) & [Cost alone](#cost-alone):** Assumes every request gets
  the same amount done and context grows steadily, giving a closed-form most
  efficient threshold `X*(0)`.
- **[Cost and context](#cost-and-context):** Adds power-law request
  effectiveness `η(x) = (x / 1M)^β`, giving the most efficient threshold
  `X*(β)` and the turn-end `β` threshold sparkjoy puts in its prompt.
- **[Idle sessions](#idle-sessions) & [Mid-turn or at a turn end](#mid-turn-or-at-a-turn-end):**
  Adds prompt-cache expiry on idle sessions and the restriction to compact only
  at turn ends.
- **[A classifier](#a-classifier):** Lets `β` vary across turns, comparing a
  classifier that compacts each stretch of work at the threshold of the `β` it
  names against single-threshold policies.
- **[A replay of my sessions](#a-replay-of-my-sessions):** Replays logged
  requests directly to capture uneven growth, long turns, cache lapses, and
  sessions that end early, followed by measured parameter values and other
  models' rates.

## Results for my sessions

Replaying my 163 sessions from November 18 to 22, 2026 on Opus 5.5[^sessions]
keeps every logged request and moves only the compactions. In the [base case
where work differs](#work-that-differs-in-β), a quarter of turns need a large
context (`β = 1.25`) and three quarters gain little from it (`β = 0.25`):

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-dark/d2b2248545a5.svg">
  <img alt="Work done against cost in agent view, each as a share of the full window's, in the cost model's base case where work differs. The full 1M window sits at 100% of both, on a diagonal of equal work per dollar, with an arrow pointing away from it toward more efficient. The 400K default sits below the diagonal, with 4% less work per dollar than the full window. sparkjoy sits above it, with 23% more work per dollar than the 400K default and 18% more than the full window." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-light/9bc689744086.svg">
</picture>

Claude Code compacts both kinds of work at the same size. If the model gives
every turn's `β` right, sparkjoy compacts each kind where its questions say to:
routine turns from 296k, or 171k when idle, and context-heavy turns only at the
end of the window, or from 826k when idle. Because each replay serves the same
requests, session length is identical across policies; only compaction frequency
and context size change. In background and agent-view sessions (where Claude
Code's built-in idle compaction does not run[^idle]), with cost and work
relative to the full 1M window:

|                                        | sparkjoy | 400K default | Full 1M window |
| -------------------------------------- | -------- | ------------ | -------------- |
| Requests per compaction                | 122      | 169          | 949            |
| Mean context, all requests             | 258k     | 244k         | 472k           |
| Mean context, routine turns (`β=0.25`) | 210k     | 245k         | 474k           |
| Mean context, heavy turns (`β=1.25`)   | 409k     | 244k         | 466k           |
| Cost                                   | 67%      | 65%          | 100%           |
| Work per request                       | 79%      | 62%          | 100%           |
| Work per dollar                        | 118%     | 96%          | 100%           |

sparkjoy costs nearly the same as the 400K default (67% vs. 65% of 1M) while
keeping context-heavy turns close to the full 1M window (409k vs. 466k), getting
23% more work per dollar than the 400K default and 18% more than the full 1M
window. In terminal sessions, where Claude Code's idle compaction runs, both
baselines compact more often (every 353 requests on the full window, 142 on
400K), and sparkjoy's lead falls to 21% over the 400K default and 10% over the
full window (79% cost and 87% work per request vs. 74% cost and 67% work for
400K).

The replays above differ from sparkjoy in two ways:

- Turn-boundary timing: the idealized classifier replays allow compaction after
  any request, whereas sparkjoy compacts only between turns. Restricted to turn
  ends, the classifier gets about 3.5% less work per dollar. The replays count
  nothing for what a mid-turn compaction loses, so the real gap is smaller
  ([Mid-turn or at a turn end](#mid-turn-or-at-a-turn-end)).
- Recorded transcripts as actually run: pricing the 163 sessions with sparkjoy's
  actual historical verdicts (rather than a 100%-accurate classifier) saved 30%
  vs. the full 1M window (90% interval: 28%–32%) and cost 8% more than the 400K
  default (90% interval: 6%–10%), while cutting mid-turn compactions to 1 (from
  386). In terminal replays with idle compaction, actual runs saved 18% vs. the
  full window and cost 11% more than 400K. Among the costliest quarter of
  sessions, eight in ten saved 16%–43% against 1M and ranged from 3% less to 31%
  more than 400K.

If every request gains alike from a larger context (`β = 0.5`), a classifier has
no differences to exploit: sparkjoy judging every turn right gets 1% less to 2%
more work per dollar than the 400K default, and sparkjoy as it ran gets 1% to 4%
less.

## Costs

The analytical models treat a session as repeating cycles: after each
compaction, context starts at `K` and grows by `g` tokens per request until the
next compaction at `X`. All costs are expressed in cached reads (the price of
reading one cached token, \$0.20 per million tokens on Opus 5.5).

<details>
<summary>Model symbols</summary>

**Variables**

| Symbol | Definition                                                                                            |
| ------ | ----------------------------------------------------------------------------------------------------- |
| `x`    | Context size of a request, in tokens. Over each cycle between compactions, `x` grows from `K` to `X`. |
| `X`    | Context size at which the session compacts, in tokens.                                                |

**Functions**

| Symbol | Definition                                                                                                                               |
| ------ | ---------------------------------------------------------------------------------------------------------------------------------------- |
| `c(x)` | Cost of a request at context size `x`, in cached reads: $`c(x) = h\,x + c_0`$.                                                           |
| `F(X)` | Cost of compacting at context size `X`, in cached reads: $`F(X) = F_0 + X`$.                                                             |
| `η(x)` | Effectiveness of a request at context size `x` relative to a full 1M window: $`\eta(x) = (x / 1\text{M})^\beta`$.                        |
| `J(X)` | Cost per unit of effectiveness when compacting at `X`: total cycle cost (requests plus compaction) divided by total cycle effectiveness. |

**Parameters**

| Symbol | Definition                                                                                                                                                                                  |
| ------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `K`    | Post-compaction context size (tokens): first request after compaction (system prompt, tools, instructions, summary, recent messages, re-attached files) plus files re-read right afterward. |
| `g`    | Context growth per request (tokens) from tool results, read files, and output.                                                                                                              |
| `P`    | System prompt and tools (tokens), kept in a cross-session cache so compaction does not rewrite them.                                                                                        |
| `N`    | Output of the compaction request (tokens): an analysis (dropped by Claude Code) plus the summary.                                                                                           |
| `w`    | Price of writing one token to the cache, in cached reads.                                                                                                                                   |
| `o`    | Price of one output token, in cached reads.                                                                                                                                                 |
| `β`    | Elasticity of request effectiveness with respect to context size: doubling context multiplies effectiveness by $`2^\beta`$.                                                                 |
| `h`    | Average per-request cost of holding one token in context (cached reads), blending normal reads (1) with cache-lapse rewrites (`w`).                                                         |
| `c₀`   | Fixed per-request cost (cached reads): output, uncached input, and cache write for `g` new tokens, minus `(h − 1)(P + g)` to avoid charging lapses on `P` or double-counting `g`.           |
| `F₀`   | Fixed compaction cost (cached reads): compaction output plus cache-write premium for `K − P` rebuilt tokens, $`F_0 = oN + (w - 1)(K - P)`$.                                                 |
| `ℓ`    | Share of idle questions followed by a user return after the renewed cache has lapsed, causing a cache write.                                                                                |
| `e`    | Share of idle questions after which the session ends with no further requests.                                                                                                              |

**Result**

| Symbol  | Definition                                                                                                                  |
| ------- | --------------------------------------------------------------------------------------------------------------------------- |
| `X*(β)` | Most efficient threshold (tokens) minimizing `J` at a given `β`. `X*(0)` minimizes raw token cost alone.                    |
| `β*(x)` | Turn-end `β` threshold at context `x`: compacting at `x` beats any later compaction when `β < β*(x)` (the inverse of `X*`). |
| `V(x)`  | Value of keeping the context at `x` over compacting there, in cached reads (0 from `X*(β)` onward).                         |

</details>

A request at context `x` costs

```math
c(x) = h\,x + c_0
```

where `h` blends normal cache reads (1 cached read/token) with occasional
cache-lapse rewrites (`w` cached reads/token on everything except the shared
`P`-token system prompt and tools). A lapse on the first request after
compaction adds nothing to `h`, because compaction already prices that write.

A warm compaction at context `X` reads all `X` tokens, writes `N` output tokens
at `o` cached reads each, and forces subsequent requests to write the rebuilt
`K − P` tokens to the cache:

```math
F(X) = F_0 + X, \qquad F_0 = o\,N + (w - 1)(K - P)
```

Measured values from my sessions are in [Parameter values](#parameter-values).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-dark/ae73a93a6b07.svg">
  <img alt="Eight panels, two rows by four columns, in symbols without figures. Columns: compact early, compact at X*(0), compact late, and the full window, where the session compacts at the window's end. Top row, the context: a sawtooth rising from K to the column's X and dropping back to K, with many short teeth when compacting early and one long tooth under the full window. Bottom row, cost per request: the request's own cost, rising with the context, with its share of the compaction ending its cycle on top, thick when compacting early and thin when late. A line marks each column's mean cost per request, lowest at X*(0)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-light/fc633d9d0e73.svg">
</picture>

### What a request and a compaction cost

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-dark/1c807e1b5ea9.svg">
  <img alt="Two panels against the context x, from 0 to 965k, in dollars; parts named in orange are fitted to the sessions. Top, a request's cost by part with the cache warm, the fixed parts at the bottom: output and uncached input, and the cache write of the new tokens, about $0.027 together; above them the cache read of the context, the only part that grows; $0.055 in all at 139k and $0.167 at 700k. Bottom, F(x), a compaction's cost by part, about $1 at any context: the compaction request's output, $0.13; the cache write of the context after it, $0.82, in three bands by source, the summary and the rest of the context $0.17, files re-attached or read again $0.12, and skills, instructions and memory $0.52; and the cache read of the context, the only part that grows; $1.09 at 700k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-light/0974f7cb0870.svg">
</picture>

A warm compaction costs about \$1 regardless of context size[^parts] (\$1.14
even at 965k). Generating the ~5k-token summary accounts for only \$0.13 of that;
most of the cost (\$0.82) is the cache write on the next request rebuilding
reloaded files, skills, instructions, and memory.

Once the prompt cache lapses, compacting must first rewrite the full context to
the cache. At 500k tokens, compaction jumps from \$1.05 to \$4.69 (and to \$8.41
at 965k), which is why sparkjoy checks idle sessions before their cache expires
([Idle sessions](#idle-sessions)):

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-dark/4b771cce043d.svg">
  <img alt="A compaction's cost by part after the prompt cache lapses, against the context x, from 0 to 965k, in dollars; parts named in orange are fitted to the sessions. At the bottom, as in the chart of F(x) above, the compaction request's output and the cache write of the context after it, in three bands, about $0.95 together at any context. Above them, the cache write of the context after a lapse grows with the context, and the cache read of the context lies on top. In all, $2.29 at 200k against $0.99 while the cache holds the context, $4.69 at 500k against $1.05, and about $8.41 at 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-light/3d218260be83.svg">
</picture>

Larger contexts recover a compaction's cost in fewer requests: compacting at
700k cuts 561k tokens from every later request and breaks even in 9 requests, versus
18 requests at 400k and 73 requests at 200k:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-payback-dark/488cb82af32a.svg">
  <img alt="Later requests until a compaction pays for itself, against the context it compacts. The curve falls steeply from above 100 just past 139k, the context after a compaction, to 73 requests at 200k, where each later request reads 61k less, 18 at 400k, reading 261k less, and 9 at 700k, reading 561k less, then flattens toward 6 near 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-payback-light/9eaf54ad005c.svg">
</picture>

## Cost alone

Compacting late means reading a large context repeatedly; compacting early means
paying for more compactions. Average cost per request over a cycle is minimized
where it equals the marginal cost of running one more request before compacting
(Harris's economic order quantity model), giving a closed-form threshold `X*(0)`:

```math
X^*(0) = K + \sqrt{\frac{2g\,(F_0 + K)}{h}}
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-dark/0c6a745c962b.svg">
  <img alt="Cost per request against the compaction threshold X, in symbols without figures. The average, a request's cost with its share of the compaction included, falls steeply from just above K to its minimum at X*(0), then rises slowly to the full window near its end, where a hollow dot marks it. The marginal cost, a straight grey line from K, rises through the minimum, where a filled dot labelled min(cost) at X*(0) marks the crossing." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-light/2e22dc540187.svg">
</picture>

For my sessions, `X*(0)` is 259k tokens (90% interval: 253k–263k):

```math
X^*(0) = 138.7\text{k} + \sqrt{\frac{2 \cdot 1627 \cdot (4.75\text{M} +
138.7\text{k})}{1.107}} = 138.7\text{k} + 119.9\text{k} = 259\text{k}
```

Compacting at 259k cuts average cost per request (including compaction) from
\$0.151 under the full 1M window to \$0.084.

## Cost and context

Let `η(x)` be a request's effectiveness at context size `x`. If larger contexts
make requests more effective, compacting also reduces productivity on the
smaller-context requests afterward. The most efficient threshold then minimizes
`J`, the cycle's cost per unit of effectiveness:

```math
J(X) = \frac{g\,F(X) + \int_K^X c(x)\,dx}{\int_K^X \eta(x)\,dx}
```

`J` reaches its minimum at `X*(β)`, where the marginal cost per unit of work
from one extra request (its cost `c(X)` plus the `g` tokens it adds to the
compaction read) equals the cycle average:

```math
\frac{c(X^*) + g}{\eta(X^*)} = J(X^*)
```

The model uses a power law normalized to 1 at the full 1M window, so doubling
context multiplies effectiveness by $`2^\beta`$:

```math
\eta(x) = \left(\frac{x}{1\text{M}}\right)^\beta
```

Higher `β` represents work that builds continuously on earlier history, such as
an evolving design across many turns; lower `β` represents work that needs only
a summary. At `β = 0`, every request is equally effective and `J` reduces to
[Cost alone](#cost-alone) (`X*(0) = 259k`). Because transcripts do not directly
measure `β`, single-`β` comparisons use a base case of `β = 0.5` (250k is half
as effective as 1M), and [Sensitivity](#sensitivity) sweeps across `β`.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-dark/079c9517a0c6.svg">
  <img alt="Effectiveness η(x), relative to a request at 1M, against the context x, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker. β = 0 is flat at 100%; the others rise from 0 to 100% at 1M, β = 1 in a straight line." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-light/72f3930e9a05.svg">
</picture>

Because `η` depends only on context size, the model treats a request right after
compaction (at `K`) as having the same effectiveness as an uncompacted request
at `K`. When a summary preserves everything the next turn needs, compacting
saves more than modeled; when a summary drops critical context, the agent
re-reads files, makes mistakes, or draws corrections that the power law does not
explicitly price.

### The β threshold at a turn end

Inverting `X*(β)` gives `β*(x)`: the largest `β` for which compacting at a turn
end with context `x` costs no more per unit of work than any later compaction up
to the window limit. Below `X*(0)`, 259k for my sessions, `β*(x)` is 0. Even
work that gains nothing from a larger context costs less per unit of work if the
session waits until 259k to compact, so sparkjoy asks nothing below there. Above
259k, `β*(x)` rises with context:

| Context | Compact when `β` is below |
| ------- | ------------------------- |
| 259k    | 0.00                      |
| 380k    | 0.50                      |
| 500k    | 0.64                      |
| 853k    | 0.78                      |
| 965k    | 0.81                      |

At each turn end past `X*(0)`, sparkjoy asks the session's model to estimate `β`
for the upcoming work and states `β*(x)` as the decision rule
([The prompt](../README.md#the-prompt)). Because the power law prices lost
context only as slower progress rather than outright mistakes, the prompt tells
the model to set `β > 1` whenever compacting risks a substantive error.

The `compact_bias` setting scales the modeled compaction cost by
`2^(−bias / 2)`: every two steps halve it (a bias of `2` counts compaction at
half its cost, `4` at a quarter, and `-2` at twice), shifting `β*(x)` up for
positive bias and down for negative bias. With my figures, each step from `-1`
to `1` moves `β*(x)` by 0.02 to 0.10 between 350k and 600k.

`β*(x)` comes from the steady state, where every cycle runs whole from `K` to
`X`. In the [replay](#a-replay-of-my-sessions), long turns overshoot their
threshold before ending and sessions can end before compacting, so at a single
`β` the replay's most efficient turn-end threshold is lower: 280k at `β = 0.5`,
against `X*(0.5)` of 380k. Where work differs, the rule comes close to the
replay's best: compacting only at turn ends, the replay's most efficient
thresholds (290k and the full window at turn ends, 200k and 880k in idle
sessions) get at most 0.2 points more work per dollar than the rule's. So
sparkjoy states the steady-state threshold, which needs only the fitted
parameters, not a replay of the user's sessions.

### Cost at each threshold

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-dark/ae5c48b07ea8.svg">
  <img alt="Two panels against the compaction threshold from 139k to 965k, each relative to the full window, where the session compacts at its end, 965k. Top, a request's cost and its effectiveness, each averaged over a cycle. The cost, its share of the compaction included, is the same at any β: it falls steeply from 139k to its lowest, 56% at 259k, and rises to 100% at 965k. The effectiveness, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker, is flat at 100% for β = 0, and for the others rises from 72%, 52% and 25% at 139k to 100% at 965k. The cost line drops below the lines for β of 0, 0.25 and 0.5 at 157k, 171k and 213k and stays below them to 965k, and it is above the line for β = 1 everywhere. Bottom, their ratio, cost per unit of effectiveness, for the same β. The first three fall steeply from 139k to a minimum and rise to 100% at 965k; dots mark the minima: 55.6% at 259k for β = 0, 69.9% at 295k for 0.25 and 86.2% at 380k for 0.5. β = 1 stays above 100% and falls to it at 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-light/ce1a043f57c3.svg">
</picture>

At `β = 0.5`, `X*(0.5)` is 380k tokens (90% interval: 372k–386k), cutting cost
per unit of work by 13.8% versus the full 1M window. The curve is flat near the
minimum: any threshold from 311k to 476k stays within 1 percentage point of the
most efficient threshold.

### Sensitivity

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-sensitivity-dark/943cd6164a27.svg">
  <img alt="Horizontal bars at β = 0.5, one for each parameter measured in the sessions and one for β, from the most efficient threshold with the parameter halved (open dot) to the threshold with it doubled (filled dot), with a thick segment where the threshold lies across a measured parameter's 90% interval, and a vertical line at the most efficient threshold with every parameter as measured, 380k. β: 295k to 965k, the end of the context window. K: 274k to 582k. g: 300k to 512k. P: 394k to 347k. h, with what it adds to one read halved and doubled: 390k to 362k. N: 373k to 393k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-sensitivity-light/4c3219399277.svg">
</picture>

Across their 90% intervals, the measured parameters shift `X*(0.5)` by at most
10k tokens. `β` dominates: at `β = 0.25` the most efficient threshold drops to
295k, while at `β = 1` no threshold beats the full 1M window.

Across users, `K` varies much more than within my sessions, because personal
instructions and skills account for most of `K − P`. A session with few
instructions or skills
([anthropics/claude-code#87602](https://github.com/anthropics/claude-code/issues/87602))
has `K ≈ 60k–70k` on a 1M window, putting `X*(0.5)` near 270k. That is why
`/sparkjoy report` fits `K` and idle thresholds to each user's own sessions.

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
rule weighs a single idle question against the cycle it interrupts, whose later
work is priced at the rate of a session that otherwise compacts only at its most
efficient threshold.

At β = 0, and where the window doesn't end the cycle short of X\*(0), V(x) is
$`h\,(X^*(0) - x)^2 / 2g`$ below X\*(0): what a cycle loses by compacting that
far short of its most efficient threshold, in the economic order quantity model
of [Cost alone](#cost-alone). A larger β makes keeping worth
more, so compacting an idle session can first be worthwhile where the work gains
nothing from a larger context. For my sessions that is 164k (90% interval:
160–168k), where the cache write that keeping risks and what compacting gives up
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
asked from 259k, compacting every idle session from 164k costs 1.8% less than
compacting none. Of the starts tested every 5k from 140k to 250k, the cheapest
is 150k, and those within about 0.1 points of it run from 140k to 170k. The
replay's sessions vary too much to place the start more finely than that.

In the [base case where work differs](#work-that-differs-in-β), with every β
right, the idle question's rule compacts an idle session from 171k before work
that gains little from a large context, and keeps its context until 826k before
work that gains a lot: the first sizes where the threshold the question states,
to two decimals, lies above the work's β. The table compares it with the
replay's most efficient thresholds, fitted for working sessions as well as idle
ones, and with three simpler idle policies that keep the turn-end rule's
thresholds. Values are extra work done per dollar compared with the full window
and Claude Code's 400K default, without idle compaction (agent view) and with it
(terminal):

| Idle policy                                | Idle thresholds (β = 0.25, β = 1.25) | Full window | Full window + idle | 400K default | 400K default + idle |
| ------------------------------------------ | ------------------------------------ | ----------- | ------------------ | ------------ | ------------------- |
| The idle question's rule                   | 171k and 826k                        | 18.0%       | 10.2%              | 23.1%        | 20.6%               |
| The replay's most efficient thresholds     | 190k and 900k                        | 18.4%       | 10.7%              | 23.7%        | 21.1%               |
| Compact only before work that gains little | 164k and never                       | 17.9%       | 10.2%              | 23.1%        | 20.6%               |
| Never compact                              | Never for both                       | 17.3%       | 9.6%               | 22.4%        | 19.9%               |
| Compact every idle session                 | 164k for both                        | 14.9%       | 7.4%               | 20.0%        | 17.5%               |

The rule gets within about 0.5 points of the replay's most efficient thresholds, which
the replay fits to its own sessions, and which also move the threshold for work
that gains little, applied after any request in this replay, to 340k. Compacting
every idle session gets less than never compacting one, since it cuts the
context that work gaining a lot needs.

## Mid-turn or at a turn end

Without sparkjoy, Claude Code compacts on whichever request crosses the window
limit (~367k on the 400K default, ~965k on 1M), so most compactions fire
mid-turn. sparkjoy checks only at turn ends, letting long turns grow past the
most efficient threshold before ending. Replaying my sessions at `β = 0.5` (with
idle compaction from 164k, against the full 1M window without Claude Code's idle
compaction):

| Policy                                          | Thresholds          | Savings | Mid-turn compactions |
| ----------------------------------------------- | ------------------- | ------- | -------------------- |
| After any request                               | 400k                | 15.1%   | 267                  |
| Only at turn ends                               | 350k                | 12.9%   | 0                    |
| At turn ends, with a backstop after any request | 350k, backstop 400k | 15.1%   | 181                  |

On the heterogeneous-work base case ([Work that differs in β](#work-that-differs-in-β)),
restricting a perfect classifier to turn ends reduces modeled work per dollar by
about 3.5% compared with compacting after any request.

Compacting after any request saves the most in these replays because no turn
grows past its threshold. The replays count nothing for what a mid-turn
compaction loses (when a summary must carry in-progress edits and tool state),
so what compacting mid-turn gains here, the 400K default's included, is the most
it could gain. At a turn end, the work has reached a point the user saw and the
model can judge what comes next. My sessions do not measure mid-turn loss
directly because only 1 of their 478 compactions happened mid-turn.

## A classifier

Treating `β` as constant forces one threshold on every task. In practice `β`
varies: some work leans heavily on exact history, while other work needs only a
summary. A classifier that tells the two apart compacts each at its own most
efficient threshold. Every saving below is net of check costs (reading the
cached context plus ~100 output tokens), compared against single-threshold
baselines.

This model takes two inputs that my sessions do not yet measure directly: how
widely `β` varies across turns, and how accurately the model classifies them
([What the model needs measured](#what-the-model-needs-measured)).

### Work that differs in β

Suppose a classifier sorts stretches of work into two groups, routine and
context-heavy, and compacts each at the most efficient threshold of the `β` it
names, `X*(β₁)` or `X*(β₀)`, as sparkjoy's question does with the `β` the model
gives. With $`s_k`$ the share of work of kind `k`, $`q_k`$ the share of it the
classifier names `β₁`, $`J_k`$ its cost per unit of work at its own `β`, and
$`J^q_k`$ the same with the cost of the questions sparkjoy asks from where it
starts asking, total cost per unit of work is

```math
J_\text{classifier} = \sum_k q_k\,s_k\,J^q_k\big(X^*(\beta_1)\big) + \sum_k (1 - q_k)\,s_k\,J^q_k\big(X^*(\beta_0)\big)
```

compared with $`J_\text{full} = \sum_k s_k\,J_k(965\text{k})`$ under the full
1M window and $`J_\text{single} = \min_X \sum_k s_k\,J_k(X)`$ at the best single
threshold. Work the classifier names wrongly compacts at the other kind's
threshold: in the chart's mixes, where the routine work is at `β = 0`, a
misjudged stretch of context-heavy work is compacted from 259k.
The chart measures accuracy as the share of a perfect classifier's information
about `β`: right 9 times in 10 carries about half, and 99 in 100 about 90%. Each
line is a mix of work with mean `β = 0.5`:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-voi-dark/b3cf6a8fc738.svg">
  <img alt="What a classifier saves against the full window, after what its questions cost, by its accuracy as a share of a perfect classifier's information, for 50% of the work at β = 1, 25% at β = 2 and 10% at β = 5, the rest at β = 0. Each stretch of work compacts at the most efficient threshold of the β the classifier names. With no information, the lines start at losses of 11%, 85% and 4,499%, the last two below the bottom of the chart, since half the work that gains from a larger context is compacted from 259k. A perfect classifier saves 15%, 22% and 25%. The β = 1 line crosses 0 early, the β = 2 line near half the information, and the β = 5 line enters the chart only past 90% and crosses 0 near its right edge." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-voi-light/1d2fc0cce73b.svg">
</picture>

| Mix (all mean `β = 0.5`)                                | Best single threshold | Single-threshold savings | Perfect classifier | 90% accurate classifier | Accuracy to beat single threshold |
| ------------------------------------------------------- | --------------------- | ------------------------ | ------------------ | ----------------------- | --------------------------------- |
| 50% at `β = 1`, 50% at `β = 0`                          | 667k                  | 2.4%                     | 14.5%              | 9.4%                    | 76%                               |
| 25% at `β = 2`, 75% at `β = 0`                          | Full window           | 0%                       | 22.0%              | 0.7%                    | 90%                               |
| 10% at `β = 5` (stalls without history), 90% at `β = 0` | Full window           | 0%                       | 25.4%              | −879.5%                 | 99.7%                             |
| 75% at `β = 0.25`, 25% at `β = 1.25` (base case)        | 643k                  | 3.3%                     | 18.1%              | 13.0%                   | 71%                               |

Across the first three mixes, the larger the `β` of the context-heavy work, the
more a wrong name costs, so the accuracy a classifier needs to beat a single
threshold rises with it.

Sweeping the spread between the 75% of routine turns and 25% of context-heavy
turns (holding mean `β = 0.5`) in the agent-view session replay shows why a
classifier stays ahead while a fixed 400K cap degrades:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-spread-dark/0f1fad0e46d0.svg">
  <img alt="Work per dollar in agent view, as a share of the full window's, against how far the two kinds of work differ in β, with the mean β held at 0.5: from β = 0.5 for both at the left, through the base case (β = 0.25 for three quarters of turns and 1.25 for the quarter that need a large context), to β = 0 and 2 at the right. The full 1M window is a flat line at 100%. sparkjoy stays above it: 117% to 118% where the two kinds differ less than in the base case, 118% at the base case and 111% at the right. The 400K default falls from 114% at the left to 96% at the base case and 56% at the right." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-spread-light/2e378a05f7eb.svg">
</picture>

Across every spread, sparkjoy beats the full 1M window (+11% to +18%). The 400K
default gains 14% when all work is identical (`β = 0.5`), drops to −4% at the
base case, and falls to −44% where the quarter of context-heavy turns is at
`β = 2` and the rest at `β = 0`, because it compacts context-heavy turns at 367k
just like routine ones. sparkjoy's lead over 400K grows from 2% when work is
uniform to 23% at the base case and 2× at the far right.

Replaying the base-case mix (5-turn stretches by default), each kind compacts
after any request once its context passes the threshold the question's rule
gives the `β` it is named, or in an idle session the idle question's
([Idle sessions](#idle-sessions)). One row compacts only at turn ends, as
sparkjoy does, and one uses the thresholds the replay finds most efficient
(extra work per dollar vs. full window and 400K default, without and with Claude
Code's terminal idle compaction):

| Policy                                                    | Thresholds (`β = 0.25`, `β = 1.25`) | Idle thresholds    | Full window | Full window + idle | 400K default | 400K default + idle |
| --------------------------------------------------------- | ----------------------------------- | ------------------ | ----------- | ------------------ | ------------ | ------------------- |
| Compact after any request from where sparkjoy asks        | 259k for both                       | 164k for both      | −14.8%      | −20.4%             | −11.1%       | −12.9%              |
| Classifier always right (base case)                       | 296k and full window                | 171k and 826k      | 18.0%       | 10.2%              | 23.1%        | 20.6%               |
| Classifier right 90% of the time                          | 296k and full window                | 171k and 826k      | 14.7%       | 7.2%               | 19.8%        | 17.3%               |
| Classifier always right, 20-turn stretches                | 296k and full window                | 171k and 826k      | 20.5%       | 12.8%              | 25.9%        | 23.3%               |
| Classifier always right, compacting only at turn ends     | 296k and full window                | 171k and 826k      | 13.9%       | 6.4%               | 18.9%        | 16.4%               |
| Classifier always right, the replay's most efficient pair | 340k and full window                | 190k and 900k      | 18.4%       | 10.7%              | 23.7%        | 21.1%               |
| Claude Code's 400K default                                | 367k, after any request             | 200k in a terminal | −4.2%       | −8.6%              |              |                     |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-accuracy-dark/3034f478b67a.svg">
  <img alt="More work per dollar where work differs, against how often the model gives the next turn's β right, from 50% to 100%, each kind of work compacting where the question's rule compacts the β it is given; each line is the mean of the replays without and with Claude Code's idle compaction, its band the two. Against the 400K default it rises from 3.7% at 50% to 21.9% at 100%; against the full window, from −3.0% to 14.1%." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-accuracy-light/4e9cce1f7f4c.svg">
</picture>

Sweeping accuracy from 100% down to a 50% coin flip, with each kind compacting
where the question's rule compacts the `β` it is given: at 90% accuracy, the
classifier gets 17%–20% more work per dollar than the 400K default and 7%–15%
more than the full 1M window. At 50% (zero signal), half of the context-heavy
work is compacted from 296k. That still gets 3% to 5% more work per dollar than
the 400K default, which compacts all of that work at 367k, and 6% less to about
as much as the full window.

### What the model needs measured

| Model input                         | Status in measured sessions                                                                                                                                      |
| ----------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| How widely `β` varies across work   | Not measured. Continuing the same task once from a compaction and once from the full context, then comparing outcomes, would measure it.                         |
| Extra loss of a mid-turn compaction | Not measured (only 1 of 478 compactions was mid-turn). Because replays exclude this cost, mid-turn policies (including 400K) score better in replay than in use. |
| Classifier accuracy                 | Not measured. Grading verdicts against subsequent turns (such as whether post-compaction turns re-read dropped files) would measure it.                          |

## A replay of my sessions

To capture what steady-state formulas omit (uneven turn growth, long turns,
cache lapses, and sessions that end early), the replay reruns every logged
request from my 163 sessions and moves only the compactions.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-threshold-dark/3df288a2badd.svg">
  <img alt="Most efficient threshold against β from 0 to 1, with 90% bands. The steady-state model's, compacting after any request (grey), rises from 259k at β = 0 to 380k at 0.5, crosses 400k at 0.53 and reaches 965k, the end of the context window, from 0.81. The replay's most efficient turn-end threshold (black) stays lower: 210k from β = 0 to 0.15, 220k from 0.2 to 0.3, 260k at 0.35, 280k from 0.4 to 0.5, 310k at 0.55, 400k from 0.6 to 0.65, 460k at 0.7, 540k at 0.75, 620k at 0.8, 860k from 0.85 to 0.9, then 890k from 0.95 to 1. A vertical line marks the base case, β = 0.5, and a horizontal one 259k, where sparkjoy starts asking at turn ends." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-threshold-light/e390bde2568d.svg">
</picture>

At `β = 0.5` with no idle compaction (against the full 1M window):

| Model                                          | Most efficient threshold | Savings |
| ---------------------------------------------- | ------------------------ | ------- |
| Cost and context, compacting after any request | 380k                     | 13.8%   |
| Replay, compacting only at turn ends           | 280k                     | 11.6%   |

The replay's most efficient turn-end threshold is lower because long turns
overshoot the threshold before ending, and its savings are smaller because real
sessions often end before filling the window.

### Where sparkjoy starts asking

At turn ends, sparkjoy asks wherever `β*(x) > 0`, starting at `X*(0) = 259k` for
my sessions. In idle sessions, it asks from where the [idle
model](#idle-sessions) first finds compacting cheaper than keeping (164k on the
1-hour cache, 155k on the 5-minute cache), and the model decides which idle
sessions past that floor to compact.

Idle checks capture most of the savings of a lower turn-end threshold: at
`β = 0.5`, with idle checks starting at 164k, any turn-end start between 259k
and 550k stays within 1 percentage point of the most efficient pair, 350k, which
saves 12.5% net of check costs without Claude Code's idle compaction and 3.9%
with it. Starting at 259k, as sparkjoy does, saves 11.8% and 3.1%. On the
5-minute cache, where the cache lapses after half of all turn ends, adding idle
checks after 4 minutes from 155k raises savings from 18.8% to 20.0%.

## Parameter values

<details>
<summary>My sessions' parameter values and sources</summary>

| Parameter                                               | Value                       | Source                                                                                                                                                                                                                                                                                                                             |
| ------------------------------------------------------- | --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `K`, context after a compaction                         | 139k                        | Measured[^sessions] (90% interval: 135k–142k): 128k on the first request after compaction plus 11k of files re-read in the next few requests.                                                                                                                                                                                      |
| `g`, context growth per request                         | 1,627                       | Measured (1,585–1,667): mean growth per request, excluding the first few requests after compaction (already counted in `K`).                                                                                                                                                                                                       |
| `P`, system prompt and tools                            | 33.5k                       | Measured (33.3k–33.5k).                                                                                                                                                                                                                                                                                                            |
| `h`, average per-request cost per token                 | 1.11                        | Measured (1.09–1.12): cache reads blended with cache-lapse rewrites (excluding lapses on the first request after compaction). Most lapses happened within 1 hour, indicating cache invalidation rather than expiry.                                                                                                                |
| `N`, output of the compaction request                   | 6.4k                        | Measured (6.3k–6.6k): median 11.9k-character summaries at 0.54 output tokens per character of summary, more than text's ~0.4 per character, because the request first writes an analysis that Claude Code drops. Across 13 rebuilt eval compactions, the ratio's 90% interval was 0.49–0.59 (`N` = 5.8k–7.0k); none used thinking. |
| `w`, cache-write price                                  | 40 cached reads             | List price for 1-hour cache (25 cached reads for 5-minute cache).                                                                                                                                                                                                                                                                  |
| `o`, output-token price                                 | 100 cached reads            | List price.                                                                                                                                                                                                                                                                                                                        |
| `β`, context-effectiveness exponent                     | 0.5                         | Assumed base case (250k is half as effective as 1M).                                                                                                                                                                                                                                                                               |
| `ℓ`, share of idle questions followed by a cache write  | 57%                         | Measured (51%–63%): of 198 turn ends from `K` that sat idle long enough to be asked, those where the next request came after the renewed cache lapsed (76% on 5-minute cache).                                                                                                                                                     |
| `e`, share of idle questions after which a session ends | 7%                          | Measured (4%–10%): of the same 198 turn ends, those with no further requests (2% on 5-minute cache).                                                                                                                                                                                                                               |
| `c₀`, fixed cost of a request                           | 131k cached reads (\$0.026) | Derived.                                                                                                                                                                                                                                                                                                                           |
| `F₀`, fixed cost of a compaction                        | 4.75M cached reads (\$0.95) | Derived.                                                                                                                                                                                                                                                                                                                           |

</details>

## Prices by model

<details>
<summary>Model prices, fixed compaction costs, and most efficient thresholds</summary>

| Model                 | Cached read (per 1M tokens) | Cache write (in cached reads) | Output token (in cached reads) | Fixed compaction cost | Most efficient threshold, `X*(0.5)` |
| --------------------- | --------------------------- | ----------------------------- | ------------------------------ | --------------------- | ----------------------------------- |
| Opus 5.5              | \$0.20                      | 40                            | 100                            | \$0.95                | 380k                                |
| Sonnet 5.5            | \$0.10                      | 40                            | 100                            | \$0.47                | 380k                                |
| Fable 5.2             | \$0.20                      | 80                            | 200                            | \$1.92                | 533k                                |
| Haiku 5.5, above 100k | \$0.05                      | 20                            | 50                             | \$0.12                | 292k                                |

Prices are for the 1-hour cache. All other sections use Opus 5.5.

</details>

## Fitting it to your sessions

`/sparkjoy report` fits this model to your sessions from the last 14 days and
saves your measured parameters so sparkjoy uses them instead of mine. Turn-end
checks then start where your `β*(x)` rises above 0 (`X*(0)`), and idle checks
start where your `ℓ` and `e` first make compacting cheaper than keeping. Fitting
requires at least a few compactions in the 14-day window to measure `K` and `N`,
and some idle sessions from `K` to measure `ℓ` and `e`.

## Questions about the model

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
`J` only evaluates `η` between ~150k and 965k (fewer than three doublings), a
saturating curve behaves similarly over that range. The two forms differ on
whether doubling from 400k to 800k helps as much as doubling from 100k to 200k.
For comparison, a logarithmic curve `η = ln(x / 45k)` matched to `β = 0.5` at
150k puts the most efficient threshold at 404k (saving 16.1% vs. 1M), compared
with 380k (saving 13.8%) under the power law.

</details>

<details>
<summary>What would put the most efficient threshold near 700k?</summary>

A request at 700k costs ~$0.18 versus ~$0.06 at 150k, so compacting there
breaks even on its \$1.09 cost within 9 requests, fewer than a median turn's
11 requests. Reaching a most efficient threshold of 700k requires `β = 0.75`,
where a post-compaction request gets only 23% as much done as one at 1M, and
even then compacting at 700k gets only 0.8% more work per dollar than the full
1M window.

</details>

<details>
<summary>Why ask at every turn end, even minutes after a decision to keep the context?</summary>

A session waiting on background commands, subagents or monitors ends a turn each
time one of them reports, so sparkjoy can check several times in a few minutes,
and the model keeps the context at most of those checks. Skipping a check saves
the cost of reading the cached context. Where the model would have compacted,
skipping also leaves the turns that follow on the larger context until sparkjoy
next asks, or until the idle check compacts during a pause.

I replayed the 221 turn-end checks of my 50 sessions of 3–4 December 2026, whose
turns cost \$1,300, skipping the checks each rule picks out:

| Skip a check when                                            | Skipped | Compactions put off | Saves   | Costs    | Net       |
| ------------------------------------------------------------ | ------- | ------------------- | ------- | -------- | --------- |
| a background task the session started is still running       | 126     | 29                  | \$12.34 | \$162.67 | −\$150.33 |
| it comes under 5 minutes after a decision to keep            | 49      | 8                   | \$4.75  | \$5.15   | −\$0.40   |
| the context grew under 10k since a decision to keep          | 54      | 11                  | \$5.24  | \$14.61  | −\$9.37   |
| it follows a decision to keep and a turn of under 4 requests | 44      | 3                   | \$4.07  | \$1.44   | +\$2.63   |

A background task is running at 192 of the 221 turn ends, so a rule that skips
while one runs puts most compactions off until a pause. Time and context growth
don't show whether the work has moved on. The turn that merges a change or reads
a passing CI run is short and adds a few thousand tokens, and the model often
compacts after it. Only the size of the turn picks out checks after which the
model seldom compacts: those after a turn that only reports the session is still
waiting. The best rule saves 0.2% of what the sessions cost, assuming the model
compacts at the first check the rule lets through. That is too little for a
cutoff that drifts as sessions change, so sparkjoy asks at every turn end from
where it starts asking.

</details>

[^sessions]:
    My 163 sessions from November 18 to 22, 2026, all on the 1-hour cache.
    Measured parameters carry 90% intervals from resampling sessions.
    [`model/docs.py`](../model/docs.py) writes every figure to
    [`docs/figures.json`](../docs/figures.json). Costs use Opus 5.5 1-hour cache
    list prices unless noted. Replayed as sparkjoy ran, the sessions match
    logged transcript costs within 3%. On a subscription, the same tokens count
    against usage limits rather than a direct bill.

[^idle]:
    Claude Code's idle compaction compacts conversations of 200k+ tokens just
    before the 1-hour cache expires, in interactive terminal, VS Code, and
    desktop Code-tab sessions (when
    [`idleCompaction`](https://code.claude.com/docs/en/settings-reference#idlecompaction)
    is enabled, the default). It does not run in `claude --bg` or agent-view
    (`claude agents`) sessions
    ([#103866](https://github.com/anthropics/claude-code/issues/103866)), where
    144 of my 163 sessions ran. Because sparkjoy replaces idle compaction with
    its own idle check, enabling idle compaction in replay changes only the
    baselines without sparkjoy.

[^parts]:
    Every component except the context read is measured across all 67,388
    requests in my sessions. The post-compaction cache write is broken down by
    characters contributed per source to the first request after each of the 478
    compactions and the requests following it, converted at characters per token
    fitted to logged usage (`model/context.py`).
