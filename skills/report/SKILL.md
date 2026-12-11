---
name: report
description: Shows a page of what sparkjoy did in the user's Claude Code sessions, with each verdict, the context it kept and what that cost, and the thresholds fitted to them. Use for "sparkjoy report", "what has sparkjoy done", or "how much did compacting save".
user-invocable: false
---

# sparkjoy report

Draft the report from the user's transcripts in `~/.claude/projects` (or
`$CLAUDE_CONFIG_DIR/projects`) into a temporary directory:

```
DIR=$(mktemp -d)
SPARKJOY_DATA="${CLAUDE_PLUGIN_DATA}" uv run --script --locked "${CLAUDE_PLUGIN_ROOT}/model/report.py" --figures --draft "$DIR"
```

With `--figures` the script also saves the fitted cost-model figures to
`figures.json` in sparkjoy's data folder (where it reads sparkjoy's log), so
from the next turn end the plugin uses them in place of its defaults. It covers
the last 14 days; when the user names another window, pass `--since` and
`--until`, each an ISO date or time (read as local time unless it carries an
offset).

It needs `uv`, which fetches Python and numpy on first use. If `uv` is missing,
point the user to https://docs.astral.sh/uv/ to install it. The draft step reads
every transcript modified in the window, its subagents' too, at low priority
across the machine's cores, which takes about half a minute for two weeks of
heavy use, and longer for a longer window.

The draft writes three files in `$DIR`:

- `summary.json`: structured facts for the window — per-session active coverage
  (`on`, `classify`, `off`, `unlogged`, and `active_share`), whether data is
  thin, cost and efficiency arms (both across the window and active-only when
  coverage is partial), check counts and cache misses, shortfalls, mix of work,
  fitted figures with sample counts and blend shares, top sessions, and which
  section placeholders exist.
- `report.md`: a short editable Markdown template with `window:` frontmatter, a
  pre-filled opening paragraph, and `{{section}}` placeholders.
- `bundle.json`: the pre-rendered HTML/SVG sections and interactive session
  payload.

Read `$DIR/summary.json` and `$DIR/report.md`, then decide what best serves the
user:

- **Answer in chat alone** when there is little to open a browser page for — no
  sessions, only 200k sessions, or a brand-new install with no verdicts and no
  compactions. Report coverage, figure status, and whether hooks look unloaded
  (`coverage.lifecycle_logged` is false while sessions passed where sparkjoy
  checks by default).
- **Keep thin data honest** when few compactions ran or sparkjoy was active in
  less than half of the sessions (such as right after install, in classify mode,
  or after toggling sparkjoy off and on). State coverage, check health, and
  fitted-figure status rather than claiming savings or efficiency percentages,
  and leave `{{glance}}` and `{{cost}}` out unless the user specifically asks
  for the replay breakdown.
- **Shape the page when data is rich**: tighten the opening takeaway if anything
  in `summary.json` stands out (partial coverage, a cache-miss cluster,
  classify-mode sessions, an outlier session, or a shifted threshold), insert
  short Markdown notes above or between `{{section}}` placeholders where they
  help, or drop sections that add noise. Edit `$DIR/report.md` directly; keep
  placeholder names exact (`--render` errors on unknown names). In user-facing
  text, write `sparkjoy` in lowercase, call each judge request a "check" and its
  answer a "verdict", and call work done per dollar "efficiency".

When opening a page is worthwhile, render `$DIR/report.md` against
`$DIR/bundle.json` and open the resulting private HTML file (pass `--no-open`
where no browser can open it, such as on a remote machine):

```
uv run --script --locked "${CLAUDE_PLUGIN_ROOT}/model/report.py" --render "$DIR"
```

Rendering takes a fraction of a second and prints the HTML file's path. Reply
with the main takeaway and the page's path.

Each placeholder renders one section when the window has data for it:

- `{{glance}}` (**At a glance**): tiles for mid-turn compactions and total
  compactions against the 400k default, cost of checks, and the share that
  missed the prompt cache (with how many came while other sessions lost their
  cache too).
- `{{cost}}` (**Cost and efficiency**): sparkjoy, the 400k default, and the full
  window side by side (cost, cost with subagents, work done, efficiency,
  mid-turn compactions, and all compactions), a square chart of work done
  against cost, a breakdown against the 400k default, and cost per day.
- `{{compactions}}` (**Compactions**): compactions by origin, checks by trigger
  and verdict, a chart of checks by context size, and post-compaction cache
  survival.
- `{{problems}}` (**Where sparkjoy fell short**): expandable rows for cache
  misses (with concurrent cache losses in other sessions), failed checks, late
  verdicts, idle returns past the idle threshold with no idle check between, and
  sessions that cost more with sparkjoy than at the full window. Misses that
  keep coming with no other session losing its cache are worth `/sparkjoy bug`.
- `{{mix_of_work}}` (**Mix of work**): dotplot of Claude's β estimates at turn
  ends, in idle sessions, and in mid-turn samples, plus the boundary turn ends
  to inspect.
- `{{bias}}` (**Bias toward compacting**): β-threshold curve for biases −2, 0,
  2, and the last used bias, with each turn-end verdict plotted and recounted by
  the rule each check states.
- `{{figures}}` (**Fitted figures**): fitted turn-end and idle starts, β
  thresholds, and each measured figure beside its sample size, sparkjoy's
  default, and the blended figure sparkjoy uses, plus a post-compaction context
  histogram when at least two compactions exist.
- `{{sessions}}` (**Sessions**): sortable, searchable session list that opens
  into each session's context trace, checks with reasons, and compactions.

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
