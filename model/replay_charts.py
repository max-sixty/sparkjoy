"""Draws the README's replay charts, in a light and a dark theme, and returns the figures the README
quotes from them, which docs.py writes to docs/figures.json's `replay` section.

The replay is docs.py's `windows`: it prices each session as it ran three times from its logged
requests, at fit.MODEL's list prices: "with" sparkjoy's compactions and Claude Code's where they
happened and sparkjoy's questions, and without sparkjoy's compactions at Claude Code's full window,
near fit.AUTO, and at its 400K default, after any request from fit.DEFAULT. Without them, in a
session someone had open, Claude Code also compacts an idle context from fit.CC_IDLE. The charts:

  session.svg   the first third of one session's context per request with sparkjoy, against the full
                window above and the 400K default below, with Claude Code's compactions in the middle
                of a turn marked
  savings.svg   what the window's sessions cost at the full window, at the 400K default and with
                sparkjoy, each with its compactions in the middle of a turn
"""

import charts
import fit
import numpy as np
from charts import plt

PLUGIN = "sparkjoy"
# Claude Code's two windows, as docs.py's `windows` and charts.THEMES' colours name them, and how
# the charts name them.
BASELINES = (
    ("full_window", "Full 1M window"),
    ("default", "400K default"),
)
# The session chart shows the session's first third, at a scale where the three lines part clearly.
SHOWN = 1 / 3


def marker(t, compacted):
    """A question sparkjoy asked, at a turn end or in an idle session, in the colour of the line it sits
    on: a large dot where the model compacted, a small one where it kept going."""
    if compacted:
        return {"marker": "o", "ms": 8, "mew": 1.5, "mec": t["page"], "mfc": t["with"]}
    return {"marker": "o", "ms": 5, "mew": 1, "mec": t["page"], "mfc": t["with"]}


def areas(colors, t, draw):
    """Each line's fill, then each line, so neither fill covers a line, in `colors` by line."""
    for key, color in colors.items():
        draw(key, charts.tint(color, t["page"], t["band"]), True)
    for key, color in colors.items():
        draw(key, color, False)


def compaction(color, t, mid_turn):
    """A compaction Claude Code made, on the line of the replay it is in, in `color`: a dot in the
    middle of a turn, a ring at a turn end."""
    if mid_turn:
        return {"marker": "o", "ms": 7, "mew": 1.2, "mec": t["page"], "mfc": color}
    return {"marker": "o", "ms": 6.5, "mew": 1.6, "mec": color, "mfc": t["page"]}


def session_chart(traces, checks, made, cuts, total, t, path):
    """The first requests of a session of `total`: its context per request with sparkjoy, keyed
    "with", against each of BASELINES, a panel each, with a dot at each question sparkjoy asked, as
    (request, whether it compacted), and a mark at each request after which Claude Code compacted,
    `made` by baseline, of them `cuts` in the middle of a turn."""
    fig, axes = plt.subplots(
        2, 1, figsize=(9, 5.8), sharex=True, gridspec_kw={"hspace": 0.32}
    )
    ys = traces["with"]
    for ax, (base, name) in zip(axes, BASELINES, strict=True):
        charts.style(ax, t)
        panel = {"without": traces[base], "with": ys}

        def draw(key, color, fill, panel=panel, ax=ax):
            line = panel[key]
            if fill:
                # The area under the line, closed by its two corners on the axis, where fill_between
                # would write a point on the axis under every request.
                ax.fill(
                    [0, *range(len(line)), len(line) - 1],
                    [0, *line, 0],
                    color=color,
                    lw=0,
                )
            else:
                ax.plot(line, color=color, lw=1.6, solid_joinstyle="round")

        areas({"without": t[base], "with": t["with"]}, t, draw)
        for i, compacted in checks:
            ax.plot([i], [ys[i]], zorder=3, clip_on=False, **marker(t, compacted))
        for i in made[base]:
            mark = compaction(t[base], t, i in cuts[base])
            ax.plot([i], [traces[base][i]], zorder=3, clip_on=False, **mark)
        ax.set_ylim(0, 1_020_000)
        ax.set_xlim(0, len(ys) - 1)
        ax.yaxis.set_major_formatter(charts.tokens)
        ax.set_yticks([0, 250_000, 500_000, 750_000, 1_000_000])
        # Which window the panel replays, in the colour of its line.
        ax.text(
            1,
            1.04,
            f"without {PLUGIN}: {name[0].lower()}{name[1:]}",
            transform=ax.transAxes,
            ha="right",
            va="bottom",
            fontsize=10,
            color=t[base],
        )
        charts.axis_name(ax, "Context (tokens)", t)
    # The line ends sit close together, so a legend names the lines in its first row and the marks
    # in its second, each beside a swatch; Claude Code's marks take each line's colour, so theirs are
    # grey. The legend fills column by column, so the two rows interleave, a blank closing the first.
    lines = [
        (plt.Line2D([], [], color=t["with"], lw=2), f"with {PLUGIN}"),
        *(
            (plt.Line2D([], [], color=t[base], lw=2), f"{name}, replayed")
            for base, name in BASELINES
        ),
        (plt.Line2D([], [], ls=""), ""),
    ]
    marks = [
        (plt.Line2D([], [], ls="", **marker(t, False)), "asked, kept going"),
        (plt.Line2D([], [], ls="", **marker(t, True)), "asked, compacted"),
        (
            plt.Line2D([], [], ls="", **compaction(t["muted"], t, True)),
            "Claude Code compacted mid-turn",
        ),
        (
            plt.Line2D([], [], ls="", **compaction(t["muted"], t, False)),
            "at a turn end",
        ),
    ]
    handles, labels = zip(
        *(e for pair in zip(lines, marks, strict=True) for e in pair), strict=True
    )
    axes[1].legend(
        handles,
        labels,
        frameon=False,
        fontsize=9,
        labelcolor=t["ink"],
        loc="upper center",
        bbox_to_anchor=(0.5, -0.2),
        ncols=4,
        handlelength=1.3,
        handletextpad=0.4,
        columnspacing=1.1,
    )
    axes[1].set_xlabel(
        f"Requests: the first {len(ys):,} of the session's {total:,}",
        color=t["muted"],
        fontsize=10,
    )
    charts.save(fig, path)


def savings_chart(bars, t, path):
    """What the sessions cost, one bar each for `bars`, as (name, dollars, compactions in the middle of
    a turn, colour): Claude Code's bars in their window's colour, sparkjoy's last in "with"."""
    fig, ax = plt.subplots(figsize=(9, 2.2))
    charts.style(ax, t)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color=t["grid"], lw=0.8)
    ax.spines["bottom"].set_visible(False)
    ax.spines["left"].set_visible(True)
    ax.spines["left"].set_color(t["muted"])
    ax.spines["left"].set_linewidth(0.8)
    for i, (_, v, n, key) in enumerate(bars):
        ax.barh(-i, v, height=0.62, color=t[key], lw=0)
        ax.annotate(
            f"${v:,.0f} · {n} mid-turn compaction{'' if n == 1 else 's'}",
            (v, -i),
            xytext=(5, 0),
            textcoords="offset points",
            va="center",
            fontsize=9,
            color=t["ink"],
        )
    ax.set_yticks([-i for i in range(len(bars))], [name for name, *_ in bars])
    ax.tick_params(axis="y", labelsize=10, labelcolor=t["ink"])
    ax.set_ylim(-len(bars) + 0.4, 0.6)
    ax.set_xlim(0, max(v for _, v, _, _ in bars) * 1.45)
    ax.xaxis.set_major_formatter(lambda v, _: f"${v:,.0f}")
    ax.set_xlabel("Cost of the sessions", color=t["muted"], fontsize=10)
    charts.save(fig, path)


def draw(out, S, runs, session):
    """Draw the charts into `out` and return their figures, from the sessions S and `runs`, docs.py's
    `windows` for the sessions as they ran: for each of its arms, each session's fit.Run. `session`
    is a prefix of the id of the session the session chart shows."""
    usd = {arm: sum(r.usd for r in v) for arm, v in runs.items()}
    during = {
        arm: [fit.mid_turn(s, r.compacted > 0) for s, r in zip(S, v, strict=True)]
        for arm, v in runs.items()
    }
    mid = {arm: int(sum(m.sum() for m in v)) for arm, v in during.items()}
    i, one = next((i, s) for i, s in enumerate(S) if s.path.name.startswith(session))
    traces = {"with": runs["sparkjoy"][i].trace} | {
        base: runs[base][i].trace for base, _ in BASELINES
    }
    # The requests after which Claude Code compacted, and those in the middle of a turn.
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
    seen_cuts = {base: v[v < shown] for base, v in cuts.items()}
    bars = [(name, usd[base], mid[base], base) for base, name in BASELINES]
    bars.append((PLUGIN, usd["sparkjoy"], mid["sparkjoy"], "with"))
    out.mkdir(parents=True, exist_ok=True)
    for theme, t in charts.THEMES.items():
        session_chart(
            {k: v[:shown] for k, v in traces.items()},
            seen,
            seen_made,
            seen_cuts,
            len(one.t),
            t,
            out / f"session-{theme}.svg",
        )
        savings_chart(bars, t, out / f"savings-{theme}.svg")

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
        # prices, the savings chart's bars included.
        "logged_usd": logged,
        "savings_chart": {
            arm: {"usd": usd[arm], "mid_turn_compactions": mid[arm]} for arm in runs
        },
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
            # Claude Code's own compactions in each replay: their peak, how many, and how many fell
            # in the middle of a turn; and with sparkjoy, those in the middle of a turn.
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
                        "mid_turn": len(seen_cuts[base]),
                    }
                    for base, _ in BASELINES
                },
            },
        },
    }
