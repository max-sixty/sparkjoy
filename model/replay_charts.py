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
    W, H = charts.WIDTH, 556
    svg = charts.Svg(W, H, t)
    ys = traces["with"]
    n = len(ys)
    xs = np.arange(n, dtype=float)
    soft = {
        base: charts.tint(t[base], t["page"], 0.78 if theme == "light" else 0.80)
        for base, _ in BASELINES
    }
    spark_wash = charts.tint(t["with"], t["page"], 0.065 if theme == "light" else 0.11)

    panel_bounds = ((38, 232), (278, 472))
    xticks = list(range(0, n, 200))

    for idx, ((y0, y1), (base, name)) in enumerate(
        zip(panel_bounds, BASELINES, strict=True)
    ):
        frame = charts.Frame(svg, 54, 742, y0, y1, (0, n - 1), (0, 1_020_000))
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
                frame.dot(i, ys[i], fill=t["with"], r=2.1, sw=0.9)

        frame.baseline()
        if idx == 1:
            frame.x_ticks(xticks, lambda v: f"{v:g}")
            frame.x_label("Requests", dy=34)

    # Wide column gaps so wider fallback fonts stay separated.
    cols_x = (64, 346, 546)
    row1, row2 = 530, 546

    svg.add(
        f'<line x1="{cols_x[0]}" x2="{cols_x[0] + 16}" y1="{row1 - 3.5}" y2="{row1 - 3.5}" '
        f'stroke="{t["with"]}" stroke-width="2.2" stroke-linecap="round"/>'
    )
    svg.text(
        cols_x[0] + 23, row1, f"with {PLUGIN} (same in both panels)", cls="lbl-muted"
    )
    svg.add(
        f'<circle cx="{cols_x[1] + 5}" cy="{row1 - 3.5}" r="4.2" fill="{t["with"]}" stroke="{t["page"]}" stroke-width="1.2"/>'
    )
    svg.text(cols_x[1] + 16, row1, f"{PLUGIN} compacted", cls="lbl-muted")
    svg.add(
        f'<circle cx="{cols_x[2] + 5}" cy="{row1 - 3.5}" r="2.3" fill="{t["with"]}"/>'
    )
    svg.text(cols_x[2] + 16, row1, "checked, kept going", cls="lbl-muted")

    svg.add(
        f'<line x1="{cols_x[0]}" x2="{cols_x[0] + 16}" y1="{row2 - 3.5}" y2="{row2 - 3.5}" '
        f'stroke="{soft["default"]}" stroke-width="1.6" stroke-linecap="round"/>'
    )
    svg.text(cols_x[0] + 23, row2, "400k default, replayed", cls="lbl-muted")
    svg.add(
        f'<line x1="{cols_x[1]}" x2="{cols_x[1] + 16}" y1="{row2 - 3.5}" y2="{row2 - 3.5}" '
        f'stroke="{soft["full_window"]}" stroke-width="1.6" stroke-linecap="round"/>'
    )
    svg.text(cols_x[1] + 23, row2, "Full 1M window, replayed", cls="lbl-muted")
    svg.add(
        f'<circle cx="{cols_x[2] + 5}" cy="{row2 - 3.5}" r="3.5" fill="{t["page"]}" stroke="{t["muted"]}" stroke-width="1.5"/>'
    )
    svg.text(cols_x[2] + 16, row2, "replayed compaction", cls="lbl-muted")

    svg.save(path)


def work_chart(against, t, path, theme):
    """The work the sessions get done against what they cost as they ran, each a share of the full
    window's, on square equal-aspect axes so the two shares read alike."""
    side = 372
    pl, pt = 56, 44
    pr, pb = pl + side, pt + side
    W, H = pr + 32, pb + 54
    lo, hi = 0.50, 1.00

    svg = charts.Svg(W, H, t)
    frame = charts.Frame(svg, pl, pr, pt, pb, (lo, hi), (lo, hi))
    svg.header(10, 22, "Work done (% of full window)")

    above = charts.tint(t["cost"], t["page"], 0.035 if theme == "light" else 0.055)
    svg.add(f'<polygon points="{pl},{pt} {pr},{pt} {pl},{pb}" fill="{above}"/>')

    ticks = [0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
    frame.y_grid(ticks, fmt=charts.percent)
    frame.x_grid(ticks[1:])

    svg.add(
        f'<line x1="{pl}" y1="{pb}" x2="{pr}" y2="{pt}" '
        f'stroke="{t["axis"]}" stroke-width="1" stroke-dasharray="4 3"/>'
    )
    dx, dy = frame.x(0.845), frame.y(0.845)
    svg.text(
        dx + 10,
        dy + 10,
        "equal efficiency",
        cls="lbl-muted",
        anchor="middle",
        rotate=-45,
    )

    charts.efficiency_cue(
        svg,
        frame.x(0.532),
        frame.y(0.966),
        -15,
        -15,
        frame.x(0.565),
        frame.y(0.946),
        t,
        theme,
    )

    per_dollar = {key: v["work"] / v["cost"] for key, v in against.items()}
    gain = per_dollar["sparkjoy"] / per_dollar["default"] - 1
    signed = ("+" if gain > 0 else "") + charts.percent(gain)

    arms = (
        ("full_window", "Full 1M window", t["full_window"]),
        ("default", "400k default", t["default"]),
        ("sparkjoy", PLUGIN, t["with"]),
    )
    for key, name, col in arms:
        xv, yv = against[key]["cost"], against[key]["work"]
        hero = key == "sparkjoy"
        frame.dot(xv, yv, fill=col, r=6.2 if hero else 5.0, sw=1.8)
        px, py = frame.x(xv), frame.y(yv)
        if hero:
            svg.text(px, py - 24, name, cls="sub", anchor="middle", size=12.5)
            svg.text(
                px,
                py - 10,
                f"{signed} efficiency vs. 400k",
                cls="lbl-muted",
                anchor="middle",
            )
        elif key == "default":
            svg.text(px - 11, py + 4, name, cls="lbl", anchor="end")
        else:
            svg.text(px - 12, py + 4, name, cls="lbl", anchor="end")

    frame.baseline()
    frame.x_ticks(ticks, charts.percent)
    frame.x_label("Cost (% of full window)")
    svg.save(path)


def _dollar_tick(v):
    if not v:
        return "$0"
    if abs(v) >= 1e6:
        return f"${v / 1e6:g}M"
    return f"${v / 1e3:g}k" if abs(v) >= 1e3 else f"${v:g}"


def summary_chart(as_ran, t, path):
    """Three-panel horizontal strip comparing sparkjoy, 400k default, and Full 1M across the 14-day
    replay (`recent_report["as_ran"]`) on shared policy rows."""
    arms = as_ran["arms"]
    keys = ("sparkjoy", *(k for k, _ in BASELINES))
    policies = [PLUGIN, *(name for _, name in BASELINES)]
    colors = [t["with"], *(t[k] for k, _ in BASELINES)]

    W, H = charts.WIDTH, 236
    svg = charts.Svg(W, H, t)
    row_ys = (84, 126, 168)
    bar_h = 22
    y_top, y_bot = 62, 192

    for i, (ry, name) in enumerate(zip(row_ys, policies, strict=True)):
        svg.text(
            104,
            ry + 4,
            name,
            cls="lbl",
            anchor="end",
            color=t["ink"] if i == 0 else t["muted"],
            weight="600" if i == 0 else "400",
            size=12,
        )

    # Panel 0: Efficiency
    x0, x1 = 116, 304
    wpd = [arms[k]["work_per_dollar"] * 100 for k in keys]
    gain = as_ran["sparkjoy_vs"]["default"]["work_per_dollar"]
    max0 = max(wpd) * 2.25
    s0 = lambda v: x0 + (v / max0) * (x1 - x0)
    svg.text(x0, 26, "Efficiency", cls="title")
    svg.text(x0, 42, "work done per dollar", cls="note")
    for tv in (0, 100):
        xx = s0(tv)
        if tv == 0:
            svg.add(
                f'<line class="axis" x1="{xx:.1f}" x2="{xx:.1f}" y1="{y_top}" y2="{y_bot}"/>'
            )
        else:
            svg.add(
                f'<line x1="{xx:.1f}" x2="{xx:.1f}" y1="{y_top}" y2="{y_bot}" '
                f'stroke="{t["muted"]}" stroke-width="0.9" stroke-dasharray="3 3" opacity="0.65"/>'
            )
        svg.text(xx, y_bot + 16, f"{tv}%", cls="tick", anchor="middle")
    for i, (ry, v, col) in enumerate(zip(row_ys, wpd, colors, strict=True)):
        bw = max(s0(v) - x0, 2.0)
        svg.add(charts.rounded_hbar(x0, ry, bw, bar_h, col))
        if i == 0:
            svg.text(
                x0 + bw + 7,
                ry + 4,
                f'{v:.0f}% <tspan class="lbl-muted">({gain:+.0%} vs. 400k)</tspan>',
                cls="lbl",
                weight="600",
                raw=True,
            )
        else:
            svg.text(x0 + bw + 7, ry + 4, f"{v:.0f}%", cls="lbl-muted")

    # Panel 1: 2-week cost
    x0, x1 = 358, 560
    usds = [arms[k]["usd"] for k in keys]
    usd_top = max(usds) or 1
    usd_ticks = report.ticks(usd_top, n=2)
    pcts = [round(arms[k]["cost"] * 100) for k in keys]
    max1 = max(usd_top * 1.98, usd_ticks[-1] * 1.15)
    s1 = lambda v: x0 + (v / max1) * (x1 - x0)
    svg.text(x0, 26, "2-week cost", cls="title")
    svg.text(
        x0,
        42,
        f"sparkjoy includes ${as_ran['checks_usd']:,.0f} ({as_ran['checks_share']:.1%}) for checks",
        cls="note",
    )
    for tv in usd_ticks:
        xx = s1(tv)
        cls = "axis" if tv == 0 else "grid"
        svg.add(
            f'<line class="{cls}" x1="{xx:.1f}" x2="{xx:.1f}" y1="{y_top}" y2="{y_bot}"/>'
        )
        svg.text(xx, y_bot + 16, _dollar_tick(tv), cls="tick", anchor="middle")
    for i, (ry, usd, pct, col) in enumerate(
        zip(row_ys, usds, pcts, colors, strict=True)
    ):
        bw = max(s1(usd) - x0, 2.0)
        svg.add(charts.rounded_hbar(x0, ry, bw, bar_h, col))
        svg.text(
            x0 + bw + 7,
            ry + 4,
            f'${usd:,.0f} <tspan class="lbl-muted">({pct}%)</tspan>',
            cls="lbl",
            color=t["ink"] if i == 0 else t["muted"],
            weight="600" if i == 0 else "400",
            raw=True,
        )

    # Panel 2: Mid-turn compactions
    x0, x1 = 608, 744
    mids = [arms[k]["mid_turn_compactions"] for k in keys]
    mid_top = max(mids) or 1
    mid_ticks = report.ticks(mid_top, n=2, integer=True)
    max2 = max(mid_top * 1.38, mid_ticks[-1] * 1.1)
    s2 = lambda v: x0 + (v / max2) * (x1 - x0)
    svg.text(x0, 26, "Mid-turn compactions", cls="title")
    svg.text(x0, 42, "fewer is better", cls="note")
    for tv in mid_ticks:
        xx = s2(tv)
        cls = "axis" if tv == 0 else "grid"
        svg.add(
            f'<line class="{cls}" x1="{xx:.1f}" x2="{xx:.1f}" y1="{y_top}" y2="{y_bot}"/>'
        )
        svg.text(xx, y_bot + 16, f"{tv:,.0f}", cls="tick", anchor="middle")
    for i, (ry, v, col) in enumerate(zip(row_ys, mids, colors, strict=True)):
        bw = max(s2(v) - x0, 2.5 if v > 0 else 0.0)
        svg.add(charts.rounded_hbar(x0, ry, bw, bar_h, col))
        svg.text(
            x0 + bw + 7,
            ry + 4,
            f"{v:,}",
            cls="lbl",
            color=t["ink"] if i == 0 else t["muted"],
            weight="600" if i == 0 else "400",
        )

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
