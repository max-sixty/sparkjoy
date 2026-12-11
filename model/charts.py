"""Draws the charts of docs/cost-model.md, in a light and a dark theme, and returns the figures
the doc quotes from them, which docs.py writes to docs/figures.json's `charts` section. docs.py
draws each of these as model-<name>-{light,dark}.svg, from one read of the sessions:

  cycles         the context and each request's cost in dollars over 600 requests, at three compaction
                 thresholds, counting cost per request only
  inputs         a compaction's cost by part while the cache holds the context, against the context,
                 the cache write after a compaction split by what fills the context (context.py's
                 measurement)
  payback        how many later requests a compaction takes to offset its cost, against the context it
                 compacts, for the cost model's Costs section
  lapse          a compaction's cost by part after the prompt cache lapses, against the context, in the form
                 of inputs
  average        a request's mean cost in dollars over a cycle against the compaction threshold, with the
                 marginal cost, counting cost per request only
  idle           two panels against the context: top, the expected cost of a cold write if an idle
                 session keeps its context against what compacting gives up at four β; bottom, the
                 resulting idle β threshold beside the active turn-end threshold
  effectiveness  a request's effectiveness against its context, at the base case for β (fit.BASE),
                 at half and twice it, and at β = 0
  beta-threshold the turn-end β threshold β*(x) against the context, below which compacting costs no
                 more per unit of work than waiting, marking the start, base case, 500k and end of window
  cost           the steady state's cost per unit of effectiveness against the compaction threshold, at the
                 same four β, with each one's lowest point, under a request's mean cost and mean
                 effectiveness, the averages it is the ratio of, on one panel, all relative to the full window
  sensitivity    how far the most efficient threshold moves with each measured parameter and with β, at the
                 base case
  threshold      the most efficient threshold against β, in the steady state and the replay
"""

import html

import matplotlib

matplotlib.use("Agg")
import fit
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.offsetbox import AnnotationBbox, DrawingArea, HPacker, TextArea
from matplotlib.patches import Patch
from matplotlib.ticker import Formatter

plt.rcParams.update(
    {
        "svg.fonttype": "none",
        "font.family": ["Helvetica", "Arial", "DejaVu Sans"],
        "svg.hashsalt": "sparkjoy",
    }
)

# "page" is GitHub's background in each theme. Text in "fit" names what is measured in my
# sessions; its marks stay neutral, so the colour says where a number comes from without drawing the
# eye. "cost" colours what the charts count in dollars and the work-per-dollar efficiency cue. "beta" is
# an ordinal ramp from faint to strong against the page for β, an assumption: the dataviz reference
# palette's blue, validated as an ordinal ramp against its page (validate_palette.js --ordinal). "parts" are the steps, faint to strong, that
# `parts` takes from the page toward "cost" to colour a cost's parts. "lapse" colours the part a lapse of the
# cache adds, the cache write of the context, apart from the parts that are there anyway; it uses a muted
# crimson so the cold-cache penalty reads as a warning. "with" is sparkjoy,
# in the logo's pink;
# "full_window" is Claude Code without it at its full window, in Anthropic's orange (#d97757, a step darker
# on the dark page to stay in its lightness band); and "default" is Claude Code at its 400k default, in the
# dataviz reference palette's blue; the three validated as categorical colours against each page.
THEMES = {
    "light": {
        "ink": "#0b0b0b",
        "muted": "#52514e",
        "grid": "#e4e3df",
        "page": "#ffffff",
        "fit": "#a3500c",
        "cost": "#1baf7a",
        "beta": ("#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"),
        "parts": (0.14, 0.22, 0.56),
        "lapse": "#c94a38",
        "band": 0.14,
        "with": "#bf397a",
        "full_window": "#d97757",
        "default": "#257de0",
    },
    "dark": {
        "ink": "#f0efec",
        "muted": "#c3c2b7",
        "grid": "#3a3936",
        "page": "#0d1117",
        "fit": "#e39457",
        "cost": "#199e70",
        "beta": ("#256abf", "#3987e5", "#6da7ec", "#9ec5f4", "#cde2fb"),
        "parts": (0.18, 0.30, 0.68),
        "lapse": "#b84333",
        "band": 0.18,
        "with": "#bf397a",
        "full_window": "#d57353",
        "default": "#338ced",
    },
}
RAMP = (0, 0.3, 0.6, 1, 2)  # the β each step of the "beta" ramp stands for


def tint(color, page, share):
    a, b = (tuple(int(c[i : i + 2], 16) for i in (1, 3, 5)) for c in (color, page))
    return "#" + "".join(
        f"{round(x * share + y * (1 - share)):02x}" for x, y in zip(a, b, strict=True)
    )


def shade(t, beta):
    """The colour of a β: its step of the ramp, or between the two steps around it."""
    rgb = np.array([[int(h[i : i + 2], 16) for i in (1, 3, 5)] for h in t["beta"]])
    return "#" + "".join(
        f"{round(np.interp(beta, RAMP, rgb[:, k])):02x}" for k in range(3)
    )


def parts(t):
    """The colours of a cost's parts, one hue from faint to strong, in the order they stack."""
    return [tint(t["cost"], t["page"], v) for v in t["parts"]]


def style(ax, t):
    ax.set_facecolor("none")
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(t["muted"])
    ax.spines["bottom"].set_linewidth(0.8)
    ax.tick_params(colors=t["muted"], length=0, labelsize=10)
    ax.tick_params(
        axis="x", pad=7
    )  # clear of the y-axis's lowest label where the two meet
    ax.grid(axis="y", color=t["grid"], lw=0.8)
    ax.set_axisbelow(True)


def axis_name(ax, text, t):
    """Name the y-axis with its own label, set horizontal above the axis rather than rotated beside it;
    `save` lines it up with the tick labels' left edge once their widths are known. `text` may be a
    string or a sequence of `(span, colour, weight)` tuples for a multi-styled label."""
    if isinstance(text, str):
        ax.set_ylabel(
            text, rotation=0, ha="left", va="bottom", fontsize=10, color=t["muted"]
        )
        return
    ax.set_ylabel("")
    children = []
    for txt, col, wt in text:
        if txt.startswith(" "):
            children.append(DrawingArea(3.2, 0))
        children.append(
            TextArea(
                txt.strip(),
                textprops={"fontsize": 10, "color": col, "fontweight": wt},
            )
        )
        if txt.endswith(" "):
            children.append(DrawingArea(3.2, 0))
    box = HPacker(children=children, align="baseline", pad=0, sep=0)
    ax.add_artist(
        AnnotationBbox(
            box,
            (0, 1.04),
            xycoords="axes fraction",
            box_alignment=(0, 0),
            frameon=False,
            pad=0,
            gid="axis-name",
        )
    )


def header_note(ax, text, t, color=None):
    """Put a muted right-aligned note on the same baseline as `axis_name` so a scrolling reader
    sees the chart's scope or caveat without needing the surrounding text."""
    ax.text(
        1,
        1.04,
        text,
        transform=ax.transAxes,
        ha="right",
        va="bottom",
        fontsize=9,
        color=color or t["muted"],
    )


def place_axis_names(fig):
    """Put each horizontal y-axis label just above its axis, its left edge on the tick labels'."""
    renderer = fig.canvas.get_renderer()
    fig.canvas.draw()
    for ax in fig.axes:
        rich = next((a for a in ax.artists if a.get_gid() == "axis-name"), None)
        plain = bool(ax.get_ylabel()) and ax.yaxis.label.get_rotation() == 0
        if not plain and rich is None:
            continue
        lefts = [
            t.get_window_extent(renderer).x0
            for t in ax.get_yticklabels()
            if t.get_text()
        ]
        x = min(lefts, default=ax.get_window_extent(renderer).x0)
        x_ax = ax.transAxes.inverted().transform((x, 0))[0]
        if rich is not None:
            rich.xy = rich.xybox = (x_ax, 1.04)
        else:
            ax.yaxis.set_label_coords(x_ax, 1.04)


def label_ends(ax, items, gap):
    """Name lines in the margin right of the plot, each beside its line's end: `items` are
    (y, text, colour). Labels nearer than `gap` in data units are spread apart about their middle,
    and a label moved off its line's level gets a short leader to the line's end."""
    items = sorted(items)
    ys = [y for y, _, _ in items]
    for _ in range(100):
        for i in range(1, len(ys)):
            short = gap - (ys[i] - ys[i - 1])
            if short > 0:
                ys[i - 1] -= short / 2
                ys[i] += short / 2
    for (y0, text, color), y in zip(items, ys, strict=True):
        leader = {
            "arrowstyle": "-",
            "color": color,
            "lw": 0.6,
            "shrinkA": 1,
            "shrinkB": 1,
        }
        ax.annotate(
            text,
            (1, y0),
            xycoords=("axes fraction", "data"),
            xytext=(1.025, y),
            textcoords=("axes fraction", "data"),
            va="center",
            fontsize=9,
            color=color,
            arrowprops=leader if abs(y - y0) > gap * 0.2 else None,
        )


def tokens(v, _=None):
    """A count of tokens: 0, 500k, 1.5M, or "never" for no threshold (inf)."""
    if v == np.inf:
        return "never"
    return "0" if not v else f"{v / 1e6:g}M" if abs(v) >= 1e6 else f"{v / 1e3:.0f}k"


class DollarFormatter(Formatter):
    """Formats dollar y-ticks: $0, $2, $4 when every tick is a whole dollar, and
    $0, $0.40, $1.20 when any tick has cents."""

    _whole = False

    def set_locs(self, locs):
        super().set_locs(locs)
        self._whole = all(abs(v - round(v)) < 1e-9 for v in locs)

    def __call__(self, v, pos=None):
        if not v:
            return "$0"
        return f"${v:.0f}" if self._whole else f"${v:.2f}"


def percent(v, _=None):
    return f"{v:.0%}".replace("-", "−")


def save(fig, path, labels=None):
    """Save a drawing. `labels` maps the gid of a part a reader can point at to the words that name it,
    written as its aria-label, since matplotlib writes none."""
    place_axis_names(fig)
    fig.savefig(path, transparent=True, bbox_inches="tight", metadata={"Date": None})
    plt.close(fig)
    if labels:
        s = path.read_text()
        for gid, label in labels.items():
            tag = f'<g id="{gid}">'
            assert s.count(tag) == 1, tag
            s = s.replace(tag, f'<g id="{gid}" aria-label="{html.escape(label)}">')
        path.write_text(s)


def cycles(out, p, c):
    """The trade a compaction makes, request by request: the context, and a request's cost in dollars
    with its share of the compaction that ends its cycle, at each of fit.points, which are also points
    on the average chart's curve. It counts cost per request only (β = 0), and returns each column's
    mean cost per request in dollars."""
    h, c0, F0 = fit.terms(p, c)
    R = 600  # requests drawn
    X = fit.points(p, c)
    rows = [((x - p.K) / p.g, fit.per_unit(p, c, x, 0)) for x in X]

    r = np.arange(R + 1)
    titles = (
        f"Compact early ({tokens(X[0])})",
        f"Lowest cost per request ({tokens(X[1])})",
        f"Full window ({tokens(X[2])})",
    )
    for theme, t in THEMES.items():
        fig, axes = plt.subplots(
            2,
            len(X),
            figsize=(9.2, 4.9),
            sharex=True,
            sharey="row",
            gridspec_kw={"hspace": 0.55, "wspace": 0.10},
        )
        grey = tint(t["cost"], t["page"], 0.36)
        share_col = tint(t["cost"], t["page"], 0.75)
        for col, (x, (n, cost)) in enumerate(zip(X, rows, strict=True)):
            # Everything drawn is linear in the request between the context's drops, so the first and
            # last requests and those either side of each drop draw the same lines as all R + 1.
            drop = np.flatnonzero(np.diff(np.mod(r, n)) < 0)
            at = np.unique(np.concatenate([[0, R], drop, drop + 1]))
            ctx = p.K + p.g * np.mod(at, n)
            top, low = axes[:, col]
            for ax in (top, low):
                style(ax, t)
                ax.set_xlim(0, R)
                ax.set_xticks([])
            top.plot(at, ctx, color=t["ink"], lw=1.2)
            top.set_title(
                titles[col],
                color=t["ink"],
                fontsize=10,
                loc="left",
                pad=24,
                fontweight="bold",
            )
            each = (h * ctx + c0) * c.read
            share = ((x + F0) / n) * c.read
            mean_usd = cost * c.read
            low.fill_between(
                at, 0, each, color=grey, lw=0, label="the request's own cost"
            )
            low.fill_between(
                at,
                each,
                each + share,
                color=share_col,
                lw=0,
                label="its share of the compaction ending its cycle",
            )
            low.axhline(
                mean_usd,
                color=t["ink"] if col == 1 else t["muted"],
                lw=1.1 if col == 1 else 0.9,
                label="average over a cycle",
            )
            y_label = (
                max(mean_usd, float((each + share)[at <= 180].max()))
                if col < 2
                else mean_usd
            )
            low.annotate(
                f"avg ${mean_usd:.3f}",
                xy=(0.02, y_label),
                xycoords=("axes fraction", "data"),
                xytext=(0, 4),
                textcoords="offset points",
                ha="left",
                va="bottom",
                fontsize=8.8,
                color=t["ink"] if col == 1 else t["muted"],
                fontweight="bold" if col == 1 else "normal",
            )
        axes[0, 0].set_ylim(0, 1_080_000)
        axes[0, 0].set_yticks([0, p.K, fit.AUTO], ["0", tokens(p.K), tokens(fit.AUTO)])
        axes[1, 0].set_ylim(0, 0.28)
        axes[1, 0].set_yticks([0, 0.10, 0.20])
        axes[1, 0].yaxis.set_major_formatter(DollarFormatter())
        for row, text in enumerate(("Context (tokens)", "Cost per request ($)")):
            axis_name(axes[row, 0], text, t)
        header_note(
            axes[0, -1],
            "cost per request only · Opus 5.5, 1-hour cache",
            t,
        )
        fig.supxlabel("Requests", color=t["muted"], fontsize=10, y=0.02)
        handles, labels = axes[1, 0].get_legend_handles_labels()
        fig.legend(
            handles,
            labels,
            frameon=False,
            fontsize=9,
            labelcolor=t["ink"],
            ncol=1,
            loc="upper left",
            bbox_to_anchor=(0.11, -0.01),
        )
        save(fig, out / f"model-cycles-{theme}.svg")
    return {
        tokens(x): {"mean_usd": cost * c.read}
        for x, (_, cost) in zip(X, rows, strict=True)
    }


def written(p, parts):
    """What the cache write after a compaction writes, K - P tokens in all, by where it comes from:
    each group's mean tokens per compaction in `parts`, context.py's measurement of the same sessions,
    scaled so the groups sum to K - P. The measurement's first request plus E comes within about 2% of
    K - P, which takes medians where the measurement takes means."""
    first = {k: v["mean"]["value"] for k, v in parts["first_request"].items()}
    groups = {
        "files, re-attached or read again": ("files", "E"),
        "skills, instructions and memory": (
            "skill_bodies",
            "skill_listing",
            "user_claude_md",
            "project_instructions",
            "memory_index",
            "instructions_wrapper",
        ),
    }
    sizes = {
        what: sum(parts["E_total"] if k == "E" else first[k] for k in keys)
        for what, keys in groups.items()
    }
    taken = {k for keys in groups.values() for k in keys}
    sizes = {
        "the summary and the rest": sum(v for k, v in first.items() if k not in taken),
        **sizes,
    }
    total = sum(sizes.values())
    return [(what, (p.K - p.P) * v / total) for what, v in sizes.items()]


def compaction_parts(x, p, c, parts):
    """F(x) = x + F0 by part, in reads, as (name, values, fitted, colour): the parts that don't grow with
    the context first, so they stack at the bottom. A part is fitted when it comes from what the sessions
    measured (output, growth, lapses, K, P, N); the cache read of the context is the context itself. The
    colour is a step of the parts ramp, output 0, cache writes 1, the cache read of the context 2, or the
    name of a theme colour, "lapse" for the cache write a lapse adds."""
    w1 = c.write - 1
    return [
        ("output of the compaction request", np.full_like(x, c.output * p.N), True, 0),
        *[
            (f"cache write of {what}", np.full_like(x, w1 * tokens), True, 1)
            for what, tokens in written(p, parts)
        ],
        ("cache read of the context", x, False, 2),
    ]


def cost_ink(t, theme):
    """Readable green ink for in-plot cost labels, tuned per theme."""
    return tint(t["cost"], t["ink"], 0.65 if theme == "light" else 0.72)


def efficiency_badge(ax, x, y, tail, head, t, theme, *, zorder=3):
    """Draw the green MORE EFFICIENT direction badge with its arrow from `tail` to `head`."""
    cue = cost_ink(t, theme)
    ax.annotate(
        "",
        xy=head,
        xytext=tail,
        arrowprops={
            "arrowstyle": "->,head_width=0.22,head_length=0.26",
            "color": cue,
            "lw": 1.15,
            "shrinkA": 0,
            "shrinkB": 0,
        },
        zorder=zorder,
    )
    ax.text(
        x,
        y,
        "MORE EFFICIENT",
        ha="left",
        va="center",
        fontsize=8.8,
        fontweight="bold",
        color=cue,
        bbox={
            "boxstyle": "round,pad=0.30,rounding_size=0.14",
            "facecolor": tint(t["cost"], t["page"], 0.10 if theme == "light" else 0.18),
            "edgecolor": tint(t["cost"], t["page"], 0.42 if theme == "light" else 0.52),
            "linewidth": 0.9,
        },
        zorder=zorder,
    )


def _badge_styles(t, theme):
    """Matching COMPACT (sparkjoy pink) and KEEP CONTEXT (deep blue) pill styles shared by the
    turn-end and idle β threshold panels."""
    keep_color = shade(t, 1.0)
    compact_style = {
        "ha": "center",
        "va": "center",
        "fontsize": 10,
        "fontweight": "bold",
        "color": tint(t["with"], t["ink"], 0.85 if theme == "light" else 0.58),
        "bbox": {
            "boxstyle": "round,pad=0.38,rounding_size=0.22",
            "facecolor": tint(t["with"], t["page"], 0.14 if theme == "light" else 0.22),
            "edgecolor": tint(t["with"], t["page"], 0.50 if theme == "light" else 0.60),
            "linewidth": 1.1,
        },
        "zorder": 4,
    }
    keep_style = {
        "ha": "center",
        "va": "center",
        "fontsize": 10,
        "fontweight": "bold",
        "color": keep_color,
        "bbox": {
            "boxstyle": "round,pad=0.38,rounding_size=0.22",
            "facecolor": tint(
                keep_color, t["page"], 0.08 if theme == "light" else 0.15
            ),
            "edgecolor": tint(
                keep_color, t["page"], 0.38 if theme == "light" else 0.45
            ),
            "linewidth": 1.1,
        },
        "zorder": 4,
    }
    return compact_style, keep_style


def bands(ax, x, stack, cap, step, t, c, *, inband_writes=False):
    """Draw `stack`'s parts as bands stacked from the axis, in dollars, in the colour each part names
    (compaction_parts), each band parted from the next by the page. The three post-compaction cache
    write bands (`k == 1`) are grouped under one right-margin bracket (`post-compaction cache write`),
    with their individual labels drawn inside the bands when `inband_writes` is set (warm compaction)
    and collapsed into the bracket on the taller lapse scale. Right-margin labels are pushed apart
    only where thin bands would otherwise collide."""
    ramp = parts(t)
    base = np.zeros_like(x)
    bounds = []
    for label, v, fitted, k in stack:
        vd = v * c.read
        ax.fill_between(
            x,
            base,
            base + vd,
            fc=t[k] if isinstance(k, str) else ramp[k],
            ec=t["page"],
            lw=1.2,
            label=label,
        )
        bounds.append(
            (label, float(base[-1]), float(base[-1] + vd[-1]), float(vd[-1]), fitted, k)
        )
        if inband_writes and k == 1:
            short = label.removeprefix("cache write of ").removeprefix("the ")
            ax.text(
                28_000,
                float(base[0] + vd[0] / 2),
                f"{short} (${vd[0]:.2f})",
                va="center",
                ha="left",
                fontsize=8.8,
                color=t["ink"],
                parse_math=False,
            )
        base = base + vd

    # Build the right-margin phase items, collapsing all `k == 1` cache-write bands into one bracket.
    items = []
    write_group = [b for b in bounds if b[5] == 1]
    write_added = False
    for label, y0, y1, vd, fitted, k in bounds:
        if k == 1:
            if write_added:
                continue
            write_added = True
            lo = write_group[0][1]
            hi = write_group[-1][2]
            total_w = sum(b[3] for b in write_group)
            text = (
                f"post-compaction\ncache write (${total_w:.2f})"
                if inband_writes
                else f"post-compaction cache write (${total_w:.2f})"
            )
            items.append((text, (lo + hi) / 2, True, (lo, hi)))
        elif k == 0:
            items.append(
                (f"compaction output (${vd:.2f})", (y0 + y1) / 2, fitted, None)
            )
        elif k == 2:
            items.append(("pre-compaction cache read", (y0 + y1) / 2, fitted, None))
        else:
            items.append((label, (y0 + y1) / 2, fitted, None))

    ys = [mid for _, mid, _, _ in items]
    gap = 0.1 * cap
    for i in range(1, len(ys)):
        ys[i] = max(ys[i], ys[i - 1] + gap)
    ys[-1] = min(ys[-1], cap - gap / 2)
    for i in range(len(ys) - 2, -1, -1):
        ys[i] = min(ys[i], ys[i + 1] - gap)

    bx0, bx1 = fit.AUTO + 14_000, fit.AUTO + 28_000
    for (text, mid_y, fitted, span), y in zip(items, ys, strict=True):
        color = t["fit"] if fitted else t["ink"]
        if span is not None:
            pad = min(0.012 * cap, 0.08 * (span[1] - span[0]))
            ax.plot(
                [bx0, bx1, bx1, bx0],
                [span[0] + pad, span[0] + pad, span[1] - pad, span[1] - pad],
                color=color,
                lw=1.1,
                clip_on=False,
            )
        moved = abs(y - mid_y) > 0.02 * cap
        if moved:
            lead = (
                (bx1, bx1 + 14_000)
                if span is not None
                else (fit.AUTO + 6_000, fit.AUTO + 30_000)
            )
            ax.plot(lead, [mid_y, y], color=t["muted"], lw=0.8, clip_on=False)
            tx = lead[1] + 8_000
        else:
            tx = bx1 + 14_000
        ax.text(
            tx,
            y,
            text,
            va="center",
            ha="left",
            fontsize=9,
            color=color,
            linespacing=1.22,
            parse_math=False,
            clip_on=False,
        )
    ax.set_xlim(0, fit.AUTO)
    ax.set_ylim(0, cap)
    ax.set_yticks(np.arange(0, cap, step))
    ax.yaxis.set_major_formatter(DollarFormatter())


def inputs(out, p, c, parts):
    """What a compaction costs by part while the cache holds the context, against the context x.
    Parts that come from the sessions' fitted parameters are named in the fit colour. Returns each
    part's cost in dollars, and the total, at K and 700k."""
    _, _, F0 = fit.terms(p, c)
    # Every part is linear in x, so the ends draw the same bands as any finer grid; K and 700k are
    # where the figures below are read.
    x = np.unique([1_000, p.K, 700_000, fit.AUTO])
    compaction = compaction_parts(x, p, c, parts)
    assert np.allclose(sum(v for _, v, _, _ in compaction), x + F0)
    figures = {
        "compaction_usd": {
            at: {
                **{k: val[j] * c.read for k, val, _, _ in compaction},
                "total": sum(val[j] for _, val, _, _ in compaction) * c.read,
            }
            for at, j in (
                ("K", np.abs(x - p.K).argmin()),
                ("700k", np.abs(x - 700_000).argmin()),
            )
        }
    }

    for theme, t in THEMES.items():
        fig, ax = plt.subplots(figsize=(9, 2.8))
        style(ax, t)
        bands(ax, x, compaction, 1.3, 0.4, t, c, inband_writes=True)
        ax.xaxis.set_major_formatter(tokens)
        ax.set_xticks([0, 200_000, 400_000, 600_000, 800_000])
        ax.set_xlabel(
            "Context before the compaction (tokens)",
            color=t["muted"],
            fontsize=10,
        )
        axis_name(
            ax,
            "Cost per compaction with the cache warm ($, Opus 5.5, 1-hour cache)",
            t,
        )
        header_note(
            ax,
            "parts named in orange are fitted to my sessions",
            t,
            color=t["fit"],
        )
        save(fig, out / f"model-inputs-{theme}.svg")
    return figures


def payback(out, p, c):
    """How many later requests a compaction takes to offset its cost, against the context x it compacts:
    its cost, x + F0 cached reads, over what each later request saves, h (x - K), with every request
    alike (β = 0). Each later request reads x - K less, so the curve rises without bound as x falls to
    K, which a line marks. Dots mark the three sizes the cost model's Costs section names. Returns, for each
    size the docs name, the requests a compaction there takes to offset its cost, what it costs, how much
    less each later request reads, and how many requests the context takes to grow back."""
    _, _, F0 = fit.terms(p, c)
    X = np.arange(p.K + 1_000, fit.AUTO + 1, 1_000.0)
    N = fit.payback(p, c, X)
    marks = (200_000, 400_000, 700_000)
    sizes = (200_000, 250_000, 300_000, 400_000, 500_000, 600_000, 700_000)
    each = {x: int(np.ceil(fit.payback(p, c, x))) for x in sizes}
    figures = {
        tokens(x): {
            "requests": each[x],
            "compaction_usd": (x + F0) * c.read,
            "reads_less": x - p.K,
            "grows_back_in": (x - p.K) / p.g,
        }
        for x in sizes
    }
    top = 100
    for theme, t in THEMES.items():
        fig, ax = plt.subplots(figsize=(9, 3))
        style(ax, t)
        ax.axvline(p.K, color=t["grid"], lw=1.2, zorder=1)
        ax.text(
            p.K + 12_000,
            3,
            f"{tokens(p.K)}, the context after a compaction",
            ha="left",
            va="bottom",
            fontsize=9,
            color=t["muted"],
        )
        ax.plot(X, N, color=t["ink"], lw=2, zorder=2)
        for x in marks:
            ax.plot(
                [x],
                [each[x]],
                "o",
                ms=7,
                mfc=t["ink"],
                mec=t["page"],
                mew=1.5,
                zorder=3,
            )
            ax.text(
                x + 14_000,
                each[x] + 4,
                f"{each[x]} requests at {tokens(x)},\neach reading "
                f"{tokens(x - p.K)} less",
                ha="left",
                va="bottom",
                fontsize=9,
                color=t["ink"],
            )
        ax.set_xlim(0, fit.AUTO)
        ax.set_ylim(0, top)
        ax.xaxis.set_major_formatter(tokens)
        ax.set_xticks([0, 250_000, 500_000, 750_000])
        ax.set_yticks([0, 25, 50, 75, 100])
        ax.set_xlabel(
            "Context compacted at a turn end (tokens)", color=t["muted"], fontsize=10
        )
        axis_name(ax, "Later requests to offset the compaction cost", t)
        header_note(ax, "cost per request only · warm cache", t)
        save(fig, out / f"model-payback-{theme}.svg")
    return figures


def lapse(out, p, c, parts):
    """What a compaction costs after the prompt cache lapses, as in a session left idle past the cache's
    lifetime, by part, in the form of inputs. The compaction request first writes all of
    the context but the shared prefix P to the cache, so on top of F(x)'s parts it costs what a lapse adds
    to any request, the cache write of the context, (w - 1)(x - P) reads. Returns, at each size it
    marks, the compaction's cost while the cache holds the context and after it lapses, and how many
    tokens may follow the first part of a context that is dropped in place of compacting it, such as old
    tool results, before the next request's cache write of them costs as much as the compaction."""
    marks = (200_000, 500_000, fit.AUTO)
    x = np.unique([1_000, p.P, p.K, *marks, fit.AUTO])
    held = compaction_parts(x, p, c, parts)
    lapse_write = (c.write - 1) * np.maximum(x - p.P, 0)
    stack = [
        *held[:-1],
        ("cold write of expired context", lapse_write, True, "lapse"),
        held[-1],
    ]
    _, _, F0 = fit.terms(p, c)
    after = x > p.P
    total = sum(v for _, v, _, _ in stack)
    assert np.allclose(total[after], (p.P + c.write * (x - p.P) + F0)[after])
    figures = {}
    for v in marks:
        j = np.abs(x - v).argmin()
        figures[tokens(v)] = {
            "warm_usd": (total[j] - lapse_write[j]) * c.read,
            "lapsed_usd": total[j] * c.read,
            "drop_break_even": (v + F0) / (c.write - 1),
        }
    for theme, t in THEMES.items():
        fig, ax = plt.subplots(figsize=(9, 2.8))
        style(ax, t)
        bands(ax, x, stack, 9, 2, t, c)
        ax.xaxis.set_major_formatter(tokens)
        ax.set_xticks([0, 200_000, 400_000, 600_000, 800_000])
        ax.set_xlabel(
            "Context before the compaction (tokens)", color=t["muted"], fontsize=10
        )
        axis_name(
            ax,
            "Cost per compaction after the cache expires ($, Opus 5.5, 1-hour cache)",
            t,
        )
        header_note(
            ax,
            "parts named in orange are fitted to my sessions",
            t,
            color=t["fit"],
        )
        save(fig, out / f"model-lapse-{theme}.svg")
    return figures


# The β whose value of keeping an idle session's context the idle chart draws.
IDLE_BETAS = (0, 0.25, fit.BASE, 1)


def idle(out, p, c):
    """The model of an idle session as a two-panel stacked twin of `beta_threshold`, sharing the
    context x-axis (`0` to `fit.AUTO`). Top: what compacting an idle session gives up at each of
    `IDLE_BETAS` (`fit.gives_up`, in dollars) against the expected cost of a cold write if the
    session keeps its context (`ℓ (w - 1)(x - P)`), with dotted vertical drop lines from each
    crossing where a β curve falls below the green line. Bottom: the resulting idle β threshold
    (`fit.idle_beta`) shaded in sparkjoy pink (`COMPACT`) vs. `KEEP CONTEXT`, alongside the active
    turn-end threshold (`fit.beta_below`) as a dashed reference line so the active-to-idle shift reads
    at a glance. Returns the crossings, by β."""
    x_all = np.append(np.arange(p.K, fit.AUTO, 4_000.0), fit.AUTO)
    risk = lambda v: fit.idle_cache_write(p, c, v) * c.read
    worth = {
        b: np.array([fit.gives_up(p, c, v, b, window=fit.AUTO) for v in x_all]) * c.read
        for b in IDLE_BETAS
    }
    start = {b: fit.idle_compacts_from(p, c, b, window=fit.AUTO) for b in IDLE_BETAS}
    peak_i = int(np.argmax(worth[1]))
    peak_x, peak_usd = float(x_all[peak_i]), float(worth[1][peak_i])

    x_idle = fit.idle_start(p, c, window=fit.AUTO)
    xs_idle = np.unique(
        np.concatenate(
            [
                np.arange(x_idle, 220_000, 1_000.0),
                np.arange(220_000, fit.AUTO, 5_000.0),
                [fit.AUTO - 2_000.0],
            ]
        )
    )
    bs_idle = np.array([fit.idle_beta(p, c, v, window=fit.AUTO) for v in xs_idle])

    x0_turn = fit.asks_from(p, c, window=fit.AUTO)
    xs_turn = np.append(np.arange(x0_turn, fit.AUTO, 4_000.0), fit.AUTO - 2_000.0)
    bs_turn = np.array([fit.beta_below(p, c, v, window=fit.AUTO) for v in xs_turn])

    ytop = 1.55
    xs_fill = np.append(xs_idle, fit.AUTO)
    bs_fill = np.append(np.minimum(bs_idle, ytop), ytop)
    top_cap = 1.1 * max(
        float(risk(fit.AUTO)), *(float(w.max()) for w in worth.values())
    )

    for theme, t in THEMES.items():
        fig, (top, low) = plt.subplots(
            2,
            1,
            figsize=(9, 6.2),
            sharex=True,
            gridspec_kw={"height_ratios": (1.10, 1.10), "hspace": 0.32},
        )
        # Top panel: dollar crossings with drop lines down to the bottom spine.
        style(top, t)
        top.plot(x_all, risk(x_all), color=t["cost"], lw=2.2, zorder=4)
        for b in IDLE_BETAS:
            color = shade(t, b)
            top.plot(
                x_all,
                worth[b],
                color=color,
                lw=2.6 if b == fit.BASE else 1.6,
                zorder=3,
            )
            if start[b] < np.inf:
                yr = float(risk(start[b]))
                top.vlines(
                    start[b], 0, yr, color=color, lw=1.2, ls=":", alpha=0.85, zorder=2
                )
                top.plot(
                    [start[b]],
                    [yr],
                    "o",
                    ms=7,
                    mfc=color,
                    mec=t["page"],
                    mew=1.6,
                    zorder=5,
                )
        top.text(
            310_000,
            1.08,
            "expected cold-write cost",
            ha="left",
            va="top",
            fontsize=8.8,
            color=cost_ink(t, theme),
        )
        top.text(
            peak_x,
            peak_usd + 0.14,
            f"β = 1 (gives up ${peak_usd:.2f} at {tokens(peak_x)})",
            ha="center",
            va="bottom",
            fontsize=8.8,
            color=t["ink"],
            parse_math=False,
        )
        top.text(
            240_000,
            0.36,
            "β = 0, 0.25, 0.5",
            ha="left",
            va="bottom",
            fontsize=8.5,
            color=t["muted"],
        )
        top.set_ylim(0, top_cap)
        top.set_yticks([0, 1, 2, 3, 4])
        top.yaxis.set_major_formatter(DollarFormatter())
        axis_name(top, "What compacting gives up vs. cold-write cost ($)", t)
        header_note(
            top, "each dot marks where a β curve drops below the cold-write line", t
        )

        # Bottom panel: idle β threshold with active turn-end threshold dashed underneath.
        style(low, t)
        low.fill_between(
            xs_fill,
            0,
            bs_fill,
            color=tint(t["with"], t["page"], 0.09 if theme == "light" else 0.14),
            lw=0,
            zorder=1,
        )
        low.plot(xs_idle, bs_idle, color=t["ink"], lw=2.2, zorder=3)
        low.plot(xs_turn, bs_turn, color=t["muted"], lw=1.4, ls="--", zorder=2.5)
        low.text(
            955_000,
            0.69,
            "active turn-end threshold",
            ha="right",
            va="top",
            fontsize=8.5,
            color=t["muted"],
        )
        for b in IDLE_BETAS:
            if start[b] >= np.inf:
                continue
            color = shade(t, b)
            low.vlines(
                start[b], b, ytop, color=color, lw=1.2, ls=":", alpha=0.85, zorder=2
            )
            low.plot(
                [start[b]],
                [b],
                "o",
                ms=7,
                mfc=color,
                mec=t["page"],
                mew=1.6,
                zorder=5,
                clip_on=False,
            )
        low.text(
            start[0] - 12_000,
            0.04,
            f"{tokens(start[0])}: β = 0",
            ha="right",
            va="bottom",
            fontsize=8.5,
            color=t["ink"],
        )
        low.annotate(
            f"{tokens(start[fit.BASE])}: β = {fit.BASE:.2f}\n(base case)",
            (start[fit.BASE], fit.BASE),
            xytext=(start[fit.BASE] + 35_000, fit.BASE - 0.02),
            ha="left",
            va="center",
            fontsize=8.5,
            color=t["ink"],
            linespacing=1.18,
            arrowprops={"arrowstyle": "-", "color": t["muted"], "lw": 0.7},
        )
        low.text(
            start[1] + 14_000,
            0.94,
            f"{tokens(start[1])}: β = 1",
            ha="left",
            va="top",
            fontsize=8.5,
            color=t["ink"],
        )
        compact_style, keep_style = _badge_styles(t, theme)
        low.text(540_000, 0.35, "COMPACT", **compact_style)
        low.text(350_000, 1.24, "KEEP CONTEXT", **keep_style)
        low.set_xlim(0, fit.AUTO)
        low.set_ylim(0, ytop)
        low.xaxis.set_major_formatter(tokens)
        low.set_xticks([0, 250_000, 500_000, 750_000])
        low.set_yticks([0, 0.25, 0.5, 0.75, 1, 1.25, 1.5])
        low.yaxis.set_major_formatter(lambda v, _: f"{v:g}")
        low.set_xlabel(
            "Context when the session goes idle (tokens)", color=t["muted"], fontsize=10
        )
        axis_name(low, "Idle β threshold: compact when the task's β is below this", t)
        header_note(low, "1-hour cache", t)
        save(fig, out / f"model-idle-{theme}.svg")
    return {f"beta_{b:g}": start[b] if start[b] < np.inf else None for b in IDLE_BETAS}


def average(out, p, c):
    """Why the minimum cost per request sits where it does when every request counts as equal: against
    the compaction threshold, a request's cost averaged over the cycle (its share of the compaction
    included) and the marginal cost of one more request before compacting. The average is least where
    they cross, which a dot marks."""
    X, A = fit.curve(
        p, c, 0
    )  # with every request alike, cost per unit of effectiveness is cost per request
    M = fit.marginal_cost(p, c, X)
    j = A.argmin()
    cross = np.abs(M - A)[: len(X) - 1].argmin()
    best = fit.points(p, c)[1]
    # Exactly, as the cycles chart computes it, rather than off the 1k grid.
    least = fit.per_unit(p, c, best, 0)
    default = fit.per_unit(p, c, fit.AUTO, 0)  # the full window, compacting at its end
    figures = {
        "least_at": X[j],
        "least_usd": A[j] * c.read,
        "marginal_crosses_at": X[cross],
        "full_window_usd": default * c.read,
    }

    for theme, t in THEMES.items():
        fig, ax = plt.subplots(figsize=(9, 3.4))
        style(ax, t)
        A_usd, M_usd = A * c.read, M * c.read
        least_usd, default_usd = least * c.read, default * c.read
        ax.axvline(p.K, color=t["grid"], lw=1.2, zorder=1)
        ax.text(
            p.K + 12_000,
            0.008,
            f"{tokens(p.K)}, the context after a compaction",
            ha="left",
            va="bottom",
            fontsize=9,
            color=t["muted"],
        )
        ax.plot(X, A_usd, color=t["cost"], lw=2.2)
        ax.plot(X, M_usd, color=t["muted"], lw=1.6)
        label_ends(
            ax,
            [
                (M_usd[-1], "marginal cost", t["ink"]),
                (A_usd[-1], "average cost", t["ink"]),
            ],
            gap=0.018,
        )
        ax.plot(
            [best],
            [least_usd],
            "o",
            ms=7,
            mfc=t["cost"],
            mec=t["page"],
            mew=1.5,
            zorder=3,
        )
        ax.text(
            best + 18_000,
            least_usd - 0.014,
            f"lowest cost per request: {tokens(best)} (${least_usd:.3f})",
            ha="left",
            va="top",
            fontsize=9,
            color=t["ink"],
        )
        # Unclipped, so the dot on the plot's right edge draws whole.
        ax.plot(
            [fit.AUTO],
            [default_usd],
            "o",
            ms=6,
            mfc=t["page"],
            mec=t["cost"],
            mew=1.5,
            zorder=3,
            clip_on=False,
        )
        ax.text(
            fit.AUTO - 10_000,
            default_usd - 0.020,
            f"full window: {tokens(fit.AUTO)}\n(${default_usd:.3f} per request)",
            ha="right",
            va="top",
            fontsize=9,
            color=t["ink"],
        )
        ax.set_xlim(0, fit.AUTO)
        ax.xaxis.set_major_formatter(tokens)
        ax.set_xticks([0, 200_000, 400_000, 600_000, 800_000])
        ax.set_ylim(0, 0.28)
        ax.set_yticks([0, 0.10, 0.20])
        ax.yaxis.set_major_formatter(DollarFormatter())
        ax.set_xlabel("Compaction threshold (tokens)", color=t["muted"], fontsize=10)
        axis_name(ax, "Cost per request ($)", t)
        header_note(
            ax,
            "cost per request only · Opus 5.5, 1-hour cache",
            t,
        )
        save(fig, out / f"model-average-{theme}.svg")
    return figures


def effectiveness_curve(out):
    """A request's effectiveness against its context, (x / 1M)^β, at the base case and at the β the
    sensitivity chart takes it to (halved and doubled), with β = 0 for reference, each curve named beside it.
    The base case is marked by its thicker line alone: "the base case" fits beside its curve nowhere that the
    curve below leaves clear."""
    x = np.linspace(0, fit.WINDOW, 1_000)
    betas = (0, fit.BASE / 2, fit.BASE, fit.BASE * 2)
    for theme, t in THEMES.items():
        fig, ax = plt.subplots(figsize=(9, 3.8))
        style(ax, t)
        for b in betas:
            color = shade(t, b)
            base = b == fit.BASE
            # Unclipped: each curve starts on the plot's left edge, where clipping would halve its line.
            # Draw β = 0 rising from (0, 0) to (0, 1) so all four curves fan out from the origin as β → 0⁺.
            xs = np.concatenate(([0.0], x)) if b == 0 else x
            ys = np.concatenate(([0.0], fit.eta(x, b))) if b == 0 else fit.eta(x, b)
            ax.plot(
                xs,
                ys,
                color=color,
                lw=2.6 if base else 1.6,
                clip_on=False,
                zorder=3 if base else 2,
            )
            # Each name below its curve at 164k, the base case's at 240k, where no other curve crosses it.
            pos_x = 240_000 if b == fit.BASE else 164_000
            note = {
                0: "β = 0 (extra context adds nothing)",
                fit.BASE: f"β = {b:g} (base case)",
                1: "β = 1 (scales linearly)",
            }.get(b, f"β = {b:g}")
            ax.text(
                pos_x,
                float(fit.eta(pos_x - 14_000, b)) - 0.03,
                note,
                ha="left",
                va="top",
                fontsize=9,
                color=t["ink"],
            )
        ax.set_xlim(0, fit.WINDOW)
        ax.xaxis.set_major_formatter(tokens)
        ax.set_xticks([0, 250_000, 500_000, 750_000, 1_000_000])
        ax.yaxis.set_major_formatter(percent)
        ax.set_yticks([0, 0.25, 0.5, 0.75, 1])
        ax.set_ylim(0, 1.04)
        ax.set_xlabel("Context (tokens)", color=t["muted"], fontsize=10)
        axis_name(ax, "Request effectiveness relative to 1M context", t)
        header_note(ax, r"doubling context multiplies effectiveness by $2^\beta$", t)
        save(fig, out / f"model-effectiveness-{theme}.svg")


COST_BETAS = (0, fit.BASE / 2, fit.BASE, fit.BASE * 2)


def _draw_cost_ratio(ax, p, c, t, theme, *, drop_lines=False):
    """Draw the cost-per-effectiveness curves (relative to the full window) for COST_BETAS, marking
    each interior minimum with a dot and optional vertical drop line to the bottom spine. Shared by
    `cost_curve` and `beta_threshold` so the two charts stay in step. Returns `(b, best, least)` for
    each β whose minimum lies short of `fit.AUTO`."""
    minima = []
    # Pad at zorder 1.5 masks zorder-1 vertical reference/drop lines behind a label without ever
    # covering zorder-2+ curves.
    halo = {"facecolor": t["page"], "edgecolor": "none", "pad": 1.2}
    for b in COST_BETAS:
        color = shade(t, b)
        base = b == fit.BASE
        X, J = fit.curve(p, c, b)
        y = J / J[-1]
        ax.plot(X, y, color=color, lw=2.6 if base else 1.6, zorder=3 if base else 2)
        best = fit.steady(p, c, b)
        if best >= fit.AUTO:
            x_lbl = 600_000
            ax.text(
                x_lbl,
                float(np.interp(x_lbl, X, y)) + 0.03,
                f"β = {b:g}",
                ha="left",
                va="bottom",
                fontsize=9,
                color=t["ink"],
            )
            continue
        least = float(J[X >= best][0] / J[-1])
        minima.append((b, best, least))
        if drop_lines:
            ax.vlines(
                best, 0.4, least, color=color, lw=1.2, ls=":", alpha=0.85, zorder=1
            )
        ax.plot(
            [best],
            [least],
            "o",
            ms=6.5,
            mfc=color,
            mec=t["page"],
            mew=1.5,
            zorder=4,
        )
        if base:
            ax.text(
                best + 10_000,
                least + 0.04,
                f"β = {b:g}, base case ({tokens(best)})",
                ha="left",
                va="bottom",
                fontsize=9,
                color=t["ink"],
            )
        elif b == 0:
            ax.text(
                best - 14_000,
                least - 0.045,
                f"β = {b:g} ({tokens(best)})",
                ha="right",
                va="top",
                fontsize=9,
                color=t["ink"],
            )
        else:
            ax.text(
                best + 14_000,
                least - 0.015,
                f"β = {b:g} ({tokens(best)})",
                ha="left",
                va="top",
                fontsize=9,
                color=t["ink"],
                bbox=halo,
                zorder=1.5,
            )
    ax.set_xlim(0, fit.AUTO)
    ax.set_ylim(0.4, 1.3)
    ax.set_yticks([0.4, 0.6, 0.8, 1, 1.2])
    ax.yaxis.set_major_formatter(percent)
    axis_name(
        ax,
        [
            ("Ratio: ", t["muted"], "normal"),
            ("average cost", cost_ink(t, theme), "bold"),
            (" / ", t["muted"], "normal"),
            ("average effectiveness", shade(t, 0.8), "bold"),
            (", relative to the full window", t["muted"], "normal"),
        ],
        t,
    )
    efficiency_badge(
        ax, 770_000, 0.52, (752_000, 0.556), (752_000, 0.484), t, theme, zorder=4
    )
    return minima


def beta_threshold(out, p, c):
    """The turn-end β threshold β*(x) against the context x: the largest β for which compacting at x
    costs no more per unit of work than any later compaction up to the end of the 1M window
    (`fit.beta_below`). Stacked directly beneath the cost-per-effectiveness curves (`_draw_cost_ratio`)
    on a shared x-axis, with vertical dotted drop lines showing that β*(x) is those curves' minima
    joined together, with β = 1 above the threshold across the whole window. Below X*(0), sparkjoy
    doesn't ask. Returns the marked thresholds."""
    x0 = fit.asks_from(p, c)
    xs = np.append(np.arange(x0, fit.AUTO, 2_000.0), fit.AUTO)
    bs = np.array([fit.beta_below(p, c, v) for v in xs])
    x_base = fit.steady(p, c, fit.BASE)
    b_base, b_500, b_auto = (
        fit.beta_below(p, c, v) for v in (x_base, 500_000, fit.AUTO)
    )

    for theme, t in THEMES.items():
        fig, (top, low) = plt.subplots(
            2,
            1,
            figsize=(9, 6.2),
            sharex=True,
            gridspec_kw={"height_ratios": (1.15, 1.05), "hspace": 0.30},
        )
        style(top, t)
        minima = _draw_cost_ratio(top, p, c, t, theme, drop_lines=True)
        header_note(top, "each dot marks a curve's minimum", t)

        # Bottom panel: the minima joined into the turn-end β threshold.
        style(low, t)
        low.fill_between(
            xs,
            0,
            bs,
            color=tint(t["with"], t["page"], 0.09 if theme == "light" else 0.14),
            lw=0,
            zorder=1,
        )
        low.plot(xs, bs, color=t["ink"], lw=2.2, zorder=3, clip_on=False)
        for b, best, _ in minima:
            color = shade(t, b)
            low.vlines(best, b, 1.06, color=color, lw=1.2, ls=":", alpha=0.85, zorder=2)
            low.plot(
                [best],
                [b],
                "o",
                ms=7,
                mfc=color,
                mec=t["page"],
                mew=1.6,
                zorder=5,
                clip_on=False,
            )
        for xm, ym in ((500_000, b_500), (fit.AUTO, b_auto)):
            low.plot(
                [xm],
                [ym],
                "o",
                ms=6.5,
                mfc=t["ink"],
                mec=t["page"],
                mew=1.5,
                zorder=5,
                clip_on=False,
            )
        low.annotate(
            f"{tokens(minima[1][1])}: β = {minima[1][0]:.2f}",
            (minima[1][1], minima[1][0]),
            xytext=(12, -5),
            textcoords="offset points",
            ha="left",
            va="top",
            fontsize=8.8,
            color=t["ink"],
        )
        low.annotate(
            f"{tokens(x_base)}: β = {b_base:.2f}",
            (x_base, b_base),
            xytext=(12, -5),
            textcoords="offset points",
            ha="left",
            va="top",
            fontsize=8.8,
            color=t["ink"],
        )
        low.annotate(
            f"500k: β = {b_500:.2f}",
            (500_000, b_500),
            xytext=(0, 10),
            textcoords="offset points",
            ha="center",
            va="bottom",
            fontsize=8.8,
            color=t["ink"],
        )
        low.annotate(
            f"{tokens(fit.AUTO)}: β = {b_auto:.2f}\n(end of window)",
            (fit.AUTO, b_auto),
            xytext=(-10, -12),
            textcoords="offset points",
            ha="right",
            va="top",
            fontsize=8.8,
            color=t["ink"],
        )
        compact_style, keep_style = _badge_styles(t, theme)
        low.text(685_000, 0.27, "COMPACT", **compact_style)
        low.text(685_000, 0.90, "KEEP CONTEXT", **keep_style)
        low.set_xlim(0, fit.AUTO)
        low.set_ylim(0, 1.06)
        low.xaxis.set_major_formatter(tokens)
        low.set_xticks([0, 250_000, 500_000, 750_000])
        low.set_yticks([0, 0.25, 0.5, 0.75, 1])
        low.yaxis.set_major_formatter(lambda v, _: f"{v:g}")
        low.set_xlabel("Context at a turn end (tokens)", color=t["muted"], fontsize=10)
        axis_name(low, "Compact when the task's β is below this", t)
        header_note(low, "those minima joined into a β threshold", t)
        save(fig, out / f"model-beta-threshold-{theme}.svg")
    return {
        tokens(x0): 0.0,
        tokens(x_base): round(b_base, 2),
        "500k": round(b_500, 2),
        tokens(fit.AUTO): round(b_auto, 2),
    }


def cost_curve(out, p, c):
    """The steady state's cost per unit of effectiveness against the compaction threshold, relative to the full
    window, at the β the effectiveness chart draws, the base case thicker, under the two averages it is
    the ratio of, on one panel and relative to the full window too: a request's mean cost over a cycle, its
    share of the compaction included, which no β changes, and its mean effectiveness, at each β. Dividing
    both by the full window compares an average with an average, and puts the cost line below a β's line
    wherever compacting there costs less per unit than the full window. A dot marks the lowest point of
    each β's cost per unit (fit.steady), labelled with its β and threshold. Returns, relative to the
    full window, the cost's lowest point, and for each β the effectiveness at K, the threshold from which the cost line is below the effectiveness line, and
    the lowest cost per unit, or None where no threshold short of fit.AUTO costs less per unit than
    compacting at fit.AUTO."""
    betas = COST_BETAS
    X, A = fit.curve(p, c, 0)
    cost = A / A[-1]
    figures = {"cost_least": {"at": X[cost.argmin()], "relative": cost.min()}}
    for b in betas:
        mean = fit.cycle(p, c, X, b)[1] / (X - p.K)
        below = cost[:-1] < (mean / mean[-1])[:-1]
        Xb, J = fit.curve(p, c, b)
        best = fit.steady(p, c, b)
        figures[f"beta_{b:g}"] = {
            "effectiveness_at_K": mean[0] / mean[-1],
            "cost_below_from": X[np.argmax(below)] if below.any() else np.inf,
            "least": None
            if best >= fit.AUTO
            else {"at": best, "relative": J[Xb >= best][0] / J[-1]},
        }
    for theme, t in THEMES.items():
        fig, (top, low) = plt.subplots(
            2,
            1,
            figsize=(9, 6.8),
            sharex=True,
            gridspec_kw={"height_ratios": (1.3, 1.4), "hspace": 0.3},
        )
        default_line = tint(
            t["full_window"], t["page"], 0.55 if theme == "light" else 0.50
        )
        default_label = tint(
            t["full_window"], t["ink"], 0.82 if theme == "light" else 0.85
        )
        for ax in (top, low):
            style(ax, t)
            ax.axvline(fit.DEFAULT, color=default_line, lw=1.1, ls="--", zorder=1)

        # A request's mean effectiveness at each β, the cycle's effectiveness over its requests, and its mean
        # cost, the same at every β, each relative to the full window.
        halo = {"facecolor": t["page"], "edgecolor": "none", "pad": 1.2}
        for b in betas:
            base = b == fit.BASE
            mean = fit.cycle(p, c, X, b)[1] / (X - p.K)
            top.plot(
                X,
                mean / mean[-1],
                color=shade(t, b),
                lw=2.6 if base else 1.6,
                zorder=3 if base else 2,
            )
            # Each name left of its line's start, where the lines are furthest apart; they all end at 100%.
            top.text(
                X[0] - 10_000,
                float(mean[0] / mean[-1]),
                f"β = {b:g}",
                ha="right",
                va="center",
                fontsize=9,
                color=t["ink"],
            )
        top.text(
            X[0] - 10_000,
            1.18,
            "average\neffectiveness",
            ha="right",
            va="center",
            fontsize=8.5,
            fontweight="bold",
            color=shade(t, 0.8),
            linespacing=1.18,
            bbox=halo,
            zorder=2,
        )
        top.plot(X, A / A[-1], color=t["cost"], lw=2.6, zorder=4)
        # The name right of the cost line's steep fall, level with the effectiveness header.
        top.text(
            172_000,
            1.18,
            "average cost\nover cycle",
            ha="left",
            va="center",
            fontsize=8.5,
            fontweight="bold",
            color=cost_ink(t, theme),
            linespacing=1.18,
            bbox=halo,
            zorder=2,
        )
        top.yaxis.set_major_formatter(percent)
        top.set_ylim(0, 1.32)
        top.set_yticks([0, 0.25, 0.5, 0.75, 1, 1.25])
        axis_name(
            top,
            "Cycle averages per request, relative to the full window",
            t,
        )
        header_note(top, "averaged over each compaction cycle", t)

        # Their ratio, relative to the full window.
        _draw_cost_ratio(low, p, c, t, theme)
        low.text(
            fit.DEFAULT + 12_000,
            0.43,
            f"Claude Code 400k default ({tokens(fit.DEFAULT)})",
            ha="left",
            va="bottom",
            fontsize=9,
            color=default_label,
        )
        low.xaxis.set_major_formatter(tokens)
        low.set_xticks([0, 200_000, 400_000, 600_000, 800_000])
        low.set_xlabel("Compaction threshold (tokens)", color=t["muted"], fontsize=10)
        header_note(low, "β: how much extra context helps", t)
        save(fig, out / f"model-cost-{theme}.svg")
    return figures


def sensitivity(out, p, c, boot):
    """How far the most efficient threshold moves at the base case for β when each parameter measured in the
    sessions is half or twice its value, and across its 90% interval over `boot`, the sessions resampled,
    and when β is half or twice the base case (fit.sensitivity), with a line at the most efficient threshold
    with every parameter as measured. β, which isn't measured, has no interval. Each bar is labelled for a reader to
    point at."""
    b = fit.BASE
    names = {
        "K": f"context after a compaction ({tokens(p.K)})",
        "g": f"growth of the context per request ({p.g / 1e3:.1f}k)",
        "P": f"size of the system prompt and tools ({p.P / 1e3:.1f}k)",
        "h": f"cost per request of a token in the context ({p.h:.2f} cached reads; the {p.h - 1:.2f} over one read halved and doubled)",
        "N": f"output of the compaction request ({p.N / 1e3:.1f}k)",
        "β": f"how much extra context helps ({b:g}, not measured)",
    }
    symbols = {**fit.MEASURED, "β": "β"}
    rows = fit.sensitivity(p, c, boot, b)
    base = fit.steady(p, c, b)
    # The measured parameters from the bottom up by how far halving and doubling them moves the point, then β.
    order = [*sorted(fit.MEASURED, key=lambda f: abs(rows[f][1] - rows[f][0])), "β"]
    labels = {
        f"sens-{f}": f"{symbols[f]}, {names[f]}: {tokens(rows[f][0])} at half, {tokens(rows[f][1])} at twice"
        + (
            ""
            if rows[f][2] is None
            else f", {tokens(rows[f][2][0])}–{tokens(rows[f][2][1])} across its 90% interval"
        )
        for f in order
    }

    for theme, t in THEMES.items():
        # Each bar's name sits above it rather than as a tick label beside it, so the drawing is no wider
        # than the plot and its text keeps the size of the other charts' where the doc scales it to the column.
        fig, ax = plt.subplots(figsize=(9, 4.6))
        style(ax, t)
        ax.grid(False)
        ax.grid(axis="x", color=t["grid"], lw=0.8)
        # The bars in the base case's blue, the colour the effectiveness and cost charts give it; the line
        # at the measured point a tint of it, so the names it passes stay legible.
        ink = shade(t, b)
        ax.axvline(base, color=tint(ink, t["page"], 0.6), lw=1, zorder=1)
        ax.text(
            base + 8_000,
            len(order) - 0.3,
            f"{tokens(base)}, with every parameter as measured",
            ha="left",
            va="bottom",
            fontsize=9,
            color=t["ink"],
        )
        for y, f in enumerate(order):
            lo, hi, ends = rows[f]
            # Measured parameters' names in the fit colour; β's in ink, since it is assumed. The line at the
            # measured point is a tint light enough to pass behind a name.
            ax.text(
                0,
                y + 0.24,
                f"{symbols[f]}, {names[f]}",
                transform=ax.get_yaxis_transform(),
                ha="left",
                va="bottom",
                fontsize=9,
                color=t["fit"] if f in fit.MEASURED else t["ink"],
                zorder=4,
            )
            # A thin line from halved to doubled, thick across the interval.
            ax.plot(
                [lo, hi],
                [y, y],
                color=ink,
                lw=1.6,
                solid_capstyle="butt",
                zorder=2,
                gid=f"sens-{f}",
            )
            if ends is not None:
                ax.plot(ends, [y, y], color=ink, lw=6, solid_capstyle="butt", zorder=2)
            # Unclipped, so a dot on the plot's right edge, at the end of the context window, draws
            # whole.
            ax.plot(
                [lo],
                [y],
                "o",
                ms=6,
                mfc=t["page"],
                mec=ink,
                mew=1.6,
                zorder=3,
                clip_on=False,
            )
            ax.plot(
                [hi],
                [y],
                "o",
                ms=6,
                mfc=ink,
                mec=t["page"],
                mew=1,
                zorder=3,
                clip_on=False,
            )
            ax.text(
                min(lo, hi) - 9_000,
                y,
                tokens(min(lo, hi)),
                ha="right",
                va="center",
                fontsize=9,
                color=t["ink"],
            )
            right = max(lo, hi)
            if right >= fit.AUTO:
                # At the plot's right edge, so named below the line's end rather than beside it.
                ax.text(
                    right,
                    y - 0.2,
                    f"{tokens(right)}, the end of the context window",
                    ha="right",
                    va="top",
                    fontsize=9,
                    color=t["ink"],
                )
            else:
                ax.text(
                    right + 9_000,
                    y,
                    tokens(right),
                    ha="left",
                    va="center",
                    fontsize=9,
                    color=t["ink"],
                )
        ax.set_yticks([])
        ax.set_ylim(-0.4, len(order))
        ax.set_xlim(100_000, fit.AUTO)
        ax.set_xticks(range(200_000, 900_001, 200_000))
        ax.xaxis.set_major_formatter(tokens)
        keys = [
            plt.Line2D(
                [], [], ls="", marker="o", ms=6, mfc=t["page"], mec=ink, mew=1.6
            ),
            plt.Line2D([], [], ls="", marker="o", ms=6, mfc=ink, mec=t["page"], mew=1),
            Patch(color=ink, lw=0),
        ]
        ax.legend(
            keys,
            ["halved", "doubled", "across its 90% interval"],
            frameon=False,
            fontsize=9,
            labelcolor=t["ink"],
            ncol=3,
            loc="lower right",
            bbox_to_anchor=(1, 1.0),
            handletextpad=0.4,
            columnspacing=1.0,
            handlelength=1.2,
        )
        ax.set_xlabel(
            f"Most efficient threshold at β = {b:g} (tokens)",
            color=t["muted"],
            fontsize=10,
        )
        save(fig, out / f"model-sensitivity-{theme}.svg", labels)


def thresholds(out, cost, effectiveness, BT, BX, p, c):
    """The most efficient threshold against β: the steady-state model and the turn-end replay, with 90%
    bands, and a line where sparkjoy starts asking at a turn end. The replay's legend entry takes the
    fit colour, since it is measured in the sessions."""
    bs = np.array(fit.CHART_BETAS)
    X = [fit.steady(p, c, b) for b in bs]
    start = min(fit.asks_from(p, c), fit.AUTO)
    # Never compacting short of the end of the context window is drawn at it.
    T, BT = (np.minimum(v, fit.AUTO) for v in (fit.best(cost, effectiveness)[0], BT))
    for theme, t in THEMES.items():
        fig, ax = plt.subplots(figsize=(9, 3.6))
        style(ax, t)
        ax.axhline(fit.AUTO, color=t["muted"], lw=0.8)
        ax.text(
            bs[0] + 0.01,
            fit.AUTO + 15_000,
            f"{tokens(fit.AUTO)}, the end of the context window",
            ha="left",
            fontsize=9,
            color=t["muted"],
        )
        ax.axvline(fit.BASE, color=t["muted"], lw=0.8)
        ax.text(
            fit.BASE + 0.01,
            60_000,
            f"base case, β = {fit.BASE:g}",
            ha="left",
            fontsize=9,
            color=t["muted"],
        )
        ax.axhline(start, color=t["muted"], lw=0.8)
        ax.text(
            bs[-1],
            start + 15_000,
            f"sparkjoy checks at turn ends from {tokens(start)}",
            ha="right",
            fontsize=9,
            color=t["muted"],
        )
        ax.axhline(fit.DEFAULT, color=t["default"], lw=1.1, ls="--")
        ax.text(
            bs[-1],
            fit.DEFAULT + 15_000,
            f"Claude Code 400k default ({tokens(fit.DEFAULT)})",
            ha="right",
            fontsize=9,
            color=t["default"],
        )
        # The steady state in a grey halfway to the page, so it reads apart from the replay's ink; each
        # band a tint of its line, the lighter line's tinted less so its band still shows.
        for y, band, color, share, label in (
            (
                X,
                BX,
                tint(t["muted"], t["page"], 0.55),
                2.2 * t["band"],
                "steady state, compacting at any request",
            ),
            (
                T,
                BT,
                t["ink"],
                t["band"],
                "replay of the sessions, compacting at turn ends",
            ),
        ):
            lo, hi = np.percentile(band, [5, 95], axis=0)
            ax.fill_between(bs, lo, hi, color=tint(color, t["page"], share), lw=0)
            ax.plot(bs, y, color=color, lw=2, label=label)
        ax.fill_between(
            [],
            [],
            color=tint(t["ink"], t["page"], t["band"]),
            lw=0,
            label="shaded, their 90% intervals",
        )
        ax.set_xlim(bs[0], bs[-1])
        ax.xaxis.set_major_formatter(lambda v, _: f"{v:g}")
        ax.set_ylim(0, 1_050_000)
        ax.yaxis.set_major_formatter(tokens)
        ax.set_yticks([0, 250_000, 500_000, 750_000])
        ax.set_xlabel(
            "β, how much extra context helps (0 = not at all, 1 = linearly)",
            color=t["muted"],
            fontsize=10,
        )
        axis_name(ax, "Most efficient threshold (tokens)", t)
        legend = ax.legend(
            frameon=False,
            fontsize=9,
            labelcolor=t["ink"],
            loc="upper left",
            bbox_to_anchor=(0, 0.88),
        )
        legend.get_texts()[1].set_color(t["fit"])
        save(fig, out / f"model-threshold-{theme}.svg")


def draw(out, p, c, boot, cost, effectiveness, BT, BX, parts):
    """Draw each chart the docstring lists into `out`, and return the figures the doc quotes from them,
    by chart, from the parameters p of the sessions and `boot`, the parameters of each resample of them,
    the prices c, the replay's cost and effectiveness with BT and BX, the most efficient turn-end
    threshold and steady-state threshold of each resample, and `parts`, context.py's measurement."""
    out.mkdir(parents=True, exist_ok=True)
    figures = {
        "cycles": cycles(out, p, c),
        "inputs": inputs(out, p, c, parts),
        "payback": payback(out, p, c),
        "lapse": lapse(out, p, c, parts),
        "average": average(out, p, c),
        "idle": idle(out, p, c),
    }
    effectiveness_curve(out)
    figures["beta_threshold"] = beta_threshold(out, p, c)
    figures["cost"] = cost_curve(out, p, c)
    sensitivity(out, p, c, boot)
    thresholds(out, cost, effectiveness, BT, BX, p, c)
    return figures
