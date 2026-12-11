---
name: report
description: Shows a page of what sparkjoy did in the user's Claude Code sessions, with each verdict, the context it kept and what that cost, and the thresholds fitted to them. Use for "sparkjoy report", "what has sparkjoy done", or "how much did compacting save".
user-invocable: false
---

# sparkjoy report

Run the report script. It reads the user's transcripts in `~/.claude/projects` (or
`$CLAUDE_CONFIG_DIR/projects`), writes a self-contained HTML page to the temp
directory, prints a few lines of summary and the page's path, and opens the page:

```
SPARKJOY_DATA="${CLAUDE_PLUGIN_DATA}" uv run --script --locked "${CLAUDE_PLUGIN_ROOT}/model/report.py" --figures
```

With `--figures` it also saves the figures sparkjoy's cost model takes, such as
the context after a compaction, the tokens a request adds and how often the user
returns to an idle session after its prompt cache lapsed, fitted to the same
sessions, with the price of a cached read, which `/sparkjoy` states costs in, to
`figures.json` in sparkjoy's data folder, where it also reads sparkjoy's log.
Those figures set the threshold sparkjoy's checks state and where sparkjoy
starts checking: where compacting can first be worthwhile, at a turn end and in
an idle session. From the next turn end, the plugin uses them in place of its
defaults.

It covers the last 14 days. When the user names another window, pass it as
`--since` and `--until`, each an ISO date or time, read as local time unless it
carries an offset. Pass `--no-open` where no browser can open the page, such as
on a remote machine, and give the user the path.

It needs `uv`, which fetches Python and numpy on first use. If `uv` is missing,
point the user to https://docs.astral.sh/uv/ to install it. The script reads
every transcript modified in the window, its subagents' too, at low priority
across the machine's cores, which takes about half a minute for two weeks of
heavy use, and longer for a longer window.

Reply with the summary it printed and the page's path. The summary opens on the
result: what the sessions cost with sparkjoy against Claude Code's 400k default
and against keeping the full window, their efficiency (work done per dollar)
against both, and how many of their compactions came in the middle of a turn
against the default; or, where sparkjoy gave verdicts without compacting (such
as in classify mode), those verdicts and what their checks cost (plus, in
classify mode, what compacting from the fitted starts would have saved); or, on
a first run before sparkjoy has acted, what compacting where it would check with
figures fitted to the same sessions would have saved; or why it had nothing to
do. If sparkjoy started partway through the window and has since checked or
compacted, the report covers only the sessions since it started, while fitting
the cost model to the whole window. The page then shows, each section only where
it has something to show:

- **At a glance**: tiles for how often the sessions compacted in the middle of
  a turn and at all, against the 400k default, what sparkjoy's checks cost,
  and the share of them that missed the prompt cache, with how many of those
  came while other sessions lost their cache too.
- **Cost and efficiency**: sparkjoy, the 400k default and the full window
  side by side, each row saying which way is better: cost, cost with the
  subagents (the same in every column, since sparkjoy leaves subagents to
  Claude Code), work done as the cost model estimates it from the context each
  request kept, counting each turn after a verdict at the β Claude gave for the
  work ahead (and 0.5 for other turns), and adding requests up by what an
  ordinary request at their context costs, efficiency (work done per dollar), compactions in
  the middle of a turn, and all compactions with how many requests each came
  after. Below it, a square chart of work done against cost, with the diagonal of
  equal efficiency and an arrow toward more efficient; where the cost and work
  done differ from the 400k default's by the turns the difference came in, with
  what each of the default's mid-turn compactions would have to cost in work for
  sparkjoy to match its efficiency, and the cost per day.
- **Compactions**: every compaction by who made it, sparkjoy's split by whether
  a turn end or an idle session prompted its check; sparkjoy's checks by what
  prompted them and the verdict the model gave; a chart of the checks by the
  context they ran at; and whether the next request after each of sparkjoy's
  compactions came before the prompt cache would have lapsed.
- **Where sparkjoy fell short**: rows that open into their cases: checks that
  missed the prompt cache, each beside how many sessions lost their cache at the
  same time, as signing in to another account makes every session do; checks
  that failed or got no verdict; verdicts that came after the conversation moved
  on; returns after an hour or more idle to a context past where sparkjoy checks
  idle sessions from, with no idle check between; and, once sparkjoy has
  compacted, sessions it checked in that cost more with it than at the full
  window. Misses that keep coming with no other session losing its cache are
  worth `/sparkjoy bug`.
- **Mix of work**: a dotplot of Claude's β estimates (how much more a request gets
  done with more context) at turn ends and in idle sessions, from the verdicts the
  conversation waited for, and in mid-turn samples,
  showing each stream's stacked estimates, middle 50% (IQR) and median; the turn-end
  mean β, median β, and share of turns above β = 1; and the turn ends to
  check — the decisions to compact above or nearest to their β threshold and to keep
  below or nearest to it, each session's nearest first, with links to their sessions
  and Claude's reasons — so you
  can judge whether to adjust the bias toward compacting or your custom instructions. Turn-end estimates come only where
  compacting can be worthwhile, and each β is Claude's estimate.
- **Bias toward compacting**: a chart of the β below which Claude compacts at a turn end
  against the context, a line for biases -2, 0 and 2 and the one last used,
  with a dot for each turn-end verdict; then, at each bias from -2
  to 2 and the one last used, where sparkjoy starts checking at a turn end and
  how many of the turn-end verdicts that recorded Claude's β would have
  compacted, recounted by the rule each check states.
- **Fitted figures**: each figure fitted to these sessions beside sparkjoy's
  default: where it checks at turn ends and in idle sessions, the β thresholds
  its checks state at a few sizes, and each measured figure beside its sample
  size and the figure sparkjoy uses, blended with its default, and whether they
  were saved. When at least two compactions exist, it also shows a histogram of
  the context on the first request after each compaction, with its median and
  the fitted and default figures. A window without compactions has nothing to
  fit them to, and the plugin keeps the ones it had.
- **Sessions**: every session, sortable and searchable, with its context per
  request, its compactions, sparkjoy's checks and its cost in each column.
  Opening one shows its context at each request, as it ran and replayed, and
  each check with its verdict and reason and each of Claude Code's compactions.

The savings come from replaying each session's logged requests with sparkjoy's
compactions where it made them and without them, at list prices for the
session's model, so they are estimates. In the replay as the sessions ran,
every compaction that wasn't sparkjoy's stays where it ran. Without sparkjoy's,
the replay compacts each session two ways: at about 967k, the end of the full 1M
window, and after any request from about 367k, Claude Code's 400k default. Work
done is the cost model's estimate of what the requests got done at each turn's β
(0.5 where no verdict gave one), which depends only on how much context each
request kept; compactions in the middle of a turn are the measured difference
between the columns.
On a subscription the same tokens count against usage limits rather than a
bill. The page leaves out sessions that compacted before 200k, as a session
with a 200k context window does, and says so, since sparkjoy acts only in
sessions with a 1M window.
