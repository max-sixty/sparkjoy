"""Draws the README's replay charts, in a light and a dark theme, and returns the figures the README
quotes from them, which docs.py writes to docs/figures.json's `replay` section.

The replay is docs.py's `windows`: it prices each session as it ran three times from its logged
requests, at fit.MODEL's list prices: "with" sparkjoy's compactions and the others where they
happened and sparkjoy's questions, and without sparkjoy's compactions, compacting at the end of the
full window, near fit.AUTO, and at Claude Code's 400k default, after any request from fit.DEFAULT.
Without them, in a session someone had open, Claude Code also compacts an idle context from
fit.CC_IDLE. The charts:

  session.svg          the first third of one session's context per request with sparkjoy, against
                       the 400k default above and the full window below, with each compaction marked
  work.svg             the work the sessions get done against what they cost, each a share of the full
                       window's, at the 400k default and with sparkjoy, from the 14-day actual-run
                       report (docs.py's `recent_report`)
  replay-summary.svg   three-panel horizontal comparison of sparkjoy, 400k default, and Full 1M on
                       modeled efficiency (work done per dollar), 2-week cost, and mid-turn
                       compactions, from `recent_report["as_ran"]`
"""

import html

import charts
import fit
import numpy as np
import report

PLUGIN = "sparkjoy"
# The two windows without sparkjoy, as docs.py's `windows` and charts.THEMES' colours name them, and
# how the charts name them, in the session chart's order: the 400k default on top, as what Claude
# Code does unless told otherwise.
BASELINES = (
    ("default", "400k default"),
    ("full_window", "Full 1M window"),
)
# The session chart shows the session's first third, at a scale where the three lines part clearly.
SHOWN = 1 / 3


def session_chart(traces, checks, made, t, path, theme="light"):
    """The first requests of a session: its context per request with sparkjoy, keyed
    "with", against each of BASELINES, a panel each, with a dot at each check sparkjoy ran, as
    (request, whether it compacted), and a hollow dot at each request after which the session
    compacted without sparkjoy, `made` by baseline. Only sparkjoy is shaded so the two traces stay
    distinct without overlapping fills."""
    W, H = charts.WIDTH, 614
    svg = charts.Svg(W, H, t)
    ys = traces["with"]
    n = len(ys)
    xs = np.arange(n, dtype=float)
    soft = {
        base: charts.tint(t[base], t["page"], 0.78 if theme == "light" else 0.80)
        for base, _ in BASELINES
    }
    spark_wash = charts.tint(t["with"], t["page"], 0.065 if theme == "light" else 0.11)

    panel_bounds = ((42, 246), (294, 498))
    xticks = list(range(0, n, 200))

    for idx, ((y0, y1), (base, name)) in enumerate(
        zip(panel_bounds, BASELINES, strict=True)
    ):
        frame = charts.Frame(svg, 54, W - 14, y0, y1, (0, n - 1), (0, 1_020_000))
        bline = traces[base]
        base_col = soft[base]
        title_col = charts.tint(t[base], t["ink"], 0.78 if theme == "light" else 0.85)

        svg.text(10, y0 - 14, "Context (tokens)", cls="axis-label")
        svg.text(
            frame.x1,
            y0 - 14,
            f"{PLUGIN} vs. {name[0].lower()}{name[1:]} (replayed)",
            cls="sub",
            anchor="end",
            color=title_col,
        )
        frame.y_grid([0, 250_000, 500_000, 750_000, 1_000_000], fmt=charts.tokens)

        frame.area(xs, 0, ys, fill=spark_wash)
        frame.line(xs, bline, stroke=base_col, lw=1.45)
        for i in made[base]:
            frame.dot(i, bline[i], fill=t["page"], stroke=base_col, r=3.5, sw=1.5)

        frame.line(xs, ys, stroke=t["with"], lw=2.1)
        for i, compacted in checks:
            if compacted:
                frame.dot(i, ys[i], fill=t["with"], r=4.2, sw=1.6)
            else:
                frame.dot(i, ys[i], fill=t["with"], r=2.5, sw=0.9)

        frame.baseline()
        if idx == 1:
            frame.x_ticks(xticks, lambda v: f"{v:g}")
            frame.x_label("Requests")

    # The lines in the first column, the marks on them in the second.
    keys = (
        (
            charts.swatch("line", t["with"], lw=2.2),
            f"with {PLUGIN} (same in both panels)",
            charts.swatch("dot", t["with"], r=4.2),
            f"{PLUGIN} compacted",
        ),
        (
            charts.swatch("line", soft["default"], lw=1.6),
            "400k default, replayed",
            charts.swatch("dot", t["with"], r=2.5),
            "checked, kept going",
        ),
        (
            charts.swatch("line", soft["full_window"], lw=1.6),
            "Full 1M window, replayed",
            charts.swatch("ring", t["muted"], lw=1.5, r=3.5, page=t["page"]),
            "replayed compaction",
        ),
    )
    for row, (line_key, line_text, mark_key, mark_text) in enumerate(keys):
        y = 558 + row * (charts.LEAD + 4)
        for x, key, text in ((54, line_key, line_text), (316, mark_key, mark_text)):
            key(svg, x, y - charts.MID)
            svg.text(x + 20, y, text, cls="lbl-muted")

    svg.save(path)


WORK_SCATTER_CSS = """
.square text { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Helvetica Neue", Arial, sans-serif; font-variant-numeric: tabular-nums; }
.square .title { fill: var(--ink); font-size: 13.5px; font-weight: 600; letter-spacing: -0.012em; }
.square .axis { fill: var(--muted); font-size: 11.5px; } .square .tick { fill: var(--muted); font-size: 11px; }
.square .grid { stroke: var(--rule); stroke-width: 0.8; }
.square .axis-line, .square .ref { stroke: var(--axis); stroke-width: 1; stroke-opacity: 1; }
.square .wash { fill: var(--good); fill-opacity: var(--wash); }
.square .cue { stroke: var(--good); stroke-width: 1.35; stroke-linecap: round; stroke-linejoin: round; }
.square .cue-text { fill: var(--good); font-size: 9.5px; font-weight: 600; letter-spacing: 0.08em; }
.square .pt { stroke: var(--page); stroke-width: 1.8; }
.square .pt.ran { fill: var(--ran); } .square .pt.default { fill: var(--default); } .square .pt.full { fill: var(--full); }
.square .pt-name { fill: var(--ink); font-size: 11.5px; font-weight: 500; }
.square .pt-name.ran { font-size: 12.5px; font-weight: 600; } .square .pt-sub { fill: var(--muted); font-size: 11px; }
""".strip()


def work_scatter(points, palette):
    """The standalone SVG of `work_chart`: work done against cost, each a share of the full window's
    from 50% to 100%, with the diagonal along which efficiency is the same and an arrow toward more
    work for less cost. `points` is `[(arm, cost_pct, work_pct, lines, place)]`, `lines` one or two
    label strings and `place` "above" or "left"; `palette` gives the CSS custom properties."""
    side, left, top, right, bottom = 376, 56, 44, 28, 50
    lo, hi, step = 50, 100, 10
    W, H = left + side + right, top + side + bottom
    x = lambda v: left + (v - lo) / (hi - lo) * side
    y = lambda v: top + (hi - v) / (hi - lo) * side

    tokens = ";".join(f"--{k}:{v}" for k, v in palette.items())
    parts = [
        f"<style>.square{{{tokens}}}{WORK_SCATTER_CSS}</style>"
        '<text class="title" x="10" y="22">Work done (% of full window)</text>'
        f'<polygon class="wash" points="{left},{top} {left + side},{top} {left},{top + side}"/>'
    ]
    for v in range(lo, hi + 1, step):
        if v > lo:
            parts.append(
                f'<line class="grid" x1="{left}" x2="{left + side}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
                f'<line class="grid" x1="{x(v):.1f}" x2="{x(v):.1f}" y1="{top}" y2="{top + side}"/>'
            )
        parts.append(
            f'<text class="tick" x="{left - 8}" y="{y(v) + 3.8:.1f}" text-anchor="end">{v}%</text>'
            f'<text class="tick" x="{x(v):.1f}" y="{top + side + 18}" text-anchor="middle">{v}%</text>'
        )

    # Equal-efficiency diagonal labelled in the open lower-right triangle below it.
    at = lo + 0.69 * (hi - lo)
    dx, dy = x(at) + 10, y(at) + 10
    parts.append(
        f'<line class="ref" x1="{left}" y1="{top + side}" x2="{left + side}" y2="{top}" stroke-dasharray="4 3"/>'
        f'<text class="tick" x="{dx:.1f}" y="{dy:.1f}" text-anchor="middle" '
        f'transform="rotate(-45 {dx:.1f} {dy:.1f})">equal efficiency</text>'
    )

    # Open-chevron arrow toward more work for less cost.
    tx, ty = x(lo + 0.075 * (hi - lo)), y(lo + 0.935 * (hi - lo))
    hx, hy = tx - 15, ty - 15
    parts.append(
        f'<line class="cue" x1="{tx:.1f}" y1="{ty:.1f}" x2="{hx:.1f}" y2="{hy:.1f}"/>'
        f'<polyline class="cue" fill="none" '
        f'points="{hx + 7.1:.1f},{hy + 2.1:.1f} {hx:.1f},{hy:.1f} {hx + 2.1:.1f},{hy + 7.1:.1f}"/>'
        f'<text class="cue-text" x="{tx + 8:.1f}" y="{ty - 3:.1f}">MORE EFFICIENT</text>'
    )

    for arm, cost_pct, work_pct, lines, place in points:
        px, py = x(cost_pct), y(work_pct)
        r = 6 if arm == "ran" else 5
        parts.append(f'<circle class="pt {arm}" cx="{px:.1f}" cy="{py:.1f}" r="{r}"/>')
        if place == "above":
            lx, ly, anchor = max(px, left + 52), py - 24, "middle"
        else:
            lx, ly, anchor = px - (r + 7), py + 4, "end"
        for i, line in enumerate(lines):
            cls = f"pt-name {arm}" if i == 0 else "pt-sub"
            parts.append(
                f'<text class="{cls}" x="{lx:.1f}" y="{ly + 14 * i:.1f}" text-anchor="{anchor}">'
                f"{report.esc(line)}</text>"
            )

    parts.append(
        f'<line class="axis-line" x1="{left}" x2="{left + side}" y1="{top + side}" y2="{top + side}"/>'
        f'<text class="axis" x="{left + side / 2:.1f}" y="{H - 8}" text-anchor="middle">'
        "Cost (% of full window)</text>"
    )
    return (
        f'<svg class="square" xmlns="http://www.w3.org/2000/svg" width="{round(W * charts.SCALE)}" '
        f'height="{round(H * charts.SCALE)}" viewBox="0 0 {W} {H}" role="img" '
        'aria-label="Work done against cost with sparkjoy, at the 400k default and at the full window">'
        f"{''.join(parts)}</svg>"
    )


def work_chart(against, t, path, theme):
    """The work the sessions get done against what they cost as they ran, each a share of the full
    window's, on square equal-aspect axes (`work_scatter`)."""
    per_dollar = {key: v["work"] / v["cost"] for key, v in against.items()}
    gain = per_dollar["sparkjoy"] / per_dollar["default"] - 1
    signed = ("+" if gain > 0 else "") + charts.percent(gain)
    points = [
        (
            "full",
            100 * against["full_window"]["cost"],
            100 * against["full_window"]["work"],
            ("Full 1M window",),
            "left",
        ),
        (
            "default",
            100 * against["default"]["cost"],
            100 * against["default"]["work"],
            ("400k default",),
            "left",
        ),
        (
            "ran",
            100 * against["sparkjoy"]["cost"],
            100 * against["sparkjoy"]["work"],
            (PLUGIN, f"{signed} efficiency vs. 400k"),
            "above",
        ),
    ]
    palette = {
        **{k: t[k] for k in ("page", "ink", "muted", "axis", "default")},
        "rule": t["grid"],
        "ran": t["with"],
        "full": t["full_window"],
        "good": charts.cost_ink(t, theme),
        "wash": "0.035" if theme == "light" else "0.055",
    }
    svg = work_scatter(points, palette)
    path.write_text(svg + "\n", encoding="utf-8")


def _dollar_tick(v):
    if not v:
        return "$0"
    if abs(v) >= 1e6:
        return f"${v / 1e6:g}M"
    return f"${v / 1e3:g}k" if abs(v) >= 1e3 else f"${v:g}"


def summary_chart(as_ran, t, path):
    """Three stacked panels comparing sparkjoy, the 400k default and the full 1M window across the
    14-day replay (`recent_report["as_ran"]`): efficiency, 2-week cost and mid-turn compactions, a
    bar for each."""
    arms = as_ran["arms"]
    keys = ("sparkjoy", *(k for k, _ in BASELINES))
    policies = [PLUGIN, *(name for _, name in BASELINES)]
    colors = [t["with"], *(t[k] for k, _ in BASELINES)]

    wpd = [arms[k]["work_per_dollar"] * 100 for k in keys]
    gain = as_ran["sparkjoy_vs"]["default"]["work_per_dollar"]
    usds = [arms[k]["usd"] for k in keys]
    usd_top = max(usds) or 1
    usd_ticks = report.ticks(usd_top, n=2)
    pcts = [round(arms[k]["cost"] * 100) for k in keys]
    mids = [arms[k]["mid_turn_compactions"] for k in keys]
    mid_top = max(mids) or 1
    mid_ticks = report.ticks(mid_top, n=2, integer=True)
    # Each panel: title, note, values, the right end of its scale, ticks and how to write them,
    # each bar's label, and a bar's least width.
    panels = (
        (
            "Efficiency",
            "work done per dollar",
            wpd,
            max(wpd) * 1.8,
            (0, 100),
            lambda v: f"{v}%",
            [
                (f"{v:.0f}%", f"({gain:+.0%} vs. 400k)" if i == 0 else None)
                for i, v in enumerate(wpd)
            ],
            2.0,
        ),
        (
            "2-week cost",
            f"sparkjoy includes ${as_ran['checks_usd']:,.0f} ({as_ran['checks_share']:.1%}) for checks",
            usds,
            max(usd_top * 1.6, usd_ticks[-1] * 1.15),
            usd_ticks,
            _dollar_tick,
            [(f"${u:,.0f}", f"({pct}%)") for u, pct in zip(usds, pcts, strict=True)],
            2.0,
        ),
        (
            "Mid-turn compactions",
            "fewer is better",
            mids,
            max(mid_top * 1.38, mid_ticks[-1] * 1.1),
            mid_ticks,
            lambda v: f"{v:,.0f}",
            [(f"{v:,}", None) for v in mids],
            2.5,
        ),
    )

    W, H = charts.WIDTH, 472
    svg = charts.Svg(W, H, t)
    x0, x1, bar_h = 124, W - 14, 18
    for p, (title, note, values, top, ticks, fmt, labels, least) in enumerate(panels):
        y = 22 + p * 160
        svg.text(
            10,
            y,
            f'{html.escape(title)}<tspan class="note" dx="8">{html.escape(note)}</tspan>',
            cls="title",
            raw=True,
        )
        y_top, y_bot = y + 12, y + 102
        scale = lambda v: x0 + v / top * (x1 - x0)  # noqa: B023
        for tv in ticks:
            xx = scale(tv)
            if tv == 0:
                attrs = 'class="axis"'
            elif p == 0:
                attrs = (
                    f'stroke="{t["muted"]}" stroke-width="0.9" stroke-dasharray="3 3" '
                    'opacity="0.65"'
                )
            else:
                attrs = 'class="grid"'
            svg.add(
                f'<line {attrs} x1="{xx:.1f}" x2="{xx:.1f}" y1="{y_top}" y2="{y_bot}"/>'
            )
            svg.text(xx, y_bot + 18, fmt(tv), cls="tick", anchor="middle")
        for i, (v, name, col, label) in enumerate(
            zip(values, policies, colors, labels, strict=True)
        ):
            ry = y_top + 18 + i * 28
            ink = t["ink"] if i == 0 else t["muted"]
            weight = "600" if i == 0 else "400"
            svg.text(
                x0 - 12,
                ry + charts.MID,
                name,
                cls="lbl",
                anchor="end",
                color=ink,
                weight=weight,
            )
            bw = max(scale(v) - x0, least if v > 0 else 0.0)
            svg.add(charts.rounded_hbar(x0, ry, bw, bar_h, col))
            svg.lines(x0 + bw + 7, ry + charts.MID, [label], color=ink, weight=weight)

    svg.save(path)


def draw(out, S, runs, session, recent):
    """Draw the charts into `out` and return their figures, from the sessions S and `runs`, docs.py's
    `windows` for the sessions as they ran: for each of its arms, each session's fit.Run. `session`
    is a prefix of the id of the session the session chart shows, and `recent` the 14-day actual-run
    report from docs.py's `recent_report`."""
    during = {
        arm: [fit.mid_turn(s, r.compacted > 0) for s, r in zip(S, v, strict=True)]
        for arm, v in runs.items()
    }
    i, one = next((i, s) for i, s in enumerate(S) if s.path.name.startswith(session))
    traces = {"with": runs["sparkjoy"][i].trace} | {
        base: runs[base][i].trace for base, _ in BASELINES
    }
    # The requests after which the session compacted without sparkjoy, and those in the middle of
    # a turn.
    made = {
        base: np.flatnonzero(runs[base][i].compacted > 0) - 1 for base, _ in BASELINES
    }
    cuts = {base: np.flatnonzero(during[base][i]) - 1 for base, _ in BASELINES}
    asked = [v for v in one.verdicts if v.kind in ("compacted", "kept")]
    checks = [
        (int(np.searchsorted(one.t, v.t)) - 1, v.kind == "compacted") for v in asked
    ]
    # What the session chart shows: the requests in the session's first SHOWN, and the marks among them.
    shown = round(len(one.t) * SHOWN)
    seen = [(j, c) for j, c in checks if j < shown]
    seen_made = {base: v[v < shown] for base, v in made.items()}
    out.mkdir(parents=True, exist_ok=True)
    for theme, t in charts.THEMES.items():
        session_chart(
            {k: v[:shown] for k, v in traces.items()},
            seen,
            seen_made,
            t,
            out / f"session-{theme}.svg",
            theme,
        )
        work_chart(
            recent["as_ran"]["arms"],
            t,
            out / f"work-{theme}.svg",
            theme,
        )
        summary_chart(
            recent["as_ran"],
            t,
            out / f"replay-summary-{theme}.svg",
        )

    logged = 0.0
    for s in S:
        c = fit.prices(fit.MODEL, s.ttl)
        logged += (
            float(
                s.read.sum()
                + c.write * s.write.sum()
                + c.input * s.inp.sum()
                + c.output * s.out.sum()
            )
            * c.read
        )
    every = [v for s in S for v in s.verdicts if v.kind in ("compacted", "kept")]
    return {
        # The requests' logged tokens at fit.MODEL's prices; docs.py's `windows` holds what the replay
        # prices.
        "logged_usd": logged,
        "verdicts": {
            "asked": len(every),
            "compacted": sum(v.kind == "compacted" for v in every),
        },
        "session": {
            "requests": len(one.t),
            "days": (one.t[-1] - one.t[0]) / 86_400,
            "usd": {arm: v[i].usd for arm, v in runs.items()},
            "asked_at_turn_ends": sum(v.idle is None for v in asked),
            "asked_idle": sum(v.idle is not None for v in asked),
            "kept_going": sum(not c for _, c in checks),
            "compacted_at": [traces["with"][i] for i, c in checks if c],
            "asked": [
                {"kind": v.kind, "tokens": v.tokens, "idle": v.idle is not None}
                for v in asked
            ],
            # The compactions without sparkjoy in each replay: their peak, how many, and how many
            # fell in the middle of a turn; and with sparkjoy, those in the middle of a turn.
            "claude_code": {
                base: {
                    "peak": traces[base].max(),
                    "compactions": len(made[base]),
                    "mid_turn": len(cuts[base]),
                }
                for base, _ in BASELINES
            },
            "mid_turn_with": int(during["sparkjoy"][i].sum()),
            # The same, within the requests the session chart shows.
            "shown": {
                "requests": shown,
                "kept_going": sum(not c for _, c in seen),
                "compacted_at": [traces["with"][j] for j, c in seen if c],
                "claude_code": {
                    base: {
                        "peak": traces[base][:shown].max(),
                        "compactions": len(seen_made[base]),
                    }
                    for base, _ in BASELINES
                },
            },
        },
    }
