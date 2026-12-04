#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy>=2.1"]
# ///
"""Writes a page about what sparkjoy did in your Claude Code sessions, and opens it.

    uv run --script model/report.py                                  # the last 14 days
    uv run --script model/report.py --since 2026-11-01 --until 2026-11-08
    uv run --script model/report.py --no-open                        # write it without opening it

The page opens on the context these sessions kept past where Claude Code's 400K default
compacts, and what they cost against that default and against keeping the full window, or,
before sparkjoy has compacted, on what compacting where it would ask with figures fitted to
these sessions would have saved, or on why it had nothing to do. It shows every verdict sparkjoy logged in
the window, the thresholds the cost model of docs/cost-model.md fits to the same sessions,
and the returns to a large
context after an hour or more idle. It leaves out the sessions that compacted before 200k, as
a session with a 200k context window does, where sparkjoy doesn't act. It reads, replays
and fits with fit.py, so it opens only the transcripts modified since --since, at low
priority.
With --figures it also saves, as JSON, the figures sparkjoy's question uses, fitted to
the same sessions, to figures.json in sparkjoy's data folder, $SPARKJOY_DATA, where
hooks/register.ts reads them, or to the file it names. It prints a summary and the
page's path.
"""

import argparse
import base64
import html
import json
import tempfile
import warnings
import webbrowser
from collections import Counter
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import fit
import numpy as np

RETURN = (
    3600  # seconds a session sits idle before taking it up again counts as a return
)
DOC = "https://github.com/max-sixty/sparkjoy/blob/main/docs/cost-model.md"
ASSETS = Path(__file__).resolve().parents[1] / "assets"
ROWS = 20  # the rows a long table shows until the reader opens the rest
# A session with a 200k context window compacts at its end before the context reaches this, at
# about 165k in my sessions of January to March 2026, and Claude Code's idle compaction starts
# here.
SMALL = 200_000
KINDS = list(fit.KINDS.values())
# What each verdict means, from `judge` in hooks/register.ts.
MEANING = {
    "compacted": "The model said to compact, and sparkjoy began compacting.",
    "would compact": "The model said to compact, and sparkjoy, set to classify, left the context as it was.",
    "kept": "The model said to keep going.",
    "unreadable": "The model's reply wasn't the JSON the question asks for.",
    "no verdict": "The model gave no reply.",
    "dropped": "The conversation moved on before the reply came, so sparkjoy set it aside.",
    "failed": "An error stopped the check.",
}
MISSED = (
    "Its question read less than nine tenths of the context from the prompt cache, and the savings price the "
    "rest as a cache write. sparkjoy logs these from 27 November 2026 on."
)


# How the page names who made a compaction, by its origin (fit.origin).
MADE_BY = {
    "sparkjoy": "sparkjoy",
    "auto": "Claude Code",
    "idle": "Claude Code",
    "user": "/compact",
    "other": "another tool",
}


def returns(S):
    """Each request that took up a context from where sparkjoy asks idle sessions by default or more
    after RETURN seconds idle, with
    that context, who compacted it in between, if anyone, and what the request's cache write of
    its prompt cost in dollars (None for a model with no price here)."""
    rows = []
    for s in S:
        c = fit.prices(s.model, s.ttl) if s.model in fit.PRICES else None
        # Who made each compaction, by the first request after it.
        made = {int(np.searchsorted(s.t, t)): by for t, by, _ in s.compactions}
        for j in np.flatnonzero(
            np.roll(s.end, 1) & (s.gap >= RETURN)
        ):  # gap[0] is 0, so j > 0
            context = s.size[j - 1] + s.out[j - 1]
            if context >= fit.default_idle_start():
                by = MADE_BY.get(made.get(j))
                rows.append((s, j, context, by, c and s.write[j] * c.write * c.read))
    return sorted(rows, key=lambda r: -r[0].t[r[1]])


def follows(S):
    """What came after each compaction sparkjoy made, by its session's first request after it:
    "lapsed" where, without the compaction, that request would have found the prompt cache lapsed
    (fit.lapsed); "held" where it came sooner; and "none" where no request came by the window's
    end."""
    out = Counter()
    for s in S:
        lapsed = fit.lapsed(s, s.ttl)
        for t, by, _ in s.compactions:
            if by == "sparkjoy":
                j = np.searchsorted(s.t, t)
                out["none" if j == len(s.t) else "lapsed" if lapsed[j] else "held"] += 1
    return out


def misses(found, verdicts):
    """The verdicts whose question missed the prompt cache, in the order of `verdicts`. Beside each
    are two counts over the other sessions in `found`, between the session's last request before
    the verdict and the verdict: the sessions that sent a request, and those of them that wrote
    their whole context to the cache again before its lifetime ran out, as each session that
    follows a sign-in to another account does. Both are None where the window holds no request of
    the session before the verdict."""
    missed = [(s, v) for s, v in verdicts if v.missed]
    if not missed:
        return []
    t = np.concatenate([s.t for s in found])
    who = np.concatenate([np.full(len(s.t), i) for i, s in enumerate(found)])
    lost = np.concatenate([s.rewrote & (s.gap < s.ttl) for s in found])
    index = {id(s): i for i, s in enumerate(found)}
    rows = []
    for s, v in missed:
        j = np.searchsorted(s.t, v.t, side="right") - 1
        if j < 0:
            rows.append((s, v, None, None))
            continue
        span = (t > s.t[j]) & (t <= v.t) & (who != index[id(s)])
        rows.append((s, v, len(set(who[span])), len(set(who[span & lost]))))
    return rows


def cramped(s):
    """The session compacted before its context reached SMALL, as a session with a 200k context
    window does, and sparkjoy gave no verdict in it. sparkjoy acts only in a 1M window
    (WINDOW in hooks/decision.ts), and the replay, which lets the context grow to the full window
    with sparkjoy's compactions, doesn't hold for a smaller one."""
    return (
        not s.verdicts
        and s.size.max() < SMALL
        and any(
            by == "auto" and 0 < (before or 0) < SMALL
            for _, by, before in s.compactions
        )
    )


def reached(s):
    """sparkjoy would have asked in the session with its default figures: a turn end left its context
    where it starts asking at turn ends or above, or where it starts asking in idle sessions or above
    before it sat idle as long as sparkjoy waits."""
    context = s.size + s.out
    idle = (
        s.end[:-1]
        & (context[:-1] >= fit.default_idle_start())
        & (s.idle[1:] > fit.IDLE[s.ttl])
    )
    return bool((s.end & (context >= fit.default_start())).any() or idle.any())


def usual_model(S):
    """The model most of the sessions' requests used, of those with a price here, or Opus 5.5."""
    use = Counter()
    for s in S:
        if s.model in fit.PRICES:
            use[s.model] += len(s.size)
    return use.most_common(1)[0][0] if use else "claude-opus-5-5"


def thresholds(S, p, model, ttl):
    """Where sparkjoy asks with the figures fitted to these sessions, at `model`'s prices: at turn
    ends from where the share threshold its question states first rises above 0 (fit.asks_from),
    and in idle sessions from where compacting one first costs less than keeping it
    (fit.idle_start). Then what the sessions cost in dollars compacting from there, from where
    sparkjoy asks with its default figures and never, and what the first two save per unit of
    effectiveness against never compacting, at the base case for β."""
    c = fit.prices(model, ttl)
    # Where the window holds no idle question to measure LAPSED and ENDED by, the question keeps
    # its own, as `resolveFigures` in hooks/decision.ts does.
    if not np.isfinite(p.idle_lapsed):
        mine = fit.defaults()[0]
        p = replace(p, idle_lapsed=mine.idle_lapsed, idle_ended=mine.idle_ended)
    starts = (fit.asks_from(p, c), fit.idle_start(p, c))
    # Cost and effectiveness, summed over the sessions, for each policy.
    arms = {
        name: [v.sum() for v in fit.arm(S, p, c, ttl, threshold, idle=idle)]
        for name, (threshold, idle) in (
            ("never", (np.inf, None)),
            ("fitted", starts),
            ("author", (fit.default_start(), fit.default_idle_start())),
        )
    }
    unit = {name: cost / work for name, (cost, work) in arms.items()}
    return {
        "model": model,
        "ttl": ttl,
        # Where sparkjoy asks with these figures, at turn ends and in idle sessions.
        "starts": starts,
        "cost": {name: cost * c.read for name, (cost, _) in arms.items()},
        "saved": 1 - unit["fitted"] / unit["never"],
        "saved_author": 1 - unit["author"] / unit["never"],
        "compactions": p.compactions,
    }


# The biases the report recounts the turn-end verdicts at, beside the one the latest question took.
BIASES = (-2, -1, 0, 1, 2)


def recount(verdicts):
    """How the turn-end verdicts that recorded Claude's share, and that the conversation didn't
    move on from, would have gone at each bias in BIASES and at the latest question's own, by the
    rule each question states: compact where the share is below the threshold, unless a mistake is
    likely. For each bias, where sparkjoy starts asking at a turn end with the latest question's
    figures, and how many of the verdicts would have compacted, with each question's figures and
    window. Also how many verdicts the rule gives as Claude gave them, at the thresholds their
    questions stated. None where no verdict recorded a share.

    A share is below the threshold rounded to a whole percent, as the question states it, exactly
    when the threshold is at least the share's whole part plus a half, so one `is_cheapest` call at
    that share replays a verdict at another bias."""
    asked = [v for _, v in verdicts if v.turn_end and v.kind != "dropped"]
    if not asked:
        return None
    rule = lambda e, threshold: not e.mistake and e.share < threshold
    latest = max(asked, key=lambda v: v.t).turn_end
    p, c = fit.priced(latest.figures)
    each = [(v.tokens, v.turn_end, fit.priced(v.turn_end.figures)) for v in asked]
    return {
        "bias": latest.bias,
        "rows": [
            (
                bias,
                fit.asks_from(p, c, bias, latest.window),
                sum(
                    not e.mistake
                    and fit.is_cheapest(
                        q, cq, x, (e.share // 1 + 0.5) / 100, bias, e.window
                    )
                    for x, e, (q, cq) in each
                ),
            )
            for bias in sorted({*BIASES, latest.bias})
        ],
        "verdicts": len(asked),
        "matched": sum(rule(e, e.threshold) == e.compact for _, e, _ in each),
    }


def tokens(n):
    if n == np.inf:  # where sparkjoy's question's threshold is 0 at every size
        return "never"
    return f"{n / 1e6:,.1f}M" if n >= 10_000_000 else f"{n / 1000:,.0f}k"


def usd(x):
    sign = "−" if x < 0 else ""
    return f"{sign}${abs(x):,.0f}" if abs(x) >= 10 else f"{sign}${abs(x):,.2f}"


def signed(share):
    n = round(share * 100)
    return f"{'−' if n < 0 else ''}{abs(n)}%"


def change(share):
    """A share saved, as "N% less", or as "N% more" when it is negative."""
    return f"{abs(share):.0%} {'less' if share >= 0 else 'more'}"


def when(t):
    d = datetime.fromtimestamp(t).astimezone()
    return f"{d:%b} {d.day} {d:%H:%M}"


def days(since, until):
    a, b = since.astimezone(), until.astimezone()
    return f"{a:%b} {a.day}{f', {a.year}' if a.year != b.year else ''} to {b:%b} {b.day}, {b.year}"


def duration(seconds):
    if round(seconds) < 60:
        return f"{round(seconds)} s"
    h, m = divmod(round(seconds / 60), 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"


def model_name(model):
    family, *version = model.removeprefix("claude-").split("-")
    return f"{family.title()} {'.'.join(version)}"


# The figures sparkjoy's question uses, by the names of their constants in hooks/decision.ts,
# each with how the page and the summary name and show it.
FIGURES = (
    ("K", "context after a compaction", tokens),
    ("P", "system prompt and tools within it", tokens),
    ("SUMMARY", "output of the request that writes the summary", tokens),
    ("G", "context added per request", "{:,.0f}".format),
    ("OUT", "output per request", "{:,.0f}".format),
    ("IN", "uncached input per request", "{:,.0f}".format),
    ("READ", "cached reads a token in the context costs a request", "{:.2f}".format),
    ("INPUT", "cached reads an uncached input token costs", "{:g}".format),
    ("WRITE", "cached reads a cache write costs", "{:g}".format),
    ("OUTPUT", "cached reads an output token costs", "{:g}".format),
    ("PRICE", "dollars a million cached reads cost", lambda v: f"${v * 1e6:.2f}"),
    (
        "LAPSED",
        "idle questions after which the user returned once the cache had lapsed",
        "{:.0%}".format,
    ),
    ("ENDED", "idle questions after which the user never returned", "{:.0%}".format),
)


def figures(p, c):
    """The figures sparkjoy's question uses, fitted to these sessions at the prices `c`, by
    the names of their constants in hooks/decision.ts. Any the window couldn't measure is left
    out, and the question uses the one in `AUTHOR` instead. They also decide where sparkjoy starts
    asking, at a turn end and in an idle session."""
    fitted = {
        "K": p.K,
        "P": p.P,
        "SUMMARY": p.N,
        "G": p.g,
        "OUT": p.out,
        "IN": p.inp,
        "READ": p.h,
        "INPUT": c.input,
        "WRITE": c.write,
        "OUTPUT": c.output,
        "PRICE": c.read,
        "LAPSED": p.idle_lapsed,
        "ENDED": p.idle_ended,
    }
    return {k: v for k, v in fitted.items() if np.isfinite(v)}


def esc(text):
    return html.escape(str(text), quote=True)


def bold(text):
    """A summary paragraph as HTML, with what it puts between ** in bold."""
    return "".join(
        f"<b>{esc(part)}</b>" if i % 2 else esc(part)
        for i, part in enumerate(text.split("**"))
    )


def logo():
    """sparkjoy's lockup from assets/, its brackets and name in the page's ink and its dots in the
    accent, so it follows the page's colour scheme as the README's pair of lockups does."""
    svg = (ASSETS / "logo-light.svg").read_text()
    return (
        svg.replace('fill="#1f2328"', 'fill="currentColor"')
        .replace('fill="#bf397a"', 'class="accent"')
        .replace("<svg ", '<svg class="logo" role="img" aria-label="sparkjoy" ', 1)
    )


def icon():
    """The plugin's icon, the mark on a pink tile, as the page's favicon."""
    svg = base64.b64encode((ASSETS / "icon.svg").read_bytes()).decode()
    return (
        f'<link rel="icon" type="image/svg+xml" href="data:image/svg+xml;base64,{svg}">'
    )


def more(n, label):
    """The toggle above a table of `n` rows that shows the rows past the first ROWS, which the CSS
    hides while it is closed."""
    if n <= ROWS:
        return ""
    return (
        f'<details class="more"><summary><span class="all">Show all {n:,} {label}</span>'
        f'<span class="first">Show the first {ROWS}</span></summary></details>'
    )


def name(s, limit=60):
    title = s.title if len(s.title) <= limit else s.title[: limit - 1].rstrip() + "…"
    return f'<span title="{esc(s.title)}">{esc(title)}</span>'


def anchor(heading):
    return heading.lower().replace(" ", "-")


def h2(heading):
    return f'<h2 id="{anchor(heading)}">{heading}</h2>'


def mark(kind):
    return f'<span class="mark {kind.replace(" ", "-")}" aria-hidden="true"></span>'


def moment(v):
    """What prompted the verdict: an idle session or a turn end."""
    return "" if v.tokens is None else f"idle {v.idle} min" if v.idle else "turn end"


def at(v):
    where = moment(v)
    if v.missed:
        where += ", missed the cache"
    return where


def table(head, rows, numeric=(), wrap=()):
    """A table whose `numeric` columns align right and whose `wrap` columns may break lines."""
    cls = lambda i: " class=num" if i in numeric else " class=wrap" if i in wrap else ""
    th = "".join(f"<th{cls(i)}>{h}</th>" for i, h in enumerate(head))
    body = "".join(
        "<tr>" + "".join(f"<td{cls(i)}>{c}</td>" for i, c in enumerate(row)) + "</tr>"
        for row in rows
    )
    return f'<div class="scroll"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def sparkline(s, ran, without, w=240, h=44):
    """The context each request carried, with sparkjoy's compactions and without them, and a dot
    at each verdict: the README's chart, small."""
    n = len(ran)
    x = lambda j: f"{j / max(n - 1, 1) * (w - 6) + 3:.0f}"
    y = lambda v: f"{h - 3 - min(v, fit.WINDOW) / fit.WINDOW * (h - 6):.0f}"
    # One point per pixel the line moves to, which keeps a page of many sessions light.
    line = lambda trace: " ".join(
        dict.fromkeys(f"{x(j)},{y(trace[j])}" for j in range(n))
    )
    dots = "".join(
        f'<circle class="dot {v.kind.replace(" ", "-")}" cx="{x(j)}" cy="{y(ran[j])}" r="3">'
        f"<title>{esc(f'{v.kind.capitalize()}, {when(v.t)}: {v.reason}')}</title></circle>"
        for v in s.verdicts
        for j in [max(int(np.searchsorted(s.t, v.t)) - 1, 0)]
    )
    start = y(fit.default_start())
    return (
        f'<svg class="spark" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" '
        f'aria-label="Context per request, with and without sparkjoy">'
        f'<line class="start" x1="0" x2="{w}" y1="{start}" y2="{start}"/>'
        f'<polyline class="without" points="{line(without)}"/><polyline class="with" points="{line(ran)}"/>'
        f"{dots}</svg>"
    )


CSS = """
:root { color-scheme: light dark; --page: #ffffff; --ink: #0b0b0b; --muted: #52514e; --rule: #e4e3df;
  --tile: #f6f5f2; --with: #bf397a; --without: #d97757; --accent: #bf397a; }
@media (prefers-color-scheme: dark) { :root { --page: #0d1117; --ink: #f0efec; --muted: #a9a89f;
  --rule: #30302d; --tile: #161b22; --with: #bf397a; --without: #d57353; --accent: #bf397a; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink);
  font: 15px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }
main { max-width: 1000px; margin: 0 auto; padding: 32px 16px 64px; }
h1 { margin: 0; line-height: 0; }
.logo { height: 36px; width: auto; max-width: 100%; }
.logo .accent { fill: var(--accent); }
h2 { font-size: 18px; margin: 40px 0 8px; }
p { margin: 8px 0; max-width: 72ch; }
a { color: var(--with); }
.sub, .note { color: var(--muted); }
.sub { margin-top: 12px; }
.note { font-size: 13px; }
.lead { font-size: 19px; line-height: 1.45; margin: 24px 0 12px; }
.tiles { display: flex; flex-wrap: wrap; gap: 8px; margin: 16px 0 8px; }
.tile { background: var(--tile); border-radius: 6px; padding: 8px 14px; min-width: 104px; }
.tile b { display: block; font-size: 22px; font-variant-numeric: tabular-nums; }
.tile span { color: var(--muted); font-size: 13px; }
.tile.zero b { color: var(--muted); font-weight: 400; }
.summary { border-top: 1px solid var(--rule); margin-top: 16px; padding-top: 8px; }
.summary p b { font-variant-numeric: tabular-nums; }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; font-size: 13px; width: 100%; }
th { text-align: left; font-weight: 600; color: var(--muted); border-bottom: 1px solid var(--rule); padding: 6px 8px; white-space: nowrap; }
td { border-bottom: 1px solid var(--rule); padding: 6px 8px; vertical-align: top; white-space: nowrap; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
td.wrap { white-space: normal; min-width: 160px; }
.narrow table { width: auto; }
.narrow th, .narrow td:first-child { white-space: normal; }
.mark { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; vertical-align: 0;
  background: var(--muted); }
.mark.compacted { background: var(--with); }
.mark.would-compact { background: color-mix(in srgb, var(--with) 40%, var(--page)); }
.mark.kept { background: none; box-shadow: inset 0 0 0 1.5px var(--with); }
.spark { display: block; }
.spark polyline { fill: none; stroke-width: 1.5; stroke-linejoin: round; }
.spark .with { stroke: var(--with); }
.spark .without { stroke: var(--without); }
.spark .start { stroke: var(--muted); stroke-opacity: 0.5; stroke-dasharray: 3 3; }
.spark .dot { fill: var(--muted); stroke: var(--page); stroke-width: 1.5; }
.spark .dot.compacted { fill: var(--with); }
.spark .dot.would-compact { fill: color-mix(in srgb, var(--with) 40%, var(--page)); }
.spark .dot.kept { fill: var(--page); stroke: var(--with); }
.legend { display: flex; gap: 16px; flex-wrap: wrap; color: var(--muted); font-size: 13px; margin: 4px 0 8px; }
.legend i { display: inline-block; width: 16px; height: 0; border-top: 2px solid; vertical-align: 4px; margin-right: 6px; }
.more summary { color: var(--with); cursor: pointer; font-size: 13px; margin: 8px 0; }
.more[open] .all, .more:not([open]) .first { display: none; }
"""
# Each long table shows its first ROWS rows until the toggle above it opens.
CSS += f".more:not([open]) + .scroll tbody tr:nth-child(n+{ROWS + 1}) {{ display: none; }}\n"


def work_mix(verdicts):
    """The section on the mix of work, from the β Claude gave at turn ends, or "" where no answer
    gave one: their mean and the share above 1, and the two kinds of work with the same mean,
    spread and skew (fit.mix_of), a dash where every β is the same, beside the cost model's base
    case where work differs (fit.MIX).
    An idle question's β is left out, since its work is often that of the turn end before it, which
    would then count twice."""
    asked = [(s, v) for s, v in verdicts if v.beta is not None and v.idle is None]
    if not asked:
        return ""
    betas = np.array([v.beta for _, v in asked])
    lo, hi = (tokens(f([v.tokens for _, v in asked])) for f in (min, max))
    sessions = len({id(s) for s, _ in asked})
    fitted, base = fit.mix_of(betas), fit.MIX
    kind = lambda share, beta: f"{share:.0%} at β = {beta:.2f}"
    fitted_kind = lambda i: kind(*fitted[i]) if fitted else "—"
    return (
        h2("Mix of work")
        + f"<p>At {len(asked):,} {'turn end' if len(asked) == 1 else 'turn ends'} in {sessions:,} "
        f"{'session' if sessions == 1 else 'sessions'}, Claude estimated β "
        "for the work ahead: how much more a request gets done with more context, where doubling "
        "the context makes a request 2<sup>β</sup> times as effective. The table gives the "
        "estimates' mean and the share above 1. The cost model's base case where work differs, "
        "which no session measures, splits the turns into two kinds of work, each with its own β. "
        "Beside it, the last two rows give the two kinds with the same mean, spread and skew as "
        "these estimates. They are fitted, not counted, so no estimate need lie at either kind's "
        "β.</p>"
        + '<div class="narrow">'
        + table(
            ["", "These turn ends", "The cost model's base case"],
            [
                ("Mean β", f"{betas.mean():.2f}", f"{sum(w * b for w, b in base):.2f}"),
                (
                    "Turns above β = 1",
                    f"{(betas > 1).mean():.0%}",
                    f"{sum(w for w, b in base if b > 1):.0%}",
                ),
                ("Kind of work that gains less", fitted_kind(0), kind(*base[0])),
                ("Kind of work that gains more", fitted_kind(1), kind(*base[1])),
            ],
            numeric=(1, 2),
        )
        + "</div>"
        + "<p class=note>sparkjoy asks at a turn end only where compacting can be worthwhile, so "
        "the work at smaller contexts is missing from these estimates, which come from contexts of "
        f"{lo if lo == hi else f'{lo} to {hi}'}. Each β is Claude's estimate rather than a "
        "measurement. Nothing sparkjoy decides uses this fit yet.</p>"
    )


def summary(found, S, verdicts, saving, past, unpriced, rows, fitted, saved, projects):
    """The paragraphs that open the page and make up the summary the script prints, with what
    reads in bold between **. The first states the result: the context these sessions kept past
    where Claude Code's 400K default compacts, and then what they cost against that default and
    against keeping the full window; or, where it made none, what compacting where it would ask with
    the fitted figures would have saved; or why it had nothing to do."""
    if not found:
        return [
            f"**No sessions to report.** No interactive Claude Code session of more than one "
            f"request in {projects} ran in this window."
        ]
    out = []
    n, small = len(S), len(found) - len(S)
    these = "this session's" if n == 1 else f"these {n:,} sessions'"
    times = lambda k: "once" if k == 1 else f"{k:,} times"
    span = lambda lo, hi: tokens(lo) if lo == hi else f"{tokens(lo)} to {tokens(hi)}"
    sessions = lambda k: "one session" if k == 1 else f"{k:,} sessions"
    # The compactions sparkjoy made that the log shows ran.
    compacted = sum(by == "sparkjoy" for s in S for _, by, _ in s.compactions)
    over, top, mid = past
    # The context kept past where the 400K default compacts, which leads wherever there is any.
    kept = over and (
        f"**These sessions kept more than {tokens(fit.DEFAULT)} of context for {over:,} "
        f"{'request' if over == 1 else 'requests'}**, up to {tokens(top)}. Claude Code's "
        "400K default would have compacted the context first"
        + (f", {times(mid)} in the middle of a turn" if mid else "")
        + "."
    )
    if kept and not saving:
        out.append(kept)
    if saving:
        ran, full, default, checks = saving
        k = sum(unpriced.values())
        left = (
            f" {k} {'session' if k == 1 else 'sessions'} where it compacted, on {', '.join(unpriced)}, "
            f"{'is' if k == 1 else 'are'} left out, as this report has no price for that model."
            if unpriced
            else ""
        )
        d, e = full - ran, default - ran
        than = lambda x, of: (
            f"{usd(abs(x))} ({abs(x) / of:.0%}) {'less' if x >= 0 else 'more'}"
        )
        compactions = (
            f"sparkjoy compacted {times(compacted)} where Claude judged the work no longer "
            "needed the detail"
        )
        cost = (
            f"these sessions cost {than(d, full)} than keeping the full window and "
            f"{than(e, default)} than"
        )
        # The context kept leads, then the compactions and what the sessions cost, with the
        # difference from the default last.
        out.append(
            f"{kept} {compactions}, and {cost} at the default."
            if kept
            else f"**{compactions}**, and {cost} at Claude Code's 400K default, which compacts "
            f"after any request from {tokens(fit.DEFAULT)}."
        )
        out.append(
            f"Replayed at the list prices of each session's model, these sessions cost {usd(ran)} as "
            f"they ran, with sparkjoy's compactions, {usd(checks)} of it for its checks. Without them, "
            f"they would have cost {usd(full)} with each session compacting at about "
            f"{tokens(fit.AUTO)}, the end of the full window, and {usd(default)} at Claude Code's "
            f"400K default. In both, Claude Code also compacts an idle context from "
            f"{tokens(fit.CC_IDLE)} in a session you had open.{left}"
        )
    elif unpriced:
        out.append(
            f"sparkjoy compacted only in sessions on {', '.join(unpriced)}, which this report has "
            "no price for."
        )
    elif compacted:
        out.append(
            f"sparkjoy compacted {times(compacted)} in this window, and too few requests followed "
            "to replay what that saved."
        )
    elif fitted:
        turn, idle = fitted["starts"]
        never, cost = fitted["cost"]["never"], fitted["cost"]["fitted"]
        pct = round(100 * (1 - cost / never))
        out.append(
            f"Compacting at every turn end from {tokens(turn)} and in every idle session from "
            f"{tokens(idle)} would have "
            + (
                f"{'cut' if pct > 0 else 'raised'} {these} cost **from {usd(never)} to "
                f"{usd(cost)}** ({abs(pct)}%) against keeping the full window"
                if pct
                else f"left {these} cost at **{usd(never)}**, the cost of keeping the full window"
            )
            + f", replayed at {model_name(fitted['model'])} list prices."
        )
    elif verdicts:
        out.append(
            f"sparkjoy gave {len(verdicts):,} {'verdict' if len(verdicts) == 1 else 'verdicts'} in "
            "this window and compacted nothing."
        )
    if held := [s for s in S if s.held]:
        at = [t for s in held for _, t in s.held]
        out.append(
            f"**sparkjoy held off Claude Code's compaction at {span(min(at), max(at))} in "
            f"{sessions(len(held))}**."
        )
    # The latest turn end sparkjoy logged in a 1M session, which says where Claude Code's window
    # and sparkjoy stand now.
    latest = max(
        (s.last_turn_end for s in S if s.last_turn_end),
        key=lambda r: r["t"],
        default=None,
    )
    # Claude Code's compactions that never reached sparkjoy, while the latest turn end finds
    # sparkjoy still holding such compactions off, as it does until /autocompact 1M sets the window.
    if (unheard := [s for s in S if s.unheard]) and latest and latest["holds_below"]:
        at = [t for s in unheard for _, t in s.unheard]
        below, threshold = latest["holds_below"], latest["auto_compact_threshold"]
        window = latest["auto_compact_window"]
        who = sessions(len(unheard))
        out.append(
            f"**{who[0].upper()}{who[1:]} compacted {times(len(at))} at {span(min(at), max(at))}, the "
            f"end of Claude Code's {tokens(window)} auto-compact window, where sparkjoy would have "
            "held the compaction off**. "
            + (
                "That compaction never reached sparkjoy."
                if len(at) == 1
                else "None of these compactions reached sparkjoy."
            )
            + " Claude Code passes no compactions to plugins on Team and Enterprise plans and on "
            "some machines with managed settings. Running /autocompact 1M in a session sets the "
            "auto-compact window to the full 1M for that session's model, so main conversations "
            f"on that model compact at {tokens(below)}, the end of the context window, and "
            "sparkjoy asks at turn ends before then. "
            f"Subagents on that model then compact at {tokens(below)} instead of "
            f"{tokens(threshold)}, so each of their requests can read up to {tokens(below)}."
        )
    # Where the latest turn end finds the session compacting at the end of the model's context
    # window, past Claude Code's threshold, as where sparkjoy holds off the compactions an
    # account's smaller window makes, Claude Code's context percentage still counts against the
    # smaller window.
    at = latest and latest["compacts_at"]
    threshold = latest and latest["auto_compact_threshold"]
    if at and threshold and at > threshold:
        window = latest["auto_compact_window"]
        out.append(
            f"**Claude Code's context percentage counts against its {tokens(window)} auto-compact "
            f"window**, though sparkjoy lets a session grow to {tokens(at)}. From {tokens(window)} "
            "on, a status line reads 100%, and /context reads past 100% and suggests /compact. "
            "Running /autocompact 1M in a session makes both count against the full 1M for that "
            f"session's model. Main conversations still compact at {tokens(at)}. Subagents on "
            "that model, which sparkjoy leaves to Claude Code, then compact at "
            f"{tokens(at)} instead of {tokens(threshold)}, so each of their requests can read up "
            f"to {tokens(at)}."
        )
    # A session compacting before SMALL shows a 200k window, or auto-compact set to start
    # earlier, which looks the same in the log.
    cause = (
        f"before {tokens(SMALL)}, at the end of a 200k context window or of a smaller "
        "auto-compact window"
    )
    needs = f"sparkjoy acts only in sessions with a 1M window, from {tokens(fit.default_idle_start())}."
    if small and not S:
        k = sum(map(cramped, found))
        out.append(
            f"**sparkjoy can't act in {'this session' if small == 1 else f'these {small:,} sessions'}.** "
            + (
                f"{'It' if small == 1 else 'They'} compacted {cause}."
                if k == small
                else f"{k:,} of them compacted {cause}, and none of them passed "
                f"{tokens(SMALL)}."
            )
            + f" {needs}"
        )
    elif small:
        out.append(
            f"{small:,} of these {len(found):,} sessions compacted {cause}, so this page "
            f"leaves {'it' if small == 1 else 'them'} out. {needs}"
        )
    if not verdicts and S:
        k = sum(map(reached, S))
        starts = (
            f"{tokens(fit.default_start())} at a turn end, or {tokens(fit.default_idle_start())} before the "
            "session sat idle"
        )
        other = "the other" if small else "these"
        out.append(
            f"No {'other ' if small else ''}session reached where sparkjoy asks by default: {starts}."
            if not k
            else f"sparkjoy logged no verdict in {'the other' if small else 'this'} session, which "
            f"reached where it asks by default: {starts}."
            if n == 1
            else f"sparkjoy logged no verdicts in {other} sessions. {k:,} of {other} {n:,} reached "
            f"where it asks by default: {starts}."
        )
    if fitted and (saving or unpriced or compacted):
        turn, idle = fitted["starts"]
        out.append(
            f"**With {these} figures, compacting can first be worthwhile from {tokens(idle)} in an idle "
            f"session**, and from {tokens(turn)} at a turn end, where they raise its question's "
            "threshold above 0"
            + (". sparkjoy asks from both from the next turn end." if saved else ".")
        )
    elif fitted and saved:
        turn, idle = fitted["starts"]
        out.append(
            f"From the next turn end, sparkjoy asks from {tokens(turn)} at turn ends, where {these} "
            f"figures raise its question's threshold above 0, and from {tokens(idle)} in idle "
            "sessions, where they first make compacting one cost less than keeping it."
        )
    if compacted:
        after = follows(S)
        k = after["none"]
        noun = "compaction" if compacted == 1 else "compactions"
        out.append(
            (
                f"**{k:,} of sparkjoy's {compacted:,} {noun} ended a session**, with no request "
                f"after {'it' if k == 1 else 'them'} by the window's end."
                if k
                else f"**None of sparkjoy's {compacted:,} {noun} ended a session.**"
            )
            + (
                f" Of the {'other ' if k else ''}{compacted - k:,}, the next request came "
                f"{times(after['held'])} before the prompt cache lapsed, and "
                f"{times(after['lapsed'])} after it lapsed."
                if compacted > k
                else ""
            )
        )
    if rows:
        lapsed = [r for r in rows if r[3] is None]
        by = Counter(r[3] for r in rows if r[3])
        first = ", ".join(f"{k} by {who}" for who, k in by.most_common())
        out.append(
            f"**{len(rows):,} returns** after an hour or more idle to sessions left with "
            f"{tokens(fit.default_idle_start())} or more in context; {len(rows) - len(lapsed):,} had been "
            f"compacted in between{f' ({first})' if first else ''}."
            + (
                f" The other {len(lapsed):,} wrote {tokens(sum(r[0].write[r[1]] for r in lapsed))} "
                f"tokens to the cache again, for {usd(sum(r[4] for r in lapsed if r[4]))}."
                if lapsed
                else ""
            )
        )
    return out


def page(
    found,
    S,
    since,
    until,
    verdicts,
    missed,
    sessions,
    opening,
    rows,
    fitted,
    unfit,
    saved,
    biases,
):
    zone = datetime.now().astimezone().strftime("%Z")
    head = (
        f"{days(since, until)}, times in {zone} · {len(found):,} {'session' if len(found) == 1 else 'sessions'}"
        f" · {sum(len(s.size) for s in found):,} requests"
    )
    parts = [f"<h1>{logo()}</h1><p class=sub>{head}</p>"]
    lead, *rest = opening
    parts.append(f'<div class="summary"><p class="lead">{bold(lead)}</p>')
    counts = Counter(v.kind for _, v in verdicts)
    if verdicts:
        idle = sum(1 for _, v in verdicts if v.idle)
        tile = lambda n, label, title="": (
            f'<div class="tile" title="{title}"><b>{n:,}</b><span>{label}</span></div>'
        )
        tiles = "".join(tile(counts[k], k, MEANING[k]) for k in KINDS if counts[k])
        old = sum(v.plugin == "compact-when-done" for _, v in verdicts)
        parts.append(
            f'<div class="tiles">{tile(len(verdicts), "verdicts")}{tiles}</div><p class=note>'
            f"In {len({id(s) for s, _ in verdicts}):,} of {len(found):,} sessions · "
            f"{len(verdicts) - idle - counts['failed']:,} at turn ends, {idle:,} in idle sessions · "
            f'<span title="{MISSED}">{len(missed):,} missed the prompt cache</span></p>'
        )
        if old:
            parts.append(
                f"<p class=note>{old:,} of these verdicts came from the plugin under its old name, compact-when-done, "
                "which logged only the checks that compacted, so its other verdicts, and what those checks "
                "cost, are missing here.</p>"
            )
    parts.extend(f"<p>{bold(p)}</p>" for p in rest)
    mix = work_mix(verdicts)
    sections = (
        ["Sessions", "Verdicts"] * bool(verdicts)
        + ["Cache misses"] * bool(missed)
        + ["Thresholds"] * bool(S)
        + ["Compact bias"] * bool(biases)
        + ["Mix of work"] * bool(mix)
        + ["Fitted figures"] * bool(saved)
        + ["Idle returns"] * bool(rows)
    )
    if sections:
        parts.append(
            "<p class=note>"
            + " · ".join(f'<a href="#{anchor(h)}">{h}</a>' for h in sections)
            + "</p>"
        )
    parts.append("</div>")

    if verdicts:
        parts.append(h2("Sessions"))
        # Only a user who set sparkjoy to classify has these.
        would = (
            f"{mark('would compact')}would compact " if counts["would compact"] else ""
        )
        parts.append(
            '<p class="legend"><span><i style="color: var(--with)"></i>with sparkjoy</span>'
            '<span><i style="color: var(--without)"></i>without its compactions, at the full window; '
            "yours still run</span>"
            f"<span>{mark('compacted')}compacted {would}{mark('kept')}kept {mark('failed')}other verdict</span>"
            f"<span>context per request, 0 to 1M, dashed at {tokens(fit.default_start())}</span></p>"
        )
        acted = sorted(
            (sr for sr in sessions if sr[0].verdicts),
            key=lambda sr: -(sr[1][2][0].usd - sr[1][1].usd) if sr[1][1].usd else 0,
        )
        parts.append(
            more(len(acted), "sessions, by what sparkjoy saved")
            + table(
                ["Session", "Context", "Verdicts", "With", "Without", "Saved"],
                [
                    (
                        name(s),
                        sparkline(s, r[1].trace, r[2][0].trace),
                        ", ".join(
                            f"{n} {k}"
                            for k in KINDS
                            if (n := sum(v.kind == k for v in s.verdicts))
                        ),
                        *(
                            (
                                usd(r[1].usd),
                                usd(r[2][0].usd),
                                f"{usd(r[2][0].usd - r[1].usd)} ({signed((r[2][0].usd - r[1].usd) / r[2][0].usd)})",
                            )
                            if r[1].usd is not None
                            else ("", "", "")
                        ),
                    )
                    for s, r in acted
                ],
                numeric=(3, 4, 5),
                wrap=(0,),
            )
        )

        parts.append(h2("Verdicts"))
        parts.append(
            more(len(verdicts), "verdicts, newest first")
            + table(
                ["When", "Session", "Context", "Verdict", "At", "Reason"],
                [
                    (
                        when(v.t),
                        name(s, 40),
                        "" if v.tokens is None else tokens(v.tokens),
                        mark(v.kind) + v.kind,
                        at(v),
                        esc(v.reason),
                    )
                    for s, v in verdicts
                ],
                numeric=(2,),
                wrap=(5,),
            )
        )

    if missed:
        parts.append(h2("Cache misses"))
        parts.append(
            "<p>Each question of sparkjoy's that read less than nine tenths of the context from the "
            "prompt cache. A question that finds the context gone usually still reads the system "
            "prompt and tools from it, about 30k. After a turn that had just written to the cache, a miss is a bug, and "
            "sparkjoy's next line in that session suggests <code>/sparkjoy bug</code>. An idle "
            "session's cache can be gone already: signing in to another account drops it in every "
            "session that follows the sign-in. So beside each miss are the other sessions that sent "
            "a request between its session's last request and the question, and how many of those "
            "wrote their whole context to the cache again before its lifetime was up. Where any did, "
            "the miss likely had a cause outside its session, such as a sign-in. Where none did, the "
            "count can't rule one out, since a session that sent its requests before the sign-in "
            "shows no loss. If idle misses keep coming that you can't account for, run "
            "<code>/sparkjoy bug</code> in the session of one of them.</p>"
        )
        parts.append(
            more(len(missed), "misses, newest first")
            + table(
                [
                    "When",
                    "Session",
                    "At",
                    "Read",
                    "Other sessions active",
                    "Of those, lost their cache",
                ],
                [
                    (
                        when(v.t),
                        name(s, 40),
                        moment(v),
                        f"{tokens(v.missed[0])} of {tokens(v.missed[1])}",
                        "" if active is None else f"{active:,}",
                        "" if lost is None else f"{lost:,}",
                    )
                    for s, v, active, lost in missed
                ],
                numeric=(4, 5),
            )
        )

    if S:
        parts.append(h2("Thresholds"))
        if fitted:
            f = fitted
            turn, idle = f["starts"]
            parts.append(
                '<div class="narrow">'
                + table(
                    [
                        "",
                        "Never compacting",
                        "sparkjoy's own figures",
                        "Fitted to these sessions",
                    ],
                    [
                        (
                            "At turn ends",
                            "—",
                            tokens(fit.default_start()),
                            tokens(turn),
                        ),
                        (
                            "In idle sessions",
                            "—",
                            tokens(fit.default_idle_start()),
                            tokens(idle),
                        ),
                        (
                            "Cost",
                            *(usd(f["cost"][k]) for k in ("never", "author", "fitted")),
                        ),
                        (
                            "Cost per unit of work",
                            "—",
                            change(f["saved_author"]),
                            change(f["saved"]),
                        ),
                    ],
                    numeric=(1, 2, 3),
                )
                + "</div>"
            )
            parts.append(
                f"<p>Each column replays these sessions at {model_name(f['model'])} list prices, compacting "
                f"at every turn end and in every idle session from where sparkjoy asks, as if each question "
                f"said to. It asks from where compacting can first be worthwhile, which the table shows "
                f"for its default figures and for these sessions': at a turn end where the threshold its "
                f"question states rises above 0, and in an idle session where compacting it first costs "
                f"less than the cache write keeping it risks. Never compacting keeps only Claude "
                f"Code's compaction when the window fills, and your /compact. The last row compares each with never compacting by cost per unit "
                f"of work, which also counts how much less a request gets done with a smaller context: it takes a request at "
                f"250k to get half as much done as one at 1M, the cost model's base case, "
                f"β = {fit.BASE:g}.</p>"
                f"<p class=note>Fitted to {len(S):,} sessions and the {f['compactions']:,} compactions in "
                f"them, with a {'5-minute' if f['ttl'] == 300 else '1-hour'} cache. The "
                f'<a href="{DOC}">cost model</a> explains these figures.</p>'
            )
        else:
            parts.append(f"<p>{unfit}</p>")
    parts.append(mix)

    if biases:
        n = biases["verdicts"]
        parts.append(h2("Compact bias"))
        parts.append(
            "<p>The compact bias sets how readily Claude compacts at a turn end. A higher bias "
            "compacts at more turn ends and starts asking at a smaller context, a lower one does "
            "the opposite, and 0 is the default. Set it under sparkjoy in <code>/config</code>. "
            f"The table replays at each bias the {n:,} turn {'end' if n == 1 else 'ends'} in this "
            "window where Claude estimated the share of the context the work ahead needs, and "
            "the conversation waited for its verdict.</p>"
        )
        mine = lambda bias, cell: f"<b>{cell}</b>" if bias == biases["bias"] else cell
        parts.append(
            '<div class="narrow">'
            + table(
                ["Compact bias", "Starts asking at", "Would have compacted"],
                [
                    (
                        mine(
                            bias,
                            f"{bias:g}"
                            + (" (last used)" if bias == biases["bias"] else ""),
                        ),
                        mine(bias, tokens(start)),
                        mine(bias, f"{compacted:,} of {n:,}"),
                    )
                    for bias, start, compacted in biases["rows"]
                ],
                numeric=(1, 2),
            )
            + "</div>"
        )
        parts.append(
            "<p class=note>A bias of 2 counts each compaction at half its cost, 4 at a quarter and "
            "-2 at twice, so every two steps halve or double it. That moves the share below which "
            "the question tells Claude to compact. "
            "The replay compacts where Claude's estimate is below that share and Claude judged no "
            "mistake likely, as the question tells it to. At the shares the questions stated, this "
            f"rule matches what Claude decided at {biases['matched']:,} of the {n:,} turn ends. The "
            "replay holds each estimate and judgment of a mistake as Claude gave them, at any bias. "
            "A bias that starts asking earlier would also ask at turn ends where Claude gave no "
            "estimate to replay. Where sparkjoy starts asking takes the figures of the latest "
            "question.</p>"
        )

    if saved:
        parts.append(h2("Fitted figures"))
        parts.append(
            "<p>From the next turn end or idle session, sparkjoy asks in idle sessions from where these "
            "figures put it, and its question uses these figures, fitted to these sessions, in place of "
            "its defaults, which also set where it starts asking at a turn end.</p>"
        )
        parts.append(
            '<div class="narrow">'
            + table(
                ["Figure", "These sessions"],
                [
                    (label.capitalize(), show(saved[key]))
                    for key, label, show in FIGURES
                    if key in saved
                ],
                numeric=(1,),
            )
            + "</div>"
        )
        missing = [label for key, label, _ in FIGURES if key not in saved]
        if missing:
            parts.append(
                f"<p class=note>The window measured no {' or '.join(missing)}, so the question "
                "uses its default.</p>"
            )

    if rows:
        parts.append(h2("Idle returns"))
        parts.append(
            f"<p>Each time a session left with {tokens(fit.default_idle_start())} or more in context took a new message "
            "after an hour or more, past the prompt cache's lifetime. Without a compaction in between, the "
            "message's first request writes the whole context to the cache again.</p>"
        )
        parts.append(
            more(len(rows), "returns, newest first")
            + table(
                [
                    "When",
                    "Session",
                    "Idle",
                    "Left at",
                    "Compacted first",
                    "Wrote",
                    "Cost",
                ],
                [
                    (
                        when(s.t[j]),
                        name(s),
                        duration(s.gap[j]),
                        tokens(context),
                        who or "no",
                        tokens(s.write[j]),
                        "" if dollars is None else usd(dollars),
                    )
                    for s, j, context, who, dollars in rows
                ],
                numeric=(2, 3, 5, 6),
            )
        )
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>sparkjoy report</title>{icon()}<style>{CSS}</style></head><body><main>{''.join(parts)}</main></body></html>"
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    fit.window_args(ap)
    ap.add_argument(
        "--no-open", action="store_true", help="write the page without opening it"
    )
    # The file hooks/register.ts reads (FIGURES there), in sparkjoy's data folder.
    ap.add_argument(
        "--figures",
        type=Path,
        nargs="?",
        const=fit.DATA / "figures.json",
        help="also save the figures sparkjoy's question uses, fitted to these sessions, to this "
        "JSON file; with no file named, to the one the plugin reads",
    )
    a = ap.parse_args()
    found, since, until = fit.read(a)
    # The page leaves out the sessions sparkjoy can't act in, for which the replay doesn't hold:
    # those that compacted as in a 200k window, and all of them where the others show no
    # sign of a larger one, as a verdict or a context past SMALL would.
    S = [s for s in found if not cramped(s)]
    if len(S) < len(found) and not any(s.verdicts or s.size.max() >= SMALL for s in S):
        S = []
    verdicts = sorted(((s, v) for s in S for v in s.verdicts), key=lambda sv: -sv[1].t)
    p = fitted = saved = None
    unfit = (
        "Where to ask idle sessions from can be fitted once these sessions include a compaction, "
        "which shows how large the context is after one."
    )
    kept = "the window holds no compactions to fit them to"  # why the question keeps the figures it has
    if any(((s.kind == fit.USER) | (s.kind == fit.POLICY)).any() for s in S):
        ttl = fit.usual(s.ttl for s in S)
        model = usual_model(S)
        c = fit.prices(model, ttl)
        with (
            warnings.catch_warnings()
        ):  # a short window leaves some parameters without data
            warnings.simplefilter("ignore", RuntimeWarning)
            p = fit.measure(S, ttl, c)
        if np.isfinite([p.K, p.P, p.N, p.g, p.out, p.h]).all():
            fitted = thresholds(S, p, model, ttl)
        unfit = "The window holds too few requests to fit the cost model."
        if a.figures:
            values = figures(p, c)
            try:
                a.figures.parent.mkdir(parents=True, exist_ok=True)
                a.figures.write_text(json.dumps(values))
                saved = values
            except (
                OSError
            ) as e:  # such as a sandbox that keeps writes to the working directory
                kept = f"saving them failed: {e}"
    # The replay prices each compaction from K, P and N. Each session: its questions' cost, its fit.Run
    # as it ran, and its Runs without sparkjoy's compactions at the full window and the 400K default.
    replays = p is not None and np.isfinite([p.K, p.P, p.N]).all()
    unreplayed = lambda s: fit.Run(None, s.size, np.zeros(len(s.size)))
    sessions = (
        [(s, fit.as_run(s, p)) for s in S]
        if replays
        else [(s, (None, unreplayed(s), [unreplayed(s)] * 2)) for s in S]
    )
    compacted = [s for s in S if (s.made == "sparkjoy").any()]
    priced = [
        (s, checks, ran, full, default)
        for s, (checks, ran, (full, default)) in sessions
        if ran.usd is not None
    ]
    # As they ran, at the full window and at the default, and the checks, summed over the sessions
    # with a price.
    saving = (
        tuple(
            map(
                sum,
                zip(
                    *((r.usd, f.usd, d.usd, c) for _, c, r, f, d in priced), strict=True
                ),
            )
        )
        if replays and any(s.model in fit.PRICES for s in compacted)
        else None
    )
    # In every session, priced or not: the requests that carried more than the 400K default
    # compacts from where the request before did too, so that the default would have compacted the
    # context first; the largest context; and the compactions the default would have made in the
    # middle of a turn, none where there is no replay.
    over = [s.size > fit.DEFAULT for s in S]
    past = (
        sum(int((o[1:] & o[:-1]).sum()) for o in over),
        max((int(s.size.max()) for s in S), default=0),
        sum(
            int(fit.mid_turn(s, default.compacted > 0).sum())
            for s, (_, _, (_, default)) in sessions
        ),
    )
    unpriced = Counter(
        model_name(s.model) for s in compacted if s.model not in fit.PRICES
    )
    rows = returns(S)
    missed = misses(found, verdicts)
    opening = summary(
        found, S, verdicts, saving, past, unpriced, rows, fitted, saved, a.projects
    )

    # A file of its own, readable by this user alone: the page quotes prompts and reasons.
    fd, path = tempfile.mkstemp(prefix="sparkjoy-report-", suffix=".html")
    with open(fd, "w") as out:
        out.write(
            page(
                found,
                S,
                since,
                until,
                verdicts,
                missed,
                sessions,
                opening,
                rows,
                fitted,
                unfit,
                saved,
                recount(verdicts),
            )
        )
    # The page's opening as plain text, with the count of each kind of verdict after the first
    # paragraph, as the page puts its tiles there.
    lead, *rest = (paragraph.replace("**", "") for paragraph in opening)
    print(lead)
    if verdicts:
        counts = Counter(v.kind for _, v in verdicts)
        print(
            f"{len(verdicts)} {'verdict' if len(verdicts) == 1 else 'verdicts'} in "
            f"{len({id(s) for s, _ in verdicts})} of {len(found)} sessions: "
            + ", ".join(f"{counts[k]} {k}" for k in KINDS)
            + f"; {len(missed)} missed the prompt cache"
            + (
                f", {sum(1 for *_, lost in missed if lost)} while another session lost its cache too"
                if missed
                else ""
            )
        )
    for paragraph in rest:
        print(paragraph)
    if saved:
        print(
            "Fitted figures: "
            + "; ".join(
                f"{label} {show(saved[key])}"
                for key, label, show in FIGURES
                if key in saved
            )
        )
    elif a.figures:
        print(f"sparkjoy keeps the figures it has: {kept}")
    print(path)
    if not a.no_open:  # with no desktop to open it on, the path above is the way to it
        webbrowser.open(Path(path).as_uri())


if __name__ == "__main__":
    main()
