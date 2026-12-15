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

import fit
import numpy as np

FONT = (
    '-apple-system, BlinkMacSystemFont, "Segoe UI", "Helvetica Neue", Arial, sans-serif'
)
WIDTH = 760

# "page" is GitHub's background in each theme. "cost" colours what the charts count in dollars and
# the work-per-dollar efficiency cue. "beta" is an ordinal blue ramp from faint to strong against
# the page for β (>= 3:1 stroke contrast on light, >= 4:1 on dark). "parts" are the tint steps from
# the page toward "cost" for stacked cost bands. "lapse" colours the cold-cache write in crimson-
# terracotta. "with" is sparkjoy's logo pink (lifted on dark to match report.py); "full_window" is
# Anthropic's terracotta; and "default" is blue for Claude Code's 400k default.
THEMES = {
    "light": {
        "page": "#ffffff",
        "ink": "#18181b",
        "muted": "#5c5a54",
        "subtle": "#6e6c64",
        "grid": "#eae8e2",
        "axis": "#bfbcb3",
        "cost": "#247e63",
        "beta": ("#6c96c4", "#4c7eb5", "#2c629c", "#1a4470", "#0e2947"),
        "parts": (0.10, 0.21, 0.56),
        "lapse": "#c45845",
        "band": 0.08,
        "with": "#bf397a",
        "full_window": "#c97452",
        "default": "#3b78b8",
    },
    "dark": {
        "page": "#0d1117",
        "ink": "#ecebe6",
        "muted": "#9e9c93",
        "subtle": "#86857d",
        "grid": "#21262d",
        "axis": "#3e444e",
        "cost": "#3cb38d",
        "beta": ("#4676ab", "#5d90c7", "#7fb1e6", "#a6cef4", "#cee4fb"),
        "parts": (0.14, 0.26, 0.64),
        "lapse": "#d66d59",
        "band": 0.14,
        "with": "#e05b9c",
        "full_window": "#dc8766",
        "default": "#60a0e6",
    },
}
RAMP = (0, 0.3, 0.6, 1, 2)  # the β each step of the "beta" ramp stands for


def _esc(text):
    return html.escape(str(text), quote=True)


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


def cost_ink(t, theme):
    """Readable green ink for in-plot cost labels, tuned per theme."""
    return tint(t["cost"], t["ink"], 0.72 if theme == "light" else 0.78)


def tokens(v):
    """A count of tokens: 0, 500k, 1.5M, or "never" for no threshold (inf)."""
    if v == np.inf:
        return "never"
    return "0" if not v else f"{v / 1e6:g}M" if abs(v) >= 1e6 else f"{v / 1e3:.0f}k"


def dollars(v, *, whole=False):
    """Format dollar ticks: $0, $2, $4 when whole, else $0, $0.40, $1.20."""
    if not v:
        return "$0"
    return f"${v:.0f}" if whole else f"${v:.2f}"


def percent(v):
    return f"{v:.0%}".replace("-", "−")


def _pts(pairs):
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in pairs)


def _attrs(attrs):
    return "".join(f' {k}="{_esc(v)}"' for k, v in attrs.items() if v is not None)


class Svg:
    """Standalone fixed-width SVG builder with theme CSS."""

    def __init__(self, width, height, t):
        self.w = width
        self.h = height
        self.t = t
        self.defs = []
        self.body = []

    def clip(self, cid, x, y, w, h):
        self.defs.append(
            f'<clipPath id="{cid}"><rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}"/></clipPath>'
        )
        return f"url(#{cid})"

    def add(self, *items):
        self.body.extend(s for s in items if s)

    def text(
        self,
        x,
        y,
        content,
        *,
        cls="lbl",
        anchor=None,
        color=None,
        size=None,
        weight=None,
        rotate=None,
        raw=False,
    ):
        styles = []
        if color:
            styles.append(f"fill:{color}")
        if size:
            styles.append(f"font-size:{size}px")
        if weight:
            styles.append(f"font-weight:{weight}")
        attrs = {
            "class": cls,
            "x": f"{x:.1f}",
            "y": f"{y:.1f}",
            "text-anchor": anchor,
            "style": ";".join(styles) or None,
            "transform": f"rotate({rotate} {x:.1f} {y:.1f})" if rotate else None,
        }
        body = content if raw else _esc(content)
        self.body.append(f"<text{_attrs(attrs)}>{body}</text>")

    def header(self, x, y, title, *, note=None, note_x=None, rich=None, note_raw=False):
        """Draw a panel header on one baseline: title at `x` (or multi-styled `rich` spans)
        and optional right-aligned note at `note_x`."""
        if rich is not None:
            spans = "".join(
                f'<tspan style="fill:{col};font-weight:{wt}">{_esc(txt)}</tspan>'
                for txt, col, wt in rich
            )
            self.text(x, y, spans, cls="title", raw=True)
        elif title:
            self.text(x, y, title, cls="title")
        if note:
            self.text(
                note_x if note_x is not None else self.w - 18,
                y,
                note,
                cls="note",
                anchor="end",
                raw=note_raw,
            )

    def render(self):
        t = self.t
        css = (
            f"text{{font-family:{FONT};fill:{t['ink']};font-variant-numeric:tabular-nums}}"
            f".title{{font-size:13.5px;font-weight:600;letter-spacing:-0.014em;fill:{t['ink']}}}"
            f".sub{{font-size:12px;font-weight:600;letter-spacing:-0.01em;fill:{t['ink']}}}"
            f".note{{font-size:11px;font-weight:400;fill:{t['muted']}}}"
            f".axis-label{{font-size:11.5px;font-weight:400;fill:{t['muted']}}}"
            f".tick{{font-size:11px;font-weight:400;fill:{t['subtle']}}}"
            f".lbl{{font-size:11.5px;font-weight:500;fill:{t['ink']}}}"
            f".lbl-muted{{font-size:11px;font-weight:400;fill:{t['muted']}}}"
            f".zone{{font-size:10.5px;font-weight:600;letter-spacing:0.09em}}"
            f".halo{{paint-order:stroke;stroke:{t['page']};stroke-width:3.5px;stroke-linejoin:round}}"
            f".grid{{stroke:{t['grid']};stroke-width:0.75;fill:none}}"
            f".axis{{stroke:{t['axis']};stroke-width:1;fill:none}}"
        )
        defs = f"<defs>{''.join(self.defs)}</defs>" if self.defs else ""
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" '
            f'width="{self.w}" height="{self.h}">'
            f"<style>{css}</style>{defs}{''.join(self.body)}</svg>\n"
        )

    def save(self, path):
        path.write_text(self.render(), encoding="utf-8")


class Frame:
    """Linear coordinate box `(x0..x1, y0..y1)` inside an `Svg`."""

    def __init__(self, svg, x0, x1, y0, y1, xlim, ylim):
        self.svg = svg
        self.x0, self.x1 = float(x0), float(x1)
        self.y0, self.y1 = float(y0), float(y1)
        self.xlim = (float(xlim[0]), float(xlim[1]))
        self.ylim = (float(ylim[0]), float(ylim[1]))

    def x(self, v):
        lo, hi = self.xlim
        return self.x0 + (float(v) - lo) / (hi - lo) * (self.x1 - self.x0)

    def y(self, v):
        lo, hi = self.ylim
        return self.y1 - (float(v) - lo) / (hi - lo) * (self.y1 - self.y0)

    def clip(self, cid):
        return self.svg.clip(
            cid, self.x0, self.y0, self.x1 - self.x0, self.y1 - self.y0
        )

    def y_grid(self, ticks, fmt=None, *, labels=None):
        """Draw horizontal gridlines and optional left y-tick labels."""
        base = self.ylim[0]
        for i, v in enumerate(ticks):
            yy = self.y(v)
            cls = "axis" if abs(v - base) < 1e-9 else "grid"
            self.svg.add(
                f'<line class="{cls}" x1="{self.x0:.1f}" x2="{self.x1:.1f}" y1="{yy:.1f}" y2="{yy:.1f}"/>'
            )
            lbl = labels[i] if labels is not None else (fmt(v) if fmt else None)
            if lbl:
                self.svg.text(self.x0 - 10, yy + 3.8, lbl, cls="tick", anchor="end")

    def x_grid(self, ticks):
        for v in ticks:
            xx = self.x(v)
            self.svg.add(
                f'<line class="grid" x1="{xx:.1f}" x2="{xx:.1f}" y1="{self.y0:.1f}" y2="{self.y1:.1f}"/>'
            )

    def x_ticks(self, ticks, fmt):
        for v in ticks:
            xx = self.x(v)
            self.svg.add(
                f'<line class="axis" x1="{xx:.1f}" x2="{xx:.1f}" y1="{self.y1:.1f}" y2="{self.y1 + 4:.1f}"/>'
            )
            self.svg.text(xx, self.y1 + 17, fmt(v), cls="tick", anchor="middle")

    def baseline(self):
        self.svg.add(
            f'<line class="axis" x1="{self.x0:.1f}" x2="{self.x1:.1f}" y1="{self.y1:.1f}" y2="{self.y1:.1f}"/>'
        )

    def x_label(self, text, dy=37):
        self.svg.text(
            (self.x0 + self.x1) / 2,
            self.y1 + dy,
            text,
            cls="axis-label",
            anchor="middle",
        )

    def line(self, xs, ys, *, stroke, lw=2.0, dash=None, clip=None):
        pts = [(self.x(xv), self.y(yv)) for xv, yv in zip(xs, ys, strict=True)]
        attrs = {
            "points": _pts(pts),
            "fill": "none",
            "stroke": stroke,
            "stroke-width": f"{lw:g}",
            "stroke-linecap": "round",
            "stroke-linejoin": "round",
            "stroke-dasharray": dash,
            "clip-path": clip,
        }
        self.svg.add(f"<polyline{_attrs(attrs)}/>")

    def area(self, xs, y_lo, y_hi, *, fill, stroke=None, lw=0, clip=None):
        xs = np.asarray(xs, float)
        lo = np.full_like(xs, y_lo) if np.ndim(y_lo) == 0 else np.asarray(y_lo, float)
        hi = np.full_like(xs, y_hi) if np.ndim(y_hi) == 0 else np.asarray(y_hi, float)
        top_pts = [(self.x(xv), self.y(yv)) for xv, yv in zip(xs, hi, strict=True)]
        bot_pts = [(self.x(xv), self.y(yv)) for xv, yv in zip(xs, lo, strict=True)]
        attrs = {
            "points": _pts([*top_pts, *reversed(bot_pts)]),
            "fill": fill,
            "stroke": stroke,
            "stroke-width": f"{lw:g}" if stroke and lw else None,
            "stroke-linejoin": "round" if stroke and lw else None,
            "clip-path": clip,
        }
        self.svg.add(f"<polygon{_attrs(attrs)}/>")

    def dot(self, xv, yv, *, fill, r=4.0, stroke=None, sw=1.7):
        attrs = {
            "cx": f"{self.x(xv):.1f}",
            "cy": f"{self.y(yv):.1f}",
            "r": f"{r:g}",
            "fill": fill,
            "stroke": stroke if stroke is not None else self.svg.t["page"],
            "stroke-width": f"{sw:g}" if sw else None,
        }
        self.svg.add(f"<circle{_attrs(attrs)}/>")

    def vline(
        self, xv, y_lo=None, y_hi=None, *, stroke, lw=1.0, dash=None, opacity=None
    ):
        xx = self.x(xv)
        ya = self.y1 if y_lo is None else self.y(y_lo)
        yb = self.y0 if y_hi is None else self.y(y_hi)
        attrs = {
            "x1": f"{xx:.1f}",
            "x2": f"{xx:.1f}",
            "y1": f"{ya:.1f}",
            "y2": f"{yb:.1f}",
            "stroke": stroke,
            "stroke-width": f"{lw:g}",
            "stroke-dasharray": dash,
            "opacity": f"{opacity:g}" if opacity is not None else None,
        }
        self.svg.add(f"<line{_attrs(attrs)}/>")

    def hline(self, yv, *, stroke, lw=1.0, dash=None, opacity=None):
        yy = self.y(yv)
        attrs = {
            "x1": f"{self.x0:.1f}",
            "x2": f"{self.x1:.1f}",
            "y1": f"{yy:.1f}",
            "y2": f"{yy:.1f}",
            "stroke": stroke,
            "stroke-width": f"{lw:g}",
            "stroke-dasharray": dash,
            "opacity": f"{opacity:g}" if opacity is not None else None,
        }
        self.svg.add(f"<line{_attrs(attrs)}/>")


def efficiency_cue(svg, x_tip, y_tip, dx, dy, x_txt, y_txt, t, theme):
    """Draw an open-chevron direction arrow beside the MORE EFFICIENT label."""
    col = cost_ink(t, theme)
    x0, y0 = x_tip - dx, y_tip - dy
    mag = (dx * dx + dy * dy) ** 0.5
    ux, uy = dx / mag, dy / mag
    c, s = 0.866, 0.5
    lx = x_tip - 5.2 * (ux * c - uy * s)
    ly = y_tip - 5.2 * (uy * c + ux * s)
    rx = x_tip - 5.2 * (ux * c + uy * s)
    ry = y_tip - 5.2 * (uy * c - ux * s)
    svg.add(
        f'<path d="M {x0:.1f},{y0:.1f} L {x_tip:.1f},{y_tip:.1f} '
        f'M {lx:.1f},{ly:.1f} L {x_tip:.1f},{y_tip:.1f} L {rx:.1f},{ry:.1f}" '
        f'fill="none" stroke="{col}" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/>'
    )
    svg.text(x_txt, y_txt, "MORE EFFICIENT", cls="zone", color=col)


def rounded_hbar(x, y_mid, w, h, fill, r=2.5):
    """Horizontal bar with a square left edge on the axis and rounded right corners."""
    y0, y1 = y_mid - h / 2, y_mid + h / 2
    r = min(r, h / 2, max(w / 2, 0.0))
    if w <= 0.1:
        return ""
    return (
        f'<path d="M {x:.1f},{y0:.1f} H {x + w - r:.1f} '
        f"Q {x + w:.1f},{y0:.1f} {x + w:.1f},{y0 + r:.1f} "
        f"V {y1 - r:.1f} Q {x + w:.1f},{y1:.1f} {x + w - r:.1f},{y1:.1f} "
        f'H {x:.1f} Z" fill="{fill}"/>'
    )


def right_bracket(x0, x1, y_top, y_bot, color, r=4.0):
    """Curved right-margin bracket grouping stacked bands."""
    r = min(r, max((y_bot - y_top) / 2 - 0.5, 0.0))
    return (
        f'<path d="M {x0:.1f},{y_top:.1f} Q {x1:.1f},{y_top:.1f} {x1:.1f},{y_top + r:.1f} '
        f'L {x1:.1f},{y_bot - r:.1f} Q {x1:.1f},{y_bot:.1f} {x0:.1f},{y_bot:.1f}" '
        f'fill="none" stroke="{color}" stroke-width="1.2" stroke-linecap="round"/>'
    )


def spread_labels(ys, gap, lo, hi):
    """Push sorted label y-positions (top-to-bottom in pixels) apart by at least `gap` inside
    `[lo, hi]`."""
    out = list(ys)
    for i in range(1, len(out)):
        out[i] = max(out[i], out[i - 1] + gap)
    if out:
        out[-1] = min(out[-1], hi)
    for i in range(len(out) - 2, -1, -1):
        out[i] = min(out[i], out[i + 1] - gap)
    if out and out[0] < lo:
        shift = lo - out[0]
        out = [y + shift for y in out]
    return out


# ── Charts ────────────────────────────────────────────────────────────────────────────────────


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
    W, H = WIDTH, 510
    pl, pr, col_gap = 54, 744, 22
    col_w = (pr - pl - 2 * col_gap) / 3
    top_y0, top_y1 = 62, 208
    low_y0, low_y1 = 258, 434

    for theme, t in THEMES.items():
        svg = Svg(W, H, t)
        own_fill = tint(t["cost"], t["page"], 0.28 if theme == "light" else 0.34)
        share_fill = tint(t["cost"], t["page"], 0.66 if theme == "light" else 0.72)
        ctx_fill = tint(t["ink"], t["page"], 0.05 if theme == "light" else 0.08)

        svg.text(10, top_y0 - 12, "Context (tokens)", cls="axis-label")
        svg.text(10, low_y0 - 12, "Cost per request ($)", cls="axis-label")

        for col, (x, (n, cost)) in enumerate(zip(X, rows, strict=True)):
            cx0 = pl + col * (col_w + col_gap)
            cx1 = cx0 + col_w
            best = col == 1

            svg.text(
                cx0,
                22,
                titles[col],
                cls="sub",
                color=t["ink"] if best else t["muted"],
                weight="600" if best else "500",
            )

            drop = np.flatnonzero(np.diff(np.mod(r, n)) < 0)
            at = np.unique(np.concatenate([[0, R], drop, drop + 1]))
            ctx = p.K + p.g * np.mod(at, n)

            top = Frame(svg, cx0, cx1, top_y0, top_y1, (0, R), (0, 1_080_000))
            top.y_grid(
                [0, p.K, fit.AUTO],
                labels=["0", tokens(p.K), tokens(fit.AUTO)]
                if col == 0
                else ["", "", ""],
            )
            top.area(at, 0, ctx, fill=ctx_fill)
            top.line(
                at,
                ctx,
                stroke=t["ink"] if best else t["muted"],
                lw=1.65 if best else 1.25,
            )
            top.baseline()

            each = (h * ctx + c0) * c.read
            share = ((x + F0) / n) * c.read
            mean_usd = cost * c.read
            low = Frame(svg, cx0, cx1, low_y0, low_y1, (0, R), (0, 0.28))
            low.y_grid([0, 0.10, 0.20], fmt=dollars if col == 0 else None)
            low.area(at, 0, each, fill=own_fill)
            low.area(at, each, each + share, fill=share_fill)
            low.hline(
                mean_usd,
                stroke=t["ink"] if best else t["muted"],
                lw=1.5 if best else 1.0,
            )
            low.baseline()

            y_label = (
                max(mean_usd, float((each + share)[at <= 180].max()))
                if col < 2
                else mean_usd
            )
            svg.text(
                cx0 + 5,
                low.y(y_label) - 6,
                f"avg ${mean_usd:.3f}",
                cls="lbl halo",
                color=t["ink"] if best else t["muted"],
                weight="600" if best else "400",
                size=11,
            )

        svg.text(
            (pl + pr) / 2, low_y1 + 22, "Requests", cls="axis-label", anchor="middle"
        )

        # Generous horizontal spacing so wider fallback fonts (e.g. DejaVu Sans) stay clear.
        ly = H - 18
        lx = pl
        for kind, col, text, advance in (
            ("rect", own_fill, "the request’s own cost", 180),
            ("rect", share_fill, "its share of the compaction ending its cycle", 295),
            ("line", t["ink"], "average over a cycle", 160),
        ):
            if kind == "rect":
                svg.add(
                    f'<rect x="{lx:.1f}" y="{ly - 8:.1f}" width="11" height="9" rx="1.5" fill="{col}"/>'
                )
            else:
                svg.add(
                    f'<line x1="{lx:.1f}" x2="{lx + 13:.1f}" y1="{ly - 3.5:.1f}" y2="{ly - 3.5:.1f}" '
                    f'stroke="{col}" stroke-width="1.5"/>'
                )
            svg.text(lx + 18, ly, text, cls="lbl-muted")
            lx += advance

        svg.save(out / f"model-cycles-{theme}.svg")

    return {
        tokens(x): {"mean_usd": cost * c.read}
        for x, (_, cost) in zip(X, rows, strict=True)
    }


def written(p, parts_data):
    """What the cache write after a compaction writes, K - P tokens in all, by where it comes from:
    each group's mean tokens per compaction in `parts_data`, context.py's measurement of the same
    sessions, scaled so the groups sum to K - P."""
    first = {k: v["mean"]["value"] for k, v in parts_data["first_request"].items()}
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
        what: sum(parts_data["E_total"] if k == "E" else first[k] for k in keys)
        for what, keys in groups.items()
    }
    taken = {k for keys in groups.values() for k in keys}
    sizes = {
        "the summary and the rest": sum(v for k, v in first.items() if k not in taken),
        **sizes,
    }
    total = sum(sizes.values())
    return [(what, (p.K - p.P) * v / total) for what, v in sizes.items()]


def compaction_parts(x, p, c, parts_data):
    """F(x) = x + F0 by part, in reads, as (name, values, colour): the parts that don't grow with
    the context first, so they stack at the bottom."""
    w1 = c.write - 1
    return [
        ("output of the compaction request", np.full_like(x, c.output * p.N), 0),
        *[
            (f"cache write of {what}", np.full_like(x, w1 * tok), 1)
            for what, tok in written(p, parts_data)
        ],
        ("cache read of the context", x, 2),
    ]


def _draw_bands(svg, frame, x, stack, cap, step, t, theme, c, *, inband_writes=False):
    """Stacked linear dollar bands with a right-margin bracket and non-colliding labels."""
    ramp = parts(t)
    ticks = list(np.arange(0, cap, step))
    whole = all(abs(v - round(v)) < 1e-9 for v in ticks)
    frame.y_grid(ticks, fmt=lambda v: dollars(v, whole=whole))

    base = np.zeros_like(x, dtype=float)
    bounds = []
    for label, v, k in stack:
        vd = v * c.read
        top = base + vd
        fill = t[k] if isinstance(k, str) else ramp[k]
        frame.area(x, base, top, fill=fill, stroke=t["page"], lw=1.1)
        bounds.append((label, float(base[-1]), float(top[-1]), float(vd[-1]), k))
        if inband_writes and k == 1:
            short = label.removeprefix("cache write of ").removeprefix("the ")
            ymid = frame.y(float(base[0] + vd[0] / 2))
            svg.text(
                frame.x0 + 12,
                ymid + 3.8,
                f'{_esc(short)} <tspan class="lbl-muted">({dollars(vd[0])})</tspan>',
                cls="lbl",
                size=11,
                raw=True,
            )
        base = top
    frame.baseline()
    frame.x_ticks([0, 200_000, 400_000, 600_000, 800_000], tokens)
    frame.x_label("Context before the compaction (tokens)")

    writes = [b for b in bounds if b[4] == 1]
    items = []
    write_added = False
    for label, y0, y1, vd, k in reversed(bounds):
        if k == 1:
            if write_added:
                continue
            write_added = True
            lo, hi = writes[0][1], writes[-1][2]
            tot = sum(b[3] for b in writes)
            by_top, by_bot = frame.y(hi) + 1.5, frame.y(lo) - 1.5
            mid_px = (by_top + by_bot) / 2
            lines = (
                [
                    ("post-compaction", None),
                    ("cache write", f"({dollars(tot)})"),
                ]
                if inband_writes
                else [("post-compaction cache write", f"({dollars(tot)})")]
            )
            items.append((mid_px, lines, (by_top, by_bot), t["ink"]))
        elif k == 0:
            mid_px = frame.y((y0 + y1) / 2)
            items.append(
                (mid_px, [("compaction output", f"({dollars(vd)})")], None, t["ink"])
            )
        elif k == 2:
            mid_px = frame.y((y0 + y1) / 2)
            items.append(
                (
                    mid_px,
                    [("pre-compaction cache read", None)],
                    None,
                    cost_ink(t, theme),
                )
            )
        else:
            mid_px = frame.y((y0 + y1) / 2)
            col = tint(t["lapse"], t["ink"], 0.8 if theme == "light" else 0.78)
            items.append((mid_px, [(label, None)], None, col))

    ys = spread_labels(
        [m for m, _, _, _ in items],
        gap=22 if not inband_writes else 28,
        lo=frame.y0 + 6,
        hi=frame.y1 + 2,
    )
    bx0, bx1 = frame.x1 + 9, frame.x1 + 17
    tx = bx1 + 16
    for (mid_px, lines, span, col), y_px in zip(items, ys, strict=True):
        if span is not None:
            svg.add(right_bracket(bx0, bx1, span[0], span[1], t["axis"]))
        if abs(y_px - mid_px) > 5:
            lx0 = bx1 + 1 if span is not None else frame.x1 + 5
            svg.add(
                f'<line x1="{lx0:.1f}" x2="{tx - 5:.1f}" y1="{mid_px:.1f}" y2="{y_px:.1f}" '
                f'stroke="{t["axis"]}" stroke-width="0.9"/>'
            )
        if len(lines) == 1:
            main, sub = lines[0]
            content = (
                f'{_esc(main)} <tspan class="lbl-muted">{_esc(sub)}</tspan>'
                if sub
                else _esc(main)
            )
            svg.text(tx, y_px + 3.8, content, cls="lbl", color=col, raw=True)
        else:
            for j, (main, sub) in enumerate(lines):
                dy = -3.5 + j * 14.5
                content = (
                    f'{_esc(main)} <tspan class="lbl-muted">{_esc(sub)}</tspan>'
                    if sub
                    else _esc(main)
                )
                svg.text(tx, y_px + dy, content, cls="lbl", color=col, raw=True)


def inputs(out, p, c, parts_data):
    """What a compaction costs by part while the cache holds the context, against the context x.
    Returns each part's cost in dollars, and the total, at K and 700k."""
    _, _, F0 = fit.terms(p, c)
    x = np.unique([1_000, p.K, 700_000, fit.AUTO])
    compaction = compaction_parts(x, p, c, parts_data)
    assert np.allclose(sum(v for _, v, _ in compaction), x + F0)
    figures = {
        "compaction_usd": {
            at: {
                **{k: val[j] * c.read for k, val, _ in compaction},
                "total": sum(val[j] for _, val, _ in compaction) * c.read,
            }
            for at, j in (
                ("K", np.abs(x - p.K).argmin()),
                ("700k", np.abs(x - 700_000).argmin()),
            )
        }
    }

    W, H = WIDTH, 258
    for theme, t in THEMES.items():
        svg = Svg(W, H, t)
        frame = Frame(svg, 54, 520, 44, 206, (0, fit.AUTO), (0, 1.3))
        svg.header(
            10,
            22,
            "Cost per compaction with the cache warm",
        )
        _draw_bands(
            svg, frame, x, compaction, 1.3, 0.4, t, theme, c, inband_writes=True
        )
        svg.save(out / f"model-inputs-{theme}.svg")
    return figures


def payback(out, p, c):
    """How many later requests a compaction takes to offset its cost, against the context x it
    compacts, with every request alike (β = 0)."""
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
    W, H = WIDTH, 320
    for theme, t in THEMES.items():
        svg = Svg(W, H, t)
        frame = Frame(svg, 48, 742, 44, 268, (0, fit.AUTO), (0, top))
        svg.header(
            10,
            22,
            "Later requests to offset the compaction cost",
            note="warm cache",
            note_x=frame.x1,
        )
        frame.y_grid([0, 25, 50, 75, 100], fmt=lambda v: f"{v:g}")
        clip = frame.clip("clip-payback")
        frame.vline(p.K, stroke=t["axis"], lw=1.0, dash="3 3")
        frame.line(X[::4], N[::4], stroke=t["ink"], lw=2.2, clip=clip)
        frame.baseline()
        svg.text(
            frame.x(p.K) + 9,
            frame.y(6),
            f"{tokens(p.K)}, the context after a compaction",
            cls="lbl-muted",
        )
        for x in marks:
            frame.dot(x, each[x], fill=t["ink"], r=4.2, sw=1.8)
            tx = frame.x(x) + 11
            ty = frame.y(each[x]) - 18
            svg.text(
                tx,
                ty,
                f'{each[x]} requests <tspan class="lbl-muted">at {tokens(x)},</tspan>',
                cls="lbl halo",
                raw=True,
            )
            svg.text(
                tx,
                ty + 14,
                f"each reading {tokens(x - p.K)} less",
                cls="lbl-muted halo",
            )
        frame.x_ticks([0, 250_000, 500_000, 750_000], tokens)
        frame.x_label("Context compacted at a turn end (tokens)")
        svg.save(out / f"model-payback-{theme}.svg")
    return figures


def lapse(out, p, c, parts_data):
    """What a compaction costs after the prompt cache lapses, by part, in the form of inputs."""
    marks = (200_000, 500_000, fit.AUTO)
    x = np.unique([1_000, p.P, p.K, *marks, fit.AUTO])
    held = compaction_parts(x, p, c, parts_data)
    lapse_write = (c.write - 1) * np.maximum(x - p.P, 0)
    stack = [
        *held[:-1],
        ("cold write of expired context", lapse_write, "lapse"),
        held[-1],
    ]
    _, _, F0 = fit.terms(p, c)
    after = x > p.P
    total = sum(v for _, v, _ in stack)
    assert np.allclose(total[after], (p.P + c.write * (x - p.P) + F0)[after])
    figures = {}
    for v in marks:
        j = np.abs(x - v).argmin()
        figures[tokens(v)] = {
            "warm_usd": (total[j] - lapse_write[j]) * c.read,
            "lapsed_usd": total[j] * c.read,
            "drop_break_even": (v + F0) / (c.write - 1),
        }

    W, H = WIDTH, 258
    for theme, t in THEMES.items():
        svg = Svg(W, H, t)
        frame = Frame(svg, 54, 520, 44, 206, (0, fit.AUTO), (0, 9.0))
        svg.header(
            10,
            22,
            "Cost per compaction after the cache expires",
        )
        _draw_bands(svg, frame, x, stack, 9.0, 2.0, t, theme, c, inband_writes=False)
        svg.save(out / f"model-lapse-{theme}.svg")
    return figures


# The β whose value of keeping an idle session's context the idle chart draws.
IDLE_BETAS = (0, 0.25, fit.BASE, 1)


def idle(out, p, c):
    """The model of an idle session as a two-panel stacked twin of `beta_threshold`, sharing the
    context x-axis (`0` to `fit.AUTO`)."""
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

    W, H = WIDTH, 564
    for theme, t in THEMES.items():
        svg = Svg(W, H, t)
        top = Frame(svg, 52, 742, 44, 246, (0, fit.AUTO), (0, top_cap))
        low = Frame(svg, 52, 742, 304, 512, (0, fit.AUTO), (0, ytop))

        svg.header(
            10,
            22,
            "What compacting gives up vs. cold-write cost ($)",
            note="each dot marks where a β curve drops below the cold-write line",
            note_x=top.x1,
        )
        top.y_grid([0, 1, 2, 3, 4], fmt=lambda v: dollars(v, whole=True))

        # Dotted vertical drop lines connecting each crossing to the bottom panel.
        for b in IDLE_BETAS:
            if start[b] >= np.inf:
                continue
            col = shade(t, b)
            yr = float(risk(start[b]))
            top.vline(start[b], 0, yr, stroke=col, lw=0.95, dash="2 3", opacity=0.65)
            low.vline(start[b], b, ytop, stroke=col, lw=0.95, dash="2 3", opacity=0.65)

        for b in IDLE_BETAS:
            top.line(
                x_all, worth[b], stroke=shade(t, b), lw=2.4 if b == fit.BASE else 1.5
            )
        top.line(x_all, risk(x_all), stroke=t["cost"], lw=2.2)
        top.baseline()

        for b in IDLE_BETAS:
            if start[b] >= np.inf:
                continue
            top.dot(start[b], float(risk(start[b])), fill=shade(t, b), r=3.7, sw=1.5)

        svg.text(
            top.x(335_000),
            top.y(1.06),
            "expected cold-write cost",
            cls="lbl halo",
            color=cost_ink(t, theme),
        )
        svg.text(
            top.x(peak_x),
            top.y(peak_usd) - 10,
            f'β = 1 <tspan class="lbl-muted">(gives up ${peak_usd:.2f} at {tokens(peak_x)})</tspan>',
            cls="lbl halo",
            anchor="middle",
            raw=True,
        )
        svg.text(top.x(268_000), top.y(0.36), "β = 0, 0.25, 0.5", cls="lbl-muted halo")

        # Bottom panel
        svg.header(
            10,
            low.y0 - 16,
            "Idle β threshold: compact when the task’s β is below this",
            note="1-hour cache",
            note_x=low.x1,
        )
        low.y_grid([0, 0.25, 0.5, 0.75, 1, 1.25, 1.5], fmt=lambda v: f"{v:g}")
        clip_low = low.clip("clip-idle-low")
        zone_fill = tint(t["with"], t["page"], 0.075 if theme == "light" else 0.13)
        low.area(xs_fill, 0, bs_fill, fill=zone_fill, clip=clip_low)
        low.line(
            xs_turn, bs_turn, stroke=t["muted"], lw=1.35, dash="5 4", clip=clip_low
        )
        low.line(xs_idle, bs_idle, stroke=t["ink"], lw=2.2, clip=clip_low)
        low.baseline()

        svg.text(
            low.x(955_000),
            low.y(0.67),
            "active turn-end threshold",
            cls="lbl-muted",
            anchor="end",
        )
        for b in IDLE_BETAS:
            if start[b] >= np.inf:
                continue
            low.dot(start[b], b, fill=shade(t, b), r=3.7, sw=1.5)

        svg.text(
            low.x(start[0]) - 9,
            low.y(0.05),
            f'{tokens(start[0])}: <tspan class="lbl-muted">β = 0</tspan>',
            cls="lbl halo",
            anchor="end",
            raw=True,
        )
        bx, by = low.x(start[fit.BASE]), low.y(fit.BASE)
        svg.add(
            f'<line x1="{bx + 6:.1f}" x2="{bx + 24:.1f}" y1="{by:.1f}" y2="{by:.1f}" '
            f'stroke="{t["axis"]}" stroke-width="0.9"/>'
        )
        svg.text(
            bx + 28,
            by - 1,
            f'{tokens(start[fit.BASE])}: <tspan class="lbl-muted">β = {fit.BASE:.2f}</tspan>',
            cls="lbl",
            raw=True,
        )
        svg.text(bx + 28, by + 13, "(base case)", cls="lbl-muted")

        svg.text(
            low.x(start[1]) + 10,
            low.y(0.92),
            f'{tokens(start[1])}: <tspan class="lbl-muted">β = 1</tspan>',
            cls="lbl",
            raw=True,
        )

        compact_col = tint(t["with"], t["ink"], 0.85 if theme == "light" else 0.72)
        keep_col = shade(t, 1.0)
        svg.text(
            low.x(550_000),
            low.y(0.32),
            "COMPACT",
            cls="zone",
            anchor="middle",
            color=compact_col,
        )
        svg.text(
            low.x(370_000),
            low.y(1.26),
            "KEEP CONTEXT",
            cls="zone",
            anchor="middle",
            color=keep_col,
        )

        low.x_ticks([0, 250_000, 500_000, 750_000], tokens)
        low.x_label("Context when the session goes idle (tokens)")
        svg.save(out / f"model-idle-{theme}.svg")

    return {f"beta_{b:g}": start[b] if start[b] < np.inf else None for b in IDLE_BETAS}


def average(out, p, c):
    """Why the minimum cost per request sits where it does when every request counts as equal:
    average cost over a cycle and marginal cost of one more request before compacting."""
    X, A = fit.curve(p, c, 0)
    M = fit.marginal_cost(p, c, X)
    j = A.argmin()
    cross = np.abs(M - A)[: len(X) - 1].argmin()
    best = fit.points(p, c)[1]
    least = fit.per_unit(p, c, best, 0)
    default = fit.per_unit(p, c, fit.AUTO, 0)
    figures = {
        "least_at": X[j],
        "least_usd": A[j] * c.read,
        "marginal_crosses_at": X[cross],
        "full_window_usd": default * c.read,
    }

    W, H = WIDTH, 304
    for theme, t in THEMES.items():
        svg = Svg(W, H, t)
        frame = Frame(svg, 54, 646, 44, 252, (0, fit.AUTO), (0, 0.28))
        svg.header(
            10,
            22,
            "Cost per request",
        )
        A_usd, M_usd = A * c.read, M * c.read
        least_usd, default_usd = least * c.read, default * c.read

        frame.y_grid([0, 0.10, 0.20], fmt=dollars)
        frame.vline(p.K, stroke=t["axis"], lw=1.0, dash="3 3")
        svg.text(
            frame.x(p.K) + 8,
            frame.y(0.015),
            "after compaction",
            cls="lbl-muted halo",
        )
        clip = frame.clip("clip-avg")
        frame.line(X[::4], M_usd[::4], stroke=t["muted"], lw=1.6, clip=clip)
        frame.line(X[::4], A_usd[::4], stroke=t["cost"], lw=2.3, clip=clip)
        frame.baseline()

        svg.text(
            frame.x1 + 10,
            frame.y(M_usd[-1]) + 3.8,
            "marginal cost",
            cls="lbl",
            color=t["muted"],
        )
        svg.text(
            frame.x1 + 10,
            frame.y(A_usd[-1]) + 3.8,
            "average cost",
            cls="lbl",
            color=cost_ink(t, theme),
        )

        frame.dot(best, least_usd, fill=t["cost"], r=4.4, sw=1.8)
        svg.text(
            frame.x(best) + 10,
            frame.y(least_usd) + 18,
            f"lowest: {tokens(best)}",
            cls="lbl halo",
        )

        frame.dot(
            fit.AUTO, default_usd, fill=t["page"], stroke=t["cost"], r=4.2, sw=1.9
        )
        svg.text(
            frame.x(fit.AUTO) - 8,
            frame.y(default_usd) + 22,
            "full window",
            cls="lbl-muted halo",
            anchor="end",
        )

        frame.x_ticks([0, 250_000, 500_000, 750_000], tokens)
        frame.x_label("Compaction threshold (tokens)")
        svg.save(out / f"model-average-{theme}.svg")
    return figures


def effectiveness_curve(out):
    """A request's effectiveness against its context, (x / 1M)^β, at the base case and at halved
    and doubled β, with β = 0 for reference."""
    x = np.linspace(0, fit.WINDOW, 200)
    betas = (0, fit.BASE / 2, fit.BASE, fit.BASE * 2)
    W, H = WIDTH, 372
    for theme, t in THEMES.items():
        svg = Svg(W, H, t)
        frame = Frame(svg, 52, 742, 44, 320, (0, fit.WINDOW), (0, 1.04))
        svg.header(
            10,
            22,
            "Request effectiveness relative to 1M context",
            note='doubling context multiplies effectiveness by 2<tspan dy="-4" font-size="8.5">β</tspan><tspan dy="4"></tspan>',
            note_x=frame.x1,
            note_raw=True,
        )
        frame.y_grid([0, 0.25, 0.5, 0.75, 1.0], fmt=percent)
        # Draw all curves before all labels so no later curve paints over a label's halo.
        for b in betas:
            base = b == fit.BASE
            xs = np.concatenate(([0.0], x)) if b == 0 else x
            ys = np.concatenate(([0.0], fit.eta(x, b))) if b == 0 else fit.eta(x, b)
            frame.line(xs, ys, stroke=shade(t, b), lw=2.6 if base else 1.55)
        frame.baseline()
        for b in betas:
            base = b == fit.BASE
            pos_x = 225_000 if base else 164_000
            ly = frame.y(float(fit.eta(pos_x if base else pos_x - 14_000, b))) + 16
            gloss = {
                0: "extra context adds nothing",
                fit.BASE: "base case",
                1: "scales linearly",
            }.get(b)
            content = (
                f'β = {b:g} <tspan class="lbl-muted">({gloss})</tspan>'
                if gloss
                else f"β = {b:g}"
            )
            svg.text(
                frame.x(pos_x),
                ly,
                content,
                cls="lbl halo",
                weight="600" if base else "500",
                raw=True,
            )
        frame.x_ticks([0, 250_000, 500_000, 750_000, 1_000_000], tokens)
        frame.x_label("Context (tokens)")
        svg.save(out / f"model-effectiveness-{theme}.svg")


COST_BETAS = (0, fit.BASE / 2, fit.BASE, fit.BASE * 2)


def _draw_cost_ratio(svg, frame, p, c, t, theme, *, note, clip_id, drop_frame=None):
    """Draw the cost-per-effectiveness curves (relative to the full window) for COST_BETAS, marking
    each interior minimum with a dot and optional vertical drop lines into `drop_frame`."""
    c_cost = cost_ink(t, theme)
    c_eff = shade(t, 0.8)
    svg.header(
        10,
        frame.y0 - 18,
        None,
        rich=[
            ("Ratio: ", t["ink"], "600"),
            ("average cost", c_cost, "600"),
            (" / ", t["muted"], "400"),
            ("average effectiveness", c_eff, "600"),
            (", relative to the full window", t["muted"], "400"),
        ],
        note=note,
        note_x=frame.x1,
    )
    frame.y_grid([0.4, 0.6, 0.8, 1.0, 1.2], fmt=percent)
    clip = frame.clip(clip_id)

    minima = []
    curves = []
    for b in COST_BETAS:
        col = shade(t, b)
        base = b == fit.BASE
        X, J = fit.curve(p, c, b)
        y = J / J[-1]
        curves.append((b, col, base, X, y))
        best = fit.steady(p, c, b)
        if best < fit.AUTO:
            least = float(J[X >= best][0] / J[-1])
            minima.append((b, best, least))

    if drop_frame is not None:
        for b, best, least in minima:
            col = shade(t, b)
            frame.vline(best, 0.4, least, stroke=col, lw=0.95, dash="2 3", opacity=0.65)
            drop_frame.vline(
                best,
                b,
                drop_frame.ylim[1],
                stroke=col,
                lw=0.95,
                dash="2 3",
                opacity=0.65,
            )

    for b, col, base, X, y in curves:
        xs = np.append(X[::4], X[-1])
        ys = np.append(y[::4], y[-1])
        frame.line(xs, ys, stroke=col, lw=2.6 if base else 1.55, clip=clip)
        if fit.steady(p, c, b) >= fit.AUTO:
            xl = 605_000
            yl = float(np.interp(xl, X, y))
            svg.text(
                frame.x(xl), frame.y(yl) - 8, f"β = {b:g}", cls="lbl halo", color=col
            )

    frame.baseline()

    for b, best, least in minima:
        col = shade(t, b)
        frame.dot(best, least, fill=col, r=4.2, sw=1.8)
        bx, by = frame.x(best), frame.y(least)
        if b == fit.BASE:
            svg.text(
                bx + 8,
                by - 12,
                f'β = {b:g}, base case <tspan class="lbl-muted">({tokens(best)})</tspan>',
                cls="lbl halo",
                weight="600",
                raw=True,
            )
        elif b == 0:
            svg.text(
                bx - 8,
                by + 16,
                f'β = {b:g} <tspan class="lbl-muted">({tokens(best)})</tspan>',
                cls="lbl halo",
                anchor="end",
                raw=True,
            )
        else:
            svg.text(
                bx + 8,
                by + 11,
                f'β = {b:g} <tspan class="lbl-muted">({tokens(best)})</tspan>',
                cls="lbl halo",
                raw=True,
            )

    efficiency_cue(
        svg,
        frame.x1 - 118,
        frame.y1 - 14,
        0,
        18,
        frame.x1 - 108,
        frame.y1 - 20,
        t,
        theme,
    )
    return minima


def beta_threshold(out, p, c):
    """The turn-end β threshold β*(x) against the context x, stacked directly beneath the
    cost-per-effectiveness curves on a shared x-axis."""
    x0 = fit.asks_from(p, c)
    xs = np.append(np.arange(x0, fit.AUTO, 4_000.0), fit.AUTO)
    bs = np.array([fit.beta_below(p, c, v) for v in xs])
    x_base = fit.steady(p, c, fit.BASE)
    b_base, b_500, b_auto = (
        fit.beta_below(p, c, v) for v in (x_base, 500_000, fit.AUTO)
    )

    W, H = WIDTH, 560
    for theme, t in THEMES.items():
        svg = Svg(W, H, t)
        top = Frame(svg, 52, 742, 42, 250, (0, fit.AUTO), (0.4, 1.3))
        low = Frame(svg, 52, 742, 306, 508, (0, fit.AUTO), (0, 1.06))

        minima = _draw_cost_ratio(
            svg,
            top,
            p,
            c,
            t,
            theme,
            note="each dot marks a curve’s minimum",
            clip_id="clip-bt-top",
            drop_frame=low,
        )

        svg.header(
            10,
            low.y0 - 16,
            "Compact when the task’s β is below this",
            note="those minima joined into a β threshold",
            note_x=low.x1,
        )
        low.y_grid([0, 0.25, 0.5, 0.75, 1.0], fmt=lambda v: f"{v:g}")
        zone_fill = tint(t["with"], t["page"], 0.075 if theme == "light" else 0.13)
        low.area(xs, 0, bs, fill=zone_fill)
        low.line(xs, bs, stroke=t["ink"], lw=2.2)
        low.baseline()

        for b, best, _ in minima:
            low.dot(best, b, fill=shade(t, b), r=4.2, sw=1.8)
        for xm, ym in ((500_000, b_500), (fit.AUTO, b_auto)):
            low.dot(xm, ym, fill=t["ink"], r=3.8, sw=1.7)

        svg.text(
            low.x(minima[1][1]) + 10,
            low.y(minima[1][0]) + 13,
            f'{tokens(minima[1][1])}: <tspan class="lbl-muted">β = {minima[1][0]:.2f}</tspan>',
            cls="lbl",
            raw=True,
        )
        svg.text(
            low.x(x_base) + 10,
            low.y(b_base) + 13,
            f'{tokens(x_base)}: <tspan class="lbl-muted">β = {b_base:.2f}</tspan>',
            cls="lbl",
            raw=True,
        )
        svg.text(
            low.x(500_000),
            low.y(b_500) - 11,
            f'500k: <tspan class="lbl-muted">β = {b_500:.2f}</tspan>',
            cls="lbl halo",
            anchor="middle",
            raw=True,
        )
        svg.text(
            low.x(fit.AUTO) - 8,
            low.y(b_auto) + 18,
            f'{tokens(fit.AUTO)}: <tspan class="lbl-muted">β = {b_auto:.2f}</tspan>',
            cls="lbl",
            anchor="end",
            raw=True,
        )
        svg.text(
            low.x(fit.AUTO) - 8,
            low.y(b_auto) + 32,
            "(end of window)",
            cls="lbl-muted",
            anchor="end",
        )

        compact_col = tint(t["with"], t["ink"], 0.85 if theme == "light" else 0.72)
        keep_col = shade(t, 1.0)
        svg.text(
            low.x(690_000),
            low.y(0.24),
            "COMPACT",
            cls="zone",
            anchor="middle",
            color=compact_col,
        )
        svg.text(
            low.x(690_000),
            low.y(0.91),
            "KEEP CONTEXT",
            cls="zone",
            anchor="middle",
            color=keep_col,
        )

        low.x_ticks([0, 250_000, 500_000, 750_000], tokens)
        low.x_label("Context at a turn end (tokens)")
        svg.save(out / f"model-beta-threshold-{theme}.svg")

    return {
        tokens(x0): 0.0,
        tokens(x_base): round(b_base, 2),
        "500k": round(b_500, 2),
        tokens(fit.AUTO): round(b_auto, 2),
    }


def cost_curve(out, p, c):
    """The steady state's cost per unit of effectiveness against the compaction threshold, relative
    to the full window, under the two cycle averages it is the ratio of."""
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

    W, H = WIDTH, 596
    for theme, t in THEMES.items():
        svg = Svg(W, H, t)
        top = Frame(svg, 54, 742, 42, 260, (0, fit.AUTO), (0, 1.32))
        low = Frame(svg, 54, 742, 320, 544, (0, fit.AUTO), (0.4, 1.3))
        default_line = tint(
            t["full_window"], t["page"], 0.65 if theme == "light" else 0.60
        )
        default_label = tint(t["full_window"], t["ink"], 0.85)

        svg.header(
            10,
            22,
            "Cycle averages per request, relative to the full window",
            note="averaged over each compaction cycle",
            note_x=top.x1,
        )
        top.y_grid([0, 0.25, 0.5, 0.75, 1.0, 1.25], fmt=percent)
        top.vline(fit.DEFAULT, stroke=default_line, lw=1.1, dash="4 3")
        low.vline(fit.DEFAULT, stroke=default_line, lw=1.1, dash="4 3")

        clip_top = top.clip("clip-cost-top")
        xs = np.append(X[::4], X[-1])
        for b in betas:
            base = b == fit.BASE
            mean = fit.cycle(p, c, X, b)[1] / (X - p.K)
            rel = mean / mean[-1]
            top.line(
                xs,
                np.append(rel[::4], rel[-1]),
                stroke=shade(t, b),
                lw=2.5 if base else 1.55,
                clip=clip_top,
            )
            svg.text(
                top.x(X[0]) - 8,
                top.y(float(rel[0])) + 3.6,
                f"β = {b:g}",
                cls="lbl halo",
                anchor="end",
                size=11,
                weight="600" if base else "400",
            )
        svg.text(
            top.x(X[0]) - 8,
            top.y(1.22),
            "average",
            cls="lbl halo",
            anchor="end",
            color=shade(t, 0.8),
            size=10.5,
            weight="600",
        )
        svg.text(
            top.x(X[0]) - 8,
            top.y(1.22) + 12.5,
            "effectiveness",
            cls="lbl halo",
            anchor="end",
            color=shade(t, 0.8),
            size=10.5,
            weight="600",
        )
        top.line(
            xs,
            np.append(cost[::4], cost[-1]),
            stroke=t["cost"],
            lw=2.5,
            clip=clip_top,
        )
        svg.text(
            top.x(172_000),
            top.y(1.22),
            "average cost",
            cls="lbl halo",
            color=cost_ink(t, theme),
            size=10.5,
            weight="600",
        )
        svg.text(
            top.x(172_000),
            top.y(1.22) + 12.5,
            "over cycle",
            cls="lbl halo",
            color=cost_ink(t, theme),
            size=10.5,
            weight="600",
        )
        top.baseline()

        _draw_cost_ratio(
            svg,
            low,
            p,
            c,
            t,
            theme,
            note="β: how much extra context helps",
            clip_id="clip-cost-low",
        )
        svg.text(
            low.x(fit.DEFAULT) + 8,
            low.y(0.435),
            f"Claude Code 400k default ({tokens(fit.DEFAULT)})",
            cls="lbl halo",
            color=default_label,
            size=11,
        )
        low.x_ticks([0, 200_000, 400_000, 600_000, 800_000], tokens)
        low.x_label("Compaction threshold (tokens)")
        svg.save(out / f"model-cost-{theme}.svg")

    return figures


def sensitivity(out, p, c, boot):
    """How far the most efficient threshold moves at the base case for β when each parameter is
    halved or doubled, and across its 90% interval over `boot`."""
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

    W, H = WIDTH, 454
    for theme, t in THEMES.items():
        svg = Svg(W, H, t)
        frame = Frame(
            svg, 22, 742, 54, 400, (100_000, fit.AUTO), (-0.45, len(order) - 0.15)
        )
        ink = shade(t, b)
        base_line_col = tint(ink, t["page"], 0.45 if theme == "light" else 0.55)

        svg.header(10, 22, f"Most efficient threshold at β = {b:g}")

        # Inline legend right-aligned on the title row, with wide spacing for fallback fonts.
        ly = 22
        lx = 418
        svg.add(
            f'<circle cx="{lx}" cy="{ly - 3.5}" r="3.8" fill="{t["page"]}" stroke="{ink}" stroke-width="1.7"/>'
        )
        svg.text(lx + 9, ly, "halved", cls="lbl-muted")
        lx += 72
        svg.add(f'<circle cx="{lx}" cy="{ly - 3.5}" r="3.8" fill="{ink}"/>')
        svg.text(lx + 9, ly, "doubled", cls="lbl-muted")
        lx += 82
        svg.add(
            f'<rect x="{lx - 4}" y="{ly - 6.8}" width="14" height="6.5" rx="1.5" fill="{ink}"/>'
        )
        svg.text(lx + 15, ly, "across its 90% interval", cls="lbl-muted")

        frame.x_grid(range(200_000, 900_001, 200_000))
        frame.vline(base, stroke=base_line_col, lw=1.1, dash="3 3")
        svg.text(
            frame.x(base) + 7,
            frame.y0 + 10,
            f"{tokens(base)}, with every parameter as measured",
            cls="lbl-muted halo",
        )

        for y, f in enumerate(order):
            lo, hi, ends = rows[f]
            yy = frame.y(y)
            svg.text(
                frame.x0,
                yy - 13,
                f'{_esc(symbols[f])}, <tspan class="lbl-muted">{_esc(names[f])}</tspan>',
                cls="lbl halo",
                weight="600",
                raw=True,
            )
            x_lo, x_hi = frame.x(lo), frame.x(hi)
            track = [
                f'<g id="sens-{f}" aria-label="{_esc(labels[f"sens-{f}"])}">',
                f'<line x1="{x_lo:.1f}" x2="{x_hi:.1f}" y1="{yy:.1f}" y2="{yy:.1f}" '
                f'stroke="{ink}" stroke-width="1.8" stroke-linecap="round"/>',
            ]
            if ends is not None:
                e0, e1 = frame.x(ends[0]), frame.x(ends[1])
                bw = max(e1 - e0, 4.5)
                ex = (e0 + e1) / 2 - bw / 2
                track.append(
                    f'<rect x="{ex:.1f}" y="{yy - 3.25:.1f}" width="{bw:.1f}" height="6.5" '
                    f'rx="1.5" fill="{ink}"/>'
                )
            track.append(
                f'<circle cx="{x_lo:.1f}" cy="{yy:.1f}" r="4.2" fill="{t["page"]}" stroke="{ink}" stroke-width="1.8"/>'
            )
            track.append(
                f'<circle cx="{x_hi:.1f}" cy="{yy:.1f}" r="4.2" fill="{ink}" stroke="{t["page"]}" stroke-width="1.4"/>'
            )
            track.append("</g>")
            svg.add("".join(track))

            left_v, right_v = min(lo, hi), max(lo, hi)
            svg.text(
                frame.x(left_v) - 9,
                yy + 3.8,
                tokens(left_v),
                cls="lbl halo",
                anchor="end",
                size=11,
            )
            if right_v >= fit.AUTO:
                svg.text(
                    frame.x(right_v),
                    yy + 18,
                    f'{tokens(right_v)}, <tspan class="lbl-muted">the end of the context window</tspan>',
                    cls="lbl halo",
                    anchor="end",
                    size=11,
                    raw=True,
                )
            else:
                svg.text(
                    frame.x(right_v) + 9,
                    yy + 3.8,
                    tokens(right_v),
                    cls="lbl halo",
                    size=11,
                )

        frame.baseline()
        frame.x_ticks(range(200_000, 900_001, 200_000), tokens)
        frame.x_label("Compaction threshold (tokens)")
        svg.save(out / f"model-sensitivity-{theme}.svg")


def thresholds(out, cost, effectiveness, BT, BX, p, c):
    """The most efficient threshold against β: the steady-state model and the turn-end replay, with
    90% bands, and reference lines."""
    bs = np.array(fit.CHART_BETAS)
    X = [fit.steady(p, c, b) for b in bs]
    start = min(fit.asks_from(p, c), fit.AUTO)
    T, BT = (np.minimum(v, fit.AUTO) for v in (fit.best(cost, effectiveness)[0], BT))

    W, H = WIDTH, 364
    for theme, t in THEMES.items():
        svg = Svg(W, H, t)
        frame = Frame(svg, 54, 742, 68, 312, (bs[0], bs[-1]), (0, 1_050_000))
        steady_col = tint(t["muted"], t["page"], 0.72 if theme == "light" else 0.78)
        steady_band = tint(steady_col, t["page"], 0.22 if theme == "light" else 0.28)
        replay_band = tint(t["ink"], t["page"], 0.11 if theme == "light" else 0.16)

        svg.header(10, 22, "Most efficient threshold (tokens)")

        ly = 42
        lx = 10
        svg.add(
            f'<line x1="{lx}" x2="{lx + 15}" y1="{ly - 3.5}" y2="{ly - 3.5}" '
            f'stroke="{t["ink"]}" stroke-width="2.2" stroke-linecap="round"/>'
        )
        svg.text(
            lx + 21,
            ly,
            "replay of the sessions, compacting at turn ends",
            cls="lbl-muted",
        )
        lx += 296
        svg.add(
            f'<line x1="{lx}" x2="{lx + 15}" y1="{ly - 3.5}" y2="{ly - 3.5}" '
            f'stroke="{steady_col}" stroke-width="1.8" stroke-linecap="round"/>'
        )
        svg.text(
            lx + 21, ly, "steady state, compacting at any request", cls="lbl-muted"
        )
        lx += 256
        svg.add(
            f'<rect x="{lx}" y="{ly - 8}" width="14" height="9" rx="1.5" fill="{replay_band}"/>'
        )
        svg.text(lx + 20, ly, "90% intervals", cls="lbl-muted")

        frame.y_grid([0, 250_000, 500_000, 750_000], fmt=tokens)

        # Draw 90% bands before reference lines so reference lines stay visible across the bands.
        for band, band_col in ((BX, steady_band), (BT, replay_band)):
            lo, hi = np.percentile(band, [5, 95], axis=0)
            frame.area(bs, lo, hi, fill=band_col)

        frame.hline(fit.AUTO, stroke=t["axis"], lw=0.9)
        frame.vline(fit.BASE, stroke=t["axis"], lw=0.9, dash="3 3")
        frame.hline(start, stroke=t["axis"], lw=0.9, dash="2 3")
        frame.hline(fit.DEFAULT, stroke=t["default"], lw=1.1, dash="4 3", opacity=0.85)

        for y, col, lw in ((X, steady_col, 1.8), (T, t["ink"], 2.3)):
            frame.line(bs, y, stroke=col, lw=lw)

        svg.text(
            frame.x0 + 6,
            frame.y(fit.AUTO) - 6,
            f"{tokens(fit.AUTO)}, the end of the context window",
            cls="lbl-muted",
        )
        svg.text(
            frame.x(fit.BASE) + 7,
            frame.y(55_000),
            f"base case, β = {fit.BASE:g}",
            cls="lbl-muted halo",
        )
        svg.text(
            frame.x1 - 4,
            frame.y(start) - 6,
            f"sparkjoy checks at turn ends from {tokens(start)}",
            cls="lbl-muted halo",
            anchor="end",
        )
        svg.text(
            frame.x1 - 4,
            frame.y(fit.DEFAULT) - 6,
            f"Claude Code 400k default ({tokens(fit.DEFAULT)})",
            cls="lbl halo",
            anchor="end",
            color=t["default"],
            size=11,
        )

        frame.baseline()
        frame.x_ticks([0, 0.2, 0.4, 0.6, 0.8, 1.0], lambda v: f"{v:g}")
        frame.x_label("β, how much extra context helps (0 = not at all, 1 = linearly)")
        svg.save(out / f"model-threshold-{theme}.svg")


def draw(out, p, c, boot, cost, effectiveness, BT, BX, parts_data):
    """Draw each chart the docstring lists into `out`, and return the figures the doc quotes from
    them, by chart."""
    out.mkdir(parents=True, exist_ok=True)
    figures = {
        "cycles": cycles(out, p, c),
        "inputs": inputs(out, p, c, parts_data),
        "payback": payback(out, p, c),
        "lapse": lapse(out, p, c, parts_data),
        "average": average(out, p, c),
        "idle": idle(out, p, c),
    }
    effectiveness_curve(out)
    figures["beta_threshold"] = beta_threshold(out, p, c)
    figures["cost"] = cost_curve(out, p, c)
    sensitivity(out, p, c, boot)
    thresholds(out, cost, effectiveness, BT, BX, p, c)
    return figures
