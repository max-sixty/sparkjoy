# Cost model

This model weighs the cost of keeping a growing context against the cost of
compacting it, and derives sparkjoy's turn-end and idle thresholds. For a
shorter walkthrough and rules of thumb for compacting by hand, read [When should
Claude Code compact?](when-to-compact.md).

Concrete figures use Opus 5.5 1-hour cache list prices and parameters fitted to
my 163 sessions from November 18 to 22, 2026[^sessions], except the 14-day
replay under [My sessions](#my-sessions), which prices each session at its own
model's list prices. Relative figures compare against the full 1M window unless
they name Claude Code's 400k default.

The model builds in steps, adding one piece at a time:

- **[Costs](#costs):** steady context growth and equal effectiveness per
  request, giving the threshold that minimizes cost per request.
- **[Cost and effectiveness](#cost-and-effectiveness):** adds context-dependent
  effectiveness (parameterized by $`\beta`$), giving the turn-end threshold.
- **[Varying β across turns](#varying-β-across-turns):** lets $`\beta`$ vary
  across turns with per-turn checks.
- **[Idle sessions](#idle-sessions):** adds prompt-cache expiry when a session
  sits idle.
- **[My sessions](#my-sessions):** replays 14 days of sessions with sparkjoy's
  verdicts, and checks turn-end timing and parameter sensitivity on the 163
  November 18–22 sessions.

## Costs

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

| Symbol      | Definition                                                                                                                                      |
| ----------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| $`c(x)`$    | Cost of a request at context size $`x`$, in cached reads: $`c(x) = h\,x + c_0`$.                                                                |
| $`F(X)`$    | Cost of compacting at context size $`X`$, in cached reads: $`F(X) = F_0 + X`$.                                                                  |
| $`\eta(x)`$ | Effectiveness of a request at context size $`x`$: $`\eta(x) = (x / 1\text{M})^\beta`$.                                                          |
| $`J(X)`$    | Cost per unit of effectiveness when compacting at $`X`$: total cycle cost (requests plus compaction) divided by total work done over the cycle. |

**Parameters**

| Symbol    | Definition                                                                                                                                                                                         |
| --------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| $`K`$     | Post-compaction context size (tokens): first request after compaction (system prompt, tools, instructions, summary, recent messages, re-attached files) plus extra context growth right afterward. |
| $`g`$     | Context growth per request (tokens) from tool results, read files, and output.                                                                                                                     |
| $`P`$     | System prompt and tools (tokens), kept in a cross-session cache so compaction does not rewrite them.                                                                                               |
| $`N`$     | Output of the compaction request (tokens): an analysis (dropped by Claude Code) plus the summary.                                                                                                  |
| $`w`$     | Price of writing one token to the cache, in cached reads.                                                                                                                                          |
| $`o`$     | Price of one output token, in cached reads.                                                                                                                                                        |
| $`\beta`$ | Elasticity of request effectiveness with respect to context size: doubling context multiplies effectiveness by $`2^\beta`$.                                                                        |
| $`h`$     | Average per-request cost of holding one token in context (cached reads), blending normal reads (1) with cache-lapse rewrites ($`w`$).                                                              |
| $`c_0`$   | Fixed per-request cost (cached reads): output, uncached input, and cache write for $`g`$ new tokens, minus $`(h - 1)(P + g)`$ to avoid charging lapses on $`P`$ or double-counting $`g`$.          |
| $`F_0`$   | Fixed compaction cost (cached reads): compaction output plus cache-write premium for $`K - P`$ rebuilt tokens, $`F_0 = oN + (w - 1)(K - P)`$.                                                      |
| $`\ell`$  | Probability that an idle check is followed by a user return after the refreshed cache has expired, causing a cache write.                                                                          |
| $`e`$     | Probability that an idle check is followed by no further requests (session ends).                                                                                                                  |

**Results**

| Symbol         | Definition                                                                                                                                          |
| -------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| $`X^*(\beta)`$ | Most efficient threshold (tokens) minimizing $`J`$ (maximizing work done per dollar) at a given $`\beta`$. $`X^*(0)`$ minimizes cost per request.   |
| $`\beta^*(x)`$ | Turn-end $`\beta`$ threshold at context $`x`$: compacting at $`x`$ beats any later compaction when $`\beta < \beta^*(x)`$ (the inverse of $`X^*`$). |
| $`V(x)`$       | Value of keeping the context at $`x`$ over compacting there, in cached reads (0 from $`X^*(\beta)`$ onward).                                        |

</details>

A request at context $`x`$ costs $`c(x) = h\,x + c_0`$. Here $`c_0`$ is the
fixed per-request cost covering output, uncached input, and writing the $`g`$
new tokens, while $`h`$ blends normal cached reads, 1 cached read per token, with
occasional cache-lapse rewrites at $`w`$ per token outside the shared
$`P`$-token system prompt and tools. A warm compaction at $`X`$ reads $`X`$
tokens and generates $`N`$ output tokens at $`o`$ cached reads each; the next
request then writes the rebuilt $`K - P`$ tokens to the cache, paying $`w - 1`$
cached reads per token above a normal read:

```math
F(X) = F_0 + X, \qquad F_0 = o\,N + (w - 1)(K - P)
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-dark/8b07ab3a94b2.svg">
  <img alt="A compaction's cost by part with the cache warm, against context size from 0 to 967k, in dollars (Opus 5.5, 1-hour cache), about $1 at any context: the compaction request's output, $0.13; the cache write of the context after it, $0.82, in three bands by source, the summary and the rest of the context $0.17, files re-attached or read again $0.12, and skills, instructions and memory $0.52; and the cache read of the context, the only part that grows; $1.09 in all at 700k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-light/ec693bd75db9.svg">
</picture>

A warm compaction costs about \$1 at most sizes[^parts], rising to \$1.14 at
967k, where the full 1M window compacts. Its fixed part, $`F_0 = 4.75\text{M}`$ cached reads, is \$0.13 to generate the
summary and \$0.82 for the next request's cache write of reloaded skills,
instructions, memory, files, and the summary. At larger contexts, the lower read cost
offsets that compaction cost in fewer requests: 9 at 700k, 18 at 400k, and 73 at
200k. The same 40× write ratio makes pruning an old tool result cost as much as
a full compaction once $`T = (F_0 + x) / (w - 1)`$ tokens follow the edit, or
127k–147k on the 1-hour cache for contexts from 200k to 967k.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-payback-dark/6b865b308e31.svg">
  <img alt="Later requests to offset the compaction cost, against the context it compacts. The curve falls steeply from above 100 just past 139k, the context after a compaction, to 73 requests at 200k, where each later request reads 61k less, 18 at 400k, reading 261k less, and 9 at 700k, reading 561k less, then flattens toward 6 near 967k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-payback-light/5dadb3110d08.svg">
</picture>

When every request is equally effective regardless of context size, compacting
early spends too much on compactions and compacting late spends too much reading
context. Average cost per request reaches its minimum where it equals the
marginal cost of one more request, giving $`X^*(0)`$, the threshold that minimizes cost per request:

```math
X^*(0) = K + \sqrt{\frac{2g\,(F_0 + K)}{h}}
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-dark/54264e7d73c8.svg">
  <img alt="Six panels, two rows by three columns, counting cost per request only (Opus 5.5, 1-hour cache). Columns: Compact early (175k), Lowest cost per request (259k), and Full window (967k). Top row, the context: a sawtooth rising from 139k after compaction to each column's threshold and dropping back to 139k, with many short teeth when compacting early and one long tooth under the full window. Bottom row, cost per request in dollars: the request's own cost, rising with the context, with its share of the compaction ending its cycle on top, thick when compacting early and thin under the full window. A line marks each column's average cost per request, lowest at 259k ($0.084 against $0.105 at 175k and $0.151 at 967k)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-light/e1239afd6373.svg">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-dark/293e4ee13f66.svg">
  <img alt="Cost per request in dollars against the compaction threshold in tokens, counting cost per request only (Opus 5.5, 1-hour cache). A vertical line marks 139k, the context after a compaction. The average cost, a request's cost with its share of the compaction included, falls steeply from just above 139k to its minimum at 259k ($0.084 per request), then rises slowly to the full window at 967k ($0.151 per request), where a hollow dot marks it. The marginal cost, a straight grey line from 139k, rises through the minimum, where a filled dot marks the crossing." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-light/145b0f6a06f2.svg">
</picture>

Below $`X^*(0)`$, compacting costs more than keeping the context even when extra
context adds zero value, so sparkjoy never checks at turn ends below $`X^*(0)`$.

With [my sessions' parameters](#parameter-values), $`X^*(0)`$ is 259k tokens,
cutting average cost per request from \$0.151 under the full 1M window
to \$0.084:

```math
X^*(0) = 138.7\text{k} + \sqrt{\frac{2 \cdot 1627 \cdot (4.75\text{M} + 138.7\text{k})}{1.107}} = 138.7\text{k} + 119.9\text{k} = 259\text{k}
```

## Cost and effectiveness

When a larger context makes requests more effective, compacting also lowers
effectiveness on the smaller-context requests afterward. The cost model treats a
request's effectiveness as a power law in its context size $`x`$, so doubling
context multiplies effectiveness by $`2^\beta`$:

```math
\eta(x) = \left(\frac{x}{1\text{M}}\right)^\beta
```

Higher $`\beta`$ represents work that depends on earlier conversation detail,
$`\beta = 0`$ reduces to [Costs](#costs), and $`\beta < 0`$ captures stale or unrelated history that hurts reasoning. Transcripts do not measure
$`\beta`$ directly. Comparisons that assume one $`\beta`$ for all work use a
base case of $`\beta = 0.5`$, where a request at 250k is half as effective as
one at 1M:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-dark/efd5e0b70db1.svg">
  <img alt="Request effectiveness relative to 1M context against context size, for β of 0 (extra context adds nothing), 0.25, 0.5 (base case, drawn thicker), and 1 (scales linearly) on one blue ramp. β = 0 jumps to 100% at the left edge and stays flat; the others rise from 0 to 100% at 1M, β = 1 in a straight line. Doubling context multiplies effectiveness by 2^β." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-light/51c6162f5f7a.svg">
</picture>

Over a cycle from $`K`$ to $`X`$ at $`1/g`$ requests per token, the most
efficient threshold $`X^*(\beta)`$ minimizes cost per unit of effectiveness
$`J(X)`$, which maximizes efficiency (work done per dollar):

```math
J(X) = \frac{g\,F(X) + \int_K^X c(x)\,dx}{\int_K^X \eta(x)\,dx}
```

At $`\beta = 0.5`$, $`X^*(0.5)`$ is 380k tokens, cutting cost per unit of
effectiveness by 13.9% against the full 1M window, and the minimum is flat: any
threshold from 311k to 477k stays within 1 percentage point:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-dark/ed4ddcaf79b3.svg">
  <img alt="Two panels against the compaction threshold from 139k to 967k, each relative to the full window, where the session compacts at its end, 967k. Top, a request's cost and its effectiveness, each averaged over a cycle. The cost, its share of the compaction included, is the same at any β: it falls steeply from 139k to its lowest, 56% at 259k, and rises to 100% at 967k. The effectiveness, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker, is flat at 100% for β = 0, and for the others rises from 72%, 52% and 25% at 139k to 100% at 967k. The cost line drops below the lines for β of 0, 0.25 and 0.5 at 157k, 171k and 213k and stays below them to 967k, and it is above the line for β = 1 everywhere. Bottom, their ratio, cost per unit of effectiveness, for the same β, with a green MORE EFFICIENT badge and downward arrow in the lower right. The first three fall steeply from 139k to a minimum and rise to 100% at 967k; dots mark the minima: 55.5% at 259k for β = 0, 69.8% at 295k for 0.25 and 86.1% at 380k for 0.5. β = 1 stays above 100% and falls to it at 967k. A vertical dashed orange line marks Claude Code's 400k default (367k)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-light/975bafa55513.svg">
</picture>

### The β threshold at a turn end

Inverting $`X^*(\beta)`$ gives $`\beta^*(x)`$: the largest $`\beta`$ for which
compacting at a turn end with context $`x`$ costs no more per unit of
effectiveness than any later compaction up to the end of the 1M window. Below
$`X^*(0) = 259\text{k}`$, $`\beta^*(x)`$ is 0; above 259k, $`\beta^*(x)`$ rises
with context:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-dark/f6e0e65983c0.svg">
  <img alt="Two stacked panels against context size from 0 to 967k showing how the turn-end β threshold joins the minima of the cost-per-effectiveness curves. Top, ratio of average cost to average effectiveness relative to the full window for β of 0, 0.25, 0.5 (base case) and 1 on one blue ramp, with a green MORE EFFICIENT badge and downward arrow in the lower right, dots at their minima (259k for β = 0, 295k for 0.25, 380k for 0.5), and dotted drop lines descending into the panel below. Bottom, the turn-end β threshold (compact when the task's β is below this): from 259k the curve passes through those same minima (0 at 259k, 0.25 at 295k, 0.50 at 380k), 0.64 at 500k, and flattens toward 0.81 at 967k, the end of the context window. Shaded region below the curve is labeled COMPACT; the region above is labeled KEEP CONTEXT." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-light/43c3b40c7485.svg">
</picture>

At each turn end past $`X^*(0)`$, [sparkjoy's prompt](../README.md#the-prompt)
asks the session's model to estimate $`\beta`$ and gives
$`\beta^*(x)`$ as the decision threshold. Because $`\eta(x)`$ prices lost
context only as slower progress rather than outright mistakes, the prompt
tells the model to set $`\beta`$ to 2–3 whenever compacting risks a substantive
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
post-compaction request at $`K`$ as effective as an uncompacted request
at $`K`$.

</details>

## Varying β across turns

A single threshold compacts every kind of work at the same size: the 400k
default compacts context-heavy turns at 367k just like routine ones, and the
full 1M window keeps routine turns on a large context they gain little from. Per-turn checks compact each stretch of work at its own threshold
$`X^*(\beta)`$: early for routine turns, and late or at the end of the context window for
context-heavy turns. The cached reads for those checks come to about 1% of main-conversation cost.

How much per-turn checking gains over a single fixed threshold depends on two unmeasured
inputs: how widely $`\beta`$ varies across turns, and how accurately the
session's model separates routine from context-heavy work. Misclassifying
context-heavy work as routine compacts it early, so accuracy matters more the
higher $`\beta`$ is on those turns. The [Last 14
days](#last-14-days) replay values the work of each turn after a verdict at the
$`\beta`$ that verdict gave, so it counts every verdict as right.

### Estimating efficiency from a β distribution

[`fit.estimate`](../model/fit.py) estimates the cost, work done, and efficiency of four
ways to compact — the full 1M window, Claude Code's 400k default, compacting at every
turn end from 367k and every idle session from 164k, and sparkjoy — from the fitted
parameters and a per-request list of $`\beta`$ values, without replaying transcripts. It
generates synthetic sessions and runs them through the same replay (`fit.replay`) and
work-done accounting as `/sparkjoy report`, so it includes what the steady-state cycle
formula leaves out: compactions in the middle of a turn, tasks that end before the
context reaches 967k, cache lapses paid only by policies that keep the context, and
sessions that end.

Three figures beyond the steady-state parameters set the shape of those sessions: how
widely turn length varies (standard deviation over mean, 1.67 in my sessions), mean
session length (413 requests), and the mean gap in turns between independent redraws of
$`\beta`$ (3.1 by default, from the lag-1 correlation of 0.68 measured across 343
consecutive turn-end verdicts the conversation waited for in December 4 to 10; independent
redraws keep the marginal $`\beta`$ distribution exact and give correlation
$`1 - 1 / \text{stretch}`$ regardless of repeated draws). Pass one $`\beta`$ per request rather than one per verdict:
while the model keeps the context, sparkjoy checks again at every turn end, and those turns are short, so a list of verdicts overcounts the work
the model chose to keep. Use `fit.judged_betas` for the requests in turns a verdict judged
(`[v is not None for v in fit.judged(s)]`); it gives the rest 0.5, which no verdict
measured.

## Idle sessions

Once the prompt cache expires, compacting must rewrite the full context to the
cache first: at 500k tokens, compaction jumps from \$1.05 warm to \$4.69 cold,
and at 967k from \$1.14 to \$8.42:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-dark/d91bfb905699.svg">
  <img alt="A compaction's cost by part after the cache expires, against context size from 0 to 967k, in dollars (Opus 5.5, 1-hour cache). At the bottom, as in the warm compaction chart above, the compaction request's output and the cache write of the context after it, in three bands, about $0.95 together at any context. Above them, the cold write of expired context grows with the context, and the cache read of the context lies on top. In all, $2.29 at 200k against $0.99 while the cache holds the context, $4.69 at 500k against $1.05, and about $8.42 at 967k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-light/d6ac79b522fd.svg">
</picture>

To avoid cold writes, sparkjoy checks an idle session once before its cache
expires: at 55 minutes on the 1-hour cache, or 4 minutes on the 5-minute cache.
Because running that check reads the context, it also refreshes the cache for
another full lifetime, so keeping the context risks a cold write only if you
return after the refreshed cache expires. In my sessions, past idle pauses split
into three outcomes:

- **Return before the refreshed cache expires** (37% on 1-hour; 22% on 5-minute): the
  refreshed cache is still warm, so keeping the context avoids an extra cache write.
- **Return after the refreshed cache expires** (probability $`\ell`$: 57% on 1-hour;
  76% on 5-minute): the next request rewrites all $`x - P`$ tokens outside the
  shared system prompt, paying $`w - 1`$ cached reads per token above a read.
- **Never return** (probability $`e`$: 7% on 1-hour; 2% on 5-minute): keeping
  the context is free, whereas compacting wastes $`x + oN`$ on an unused
  summary.

An idle session compacts when the expected cost of a cold write is at least what
compacting gives up: the remaining value $`V(x)`$ of continuing the current
cycle if the session resumes, plus the wasted summary if it ends.

```math
\ell\,(w - 1)(x - P) \ge (1 - e)\,V(x) + e\,(x + oN)
```

Because the expected cost of a cold write rises with context size, idle sessions
compact earlier than active turn ends: even at $`\beta = 0`$, compacting costs
less than keeping from 164k tokens on the 1-hour cache (where sparkjoy's default
[idle check](../README.md#the-prompt) starts) and 155k on the 5-minute cache
(applied once `/sparkjoy report` fits 5-minute sessions).
In the top panel below, the green line is the expected cold-write cost of
keeping, and each blue curve is what compacting gives up at a given $`\beta`$.
An idle session compacts once its curve drops below the green line: from 164k at
$`\beta = 0`$, 185k at $`\beta = 0.5`$, and 655k at $`\beta = 1`$ (work that
sparkjoy keeps at turn ends until the window fills). At
200k, that means compacting whenever $`\beta < 0.62`$:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-dark/5d79ec447c3e.svg">
  <img alt="Two stacked panels against context size when a session goes idle from 0 to 967k (1-hour cache). Top, what compacting gives up for β of 0, 0.25, 0.5 (base case) and 1 on one blue ramp against the green expected cold-write cost line ($0.46 at 139k to $4.12 at 967k); β = 1 peaks at $3.03 near 515k and crosses green at 655k, while β = 0, 0.25 and 0.5 cross at 164k, 171k and 185k, each dropping a dotted line into the panel below. Bottom, the idle β threshold shaded pink for COMPACT below the curve and labeled KEEP CONTEXT above, alongside the dashed active turn-end threshold: from 164k the threshold passes through those crossings (0 at 164k, 0.25 at 171k, 0.5 at 185k, 1 at 655k) before climbing past 1.5 as auto-compact nears." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-light/1aa0263a1839.svg">
</picture>

<details>
<summary>Derivation of V(x) and an idle replay counting cost per request only</summary>

Compacting at $`x`$ starts a new cycle at $`K`$, while keeping lets the current
cycle run on to a later compaction. When each later request's effectiveness is
priced at $`J(X^*)`$, keeping the context is worth $`V(x)`$ cached reads more
than compacting in a session that continues to compact by 967k:

$`\displaystyle V(x) = \frac{1}{g} \max_{x \le X \le 967\text{k}} \int_x^X \big(J(X^*)\,\eta(y) - c(y) - g\big)\,dy`$

$`V(x)`$ is 0 from $`X^*(\beta)`$ onward; at $`\beta = 0`$ below $`X^*(0)`$,
$`V(x) = h\,(X^*(0) - x)^2 / 2g`$. At $`\ell = e = 0`$, the idle inequality
reduces to compacting from $`X^*(\beta)`$ as at a turn end. At
$`\ell = 1, e = 0`$ (a planned break that will outlast the cache before
resuming), those thresholds drop to 150k at $`\beta = 0.5`$ and 433k at
$`\beta = 1`$. At $`x = K`$,
compacting gives up about \$0.92, roughly the compaction's own cost, for any
$`\beta`$; at 164k, the expected cost of a cold write and what compacting gives
up at $`\beta = 0`$ both equal \$0.58.

In a replay of my sessions that counts cost per request only, with sparkjoy checking at turn ends from
259k, compacting idle sessions from 164k cuts total cost by 1.8% compared with
never compacting them, and starting idle checks anywhere from 140k to 170k comes
within 0.1 percentage points of the replay's best start at 150k.

</details>

<details>
<summary>Why the β = 1 curve peaks near 515k</summary>

At $`\beta = 1`$, effectiveness scales linearly with context, so a request right
after compaction at 139k gets only 14% as much done as one at 1M. Its cost,
however, does not start at zero: every request still pays a fixed cost for
output and cache writes (\$0.026) on top of reading the context, bringing a
request at 139k to \$0.057 against \$0.038 of value priced at the full-cycle
average.

Every request from 139k to 509k therefore costs more than its value at the cycle
average. Above 509k, requests produce more value than they cost (rising to
\$0.264 of value against \$0.240 of cost at 967k), offsetting those earlier
low-efficiency requests. Adding the $`g`$ tokens each request adds to the
compaction read and the small wasted-summary term for sessions that never return
shifts the peak to 515k, where the high-efficiency stretch up to 967k still lies
ahead and compacting gives up \$3.03. Past 515k, fewer high-efficiency requests
remain before the session compacts anyway at 967k (where the remaining \$0.02 is
the wasted summary if the session never resumes).

For $`\beta \le 0.5`$, effectiveness starts much higher at 139k (37% at
$`\beta = 0.5`$, 61% at 0.25, 100% at 0), so even the first request after
compaction produces more value than it costs (\$0.067 of value vs. \$0.057 at
$`\beta = 0.5`$). With no low-efficiency start to offset, what compacting gives
up only falls as context grows.

</details>

## My sessions

Direct transcript replay keeps every logged request fixed and moves only the
compactions, capturing uneven turn growth, long turns, cache lapses, and
sessions that end early. In **`claude agents`** sessions, Claude Code's built-in idle
compaction does not run[^idle-model]; interactive **terminal** sessions run it at 200k
before the 1-hour cache expires, so baselines are reported for both.

### Last 14 days

The headline comparison replays my 236 sessions from November 22 to
December 6, 2026 (125,939 requests across 207 `claude agents` and 29 terminal
sessions; 1,834 verdicts, 1,007 sparkjoy compactions) as they ran, using the
same replay as `/sparkjoy report` and pricing each session at its own model's
list prices. Each turn after a verdict to keep or compact uses that verdict's
$`\beta`$. Logging $`\beta`$ started on December 4, so 125 turns in this window
have a logged $`\beta`$. The rest, whose verdicts mostly ran before the current
prompt landed, take one drawn from the $`\beta`$ that December 4–13 verdicts with
the same answer logged (median `0.80` to keep, `0.20` to compact), as though the
earlier prompts' answers carried the same $`\beta`$. Every other turn uses the
base case $`\beta = 0.5`$.

Mid-turn compactions are priced the same way for every policy (sparkjoy, 400k
default, and full 1M window). After a mid-turn compaction from context
$`x_{\text{pre}}`$, each remaining request in that turn at context
$`x < x_{\text{pre}}`$ does $`(x / x_{\text{pre}})^{b}`$ of what a request at
$`x_{\text{pre}}`$ would have done, averaged over the $`\beta`$ recorded in
each of the 222 mid-turn checks logged without acting from December 4 to 13
(median `1.30`, mean `1.25`) as $`b`$, and never more than it would do at the
turn's own $`\beta`$;
once context grows past $`x_{\text{pre}}`$, requests return to $`\eta(x)`$.
`/sparkjoy report` averages over your own logged mid-turn samples once at least
5 are logged, falling back to `1.5`.

Work at different values of $`\beta`$ isn't on one scale, so the replay compares
the policies request by request, weighting each request by its ordinary cost
(cached read, input, and output, without compaction summaries or cache writes).
Cost and work below are relative to the full 1M window:

| Metric                                               | With sparkjoy  | 400k default   | Full 1M window  |
| ---------------------------------------------------- | -------------- | -------------- | --------------- |
| Requests per compaction                              | 122            | 157            | 728             |
| Mid-turn compactions                                 | 18             | 750            | 143             |
| Mean context, turns after the model chose to keep it | 363k           | 259k           | 525k            |
| Mean context, turns after the model chose to compact | 224k           | 254k           | 560k            |
| Cost                                                 | \$12,542 (67%) | \$12,084 (64%) | \$18,782 (100%) |
| Cost of checks (included)                            | \$132          | —              | —               |
| Work done                                            | 84%            | 70%            | 100%            |
| Efficiency                                           | 125%           | 108%           | 100%            |

As the sessions ran, sparkjoy was 16% more efficient than the 400k default and
25% more efficient than the full 1M window, with 13% of requests above 400k
(versus 0% at the 400k default). Without the mid-turn penalty, sparkjoy is 2% more
efficient than the 400k default and 19% more efficient than the full 1M window. Under the 400k default, 94%
(750/802) of compactions happen mid-turn (compared with 2%, or 18/1,030, under
sparkjoy), and including subagents, which plugins
cannot manage, dilutes the cost savings against 1M from 33% to 16%. Replaying
all 236 sessions as interactive
terminal sessions, where Claude Code's idle compaction also runs on both
baselines, narrows the gain to 11% over the 400k default and 10% over the full 1M
window.

<details>
<summary>Interactive terminal replay (with Claude Code idle compaction)</summary>

| Metric               | With sparkjoy  | 400k default   | Full 1M window  |
| -------------------- | -------------- | -------------- | --------------- |
| Mid-turn compactions | 18             | 655            | 71              |
| Cost                 | \$12,542 (78%) | \$11,659 (73%) | \$15,990 (100%) |
| Work done            | 86%            | 72%            | 100%            |
| Efficiency           | 110%           | 99%            | 100%            |

</details>

<details>
<summary>Limits and unmeasured inputs</summary>

| Model input                             | Status in measured sessions                                                                                                                                                                                                                          |
| --------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| How widely $`\beta`$ varies across work | Estimated by verdicts that recorded $`\beta`$ (125 turns in the 14-day window, the rest filled in from December 4–13), not measured by A/B outcome. Continuing the same task once from a compaction and once from the full context would measure it. |
| Extra loss of a mid-turn compaction     | Estimated by averaging modeled work across logged mid-turn samples (222 samples from December 4–13), not measured by A/B outcome. Priced identically across all arms in every replay.                                                                |
| Accuracy of checks                      | Dev-set offline evals matched 80% (40/50) of turn-end runs and 92% (24/26) of idle runs (58% on mid-task keep runs); not measured by live A/B outcomes.                                                                                              |

</details>

### Turn-end timing

This section replays the 163 sessions of November 18–22. Long turns overshoot
their threshold before ending, and sessions often end before filling the window,
so the replay's most efficient turn-end threshold at a single $`\beta`$ sits
below the steady-state model's: at $`\beta = 0.5`$ with no idle compaction,
the replay does best at 280k (cutting cost per unit of effectiveness by 15.4%),
while the steady-state model puts the most efficient threshold at 380k (13.9%).
Plotting both against Claude Code's 400k default, which compacts at 367k, shows
why the default works well near $`\beta = 0.5`$ yet compacts too early once
$`\beta`$ passes about 0.65. The replay's most efficient threshold is 460k at
0.7 and 620k at 0.8:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-threshold-dark/7eebeb660ede.svg">
  <img alt="Most efficient threshold against β from 0 to 1, with 90% bands. The steady-state model's, compacting after any request (grey), rises from 259k at β = 0 to 380k at 0.5, crosses 400k at 0.53 and reaches 967k, the end of the context window, from 0.81. The replay's most efficient turn-end threshold (black) stays lower: 210k from β = 0 to 0.15, 220k from 0.2 to 0.3, 260k at 0.35, 280k from 0.4 to 0.5, 310k from 0.55 to 0.6, 400k at 0.65, 460k at 0.7, 470k at 0.75, 620k from 0.8 to 0.85, then 860k from 0.9 to 1. A vertical line marks the base case, β = 0.5; horizontal lines mark 259k (where sparkjoy starts checking at turn ends), 367k (Claude Code's 400k default, dashed blue), and 967k (the end of the context window)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-threshold-light/1e43ea552a51.svg">
</picture>

Even so, at $`\beta = 0.5`$ every turn-end threshold from 210k to 410k, the
steady-state 380k among them, stays within 1 percentage point of the replay's
lowest cost per unit of effectiveness, so sparkjoy computes thresholds from the
steady-state formulas rather than replaying transcripts.

<details>
<summary>Mid-turn timing breakdown</summary>

At uniform $`\beta = 0.5`$ with idle checks from 164k, no Claude Code idle
compaction, and mid-turn compactions priced with one mid-turn exponent,
$`b = 1.5`$ (sparkjoy's default before 5 samples are logged):

- Compacting after any request cuts cost per unit of effectiveness by 7.4% at
  350k (360 mid-turn compactions) and 9.5% at 400k (267 mid-turn compactions);
  the most efficient any-request threshold, 630k, cuts it by 12.9% with 95
  mid-turn compactions. Compacting only at turn ends at 350k cuts it by 16.6%
  with 0 mid-turn compactions, and adding a mid-turn backstop adds no gain.
- Starting checks anywhere from 259k to 500k at turn ends stays within 1
  percentage point of the best pair (350k at turn ends and 164k in idle
  sessions), which cuts cost per unit of effectiveness by 16.2% in `claude agents`
  and 5.4% in terminal (including checks); 259k / 164k cuts it by 15.5% and
  4.7%. On the 5-minute cache, idle checks from 155k raise that reduction from
  22.3% to 23.4%.

</details>

### Parameter values

Across parameters, $`\beta`$ moves $`X^*`$ most, from 295k at $`\beta = 0.25`$
to the full window at $`\beta = 1`$, followed by $`K`$ and $`g`$: a [setup with
few instructions or skills](https://github.com/anthropics/claude-code/issues/87602)
has $`K`$ ≈ 60k–70k, putting $`X^*(0)`$ at 130k–150k and $`X^*(0.5)`$ at 260k–275k. Across their 90%
intervals in my sessions, no measured parameter shifts $`X^*(0.5)`$ across more
than a 10k-token span:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-sensitivity-dark/d73f0480f7a8.svg">
  <img alt="Horizontal bars at β = 0.5, one for each parameter measured in the sessions and one for β, from the most efficient threshold with the parameter halved (open dot) to the threshold with it doubled (filled dot), with a thick segment where the threshold lies across a measured parameter's 90% interval, and a vertical line at the most efficient threshold with every parameter as measured, 380k. β: 295k to 967k, the end of the context window. K: 274k to 582k. g: 300k to 512k. P: 394k to 347k. h, with what it adds to one read halved and doubled: 390k to 362k. N: 373k to 393k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-sensitivity-light/73a095e24995.svg">
</picture>

<details>
<summary>My sessions' parameter values, thresholds, and 90% intervals</summary>

| Parameter                                                  | Value                       | Source                                                                                                                                                                                                                                                                                                                                  |
| ---------------------------------------------------------- | --------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| $`K`$, context after a compaction                          | 139k                        | Measured[^sessions] (90% interval: 135k–142k): 128k on the first request after compaction plus 11k of extra context growth in the next few requests, including ~3k of re-read files.                                                                                                                                                    |
| $`g`$, context growth per request                          | 1,627                       | Measured (1,585–1,667): mean growth per request, excluding the first few requests after compaction (already counted in $`K`$).                                                                                                                                                                                                          |
| $`P`$, system prompt and tools                             | 33.5k                       | Measured (33.3k–33.5k).                                                                                                                                                                                                                                                                                                                 |
| $`h`$, average per-request cost per token                  | 1.11                        | Measured (1.09–1.12): cached reads blended with cache-lapse rewrites (excluding lapses on the first request after compaction). Most lapses happened within 1 hour, indicating cache invalidation rather than expiry.                                                                                                                    |
| $`N`$, output of the compaction request                    | 6.4k                        | Measured (6.3k–6.6k): median 11.9k-character summaries at 0.54 output tokens per character of summary, more than text's ~0.4 per character, because the request first generates an analysis that Claude Code drops. Across 13 rebuilt eval compactions, the ratio's 90% interval was 0.49–0.59 ($`N`$ = 5.8k–7.0k); none used thinking. |
| $`w`$, cache-write price                                   | 40 cached reads             | List price for 1-hour cache (25 cached reads for 5-minute cache).                                                                                                                                                                                                                                                                       |
| $`o`$, output-token price                                  | 100 cached reads            | List price.                                                                                                                                                                                                                                                                                                                             |
| $`\beta`$, context-effectiveness exponent                  | 0.5                         | Assumed base case (250k is half as effective as 1M).                                                                                                                                                                                                                                                                                    |
| $`\ell`$, probability of a cache write after an idle check | 57%                         | Measured (51%–63%): 112 of 198 idle pauses at context $`K`$ or larger where the next request came after the refreshed cache expired (76% on 5-minute cache).                                                                                                                                                                            |
| $`e`$, probability a session ends after an idle check      | 7%                          | Measured (4%–10%): 13 of those 198 idle pauses with no further requests (2% on 5-minute cache).                                                                                                                                                                                                                                         |
| $`c_0`$, fixed cost of a request                           | 131k cached reads (\$0.026) | Derived.                                                                                                                                                                                                                                                                                                                                |
| $`F_0`$, fixed cost of a compaction                        | 4.75M cached reads (\$0.95) | Derived.                                                                                                                                                                                                                                                                                                                                |

**Derived thresholds and actual-run 90% intervals**, by resampling sessions:

| Derived figure                                                          | Point estimate | 90% interval | Notes                                                       |
| ----------------------------------------------------------------------- | -------------- | ------------ | ----------------------------------------------------------- |
| $`X^*(0)`$, where turn-end checks start ($`\beta = 0`$)                 | 259k           | 253k–263k    | Minimizes cost per request                                  |
| $`X^*(0.5)`$, steady-state base case                                    | 380k           | 372k–386k    | Most efficient threshold in steady state at $`\beta = 0.5`$ |
| Replay most efficient turn-end threshold ($`\beta = 0.5`$)              | 280k           | 270k–320k    | Single-$`\beta`$ turn-end replay without idle checks        |
| Where idle checks start ($`\beta = 0`$, 1-hour cache)                   | 164k           | 160k–168k    | 155k on the 5-minute cache                                  |
| Actual-run cost savings vs. 1M (Nov 18–22, as sessions ran)             | 30%            | 28%–32%      | Costliest quarter of sessions: 16%–42% (median 33%)         |
| Actual-run cost savings vs. 400k (Nov 18–22, as sessions ran)           | −7%            | −10% to −5%  | Costliest quarter of sessions: −31% to +3% (median −10%)    |
| Actual-run cost savings vs. 1M (Nov 18–22, terminal, idle compaction)   | 18%            | 16%–20%      | Costliest quarter of sessions: 4%–30% (median 20%)          |
| Actual-run cost savings vs. 400k (Nov 18–22, terminal, idle compaction) | −11%           | −14% to −10% | Costliest quarter of sessions: −35% to −2% (median −12%)    |

</details>

### Fitting it to your sessions

`/sparkjoy report` fits this model to your last 14 days of transcripts and saves
your parameters so sparkjoy uses them instead of mine. Turn-end checks then
start at your $`X^*(0)`$ and idle checks start where your $`\ell`$ and $`e`$
first make compacting cheaper than keeping. Fitting needs at least one
compaction in the window, which measures $`K`$. Each figure is then a weighted
average of your measurement and mine,
$`(n \cdot \text{measured} + 5 \cdot \text{default}) / (n + 5)`$, where $`n`$
counts what the figure was measured from: compactions for $`K`$ and $`P`$,
summaries for $`N`$, sessions for $`g`$, $`h`$ and the tokens per request, and
idle pauses for $`\ell`$ and $`e`$. With 5 of them your measurement and mine
count equally; with 50, yours counts for 91%.

## Prices by model

<details>
<summary>Model prices, fixed compaction costs, and most efficient thresholds</summary>

| Model                 | Cached read (per 1M tokens) | Cache write (in cached reads) | Output token (in cached reads) | Fixed compaction cost | Most efficient threshold, $`X^*(0.5)`$ |
| --------------------- | --------------------------- | ----------------------------- | ------------------------------ | --------------------- | -------------------------------------- |
| Opus 5.5              | \$0.20                      | 40                            | 100                            | \$0.95                | 380k                                   |
| Sonnet 5.5            | \$0.10                      | 40                            | 100                            | \$0.47                | 380k                                   |
| Fable 5.2             | \$0.20                      | 80                            | 200                            | \$1.92                | 533k                                   |
| Haiku 5.5, above 100k | \$0.05                      | 20                            | 50                             | \$0.12                | 292k                                   |

Prices are for the 1-hour cache. Other sections use Opus 5.5, except the 14-day
replay in [My sessions](#my-sessions), which uses each session's own model.

</details>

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
$`J`$ only evaluates $`\eta`$ between 139k and 967k (fewer than three doublings),
a saturating curve behaves similarly over that range. The two forms differ on
whether doubling from 400k to 800k helps as much as doubling from 150k to 300k.
For comparison, a logarithmic curve $`\eta = \ln(x / 45\text{k})`$ matched to
$`\beta = 0.5`$ at 150k puts the most efficient threshold at 404k, cutting cost
per unit of effectiveness by 16.2% against 1M, compared with 380k cutting it by
13.9% under the power law.

</details>

<details>
<summary>Why check at every turn end, even minutes after a verdict to keep the context?</summary>

A session waiting on background commands, subagents, or monitors ends a turn
each time one reports, so sparkjoy can check several times in a few minutes.
Skipping a check saves a cached read of the context, but when the model would have
compacted, skipping leaves subsequent turns on the larger context until the next
check or an idle pause.

Replaying the 221 turn-end checks from my 50 sessions on December 3–4, 2026,
totaling \$1,300 in turn cost, under four skip rules:

| Skip a check when                                           | Skipped | Compactions put off | Saves   | Costs    | Net       |
| ----------------------------------------------------------- | ------- | ------------------- | ------- | -------- | --------- |
| a background task the session started is still running      | 126     | 29                  | \$12.34 | \$162.67 | −\$150.33 |
| it comes under 5 minutes after a verdict to keep            | 49      | 8                   | \$4.75  | \$5.15   | −\$0.40   |
| the context grew under 10k since a verdict to keep          | 54      | 11                  | \$5.24  | \$14.61  | −\$9.37   |
| it follows a verdict to keep and a turn of under 4 requests | 44      | 3                   | \$4.07  | \$1.44   | +\$2.63   |

Time and small context growth do not indicate whether work has finished: turns
that merge a PR or read passing CI are short and often trigger compaction. Even
the best rule saves only 0.2% of session cost while adding a cutoff that drifts
as sessions change, so sparkjoy checks at every turn end past $`X^*(0)`$.

</details>

[^sessions]:
    My 163 sessions from November 18 to 22, 2026 (67,388 requests across 144
    `claude agents` and 19 terminal sessions, all on the 1-hour cache).
    Measured parameters carry 90% intervals from resampling sessions.
    [`model/docs.py`](../model/docs.py) writes every figure to
    [`docs/figures.json`](../docs/figures.json). Costs use Opus 5.5 1-hour cache
    list prices, about 10× Claude subscription rates, unless noted; on a
    subscription, tokens count against usage
    limits rather than a direct bill, and the relative cost ratios are
    approximate. Replayed as sparkjoy ran, the sessions match logged transcript
    costs within 3%.

[^idle-model]:
    Claude Code's idle compaction compacts conversations of 200k+ tokens just
    before the 1-hour cache expires, in interactive terminal, VS Code, and
    desktop Code-tab sessions (when
    [`idleCompaction`](https://code.claude.com/docs/en/settings-reference#idlecompaction)
    is enabled, the default). It [does not
    run](https://github.com/anthropics/claude-code/issues/103866) in
    `claude agents` sessions, where 207 of my 236
    sessions in the 14-day window (and 144 of 163 in the parameter fit) ran. Because sparkjoy replaces idle compaction with its own idle
    check, enabling idle compaction in replay changes only the baselines without
    sparkjoy.

[^parts]:
    Every component except the context read is measured across all 67,388
    requests in my sessions. The post-compaction cache write is broken down by
    characters contributed per source to the first request after each of the 478
    compactions and the requests following it, converted at characters per token
    fitted to logged usage in [`model/context.py`](../model/context.py).
