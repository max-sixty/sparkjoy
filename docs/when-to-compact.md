# When should Claude Code compact?

On December 1, [Claude Code 2.1.334](https://github.com/anthropics/claude-code/releases/tag/v2.1.334) cut its default auto-compact window on most 1M-token models from 1M to 400K. Keeping conversations shorter lowers cached token reads, though a tighter fixed cap cuts off useful context during long, hard problems and fires mid-turn regardless of what Claude is doing.

I wanted to know what compaction costs and where a threshold should sit, so I built a prompt-cache [cost model](cost-model.md) from my own transcripts and replayed two weeks of sessions against it. A few things surprised me:

- **400K is close to optimal for a single fixed threshold, but it can't adapt to how much context the work needs.** Finished tasks are cheaper to compact around 260k, while deep debugging is more efficient by keeping up to 1M, where extra context gets more work done per dollar.
- **A warm compaction costs about \$1 at almost any context size**, and half of it is re-caching instructions and skills. Once the prompt cache expires, rewriting a full window back into the cache brings the cost to about \$7.50 if you keep going and \$8.41 if you compact.
- **Forking a warm cached conversation for a short check averages \$0.07**, adding about 1% to session spend when checking at turn ends.
- **Claude reliably spots when to compact, though keeping context mid-task is harder.** In [evals](#testing-the-models-judgment), it matched 92% (24/26) of idle runs and 80% (40/50) of turn-end runs.

I built a plugin, [sparkjoy](../README.md), from this work, though hopefully you'll find the post interesting regardless. The thresholds below fit my own heavy setup, while the cache mechanics carry over to leaner ones. Dollar figures use API list prices, about 10× Claude subscription rates. If you'd rather compact by hand, [the rules of thumb](#compacting-by-hand) are near the end.

## Minimizing cost per request

Start with a really simple model: suppose extra context adds zero quality, so a request at 150k tokens gets as much done as one at 800k. Even then, compacting too early raises total cost because every reset has an upfront price. On Opus 5.5 with the 1-hour prompt cache, a warm compaction costs about \$1 at almost any context size:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-dark/8f7d9ee1308c.svg">
  <img alt="A compaction's cost by part with the cache warm, against context size from 0 to 965k, in dollars (Opus 5.5, 1-hour cache; parts named in orange are fitted to my sessions), about $1 at any context: the compaction request's output, $0.13; the cache write of the context after it, $0.82, in three bands by source, the summary and the rest of the context $0.17, files re-attached or read again $0.12, and skills, instructions and memory $0.52; and the cache read of the context, the only part that grows; $1.09 in all at 700k." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-inputs-light/4ef3168b7eb0.svg">
</picture>

Most of the cost comes from the _next_ request re-caching the reloaded portion of the ~140k tokens that remain after a compaction, at 40× the read price. That reloaded base is mainly skills, instructions, memory, files, and the summary. Reading the cached conversation is the only part that grows with context, reaching at most \$0.19 at a full window, and generating the summary adds only \$0.13.

Because a reset leaves that reloaded base in place, compacting at 200k takes 73 requests to pay back. At 700k it pays back in 9, though waiting that long means paying to re-read a large context across hundreds of requests. Three fixed thresholds show how compaction cost and read cost trade off across cycles:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-dark/5c48a809fc0d.svg">
  <img alt="Six panels, two rows by three columns, counting cost per request only (Opus 5.5, 1-hour cache). Columns: Compact early (175k), min(cost/request) (259k), and Full window (965k). Top row, the context: a sawtooth rising from 139k after compaction to each column's threshold and dropping back to 139k, with many short teeth when compacting early and one long tooth under the full window. Bottom row, cost per request in dollars: the request's own cost, rising with the context, with its share of the compaction ending its cycle on top, thick when compacting early and thin under the full window. A line marks each column's mean cost per request, lowest at 259k ($0.084 against $0.105 at 175k and $0.151 at 965k)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cycles-light/4c3b1b3180b0.svg">
</picture>

Compacting at 175k pushes average cost to \$0.105 per request from frequent resets, while waiting for the full window lets reads climb to \$0.151. Plotting average cost across every fixed threshold traces the full curve.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-dark/d40b107d206c.svg">
  <img alt="Cost per request in dollars against the compaction threshold in tokens, counting cost per request only (Opus 5.5, 1-hour cache). A vertical line marks 139k, the context after a compaction. The average cost, a request's cost with its share of the compaction included, falls steeply from just above 139k to its minimum at 259k ($0.084 per request), then rises slowly to the full window at 965k ($0.151 per request), where a hollow dot marks it. The marginal cost, a straight grey line from 139k, rises through the minimum, where a filled dot marks the crossing." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-average-light/d303f8e0789e.svg">
</picture>

Average cost bottoms out at 259k tokens, where marginal cost meets the average at \$0.084 per request. Below that floor, compacting costs more than keeping the context even if extra tokens add zero value. On a leaner setup reloading 60–70k tokens, that floor drops to roughly 140k.

That same 40× cache-write ratio also makes other forms of reducing context, such as pruning old tool outputs, expensive. Prompt caching reuses only the unchanged prefix before an edit, so removing an earlier tool result or message forces the next request to rewrite everything after it. Once more than ~130k tokens follow the edit, rewriting them adds about \$1 on the 1-hour cache, matching a full warm compaction's immediate cost while freeing far less context. The full equations and symbols are in the [cost model](cost-model.md#costs).

## Adding context effectiveness

Generally, requests with more context are more effective. Once compaction drops useful history, later requests re-read files, repeat dead ends, or miss earlier constraints.

A simple power law models how much the work ahead needs old context. Each doubling of context has the same proportional effect on how much a request gets done, written as a factor of $`2^\beta`$. Plotted below relative to 1M, extra context adds nothing at $`\beta = 0`$. Because transcripts do not measure effectiveness directly, the base case assumes $`\beta = 0.5`$, where a 250k request gets half as much done as one at 1M. At $`\beta = 1`$ effectiveness scales linearly, and values above 1 reflect work where losing context risks rework or mistakes.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-dark/68052c326244.svg">
  <img alt="Request effectiveness relative to 1M context against context size, for β of 0 (extra context adds nothing), 0.25, 0.5 (base case, drawn thicker), and 1 (scales linearly) on one blue ramp. β = 0 is flat at 100%; the others rise from 0 to 100% at 1M, β = 1 in a straight line. Doubling context multiplies effectiveness by 2^β." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-effectiveness-light/aab1465d7403.svg">
</picture>

Current 1M models hold up much better at high context than earlier ones, yet stale or unrelated history from an earlier task can still hurt reasoning. That case sits at $`\beta < 0`$ on the same scale, pulling the right compaction point lower still, or favoring `/clear` when nothing from the earlier history is worth keeping. The charts below focus on $`\beta \ge 0`$.

For those four values of $`\beta`$, the top panel below compares cycle-average cost against cycle-average effectiveness, and the bottom panel plots their ratio, cost per unit of effectiveness, indexed to 100% at the full window. Lower is more efficient, and the lowest point on each curve is its most efficient threshold.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-dark/e727d15c2fd4.svg">
  <img alt="Two panels against the compaction threshold from 139k to 965k, each relative to the full window, where the session compacts at its end, 965k. Top, a request's cost and its effectiveness, each averaged over a cycle. The cost, its share of the compaction included, is the same at any β: it falls steeply from 139k to its lowest, 56% at 259k, and rises to 100% at 965k. The effectiveness, for β of 0, 0.25, 0.5 and 1 on one blue ramp, the base case, β = 0.5, drawn thicker, is flat at 100% for β = 0, and for the others rises from 72%, 52% and 25% at 139k to 100% at 965k. The cost line drops below the lines for β of 0, 0.25 and 0.5 at 157k, 171k and 213k and stays below them to 965k, and it is above the line for β = 1 everywhere. Bottom, their ratio, cost per unit of effectiveness, for the same β. The first three fall steeply from 139k to a minimum and rise to 100% at 965k; dots mark the minima: 55.6% at 259k for β = 0, 69.9% at 295k for 0.25 and 86.2% at 380k for 0.5. β = 1 stays above 100% and falls to it at 965k. A vertical dashed orange line marks Claude Code's 400K default (367k)." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-cost-light/4f23bc77431e.svg">
</picture>

At the assumed $`\beta = 0.5`$ base case, steady-state cost per unit of effectiveness bottoms out at 380k tokens, right next to Claude Code's 400K default, with a wide flat trough across 311–476k. On a leaner setup, that minimum shifts down toward 260k. For average work on a setup like mine, 400K is a reasonable single default. The [cost model](cost-model.md#cost-and-effectiveness) has the equations and [thresholds across Claude models](cost-model.md#prices-by-model).

## Deciding turn by turn

Different tasks, and different stages of a session, get very different value from extra context. Halfway through debugging a failure or iterating on a design, losing exact tool output and earlier attempts is costly, and the most efficient threshold reaches the full window. Once a PR merges and the next prompt starts a different task, old history adds little or nothing, and the most efficient threshold drops to the 259k cost floor.

An alternative to a fixed ceiling is asking the session's own model whether the work ahead still needs the context. That is what sparkjoy does! Because the conversation is already cached at each turn end, forking it for a short check averages about \$0.07 and runs after the reply without blocking your next prompt unless it decides to compact.

Inverting the minima from the previous chart gives a cutoff $`\beta^*(x)`$ for each context size. If the upcoming work's $`\beta`$ holds through the cycle, compacting now is more efficient whenever $`\beta`$ falls below that cutoff.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-dark/e248834d6440.svg">
  <img alt="Two stacked panels against context size from 0 to 965k showing how the turn-end β threshold joins the minima of the cost-per-effectiveness curves. Top, cost per unit of effectiveness relative to the full window for β of 0, 0.25, 0.5 (base case) and 1 on one blue ramp, with dots at their minima (259k for β = 0, 295k for 0.25, 380k for 0.5) and dotted drop lines descending into the panel below. Bottom, the turn-end β cutoff (compact when the work ahead's β is below this): from 259k the curve passes through those same minima (0 at 259k, 0.25 at 295k, 0.50 at 380k), 0.64 at 500k, and flattens toward 0.81 at 965k, the window limit. Shaded region below the curve is labeled COMPACT; the region above is labeled KEEP CONTEXT." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-beta-threshold-light/1790db5b328c.svg">
</picture>

Once context passes the cost floor at a turn end, sparkjoy forks the session's own model, gives it the context size and the cutoff from this curve, asks it to estimate $`\beta`$ for the work ahead and apply the cutoff, and follows its verdict. Each verdict prints as a single dim line in the transcript:

```text
sparkjoy: Kept at 362k tokens · The README move is half done: unpushed files, a helper still running, and a page rebuild that hasn't been run yet · β 1.2 > 0.47
```

```text
sparkjoy: Compacting at 404k tokens · Move is finished and pushed; file paths, commands and conventions fit in a summary, and files can be re-read · β 0.1 < 0.54
```

See [README.md](../README.md#the-prompt) for the full turn-end and idle prompts, and the [cost model](cost-model.md#questions-about-the-model) for why skipping checks after short turns or background runs barely saves anything.

## Accounting for cache expiry

Everything so far assumes a warm prompt cache. Once a session sits idle past an hour, the cache expires, and the next request has to rewrite the conversation back into the cache at the 1-hour write rate. When a compaction pays that cold rewrite on top of summarizing and reloading, a 500k compaction jumps from \$1.05 warm to \$4.69 cold and a full-window compaction passes \$8.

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
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-dark/b36cdd3be242.svg">
  <img alt="Two stacked panels against context size when a session goes idle from 0 to 965k (1-hour cache). Top, what compacting gives up for β of 0, 0.25, 0.5 (base case) and 1 on one blue ramp against the green expected cold-write cost line ($0.46 at 139k to $4.11 at 965k); β = 1 peaks at $3.02 near 515k and crosses green at 653k, while β = 0, 0.25 and 0.5 cross at 164k, 171k and 185k, each dropping a dotted line into the panel below. Bottom, the idle β cutoff shaded pink for COMPACT below the curve and labeled KEEP CONTEXT above, alongside the dashed active turn-end cutoff: from 164k the cutoff passes through those crossings (0 at 164k, 0.25 at 171k, 0.5 at 185k, 1 at 653k) before climbing past 1.5 as auto-compact nears." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/model-idle-light/c16fb2900f84.svg">
</picture>

That cold-write risk pushes the idle cutoff well above the active turn-end cutoff, making compaction worthwhile at smaller contexts and even for context-heavy work. Average work compacts from 185k tokens instead of 380k, and context-heavy work at $`\beta = 1`$, which an active session keeps to 1M, compacts from 653k.

Claude Code's built-in [`idleCompaction`](https://code.claude.com/docs/en/settings-reference#idlecompaction) compacts interactive sessions past 200k before the 1-hour cache expires, close to 185k for average work, though it [does not run](https://github.com/anthropics/claude-code/issues/103866) in `claude --bg` or agent-view sessions and cannot tell finished work from an active investigation. The idle inequality, continuation value, 5-minute cache cutoffs, and why the $`\beta = 1`$ curve peaks near 515k are in the [cost model](cost-model.md#idle-sessions).

## Replaying two weeks of sessions

Recorded transcripts replace smooth cycles with uneven turn lengths, long tool loops that overshoot thresholds, cache invalidations, and sessions that end early. Below is one recorded session with sparkjoy's verdicts beside replays of the same requests under Claude Code's 400K default and the full 1M window.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-dark/038d47c6c496.svg">
  <img alt="Context per request over the first 1,169 of one session's 3,506 requests, in two panels that share the bold pink line with sparkjoy. Dots on it mark the 34 times sparkjoy checked whether to compact; 24 times the session kept going, 16 of them in a row as it grew from 445k to 700k, and 10 times it compacted, at sizes from 206k to 713k. Top, a pale blue replay at the 400K default compacts each time the context reaches about 370k, 9 times. Bottom, a pale orange replay at the full 1M window climbs to about 965k, the end of the context window, and compacts there twice. Solid dots mark sparkjoy compactions and hollow dots mark replayed compactions." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/session-light/6e0e4c4ac3b9.svg">
</picture>

Because every request reads the full context, the area under each curve is total tokens read. In that stretch, sparkjoy let the session climb to 700k across 16 straight checks while the work still needed it, then compacted at natural breaks and idle pauses as low as 206k once tasks finished. Over the full session, the 400K default would have compacted mid-turn 24 times, while sparkjoy never did.

Replaying 234 sessions over two weeks holds the requests fixed and moves only the compactions.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/replay-summary-dark/d5835cf8adc1.svg">
  <img alt="Three-panel horizontal comparison of sparkjoy, 400K default, and Full 1M window across 234 replayed sessions over two weeks. Efficiency relative to Full 1M window: sparkjoy 123% (+19% vs. 400K), 400K default 103%, Full 1M window 100%. Two-week cost: sparkjoy $12,534 (67%, including $132 or 1.1% for checks), 400K default $12,072 (64%), Full 1M window $18,749 (100%). Mid-turn compactions: sparkjoy 18, 400K default 750, Full 1M window 147." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/replay-summary-light/401fda314df6.svg">
</picture>

In the cost model, sparkjoy is 19% more efficient than the 400K default and 23% more efficient than the full 1M window. Under 400K, 94% (750/801) of compactions would have fired mid-turn, compared with 2% (18/1,030) under sparkjoy. sparkjoy kept larger contexts when Claude wanted to continue, compacted finished work earlier, and ran 13% of requests above 400k. Main-conversation cost came out 22–33% below the full 1M window and 4–8% above 400K, depending on whether built-in idle compaction runs. Including subagents, which aren't available to Claude Code plugins to manage, dilutes the cost savings against 1M to 16%.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-dark/1fb97ea25c59.svg">
  <img alt="Work done against cost across 234 sessions as they ran, each as a share of the full window's on a square 50% to 100% grid. The full 1M window sits at 100% of both, on the 1:1 diagonal of equal efficiency, with a green MORE EFFICIENT badge and arrow pointing up and left. The 400K default sits slightly above the diagonal at 64% cost and 67% work done, and sparkjoy sits higher above it at 67% cost and 82% work done, labeled +19% efficiency vs. 400K." src="https://raw.githubusercontent.com/max-sixty/sparkjoy-assets/main/images/work-light/ae07d8daf7cd.svg">
</picture>

### Limits of the replay

The replay holds logged requests fixed instead of running controlled A/B tasks, so it estimates work done with the model rather than measuring task outcomes, and takes Claude's own judgments of how much each turn needed context at face value. Where a check logged Claude's rating, 125 turns in this window, the replay uses it, and prices mid-turn compactions from 11 checks that asked Claude the same question in the middle of a turn. Every other turn uses the middle-ground default, and most verdicts in this window ran before the current prompt landed. Full derivations, replay variants, sensitivity numbers, and [prior work](cost-model.md#questions-about-the-model) are in the [cost model](cost-model.md#my-sessions).

## Testing the model's judgment

To test verdicts outside the replay, I built an [eval suite](../evals/README.md) of 25 turn-end cases and 13 idle cases from my open-source sessions. Most are recorded moments labeled from what came next, with two synthetic high-context cases and idle replays of turn-end moments. Each case sends the exact request a live check sends. Across two runs per case, the shipped prompt matched 80% (40/50) of turn-end runs and 92% (24/26) of idle runs. It matched every compact-labeled turn-end run and kept context in 58% (14/24) of mid-task runs, with every turn-end miss compacting early and the two idle misses split one each way. Because the prompt was tuned across eight variants on this same suite, these numbers are dev-set results rather than a held-out benchmark.

Two findings from the evals shaped the prompt:

- _We can give it sovereignty over the decision, while nudging it with a threshold._ Stating context sizes of 300–900k barely shifted verdicts. Computing the cutoff $`\beta^*(x)`$ in code gives Claude one number to weigh against its estimate, while leaving it the final call, for factors the number might not consider.
- _Asking it what comes next helps the model to attend to that._ The hook acts only on the final verdict, yet the prompt asks Claude to write a few words on what most likely comes next before estimating $`\beta`$ and deciding. Putting that field first makes the model spell out the upcoming work instead of only reacting to the turn that just ended. On an earlier mid-task subset, requiring fields for what came next and whether it needed detail raised accuracy from 19% (3/16) to 81% (13/16).

## Compacting by hand

If you manage compaction yourself with `/compact` or `/clear`, three rules capture most of the model:

- **While you're working, skip `/compact` below ~150–250k.** Reloading takes too many requests to recover, closer to 150k on a lean setup and 250k on a heavy one. If stale history is getting in the way, use `/clear`.
- **Reset between tasks instead of mid-task.** Use `/clear` between unrelated tasks and `/compact` when staying in the same thread or project, and raise Claude Code's cap with `/autocompact` so the 400K ceiling does not fire mid-debug.
- **Compact before a break that will outlast the cache.** If you know you are stepping away for more than an hour and plan to resume, compact above ~150k for average work and past ~430k even when you are in the middle of something. The higher 185k and 650k cutoffs above apply to uncertain pauses.

## Trying sparkjoy

[sparkjoy](../README.md) is MIT-licensed and installs in Claude Code:

```text
/plugin install sparkjoy --marketplace max-sixty/sparkjoy
```

It also runs in the Pi coding agent via `pi install npm:@max-sixty/sparkjoy`.

sparkjoy starts active once installed. To watch verdicts without compacting first, run `/sparkjoy classify`, and turn compaction back on with `/sparkjoy on` when you are ready. Run `/sparkjoy report` to read your last 14 days of local transcripts without uploading anything, fit and save thresholds for your setup, and compare replayed compactions at those thresholds against the full window.

See [README.md](../README.md) for compatibility, settings, network access, and undoing a compaction.
