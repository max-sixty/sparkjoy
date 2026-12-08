# When should Claude Code compact?

On December 1, Claude Code cut its default auto-compact window on most 1M-token models from 1M to 400K[^window]. Keeping conversations shorter lowers cached token reads, though a tighter fixed cap cuts off useful context during long, hard problems, fires mid-turn regardless of what Claude is doing, and triggers compaction more often.

I wanted to know what compaction costs and where a threshold should sit, so I built a prompt-cache cost model from my own transcripts[^sessions] and replayed two weeks of sessions against it. A few things surprised me:

- **400K is close to optimal for a single fixed threshold, but inflexible to how much context the work needs.** Finished tasks are cheaper to compact around 260k, while deep debugging gets more work done per dollar by keeping up to 1M.
- **A warm compaction costs about \$1[^prices] at almost any context size**, and half of it is re-caching instructions and skills. Once the prompt cache expires, a full-window compaction costs over \$8.
- **Forking a warm cached conversation for a short check costs about \$0.05 at 250k tokens** (\$0.20 at a full 1M window).
- **Claude reliably spots finished tasks and idle pauses, though mid-task keeps are harder.** In [evals](#testing-the-models-judgment), it matched 40 of 50 turn-end runs (all finished tasks, 14 of 24 keeps) and 24 of 26 idle runs.

I built a plugin ([sparkjoy](../README.md)) from this work, though hopefully you'll find the post interesting regardless. The thresholds below fit my own sessions while the cache mechanics carry over. If you'd rather compact by hand, [the rules of thumb](#compacting-by-hand) are near the end.

## Minimizing cost per request

Suppose extra context adds zero quality, so a request at 150k tokens gets as much done as one at 800k. Even then, compacting too early raises total cost because every reset has an upfront price. On Opus 5.5 with the 1-hour prompt cache, here is what a warm compaction costs across context sizes.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-dark/8f7d9ee1308c.svg">
  <img alt="A compaction's cost by part with the cache warm, against context size from 0 to 965k, in dollars (Opus 5.5, 1-hour cache; parts named in orange are fitted to my sessions), about $1 at any context: the compaction request's output, $0.13; the cache write of the context after it, $0.82, in three bands by source, the summary and the rest of the context $0.17, files re-attached or read again $0.12, and skills, instructions and memory $0.52; and the cache read of the context, the only part that grows; $1.09 in all at 700k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-light/4ef3168b7eb0.svg">
</picture>

A warm compaction costs about \$1 at almost any context size[^parts]. Only reading the cached conversation grows with context, and cached reads are cheap at \$0.20 per million tokens. Generating the summary adds \$0.13, so most of the bill lands on the _next_ request, which writes the reloaded context back into the cache at 40× the read price. In my setup, a session still holds about 139k tokens after a compaction, and re-caching skills, instructions, and memory alone is about half the total cost.

Because a reset leaves that reloaded base in place, compacting at 200k saves little per request and takes 73 requests to recover the ~\$1 cost. At 700k it pays back in 9 requests, though waiting that long means paying to re-read a large context across hundreds of requests. Three fixed thresholds show how compaction cost and read cost trade off across cycles.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-dark/5c48a809fc0d.svg">
  <img alt="Six panels, two rows by three columns, counting cost per request only (Opus 5.5, 1-hour cache). Columns: Compact early (175k), min(cost/request) (259k), and Full window (965k). Top row, the context: a sawtooth rising from 139k after compaction to each column's threshold and dropping back to 139k, with many short teeth when compacting early and one long tooth under the full window. Bottom row, cost per request in dollars: the request's own cost, rising with the context, with its share of the compaction ending its cycle on top, thick when compacting early and thin under the full window. A line marks each column's mean cost per request, lowest at 259k ($0.084 against $0.105 at 175k and $0.151 at 965k)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-light/4c3b1b3180b0.svg">
</picture>

Compacting at 175k pushes average cost to \$0.105 per request from frequent resets, while waiting for the full window lets reads climb to \$0.151. Plotting average cost across every fixed threshold traces the full curve.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-dark/d40b107d206c.svg">
  <img alt="Cost per request in dollars against the compaction threshold in tokens, counting cost per request only (Opus 5.5, 1-hour cache). A vertical line marks 139k, the context after a compaction. The average cost, a request's cost with its share of the compaction included, falls steeply from just above 139k to its minimum at 259k ($0.084 per request), then rises slowly to the full window at 965k ($0.151 per request), where a hollow dot marks it. The marginal cost, a straight grey line from 139k, rises through the minimum, where a filled dot marks the crossing." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-light/d303f8e0789e.svg">
</picture>

Average cost bottoms out at 259k tokens, where marginal cost meets the average at \$0.084 per request. Below that floor, compacting costs more than keeping the context even if extra tokens add zero value.

That same 40× cache-write ratio also makes pruning old tool outputs mid-session expensive. Prompt caching reuses only the unchanged prefix before an edit, so deleting an old tool result forces the next request to rewrite everything after it. Once more than ~130k tokens follow the edit, rewriting them adds about \$1, matching a full warm compaction while freeing far less context.

<details>
<summary>Equations and symbols for cost per request</summary>

The analytical model treats a session as repeating cycles: after a compaction, context starts at $`K`$ and grows by $`g`$ tokens per request until the next compaction at $`X`$. All costs are measured in cached reads (\$0.20 per million tokens on Opus 5.5).

| Symbol   | Definition                                                                                                                  |
| -------- | --------------------------------------------------------------------------------------------------------------------------- |
| $`x, X`$ | Request context size (tokens) growing from $`K`$ to compaction threshold $`X`$.                                             |
| $`K`$    | Post-compaction context size (139k in my sessions: 128k first request plus 11k of files re-read right afterward).           |
| $`g`$    | Context growth per request from tool results, read files, and output (1,627 tokens).                                        |
| $`P`$    | System prompt and tools kept in a cross-session cache so compaction does not rewrite them (33.5k tokens).                   |
| $`N`$    | Compaction request output, including dropped analysis plus summary (6.4k tokens).                                           |
| $`w, o`$ | Price of one cache-write token (40 cached reads on 1-hour cache) and one output token (100 cached reads).                   |
| $`h`$    | Mean per-request holding cost per token, blending normal reads (1) with occasional cache-lapse rewrites (1.11 in sessions). |
| $`c_0`$  | Fixed per-request cost: output, uncached input, and cache write for $`g`$ new tokens (131k cached reads, \$0.026).          |
| $`F_0`$  | Fixed compaction cost: $`F_0 = oN + (w - 1)(K - P)`$ (4.75M cached reads, \$0.95).                                          |

A request at context $`x`$ costs $`c(x) = h\,x + c_0`$, and a warm compaction at $`X`$ costs $`F(X) = F_0 + X`$. Average cost per request reaches its minimum where it meets the marginal cost of one more request:

$`\displaystyle X^*(0) = K + \sqrt{\frac{2g\,(F_0 + K)}{h}} = 138.7\text{k} + 119.9\text{k} = 259\text{k}`$

On a leaner setup reloading 60k–70k tokens, $`X^*(0)`$ drops to around 140k.

For deleting an old tool result instead of compacting at size $`x`$, rewriting $`T`$ tokens after the edit costs $`(w - 1)T`$ extra cached reads, breaking even with full compaction's immediate cost at $`T = (F_0 + x) / (w - 1)`$ (127k–147k tokens across $`x = 200\text{k}`$ to $`965\text{k}`$ on the 1-hour cache).

</details>

## Adding context effectiveness

A request at 150k tokens does not always get as much done as one at 800k. Once compaction drops useful history, later requests re-read files, repeat dead ends, or miss earlier constraints.

A simple power law models how much the work ahead needs old context. Each doubling of context has the same proportional effect on how much a request gets done, written as a factor of $`2^\beta`$. Plotted below relative to 1M, extra context adds nothing at $`\beta = 0`$. At $`\beta = 0.5`$, a 250k request gets half as much done as one at 1M, and at $`\beta = 1`$ effectiveness scales linearly.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-dark/68052c326244.svg">
  <img alt="Request effectiveness relative to 1M context against context size, for β of 0 (extra context adds nothing), 0.25, 0.5 (base case, drawn thicker), and 1 (scales linearly) on one blue ramp. β = 0 is flat at 100%; the others rise from 0 to 100% at 1M, β = 1 in a straight line. Doubling context multiplies effectiveness by 2^β." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-light/aab1465d7403.svg">
</picture>

Context rot, where stale or unrelated history hurts reasoning, sits below zero on the same scale ($`\beta < 0`$), pulling the right compaction point lower still or favoring a full reset over summarizing. [Salle et al.](https://arxiv.org/abs/2610.31778) find similar accuracy whether compaction fires at 160k or 380k, suggesting $`\beta`$ near zero in that range, though clutter from an unrelated task can still push it negative. The charts below focus on $`\beta \ge 0`$.

For those four values of $`\beta`$, the top panel below compares cycle-average cost against cycle-average effectiveness, and the bottom panel plots their ratio, cost per unit of effectiveness, indexed to 100% at the full window.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-dark/605e724add69.svg">
  <img alt="Two panels against the compaction threshold from 139k to 965k, each relative to the full window, where the session compacts at its end, 965k. Top, a request's cost and its effectiveness, each averaged over a cycle. The cost, its share of the compaction included, is the same at any β: it falls steeply from 139k to its lowest, 56% at 259k, and rises to 100% at 965k. The effectiveness, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker, is flat at 100% for β = 0, and for the others rises from 72%, 52% and 25% at 139k to 100% at 965k. The cost line drops below the lines for β of 0, 0.25 and 0.5 at 157k, 171k and 213k and stays below them to 965k, and it is above the line for β = 1 everywhere. Bottom, their ratio, cost per unit of effectiveness, for the same β. The first three fall steeply from 139k to a minimum and rise to 100% at 965k; dots mark the minima: 55.6% at 259k for β = 0, 69.9% at 295k for 0.25 and 86.2% at 380k for 0.5. β = 1 stays above 100% and falls to it at 965k. A vertical dashed orange line marks Claude Code's 400K default (367k)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-light/89c66d642863.svg">
</picture>

At $`\beta = 0.5`$, cost per unit of effectiveness hits its minimum at 380k tokens, right next to Claude Code's 400K default. The trough is wide and flat, with any fixed cap from 311k to 476k staying within 1 percentage point, so Anthropic picked a reasonable default for average work.

<details>
<summary>Effectiveness equation and thresholds by Claude model</summary>

With request effectiveness $`\eta(x) = (x / 1\text{M})^\beta`$, the optimal compaction threshold $`X^*(\beta)`$ minimizes cycle cost per unit of effectiveness:

$`\displaystyle J(X) = \frac{g\,F(X) + \int_K^X c(x)\,dx}{\int_K^X \eta(x)\,dx}`$

At the minimum, the marginal cost per unit of effectiveness of one extra request equals the cycle average: $`(c(X^*) + g) / \eta(X^*) = J(X^*)`$. On a leaner 60k–70k setup, $`X^*(0.5)`$ drops from 380k to 260k–275k.

**Thresholds across models (1-hour cache list prices, my session parameters):**

| Model                 | Cached read / 1M | Cache write (reads) | Output (reads) | Fixed compaction cost | $`X^*(0.5)`$ |
| --------------------- | ---------------- | ------------------- | -------------- | --------------------- | ------------ |
| Opus 5.5              | \$0.20           | 40                  | 100            | \$0.95                | 380k         |
| Sonnet 5.5            | \$0.10           | 40                  | 100            | \$0.47                | 380k         |
| Fable 5.2             | \$0.20           | 80                  | 200            | \$1.92                | 533k         |
| Haiku 5.5, above 100k | \$0.05           | 20                  | 50             | \$0.12                | 292k         |

</details>

## Deciding turn by turn

A coding session rarely stays at one $`\beta`$ for long. As the work shifts, the best threshold moves across the whole window, from the cost-only floor when old history adds nothing to the full window when work depends heavily on context. Halfway through debugging a failure or iterating on a design, losing exact tool output and earlier attempts is expensive. Once a PR merges and the next prompt starts a different task, old context adds little or nothing.

An alternative to a fixed ceiling is asking the session's own model whether the work ahead still needs the context. That is what sparkjoy does! Because the conversation is already cached at each turn end, forking it for a short check costs about \$0.05 at 250k tokens, or \$0.20 at 1M.

Inverting the minima from the previous chart gives a cutoff $`\beta^*(x)`$ for each context size. Treating the upcoming work as if its $`\beta`$ held through the cycle, compacting now gets more done per dollar whenever $`\beta`$ falls below that cutoff.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-dark/9fedeb368e34.svg">
  <img alt="Two stacked panels against context size from 0 to 965k showing how the turn-end β threshold joins the minima of the cost-per-effectiveness curves. Top, cost per unit of effectiveness relative to the full window for β of 0, 0.25, 0.5 (base case) and 1 on one blue ramp, with dots at their minima (259k for β = 0, 295k for 0.25, 380k for 0.5) and dotted drop lines descending into the panel below. Bottom, the turn-end β cutoff (compact when the work ahead's β is below this): below 259k sparkjoy does not check; from 259k the curve passes through those same minima (0 at 259k, 0.25 at 295k, 0.50 at 380k), 0.64 at 500k, and flattens toward 0.81 at 965k, the window limit. Shaded region below the curve is labeled COMPACT; the region above is labeled KEEP CONTEXT." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-light/7984d31f4a4e.svg">
</picture>

Once context passes the cost floor at a turn end, sparkjoy forks the session's own model, gives it the context size and the cutoff from this curve, asks it to estimate $`\beta`$ for the work ahead, and compacts if the estimate falls below the cutoff. Each verdict prints as a single dim line in the transcript:

```text
sparkjoy: Kept at 362k tokens · The README move is half done: unpushed files, a helper still running, and a page rebuild that hasn't been run yet · β 1.2 > 0.47
sparkjoy: Compacting at 404k tokens · Move is finished and pushed; file paths, commands and conventions fit in a summary, and files can be re-read · β 0.1 < 0.54
```

<details>
<summary>Prompt details and why sparkjoy checks at every turn end</summary>

The check runs via Claude Code's `$.model.fork` on the session's own model over the full cached transcript, asking for a single JSON object (`next`, `beta`, `compact`, `reason`). Because the power law prices lost context only as slower progress rather than mistakes, the prompt instructs Claude to assign $`\beta`$ of 2 to 3 when compacting risks a substantive error. The full turn-end and idle prompts are in [README.md](../README.md#the-prompt).

Skipping checks after short turns or while background tasks run saved at most 0.2% in a replay ([details](cost-model.md#questions-about-the-model)).

</details>

## Accounting for cache expiry

Everything so far assumes a warm prompt cache. Once a session sits idle past an hour, the cache expires, and compacting has to rewrite the conversation back into the cache before summarizing it. That pushes a 500k compaction from \$1.05 warm to \$4.69 cold and a full-window compaction past \$8.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-dark/b79be40bde05.svg">
  <img alt="A compaction's cost by part after a cache lapse, against context size from 0 to 965k, in dollars (Opus 5.5, 1-hour cache; parts named in orange are fitted to my sessions). At the bottom, as in the warm compaction chart above, the compaction request's output and the cache write of the context after it, in three bands, about $0.95 together at any context. Above them, the cache write of the context after a lapse grows with the context, and the cache read of the context lies on top. In all, $2.29 at 200k against $0.99 while the cache holds the context, $4.69 at 500k against $1.05, and about $8.41 at 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-light/c9e6582fc2b9.svg">
</picture>

Checking at 55 minutes, just before expiry, reads the context warm and resets the cache timer. Keeping the context costs nothing extra if the session resumes within the next hour, and forces a cold write if it resumes later. Across 198 pauses in my sessions that reached 55 minutes:

- 37% resumed during the next hour, where keeping stayed cheap.
- 57% resumed after the renewed cache lapsed, paying a cold rewrite.
- 7% never resumed.

The top panel below weighs keeping against compacting. The green line is the expected cold-rewrite cost of keeping, or the 57% chance of a lapse times the cost to rewrite the conversation. Each blue curve is what compacting gives up at a given $`\beta`$: the work lost by restarting now if the session resumes, plus the summary wasted in the 7% of pauses that never resume. Where a blue curve drops below the cold-write line, compacting costs less than keeping.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-dark/d6841f982ef8.svg">
  <img alt="Two stacked panels against context size when a session goes idle from 0 to 965k (1-hour cache). Top, what compacting gives up for β of 0, 0.25, 0.5 (base case) and 1 on one blue ramp against the green expected cold-write cost line ($0.46 at 139k to $4.11 at 965k); β = 1 peaks at $3.02 near 515k and crosses green at 653k, while β = 0, 0.25 and 0.5 cross at 164k, 171k and 185k, each dropping a dotted line into the panel below. Bottom, the idle β cutoff shaded pink for COMPACT below the curve and labeled KEEP CONTEXT above, alongside the dashed active turn-end cutoff: below 164k sparkjoy does not check, and from 164k the cutoff passes through those crossings (0 at 164k, 0.25 at 171k, 0.5 at 185k, 1 at 653k) before climbing past 1.5 as auto-compact nears." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-light/00fb6e5a28c1.svg">
</picture>

That cold-write risk pulls every threshold down. An idle session compacts routine work from 164k tokens, down from 259k while active, and average work from 185k. Even context-heavy work ($`\beta = 1`$), which an active session keeps to 1M, crosses the cold-write line at 653k when idle. Its curve peaks near 515k because at that point the session has already paid through the inefficient low-context start and still has the productive stretch to the full window ahead.

Claude Code's built-in [`idleCompaction`](https://code.claude.com/docs/en/settings-reference#idlecompaction) compacts interactive sessions past 200k before the 1-hour cache expires, close to 185k for average work, though it [does not run](https://github.com/anthropics/claude-code/issues/103866) in `claude --bg` or agent-view sessions and cannot tell finished work from an active investigation.

<details>
<summary>Why the β = 1 curve peaks near 515k</summary>

At $`\beta = 1`$, effectiveness scales linearly with context, so a request right after compaction at 139k gets only 14% as much done as one at 1M. Its cost, however, does not start at zero: every request still pays a fixed cost for output and cache writes (\$0.026) on top of reading the context, bringing a request at 139k to \$0.057 against \$0.038 of value priced at the full-cycle average.

Every request from 139k to 515k therefore costs more than its value at the cycle average. Above 515k, requests produce more value than they cost (rising to \$0.264 of value against \$0.240 of cost at 965k), offsetting those earlier low-efficiency requests. Sitting at 515k is the worst moment to compact: the session has already paid for the entire low-efficiency stretch from 139k to 515k, and the entire high-efficiency stretch from 515k to 965k still lies ahead, so compacting gives up \$3.02 (over \$2 of unrealized gain on top of the \$0.92 starting loss). Past 515k, fewer high-efficiency requests remain before the session compacts anyway at 965k (\$0.02).

For $`\beta \le 0.5`$, effectiveness starts much higher at 139k (37% at $`\beta = 0.5`$, 61% at 0.25, 100% at 0), so even the first request after compaction produces more value than it costs (\$0.067 of value vs. \$0.057 at $`\beta = 0.5`$). With no low-efficiency start to offset, what compacting gives up only falls as context grows.

</details>

<details>
<summary>Idle inequality and continuation value V(x)</summary>

Let $`\ell`$ be the probability an idle session resumes after the renewed cache lapses (112 of 198, or 57%, on 1-hour; 76% on 5-minute), and $`e`$ be the probability it never resumes (13 of 198, or 7%, on 1-hour; 2% on 5-minute). Compacting while idle pays off when the expected cold-write cost of keeping is at least what compacting gives up:

$`\displaystyle \ell\,(w - 1)(x - P) \ge (1 - e)\,V(x) + e\,(x + oN)`$

where $`V(x)`$ is the value of continuing the current cycle from $`x`$ instead of restarting at $`K`$, priced at $`J(X^*)`$:

$`\displaystyle V(x) = \frac{1}{g} \max_{x \le X \le 965\text{k}} \int_x^X \big(J(X^*)\,\eta(y) - c(y) - g\big)\,dy`$

On the 5-minute cache, higher lapse probability lowers the idle threshold slightly further, from 164k to 155k.

</details>

## Replaying two weeks of sessions

Recorded transcripts replace smooth cycles with uneven turn lengths, long tool loops that overshoot thresholds, cache invalidations, and sessions that end early. Below is one recorded session with sparkjoy's verdicts beside replays of the same requests under Claude Code's 400K default and the full 1M window.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-dark/038d47c6c496.svg">
  <img alt="Context per request over the first 1,169 of one session's 3,506 requests, in two panels that share the bold pink line with sparkjoy. Dots on it mark the 34 times sparkjoy checked whether to compact; 24 times the session kept going, 16 of them in a row as it grew from 445k to 700k, and 10 times it compacted, at sizes from 206k to 713k. Top, a pale blue replay at the 400K default compacts each time the context reaches about 370k, 9 times. Bottom, a pale orange replay at the full 1M window climbs to about 965k, the end of the context window, and compacts there twice. Solid dots mark sparkjoy compactions and hollow dots mark replayed compactions." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-light/6e0e4c4ac3b9.svg">
</picture>

Because every request reads the full context, the area under each curve is total tokens read. In that stretch, sparkjoy kept the session running past 445k up to 700k across 16 straight checks while the work still needed it, then compacted at natural breaks and idle pauses as low as 206k once tasks finished. Over the full session, the 400K default would have compacted mid-turn 24 times, while sparkjoy never did.

Replaying 234 sessions over two weeks holds the requests fixed and moves only the compactions.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/replay-summary-dark/051aae39a61d.svg">
  <img alt="Four-panel horizontal comparison of sparkjoy, 400K default, and Full 1M window across 234 replayed sessions over two weeks. Work per dollar relative to Full 1M window: sparkjoy 123% (+19% vs. 400K), 400K default 103%, Full 1M window 100%. Two-week cost: sparkjoy $12,541 (67%, including $132 or 1.1% for checks), 400K default $12,072 (64%), Full 1M window $18,738 (100%). Mid-turn compactions: sparkjoy 18, 400K default 750, Full 1M window 147. Context after verdicts (compact vs. keep): sparkjoy 224k compact vs. 363k keep, 400K default 254k vs. 259k, Full 1M window 559k vs. 520k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/replay-summary-light/b6cf1cfd09e8.svg">
</picture>

Under the 400K default, 750 of 801 compactions (94%) would have fired mid-turn, compared with 18 under sparkjoy. sparkjoy kept larger contexts when Claude wanted to continue, compacted finished work earlier, and ran 13% of requests above 400k. Cost came out 22% to 33% below the full 1M window and 4% to 8% above 400K, depending on whether built-in idle compaction runs. Scoring modeled work per dollar with a mid-turn interruption penalty puts sparkjoy 19% ahead of 400K. Without that penalty, the two break even while sparkjoy avoids the interruptions.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-dark/b2f8454cd2eb.svg">
  <img alt="Work done against cost across 234 sessions as they ran, each as a share of the full window's on a square 50% to 100% grid. The full 1M window sits at 100% of both, on the 1:1 diagonal of equal work per dollar, with an arrow pointing away from it toward more efficient. The 400K default sits slightly above the diagonal at 64% cost and 67% work done, and sparkjoy sits higher above it at 67% cost and 82% work done, labeled +19% work per dollar vs. 400K." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-light/ff25fd84a322.svg">
</picture>

### Limits of the replay

Most of that 19% comes from the mid-turn penalty, which even a fixed threshold avoids if compaction waits for turn ends. Asking the model separates finished work from deep debugging, averaging 363k after keep verdicts compared with 224k after compact verdicts, though the replay alone does not show that separation adding modeled work per dollar beyond turn-end timing.

The replay also takes Claude's own $`\beta`$ estimates at face value rather than running controlled A/B tasks. Full derivations, replay variants, and sensitivity analysis are in [`docs/cost-model.md`](cost-model.md).

<details>
<summary>Replay methodology and prior work</summary>

**Replay variants and modeled work:** The 234-session window (November 22 to December 6, 2026; 125,891 requests, 207 in agent view, 1,834 verdicts, 1,007 sparkjoy compactions) models work using the $`\beta`$ Claude gave after a verdict (125 turns, since logging $`\beta`$ started on December 4), 0.5 on other turns, and at least 1.5 (the median of 11 mid-turn samples from Claude) on the remaining requests of a turn interrupted mid-turn. Policies are compared request-by-request with a cost-weighted Fisher index (excluding summaries and cache writes) combined across policies via a GEKS geometric mean: sparkjoy gets 19% more modeled work per dollar than 400K and 23% more than 1M, dropping to +0.18% vs. 400K (+11% vs. 1M) without the mid-turn penalty. Replayed as if all 234 sessions ran in an interactive terminal (with Claude Code's 200k idle compaction on both baselines), sparkjoy costs 8% more than 400K (\$12,541 vs. \$11,647) and 22% less than 1M, cutting mid-turn compactions from 655 to 18 (+13% modeled work per dollar vs. 400K, +7% vs. 1M). In the 163-session sample at uniform $`\beta = 0.5`$ (with fixed idle compaction from 164k), waiting for turn ends at 350k raises modeled savings against 1M from 7.5% (360 mid-turn compactions) to 16.6% (0 mid-turn compactions).

**Fitted parameters:** Parameters and 90% bootstrap intervals from my 163 sessions (Nov 18–22, 2026) are in [`docs/cost-model.md`](cost-model.md#parameter-values).

**Prior work:** [Cheng (July 2026)](https://doi.org/10.5281/zenodo.21236704) frames restarting a prompt-cached session as an economic order quantity and ski-rental problem, and [Nadir's cost rule](https://getnadir.com/blog/mask-dont-summarize-agent-context-cache-cost/) treats every context size as equally effective. Empirical studies ([Satish et al.](https://arxiv.org/abs/2609.32961), [Nguyen et al.](https://arxiv.org/abs/2609.26779), [Salle et al.](https://arxiv.org/abs/2610.31778), [Liu](https://arxiv.org/abs/2608.16370)) sweep fixed compaction thresholds on benchmarks or inspect what summaries drop. None model context-dependent effectiveness or restrict compaction to turn ends.

</details>

## Testing the model's judgment

To test verdict quality outside the replay, I built an [eval suite](../evals/README.md) from 25 turn-end cases and 13 idle cases drawn from my open-source sessions (mostly recorded moments labeled with hindsight from what the session did next, plus two synthetic high-context cases and turn-end moments re-asked as idle). Each case replays the exact request the live fork sends.

Across two runs per case, the shipped prompt matched 40 of 50 turn-end runs and 24 of 26 idle runs. It caught every finished task. Keeping mid-task work was harder, matching 14 of 24 keep runs with every miss compacting early.

Two findings from those evals shaped the prompt. First, varying the stated context size and payback math from 300k to 900k tokens did not move Claude's verdict with size. It judged whether the work was done and ignored the cost curve until the window limit was a few requests away. That is why sparkjoy splits the job, computing the size cutoff $`\beta^*(x)`$ in code while asking Claude to estimate $`\beta`$ for the work ahead and return a verdict against that cutoff. Second, requiring intermediate reasoning fields (naming what comes next and judging context need, now `next` and $`\beta`$) before the verdict raised mid-task accuracy from 3 of 16 to 13 of 16 in an earlier prompt ablation.

## Compacting by hand

If you manage compaction yourself with `/compact` or `/clear`, three rules capture most of the model:

- **While you're working, skip `/compact` below ~260k.** The reload cost takes too many requests to recover. If stale history is getting in the way, use `/clear`.
- **Reset between tasks instead of mid-task.** Use `/clear` between unrelated tasks and `/compact` when staying in the same thread or project, and raise Claude Code's cap with `/autocompact` so the 400K ceiling does not fire mid-debug.
- **Compact before a break that will outlast the cache.** If you know you are stepping away for more than an hour and plan to resume, compact above ~150k for average work and past ~430k even mid-debug. The higher 185k and 650k cutoffs above apply to uncertain pauses.

These thresholds depend on the cache-write-to-read ratio and your reloaded context size rather than raw dollar prices, so they scale down on leaner setups. On a Claude subscription, they carry over only to the extent usage limits weight cache writes and reads in similar ratios. They are easy to apply by hand in one terminal, while sparkjoy automates them across parallel and background sessions.

## Trying sparkjoy

[sparkjoy](../README.md) is MIT-licensed and installs in Claude Code:

```text
/plugin install sparkjoy --marketplace max-sixty/sparkjoy
```

It also runs in the Pi coding agent via `pi install npm:@max-sixty/sparkjoy`.

To see your own numbers first, run `/sparkjoy report`. It reads your last 14 days of local transcripts without uploading anything, fits your own thresholds, and shows what compacting at them would have saved. Run `/sparkjoy classify` to watch verdicts live without compacting, then switch to `/sparkjoy on` when you want it to act.

See [README.md](../README.md) for compatibility, settings, network access, and undoing a compaction.

[^window]:
    [Claude Code 2.1.334](https://github.com/anthropics/claude-code/releases/tag/v2.1.334)
    (December 1, 2026) rolled out a ~400K default auto-compact window to most
    current 1M-token models, compacting at ~367k (down from ~965k on the 1M
    window). `/config` shows it as Auto-compact window.

[^sessions]:
    Model parameters are fitted to 163 of my sessions from November 18 to 22,
    2026 (67,388 requests, 144 in agent view, all on the 1-hour cache).
    [`model/docs.py`](../model/docs.py) writes every figure to
    [`docs/figures.json`](figures.json).

[^prices]:
    Dollar figures in the model sections use Opus 5.5 1-hour cache list
    prices; the 14-day replay prices each session at its own model's API rates. On a Claude subscription, tokens count against usage
    limits rather than a bill, so the dollar figures do not apply directly and
    the exact cache-write-to-read ratio is not published.

[^parts]:
    Every component except the context read is measured across 67,388 requests
    in my sessions. In my setup, the ~139k reloaded tokens span the system
    prompt, tools, instructions, skills, summary, and re-attached or re-read
    files. The post-compaction cache write is broken down by
    characters contributed per source to the first request after each of 478
    compactions and the requests following it, converted at characters per
    token fitted to logged usage ([`model/context.py`](../model/context.py)).
