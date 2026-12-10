# When should Claude Code compact?

_December 10, 2026_

Typing `/compact` into Claude Code feels a bit like recycling plastic: virtuous, mostly on faith, unsure how much good it's doing. Should I do it when my immediate task is done? Once I see `60%` in my statusline? Once I sense that the context might be corrupted?

And then last week, Claude Code [cut its default auto-compact window from 1M to 400k](https://x.com/lydiahallie/status/2127937350835806672); has the correct number now been revealed?

Also why are we deciding when to compact ourselves? Is this really the final bastion of carbon-based intelligence, to decide when to compact coding sessions??

So I set out to see whether this could be automated. The outcome of this is a small open-source plugin, [sparkjoy](https://github.com/max-sixty/sparkjoy), which I think is _great_, but even if you don't want another plugin, I hope you'll find the post useful, and there are some [rules of thumb](#compacting-by-hand) near the end.

TL;DR:

- **400k is a good threshold if we have to pick a fixed one**, balancing compaction cost, reading a larger context, and how much more work that context gets done.
- **But a fixed threshold can't adapt to how much context the work needs.** Depending on the task, the threshold that gets the highest efficiency ranges from well below 400k to the full 1M window.
- **A warm compaction is cheap, about \$1 at any context size.** Compacting after the cache expires is expensive: at the full window it costs ~\$8, so it's worth compacting before the cache expires if a session goes idle.
- **Forking a cached conversation for a single request is _very_ cheap**, a few cents, adding only about 1% to session cost at sparkjoy's frequency.
- **Claude can reliably answer whether to compact in a single forked check.** In [evals](#testing-the-models-judgment), it matched the labeled verdict in 84% of runs.
- **Letting Claude decide beats both fixed windows in practice.** In a [two-week replay](#replaying-two-weeks-of-sessions), sparkjoy is 15% more efficient than the 400k default and 18% more efficient than the full 1M window, at a third less cost than 1M.
- **So choosing when to compact can be delegated to the model** (with sparkjoy!), and we can attend to the joyful parts of our work.

## Minimizing cost per request

Let's start with a really simple model: suppose extra context doesn't make requests any more effective, so a request at 150k tokens gets as much done as one at 800k. Even then, compacting too early raises total cost because every compaction has an upfront cost. At Opus 5.5 API list prices with the 1-hour prompt cache (used for examples throughout; thresholds on [other models](cost-model.md#prices-by-model) depend only on their price ratios), a warm compaction costs about \$1 at any context size:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-dark/eaa35d765220.svg">
  <img alt="A compaction's cost by part with the cache warm, against context size from 0 to 967k, in dollars (Opus 5.5, 1-hour cache; parts named in orange are fitted to my sessions), about $1 at any context: the compaction request's output, $0.13; the cache write of the context after it, $0.82, in three bands by source, the summary and the rest of the context $0.17, files re-attached or read again $0.12, and skills, instructions and memory $0.52; and the cache read of the context, the only part that grows; $1.09 in all at 700k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-light/f18ece5053ca.svg">
</picture>

About 140k tokens remain after a compaction, and most of the cost is the post-compaction cache write for the 105k tokens of skills, instructions, memory, files, and summary that the _next_ request reloads at 40× the read price. The pre-compaction cache read is the only part that grows with context, reaching \$0.19 at 967k, where a full 1M window compacts, and compaction output adds only \$0.13.

Compacting at 175k frees only ~35k tokens, so the \$1 compaction happens often; waiting for the full window means re-reading a huge context on every request, one per batch of tool calls. Like Goldilocks, here are three thresholds: too low, just right, and too high:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-dark/54264e7d73c8.svg">
  <img alt="Six panels, two rows by three columns, counting cost per request only (Opus 5.5, 1-hour cache). Columns: Compact early (175k), Lowest cost per request (259k), and Full window (967k). Top row, the context: a sawtooth rising from 139k after compaction to each column's threshold and dropping back to 139k, with many short teeth when compacting early and one long tooth under the full window. Bottom row, cost per request in dollars: the request's own cost, rising with the context, with its share of the compaction ending its cycle on top, thick when compacting early and thin under the full window. A line marks each column's average cost per request, lowest at 259k ($0.084 against $0.105 at 175k and $0.151 at 967k)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-light/e1239afd6373.svg">
</picture>

Plotting average cost across every threshold:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-dark/293e4ee13f66.svg">
  <img alt="Cost per request in dollars against the compaction threshold in tokens, counting cost per request only (Opus 5.5, 1-hour cache). A vertical line marks 139k, the context after a compaction. The average cost, a request's cost with its share of the compaction included, falls steeply from just above 139k to its minimum at 259k ($0.084 per request), then rises slowly to the full window at 967k ($0.151 per request), where a hollow dot marks it. The marginal cost, a straight grey line from 139k, rises through the minimum, where a filled dot marks the crossing." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-light/145b0f6a06f2.svg">
</picture>

Average cost reaches its minimum of \$0.084 per request at 259k tokens. Below that floor, compacting costs more than keeping the context even if extra tokens add zero value. With fewer instructions and skills, leaving 70k tokens after compaction instead of 140k, that floor drops to 150k.

The same 40× cache write-to-read ratio makes other ways of reducing context expensive, such as pruning old tool outputs. Prompt caching reuses only the prefix before an edit, so removing an earlier tool result or message forces the next request to rewrite everything after it. Once more than ~130k tokens follow the edit, rewriting them costs about \$1, as much as a warm compaction while freeing far less context.

## Adding request effectiveness

So far we only minimized cost per request, treating every request as equally effective. But requests with more context are generally more effective! Once compaction drops useful history, later requests re-read files, repeat dead ends, or miss earlier constraints.

A power law can model how effectiveness scales with context. Each doubling of context multiplies how much a request gets done by the same factor, $`2^\beta`$. As a base case, I assume $`\beta = 0.5`$, where a 250k request gets half as much done as one at 1M. In comparison, extra context adds nothing at $`\beta = 0`$, effectiveness scales linearly at $`\beta = 1`$, and values above 1 reflect work where losing context risks rework or mistakes.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-dark/68052c326244.svg">
  <img alt="Request effectiveness relative to 1M context against context size, for β of 0 (extra context adds nothing), 0.25, 0.5 (base case, drawn thicker), and 1 (scales linearly) on one blue ramp. β = 0 is flat at 100%; the others rise from 0 to 100% at 1M, β = 1 in a straight line. Doubling context multiplies effectiveness by 2^β." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-light/aab1465d7403.svg">
</picture>

Newer models hold up much better at long context than older ones; the previously common case of "context corruption" would appear as $`\beta < 0`$, where it's better to compact even earlier, or just `/clear` if none of it is worth keeping.

The top panel below compares cycle-average cost and effectiveness, and the bottom panel plots their ratio, cost per unit of effectiveness, indexed to 100% at the full window. Lower means higher efficiency, which is more work done per dollar. The lowest point on each curve is its most efficient threshold.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-dark/ed4ddcaf79b3.svg">
  <img alt="Two panels against the compaction threshold from 139k to 967k, each relative to the full window, where the session compacts at its end, 967k. Top, a request's cost and its effectiveness, each averaged over a cycle. The cost, its share of the compaction included, is the same at any β: it falls steeply from 139k to its lowest, 56% at 259k, and rises to 100% at 967k. The effectiveness, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker, is flat at 100% for β = 0, and for the others rises from 72%, 52% and 25% at 139k to 100% at 967k. The cost line drops below the lines for β of 0, 0.25 and 0.5 at 157k, 171k and 213k and stays below them to 967k, and it is above the line for β = 1 everywhere. Bottom, their ratio, cost per unit of effectiveness, for the same β, with a green MORE EFFICIENT badge and downward arrow in the lower right. The first three fall steeply from 139k to a minimum and rise to 100% at 967k; dots mark the minima: 55.5% at 259k for β = 0, 69.8% at 295k for 0.25 and 86.1% at 380k for 0.5. β = 1 stays above 100% and falls to it at 967k. A vertical dashed orange line marks Claude Code's 400k default (367k)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-light/975bafa55513.svg">
</picture>

At the $`\beta = 0.5`$ base case, efficiency peaks at 380k tokens, close to the 367k where Claude Code's 400k default compacts, and stays within 1% of that peak from roughly 315k to 470k. The [cost model](cost-model.md#cost-and-effectiveness) has the equations, [parameter sensitivity](cost-model.md#parameter-values), and [thresholds across Claude models](cost-model.md#prices-by-model).

## Deciding turn by turn

So far we've assumed context matters equally throughout a session, giving one fixed threshold. But tasks and stages of a session get very different value from extra context. Halfway through debugging a failure or iterating on a design, losing exact tool output and earlier attempts is costly, and the most efficient threshold reaches the full window. Once a PR merges and a new task starts, old history adds little, and that threshold drops to the cost floor.

An alternative to a fixed threshold is asking the session's own model whether it still needs the context. That is what sparkjoy does! Because the conversation is already cached at each turn end, forking it for a short check costs about \$0.07. The check runs after the reply without blocking the next prompt unless the model decides to compact.

Inverting the minima from the previous chart gives a threshold curve for how much the work needs to rely on context: compacting now is more efficient whenever $`\beta`$ is below the curve (assuming that need held from here on).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-dark/f6e0e65983c0.svg">
  <img alt="Two stacked panels against context size from 0 to 967k showing how the turn-end β threshold joins the minima of the cost-per-effectiveness curves. Top, ratio of average cost to average effectiveness relative to the full window for β of 0, 0.25, 0.5 (base case) and 1 on one blue ramp, with a green MORE EFFICIENT badge and downward arrow in the lower right, dots at their minima (259k for β = 0, 295k for 0.25, 380k for 0.5), and dotted drop lines descending into the panel below. Bottom, the turn-end β threshold (compact when the task's β is below this): from 259k the curve passes through those same minima (0 at 259k, 0.25 at 295k, 0.50 at 380k), 0.64 at 500k, and flattens toward 0.81 at 967k, the end of the context window. Shaded region below the curve is labeled COMPACT; the region above is labeled KEEP CONTEXT." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-light/43c3b40c7485.svg">
</picture>

Once context passes the cost floor at a turn end, sparkjoy forks the conversation, gives the model the context size and the threshold from this curve, asks it to estimate $`\beta`$ and decide, and follows its verdict. Each verdict prints as a single dim line in the transcript:

```text
sparkjoy: Kept at 362k tokens · The README move is half done: unpushed files, a helper still running, and a page rebuild that hasn't been run yet · β 1.2 > 0.47
```

```text
sparkjoy: Compacting at 404k tokens · Move is finished and pushed; file paths, commands and conventions fit in a summary, and files can be re-read · β 0.1 < 0.54
```

See [README.md](../README.md#the-prompt) for the full prompt.

## Accounting for cache expiry

So far, the compaction itself has been warm. Once a session sits idle past an hour, the cache expires, and the next request has to rewrite the conversation back into the cache. With that cold write on top of summarizing and reloading, a 500k compaction rises from about \$1 warm to \$4.69 cold, and a full-window compaction exceeds \$8.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-dark/d13ff78e3390.svg">
  <img alt="A compaction's cost by part after the cache expires, against context size from 0 to 967k, in dollars (Opus 5.5, 1-hour cache; parts named in orange are fitted to my sessions). At the bottom, as in the warm compaction chart above, the compaction request's output and the cache write of the context after it, in three bands, about $0.95 together at any context. Above them, the cold write of expired context grows with the context, and the cache read of the context lies on top. In all, $2.29 at 200k against $0.99 while the cache holds the context, $4.69 at 500k against $1.05, and about $8.42 at 967k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-light/42e434cb0245.svg">
</picture>

Checking at 55 minutes, just before the cache expires, reads from the cache and refreshes it for another hour. Across 198 pauses in my sessions that reached 55 minutes:

- 37% resumed during the next hour, where keeping cost nothing extra.
- 57% resumed after the refreshed cache expired, where keeping forced a cold write.
- 7% never resumed.

The top panel below compares keeping against compacting. The green line is the expected cold-write cost of keeping: 57% of the cost to rewrite the conversation. Each blue curve is the dollar value compacting gives up at a given $`\beta`$: the benefit of continuing the current cycle if the session resumes, plus the summary wasted in the 7% that never resume. Where a blue curve is below the green line, compacting costs less than keeping.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-dark/5d79ec447c3e.svg">
  <img alt="Two stacked panels against context size when a session goes idle from 0 to 967k (1-hour cache). Top, what compacting gives up for β of 0, 0.25, 0.5 (base case) and 1 on one blue ramp against the green expected cold-write cost line ($0.46 at 139k to $4.12 at 967k); β = 1 peaks at $3.03 near 515k and crosses green at 655k, while β = 0, 0.25 and 0.5 cross at 164k, 171k and 185k, each dropping a dotted line into the panel below. Bottom, the idle β threshold shaded pink for COMPACT below the curve and labeled KEEP CONTEXT above, alongside the dashed active turn-end threshold: from 164k the threshold passes through those crossings (0 at 164k, 0.25 at 171k, 0.5 at 185k, 1 at 655k) before climbing past 1.5 as auto-compact nears." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-light/1aa0263a1839.svg">
</picture>

Because of that cold-write risk, the threshold is much lower for an idle session than for an active one. At the base case, an idle session compacts from 185k tokens instead of 380k, and context-heavy work where effectiveness scales linearly, which an active session keeps to 1M, compacts from 655k.

Once an idle session passes 164k tokens, where the $`\beta = 0`$ curve crosses, sparkjoy checks at 55 minutes using this steeper curve, either compacting while the cache is warm or keeping the context and refreshing the cache for another hour. Claude Code's built-in [`idleCompaction`](https://code.claude.com/docs/en/settings-reference#idlecompaction) compacts interactive sessions past 200k before the 1-hour cache expires, close to the base case's 185k, though it [does not run](https://github.com/anthropics/claude-code/issues/103866) in `claude agents` sessions and cannot tell finished work from an active investigation. The [cost model](cost-model.md#idle-sessions) covers the 5-minute cache (where idle checks start at 155k) and why the $`\beta = 1`$ curve peaks near 515k.

## Replaying two weeks of sessions

Everything so far comes from a simplified model of steady context growth. To see how sparkjoy holds up in practice, I replayed two weeks of my sessions, where turns vary in length, long tool loops run past thresholds, caches invalidate, and sessions end early. Below is one session from the earlier transcripts I fitted the model to, showing sparkjoy's verdicts beside replays of the same requests under Claude Code's 400k default and the full 1M window.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-dark/380685d94b13.svg">
  <img alt="Context per request over the first 1,169 of one session's 3,506 requests, in two panels that share the bold pink line with sparkjoy. Dots on it mark the 34 times sparkjoy checked whether to compact; 24 times the session kept going, 16 of them in a row as it grew from 445k to 700k, and 10 times it compacted, at sizes from 206k to 713k. Top, a pale blue replay at the 400k default compacts each time the context reaches about 367k, 9 times. Bottom, a pale orange replay at the full 1M window climbs to about 967k, the end of the context window, and compacts there twice. Solid dots mark sparkjoy compactions and hollow dots mark replayed compactions." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-light/f11fad0683dd.svg">
</picture>

In that stretch, sparkjoy let context grow to 700k across 16 consecutive checks while the work still needed it, then compacted at idle pauses and when tasks finished, as low as 206k. Over the full session, the 400k default would have compacted mid-turn 24 times, while sparkjoy never did.

Across all 234 sessions from those two weeks, the replay compares the same three approaches, pricing each session at its own model's list rates.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/replay-summary-dark/4a6bde4fcfc5.svg">
  <img alt="Three-panel horizontal comparison of sparkjoy, 400k default, and Full 1M window across 234 replayed sessions over two weeks. Efficiency relative to Full 1M window: sparkjoy 118% (+15% vs. 400k), 400k default 102%, Full 1M window 100%. Two-week cost: sparkjoy $12,534 (67%, including $132 or 1.1% for checks), 400k default $12,077 (64%), Full 1M window $18,775 (100%). Mid-turn compactions: sparkjoy 18, 400k default 750, Full 1M window 143." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/replay-summary-light/a6724678e96e.svg">
</picture>

**sparkjoy comes out well ahead of both fixed windows: 15% more efficient than the 400k default and 18% more efficient than the full 1M window.**

- **Near 400k's cost, with almost no mid-turn compactions.** Only 2% of sparkjoy's compactions happen mid-turn, down from 94% under 400k, and active work can still grow past 400k when needed. Avoiding those mid-turn interruptions accounts for nearly all of the gain over 400k, estimated from 11 mid-turn checks, which sparkjoy logs but never acts on.
- **A third cheaper than the full 1M window** in the main conversation. Compacting finished work and idle pauses early cuts out the cost of re-reading stale context, saving 33% across these sessions as they ran, or 22% in interactive terminal sessions where built-in idle compaction already runs. Including subagents, which Claude Code plugins cannot manage, dilutes that 33% savings to 16%.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-dark/4e0b1f72f196.svg">
  <img alt="Work done against cost across 234 sessions as they ran, each as a share of the full window's on a square 50% to 100% grid. The full 1M window sits at 100% of both, on the 1:1 diagonal of equal efficiency, with a green MORE EFFICIENT badge and arrow pointing up and left. The 400k default sits slightly above the diagonal at 64% cost and 66% work done, and sparkjoy sits higher above it at 67% cost and 79% work done, labeled +15% efficiency vs. 400k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-light/406b10e7bdac.svg">
</picture>

The replay holds logged requests fixed rather than running A/B tasks, so it estimates work done with the cost model, taking Claude's own estimates of how much context each turn needed as given. Full derivations, replay variants, limits, and [prior work](cost-model.md#questions-about-the-model) are in the [cost model](cost-model.md#my-sessions).

## Testing the model's judgment

To test verdicts directly, I built an [eval suite](../evals/README.md#results) of 38 turn-end and idle cases, mostly drawn from my open-source sessions and labeled from what came next. The shipped prompt matched 84% of runs (80% at turn ends and 92% when idle), catching every finished task and erring toward compacting early mid-task. Those are dev-set numbers from tuning on this suite; the [eval write-up](../evals/README.md#results) has the full results, size sweeps, and prompt findings.

<details>
<summary>A couple of things I learned from the evals</summary>

- **We can give it sovereignty over the decision, while nudging it with a threshold.** Telling the model the context size (300–900k) barely shifted verdicts ([details](../evals/README.md#size)), so sparkjoy computes the threshold in code. Asking it to estimate $`\beta`$ alongside that threshold gives it a number to compare against, while leaving it the final call for factors the number might not consider.
- **Asking it what comes next helps the model attend to that.** The hook acts only on the final verdict, but the prompt asks Claude for a few words on what likely comes next before deciding, so it looks ahead instead of only reacting to the turn that just ended. On four mid-task cases with an earlier prompt, asking for two such fields before the verdict raised accuracy from 19% (3/16) to 81% (13/16) ([details](../evals/README.md#fields-the-hook-doesnt-read)).

</details>

## Compacting by hand

If you manage compaction yourself with `/compact` or `/clear`, three rules cover most of the model:

- **While you're working, skip `/compact` below ~150–260k.** Below that threshold, closer to 150k with few instructions and skills or 260k with many, compacting costs more than keeping the context. If stale history is getting in the way, use `/clear`.
- **Compact between tasks, not mid-task.** Raise Claude Code's auto-compact window with `/autocompact` so the 400k default does not interrupt an active problem, then run `/compact` (or `/clear` on a new topic) once the task finishes.
- **Compact before a break that will outlast the cache.** Claude Code handles this by default past 200k, except in `claude agents` sessions. Otherwise, when stepping away for over an hour to resume later, compact above ~150k for average work and ~430k for most mid-task work, unless a summary would drop exact details or constraints you still need. The 185k and 655k thresholds above are for uncertain pauses.

## Install sparkjoy

From all this work comes [sparkjoy](https://github.com/max-sixty/sparkjoy), which lets the model decide when to compact; and I hope I've demonstrated that it does so with the thoughtfulness and robustness your sessions deserve.

Briefly (more details in the [README](../README.md#what-it-does)), sparkjoy will:

- **Ask the model whether to compact, and compact when it decides to.** It checks at turn ends and just before the cache expires, printing each verdict as a dim line. Run `/sparkjoy classify` to watch verdicts without compacting, then `/sparkjoy on` to turn compaction back on.
- **Fit thresholds to your setup.** `/sparkjoy report` reads your last 14 days of local transcripts, saves your fitted parameters, and compares sparkjoy against replays of the 400k default and full 1M window.

sparkjoy is MIT-licensed; checks go only to the model your session already uses, and `/sparkjoy report` runs locally.

Install into Claude Code (at the prompt or in a terminal):

```text
/plugin install sparkjoy --marketplace max-sixty/sparkjoy
```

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

---

> To truly cherish the things that are important to you, you must first discard those that have outlived their purpose.
>
> — Marie Kondo, _The Life-Changing Magic of Tidying Up_
