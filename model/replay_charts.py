"""Draws the README's replay charts, in a light and a dark theme, and returns the figures the README
quotes from them, which docs.py writes to docs/figures.json's `replay` section.

The replay is docs.py's `windows`: it prices each session as it ran three times from its logged
requests, at fit.MODEL's list prices: "with" sparkjoy's compactions and the others where they
happened and sparkjoy's questions, and without sparkjoy's compactions, compacting at the end of the
full window, near fit.AUTO, and at Claude Code's 400K default, after any request from fit.DEFAULT. Without them, in a
session someone had open, Claude Code also compacts an idle context from fit.CC_IDLE. The charts:

  session.svg   the first third of one session's context per request with sparkjoy, against the 400K
                default above and the full window below, with each compaction marked
  work.svg      the work the sessions get done against what they cost, each a share of the full
                window's, at the 400K default and with sparkjoy, in the cost model's base case where
                work differs (docs.py's `mixed_work`)
"""

import charts
import fit
import numpy as np
from charts import plt

PLUGIN = "sparkjoy"
# Claude Code's two windows, as docs.py's `windows` and charts.THEMES' colours name them, and how
# the charts name them, in the session chart's order: the 400K default on top, as what Claude Code
# does unless told otherwise.
BASELINES = (
    ("default", "400K default"),
    ("full_window", "Full 1M window"),
)
# The session chart shows the session's first third, at a scale where the three lines part clearly.
SHOWN = 1 / 3


def marker(color, t, compacted):
    """A dot in `color`, the colour of the line it sits on: a large one at each compaction, sparkjoy's
    or one at the end of the context window, and a small one where sparkjoy asked and the model
    kept going."""
    if compacted:
        return {"marker": "o", "ms": 8, "mew": 1.5, "mec": t["page"], "mfc": color}
    return {"marker": "o", "ms": 5, "mew": 1, "mec": t["page"], "mfc": color}


def areas(colors, t, draw):
    """Each line's fill, then each line, so neither fill covers a line, in `colors` by line."""
    for key, color in colors.items():
        draw(key, charts.tint(color, t["page"], t["band"]), True)
    for key, color in colors.items():
        draw(key, color, False)


def session_chart(traces, checks, made, t, path):
    """The first requests of a session: its context per request with sparkjoy, keyed
    "with", against each of BASELINES, a panel each, with a dot at each question sparkjoy asked, as
    (request, whether it compacted), and at each request after which the session compacted at the
    end of its context window, `made` by baseline."""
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
            mark = marker(t["with"], t, compacted)
            ax.plot([i], [ys[i]], zorder=3, clip_on=False, **mark)
        for i in made[base]:
            mark = marker(t[base], t, True)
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
    # in its second, each beside a swatch; the marks at the end of the context window take each
    # line's colour, so theirs is grey. The legend fills column by column, so the two rows interleave.
    lines = [
        (plt.Line2D([], [], color=t["with"], lw=2), f"with {PLUGIN}"),
        *(
            (plt.Line2D([], [], color=t[base], lw=2), f"{name}, replayed")
            for base, name in BASELINES
        ),
    ]
    marks = [
        (plt.Line2D([], [], ls="", **marker(t["with"], t, False)), "asked, kept going"),
        (plt.Line2D([], [], ls="", **marker(t["with"], t, True)), "asked, compacted"),
        (
            plt.Line2D([], [], ls="", **marker(t["muted"], t, True)),
            "compacted at the window's end",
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
        ncols=3,
        handlelength=1.3,
        handletextpad=0.4,
        columnspacing=1.1,
    )
    axes[1].set_xlabel(
        "Requests",
        color=t["muted"],
        fontsize=10,
    )
    charts.save(fig, path)


def work_chart(against, t, path):
    """The work the sessions get done against what they cost in agent view, each a share of the full
    window's, from `against`, each arm's {"cost", "work"}, on square axes so that the two shares
    read alike. The full window sits at the corner, and a point above the diagonal through it gets
    more work per dollar. Each arm's label gives its work per dollar against Claude Code's windows."""
    fig, ax = plt.subplots(figsize=(6.1, 6.1))
    charts.style(ax, t)
    lo, hi = 0.5, 1.0
    ticks = [0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
    ax.set_aspect("equal")
    # A faint diagonal, so equal work per dollar reads as a reference without drawing the eye from
    # the three points; solid, as the other charts draw no dashed lines.
    quiet = charts.tint(t["muted"], t["page"], 0.72)
    ax.plot(
        [lo, hi],
        [lo, hi],
        color=charts.tint(t["muted"], t["page"], 0.28),
        lw=1.0,
        zorder=1,
    )
    ax.annotate(
        "equal work per dollar",
        (0.862, 0.862),
        xytext=(5, -5),
        textcoords="offset points",
        rotation=45,
        rotation_mode="anchor",
        transform_rotates_text=True,
        ha="center",
        va="top",
        fontsize=9,
        color=quiet,
    )
    # Direction cue in the open upper-left corner, pointing toward more work for less cost.
    tail, head = (0.551, 0.937), (0.525, 0.963)
    ax.annotate(
        "",
        xy=head,
        xytext=tail,
        arrowprops={
            "arrowstyle": "->,head_width=0.22,head_length=0.26",
            "color": quiet,
            "lw": 1.0,
            "shrinkA": 0,
            "shrinkB": 0,
        },
    )
    ax.text(
        0.552,
        0.951,
        "more efficient",
        ha="left",
        va="center",
        fontsize=9,
        color=quiet,
    )
    per_dollar = {key: v["work"] / v["cost"] for key, v in against.items()}

    def versus(key, base):
        """How much more or less work per dollar `key` gets than `base`, as "20% more"."""
        x = per_dollar[key] / per_dollar[base] - 1
        return f"{abs(x):.0%} " + ("more" if x > 0 else "less")

    arms = (
        ("default", "400K default", t["default"]),
        ("judgment", PLUGIN, t["with"]),
        ("full_window", "Full 1M window", t["full_window"]),
    )
    captions = {
        "default": f"{versus('default', 'full_window')} work per dollar than the full window",
        "judgment": (
            f"{versus('judgment', 'default')} work per dollar\n"
            "than the 400K default\n"
            f"and {versus('judgment', 'full_window')} than the full window"
        ),
    }
    for key, name, color in arms:
        x, y = against[key]["cost"], against[key]["work"]
        hero = key == "judgment"
        ax.plot(
            [x],
            [y],
            marker="o",
            ms=9.5 if hero else 8,
            mew=1.5,
            mec=t["page"],
            mfc=color,
            zorder=4 if hero else 3,
            clip_on=False,
        )
        if key == "full_window":
            # Aligned with the y-axis title above the plot's top-right corner, flush with the dot.
            ax.annotate(
                name,
                (1, 1.04),
                xycoords="axes fraction",
                xytext=(4, 0),
                textcoords="offset points",
                ha="right",
                va="bottom",
                fontsize=10,
                color=t["ink"],
            )
        else:
            # Left of sparkjoy inside the open 80%–90% band; right of 400K default above 60%, so no
            # horizontal gridline crosses either label.
            dx, dy_name, dy_cap = (-11, 11, 6.5) if hero else (10, 8, 4.5)
            ha = "right" if hero else "left"
            ax.annotate(
                name,
                (x, y),
                xytext=(dx, dy_name),
                textcoords="offset points",
                ha=ha,
                va="bottom",
                fontsize=10,
                fontweight="bold" if hero else "normal",
                color=t["ink"],
            )
            ax.annotate(
                captions[key],
                (x, y),
                xytext=(dx, dy_cap),
                textcoords="offset points",
                ha=ha,
                va="top",
                fontsize=9,
                color=t["muted"],
                linespacing=1.28,
            )
    ax.set_xlim(lo, hi)
    ax.set_ylim(lo, hi)
    ax.set_xticks(ticks)
    ax.set_yticks(ticks)
    ax.xaxis.set_major_formatter(charts.percent)
    ax.yaxis.set_major_formatter(charts.percent)
    ax.set_xlabel("Cost (% of full window)", color=t["muted"], fontsize=10, labelpad=6)
    charts.axis_name(ax, "Work done (% of full window)", t)
    charts.save(fig, path)


def draw(out, S, runs, session, mixed):
    """Draw the charts into `out` and return their figures, from the sessions S and `runs`, docs.py's
    `windows` for the sessions as they ran: for each of its arms, each session's fit.Run. `session`
    is a prefix of the id of the session the session chart shows, and `mixed` the base case of
    docs.py's `mixed_work` replay."""
    during = {
        arm: [fit.mid_turn(s, r.compacted > 0) for s, r in zip(S, v, strict=True)]
        for arm, v in runs.items()
    }
    i, one = next((i, s) for i, s in enumerate(S) if s.path.name.startswith(session))
    traces = {"with": runs["sparkjoy"][i].trace} | {
        base: runs[base][i].trace for base, _ in BASELINES
    }
    # The requests after which the session compacted at the end of its context window, and those
    # in the middle of a turn.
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
        )
        # In the background, as agent view ran the sessions, where Claude Code compacts no idle one.
        work_chart(
            mixed["background"]["arms"],
            t,
            out / f"work-{theme}.svg",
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
            # The compactions at the end of the context window in each replay: their peak, how
            # many, and how many fell in the middle of a turn; and with sparkjoy, those in the middle of a turn.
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
