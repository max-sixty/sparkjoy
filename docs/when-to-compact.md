# When should Claude Code compact?

_December 10, 2026_

Typing `/compact` into Claude Code feels a bit like recycling plastic: I'm doing something virtuous even though the details seem murky. Should I do it when my immediate task is done? Once I see `60%` in my status line? Once I sense that the context might be corrupted?

Why are we making this call ourselves? Is deciding when to compact coding sessions really the final bastion of carbon-based intelligence??

And then last week, Claude Code [cut its default auto-compact window from 1M to 400k](https://x.com/lydiahallie/status/2127937350835806672). Has the right number been revealed, or can we do better than a fixed threshold? I set out to see whether the decision itself could be automated. That turned into a small open-source plugin, [sparkjoy](https://github.com/max-sixty/sparkjoy), which I think is _great_. Even if you don't want another plugin, I hope you'll find the post useful, and there are [rules of thumb](#compacting-by-hand) near the end.

TL;DR:

- **Compaction is cheap, about \$1 at any context size**, while the context is still cached; it's cheaper than pruning old tool outputs.
- **400k is a good threshold if we have to pick a fixed one**, balancing compaction cost, reading a larger context, and how much more each request gets done.
- **A fixed threshold can't adapt to how much context the work needs**: depending on the task, the most efficient threshold ranges from well below 400k to the full 1M window.
- **Forking a cached conversation for one check is _very_ cheap**, just a few cents.
- **The model can judge whether to compact in a single forked check.** In [evals](#the-models-judgment), its verdict matched the hindsight label in 84% of runs.
- **Letting the model decide beats both fixed windows.** In a [two-week replay](#two-weeks-of-real-sessions), sparkjoy is 18% more efficient than the 400k default and 25% more efficient than the full 1M window, at a third less cost than 1M.
- **Compacting after the cache expires is expensive**: at the full window it costs ~\$8, so idle sessions are worth compacting much earlier while the cache is still warm.
- **So we can delegate when to compact to the model (with [sparkjoy](https://github.com/max-sixty/sparkjoy)!)** and, like it discarding context that has outlived its purpose, discard a mundane chore to focus on what brings us joy.

## Minimizing cost per request

Let's start with a really simple model: suppose extra context doesn't make requests any more effective, so a request at 150k tokens gets as much done as one at 800k. Even then, compacting too early raises total cost because every compaction has an upfront price. While the prompt cache is warm, compaction costs about \$1 at any context size (at Opus 5.5 list prices on the 1-hour cache; thresholds on [other models](cost-model.md#prices-by-model) depend only on their price ratios):

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-dark/8b07ab3a94b2.svg">
  <img alt="A compaction's cost by part with the cache warm, against context size from 0 to 967k, in dollars (Opus 5.5, 1-hour cache), about $1 at any context: the compaction request's output, $0.13; the cache write of the context after it, $0.82, in three bands by source, the summary and the rest of the context $0.17, files re-attached or read again $0.12, and skills, instructions and memory $0.52; and the cache read of the context, the only part that grows; $1.09 in all at 700k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-light/ec693bd75db9.svg">
</picture>

Most of that \$1 is the cache write afterwards. After compacting, about 140k tokens stay in context (instructions, skills, re-attached files, and the summary), and everything past the ~35k of system prompt and tool definitions, which stay cached, gets written again at 40× the read price. Reading the old context is the only part that grows with size, and even at the full 1M window that adds just \$0.20.

Waiting for the full window means compacting rarely, but every request (one per batch of tool calls) re-reads a huge context. Like Goldilocks, here are three thresholds: too low, just right, and too high:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-dark/54264e7d73c8.svg">
  <img alt="Six panels, two rows by three columns, counting cost per request only (Opus 5.5, 1-hour cache). Columns: Compact early (175k), Lowest cost per request (259k), and Full window (967k). Top row, the context: a sawtooth rising from 139k after compaction to each column's threshold and dropping back to 139k, with many short teeth when compacting early and one long tooth under the full window. Bottom row, cost per request in dollars: the request's own cost, rising with the context, with its share of the compaction ending its cycle on top, thick when compacting early and thin under the full window. A line marks each column's average cost per request, lowest at 259k ($0.084 against $0.105 at 175k and $0.151 at 967k)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-light/e1239afd6373.svg">
</picture>

Plotting average cost per request across every threshold:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-dark/293e4ee13f66.svg">
  <img alt="Cost per request in dollars against the compaction threshold in tokens, counting cost per request only (Opus 5.5, 1-hour cache). A vertical line marks 139k, the context after a compaction. The average cost, a request's cost with its share of the compaction included, falls steeply from just above 139k to its minimum at 259k ($0.084 per request), then rises slowly to the full window at 967k ($0.151 per request), where a hollow dot marks it. The marginal cost, a straight grey line from 139k, rises through the minimum, where a filled dot marks the crossing." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-light/145b0f6a06f2.svg">
</picture>

Average cost reaches its minimum of \$0.084 per request at 259k tokens. With fewer instructions and skills, leaving 70k tokens after compaction instead of 140k, the minimum moves to 150k.

The same 40× cache write-to-read ratio makes other ways of reducing context expensive, such as pruning old tool outputs. Prompt caching only reuses the prefix before an edit, so removing an earlier tool result or message forces the next request to rewrite everything after it. Once more than ~130k tokens follow the edit, rewriting them costs about \$1, as much as a warm compaction while freeing only the tokens you deleted.

## Cost and effectiveness

The cost-only model above treated every request as equally effective. But requests with more context are generally more effective! Once compaction drops useful history, later requests re-read files, repeat dead ends, or miss earlier constraints.

We can model that with a power law: every doubling of context multiplies how much a request gets done by $`2^\beta`$. For an assumed base case, suppose a request with 4× the context gets 2× as much done, which gives $`\beta = 0.5`$. Extra context adds nothing at $`\beta = 0`$, effectiveness scales linearly at $`\beta = 1`$, and values above 1 reflect work where losing context risks rework or mistakes.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-dark/efd5e0b70db1.svg">
  <img alt="Request effectiveness relative to 1M context against context size, for β of 0 (extra context adds nothing), 0.25, 0.5 (base case, drawn thicker), and 1 (scales linearly) on one blue ramp. β = 0 jumps to 100% at the left edge and stays flat; the others rise from 0 to 100% at 1M, β = 1 in a straight line. Doubling context multiplies effectiveness by 2^β." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-light/51c6162f5f7a.svg">
</picture>

Newer models degrade much less at long context than older ones; the previously common case of "context corruption" would appear as $`\beta < 0`$, where it's better to compact even earlier, or just `/clear` if none of the context is worth keeping.

The top panel below compares average cost and effectiveness per request, and the bottom plots their ratio, cost per unit of effectiveness, relative to the full window. Lower is better (higher efficiency, meaning more work done per dollar), so each curve's lowest point is its most efficient threshold:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-dark/ed4ddcaf79b3.svg">
  <img alt="Two panels against the compaction threshold from 139k to 967k, each relative to the full window, where the session compacts at its end, 967k. Top, a request's cost and its effectiveness, each averaged over a cycle. The cost, its share of the compaction included, is the same at any β: it falls steeply from 139k to its lowest, 56% at 259k, and rises to 100% at 967k. The effectiveness, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker, is flat at 100% for β = 0, and for the others rises from 72%, 52% and 25% at 139k to 100% at 967k. The cost line drops below the lines for β of 0, 0.25 and 0.5 at 157k, 171k and 213k and stays below them to 967k, and it is above the line for β = 1 everywhere. Bottom, their ratio, cost per unit of effectiveness, for the same β, with a green MORE EFFICIENT badge and downward arrow in the lower right. The first three fall steeply from 139k to a minimum and rise to 100% at 967k; dots mark the minima: 55.5% at 259k for β = 0, 69.8% at 295k for 0.25 and 86.1% at 380k for 0.5. β = 1 stays above 100% and falls to it at 967k. A vertical dashed orange line marks Claude Code's 400k default (367k)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-light/975bafa55513.svg">
</picture>

In the base case, efficiency peaks at 380k tokens, close to the 367k where Claude Code's 400k default compacts, and stays within 1% of that peak from roughly 315k to 470k. The [cost model](cost-model.md#cost-and-effectiveness) has the equations, [parameter sensitivity](cost-model.md#parameter-values), and [thresholds across Claude models](cost-model.md#prices-by-model).

## Turn by turn

So far we've assumed context matters equally throughout a session, giving one fixed threshold. But tasks and stages of a session get very different value from extra context. Halfway through debugging a failure or iterating on a design, losing exact tool output and earlier attempts is costly, and the most efficient threshold reaches the full window. Once a PR merges and a new task starts, old history adds little, and that threshold drops to 259k.

Instead of a fixed threshold, we can ask the session's own model whether it still needs the context. That is what sparkjoy does! Because the conversation is already cached at each turn end, forking it for a short check costs about \$0.07. The check runs after the reply without blocking the next prompt unless the model decides to compact.

The previous chart found the most efficient threshold for each $`\beta`$. Read the other way, it gives each context size a $`\beta`$ threshold: at 380k, for example, compacting now is more efficient whenever the work ahead has $`\beta`$ below 0.5.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-dark/f6e0e65983c0.svg">
  <img alt="Two stacked panels against context size from 0 to 967k showing how the turn-end β threshold joins the minima of the cost-per-effectiveness curves. Top, ratio of average cost to average effectiveness relative to the full window for β of 0, 0.25, 0.5 (base case) and 1 on one blue ramp, with a green MORE EFFICIENT badge and downward arrow in the lower right, dots at their minima (259k for β = 0, 295k for 0.25, 380k for 0.5), and dotted drop lines descending into the panel below. Bottom, the turn-end β threshold (compact when the task's β is below this): from 259k the curve passes through those same minima (0 at 259k, 0.25 at 295k, 0.50 at 380k), 0.64 at 500k, and flattens toward 0.81 at 967k, the end of the context window. Shaded region below the curve is labeled COMPACT; the region above is labeled KEEP CONTEXT." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-light/43c3b40c7485.svg">
</picture>

Once context passes 259k at a turn end, sparkjoy forks the conversation, gives the model the context size and the threshold from this curve, asks it to estimate $`\beta`$ and decide, and follows its verdict. Each verdict prints as a single dim line in the transcript, showing the model's $`\beta`$ estimate as `value of context`:

```text
sparkjoy: Kept at 592k tokens · A few requests remain, and the write-up needs the rejected designs, measurements and reviewer trade-offs that are only partly written down · value of context 0.90 > 0.69 threshold
```

```text
sparkjoy: Compacting at 294k tokens · The work is committed and its reasons are in the PR description and last reply; what's left is reporting CI or starting a small new PR. · value of context 0.15 < 0.21 threshold
```

The [full prompt](../README.md#the-prompt) is in the README.

## When the cache expires

Everything above assumes the cache is still warm. Once a session has been idle for more than an hour, the cache expires, and the next request has to rewrite the conversation back into it. With that cold write on top of summarizing and reloading, a 500k compaction costs \$4.69 cold instead of about \$1 warm, and a full-window compaction exceeds \$8:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-dark/d91bfb905699.svg">
  <img alt="A compaction's cost by part after the cache expires, against context size from 0 to 967k, in dollars (Opus 5.5, 1-hour cache). At the bottom, as in the warm compaction chart above, the compaction request's output and the cache write of the context after it, in three bands, about $0.95 together at any context. Above them, the cold write of expired context grows with the context, and the cache read of the context lies on top. In all, $2.29 at 200k against $0.99 while the cache holds the context, $4.69 at 500k against $1.05, and about $8.42 at 967k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-light/d6ac79b522fd.svg">
</picture>

Checking at 55 minutes, just before the cache expires, reads from the cache and refreshes it for another hour. Across 198 pauses in my sessions that reached 55 minutes:

- 37% resumed during the next hour, in which case keeping the context cost nothing extra.
- 57% resumed after the refreshed cache expired, in which case keeping it forced a cold write.
- 7% never resumed.

In the top panel below, the green line is the expected cold-write cost of keeping (57% of rewriting the conversation). Each blue curve is the dollar value lost by compacting at a given $`\beta`$: the benefit of continuing without compacting if the session resumes, plus the summary wasted in the 7% that never resume. Where a blue curve is below the green line, compacting costs less than keeping, giving the idle $`\beta`$ threshold in the bottom panel:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-dark/5d79ec447c3e.svg">
  <img alt="Two stacked panels against context size when a session goes idle from 0 to 967k (1-hour cache). Top, what compacting gives up for β of 0, 0.25, 0.5 (base case) and 1 on one blue ramp against the green expected cold-write cost line ($0.46 at 139k to $4.12 at 967k); β = 1 peaks at $3.03 near 515k and crosses green at 655k, while β = 0, 0.25 and 0.5 cross at 164k, 171k and 185k, each dropping a dotted line into the panel below. Bottom, the idle β threshold shaded pink for COMPACT below the curve and labeled KEEP CONTEXT above, alongside the dashed active turn-end threshold: from 164k the threshold passes through those crossings (0 at 164k, 0.25 at 171k, 0.5 at 185k, 1 at 655k) before climbing past 1.5 as auto-compact nears." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-light/1aa0263a1839.svg">
</picture>

Because of that cold-write risk, an idle session should compact much earlier than an active one. In the base case, the threshold drops from 380k to 185k tokens; even context-heavy work where effectiveness scales linearly ($`\beta = 1`$), which an active session keeps all the way to 1M, compacts above 655k once idle.

Claude Code's built-in [`idleCompaction`](https://code.claude.com/docs/en/settings-reference#idlecompaction) already uses a fixed 200k threshold, close to that 185k base case, while sparkjoy checks at 55 minutes against this curve so context-heavy work can keep its context.

## Two weeks of real sessions

The models above still assume steady context growth. Real sessions don't work like that: turns vary in length, long tool loops blow past thresholds mid-turn, caches invalidate, and sessions end early. To see how well sparkjoy works in practice, I took two weeks of my sessions where sparkjoy ran live and replayed those same requests under Claude Code's 400k default and its full 1M window.

For example, here is one session from the five-day set of transcripts I used to fit the cost model, showing sparkjoy's verdicts beside replays of the same requests under both fixed windows:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-dark/380685d94b13.svg">
  <img alt="Context per request over the first 1,169 of one session's 3,506 requests, in two panels that share the bold pink line with sparkjoy. Dots on it mark the 34 times sparkjoy checked whether to compact; 24 times the session kept going, 16 of them in a row as it grew from 445k to 700k, and 10 times it compacted, at sizes from 206k to 713k. Top, a pale blue replay at the 400k default compacts each time the context reaches about 367k, 9 times. Bottom, a pale orange replay at the full 1M window climbs to about 967k, the end of the context window, and compacts there twice. Solid dots mark sparkjoy compactions and hollow dots mark replayed compactions." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-light/f11fad0683dd.svg">
</picture>

In that stretch, sparkjoy let context grow to 700k across 16 consecutive checks while the work still needed it, then compacted during idle pauses and once tasks finished, as low as 206k. Over the full session, the 400k default would have compacted mid-turn 24 times, while sparkjoy never compacted mid-turn.

Across the 210 sessions from those two weeks where sparkjoy was on, the replay compares the three approaches, pricing each session at its own model's list rates:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/replay-summary-dark/bb28af47ee33.svg">
  <img alt="Three-panel horizontal comparison of sparkjoy, 400k default, and Full 1M window across the 210 replayed sessions over two weeks where sparkjoy was on. Efficiency relative to Full 1M window: sparkjoy 125% (+18% vs. 400k), 400k default 106%, Full 1M window 100%. Two-week cost: sparkjoy $12,449 (67%, including $132 or 1.1% for checks), 400k default $11,992 (64%), Full 1M window $18,690 (100%). Mid-turn compactions: sparkjoy 18, 400k default 750, Full 1M window 143." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/replay-summary-light/998ca3936a24.svg">
</picture>

**sparkjoy comes out well ahead of both fixed windows: 18% more efficient than the 400k default and 25% more efficient than the full 1M window.**

- **Roughly the same cost as the 400k default, with almost no mid-turn compactions.** Active work can still grow past that limit when needed, yet only 2% of sparkjoy's compactions happen mid-turn, down from 94% under the default. Avoiding those mid-turn compactions accounts for most of the efficiency gain.
- **A third cheaper than the full 1M window** in the main conversation. Compacting finished work and idle sessions early avoids re-reading stale context, saving 33%. Counting subagents, which Claude Code plugins cannot manage, brings that saving to 16%.

Plotting work done against cost shows where each approach lands:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-dark/2190badb0011.svg">
  <img alt="Work done against cost across the 210 sessions where sparkjoy was on, as they ran, each as a share of the full window's on a square 50% to 100% grid. The full 1M window sits at 100% of both, on the 1:1 diagonal of equal efficiency, with a green MORE EFFICIENT badge and arrow pointing up and left. The 400k default sits above the diagonal at 64% cost and 68% work done, and sparkjoy sits higher above it at 67% cost and 83% work done, labeled +18% efficiency vs. 400k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-light/ebef5417bfb8.svg">
</picture>

Because this is a replay of fixed requests rather than an A/B test, work done is estimated by the cost model. See [My sessions](cost-model.md#my-sessions) for how work done and mid-turn compactions are priced, replay variants, and limits, and the [cost model](cost-model.md) for full derivations and [prior work](cost-model.md#questions-about-the-model).

## The model's judgment

To test verdicts directly, I built an [eval suite](../evals/README.md#cases) of 38 turn-end and idle cases, mostly drawn from my open-source sessions and labeled by what happened next. With the shipped prompt, the verdict matched the label in 84% of runs (80% at turn ends and 92% when idle).

<details>
<summary>A couple of things I learned from the evals</summary>

- **We can leave the decision to the model while nudging it with a threshold.** Telling the model the context size (300–900k) [barely shifted verdicts](../evals/README.md#size), so it wasn't weighing context size on its own. sparkjoy computes the threshold in code and asks the model to estimate $`\beta`$ alongside it, leaving the model the final call for factors the number might leave out.
- **Asking what comes next makes the model think ahead.** sparkjoy acts only on the final verdict, yet the prompt first asks for a few words on what likely comes next, so the model weighs upcoming work instead of only reacting to the turn that just ended. In an earlier test on four mid-task cases, [asking for two pre-verdict fields](../evals/README.md#fields-the-hook-doesnt-act-on) raised accuracy from 19% (3/16) to 81% (13/16).

These results are from tuning on this suite rather than a held-out benchmark; the [eval write-up](../evals/README.md#results) has the full results, size sweeps, and prompt findings.

</details>

## Compacting by hand

If you manage compaction yourself with `/compact` or `/clear`, three rules capture most of the cost model:

- **While you're working, avoid `/compact` below ~150–260k.** Below that threshold (closer to 150k with few instructions and skills, or 260k with many), compacting costs more than keeping the context. If stale history is getting in the way, use `/clear`.
- **Compact between tasks, not mid-task.** For long, difficult work, consider raising Claude Code's auto-compact window with `/autocompact` so the 400k default doesn't interrupt, then run `/compact` (or `/clear` on a new topic) once the task finishes.
- **Compact before a break that will outlast the cache.** Claude Code handles this on the 1-hour cache past 200k, but _not_ in [`claude agents` sessions](https://github.com/anthropics/claude-code/issues/103866). When stepping away for longer than the cache lasts and resuming later, compact above ~150k for average work and ~430k for context-heavy work. Those thresholds are lower than the 185k and 655k above, which also factor in returning within the hour or not at all.

## Install sparkjoy

From this work comes [sparkjoy](https://github.com/max-sixty/sparkjoy)! In short, it lets the model decide when to compact at turn ends and before the cache expires, making Claude Code ~15% more efficient.

At the Claude Code prompt:

```text
/plugin install sparkjoy --marketplace max-sixty/sparkjoy
```

Or in a terminal:

```bash
claude plugin install sparkjoy --marketplace max-sixty/sparkjoy
```

Or Pi:

```bash
pi install npm:@max-sixty/sparkjoy
```

Or Pi Durable (see the [README](../README.md#install) for wiring up the extension):

```bash
npm install @max-sixty/sparkjoy
```

See the [README](../README.md#what-it-does) for `/sparkjoy report`, `/sparkjoy classify`, and [other settings](../README.md#settings). sparkjoy is MIT-licensed; checks go only to your session's model, like any other request, and `/sparkjoy report` runs locally.

---

> To truly cherish the things that are important to you, you must first discard those that have outlived their purpose.
>
> — Marie Kondo, _The Life-Changing Magic of Tidying Up_
