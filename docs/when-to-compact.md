# When should Claude Code compact?

I'd been "guesstimating" when to compact in Claude Code since the olden times of 2025, especially since context windows became much longer in [March 2026](https://github.com/anthropics/claude-code/releases/tag/v2.1.75) — should I compact when switching task? Should I run `/clear`? Then, on December 1, Claude Code [cut](https://x.com/lydiahallie/status/2127937350835806672) its default auto-compact window from 1M to 400k. Did this mean that the work labs had done to extend context windows, and train models at those context windows, had been a waste?

So mostly as an object of curiosity, I set out to find out whether 400k was the right threshold. I built a [cost model](cost-model.md) from my own transcripts and replayed two weeks of sessions against it.

The main takeaways:

- **400k is a good threshold if we have to pick a fixed threshold**, balancing compaction cost, reading a larger context, and how much more work that context gets done.
- **But a fixed threshold can't adapt to how much context the work needs.** Depending on how much the work relies on prior context, the most efficient threshold (the one that gets the most work done per dollar) ranges from well below 400k all the way to the full 1M window.
- **A warm compaction is cheap, about \$1 at any context size.** Half of it is writing instructions and skills to the cache on the subsequent request. Compacting after the cache expires is expensive: at the full window it costs ~\$8.
- **Forking a warm cached conversation for a single request is _very_ cheap**, a few cents on a cached context, adding only about 1% to session spend when asking whether to compact at every turn end.
- **Claude can reliably answer whether to compact in a single forked check.** In [evals](#testing-the-models-judgment), it matched the labeled verdict in 84% of runs.

I built a plugin, [sparkjoy](../README.md), from this work, though hopefully the post will be interesting regardless. The thresholds below fit my own heavy setup, while the cache mechanics apply to leaner ones. Example costs use Opus API list prices; the thresholds depend only on how those prices compare with each other, not on their level. If you'd rather compact by hand, [the rules of thumb](#compacting-by-hand) are near the end.

## Minimizing cost per request

Start with a really simple model: suppose extra context doesn't make requests any more effective, so a request at 150k tokens gets as much done as one at 800k. Even then, compacting too early raises total cost because every compaction has an upfront cost. On Opus 5.5 with the 1-hour prompt cache, a warm compaction costs about \$1 at any context size:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-dark/8f7d9ee1308c.svg">
  <img alt="A compaction's cost by part with the cache warm, against context size from 0 to 965k, in dollars (Opus 5.5, 1-hour cache; parts named in orange are fitted to my sessions), about $1 at any context: the compaction request's output, $0.13; the cache write of the context after it, $0.82, in three bands by source, the summary and the rest of the context $0.17, files re-attached or read again $0.12, and skills, instructions and memory $0.52; and the cache read of the context, the only part that grows; $1.09 in all at 700k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-light/4ef3168b7eb0.svg">
</picture>

Most of the cost comes from the _next_ request writing reloaded skills, instructions, memory, files, and the summary to the cache at 40× the read price. Altogether, about 140k tokens remain after a compaction. Reading the cached conversation is the only part that grows with context, reaching \$0.19 at a full window (965k after Claude Code's ~33k buffer), and generating the summary adds only \$0.13.

Because each compaction leaves that ~140k base in place, compacting at 200k removes only ~60k tokens, so it takes 73 later requests for the lower read cost to offset the compaction cost (a turn averages 23 requests in my sessions, one per batch of tool calls). At 700k it takes only 9 requests, though waiting that long means paying to re-read a large context across hundreds of requests. Like Goldilocks, here are three thresholds: too low, just right, and too high:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-dark/4fb23a8ff5cd.svg">
  <img alt="Six panels, two rows by three columns, counting cost per request only (Opus 5.5, 1-hour cache). Columns: Compact early (175k), Lowest cost per request (259k), and Full window (965k). Top row, the context: a sawtooth rising from 139k after compaction to each column's threshold and dropping back to 139k, with many short teeth when compacting early and one long tooth under the full window. Bottom row, cost per request in dollars: the request's own cost, rising with the context, with its share of the compaction ending its cycle on top, thick when compacting early and thin under the full window. A line marks each column's mean cost per request, lowest at 259k ($0.084 against $0.105 at 175k and $0.151 at 965k)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-light/bfe28951659a.svg">
</picture>

Compacting too early at 175k raises average cost to \$0.105 per request from frequent compactions, while waiting for the full window raises it to \$0.151 from reading a much larger context.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-dark/11db157f82b2.svg">
  <img alt="Cost per request in dollars against the compaction threshold in tokens, counting cost per request only (Opus 5.5, 1-hour cache). A vertical line marks 139k, the context after a compaction. The average cost, a request's cost with its share of the compaction included, falls steeply from just above 139k to its minimum at 259k ($0.084 per request), then rises slowly to the full window at 965k ($0.151 per request), where a hollow dot marks it. The marginal cost, a straight grey line from 139k, rises through the minimum, where a filled dot marks the crossing." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-light/43b08cffad7e.svg">
</picture>

Average cost reaches its minimum at 259k tokens, where marginal cost equals the average at \$0.084 per request. Below that floor, compacting costs more than keeping the context even if extra tokens add zero value. On a leaner setup reloading 60–70k tokens, that floor drops to roughly 140k.

That same 40× cache-write ratio also makes other forms of reducing context, such as pruning old tool outputs, expensive. Prompt caching reuses only the unchanged prefix before an edit, so removing an earlier tool result or message forces the next request to rewrite everything after it. Once more than ~130k tokens follow the edit, rewriting them adds about \$1, matching the cost of a full warm compaction while freeing far less context.

## Adding request effectiveness

So far we only minimized cost per request, treating every request as equally effective. But requests with more context are generally more effective! Once compaction drops useful history, later requests re-read files, repeat dead ends, or miss earlier constraints.

A simple power law models how effectiveness scales with available context. Each doubling of context has the same proportional effect on how much a request gets done, written as a factor of $`2^\beta`$. Extra context adds nothing at $`\beta = 0`$. As a base case, I assume $`\beta = 0.5`$, where a 250k request gets half as much done as one at 1M. At $`\beta = 1`$ effectiveness scales linearly, and values above 1 reflect work where losing context risks rework or mistakes.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-dark/68052c326244.svg">
  <img alt="Request effectiveness relative to 1M context against context size, for β of 0 (extra context adds nothing), 0.25, 0.5 (base case, drawn thicker), and 1 (scales linearly) on one blue ramp. β = 0 is flat at 100%; the others rise from 0 to 100% at 1M, β = 1 in a straight line. Doubling context multiplies effectiveness by 2^β." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-light/aab1465d7403.svg">
</picture>

Current models hold up much better at high context than earlier ones, yet stale or unrelated history from an earlier task can still hurt reasoning. That case corresponds to $`\beta < 0`$ on the same scale. There the most efficient threshold is lower still, and `/clear` is better when nothing from the earlier history is worth keeping. The charts below focus on $`\beta \ge 0`$.

For those values of $`\beta`$, the top panel below compares cycle-average cost against cycle-average effectiveness, and the bottom panel plots their ratio, cost per unit of effectiveness, indexed to 100% at the full window. Lower is more efficient, and the lowest point on each curve is its most efficient threshold.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-dark/b9cad2ed65e7.svg">
  <img alt="Two panels against the compaction threshold from 139k to 965k, each relative to the full window, where the session compacts at its end, 965k. Top, a request's cost and its effectiveness, each averaged over a cycle. The cost, its share of the compaction included, is the same at any β: it falls steeply from 139k to its lowest, 56% at 259k, and rises to 100% at 965k. The effectiveness, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker, is flat at 100% for β = 0, and for the others rises from 72%, 52% and 25% at 139k to 100% at 965k. The cost line drops below the lines for β of 0, 0.25 and 0.5 at 157k, 171k and 213k and stays below them to 965k, and it is above the line for β = 1 everywhere. Bottom, their ratio, cost per unit of effectiveness, for the same β. The first three fall steeply from 139k to a minimum and rise to 100% at 965k; dots mark the minima: 55.6% at 259k for β = 0, 69.9% at 295k for 0.25 and 86.2% at 380k for 0.5. β = 1 stays above 100% and falls to it at 965k. A vertical dashed orange line marks Claude Code's 400k default (367k)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-light/f35d1d406dee.svg">
</picture>

At the $`\beta = 0.5`$ base case, cost per unit of effectiveness reaches its minimum at 380k tokens, close to Claude Code's 400k default (367k after its buffer), and stays within about 1 percentage point of that minimum from roughly 310k to 480k. The [cost model](cost-model.md#cost-and-effectiveness) has the equations, [leaner-setup sensitivity](cost-model.md#parameter-values), and [thresholds across Claude models](cost-model.md#prices-by-model).

## Deciding turn by turn

So far we've assumed a single $`\beta`$ across a session, giving one fixed threshold. But different tasks, and different stages of a session, get very different value from extra context. Halfway through debugging a failure or iterating on a design, losing exact tool output and earlier attempts is costly, and the most efficient threshold reaches the full window. Once a PR merges and the next prompt starts a different task, old history adds little, and the most efficient threshold drops to the cost floor.

An alternative to a fixed threshold is asking the session's own model whether it still needs the context. That is what sparkjoy does! Because the conversation is already cached at each turn end, forking it for a short check averages about \$0.07. The check runs after the reply without blocking your next prompt unless the model decides to compact.

Inverting the minima from the previous chart gives a $`\beta`$ threshold $`\beta^*(x)`$ for each context size. Compacting now is more efficient whenever $`\beta`$ is below that threshold, if that $`\beta`$ held from here on.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-dark/8fab890559ec.svg">
  <img alt="Two stacked panels against context size from 0 to 965k showing how the turn-end β threshold joins the minima of the cost-per-effectiveness curves. Top, cost per unit of effectiveness relative to the full window for β of 0, 0.25, 0.5 (base case) and 1 on one blue ramp, with dots at their minima (259k for β = 0, 295k for 0.25, 380k for 0.5) and dotted drop lines descending into the panel below. Bottom, the turn-end β threshold (compact when β is below this): from 259k the curve passes through those same minima (0 at 259k, 0.25 at 295k, 0.50 at 380k), 0.64 at 500k, and flattens toward 0.81 at 965k, the end of the context window. Shaded region below the curve is labeled COMPACT; the region above is labeled KEEP CONTEXT." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-light/007839d41d07.svg">
</picture>

Once context passes the cost floor at a turn end, sparkjoy forks the session's own model, gives it the context size and the $`\beta`$ threshold from this curve, asks it to estimate $`\beta`$ and apply the threshold, and follows its verdict. Each verdict prints as a single dim line in the transcript:

```text
sparkjoy: Kept at 362k tokens · The README move is half done: unpushed files, a helper still running, and a page rebuild that hasn't been run yet · β 1.2 > 0.47
```

```text
sparkjoy: Compacting at 404k tokens · Move is finished and pushed; file paths, commands and conventions fit in a summary, and files can be re-read · β 0.1 < 0.54
```

See [README.md](../README.md#the-prompt) for the full turn-end and idle prompts.

## Accounting for cache expiry

So far, the compaction itself has been warm. Once a session sits idle past an hour, the cache expires, and the next request has to rewrite the conversation back into the cache. With that cold write on top of summarizing and reloading, a 500k compaction rises from about \$1 warm to \$4.69 cold, and a full-window compaction exceeds \$8.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-dark/b79be40bde05.svg">
  <img alt="A compaction's cost by part after a cache lapse, against context size from 0 to 965k, in dollars (Opus 5.5, 1-hour cache; parts named in orange are fitted to my sessions). At the bottom, as in the warm compaction chart above, the compaction request's output and the cache write of the context after it, in three bands, about $0.95 together at any context. Above them, the cache write of the context after a lapse grows with the context, and the cache read of the context lies on top. In all, $2.29 at 200k against $0.99 while the cache holds the context, $4.69 at 500k against $1.05, and about $8.41 at 965k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-lapse-light/c9e6582fc2b9.svg">
</picture>

Checking at 55 minutes, just before the cache expires, reads from the cache and refreshes it for another hour. Keeping the context costs nothing extra if the session resumes within that hour, and forces a cold write if it resumes later. Across 198 pauses in my sessions that reached 55 minutes:

- 37% resumed during the next hour, where keeping stayed cheap.
- 57% resumed after the refreshed cache expired, requiring a cold write.
- 7% never resumed.

The top panel below weighs keeping against compacting. The green line is the expected cold-write cost of keeping: the 57% chance of returning after the cache expires times the cost to rewrite the conversation. Each blue curve is the dollar value compacting gives up at a given $`\beta`$: the value of letting the current cycle continue instead of paying to compact now if the session resumes, plus the summary wasted in the 7% of pauses that never resume. Where a blue curve is below the cold-write line, compacting costs less than keeping.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-dark/7ea880a85aea.svg">
  <img alt="Two stacked panels against context size when a session goes idle from 0 to 965k (1-hour cache). Top, what compacting gives up for β of 0, 0.25, 0.5 (base case) and 1 on one blue ramp against the green expected cold-write cost line ($0.46 at 139k to $4.11 at 965k); β = 1 peaks at $3.02 near 515k and crosses green at 653k, while β = 0, 0.25 and 0.5 cross at 164k, 171k and 185k, each dropping a dotted line into the panel below. Bottom, the idle β threshold shaded pink for COMPACT below the curve and labeled KEEP CONTEXT above, alongside the dashed active turn-end threshold: from 164k the threshold passes through those crossings (0 at 164k, 0.25 at 171k, 0.5 at 185k, 1 at 653k) before climbing past 1.5 as auto-compact nears." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-light/2a5dcfd0875b.svg">
</picture>

That cold-write risk raises the idle $`\beta`$ threshold well above the active turn-end threshold, so compacting is the more efficient choice at smaller contexts and even for context-heavy work. Average work compacts from 185k tokens instead of 380k, and context-heavy work at $`\beta = 1`$, which an active session keeps to 1M, compacts from 653k.

Claude Code's built-in [`idleCompaction`](https://code.claude.com/docs/en/settings-reference#idlecompaction) compacts interactive sessions past 200k before the 1-hour cache expires, close to 185k for average work, though it [does not run](https://github.com/anthropics/claude-code/issues/103866) in `claude agents` sessions and cannot tell finished work from an active investigation. The 5-minute cache idle parameters and 155k start threshold, and why the $`\beta = 1`$ curve peaks near 515k, are in the [cost model](cost-model.md#idle-sessions).

## Replaying two weeks of sessions

Everything so far comes from a simplified model of steady context growth. To see how sparkjoy holds up in practice, I replayed two weeks of my own sessions, where turns vary in length, long tool loops run past thresholds, caches invalidate, and sessions end early. Below is one session from the transcripts I fitted the model to, before those two weeks, showing sparkjoy's verdicts beside replays of the same requests under Claude Code's 400k default and the full 1M window.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-dark/1fd91efe1fc1.svg">
  <img alt="Context per request over the first 1,169 of one session's 3,506 requests, in two panels that share the bold pink line with sparkjoy. Dots on it mark the 34 times sparkjoy checked whether to compact; 24 times the session kept going, 16 of them in a row as it grew from 445k to 700k, and 10 times it compacted, at sizes from 206k to 713k. Top, a pale blue replay at the 400k default compacts each time the context reaches about 367k, 9 times. Bottom, a pale orange replay at the full 1M window climbs to about 965k, the end of the context window, and compacts there twice. Solid dots mark sparkjoy compactions and hollow dots mark replayed compactions." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-light/78977b02cb41.svg">
</picture>

Because every request reads the full context, the area under each curve is total tokens read. In that stretch, sparkjoy let context grow to 700k across 16 consecutive checks while the work still needed it, then compacted at natural breaks and idle pauses as low as 206k once tasks finished. Over the full session, the 400k default would have compacted mid-turn 24 times, while sparkjoy never did.

Across 234 sessions over two weeks, the replay compares sparkjoy against Claude Code's 400k default and the full 1M window, pricing each session at its own model's list rates.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/replay-summary-dark/95604a76b6f3.svg">
  <img alt="Three-panel horizontal comparison of sparkjoy, 400k default, and Full 1M window across 234 replayed sessions over two weeks. Efficiency relative to Full 1M window: sparkjoy 118% (+15% vs. 400k), 400k default 102%, Full 1M window 100%. Two-week cost: sparkjoy $12,534 (67%, including $132 or 1.1% for checks), 400k default $12,077 (64%), Full 1M window $18,749 (100%). Mid-turn compactions: sparkjoy 18, 400k default 750, Full 1M window 147." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/replay-summary-light/42b04eddf66c.svg">
</picture>

In the cost model, sparkjoy is 15% more efficient than the 400k default and 18% more efficient than the full 1M window. Under the 400k default, 94% (750/801) of compactions would have happened mid-turn, compared with 2% (18/1,030) under sparkjoy. sparkjoy kept larger contexts when Claude judged the work needed them, compacted finished work earlier, and ran 13% of requests above 400k. Main-conversation cost came out 22–33% below the full 1M window and 4–8% above the 400k default, depending on whether built-in idle compaction runs. Including subagents, which Claude Code plugins cannot manage, dilutes the cost savings against 1M to 16%.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-dark/b8287e1f2428.svg">
  <img alt="Work done against cost across 234 sessions as they ran, each as a share of the full window's on a square 50% to 100% grid. The full 1M window sits at 100% of both, on the 1:1 diagonal of equal efficiency, with a green MORE EFFICIENT badge and arrow pointing up and left. The 400k default sits slightly above the diagonal at 64% cost and 66% work done, and sparkjoy sits higher above it at 67% cost and 79% work done, labeled +15% efficiency vs. 400k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-light/6f211a90db80.svg">
</picture>

The replay holds logged requests fixed rather than running A/B tasks, so it estimates work done with the model and uses Claude's own $`\beta`$ estimates as given. Full derivations, replay variants, limits, and [prior work](cost-model.md#questions-about-the-model) are in the [cost model](cost-model.md#my-sessions).

## Testing the model's judgment

To test verdicts outside the replay, I built an [eval suite](../evals/README.md) of 25 turn-end cases and 13 idle cases, mostly drawn from my open-source sessions and labeled from what came next. Each case sends the exact request a live check sends. Across two runs per case, the shipped prompt matched those labels on 80% (40/50) of turn-end runs and 92% (24/26) of idle runs. It matched every compact-labeled turn-end run and kept context in 58% (14/24) of mid-task runs. Because the prompt was tuned on this same suite, these numbers are dev-set results rather than a held-out benchmark.

Two findings from the evals shaped [the prompt](../README.md#the-prompt):

- _We can give it sovereignty over the decision, while nudging it with a threshold._ Stating context sizes of 300–900k barely shifted verdicts, so sparkjoy computes the $`\beta`$ threshold $`\beta^*(x)`$ in code. The model still chooses whether to compact or keep. Asking it to estimate $`\beta`$ alongside the threshold at which the cost model recommends compacting gives it a clear anchor, while leaving it the final call for factors the number might not consider.
- _Asking it what comes next helps the model to attend to that._ The hook acts only on the final verdict, yet the prompt asks Claude to write a few words on what most likely comes next before estimating $`\beta`$ and deciding. Asking for that field makes the model spell out what comes next instead of only reacting to the turn that just ended. With an earlier wording of the prompt, on four mid-task cases, asking for two fields about what comes next before the verdict raised keep accuracy from 19% (3/16) to 81% (13/16).

## Compacting by hand

If you manage compaction yourself with `/compact` or `/clear`, three rules capture most of the model:

- **While you're working, skip `/compact` below ~140–260k.** Below that threshold (closer to 140k on a lean setup and 260k on a heavy one), compacting costs more than keeping the context. If stale history is getting in the way, use `/clear`.
- **Compact between tasks, not mid-task.** Raise Claude Code's auto-compact window with `/autocompact` so the 400k default does not interrupt an active problem, then run `/compact` (or `/clear` on a new topic) once the task finishes.
- **Compact before a break that will outlast the cache.** Claude Code already handles this by default past 200k, except in sessions started with `claude agents`. When managing it yourself and stepping away for more than an hour to resume later, compact above ~150k for average work and past ~430k for most mid-task work — keeping context longer only when a summary would drop exact details or constraints you still need. The higher 185k and 650k thresholds above apply to uncertain pauses.

## Trying sparkjoy

[sparkjoy](../README.md) is MIT-licensed and installs in Claude Code:

```text
/plugin install sparkjoy --marketplace max-sixty/sparkjoy
```

It also runs in the Pi coding agent via `pi install npm:@max-sixty/sparkjoy`.

sparkjoy starts active once installed. To watch verdicts without compacting first, run `/sparkjoy classify`, and turn compaction back on with `/sparkjoy on` when you are ready. Run `/sparkjoy report` to read your last 14 days of local transcripts, fit and save thresholds for your setup, and compare your actual compactions against replays of Claude Code's 400k default and the full 1M window.

sparkjoy sends your conversation only to the model your session already uses, and `/sparkjoy report` runs locally. See [README.md](../README.md) for compatibility, settings, network access, and undoing a compaction.
