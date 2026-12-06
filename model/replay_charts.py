"""Draws the README's replay charts, in a light and a dark theme, and returns the figures the README
quotes from them, which docs.py writes to docs/figures.json's `replay` section.

The replay is docs.py's `windows`: it prices each session as it ran three times from its logged
requests, at fit.MODEL's list prices: "with" sparkjoy's compactions and the others where they
happened and sparkjoy's questions, and without sparkjoy's compactions, compacting at the end of the
full window, near fit.AUTO, and at Claude Code's 400K default, after any request from fit.DEFAULT.
Without them, in a session someone had open, Claude Code also compacts an idle context from
fit.CC_IDLE. The charts:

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
# The two windows without sparkjoy, as docs.py's `windows` and charts.THEMES' colours name them, and
# how the charts name them, in the session chart's order: the 400K default on top, as what Claude
# Code does unless told otherwise.
BASELINES = (
    ("default", "400K default"),
    ("full_window", "Full 1M window"),
)
# The session chart shows the session's first third, at a scale where the three lines part clearly.
SHOWN = 1 / 3


def marker(t, compacted):
    """A solid pink dot for sparkjoy's checks: large at a compaction, small where it kept going."""
    if compacted:
        return {
            "marker": "o",
            "ms": 8.0,
            "mew": 1.6,
            "mec": t["page"],
            "mfc": t["with"],
        }
    return {"marker": "o", "ms": 4.6, "mew": 0.9, "mec": t["page"], "mfc": t["with"]}


def replayed_marker(color, t):
    """A smaller hollow dot for a replayed baseline compaction, subordinate to sparkjoy's solid
    dots."""
    return {"marker": "o", "ms": 6.2, "mew": 1.5, "mec": color, "mfc": t["page"]}


def session_chart(traces, checks, made, t, path):
    """The first requests of a session: its context per request with sparkjoy, keyed
    "with", against each of BASELINES, a panel each, with a dot at each question sparkjoy asked, as
    (request, whether it compacted), and a hollow dot at each request after which the session
    compacted without sparkjoy, `made` by baseline. Replayed baselines are softened so the shared
    sparkjoy trace dominates both panels."""
    fig, axes = plt.subplots(
        2, 1, figsize=(9, 5.8), sharex=True, gridspec_kw={"hspace": 0.34}
    )
    ys = traces["with"]
    soft = {base: charts.tint(t[base], t["page"], 0.70) for base, _ in BASELINES}

    for ax, (base, name) in zip(axes, BASELINES, strict=True):
        charts.style(ax, t)
        bline = traces[base]
        base_line = soft[base]
        base_fill = charts.tint(t[base], t["page"], t["band"] * 0.6)
        title_color = charts.tint(t[base], t["muted"], 0.70)

        # Draw both area fills behind both lines so neither fill hides the other trace.
        ax.fill(
            [0, *range(len(bline)), len(bline) - 1],
            [0, *bline, 0],
            color=base_fill,
            lw=0,
            zorder=1,
        )
        ax.fill(
            [0, *range(len(ys)), len(ys) - 1],
            [0, *ys, 0],
            color=t["with"],
            alpha=t["band"],
            lw=0,
            zorder=1.5,
        )

        ax.plot(bline, color=base_line, lw=1.3, solid_joinstyle="round", zorder=2.2)
        rmark = replayed_marker(base_line, t)
        for i in made[base]:
            ax.plot([i], [bline[i]], zorder=2.6, clip_on=False, **rmark)

        ax.plot(ys, color=t["with"], lw=2.15, solid_joinstyle="round", zorder=3.5)
        for i, compacted in checks:
            ax.plot(
                [i],
                [ys[i]],
                zorder=4.5,
                clip_on=False,
                **marker(t, compacted),
            )

        ax.set_ylim(0, 1_020_000)
        ax.set_xlim(0, len(ys) - 1)
        ax.yaxis.set_major_formatter(charts.tokens)
        ax.set_yticks([0, 250_000, 500_000, 750_000, 1_000_000])
        ax.text(
            1,
            1.045,
            f"{PLUGIN} vs. {name[0].lower()}{name[1:]} (replayed)",
            transform=ax.transAxes,
            ha="right",
            va="bottom",
            fontsize=9.8,
            color=title_color,
        )
        charts.axis_name(ax, "Context (tokens)", t)

    # Legend fills column by column: row 1 holds sparkjoy's three entries, row 2 the replayed ones.
    entries = [
        (
            plt.Line2D([], [], color=t["with"], lw=2.2),
            f"with {PLUGIN} (same in both panels)",
        ),
        (plt.Line2D([], [], color=soft["default"], lw=1.35), "400K default, replayed"),
        (
            plt.Line2D([], [], ls="", **marker(t, True)),
            f"{PLUGIN} compacted",
        ),
        (
            plt.Line2D([], [], color=soft["full_window"], lw=1.35),
            "Full 1M window, replayed",
        ),
        (
            plt.Line2D([], [], ls="", **marker(t, False)),
            "checked, kept going",
        ),
        (
            plt.Line2D([], [], ls="", **replayed_marker(t["muted"], t)),
            "replayed compaction",
        ),
    ]
    handles, labels = zip(*entries, strict=True)
    axes[1].legend(
        handles,
        labels,
        frameon=False,
        fontsize=8.8,
        labelcolor=t["ink"],
        loc="upper center",
        bbox_to_anchor=(0.5, -0.22),
        ncols=3,
        handlelength=1.4,
        handletextpad=0.45,
        columnspacing=1.2,
    )
    axes[1].set_xlabel(
        "Requests",
        color=t["muted"],
        fontsize=10,
    )
    charts.save(fig, path)


def work_chart(against, t, path):
    """The work the sessions get done against what they cost in agent view, each a share of the full
    window's, from `against`, each arm's {"cost", "work"}, on equal-aspect axes so the two shares
    read alike. Marks the 1:1 diagonal of equal work per dollar, names the three arms, and annotates
    sparkjoy's work-per-dollar gain over the 400K default; the table below holds the rest."""
    fig, ax = plt.subplots(figsize=(4.4, 4.4))
    charts.style(ax, t)
    lo_x, hi_x = 0.50, 1.04
    lo_y, hi_y = 0.55, 1.04
    ax.set_aspect("equal")

    # Faint solid diagonal for equal work per dollar (100% of the full window's ratio).
    quiet = charts.tint(t["muted"], t["page"], 0.72)
    ax.plot(
        [lo_y, 1.0],
        [lo_y, 1.0],
        color=charts.tint(t["muted"], t["page"], 0.30),
        lw=1.0,
        zorder=1,
    )
    ax.annotate(
        "equal work per dollar",
        (0.84, 0.84),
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
    tail, head = (0.555, 0.945), (0.530, 0.970)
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
        0.562,
        0.958,
        "more efficient",
        ha="left",
        va="center",
        fontsize=9,
        color=quiet,
    )

    per_dollar = {key: v["work"] / v["cost"] for key, v in against.items()}
    gain_vs_default = per_dollar["judgment"] / per_dollar["default"] - 1
    signed_gain = ("+" if gain_vs_default > 0 else "") + charts.percent(gain_vs_default)

    arms = (
        (
            "full_window",
            "Full 1M window",
            charts.tint(t["full_window"], t["page"], 0.78),
        ),
        ("default", "400K default", charts.tint(t["default"], t["page"], 0.78)),
        ("judgment", PLUGIN, t["with"]),
    )
    for key, name, color in arms:
        x, y = against[key]["cost"], against[key]["work"]
        hero = key == "judgment"
        ax.plot(
            [x],
            [y],
            marker="o",
            ms=9.5 if hero else 8.0,
            mew=1.5,
            mec=t["page"],
            mfc=color,
            zorder=4 if hero else 3,
            clip_on=False,
        )
        if key == "judgment":
            ax.annotate(
                name,
                (x, y),
                xytext=(0, 22),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=10,
                fontweight="bold",
                color=t["ink"],
            )
            ax.annotate(
                f"{signed_gain} work per dollar vs. 400K",
                (x, y),
                xytext=(0, 19),
                textcoords="offset points",
                ha="center",
                va="top",
                fontsize=9,
                color=t["muted"],
            )
        elif key == "default":
            ax.annotate(
                name,
                (x, y),
                xytext=(-10, 0),
                textcoords="offset points",
                ha="right",
                va="center",
                fontsize=9.5,
                color=t["ink"],
            )
        else:
            ax.annotate(
                name,
                (x, y),
                xytext=(-8, 5),
                textcoords="offset points",
                ha="right",
                va="bottom",
                fontsize=9.5,
                color=t["ink"],
            )

    ax.set_xlim(lo_x, hi_x)
    ax.set_ylim(lo_y, hi_y)
    ax.set_xticks([0.5, 0.6, 0.7, 0.8, 0.9, 1.0])
    ax.set_yticks([0.6, 0.7, 0.8, 0.9, 1.0])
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
