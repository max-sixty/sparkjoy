---
name: report
description: Shows a page of what sparkjoy did in the user's Claude Code sessions, with each verdict, the context it kept and what that cost, and the thresholds fitted to them. Use for "sparkjoy report", "what has sparkjoy done", or "how much did compacting save".
allowed-tools:
  - Bash(uv run --script --locked "${CLAUDE_PLUGIN_ROOT}/model/report.py" --data "${CLAUDE_PLUGIN_DATA}" *)
  - Bash(uv run --script --locked "${CLAUDE_PLUGIN_ROOT}/model/report.py" --render *)
---

# sparkjoy report

Draft the report from the user's transcripts in `~/.claude/projects` (or
`$CLAUDE_CONFIG_DIR/projects`). Run it, and the command below that renders the
page, with the Bash tool, on its own, with no `cd` or other command joined to
it: this skill lets only these two run without asking the user's permission.

```
uv run --script --locked "${CLAUDE_PLUGIN_ROOT}/model/report.py" --data "${CLAUDE_PLUGIN_DATA}" --figures --draft
```

With `--figures` the script also saves the fitted cost-model figures to
`figures.json` in sparkjoy's data folder (where it reads sparkjoy's log), so
from the next turn end the plugin uses them in place of its defaults. It covers
the last 14 days; when the user names another window, add `--since` and
`--until` at the end, each an ISO date or time (read as local time unless it
carries an offset).

It needs `uv`, which fetches Python and its locked dependencies on first use. If
`uv` is missing, point the user to https://docs.astral.sh/uv/ to install it. The
draft step reads every transcript modified in the window, its subagents' too, at
low priority across the machine's cores, which takes about half a minute for two
weeks of heavy use, and longer for a longer window.

The draft prints a summary, then:

- the facts about the window, as JSON: per-session coverage (`on`, `classify`,
  `off`, `unlogged`), whether data is thin, cost and efficiency arms, check
  counts, shortfalls, mix of work, fitted figures with sample counts and blend
  shares, top sessions, and available section placeholders;
- the page as Markdown: a short editable template with the default opening
  paragraph and `{{section}}` placeholders;
- last, the path of a private temporary directory holding the pre-rendered
  sections, which only the render step reads.

Work from what it prints, since reading files in that directory would ask the
user's permission, and decide what best serves the user:

- **Answer in chat alone** when `sections_available` is empty or the window has
  no checks, no compactions and no simulation worth opening a page for.
- **When `thin_data` is true**, the default Markdown already withholds
  savings claims and drops `{{glance}}`, `{{cost}}`, `{{work_against_cost}}`,
  `{{daily}}`, `{{method}}`, `{{mix_of_work}}`, `{{bias}}` and `{{figures}}`, and
  its session list gives each session's cost as it ran without comparing it;
  keep it that way unless the user specifically asks for the replay breakdown,
  and note any shortfalls (such as cache misses, failed checks, or an unusual
  cost-more session) from the facts if relevant.
- **Shape the page when data is rich**: the opening leads with efficiency,
  since that is what sparkjoy aims at, and gives cost beside the work it bought.
  Keep that order in the page and in your reply, whichever figure is the more
  striking. The page is short by design, so add a Markdown note only for
  something in the facts the page doesn't already say (a cache-miss cluster, an
  outlier session, a shifted threshold), and drop sections that add noise.

In everything the user sees — both the rendered page and your chat reply — write
`sparkjoy` in lowercase, call each judge request a "check", its answer a
"verdict", and the judge behind checks "the model" rather than bare "Claude",
call work done per dollar "efficiency", call the numerator "work done", and
reserve "savings" for dollar cost. The reader sees only the rendered page and
your reply, never the draft's facts, template, directory, or placeholder names,
so never mention them or other internals in the page or your reply.

When opening a page is worthwhile, render the Markdown, edited or not, against
the directory the draft printed, passing it on stdin (pass `--no-open` where no
browser can open it, such as on a remote machine):

```
uv run --script --locked "${CLAUDE_PLUGIN_ROOT}/model/report.py" --render "<draft-dir>" <<'SPARKJOY_REPORT_END'
<the page's Markdown>
SPARKJOY_REPORT_END
```

Rendering takes a fraction of a second and prints the HTML file's path. Reply
with the main takeaway and the page's path.

Available placeholders (included when the window has data for them):

- `{{glance}}`: tiles for mid-turn compactions, total compactions, cost of checks, and cache-miss rate.
- `{{cost}}`: a table of efficiency, work done, cost, cost of checks and compactions, as the sessions ran and in each replay.
- `{{work_against_cost}}`: work done against cost, as the sessions ran and in each replay, as a chart.
- `{{simulation}}`: for the sessions sparkjoy didn't run in, before it was installed or while it was off, the cost, work done, efficiency and compactions a simulation of it gives, beside the 400k default and the full 1M window.
- `{{problems}}`: cache misses (misses with no other session losing its cache are worth `/sparkjoy bug`), failed checks, late verdicts, unasked idle returns, and sessions that cost more with sparkjoy.
- `{{review}}`: the closest calls, the turn-end verdicts nearest to going the other way, with the model's reasons.
- `{{sessions}}`: sortable, searchable session list with context traces, checks, and compactions.

These wait closed on the page, each under a one-line summary:

- `{{daily}}`: what the sessions cost on each day, as they ran and in each replay.
- `{{compactions}}`: compactions by origin, the context after each, whether the next request came before the cache expired, checks by trigger and verdict, and checks by context size.
- `{{mix_of_work}}`: the model's β estimates at turn ends, in idle sessions, and in mid-turn samples.
- `{{bias}}`: β-threshold curves across biases with turn-end verdicts plotted and recounted.
- `{{figures}}`: fitted thresholds and each measured figure beside its sample count, default, and blended value.
- `{{method}}`: how work done and cost are estimated, and which turns the difference from the 400k default came in.

The savings come from replaying each session's logged requests with sparkjoy's
compactions where it made them and without them, at list prices for the
session's model, so they are estimates. In the replay as the sessions ran,
every compaction that wasn't sparkjoy's stays where it ran. Without sparkjoy's,
the replay compacts each session two ways: at about 967k, the end of the full 1M
window, and after any request from about 367k, Claude Code's 400k default. Work
done is the cost model's estimate of what the requests got done at each turn's β
(where no check gave one, the β that a line fitted to the checks the session's
model answered gives at the turn's context), which depends only on how much
context each request kept; the counts of mid-turn compactions in each column
come from the replay itself, not from the cost model.
In sessions sparkjoy didn't run in, the replay simulates it: at each check it
would have made, it draws the verdict's β from those the session's model gave in
the user's checks, with sparkjoy's defaults among them, compacts where that is
below the check's threshold, and reports the mean of 20 such replays.
On a subscription the same tokens count against usage limits rather than a bill.
The page leaves out sessions that compacted before reaching 200k tokens, as a
session with a 200k context window does, and says so, since sparkjoy acts only
in sessions with a 1M window.
