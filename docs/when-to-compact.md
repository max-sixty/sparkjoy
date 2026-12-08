# When should Claude Code compact?

On December 1, Claude Code cut its default auto-compact window on most 1M-token models from 1M to 400K[^window]. Compacting earlier lowers cached token reads on long conversations, but a fixed cap fires mid-turn regardless of what Claude is doing, and a lower cap fires more often.

I wanted to know what compaction actually costs and where a threshold should sit, so I built a prompt-cache cost model from my own transcripts[^sessions] and replayed two weeks of sessions against it. A few things surprised me:

- **A warm compaction costs about \$1[^prices] at almost any context size, and half of it is re-caching instructions and skills.** Once the prompt cache expires, a full-window compaction costs over \$8.
- **400K is close to optimal for average work, but inflexible to how much context the work needs.** Finished tasks are cheaper to compact around 260k, while deep debugging gets more work done per dollar by keeping up to 1M.
- **Forking a warm cached conversation for a short check costs about \$0.05 at 250k tokens** (\$0.20 at a full 1M window).

I built a plugin ([sparkjoy](../README.md)) from the work; hopefully you'll find the post interesting regardless. The thresholds below fit my own sessions, though the cache mechanics carry over; if you'd rather compact by hand, [the rules of thumb](#compacting-by-hand) are near the end.

## Minimizing cost per request

Suppose extra context adds zero quality: a request at 150k tokens gets just as much done as one at 800k. Even then, when should a session compact to keep costs lowest?

Here is what a warm compaction costs across context sizes on Opus 5.5 with the 1-hour prompt cache:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-dark/b9e176d2f1cc.svg">
  <img alt="A compaction's cost by part with the cache warm, against context size from 0 to 965k, in dollars (Opus 5.5, 1-hour cache; parts named in orange are fitted to my sessions), about $1 at any context: the compaction request's output, $0.13; the cache write of the context after it, $0.82, in three bands by source, the summary and the rest of the context $0.17, files re-attached or read again $0.12, and skills, instructions and memory $0.52; and the cache read of the context, the only part that grows; $1.09 in all at 700k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-light/3b22ad46d697.svg">
</picture>

A warm compaction costs about \$1 at almost any context size[^parts]: the only part that grows with context is reading the cached conversation, which is cheap (\$0.20 per million tokens on Opus 5.5). Generating the summary is only \$0.13; most of the cost is the _next_ request writing the reloaded context back into the cache. In my setup, re-caching skills, instructions, and memory alone is about half the cost of every compaction.

Cache-write pricing (40 times a cached read on the 1-hour cache) also makes pruning old tool outputs mid-session expensive. Prompt caching reuses only the unchanged prefix before the first edit, so deleting an old tool result forces the next request to rewrite everything after it. Rewriting ~130k tokens costs about \$1 extra over reading them (\$8/M to write vs. \$0.20/M to read), matching a full warm compaction. Deleting any old tool result with more than ~130k tokens after it therefore costs as much on the next request as compacting the whole session, while freeing far less context.

Compacting a small context saves few tokens on each later request, so paying back that ~\$1 reload cost takes many requests:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-payback-dark/d0edace31369.svg">
  <img alt="Later requests until a compaction pays for itself, against the context it compacts. The curve falls steeply from above 100 just past 139k, the context after a compaction, to 73 requests at 200k, where each later request reads 61k less, 18 at 400k, reading 261k less, and 9 at 700k, reading 561k less, then flattens toward 6 near 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-payback-light/ce4a66bc2320.svg">
</picture>

My sessions still hold about 139k tokens right after a compaction (system prompt, tools, instructions, skills, summary, and recent files). Compacting at 200k saves reading only 61k tokens per request, so it takes 73 requests just to recover the reload cost. At 700k it pays back in 9 requests, fewer than a median turn's 11.

Compacting too early repeats that ~\$1 reload cost too often; waiting too long forces every request to re-read a large context. Here is how four fixed thresholds trade compaction cost against read cost:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-dark/eaa7f3841649.svg">
  <img alt="Eight panels, two rows by four columns, counting cost per request only (Opus 5.5, 1-hour cache). Columns: Compact early (175k), min(cost/request) (259k), Compact late (400k), and Full window (965k). Top row, the context: a sawtooth rising from 139k after compaction to each column's threshold and dropping back to 139k, with many short teeth when compacting early and one long tooth under the full window. Bottom row, cost per request in dollars: the request's own cost, rising with the context, with its share of the compaction ending its cycle on top, thick when compacting early and thin when late. A line marks each column's mean cost per request, lowest at 259k ($0.084 against $0.105 at 175k, $0.092 at 400k, and $0.151 at 965k)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-light/97ba5346842b.svg">
</picture>

Plotting average cost per request against every fixed threshold puts the minimum at 259k in my sessions, where the marginal cost of one more request meets the average. That nearly halves average cost per request against the full 1M window (\$0.084 vs. \$0.151). Below 259k, compacting costs more than keeping the context even if extra tokens add zero value (on a leaner setup reloading 60k–70k tokens, that minimum drops to around 140k).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-dark/d40b107d206c.svg">
  <img alt="Cost per request in dollars against the compaction threshold in tokens, counting cost per request only (Opus 5.5, 1-hour cache). A vertical line marks 139k, the context after a compaction. The average cost, a request's cost with its share of the compaction included, falls steeply from just above 139k to its minimum at 259k ($0.084 per request), then rises slowly to the full window at 965k ($0.151 per request), where a hollow dot marks it. The marginal cost, a straight grey line from 139k, rises through the minimum, where a filled dot marks the crossing." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-light/d303f8e0789e.svg">
</picture>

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

For deleting an old tool result instead of compacting at size $`x`$, rewriting $`T`$ tokens after the edit costs $`(w - 1)T`$ extra cached reads, breaking even with full compaction's immediate cost at $`T = (F_0 + x) / (w - 1)`$ (127k–147k tokens across $`x = 200\text{k}`$ to $`965\text{k}`$ on the 1-hour cache).

</details>

## Adding context effectiveness

A request at 150k does not always get as much done as one at 800k. Once compaction drops useful history, later requests re-read files, repeat dead ends, or miss earlier constraints.

To put a number on how much the work ahead needs the old context, suppose doubling the context makes a request $`2^\beta`$ times as effective, plotted below relative to a request at 1M. At $`\beta = 0`$, extra context adds nothing. At $`\beta = 0.5`$, a request at 250k gets half as much done as one at 1M. At $`\beta = 1`$, effectiveness scales linearly with context:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-dark/68052c326244.svg">
  <img alt="Request effectiveness relative to 1M context against context size, for β of 0 (extra context adds nothing), 0.25, 0.5 (base case, drawn thicker), and 1 (scales linearly) on one blue ramp. β = 0 is flat at 100%; the others rise from 0 to 100% at 1M, β = 1 in a straight line. Doubling context multiplies effectiveness by 2^β." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-light/aab1465d7403.svg">
</picture>

For those four values of $`\beta`$, the chart below compares average cost per request against average effectiveness over repeating cycles:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-dark/f99ac8ce74af.svg">
  <img alt="Two panels against the compaction threshold from 139k to 965k, each relative to the full window, where the session compacts at its end, 965k. Top, a request's cost and its effectiveness, each averaged over a cycle. The cost, its share of the compaction included, is the same at any β: it falls steeply from 139k to its lowest, 56% at 259k, and rises to 100% at 965k. The effectiveness, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker, is flat at 100% for β = 0, and for the others rises from 72%, 52% and 25% at 139k to 100% at 965k. The cost line drops below the lines for β of 0, 0.25 and 0.5 at 157k, 171k and 213k and stays below them to 965k, and it is above the line for β = 1 everywhere. Bottom, their ratio, cost per unit of effectiveness, for the same β. The first three fall steeply from 139k to a minimum and rise to 100% at 965k; dots mark the minima: 55.6% at 259k for β = 0, 69.9% at 295k for 0.25 and 86.2% at 380k for 0.5. β = 1 stays above 100% and falls to it at 965k. A vertical dashed orange line marks Claude Code's 400K default (367k)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-light/51e1a0d3db1e.svg">
</picture>

In the bottom panel, cost per unit of effectiveness at $`\beta = 0.5`$ hits its minimum at 380k tokens, right next to Claude Code's 400K default (~367k), and the bottom of the curve is wide and flat: any fixed cap from 311k to 476k stays within 1 percentage point. As a single default for average work, Anthropic picked a reasonable number.

What about context rot, where stale or unrelated history hurts reasoning rather than helping? In the model, that is $`\beta < 0`$: harmful context pulls the right compaction point below 259k, or makes clearing the session outright better than summarizing it. Studies measuring what compaction drops ([Salle et al.](https://arxiv.org/abs/2610.31778)) find similar accuracy whether compaction fires at 160k or 380k, pointing to $`\beta`$ near zero in that range rather than negative, though clutter from an unrelated task can still push $`\beta`$ below zero.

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

A coding session rarely stays at one $`\beta`$ for long, and the best threshold moves across the whole window with it: down to 259k when old history does not help ($`\beta = 0`$), and all the way to 1M when work depends heavily on context ($`\beta = 1`$, where compacting at 400K costs 30% more per unit of work than keeping the full window). While the agent is halfway through debugging a failure or iterating on a design, losing exact tool output and earlier attempts is expensive. Once a PR is merged and the next prompt starts a different task, old context adds little or nothing.

An alternative to a fixed ceiling is asking the session's own model whether the work ahead still needs the context. That is what sparkjoy does. Checking with the full conversation at every turn end sounds expensive, but the conversation is already in the cache, so forking it for a short verdict costs about \$0.05 at 250k (or \$0.20 at 1M) on Opus 5.5.

Read the other way, the model above gives each context size a cutoff $`\beta^*(x)`$: when the work ahead has a $`\beta`$ below it, compacting now gets more done per dollar than compacting at any later point:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-dark/9fedeb368e34.svg">
  <img alt="Two stacked panels against context size from 0 to 965k showing how the turn-end β threshold joins the minima of the cost-per-effectiveness curves. Top, cost per unit of effectiveness relative to the full window for β of 0, 0.25, 0.5 (base case) and 1 on one blue ramp, with dots at their minima (259k for β = 0, 295k for 0.25, 380k for 0.5) and dotted drop lines descending into the panel below. Bottom, the turn-end β cutoff (compact when the work ahead's β is below this): below 259k sparkjoy does not check; from 259k the curve passes through those same minima (0 at 259k, 0.25 at 295k, 0.50 at 380k), 0.64 at 500k, and flattens toward 0.81 at 965k, the window limit. Shaded region below the curve is labeled COMPACT; the region above is labeled KEEP CONTEXT." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-light/7984d31f4a4e.svg">
</picture>

Below 259k, sparkjoy does not check at turn ends. Above it, sparkjoy forks the session's own model, gives it the context size and the cutoff from this curve, asks it to estimate $`\beta`$ for the work ahead, and compacts if the estimate falls below the cutoff.

In practice, each verdict prints as a single dim line in the transcript:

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

So far the prompt cache has stayed warm. When a session sits idle past an hour (or five minutes on the 5-minute cache), the cache expires. Once it lapses, compacting has to rewrite the conversation back into the cache before summarizing it, pushing a 500k compaction from \$1.05 warm to \$4.69 cold and a full-window compaction past \$8:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-dark/a90dc692fb7b.svg">
  <img alt="A compaction's cost by part after a cache lapse, against context size from 0 to 965k, in dollars (Opus 5.5, 1-hour cache; parts named in orange are fitted to my sessions). At the bottom, as in the warm compaction chart above, the compaction request's output and the cache write of the context after it, in three bands, about $0.95 together at any context. Above them, the cache write of the context after a lapse grows with the context, and the cache read of the context lies on top. In all, $2.29 at 200k against $0.99 while the cache holds the context, $4.69 at 500k against $1.05, and about $8.41 at 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-light/7b050a7e87ec.svg">
</picture>

Checking right before expiry (at 55 minutes on the 1-hour cache, or 4 minutes on the 5-minute cache) reads the context while it is still warm and resets the cache timer. Keeping the context costs nothing extra if the session resumes before the renewed cache expires, and forces a cold write if it resumes later. Of 198 pauses in my sessions that reached 55 minutes:

- 37% (73) resumed during the next hour, where keeping stayed cheap.
- 57% (112) resumed after the renewed cache lapsed, paying a cold rewrite.
- 7% (13) never resumed.

The chart below weighs keeping against compacting. The green line is the expected cost of rewriting the cache when keeping the context. Each blue curve is what compacting gives up for one $`\beta`$, starting near \$0.92 at 139k where compacting trims nothing. Where a curve drops below the line, compacting the idle session costs less than keeping it:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-dark/60d119064cc8.svg">
  <img alt="What compacting an idle session gives up vs. the expected cost of a cold write, in dollars, against context size when the session goes idle (1-hour cache), in two panels: on the left from 139k to 250k, with a key, and on the right from 139k to 965k, where the left panel's range is shaded. The expected cost of a cold write is a green line rising from $0.46 at 139k to $4.11 at 965k. What compacting gives up is a curve for each β of 0, 0.25, 0.5 and 1, on one blue ramp, darker for a larger β on the light page and lighter on the dark one, with the base case, β = 0.5, drawn thicker; each is valued to 965k, where the session compacts on its own. Each starts at $0.92 at 139k. The curves for β of 0, 0.25 and 0.5 fall below $0.05 by 240k, 270k and 340k, and cross the line at 164k, 171k and 185k, marked and named in the left panel, where the curve for β = 1 rises off its top. In the right panel the curve for β = 1 rises to $3.02 near 510k, crosses the line at 653k, and falls to $0.02 at 965k. A dot marks each crossing, from which an idle session compacts work at that β." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-light/eb9e7651bfdc.svg">
</picture>

An idle session compacts routine work from 164k tokens (versus 259k while active) and average work from 185k. Even context-heavy work ($`\beta = 1`$) crosses the cold-write line at 653k when sitting idle, where an active session would keep it all the way to 1M.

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

Recorded transcripts add uneven turn lengths, long tool loops that overshoot thresholds, cache invalidations, and sessions that end early. Here is one session (first 1,169 of 3,506 requests) with sparkjoy's verdicts beside replays of the same requests under Claude Code's 400K default and the full 1M window:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-dark/038d47c6c496.svg">
  <img alt="Context per request over the first 1,169 of one session's 3,506 requests, in two panels that share the bold pink line with sparkjoy. Dots on it mark the 34 times sparkjoy checked whether to compact; 24 times the session kept going, 16 of them in a row as it grew from 445k to 700k, and 10 times it compacted, at sizes from 206k to 713k. Top, a pale blue replay at the 400K default compacts each time the context reaches about 370k, 9 times. Bottom, a pale orange replay at the full 1M window climbs to about 965k, the end of the context window, and compacts there twice. Solid dots mark sparkjoy compactions and hollow dots mark replayed compactions." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-light/6e0e4c4ac3b9.svg">
</picture>

Because every request reads the full context, the area under each curve is total tokens read. In that stretch, sparkjoy kept the session running past 445k up to 700k across 16 straight checks while the work still needed it, then compacted at natural breaks and idle pauses as low as 206k once tasks finished. Over the full session, the 400K default would have compacted mid-turn 24 times; sparkjoy never did.

Replaying two weeks of sessions (November 22 to December 6, 2026: 234 sessions, 125,891 requests) holds the requests fixed and moves only the compactions:

| Metric                                        | sparkjoy       | 400K default   | Full 1M window  |
| --------------------------------------------- | -------------- | -------------- | --------------- |
| Mid-turn compactions                          | 18             | 750            | 147             |
| Mean context, turns after Claude said keep    | 363k           | 259k           | 520k            |
| Mean context, turns after Claude said compact | 224k           | 254k           | 559k            |
| Cost, including \$132 (1.1%) for checks       | 67% (\$12,541) | 64% (\$12,072) | 100% (\$18,738) |

Under the 400K default, 94% of compactions (750 of 801) would have fired mid-turn. sparkjoy cut that to 18, kept larger contexts when Claude wanted to continue while compacting finished work earlier, and ran 13% of requests above 400k. Cost came out 22% to 33% below the full 1M window and 4% to 8% above 400K, depending on whether Claude Code's built-in idle compaction runs. The cost model also scores the work each request gets done, using the $`\beta`$ from Claude's verdicts where it gave one and 0.5 elsewhere. If a mid-turn compaction sets back the rest of its turn as much as Claude estimated when asked mid-turn, sparkjoy gets 19% more work per dollar than 400K. Without that penalty the two get the same work per dollar; sparkjoy then adds fewer interruptions, which the score does not count.

### Limits of the replay

Most of that 19% comes from the mid-turn penalty, and compacting only at turn ends avoids the penalty even with a fixed threshold. Asking the model is meant to separate finished work from deep debugging (visible in the 363k vs. 224k context split above), though the replay alone does not show that separation adding modeled work per dollar beyond turn-end timing.

The replay also takes Claude's own $`\beta`$ estimates at face value rather than running controlled A/B tasks. To check verdict quality outside the replay, I run an [eval suite](../evals/README.md) on real session moments: the shipped prompt compacted in all 26 turn-end runs labelled compact, kept the context in 14 of 24 labelled keep (so every turn-end miss compacted early), and matched 24 of 26 runs in idle sessions.

Full derivations, replay variants, and sensitivity analysis are in [`docs/cost-model.md`](cost-model.md).

<details>
<summary>Replay methodology and prior work</summary>

**Replay variants and modeled work:** The 234-session window (207 in agent view, 1,834 verdicts, 1,007 sparkjoy compactions) models work using the $`\beta`$ Claude gave after a verdict (125 turns, since logging $`\beta`$ started on December 4), 0.5 on other turns, and at least 1.5 (the median of 11 mid-turn samples from Claude) on the remaining requests of a turn interrupted mid-turn. Policies are compared request-by-request with a cost-weighted Fisher index (excluding summaries and cache writes) combined across policies via a GEKS geometric mean: sparkjoy gets 19% more modeled work per dollar than 400K and 23% more than 1M, dropping to +0.18% vs. 400K (+11% vs. 1M) without the mid-turn penalty. Replayed as if all 234 sessions ran in an interactive terminal (with Claude Code's 200k idle compaction on both baselines), sparkjoy costs 8% more than 400K (\$12,541 vs. \$11,647) and 22% less than 1M, cutting mid-turn compactions from 655 to 18 (+13% modeled work per dollar vs. 400K, +7% vs. 1M). In the 163-session sample at uniform $`\beta = 0.5`$ (with fixed idle compaction from 164k), waiting for turn ends at 350k raises modeled savings against 1M from 7.5% (360 mid-turn compactions) to 16.6% (0 mid-turn compactions).

**Fitted parameters:** Parameters and 90% bootstrap intervals from my 163 sessions (Nov 18–22, 2026) are in [`docs/cost-model.md`](cost-model.md#parameter-values).

**Prior work:** [Cheng (July 2026)](https://doi.org/10.5281/zenodo.21236704) frames restarting a prompt-cached session as an economic order quantity and ski-rental problem, and [Nadir's cost rule](https://getnadir.com/blog/mask-dont-summarize-agent-context-cache-cost/) treats every context size as equally effective. Empirical studies ([Satish et al.](https://arxiv.org/abs/2609.32961), [Nguyen et al.](https://arxiv.org/abs/2609.26779), [Salle et al.](https://arxiv.org/abs/2610.31778), [Liu](https://arxiv.org/abs/2608.16370)) sweep fixed compaction thresholds on benchmarks or inspect what summaries drop. None model context-dependent effectiveness or restrict compaction to turn ends.

</details>

## Compacting by hand

If you manage compaction yourself with `/compact` or `/clear`, three rules capture most of the model:

- **While you're working, skip `/compact` below ~260k** (closer to ~140k on a lean setup with few skills or instructions): the reload cost takes too many requests to recover. If stale history is getting in the way, use `/clear`.
- **Compact between tasks, not mid-task.** Raise Claude Code's cap with `/autocompact` so the 400K ceiling does not fire mid-debug.
- **Compact routine work past ~165k (average work past ~185k) before a long break** (interactive terminal sessions can leave Claude Code's built-in 200k idle compaction on). If you're mid-debug, keeping up to ~650k through the break costs less than what compacting would lose.

Those rules are easy to apply when you are watching a single terminal session; sparkjoy automates them at every turn end and idle pause, which matters most in parallel or background sessions nobody is watching.

## Trying sparkjoy

[sparkjoy](../README.md) is MIT-licensed and installs in Claude Code (2.1.321+):

```text
/plugin install sparkjoy --marketplace max-sixty/sparkjoy
```

(It also runs in the Pi coding agent via `pi install npm:@max-sixty/sparkjoy`.)

The easiest way to try it without letting it compact is `/sparkjoy report`: it reads your last 14 days of local transcripts via [uv](https://docs.astral.sh/uv/), fits your own thresholds without uploading anything, and opens an HTML report. Before sparkjoy has compacted anything, the report shows what compacting at your fitted thresholds would have saved. To watch verdicts live first, run `/sparkjoy classify`, which prints verdicts at turn ends without compacting or changing Claude Code's 400K cap; switch to `/sparkjoy on` when you want it to act (see [the README FAQ](../README.md#faq) for undoing a compaction).

See [README.md](../README.md) for compatibility (interactive 1M-context sessions), how it handles auto-compact, settings, and network access.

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
    the ratios are approximate.

[^parts]:
    Every component except the context read is measured across 67,388 requests
    in my sessions. The post-compaction cache write is broken down by
    characters contributed per source to the first request after each of 478
    compactions and the requests following it, converted at characters per
    token fitted to logged usage ([`model/context.py`](../model/context.py)).
