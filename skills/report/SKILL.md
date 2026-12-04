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

With `--figures` it also saves where sparkjoy asks idle sessions from, its
estimate of where compacting one can first be worthwhile, and the figures its
question's threshold takes, such as the context after a compaction and the
tokens a request adds, fitted to the same sessions, with the price of a cached
read, which `/sparkjoy` states costs in, to `figures.json` in sparkjoy's data
folder, where it also reads sparkjoy's log. Those figures also
set where sparkjoy starts asking at a turn end: where the threshold rises above
0, where compacting can first be worthwhile. From the next turn end, the plugin
uses them in place of its defaults.

It covers the last 14 days. When the user names another window, pass it as
`--since` and `--until`, each an ISO date or time, read as local time unless it
carries an offset. Pass `--no-open` where no browser can open the page, such as
on a remote machine, and give the user the path.

It needs `uv`, which fetches Python and numpy on first use. If `uv` is missing,
point the user to https://docs.astral.sh/uv/ to install it. The script reads
every transcript modified in the window at low priority, which takes about half
a minute for two weeks of heavy use, and longer for a longer window.

Reply with the summary it printed and the page's path. Both open on the
result: the context the sessions kept past where Claude Code's 400K default
compacts, and what they cost against that default and against keeping the full
window; or, where sparkjoy made no compaction, such as on a first run, what
compacting where it would ask with figures fitted to the same sessions would
have saved; or why it had nothing to do. The page then shows:

- **Sessions**: for each session where sparkjoy gave a verdict, its context per
  request with and without sparkjoy's compactions, and the cost of each.
- **Verdicts**: every verdict sparkjoy logged in the window, newest first,
  with the context size, whether a turn end or an idle session prompted it,
  whether its question missed the prompt cache, and the model's reason. The
  checks' cost in the savings prices each miss's unread input as a cache write. Under its old name, compact-when-done, it logged
  only the checks that compacted.
- **Cache misses**: each question that missed the prompt cache, with how much
  of the context it read from it, and how many of the other sessions active
  since its session's last request lost their own cache meanwhile, as signing
  in to another account makes them do. Idle misses that keep coming without a
  cause the user knows of are worth `/sparkjoy bug`.
- **Thresholds**: where sparkjoy would ask with figures fitted to these
  sessions, at turn ends from where its threshold rises above 0 and in idle
  sessions from where asking costs least for them, beside where it asks with
  its default figures (about 320k and 175k) and never compacting, with what
  each costs and what each saves per unit of work against never compacting, at
  the cost model's base case for how much past context is worth to the work.
- **Compact bias**: at each bias from -2 to 2 and at the one last used, where sparkjoy
  starts asking at a turn end and how many of the turn-end verdicts that
  recorded Claude's share of the context would have compacted, recounted by
  the rule the question states.
- **Mix of work**: where Claude's answers at turn ends gave β, how much more a
  request gets done with more context, their mean and the share above 1, and
  the two kinds of work fitted to them with the same mean, spread and skew,
  beside the cost model's base case. They come only from the turn ends sparkjoy
  asks at, where compacting can be worthwhile, each β is Claude's estimate,
  and nothing sparkjoy decides uses the fit yet.
- **Fitted figures**: where it asks idle sessions from and the figures it
  saved. A window without
  compactions has nothing to fit them to, and the plugin keeps the ones it
  had.
- **Idle returns**: each time a session left with 175k or more in context took
  a new message after an hour or more, and whether a compaction came in
  between.

The savings come from replaying each session's logged requests with sparkjoy's
compactions where it made them and without them, at list prices for the
session's model, so they are estimates. In the replay as the sessions ran,
every compaction that wasn't sparkjoy's stays where it ran. Without sparkjoy's,
the replay compacts each session two ways: at about 965k, the end of the full 1M
window, which the headline compares against; and after any request from about
367k, Claude Code's 400K default, which the next line compares against. On a
subscription the same tokens count against usage limits rather than a bill. The
page leaves out sessions that compacted before 200k, as a session with a 200k
context window does, and says so, since sparkjoy acts only in sessions with a
1M window.
