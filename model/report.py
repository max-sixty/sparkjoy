#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy>=2.1"]
# ///
"""Writes a page about what sparkjoy did in your Claude Code sessions, and opens it.

    uv run --script model/report.py                                  # the last 14 days
    uv run --script model/report.py --since 2026-11-01 --until 2026-11-08
    uv run --script model/report.py --no-open                        # write it without opening it

The page answers, in this order: what these sessions cost with sparkjoy and how often they
compacted in the middle of a turn, against Claude Code's 400K default and against keeping the full
1M window; how often they compacted, and who compacted them; where sparkjoy fell short, such as questions that missed
the prompt cache; each session, which opens into its questions and compactions; and the figures
fitted to these sessions beside sparkjoy's defaults. Before sparkjoy has compacted it opens on
what compacting where it would ask, with figures fitted to these sessions, would have saved, or
on why it had nothing to do.

It leaves out the sessions Claude Code compacted before 200k, as in a 200k context window, where
sparkjoy doesn't act. It reads, replays and fits with fit.py, so it opens only the transcripts
modified since --since, with their subagents', at low priority on every core. With --figures it
also saves, as JSON, the figures sparkjoy's question uses, fitted to the same sessions, to
figures.json in sparkjoy's data folder, $SPARKJOY_DATA, where hooks/register.ts reads them, or
to the file it names. It prints a short summary and the page's path.
"""

import argparse
import base64
import html
import json
import tempfile
import warnings
import webbrowser
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import fit
import numpy as np

RETURN = (
    3600  # seconds a session sits idle before taking it up again counts as a return
)
DOC = "https://github.com/max-sixty/sparkjoy/blob/main/docs/cost-model.md"
ASSETS = Path(__file__).resolve().parents[1] / "assets"
ROWS = 20  # the sessions the list shows until the reader asks for the rest
# A session with a 200k context window compacts at its end before the context reaches this, at
# about 165k in my sessions of January to March 2026, and Claude Code's idle compaction starts
# here.
SMALL = 200_000
KINDS = list(fit.KINDS.values())
# How the page names each verdict, from `judge` in hooks/register.ts: what the model answered.
ANSWER = {
    "compacted": "compact",
    "would compact": "compact (classify mode)",
    "kept": "keep",
    "unreadable": "unreadable",
    "no verdict": "no verdict",
    "dropped": "dropped",
    "failed": "failed",
}
MEANING = {
    "compacted": "The model said to compact, and sparkjoy began compacting.",
    "would compact": "The model said to compact, and sparkjoy, set to classify, left the context as it was.",
    "kept": "The model said to keep going.",
    "unreadable": "The model's reply wasn't the JSON the check asks for.",
    "no verdict": "The model gave no reply.",
    "dropped": "The conversation moved on before the reply came, so sparkjoy set it aside.",
    "failed": "An error stopped the check.",
}
# How the page groups the verdicts wherever it counts them (the checks table, the histogram and
# the printed summary): each group's swatch class, the verdicts in it, and its name.
ANSWERS = (
    ("compact", ("compacted", "would compact"), "compact"),
    ("keep", ("kept",), "keep"),
    ("other", ("dropped",), "dropped"),
    ("bad", ("failed", "unreadable", "no verdict"), "failed or no verdict"),
)
# How the page names who made a compaction, by its origin (fit.origin).
MADE_BY = {
    "sparkjoy": "sparkjoy",
    "auto": "Claude Code",
    "idle": "Claude Code",
    "user": "/compact",
    "other": "another tool",
}
# The ways of running these sessions the page compares, in its columns' order: as they ran, and
# replayed without sparkjoy's compactions at Claude Code's 400K default and at the full window.
ARMS = {"ran": "With sparkjoy", "default": "400K default", "full": "Full 1M window"}
# How docs/cost-model.md writes each measured figure.
SYMBOLS = {
    "K": "K",
    "P": "P",
    "N": "N",
    "g": "g",
    "out": "",
    "inp": "",
    "h": "h",
    "idle_lapsed": "ℓ",
    "idle_ended": "e",
}
# Context sizes at which the figures table compares the β threshold at a turn end.
BETA_AT = (300_000, 400_000, 500_000, 700_000)


@dataclass
class Row:
    """A session on the page, replayed as `fit.as_run` does."""

    s: fit.Session
    checks: float | None  # its questions' cost in dollars
    ran: fit.Run
    full: fit.Run
    default: fit.Run
    subagents: (
        float | None
    )  # what its subagents cost in dollars, None if any used an unpriced model


@dataclass
class Arm:
    """One way of running the sessions, summed over them."""

    usd: float  # over the sessions with a price
    # Over the same sessions, the work the requests got done (`work_levels`), in a unit common to
    # ARMS.
    work: float
    requests: int
    compactions: int  # every compaction (fit.Run.compactions)
    mid_turn: int  # of them, those in the middle of a turn


def mid_turn_samples(S):
    """Each mid-turn sample in `S` that recorded β, as `(session, verdict)`."""
    return [(s, v) for s in S for v in s.samples if v.beta is not None]


# Fewest mid-turn samples before `/sparkjoy report` replaces `fit.MID_BETA` with the user's
# median: at 5 samples, one or two noisy estimates cannot swing the median.
MIN_MID_SAMPLES = 5


def mid_turn_beta(rows):
    """Median β of logged mid-turn samples in `rows` once at least `MIN_MID_SAMPLES` exist, or
    `fit.MID_BETA` otherwise; returns `(mid_beta, sample_count)`."""
    betas = [v.beta for _, v in mid_turn_samples(r.s for r in rows)]
    if len(betas) >= MIN_MID_SAMPLES:
        return float(np.median(betas)), len(betas)
    return fit.MID_BETA, len(betas)


def priced_work(r, mid_beta):
    """A session's requests in each of ARMS, as `work_levels` counts them: each request's work at
    its turn's β (fit.judged_betas, fit.request_work, pricing mid-turn compactions at `mid_beta`),
    and the price of that work (fit.work_price). Over the requests that carry context in every arm;
    returns which those are too."""
    beta = fit.judged_betas(r.s)
    c = fit.prices(r.s.model, r.s.ttl)
    runs = {name: getattr(r, name) for name in ARMS}
    ok = np.all([run.trace > 0 for run in runs.values()], axis=0)
    work = {
        name: fit.request_work(r.s, run.trace, run.compacted, beta, mid_beta)[ok]
        for name, run in runs.items()
    }
    price = {name: fit.work_price(r.s, run.trace, c)[ok] for name, run in runs.items()}
    return ok, work, price


def work_levels(rows, mid_beta=None):
    """Each of ARMS' work done over the sessions with a price, in a unit common to them, by the
    GEKS index (`fit.geks`)."""
    if mid_beta is None:
        mid_beta, _ = mid_turn_beta(rows)
    parts = [priced_work(r, mid_beta) for r in rows if r.ran.usd is not None]
    if not parts:
        return dict.fromkeys(ARMS, 0.0)
    work = {name: np.concatenate([w[name] for _, w, _ in parts]) for name in ARMS}
    price = {name: np.concatenate([q[name] for _, _, q in parts]) for name in ARMS}
    return fit.geks(work, price)


def arms(rows, mid_beta=None):
    """Each of ARMS, summed over the sessions, its cost and work done over those with a price. In
    the middle of a turn are decided compactions (sparkjoy and Claude Code, `Run.compacted`). A
    /compact comes at a turn's start."""
    levels = work_levels(rows, mid_beta)
    out = {}
    for name in ARMS:
        usd = 0.0
        requests = made = mid = 0
        for r in rows:
            run = getattr(r, name)
            if r.ran.usd is not None:
                usd += run.usd
            requests += len(run.trace)
            made += run.compactions
            mid += int(fit.mid_turn(r.s, run.compacted > 0).sum())
        out[name] = Arm(usd, levels[name], requests, made, mid)
    return out


def moment(v):
    """What prompted the question: "idle" for a session that sat idle, "turn end", or "" for a
    failure, whose line doesn't say."""
    return "" if v.tokens is None else "idle" if v.idle else "turn end"


def asking(s):
    """The answer that asked for each of sparkjoy's compactions in the session, by when the
    compaction ended: the latest answer to compact in the ten minutes before it. An earlier answer
    whose compaction Claude Code refused, as it does once a new turn has started, asked for none."""
    asked = [v for v in s.verdicts if v.kind == "compacted"]
    return {
        t: max(found, key=lambda v: v.t)
        for t, by, _ in s.compactions
        if by == "sparkjoy" and (found := [v for v in asked if 0 <= t - v.t <= 600])
    }


def made_at(s):
    """Each compaction in the session as it ran: (when it ended, who made it, the context before it
    or None, whether it came in the middle of a turn, and for sparkjoy's, whether an idle question
    asked for it)."""
    asked = asking(s)
    out = []
    for t, by, before in s.compactions:
        j = int(np.searchsorted(s.t, t))  # the first request after it
        mid = 0 < j <= len(s.t) and not s.end[j - 1]
        v = asked.get(t) if by == "sparkjoy" else None
        out.append((t, by, before, mid, bool(v and v.idle)))
    return out


def who(by, idle):
    """The row of the compactions table a compaction counts in."""
    if by == "sparkjoy":
        return "sparkjoy, in an idle session" if idle else "sparkjoy, at a turn end"
    return {
        "auto": "Claude Code, at its own threshold",
        "idle": "Claude Code, in an idle session",
        "user": "/compact",
        "other": "Another tool",
    }[by]


def follows(S):
    """What came after each compaction sparkjoy made, by its session's next request, for compactions
    at a turn end and in an idle session: "warm" where, without the compaction, that request would
    still have found the prompt cache (fit.lapsed, which times the cache from the request before,
    or for an idle compaction from its question, which renewed the cache);
    "lapsed" where it would have found it gone; and "none" where no request has come yet, in the
    window or since."""
    out = {"turn end": Counter(), "idle": Counter()}
    for s in S:
        lapsed = fit.lapsed(s, s.ttl)
        asked = asking(s)
        for t, by, _, _, idle in made_at(s):
            if by != "sparkjoy":
                continue
            n = out["idle" if idle else "turn end"]
            j = np.searchsorted(s.t, t)
            nxt = s.t[j] if j < len(s.t) else s.resumed
            if nxt is None:
                n["none"] += 1
            elif idle:
                # The idle question read the context, so without the compaction the cache would
                # have lived `ttl` from it.
                n["lapsed" if nxt - asked[t].t > s.ttl else "warm"] += 1
            elif j < len(s.t):
                n["lapsed" if lapsed[j] else "warm"] += 1
            else:
                n["lapsed" if nxt - s.t[-1] > s.ttl else "warm"] += 1
    return out


@dataclass
class Return:
    """A request that took up a context of `returns`' floor or more after RETURN seconds idle."""

    s: fit.Session
    j: int  # the request
    context: int  # the context the session was left with
    # What happened in between: "turn end" or "idle" for sparkjoy compacting then, "Claude Code",
    # "/compact" or "another tool" for another's compaction, "kept" where sparkjoy asked and the
    # model said keep, or "not asked".
    then: str
    rewrote: bool  # the request wrote the whole uncompacted context to the cache again
    # What compacting while the session sat idle would have saved over writing the whole context
    # again: that write, less the idle question, the compaction's summary and the write of the
    # smaller context after it, in dollars; None for a model with no price here.
    usd: float | None


def returns(S, floor, p):
    """Each Return in these sessions to a context of `floor` or more, newest first, with what an
    idle compaction would have saved by the figures `p`."""
    rows = []
    for s in S:
        c = fit.prices(s.model, s.ttl) if s.model in fit.PRICES else None
        made = {
            int(np.searchsorted(s.t, t)): (by, idle) for t, by, _, _, idle in made_at(s)
        }
        for j in np.flatnonzero(s.idle >= RETURN):  # idle[0] is 0, so j > 0
            context = s.size[j - 1] + s.out[j - 1]
            if context < floor:
                continue
            if j in made:
                by, idle = made[j]
                then = (
                    ("idle" if idle else "turn end")
                    if by == "sparkjoy"
                    else MADE_BY[by]
                )
            else:
                asked = [v for v in s.verdicts if v.idle and s.t[j - 1] < v.t < s.t[j]]
                then = "kept" if asked else "not asked"
            rewrote = j not in made and s.write[j] > 0.5 * s.size[j]
            rows.append(
                Return(
                    s,
                    j,
                    int(context),
                    then,
                    rewrote,
                    c
                    and c.read
                    * (
                        c.write * s.write[j]
                        - fit.question(context, c)
                        - context
                        - c.output * p.N
                        - c.write * (p.K - p.P)
                    ),
                )
            )
    return sorted(rows, key=lambda r: -r.s.t[r.j])


@dataclass
class Miss:
    """A question that missed the prompt cache."""

    s: fit.Session
    v: fit.Verdict
    # The sessions, this one included, that sent a request between the turn end the question was
    # asked after and the question, and those of them that wrote their whole context to the cache
    # again within its lifetime, as each session does after Claude Code signs in to another
    # account. None where the window holds no turn end of the session before the question.
    active: int | None
    lost: int | None
    others: int | None  # of `lost`, the sessions other than this one
    usd: (
        float | None
    )  # what reading the rest from a cache write cost over reading it all


def misses(found, verdicts):
    """Each question in `verdicts` that missed the prompt cache, in their order, with the other
    sessions of `found` that lost their cache meanwhile (Miss)."""
    missed = [(s, v) for s, v in verdicts if v.missed]
    if not missed:
        return []
    t = np.concatenate([s.t for s in found])
    who = np.concatenate([np.full(len(s.t), i) for i, s in enumerate(found)])
    lost = np.concatenate([s.rewrote & (s.gap < s.ttl) for s in found])
    index = {id(s): i for i, s in enumerate(found)}
    rows = []
    for s, v in missed:
        read, total = v.missed
        c = fit.prices(s.model, s.ttl) if s.model in fit.PRICES else None
        usd = c and (total - read) * (c.write - 1) * c.read
        ends = np.flatnonzero(s.end & (s.t < v.t))
        if not len(ends):
            rows.append(Miss(s, v, None, None, None, usd))
            continue
        # The turn end it was asked after: of those that ended in the minutes before it was asked
        # (a turn end's question comes within seconds, an idle one IDLE after), the latest whose
        # context, as the question states it, is nearest the question's.
        wait = 60 * (v.idle or 0) + 600
        near = ends[s.done[ends] >= v.t - wait]
        if v.tokens and len(near):
            gap = np.abs(s.size[near] - v.tokens)
            j = near[np.flatnonzero(gap == gap.min())[-1]]
        else:
            j = ends[-1]
        span = (t > s.done[j]) & (t <= v.t)
        gone = set(who[span & lost])
        rows.append(
            Miss(s, v, len(set(who[span])), len(gone), len(gone - {index[id(s)]}), usd)
        )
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
    """sparkjoy would have asked in the session with its default figures within the window: at a
    turn end whose last request read where it starts asking at turn ends or more, or after a turn
    end at which it sets its idle timer (`fit.idle_turn_ends`), once the session had sat idle as
    long as it waits for that turn's cache lifetime (`fit.idle_asked`)."""
    turn_end = s.end & (s.size >= fit.default_start()) & (s.done < s.until)
    idle = any(
        fit.idle_asked(s, j, ttl)
        for j, ttl in fit.idle_turn_ends(s, fit.default_idle_start())
    )
    return bool(turn_end.any() or idle)


def usual_model(S):
    """The model most of the sessions' requests used, of those with a price here, or Opus 5.5."""
    use = Counter()
    for s in S:
        if s.model in fit.PRICES:
            use[s.model] += len(s.size)
    return use.most_common(1)[0][0] if use else "claude-opus-5-5"


def prepare(found):
    """The sessions of `found` sparkjoy can act in, leaving out those that compacted as in a 200k
    window (and all of them where the others show no sign of a larger one, as a verdict or a
    context past SMALL would), with the cost-model parameters `p`, prices `c`, usual `model` and
    cache lifetime `ttl` fitted to them (all None when the sessions hold no compactions)."""
    S = [s for s in found if not cramped(s)]
    if len(S) < len(found) and not any(s.verdicts or s.size.max() >= SMALL for s in S):
        S = []
    if not any(((s.kind == fit.USER) | (s.kind == fit.POLICY)).any() for s in S):
        return S, None, None, None, None
    ttl = fit.usual(s.ttl for s in S)
    model = usual_model(S)
    c = fit.prices(model, ttl)
    with (
        warnings.catch_warnings()
    ):  # a short window leaves some parameters without data
        warnings.simplefilter("ignore", RuntimeWarning)
        p = fit.measure(S, ttl, c)
    return S, p, c, model, ttl


def replayed(S, p, *, opened=None, subagents=None):
    """Replay `S` with `fit.as_run` at `p`, returning `(replays, rows)` where `replays` is False
    when `p` lacks finite K, P and N and each row carries unreplayed runs instead."""
    replays = p is not None and np.isfinite([p.K, p.P, p.N]).all()
    unreplayed = lambda s: fit.Run(
        None, s.size, np.zeros(len(s.size)), None, len(s.compactions)
    )
    subs = subagents if subagents is not None else [None] * len(S)
    rows = []
    for s, sub in zip(S, subs, strict=True):
        checks, ran, (full, default) = (
            fit.as_run(s, p, opened=opened)
            if replays
            else (None, unreplayed(s), [unreplayed(s)] * 2)
        )
        rows.append(Row(s, checks, ran, full, default, sub))
    return replays, rows


def thresholds(S, p, model, ttl):
    """Where sparkjoy asks with the figures fitted to these sessions, at `model`'s prices, as it
    would use them: each it can use, and its default for the rest (`fit.resolved`). It asks at turn
    ends from where the β threshold its question states first rises above 0 (fit.asks_from),
    and in idle sessions from where compacting one first costs less than keeping it
    (fit.idle_start). Then what the sessions cost in dollars compacting wherever sparkjoy asks,
    its questions included, from there, from where it asks with its default figures and never, and
    what the first two save per unit of effectiveness against never compacting, at the base case
    for β."""
    c = fit.prices(model, ttl)
    used, taken = fit.resolved(figures(p, c), figures(*fit.defaults()))
    q, cq = fit.priced(used)
    starts = (fit.asks_from(q, cq), fit.idle_start(q, cq))
    # Cost and effectiveness, summed over the sessions, for each policy.
    arms = {
        name: [v.sum() for v in fit.arm(S, p, c, ttl, threshold, idle=idle, asks=asks)]
        for name, (threshold, idle, asks) in (
            ("never", (np.inf, None, None)),
            ("fitted", (*starts, starts)),
            (
                "author",
                (
                    fit.default_start(),
                    fit.default_idle_start(),
                    (fit.default_start(), fit.default_idle_start()),
                ),
            ),
        )
    }
    unit = {name: cost / work for name, (cost, work) in arms.items()}
    return {
        "model": model,
        "ttl": ttl,
        # The figures sparkjoy would use, and the names of those it takes from these sessions.
        "figures": used,
        "taken": taken,
        # Where sparkjoy asks with them, at turn ends and in idle sessions.
        "starts": starts,
        "cost": {name: cost * c.read for name, (cost, _) in arms.items()},
        "saved": 1 - unit["fitted"] / unit["never"],
        "saved_author": 1 - unit["author"] / unit["never"],
        "compactions": p.compactions,
    }


# The biases the report recounts the turn-end verdicts at, beside the one the latest question took.
BIASES = (-2, -1, 0, 1, 2)


def recount(verdicts):
    """How the turn-end verdicts that recorded Claude's β, and that the conversation didn't move on
    from, would have gone at each bias in BIASES and at the latest question's own, by the rule each
    question states: compact where β is below the threshold. For each bias, where sparkjoy starts
    asking at a turn end with the latest question's figures, and how many of the verdicts would have
    compacted, with each question's figures and window. Also how many verdicts the rule gives as
    Claude gave them, at the thresholds their questions stated; the latest question's figures and
    window, which the chart draws its lines with; and each verdict's time, context, β and kind,
    which it draws as dots. None where no verdict recorded β.

    A β is below the threshold rounded to two decimals, as the question states it, exactly when the
    unrounded threshold is at least `fit.stated_above(β)`, so one `beta_is_cheapest` call at that
    value replays a verdict at another bias."""
    asked = [v for _, v in verdicts if v.turn_end and v.kind != "dropped"]
    if not asked:
        return None
    rule = lambda e, threshold: e.beta < threshold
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
                    fit.beta_is_cheapest(
                        q, cq, x, fit.stated_above(e.beta), bias, e.window
                    )
                    for x, e, (q, cq) in each
                ),
            )
            for bias in sorted({*BIASES, latest.bias})
        ],
        "verdicts": len(asked),
        "matched": sum(rule(e, e.threshold) == e.compact for _, e, _ in each),
        "priced": (p, c, latest.window),
        "answers": [(v.t, v.tokens, v.turn_end.beta, v.kind) for v in asked],
    }


# The figures sparkjoy's question uses, by the names of their constants in hooks/decision.ts, each
# with the Params field it comes from (None for one the report fits or prices), how the page names
# it and how it shows it.
FIGURES = (
    ("K", "K", "Context after a compaction", "tokens"),
    ("P", "P", "System prompt and tools within it", "tokens"),
    ("SUMMARY", "N", "Output of the request that writes the summary", "tokens"),
    ("G", "g", "Context a request adds", "count"),
    ("OUT", "out", "Output per request", "count"),
    ("IN", "inp", "Uncached input per request", "decimal"),
    ("READ", "h", "A context token's cost to a request, in cache reads", "ratio"),
    ("INPUT", None, "An uncached input token, in cache reads", "price"),
    ("WRITE", None, "A cache write, in cache reads", "price"),
    ("OUTPUT", None, "An output token, in cache reads", "price"),
    ("PRICE", None, "Dollars a million cached reads cost", "price"),
    (
        "LAPSED",
        "idle_lapsed",
        "Idle checks after which you returned once the cache had lapsed",
        "share",
    ),
    ("ENDED", "idle_ended", "Idle checks after which you never returned", "share"),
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


# Formatting.


def tokens(n):
    if n == np.inf:  # where sparkjoy's question's threshold is 0 at every size
        return "never"
    if n >= 1_000_000:
        return f"{n / 1e6:,.1f}M"
    return f"{n / 1000:,.1f}k" if n < 10_000 else f"{n / 1000:,.0f}k"


def in_cents(x):
    """Whether `usd` shows `x` to the cent: below $100, so that a share worked out from two amounts
    as shown (`as_shown`) is within half a percent of the amounts'."""
    return round(abs(x), 2) < 100


def usd(x):
    """Dollars, whole from $100, and to the cent below (`in_cents`)."""
    sign = "−" if x < 0 else ""
    return f"{sign}${abs(x):,.2f}" if in_cents(x) else f"{sign}${abs(x):,.0f}"


def as_shown(x):
    """The dollars `usd` shows for `x`, as a number, so that a figure worked out from amounts on
    the page agrees with them."""
    return round(x, 2) if in_cents(x) else round(x)


def dollars(x):
    """Whole dollars, as a column of a table shows every amount: "<$1" below 50 cents, nothing for
    none, and "—" for an amount with no price."""
    if x is None:
        return "—"
    if x == 0:
        return ""
    if abs(x) < 0.5:
        return "&lt;$1"
    return f"{'−' if x < 0 else ''}${abs(round(x)):,}"


def pct(share, sign=True):
    """A share as a percentage, to a tenth below 10%, with its sign where `sign`."""
    text = f"{abs(share):.0%}" if abs(share) >= 0.095 else f"{abs(share):.1%}"
    if not sign:
        return text
    return ("−" if share < 0 else "+") + text


def compare(ratio, noun="", *, digits=0, equal="as much", bold=False):
    """A ratio against 1 as a comparative phrase with its conjunction ('12% more than', 'as much
    as'), placing `noun` before the conjunction ('12% more work done than', 'as much work done
    as'). Rounds to `digits` decimal places of a percent so the phrase never reads '0% more' or
    '0% less'."""
    scale = 100 * 10**digits
    d = round(scale * (ratio - 1))
    if d:
        amount = f"{abs(d) / 10**digits:.{digits}f}% {'more' if d > 0 else 'less'}"
        conj = "than"
    else:
        amount = equal
        conj = "as"
    return f"{f'**{amount}**' if bold else amount}{f' {noun}' if noun else ''} {conj}"


def efficiency(a):
    """Each of `arms`' work done and work per dollar as the page shows them, in percent of the full
    window's: work done to a tenth, and work per dollar from that and the costs as `usd` shows
    them, so that a reader's own division agrees."""
    full = a["full"]
    out = {}
    for name, x in a.items():
        work = round(100 * x.work / full.work, 1)
        out[name] = (work, round(work * as_shown(full.usd) / as_shown(x.usd), 1))
    return out


def tallies(counts):
    """A cell for each of `counts`: the count, then its share of their sum in parentheses, to a
    tenth; "" for none. The parentheses keep a count and its share from reading as one number, as
    "97 5.7%" reads as 975.7%."""
    total = sum(counts)
    return [
        f'{k:,}<span class="share">({k / total:.1%})</span>' if k else ""
        for k in counts
    ]


def when(t):
    d = datetime.fromtimestamp(t).astimezone()
    return f"{d:%b} {d.day} {d:%H:%M}"


def day(t):
    d = datetime.fromtimestamp(t).astimezone()
    return f"{d:%b} {d.day}"


def days(since, until):
    a, b = since.astimezone(), until.astimezone()
    return f"{a:%b} {a.day}{f', {a.year}' if a.year != b.year else ''} to {b:%b} {b.day}, {b.year}"


def duration(seconds):
    if round(seconds) < 60:
        return f"{round(seconds)} s"
    h, m = divmod(round(seconds / 60), 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"


def model_name(model):
    if not model:
        return "an unnamed model"
    family, *version = model.removeprefix("claude-").split("-")
    return f"{family.title()} {'.'.join(version)}"


def times(k):
    return "once" if k == 1 else f"{k:,} times"


def plural(k, noun, nouns=None):
    return f"{k:,} {noun if k == 1 else nouns or noun + 's'}"


def esc(text):
    return html.escape(str(text), quote=True)


def bold(text):
    """A sentence as HTML, with what it puts between ** in bold."""
    return "".join(
        f"<b>{esc(part)}</b>" if i % 2 else esc(part)
        for i, part in enumerate(text.split("**"))
    )


def lead(found, S, verdicts, saving, unpriced, fitted, projects, priced=0, a=None):
    """The page's headline and the summary's first line, with what reads in bold between **: what
    these sessions cost with sparkjoy against the 400K default and the full window, the work they
    got done for each dollar against both (`efficiency` of the arms `a`), and how many of their
    compactions came in the middle of a turn with sparkjoy and at the default, where either made
    any; or, where it made no compaction, what compacting where it would ask with the fitted
    figures would have saved; or why it had nothing to do."""
    if not found:
        return (
            f"**No sessions to report.** No interactive Claude Code session of more than one "
            f"request in {projects} ran in this window."
        )
    n, small = len(S), len(found) - len(S)
    these = "this session" if n == 1 else f"these {n:,} sessions"
    whose = "this session's" if n == 1 else f"these {n:,} sessions'"
    compacted = sum(by == "sparkjoy" for s in S for _, by, _ in s.compactions)
    if not S:
        k = sum(map(cramped, found))
        cause = (
            f"before {tokens(SMALL)}, at the end of a 200k context window or of a smaller "
            "auto-compact window"
        )
        return (
            f"**sparkjoy can't act in {'this session' if small == 1 else f'these {small:,} sessions'}.** "
            + (
                f"{'It' if small == 1 else 'They'} compacted {cause}."
                if k == small
                else f"{k:,} of them compacted {cause}, and none of them passed {tokens(SMALL)}."
            )
            + f" sparkjoy acts only in sessions with a 1M window, from {tokens(fit.default_idle_start())}."
        )
    if saving:
        ran, full, default, _ = saving

        def than(x):
            a_, b_ = as_shown(ran), as_shown(x)
            return compare(
                a_ / b_,
                equal="the same" if a_ == b_ else "about the same",
                bold=True,
            )

        these = (
            these
            if priced == n
            else f"the {priced:,} of these {n:,} sessions on a model this report has a price for"
        )
        e = efficiency(a)
        per = lambda name, noun="": compare(e["ran"][1] / e[name][1], noun, bold=True)
        mid = (a["ran"].mid_turn, a["default"].mid_turn)
        return (
            f"With sparkjoy, the main {'conversation' if n == 1 else 'conversations'} of {these} "
            f"cost **{usd(ran)}**: "
            f"{than(full)} keeping the full 1M window and {than(default)} "
            "Claude Code's 400K default. By the cost model's estimate, for each dollar "
            f"{'it' if n == 1 and priced == n else 'they'} got {per('full', 'work done')} "
            f"at the full window and {per('default')} at the 400K default."
            + (
                f" **{mid[0]:,}** of {'its' if n == 1 and priced == n else 'their'} compactions came in the middle of a turn, against "
                f"**{mid[1]:,}** at the 400K default."
                if any(mid)
                else ""
            )
        )
    if unpriced:
        return (
            f"sparkjoy compacted only in sessions on {', '.join(unpriced)}, which this report has "
            "no price for."
        )
    if compacted:
        return (
            f"sparkjoy compacted {times(compacted)} in this window, and too few requests followed "
            "to replay what that saved."
        )
    if fitted:
        turn, idle = fitted["starts"]
        never, cost = fitted["cost"]["never"], fitted["cost"]["fitted"]
        k = round(100 * (1 - cost / never))
        return (
            f"Compacting at every turn end from {tokens(turn)} and in every idle session from "
            f"{tokens(idle)} would have "
            + (
                f"{'cut' if k > 0 else 'raised'} {whose} cost **from {usd(never)} to "
                f"{usd(cost)}** ({abs(k)}%) against compacting only at the end of the full window"
                if k
                else f"left {whose} cost at **{usd(never)}**, the cost of compacting only at the "
                "end of the full window"
            )
            + f", replayed at {model_name(fitted['model'])} list prices."
        )
    if verdicts:
        return f"sparkjoy gave {plural(len(verdicts), 'verdict')} in this window and compacted nothing."
    k = sum(map(reached, S))
    starts = (
        f"{tokens(fit.default_start())} at a turn end, or {tokens(fit.default_idle_start())} before the "
        "session sat idle"
    )
    other = "the other" if small else "these"
    return (
        f"No {'other ' if small else ''}session reached where sparkjoy checks by default: {starts}."
        if not k
        else f"sparkjoy logged no verdict in {'the other' if small else 'this'} session, which "
        f"reached where it checks by default: {starts}."
        if n == 1
        else f"sparkjoy logged no verdicts in {other} sessions. {k:,} of {other} {n:,} reached "
        f"where it checks by default: {starts}."
    )


# HTML pieces.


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


def mark(kind):
    return f'<span class="mark {kind.replace(" ", "-")}" aria-hidden="true"></span>'


def section(key, heading, note, *body):
    """A section of the page: its heading, a line saying what it shows, and its body."""
    note = f'<p class="note">{note}</p>' if note else ""
    return f'<section id="{key}"><h2>{heading}</h2>{note}{"".join(body)}</section>'


def table(head, rows, numeric=(), cls="", foot=None):
    """A table whose `numeric` columns align right. `head` cells may be HTML. A row given as a
    string rather than a list of cells heads the rows after it, across every column."""
    align = lambda i: ' class="num"' if i in numeric else ""
    th = "".join(f'<th scope="col"{align(i)}>{h}</th>' for i, h in enumerate(head))
    body = "".join(
        f'<tr class="group"><td colspan="{len(head)}">{row}</td></tr>'
        if isinstance(row, str)
        else "<tr>"
        + "".join(f"<td{align(i)}>{c}</td>" for i, c in enumerate(row))
        + "</tr>"
        for row in rows
    )
    tf = (
        "<tfoot><tr>"
        + "".join(f"<td{align(i)}>{c}</td>" for i, c in enumerate(foot))
        + "</tr></tfoot>"
        if foot
        else ""
    )
    return (
        f'<div class="scroll"><table class="{cls}"><thead><tr>{th}</tr></thead>'
        f"<tbody>{body}</tbody>{tf}</table></div>"
    )


def split(parts):
    """A thin bar the width of its column, split into `parts`, (class, count, label) each."""
    blocks = "".join(
        f'<span class="{cls}" style="flex-grow:{k}" title="{esc(label)}: {k:,}"></span>'
        for cls, k, label in parts
        if k
    )
    name = ", ".join(f"{label} {k:,}" for _, k, label in parts)
    return f'<span class="split" role="img" aria-label="{esc(name)}">{blocks}</span>'


def tile(value, label, sub=""):
    return (
        f'<div class="tile"><span class="label">{label}</span><b>{value}</b>'
        f'<span class="sub">{sub}</span></div>'
    )


def histogram(questions, marks):
    """Questions by the context they were asked at, each bar split by the answer, as an SVG, with
    the questions from HI on in one bar. `questions` is [(context, kind)]; `marks` is
    [(tokens, label)], each drawn as a line across."""
    step, hi = 25_000, 800_000
    lo = min(max(step * int(min(x for x, _ in questions) // step), 0), hi)
    edges = np.arange(lo, hi + step, step)
    groups = ANSWERS
    counts = {
        g: np.histogram(
            np.minimum([x for x, k in questions if k in kinds], hi + step - 1),
            np.append(edges, hi + step),
        )[0]
        for g, kinds, _ in groups
    }
    total = sum(counts.values())
    steps = ticks(max(total.max(), 4))
    W, H, left, bottom, top = 900, 250, 48, 40, 44
    n = len(edges)
    slot = (W - left) / n
    width = min(slot - 2, 24)
    y = lambda v: H - bottom - v / steps[-1] * (H - bottom - top)
    x = lambda tok: left + (tok - lo) / step * slot
    parts = [
        f'<line class="grid" x1="{left}" x2="{W}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
        f'<text class="tick" x="{left - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{v:,.0f}</text>'
        for v in steps
    ]
    for i, start in enumerate(edges):
        base = 0
        cx = x(start) + (slot - width) / 2
        label = (
            f"{tokens(start)}+"
            if start == hi
            else f"{tokens(start)}–{tokens(start + step)}"
        )
        tip = ", ".join(
            f"{counts[g][i]:,} {name}" for g, _, name in groups if counts[g][i]
        )
        for g, _, _ in groups:
            k = counts[g][i]
            if not k:
                continue
            parts.append(
                f'<rect class="{g}" x="{cx:.1f}" y="{y(base + k):.1f}" width="{width:.1f}" '
                f'height="{y(base) - y(base + k):.1f}" rx="1.5"><title>{label}: {tip}</title></rect>'
            )
            base += k
        if start % 100_000 == 0 or start == hi:
            parts.append(
                f'<text class="tick" x="{x(start) + (slot / 2 if start == hi else 0):.1f}" '
                f'y="{H - bottom + 16}" text-anchor="middle">{label if start == hi else tokens(start)}</text>'
            )
    # Each mark's label on a line of its own above the bars, so near marks don't overlap.
    shown = [(at, text) for at, text in sorted(marks) if lo <= at <= hi]
    for row, (at, text) in enumerate(shown):
        mx = x(at)
        ly = top - 30 + 12 * (row % 3)
        flip = mx > W - 160
        parts.append(
            f'<line class="ref" x1="{mx:.1f}" x2="{mx:.1f}" y1="{ly + 3}" y2="{H - bottom}"/>'
            f'<text class="ref-label" x="{mx - 4 if flip else mx + 4:.1f}" y="{ly:.0f}" '
            f'text-anchor="{"end" if flip else "start"}">{esc(text)}</text>'
        )
    return (
        f'<svg class="chart" viewBox="0 0 {W} {H}" role="img" aria-label="Checks by the '
        f'context they ran at, split by verdict">{"".join(parts)}'
        f'<text class="axis" x="{(left + W) / 2:.0f}" y="{H - 4}" text-anchor="middle">context when '
        "checked</text></svg>"
    )


DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def daily(rows, since, until):
    """Each of ARMS' cost in dollars on each local day of the window, by the day of the request it
    counts at, over the sessions with a price, as [(day, {arm: dollars}, whether the window starts
    or ends within the day)]."""
    first, last = since.astimezone(), until.astimezone()
    out = {
        first.date() + timedelta(days=k): dict.fromkeys(ARMS, 0.0)
        for k in range((last.date() - first.date()).days + 1)
    }
    for r in rows:
        if r.ran.paid is None:
            continue
        days = [datetime.fromtimestamp(t).astimezone().date() for t in r.s.t]
        for name in ARMS:
            for d, x in zip(days, getattr(r, name).paid, strict=True):
                if d in out:
                    out[d][name] += x
    midnight = lambda t: t == t.replace(hour=0, minute=0, second=0, microsecond=0)
    partial = {t.date() for t in (first, last) if not midnight(t)}
    return [(d, v, d in partial) for d, v in out.items()]


def ticks(top, n=4):
    """Round steps from 0 that reach `top` in about `n` of them."""
    raw = max(top, 1e-9) / n
    step = 10 ** np.floor(np.log10(raw))
    step *= next(m for m in (1, 2, 2.5, 5, 10) if m * step >= raw)
    return np.arange(0, top + step, step)


def lines(days):
    """Each of ARMS' cost per day, as an SVG line chart."""
    W, H, left, bottom, top = 900, 210, 56, 26, 12
    peak = max(max(v.values()) for _, v, _ in days) or 1
    steps = ticks(peak)
    y = lambda v: H - bottom - v / steps[-1] * (H - bottom - top)
    x = lambda i: left + (i + 0.5) * (W - left) / len(days)
    parts = []
    for v in steps:
        parts.append(
            f'<line class="grid" x1="{left}" x2="{W}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
            f'<text class="tick" x="{left - 6}" y="{y(v) + 4:.1f}" text-anchor="end">'
            f"{f'${v:,.0f}' if steps[-1] >= 10 else usd(v)}</text>"
        )
    every = max(1, round(len(days) / 8))
    for i, (d, _, _) in enumerate(days):
        if i % every == 0:
            parts.append(
                f'<text class="tick" x="{x(i):.1f}" y="{H - 6}" text-anchor="middle">{d:%b} {d.day}</text>'
            )
    for name, label in ARMS.items():
        points = " ".join(
            f"{x(i):.1f},{y(v[name]):.1f}" for i, (_, v, _) in enumerate(days)
        )
        parts.append(f'<polyline class="l {name}" points="{points}"/>')
        parts += [
            f'<circle class="pt {name}{" partial" if part else ""}" cx="{x(i):.1f}" '
            f'cy="{y(v[name]):.1f}" r="3.5"><title>{d:%b} {d.day}'
            f"{' (partial day)' if part else ''}: {usd(v[name])}, {label}</title></circle>"
            for i, (d, v, part) in enumerate(days)
        ]
    return (
        f'<svg class="chart" viewBox="0 0 {W} {H}" role="img" aria-label="Cost per day with '
        f'sparkjoy, at the 400K default and at the full window">{"".join(parts)}</svg>'
    )


def work_against_cost(a, e):
    """Each of ARMS' work done against its cost, both in percent of the full window's, as a square
    SVG scatter, so that the two shares read alike, as the README's chart draws them: the diagonal
    through the full window along which work per dollar is the same, an arrow toward more work for
    less cost, and a hollow point at the 400K default's cost with the full window's work."""
    full = as_shown(a["full"].usd)
    point = {
        name: (100 * as_shown(x.usd) / full, e[name][0], e[name][1])
        for name, x in a.items()
    }
    side, left, bottom, top, right = 400, 52, 40, 12, 12
    W, H = left + side + right, top + side + bottom
    lo = 10 * np.floor(min(min(c, w) for c, w, _ in point.values()) / 10 - 0.5)
    hi = 105
    x = lambda v: left + (v - lo) / (hi - lo) * side
    y = lambda v: top + (hi - v) / (hi - lo) * side
    parts = [
        '<defs><marker id="head" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" '
        'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L8,4 L0,8" fill="none" '
        'class="head"/></marker></defs>'
    ]
    for v in np.arange(lo, hi, 10):
        parts.append(
            f'<line class="grid" x1="{left}" x2="{left + side}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
            f'<line class="grid" x1="{x(v):.1f}" x2="{x(v):.1f}" y1="{top}" y2="{top + side}"/>'
            f'<text class="tick" x="{left - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{v:.0f}%</text>'
            f'<text class="tick" x="{x(v):.1f}" y="{top + side + 16}" text-anchor="middle">'
            f"{v:.0f}%</text>"
        )
    # The diagonal, labelled along it below its middle, clear of the points above it.
    at = lo + 0.3 * (hi - lo)
    parts.append(
        f'<line class="ref" x1="{x(lo):.1f}" y1="{y(lo):.1f}" x2="{x(hi):.1f}" y2="{y(hi):.1f}" '
        'stroke-dasharray="4 4"/>'
        f'<text class="tick" x="{x(at) + 5:.1f}" y="{y(at) + 5:.1f}" text-anchor="middle" '
        f'dominant-baseline="hanging" transform="rotate(-45 {x(at) + 5:.1f} {y(at) + 5:.1f})">'
        "equal work per dollar</text>"
        f'<text class="axis" x="{left + side / 2:.0f}" y="{H - 4}" text-anchor="middle">'
        "cost, % of the full window's</text>"
        f'<text class="axis" x="12" y="{top + side / 2:.0f}" text-anchor="middle" '
        f'transform="rotate(-90 12 {top + side / 2:.0f})">work done, % of the full window\'s</text>'
    )

    def label(cx, cy, anchor, first, second, cls="tick"):
        """Two lines of text, their baselines from `cy` down, anchored at `cx`."""
        return "".join(
            f'<text class="{cls}" x="{cx:.1f}" y="{cy + 13 * i:.1f}" text-anchor="{anchor}">'
            f"{line}</text>"
            for i, line in enumerate((first, second))
        )

    # The direction cue in the open space at the upper left, between the hollow point and the
    # arms, pointing up and left, toward more work for less cost.
    tail = (x(lo + 0.15 * (hi - lo)), y(lo + 0.68 * (hi - lo)))
    head = (tail[0] - 30, tail[1] - 30)
    parts.append(
        f'<line class="cue" x1="{tail[0]:.1f}" y1="{tail[1]:.1f}" x2="{head[0]:.1f}" '
        f'y2="{head[1]:.1f}" marker-end="url(#head)"/>'
        f'<text class="tick" x="{tail[0] + 6:.1f}" y="{tail[1] - 6:.1f}">more efficient</text>'
    )
    cost, _, _ = point["default"]
    parts.append(
        f'<circle class="goal" cx="{x(cost):.1f}" cy="{y(100):.1f}" r="5">'
        "<title>The 400K default's cost with the full window's work</title></circle>"
        + label(
            x(cost) + 10,
            y(100) + 4,
            "start",
            "the 400K default's cost with the full",
            f"window's work, {100 * 100 / cost:.1f}% per dollar",
        )
    )
    # Each arm's label left of its point, clear of the diagonal right of and below them: the
    # default's below its point, sparkjoy's and the full window's above theirs.
    for name, (c, w, per) in point.items():
        parts.append(
            f'<circle class="pt {name}" cx="{x(c):.1f}" cy="{y(w):.1f}" r="5">'
            f"<title>{ARMS[name]}: cost {c:.1f}%, work done {w:.1f}%, work per dollar "
            f"{per:.1f}%</title></circle>"
            + label(
                x(c) - (10 if name != "full" else -4),
                y(w) + (16 if name == "default" else -22),
                "end",
                ARMS[name],
                f"{per:.1f}% per dollar",
                "ref-label",
            )
        )
    return (
        f'<svg class="chart square" viewBox="0 0 {W} {H}" role="img" aria-label="Work done against '
        f'cost with sparkjoy, at the 400K default and at the full window">{"".join(parts)}</svg>'
    )


def squeeze(trace, n=180):
    """`trace` in thousands of tokens, each as two base-36 digits, which the page's script reads
    back: every request where there are no more than 2n, and otherwise the least and the largest of
    each of `n` runs of requests, in the order they came, so each compaction's drop stays."""
    trace = np.asarray(trace, float)
    if len(trace) > 2 * n:
        starts = np.linspace(0, len(trace), n, endpoint=False).astype(int)
        points = []
        for run in np.split(trace, starts[1:]):
            lo, hi = run.argmin(), run.argmax()
            points += [run[lo], run[hi]] if lo < hi else [run[hi], run[lo]]
        trace = np.array(points)
    k = np.clip(np.round(trace / 1000), 0, 36**2 - 1).astype(int)
    return "".join(DIGITS[v // 36] + DIGITS[v % 36] for v in k)


# The dots on a session's chart, by what each marks: a question's answer, or another's compaction.
CODES = {
    "compacted": "c",
    "would compact": "w",
    "kept": "k",
    "dropped": "o",
    "failed": "f",
    "unreadable": "f",
    "no verdict": "f",
}


def chart_data(r, replayed):
    """What the page's script draws for a session: its context as it ran, logged, and where the
    sessions were `replayed`, at the 400K default and the full window; a dot for each question, at
    the request before it; and a mark for each compaction that wasn't sparkjoy's."""
    s = r.s
    answered = {id(v) for v in asking(s).values()}
    dots = []
    for v in s.verdicts:
        j = max(int(np.searchsorted(s.t, v.t)) - 1, 0)
        y = v.tokens or int(s.size[j])
        lone = v.kind == "compacted" and id(v) not in answered
        dots.append(
            [
                j,
                round(y / 1000),
                "w" if lone else CODES.get(v.kind, "o"),
                f"{when(v.t)} · {tokens(y)} · {ANSWER[v.kind]}"
                + (" · no compaction followed" if lone else ""),
            ]
        )
    for t, by, before, _, _ in made_at(s):
        if by != "sparkjoy":
            j = max(int(np.searchsorted(s.t, t)) - 1, 0)
            y = before or int(s.size[j])
            dots.append(
                [j, round(y / 1000), "x", f"{when(t)} · {tokens(y)} · {who(by, False)}"]
            )
    return {
        "n": len(s.size),
        "ran": squeeze(s.size),
        **(
            {"default": squeeze(r.default.trace), "full": squeeze(r.full.trace)}
            if replayed
            else {}
        ),
        "dots": dots,
        "from": when(s.t[0]),
        "to": when(s.t[-1]),
    }


def events(s):
    """The session's questions and compactions, newest first, as a table. Each answer to compact
    says whether a compaction followed it; a compaction of sparkjoy's that no answer asked for in
    the window, as one it finished after Claude Code restarted, has a row of its own."""
    made = made_at(s)
    asked = asking(s)
    answered = {id(v) for v in asked.values()}
    rows = []
    for v in s.verdicts:
        lone = v.kind == "compacted" and id(v) not in answered
        status = ' <span class="small">· no compaction followed</span>' if lone else ""
        rows.append(
            (
                v.t,
                when(v.t),
                "" if v.tokens is None else tokens(v.tokens),
                mark(
                    "would compact"
                    if lone
                    else "failed"
                    if CODES[v.kind] == "f"
                    else v.kind
                )
                + ANSWER[v.kind]
                + status
                + (' <span class="flag">missed the cache</span>' if v.missed else ""),
                "idle" if v.idle else moment(v),
                esc(v.reason),
            )
        )
    for t, by, before, mid, idle in made:
        if by == "sparkjoy" and t in asked:
            continue
        what = {
            "sparkjoy": "sparkjoy compacted",
            "auto": "Claude Code compacted",
            "idle": "Claude Code compacted",
            "user": "/compact ran",
            "other": "another tool compacted",
        }[by]
        at = "mid-turn" if mid else "idle" if by == "idle" or idle else ""
        rows.append(
            (
                t,
                when(t),
                "" if before is None else tokens(before),
                mark("square") + what,
                at,
                "",
            )
        )
    rows.sort(key=lambda r: -r[0])
    others = len(rows) - len(s.verdicts)
    things = " and ".join(
        plural(k, noun)
        for k, noun in ((len(s.verdicts), "check"), (others, "compaction"))
        if k
    )
    head = f'<p class="small">{things}, newest first.' + (
        " Each of sparkjoy's compactions shows on the verdict that triggered it."
        if any(by == "sparkjoy" for _, by, _ in s.compactions)
        else ""
    )
    head += "</p>"
    return head + table(
        ["When", "Context", "Verdict", "At", "Reason"],
        [r[1:] for r in rows],
        numeric=(1,),
        cls="events",
    )


def legend(replayed):
    """The legend of an opened session's chart, naming the replayed lines where there are any."""
    return (
        '<span class="legend"><span><i class="line ran"></i>'
        + ("with sparkjoy</span>" if replayed else "context per request</span>")
        + (
            '<span><i class="line default"></i>400K default</span>'
            '<span><i class="line full"></i>full 1M window</span>'
            if replayed
            else ""
        )
        + MARKS
    )


MARKS = (
    "".join(
        f"<span>{mark(k)}{label}</span>"
        for k, label in (
            ("compacted", "compact"),
            ("would compact", "compact, none followed"),
            ("kept", "keep"),
            ("other", "dropped"),
            ("square", "another's compaction"),
            ("failed", "failed or no verdict"),
        )
    )
    + "</span>"
)


def sessions_list(rows, replayed):
    """Every session, each a row that opens into its chart and its questions, sortable and
    searchable by the page's script."""
    data = {}
    items = []
    for i, r in enumerate(sorted(rows, key=lambda r: -(r.ran.usd or 0))):
        s = r.s
        data[i] = chart_data(r, replayed)
        model = "" if s.model == "claude-opus-5-5" else f" · {model_name(s.model)}"
        span = (
            day(s.t[0])
            if day(s.t[0]) == day(s.t[-1])
            else f"{day(s.t[0])}–{day(s.t[-1])}"
        )
        keys = {
            "search": f"{s.title} {span}{model}".lower(),
            "name": s.title.lower(),
            "last": f"{s.t[-1]:.0f}",
            "requests": len(s.size),
            "compactions": len(s.compactions),
            "questions": len(s.verdicts),
            "ran": f"{r.ran.usd or 0:.2f}",
            "default": f"{r.default.usd or 0:.2f}",
            "full": f"{r.full.usd or 0:.2f}",
            "subagents": f"{r.subagents or 0:.2f}",
        }
        attrs = " ".join(f'data-{k}="{esc(v)}"' for k, v in keys.items())
        body = (
            '<div class="detail">'
            + (
                f'<p class="small">Its subagents cost {dollars(r.subagents)} more, on top of '
                "each column.</p>"
                if r.subagents
                else ""
            )
            + f'<div class="big" data-i="{i}"></div>'
            + (
                events(s)
                if s.verdicts or s.compactions
                else '<p class="note">sparkjoy decided nothing in this session.</p>'
            )
            + "</div>"
        )
        items.append(
            f'<details class="session" id="s-{esc(s.path.stem)}" {attrs}'
            f"{' hidden="until-found"' if i >= ROWS else ''}>"
            f'<summary><span class="name"><span class="title">{esc(s.title)}</span>'
            f'<span class="meta">{span} · {len(s.size):,} requests{esc(model)}</span></span>'
            f'<span class="spark" data-i="{i}"></span>'
            f'<span class="num">{len(s.compactions) or ""}</span>'
            f'<span class="num">{len(s.verdicts) or ""}</span>'
            f'<span class="num strong">{dollars(r.ran.usd)}</span>'
            f'<span class="num">{dollars(r.default.usd)}</span>'
            f'<span class="num">{dollars(r.full.usd)}</span>'
            f'<span class="num">{dollars(r.subagents)}</span></summary>{body}</details>'
        )
    head = (
        '<div class="list-head" role="row">'
        + "".join(
            f'<button type="button" class="{cls}" data-sort="{key}">{label}</button>'
            if key
            else f'<span class="{cls}">{label}</span>'
            for key, label, cls in (
                ("name", "Session", "name"),
                (None, "Context per request", "spark-head"),
                ("compactions", "Compactions", "num"),
                ("questions", "Checks", "num"),
                ("ran", ARMS["ran"], "num"),
                ("default", ARMS["default"], "num"),
                ("full", ARMS["full"], "num"),
                ("subagents", "Subagents", "num"),
            )
        )
        + "</div>"
    )
    priced = [r for r in rows if r.ran.usd is not None]
    total = lambda f: sum(getattr(r, f).usd for r in priced)
    unpriced = len(rows) - len(priced)
    subs = [r.subagents for r in rows if r.subagents is not None]
    foot = (
        f'<div class="list-foot"><span class="name">All {plural(len(rows), "session")}'
        + (f", costs of the {len(priced):,} with a price" if unpriced else "")
        + "</span>"
        f'<span></span><span class="num">{sum(len(r.s.compactions) for r in rows):,}</span>'
        f'<span class="num">{sum(len(r.s.verdicts) for r in rows):,}</span>'
        f'<span class="num strong">{dollars(total("ran"))}</span>'
        f'<span class="num">{dollars(total("default"))}</span>'
        f'<span class="num">{dollars(total("full"))}</span>'
        f'<span class="num">{dollars(sum(subs)) if subs else "—"}</span></div>'
    )
    more = (
        f'<button type="button" class="more" data-total="{len(rows)}">Show all {len(rows):,} sessions</button>'
        if len(rows) > ROWS
        else ""
    )
    foot = more + foot
    search = (
        '<div class="list-tools"><input type="search" class="find" placeholder="Find a session" '
        'aria-label="Find a session"><span class="matches small" aria-live="polite"></span>'
        '<span class="legend"><span><i class="line ran"></i>context with sparkjoy</span>'
        '<span><i class="line full"></i>at the full 1M window</span></span></div>'
    )
    return (
        search
        + f'<template id="legend">{legend(replayed)}</template>'
        + f'<div class="list">{head}{"".join(items)}{foot}</div>',
        data,
    )


CSS = """
:root { color-scheme: light dark; --page: #ffffff; --ink: #16161a; --muted: #5d5c57; --faint: #8a8983;
  --rule: #e6e4df; --tile: #f6f5f2; --ran: #bf397a; --default: #257de0; --full: #d97757;
  --keep: #e9b3cc; --other: #a3a9b3; --bad: #d23b3c; --link: #b0306e; --hover: #faf9f7; }
@media (prefers-color-scheme: dark) { :root { --page: #0d1117; --ink: #f0efec; --muted: #a9a89f;
  --faint: #7d7c75; --rule: #2a2c31; --tile: #161b22; --ran: #e0569a; --default: #338ced;
  --full: #d57353; --keep: #a35a80; --other: #8d97a6; --bad: #eb6263; --link: #ec6da9; --hover: #12171e; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink);
  font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }
main { max-width: 960px; margin: 0 auto; padding: 28px 20px 80px; }
header { display: flex; align-items: center; justify-content: space-between; gap: 8px 20px;
  flex-wrap: wrap; padding-bottom: 14px;
  border-bottom: 1px solid var(--rule); }
h1 { margin: 0; line-height: 0; }
.logo { height: 30px; width: auto; }
.logo .accent { fill: var(--ran); }
.window { color: var(--muted); order: 3; flex-basis: 100%; margin-top: -8px; }
nav { display: flex; gap: 18px; flex-wrap: wrap; font-size: 13px; }
a { color: var(--link); text-decoration: none; }
a:hover { text-decoration: underline; }
h2 { font-size: 19px; margin: 44px 0 2px; letter-spacing: -0.01em; }
h3 { font-size: 14px; margin: 24px 0 6px; }
p { margin: 8px 0; }
.note { color: var(--muted); margin: 2px 0 14px; }
.small { font-size: 12.5px; color: var(--muted); }
.share { display: inline-block; min-width: 5.6em; font-size: 12.5px; color: var(--muted); }
.lead { font-size: 22px; line-height: 1.35; margin: 26px 0 18px; letter-spacing: -0.01em; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin: 0 0 26px; }
.tile { background: var(--tile); border-radius: 8px; padding: 12px 16px 14px; display: grid;
  grid-row: span 3; grid-template-rows: subgrid; row-gap: 2px; align-content: start; }
.tile .label { color: var(--muted); font-size: 12.5px; }
.tile b { font-size: 28px; font-weight: 600; margin: 2px 0; letter-spacing: -0.02em; }
.tile .sub { color: var(--muted); font-size: 12.5px; }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-size: 13px; }
th { text-align: left; font-weight: 500; color: var(--muted); border-bottom: 1px solid var(--rule);
  padding: 6px 10px; white-space: nowrap; vertical-align: bottom; }
td { border-bottom: 1px solid var(--rule); padding: 7px 10px; vertical-align: top; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
:is(th, td):first-child { padding-left: 0; } :is(th, td):last-child { padding-right: 0; }
tbody tr:hover { background: var(--hover); }
tfoot td { font-weight: 600; border-bottom: 0; }
@media (max-width: 600px) {
  th, th.num, td.num { white-space: normal; } th { font-size: 11px; }
  th, td, table.arms :is(td, th) { padding-left: 4px; padding-right: 4px; }
  table { font-size: 12px; } .share { display: block; min-width: 0; font-size: 11px; }
  td:has(> .split), table:has(.split) :is(th:empty:last-child, th .sw) { display: none; }
}
table.fit td:first-child { color: var(--ink); }
tr.group td { color: var(--muted); font-size: 12px; padding-top: 16px; border-bottom: 0; }
table.arms td:first-child, table.arms th:first-child { width: 46%; }
table.arms td.num, table.arms th.num { width: 18%; }
table.arms :is(td, th) { padding: 9px 12px; }
table.arms :is(td, th):first-child { padding-left: 0; } table.arms :is(td, th):last-child { padding-right: 0; }
table.arms :is(td, th):nth-child(2) { background: var(--tile); }
table.arms td:nth-child(2) { font-weight: 600; }
.hint { display: block; color: var(--muted); font-size: 12px; font-weight: 400; }
.arms th .key { display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 6px; }
.key.ran { background: var(--ran); } .key.default { background: var(--default); } .key.full { background: var(--full); }
.grid2 { display: grid; grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); gap: 28px; align-items: start; }
@media (max-width: 820px) { .grid2 { grid-template-columns: 1fr; } }
.chart { width: 100%; height: auto; display: block; }
.chart text { font-size: 11px; fill: var(--muted); font-family: inherit; }
.chart .grid { stroke: var(--rule); stroke-width: 1; }
.chart .ref { stroke: var(--ink); stroke-width: 1; stroke-opacity: 0.55; }
.chart .ref-label { fill: var(--ink); font-size: 11px; }
.chart text.axis { fill: var(--muted); }
.chart rect.compact { fill: var(--ran); } .chart rect.keep { fill: var(--keep); } .chart rect.other { fill: var(--other); }
.chart rect.bad { fill: var(--bad); }
.split { display: flex; gap: 2px; height: 8px; width: 100%; }
td:has(> .split) { width: 170px; }
.split span { border-radius: 4px; min-width: 1px; }
.split .compact { background: var(--ran); } .split .keep { background: var(--keep); }
.split .other { background: var(--other); } .split .bad { background: var(--bad); }
.split .warm { background: var(--keep); } .split .lapsed { background: var(--ran); } .split .none { background: var(--other); }
.legend { display: inline-flex; gap: 14px; flex-wrap: wrap; color: var(--muted); font-size: 12.5px; align-items: center; }
.chart + .legend { margin: 8px 0 18px; }
.legend i.line { display: inline-block; width: 14px; height: 0; border-top: 2px solid; vertical-align: 3px; margin-right: 5px; }
.key-list { list-style: none; padding: 0; margin: 8px 0; color: var(--muted); font-size: 13px; }
.key-list li { margin: 3px 0; } .key-list b { color: var(--ink); font-variant-numeric: tabular-nums; }
.key-list i.sw, .legend i.sw, th i.sw { display: inline-block; width: 10px; height: 10px; border-radius: 3px; vertical-align: -1px; margin-right: 5px; }
i.ran, i.compact, i.lapsed { color: var(--ran); background: var(--ran); }
i.default { color: var(--default); } i.full { color: var(--full); }
i.keep, i.warm { background: var(--keep); } i.other, i.none { background: var(--other); } i.bad { background: var(--bad); }
i.iqr { background: var(--rule); }
.legend i.bar { display: inline-block; width: 2px; height: 11px; background: var(--ink); vertical-align: -1px; margin-right: 5px; border-radius: 1px; }
.mark { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; background: var(--other); }
.mark.compacted { background: var(--ran); }
.mark.would-compact { background: color-mix(in srgb, var(--ran) 45%, var(--page)); }
.mark.kept { background: none; box-shadow: inset 0 0 0 1.5px var(--ran); }
.mark.failed { background: var(--bad); }
.mark.square { border-radius: 1px; }
.flag { color: var(--bad); font-size: 12px; margin-left: 4px; }
code { font-size: 12.5px; background: var(--tile); padding: 1px 4px; border-radius: 4px; }
/* Problems: each a row that opens into its cases. */
details.problem { border-bottom: 1px solid var(--rule); }
details.problem > summary, .problem-head { display: grid; grid-template-columns: 18px minmax(0, 1fr) 140px 90px;
  gap: 12px; padding: 10px 0; cursor: pointer; list-style: none; align-items: baseline; }
.problem-head { cursor: default; color: var(--muted); font-size: 12.5px; padding: 4px 0; border-bottom: 1px solid var(--rule); }
.problem-head .count { font-weight: 400; } .problem-head :is(.count, .cost) { text-align: right; }
@media (max-width: 600px) { details.problem > summary, .problem-head { grid-template-columns: 18px minmax(0, 1fr) 64px 56px; } }
details.problem > summary:hover { background: var(--hover); }
details.problem .count { text-align: right; font-variant-numeric: tabular-nums; font-weight: 600; }
details.problem .cost { text-align: right; color: var(--muted); font-variant-numeric: tabular-nums; }
details.problem .body { padding: 0 0 16px 30px; }
summary::-webkit-details-marker { display: none; }
summary .chev, .list summary::before { color: var(--faint); transition: transform .12s; display: inline-block; }
details[open] > summary .chev { transform: rotate(90deg); }
/* Sessions. */
.list-tools { display: flex; gap: 16px; align-items: center; flex-wrap: wrap; margin: 6px 0 10px; }
.find { font: inherit; padding: 5px 10px; border: 1px solid var(--rule); border-radius: 6px; background: var(--page);
  color: var(--ink); width: 220px; }
.list-head, .list summary, .list-foot { display: grid; gap: 10px; align-items: center;
  grid-template-columns: minmax(0, 1fr) 110px repeat(6, 66px); padding: 6px 0 6px 26px; }
.list-head { align-items: end; border-bottom: 1px solid var(--rule); position: sticky; top: 0; background: var(--page); z-index: 1; }
.list-head button { font: inherit; font-size: 12.5px; color: var(--muted); background: none; border: 0; padding: 0;
  cursor: pointer; text-align: left; }
.list-head button.num { text-align: right; }
.list-head button[aria-sort] { color: var(--ink); font-weight: 600; }
.list-head button[aria-sort="descending"]::after { content: "\\a0↓"; }
.list-head button[aria-sort="ascending"]::after { content: "\\a0↑"; }
.list-head .spark-head { font-size: 12.5px; color: var(--muted); }
details.session[hidden] { border: 0; }
details.session { scroll-margin-top: 40px; }
details.problem .body td:first-child, details.problem .body td:nth-child(3) { white-space: nowrap; }
details.session { border-bottom: 1px solid var(--rule); }
.list summary { cursor: pointer; list-style: none; position: relative; }
.list summary::before { content: "›"; position: absolute; left: 10px; top: 50%; margin-top: -11px; font-size: 16px; }
.list details[open] > summary::before { transform: rotate(90deg); }
.list summary:hover { background: var(--hover); }
.list .name { display: flex; flex-direction: column; min-width: 0; }
.list .title { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.list .meta { color: var(--muted); font-size: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.list .num { text-align: right; font-variant-numeric: tabular-nums; }
.list .strong { font-weight: 600; }
.list-foot { font-weight: 600; border-top: 1px solid var(--ink); }
.list-foot[hidden] { display: none; }
/* On a narrow screen the list keeps the name and the costs with and without sparkjoy. */
@media (max-width: 920px) {
  .list-head, .list summary, .list-foot { grid-template-columns: minmax(120px, 1fr) 64px 84px 84px 84px; }
  :is(.list-head, .list summary, .list-foot) > :is(:nth-child(2), :nth-child(4), :nth-child(8)) { display: none; }
  .list-tools .legend { display: none; }
}
/* On a phone, the name and the costs with sparkjoy and at the full window. */
@media (max-width: 600px) {
  .list-head, .list summary, .list-foot { grid-template-columns: minmax(0, 1fr) 72px 72px; }
  :is(.list-head, .list summary, .list-foot) > :is(:nth-child(3), :nth-child(6)) { display: none; }
}
.spark svg { display: block; }
.detail { padding: 4px 0 18px 26px; }
.detail .big svg { width: 100%; height: auto; display: block; margin: 4px 0 10px; }
.events { font-size: 12.5px; }
.events td:nth-child(-n+4) { white-space: nowrap; }
:is(.events, .boundary) td:last-child { min-width: 260px; }
.chart .iqr { fill: var(--rule); fill-opacity: 0.85; }
.chart .med { stroke: var(--ink); stroke-width: 2; stroke-linecap: round; }
.chart text.stream { fill: var(--ink); font-weight: 600; font-size: 12px; }
.chart.dotplot .d:not(.k) { stroke: none; }
.chart.dotplot .d.k { stroke-width: 1.3; }
.detail .scroll { max-height: 340px; overflow-y: auto; border-top: 1px solid var(--rule); }
.detail thead th { position: sticky; top: 0; background: var(--page); }
button.more { margin: 10px 0 10px 26px; font: inherit; font-size: 13px; color: var(--link); background: none;
  border: 1px solid var(--rule); border-radius: 6px; padding: 6px 12px; cursor: pointer; }
svg .l { fill: none; stroke-width: 1.6; stroke-linejoin: round; vector-effect: non-scaling-stroke; }
svg .l.ran { stroke: var(--ran); } svg .l.default { stroke: var(--default); stroke-width: 1.1; }
svg .l.full { stroke: var(--full); stroke-width: 1.1; }
svg .d { stroke: var(--page); stroke-width: 1.5; } svg .d.c { fill: var(--ran); } svg .d.w { fill: color-mix(in srgb, var(--ran) 45%, var(--page)); }
svg .d.k { fill: var(--page); stroke: var(--ran); } svg .d.o, svg .d.x { fill: var(--other); } svg .d.f { fill: var(--bad); }
.detail > .legend { margin: 6px 0 0; }
svg .g { stroke: var(--rule); }
.chart.square { max-width: 464px; }
.chart .cue { stroke: var(--muted); stroke-width: 1.2; } .chart .head { stroke: var(--muted); stroke-width: 1.2; }
.chart .iso { fill: none; stroke: var(--muted); stroke-width: 1.2; } .chart .iso.mine { stroke: var(--ink); stroke-width: 2; } .chart text.mine { fill: var(--ink); }
.chart circle.goal { fill: none; stroke: var(--muted); stroke-width: 1.5; stroke-dasharray: 3 2; }
.chart .l { stroke-width: 2; } .chart .pt { stroke: var(--page); stroke-width: 1.5; }
.chart .pt.ran { fill: var(--ran); } .chart .pt.default { fill: var(--default); } .chart .pt.full { fill: var(--full); }
.chart .pt.partial { fill: var(--page); stroke-width: 1.5; } .chart .pt.partial.ran { stroke: var(--ran); }
.chart .pt.partial.default { stroke: var(--default); } .chart .pt.partial.full { stroke: var(--full); } svg .t { fill: var(--muted); font-size: 11px; }
footer { margin-top: 48px; border-top: 1px solid var(--rule); padding-top: 12px; color: var(--muted); font-size: 12.5px; }
footer li { margin: 4px 0; }
"""

# Draws each session's charts from the data the page embeds, sorts and filters the sessions, and
# shows the rest of them on request.
SCRIPT = """
const data = JSON.parse(document.getElementById('data').textContent)
const NS = 'http://www.w3.org/2000/svg'
const el = (name, attrs, parent) => {
  const e = document.createElementNS(NS, name)
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v)
  if (parent) parent.appendChild(e)
  return e
}
function draw(d, W, H, pad, lines, full) {
  const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': 'Context per request',
    ...(full ? {} : { width: W, height: H }) })
  const [l, r, t, b] = pad
  const x = (i, n) => l + (n > 1 ? i / (n - 1) : 0) * (W - l - r)
  const y = k => H - b - Math.min(k, 1000) / 1000 * (H - t - b)
  if (full) {
    for (const k of [0, 250, 500, 750, 1000]) {
      el('line', { class: 'g', x1: l, x2: W - r, y1: y(k), y2: y(k) }, svg)
      el('text', { class: 't', x: l - 6, y: y(k) + 4, 'text-anchor': 'end' }, svg).textContent = k ? (k === 1000 ? '1M' : k + 'k') : '0'
    }
    el('text', { class: 't', x: l, y: H - 4 }, svg).textContent = d.from
    el('text', { class: 't', x: W - r, y: H - 4, 'text-anchor': 'end' }, svg).textContent = d.to + ` · ${d.n.toLocaleString()} requests`
  }
  for (const name of lines.filter(name => d[name])) {
    const v = d[name].match(/../g).map(p => parseInt(p, 36))
    el('polyline', { class: 'l ' + name, points: v.map((k, i) => `${x(i, v.length).toFixed(1)},${y(k).toFixed(1)}`).join(' ') }, svg)
  }
  const radius = d.dots.length > 150 ? 2.5 : d.dots.length > 60 ? 3 : 4
  if (full) for (const [j, k, code, tip] of d.dots) {
    // Another's compaction is a square, each answer a circle.
    const c = code === 'x'
      ? el('rect', { class: 'd x', x: x(j, d.n) - radius, y: y(k) - radius, width: 2 * radius, height: 2 * radius }, svg)
      : el('circle', { class: 'd ' + code, cx: x(j, d.n), cy: y(k), r: radius }, svg)
    el('title', {}, c).textContent = tip
  }
  return svg
}
for (const box of document.querySelectorAll('.spark[data-i]'))
  box.appendChild(draw(data[box.dataset.i], 110, 30, [1, 1, 2, 2], ['full', 'ran'], false))
for (const det of document.querySelectorAll('details.session')) det.addEventListener('toggle', () => {
  const box = det.querySelector('.big')
  if (det.open && !box.firstChild) {
    box.before(document.getElementById('legend').content.cloneNode(true))
    box.appendChild(draw(data[box.dataset.i], 900, 190, [40, 2, 8, 22], ['full', 'default', 'ran'], true))
  }
})
const list = document.querySelector('.list')
if (list) {
  const rows = () => [...list.querySelectorAll('details.session')]
  const more = list.querySelector('button.more')
  const count = document.querySelector('.matches')
  let all = false
  // A session the search leaves out is hidden; one past the first __ROWS__ waits, findable, until
  // the reader shows them all or the browser's find reaches it.
  const limit = () => {
    const q = document.querySelector('.find').value.trim().toLowerCase()
    let shown = 0
    for (const d of rows()) {
      const match = !q || d.dataset.search.includes(q)
      if (!match) d.hidden = true
      else if (!all && !q && shown >= __ROWS__) d.setAttribute('hidden', 'until-found')
      else d.removeAttribute('hidden')
      if (match) shown++
    }
    count.textContent = q ? `${shown.toLocaleString()} of ${rows().length.toLocaleString()} sessions match` : ''
    list.querySelector('.list-foot').hidden = !!q
    if (more) {
      more.hidden = !!q
      more.textContent = all ? 'Show the first __ROWS__' : `Show all ${more.dataset.total} sessions`
    }
  }
  if (more) more.addEventListener('click', () => { all = !all; limit() })
  document.querySelector('.find').addEventListener('input', limit)
  const end = more || list.querySelector('.list-foot')
  for (const button of list.querySelectorAll('.list-head button[data-sort]')) button.addEventListener('click', () => {
    const key = button.dataset.sort
    const text = key === 'name'
    // A new column sorts names from A and figures from the largest; the same column again reverses.
    const was = button.getAttribute('aria-sort')
    const up = was ? was === 'descending' : text
    for (const b of list.querySelectorAll('.list-head button')) b.removeAttribute('aria-sort')
    button.setAttribute('aria-sort', up ? 'ascending' : 'descending')
    const value = d => text ? d.dataset[key] : parseFloat(d.dataset[key])
    const order = (a, b) => (value(a) > value(b) ? 1 : value(a) < value(b) ? -1 : 0) * (up ? 1 : -1)
    for (const d of rows().sort(order)) list.insertBefore(d, end)
    limit()
  })
  list.querySelector('.list-head button[data-sort="ran"]').setAttribute('aria-sort', 'descending')
  // A link to a session, from the shortfalls, clears the search and shows and opens it, each time
  // it's followed.
  const reveal = id => {
    const d = id && document.getElementById(id)
    if (!d || !d.matches('details.session')) return false
    const find = document.querySelector('.find')
    if (find.value) { find.value = ''; limit() }
    d.removeAttribute('hidden')
    d.open = true
    d.scrollIntoView()
    return true
  }
  document.addEventListener('click', e => {
    const a = e.target.closest('a[href^="#s-"]')
    if (a && reveal(a.getAttribute('href').slice(1))) {
      e.preventDefault()
      history.replaceState(null, '', a.getAttribute('href'))
    }
  })
  reveal(location.hash.slice(1))
}
""".replace("__ROWS__", str(ROWS))


def cache_lost(S):
    """Of the requests in these sessions' own conversations that came within the prompt cache's
    lifetime, those that found it gone and wrote the whole context again (fit.Session.rewrote),
    and how many came."""
    due = [(s.kind == fit.NORMAL) & (s.size > 50_000) & (s.gap < s.ttl) for s in S]
    lost = sum(int((s.rewrote & d).sum()) for s, d in zip(S, due, strict=True))
    return lost, sum(int(d.sum()) for d in due)


def glance(S, rows, misses_, verdicts, saving):
    """Tiles for what these sessions did beside their cost, which the headline gives: how often they
    compacted in the middle of a turn and at all, what sparkjoy's questions cost, and how often they
    missed the prompt cache against the main conversations' requests."""
    a = arms(rows)
    ran, default = a["ran"], a["default"]
    tiles = [
        tile(
            f"{ran.mid_turn:,}",
            "Mid-turn compactions",
            f"{default.mid_turn:,} at the 400K default, {a['full'].mid_turn:,} at the full window; "
            "fewer is better",
        ),
        tile(
            f"{ran.compactions:,}",
            "Compactions",
            f"one every {ran.requests / ran.compactions:,.0f} requests"
            + (
                f"; the 400K default would compact every "
                f"{default.requests / default.compactions:,.0f}"
                if default.compactions
                else ""
            )
            if ran.compactions
            else "none",
        ),
        tile(
            usd(saving[3]),
            "Cost of checks",
            f"{plural(len(verdicts), 'check')}"
            + (
                f" and {plural(samples, 'sample')} mid-turn"
                if (samples := sum(len(s.samples) for s in S))
                else ""
            )
            + f", {pct(saving[3] / ran.usd, False)} of the main conversations' cost",
        ),
    ]
    measured = sum(v.measured for _, v in verdicts)
    if measured:
        logged = [m for m in misses_ if m.v.measured]
        shared = sum(1 for m in logged if m.others)
        tiles.append(
            tile(
                pct(len(logged) / measured, sign=False),
                "Missed the prompt cache",
                f"{len(logged):,} of the {measured:,} checks whose cache use was logged"
                + (
                    f", {'all' if shared == len(logged) else shared} while other sessions lost "
                    "their cache too"
                    if shared
                    else ""
                ),
            )
        )
    return f'<div class="tiles">{"".join(tiles)}</div>'


def cost_section(rows, since, until):
    """What the sessions cost and got done in each of ARMS, side by side, with which way each row
    is better, and their cost per day."""
    a = arms(rows)
    e = efficiency(a)
    # Only the sessions whose own cost the Cost row adds.
    subs = [
        r.subagents for r in rows if r.subagents is not None and r.ran.usd is not None
    ]
    sub = sum(subs)
    covers = (
        ""
        if len(subs) == len(rows)
        else f", in the {len(subs):,} sessions with a price"
    )
    # The compactions every arm keeps, as the session ran: a typed /compact, or another tool's.
    kept = Counter(
        by for r in rows for _, by, _ in r.s.compactions if by not in fit.DECIDED
    )
    kept = " and ".join(
        plural(kept[by], noun)
        for by, noun in (
            ("user", "typed /compact"),
            ("other", "compaction by another tool"),
        )
        if kept[by]
    )

    def row(label, hint, cells):
        return [f'{label}<span class="hint">{hint}</span>', *cells]

    body = [
        row("Cost", "lower is better", [usd(x.usd) for x in a.values()]),
    ]
    if sub:
        # Each total from the figures as shown, so that the row adds up as the reader adds it.
        body.append(
            row(
                "With subagents",
                f"their {usd(sub)} is the same in each{covers}",
                [usd(as_shown(x.usd) + as_shown(sub)) for x in a.values()],
            )
        )
    body += [
        row(
            "Work done",
            "higher is better; more where Claude said the work needed the context",
            [f"{work:.1f}%" for work, _ in e.values()],
        ),
        row(
            "Work per dollar",
            "higher is better; work done ÷ the Cost row, relative to the full window",
            [f"{per:.1f}%" for _, per in e.values()],
        ),
        row(
            "Compactions in the middle of a turn",
            "fewer is better: each cuts off the work in progress",
            [f"{x.mid_turn:,}" for x in a.values()],
        ),
        row(
            "Compactions",
            "how often" + (f"; {kept} in each" if kept else ""),
            [
                f"{x.compactions:,}"
                + (
                    f'<span class="hint">one every {x.requests / x.compactions:,.0f} requests</span>'
                    if x.compactions
                    else ""
                )
                for x in a.values()
            ],
        ),
    ]
    head = [""] + [
        f'<span class="key {name}"></span>{label}' for name, label in ARMS.items()
    ]
    note = (
        f"The same {a['ran'].requests:,} requests as they ran with sparkjoy, and replayed without "
        "its compactions: at Claude Code's 400K default, which compacts after any request from "
        f"{tokens(fit.DEFAULT)}, and at the full 1M window, which compacts at about "
        f"{tokens(fit.AUTO)}."
    )
    mid_beta, mid_samples = mid_turn_beta(rows)
    if mid_samples >= MIN_MID_SAMPLES:
        mid_note = (
            f"Here {beta_text(mid_beta)} is the median of your "
            f"{plural(mid_samples, 'mid-turn sample')}."
        )
    elif mid_samples:
        mid_note = (
            f"Here {beta_text(mid_beta)} is sparkjoy's default until at least "
            f"{MIN_MID_SAMPLES} mid-turn samples are logged "
            f"(these sessions have {mid_samples})."
        )
    else:
        mid_note = (
            f"Here {beta_text(mid_beta)} is sparkjoy's default until at least "
            f"{MIN_MID_SAMPLES} mid-turn samples are logged."
        )
    out = (
        table(head, body, numeric=(1, 2, 3), cls="arms")
        + '<p class="small">Work done is what the <a href="'
        + DOC
        + "\">cost model</a> estimates the requests got done, as a share of the full window's: "
        "a request with context x does (x&nbsp;/&nbsp;1M)<sup>β</sup> of what it would with 1M, "
        "where β says how much the work gains from context. A turn after a verdict that gave β "
        "counts at that β, as if Claude's estimates were always right; every other turn counts at "
        f"{fit.BASE:g}. After a compaction in the middle of a turn, while the context stays "
        "below its size before the compaction (x<sub>before</sub>), each later request in that "
        "turn does (x&nbsp;/&nbsp;x<sub>before</sub>)<sup>b</sup> of what a request at "
        f"x<sub>before</sub> would have done, where b is the larger of {beta_text(mid_beta)} "
        f"and the turn's own β. {mid_note} "
        "Requests add up by what an ordinary request at their "
        "context costs, the context read from the cache plus input and output, so a compaction's "
        "summary and the cache write after it count as cost but not as work. Each pair of columns "
        "compares by the Fisher index of those prices, made consistent across the three columns as "
        "the GEKS index does.</p>"
        + "<h3>Work done against cost</h3>"
        + work_against_cost(a, e)
        + against_default(rows, a, e, mid_beta)
    )
    days = daily(rows, since, until)
    if len(days) > 1:
        out += (
            "<h3>Cost per day</h3>"
            + '<p class="small">Main conversations, checks included, subagents left out, each '
            "request on the day it was made. A hollow point marks a day the window starts or ends "
            "within.</p>"
            + lines(days)
            + '<p class="legend"><span><i class="line ran"></i>with sparkjoy</span>'
            '<span><i class="line default"></i>400K default</span>'
            '<span><i class="line full"></i>full 1M window</span></p>'
        )
    return section("cost", "Cost and effectiveness", note, out)


def against_default(rows, a, e, mid_beta):
    """Where the sessions with sparkjoy cost more or less than at the 400K default, and got more or
    less done, by the turns the difference came in: those a verdict judged, by its answer; those
    the default cuts in the middle; the rest; the request after each compaction in either; and
    sparkjoy's questions. Each column's All row is the difference the cost table shows, and "" where
    the sessions have no price."""
    labels = {
        "keep": "Turns after Claude said keep",
        "compact": "Turns after Claude said compact",
        "cut": "Turns with no check before them, which the 400K default cuts in the middle",
        "other": "Other turns with no check before them",
        "compaction": "The request after each compaction",
        "questions": "sparkjoy's checks",
    }
    # Requests, the context they carried with sparkjoy and at the default, and dollars.
    acc = {key: np.zeros(4) for key in labels}
    # Each request's row, its work and the price of its work in each arm (`priced_work`).
    parts = []
    for r in rows:
        if r.ran.usd is None:
            continue
        s, ran, default = r.s, r.ran, r.default
        c = fit.prices(s.model, s.ttl)
        asked = fit.asked(s, c) * c.read
        turn = fit.turn_of(s)
        mid = fit.mid_turn(s, default.compacted > 0)
        cut = np.zeros(turn[-1] + 1, bool)
        cut[turn[mid]] = True
        label = np.where(cut[turn], "cut", "other").astype(object)
        for j, v in enumerate(fit.judged(s)):
            if v is not None:
                label[j] = "keep" if v.kind == "kept" else "compact"
        after = (ran.compacted > 0) | (s.kind == fit.USER) | (default.compacted > 0)
        label[after] = "compaction"
        cost = ran.paid - asked - default.paid
        for key in labels:
            m = label == key
            acc[key] += (
                m.sum(),
                ran.trace[m].sum(),
                default.trace[m].sum(),
                cost[m].sum(),
            )
        acc["questions"][3] += asked.sum()
        ok, work, price = priced_work(r, mid_beta)
        parts.append((label[ok], work, price))
    r, d, full = a["ran"], a["default"], a["full"]
    if not full.work:
        return ""
    label = np.concatenate([x for x, _, _ in parts])
    work = {name: np.concatenate([w[name] for _, w, _ in parts]) for name in ARMS}
    price = {name: np.concatenate([q[name] for _, _, q in parts]) for name in ARMS}
    # Each row's part of the difference in work: its requests' terms in the exact additive split of
    # the Fisher index of sparkjoy's work over the default's, F - 1 = sum of v (ratio - 1) (Diewert,
    # 2002), in points of the full window's at the default's level. What the GEKS index adds to make
    # the three columns agree, the rest of the difference the cost table shows, is a row of its own.
    ratio = work["ran"] / work["default"]
    F = fit.fisher(work, price, "ran", "default")
    v = (
        price["default"] / price["default"].sum()
        + F**2 * price["ran"] / price["ran"].sum() / ratio
    ) / (1 + F)
    split = 100 * d.work / full.work * v * (ratio - 1)
    worked = {key: split[label == key].sum() for key in labels}
    agree = 100 * (r.work - d.work) / full.work - split.sum()
    keys = [key for key in labels if acc[key][0] or acc[key][3]]
    # To the cent where the cost table shows cents, as it does below $100.
    cents = in_cents(r.usd) or in_cents(d.usd)
    dollars_ = [round(acc[k][3], 2 if cents else 0) for k in keys]
    points = [round(worked[k], 1) for k in keys]
    signed = lambda x, text: ("+" if x > 0 else "−" if x < 0 else "") + text
    cells = lambda n, mine, theirs, d, w: [
        f"{int(n):,}" if n else "",
        tokens(mine / n) if n else "",
        tokens(theirs / n) if n else "",
        signed(d, f"${abs(d):,.2f}" if cents else f"${abs(d):,.0f}"),
        signed(w, f"{abs(w):.1f}") if n else "",
    ]
    body = [
        [labels[k], *cells(*acc[k][:3], d, w)]
        for k, d, w in zip(keys, dollars_, points, strict=True)
    ]
    if round(agree, 1):
        body.append(
            [
                "Making the three columns agree (the GEKS index)",
                *[""] * 4,
                signed(agree, f"{abs(agree):.1f}"),
            ]
        )
    total = sum(acc.values())
    foot = [
        "All",
        *cells(
            *total[:3],
            round(as_shown(r.usd) - as_shown(d.usd), 2),
            round(e["ran"][0] - e["default"][0], 1),
        ),
    ]
    return (
        "<h3>Against the 400K default</h3>"
        + table(
            [
                "",
                "Requests",
                "Mean context with sparkjoy",
                "Mean context at the 400K default",
                "Cost",
                "Work done, points",
            ],
            body,
            numeric=(1, 2, 3, 4, 5),
            foot=foot,
        )
        + "<p class=\"small\">Work done is in points of the full window's, each row's its "
        "requests' part of the Fisher index of sparkjoy's work over the default's. With sparkjoy the "
        f"requests carry {tokens(total[1] / total[0])} on average, against "
        f"{tokens(total[2] / total[0])} at the default, which is why they cost more. sparkjoy "
        "keeps more context than the default in the turns after Claude said keep, and in long turns that "
        "start below where it checks, which the default cuts in the middle and sparkjoy leaves to "
        "end.</p>"
    )


def compactions_section(S, verdicts, fitted):
    """How often the sessions compacted and who compacted them, what sparkjoy's questions
    answered, by what prompted them, and what came after its compactions."""
    made = [m for s in S for m in made_at(s)]
    by = {}
    for _, origin, before, mid, idle in made:
        by.setdefault(who(origin, idle), []).append((before, mid))
    order = [
        "sparkjoy, at a turn end",
        "sparkjoy, in an idle session",
        "Claude Code, at its own threshold",
        "Claude Code, in an idle session",
        "/compact",
        "Another tool",
    ]
    rows = [
        [
            name,
            f"{len(by[name]):,}",
            f"{sum(mid for _, mid in by[name]):,}"
            if any(m for _, m in by[name])
            else "",
            tokens(np.median(b)) if (b := [x for x, _ in by[name] if x]) else "—",
        ]
        for name in order
        if name in by
    ]
    contexts = [m[2] for m in made if m[2]]
    foot = [
        "All",
        f"{len(made):,}",
        f"{sum(m[3] for m in made):,}" if any(m[3] for m in made) else "",
        tokens(np.median(contexts)) if contexts else "—",
    ]
    who_table = (
        table(
            ["Who compacted", "Compactions", "Mid-turn", "Median context compacted"],
            rows,
            numeric=(1, 2, 3),
            foot=foot,
        )
        if made
        else "<p>No session compacted in this window.</p>"
    )

    # The questions, by what prompted them.
    groups = {
        "turn end": "At turn ends",
        "idle": "In idle sessions",
        "": "Not recorded",
    }
    counted = [
        (label, [v for _, v in verdicts if moment(v) == key])
        for key, label in groups.items()
    ]
    counted = [(label, vs) for label, vs in counted if vs]
    if len(counted) > 1:
        counted.append(("All", [v for _, v in verdicts]))
    q_rows = []
    for label, vs in counted:
        k = Counter(v.kind for v in vs)
        parts = [(cls, sum(k[x] for x in kinds), name) for cls, kinds, name in ANSWERS]
        cells = tallies([x for _, x, _ in parts])
        q_rows.append(
            [
                f"<b>{label}</b>" if label == "All" else label,
                f"{len(vs):,}",
                *cells,
                split(parts),
            ]
        )
    foot = q_rows.pop() if q_rows and q_rows[-1][0] == "<b>All</b>" else None
    if foot:
        foot[0] = "All"
    asked = (
        "<h3>sparkjoy's checks</h3>"
        + table(
            [
                "When checked",
                "Checks",
                *(
                    f'<i class="sw {cls}"></i>{name.capitalize()}'
                    for cls, _, name in ANSWERS
                ),
                "",
            ],
            q_rows,
            numeric=(1, 2, 3, 4, 5),
            foot=foot,
        )
        if q_rows
        else ""
    )
    said = sum(v.kind == "compacted" for _, v in verdicts)
    ran = sum(by == "sparkjoy" for s in S for _, by, _ in s.compactions)
    if q_rows:
        asked += (
            '<p class="small">A verdict is dropped when the conversation moved on before it came. '
            "A check failed or got no verdict when an error stopped it, or when Claude's reply "
            "was missing or not in the form the check asks for."
            + (
                f" {said:,} verdicts said compact and {ran:,} compactions followed: Claude Code "
                "refuses a compaction once a new turn has started, as when a notification arrives "
                "during the check, and sparkjoy checks again at the next turn end."
                if said > ran
                else ""
            )
            + "</p>"
        )
    defaults = (fit.default_start(), fit.default_idle_start())
    starts = fitted["starts"] if fitted else defaults
    whose = "fitted" if fitted else "default"
    sizes = [(v.tokens, v.kind) for _, v in verdicts if v.tokens]
    unsized = len(verdicts) - len(sizes)
    chart = (
        '<div class="hist"><h3>Checks by the context they ran at</h3>'
        + histogram(
            sizes,
            [
                (starts[1], f"idle, {whose}: {tokens(starts[1])}"),
                (starts[0], f"turn ends, {whose}: {tokens(starts[0])}"),
                (fit.DEFAULT, f"400K default compacts at {tokens(fit.DEFAULT)}"),
            ],
        )
        + '<p class="legend">'
        + "".join(
            f'<span><i class="sw {cls}"></i>{name}</span>' for cls, _, name in ANSWERS
        )
        + "</p>"
        + (
            f'<p class="small">{plural(unsized, "check")} recorded no context, so the chart '
            "leaves them out.</p>"
            if unsized
            else ""
        )
        + "</div>"
        if sizes
        else ""
    )
    after = follows(S)
    after_rows = []
    groups = [("turn end", "At turn ends"), ("idle", "In idle sessions")]
    if all(sum(after[key].values()) for key, _ in groups):
        after["all"] = after["turn end"] + after["idle"]
        groups.append(("all", "All"))
    for key, label in groups:
        k = after[key]
        n = sum(k.values())
        if n:
            counts = [k["lapsed"], k["warm"], k["none"]]
            after_rows.append(
                [
                    label,
                    f"{n:,}",
                    *tallies(counts),
                ]
            )
    after_html = (
        "<h3>What came after sparkjoy's compactions</h3>"
        + table(
            [
                "Compacted",
                "Compactions",
                "After the cache lapsed",
                "Before it lapsed",
                "No request since",
            ],
            after_rows[:2] if len(after_rows) == 3 else after_rows,
            numeric=(1, 2, 3, 4),
            foot=after_rows[2] if len(after_rows) == 3 else None,
        )
        + '<p class="small">Where the next request came after the cache lapsed, the '
        "compaction saved writing the whole context to the cache again. Where it came before, the "
        "compaction cost its summary and the cache write of the smaller context, and each request "
        "after it read less.</p>"
        if after_rows
        else ""
    )
    note = (
        "sparkjoy checks at a turn end from where compacting can first be worthwhile, and once a "
        f"session has sat idle ({fit.IDLE[3600] // 60} minutes on the 1-hour cache, "
        f"{fit.IDLE[300] // 60} on the 5-minute one) from a smaller size: by default from "
        f"{tokens(defaults[0])} and {tokens(defaults[1])}"
        + (
            f", and from {tokens(starts[0])} and {tokens(starts[1])} with the figures fitted "
            "below"
            if fitted
            else ""
        )
        + ". Each check here ran under the figures sparkjoy had at the time."
    )
    return section(
        "compactions",
        "Compactions",
        note,
        who_table,
        asked,
        chart,
        after_html,
    )


def problem(title, count, cost, body):
    return (
        f'<details class="problem"><summary><span class="chev">›</span><span>{title}</span>'
        f'<span class="count">{count}</span><span class="cost">{cost}</span></summary>'
        f'<div class="body">{body}</div></details>'
    )


def cents(x):
    """Dollars to the cent, as the tables of shortfalls show every amount."""
    return "" if x is None else f"{'−' if x < 0 else ''}${abs(x):,.2f}"


def link(s):
    """The session's title, linking to its row in the list of sessions."""
    return f'<a href="#s-{esc(s.path.stem)}">{esc(s.title)}</a>'


def asked_cost(s, v):
    """What a question cost in dollars, at its session's model's list prices, or 0 for a model
    with no price here or a question that names no context."""
    if s.model not in fit.PRICES or not v.tokens:
        return 0.0
    c = fit.prices(s.model, s.ttl)
    return fit.check(v, c) * c.read


def problems_section(S, verdicts, missed, rows, returned, floor):
    """Where sparkjoy fell short, each a row that opens into its cases: questions that missed the
    prompt cache or failed, answers that came too late, returns to a large context of `floor` or
    more with no idle question between, and sessions that cost more with it than at the full
    window.
    Each row's cost is what the cases cost over what they would have, as its rows say."""
    out = []
    measured = sum(v.measured for _, v in verdicts)
    if missed or measured:
        shared = [m for m in missed if m.others]
        lost, due = cache_lost(S)
        body = (
            "<p>A check reads the context from the prompt cache that its turn, or the session "
            "before it sat idle, left behind. Beside each miss are the sessions that sent a request "
            "between that turn's end and the check, this one included, and how many of them "
            "wrote their whole context to the cache again within its lifetime. Where other "
            "sessions did too, the cause was likely shared, as when Claude Code signs in to "
            "another account. If misses keep coming with no other session losing its cache, "
            "run <code>/sparkjoy bug</code> in one of their sessions. The cost is what reading the "
            "rest of the context from a cache write cost over reading it from the cache.</p>"
            + (
                f'<p class="small">For comparison, {lost:,} of the {due:,} requests these '
                "sessions made in their own conversations within the cache's lifetime "
                f"({pct(lost / due, False)}) found it gone and wrote their whole context to it "
                "again.</p>"
                if due
                else ""
            )
            + (
                table(
                    [
                        "When",
                        "Session",
                        "At",
                        "Of its input, read from the cache",
                        "Sessions active",
                        "Of them, lost their cache",
                        "Cost",
                    ],
                    [
                        [
                            when(m.v.t),
                            link(m.s),
                            f"idle {m.v.idle} min" if m.v.idle else "turn end",
                            f"{tokens(m.v.missed[0])} of {tokens(m.v.missed[1])}",
                            "—" if m.active is None else f"{m.active:,}",
                            "—" if m.lost is None else f"{m.lost:,}",
                            cents(m.usd),
                        ]
                        for m in missed
                    ],
                    numeric=(3, 4, 5, 6),
                )
                if missed
                else ""
            )
        )
        title = "Checks that missed the prompt cache" + (
            f" — {'all' if len(shared) == len(missed) else len(shared)} while other sessions "
            "lost their cache too"
            if shared
            else ""
        )
        k = sum(m.v.measured for m in missed)
        out.append(
            problem(
                title,
                f"{k:,} of {measured:,}"
                if measured and k == len(missed)
                else f"{len(missed):,} ({k:,} of {measured:,} logged)"
                if measured
                else f"{len(missed):,}",
                cents(sum(m.usd or 0 for m in missed)) if missed else "",
                body,
            )
        )
    failed = [
        (s, v) for s, v in verdicts if v.kind in ("failed", "unreadable", "no verdict")
    ]
    if failed:
        out.append(
            problem(
                "Checks that failed or got no verdict",
                f"{len(failed):,}",
                cents(sum(asked_cost(s, v) for s, v in failed)),
                "<p>The cost is what those checks cost.</p>"
                + table(
                    ["When", "Session", "Verdict", "What happened", "Cost"],
                    [
                        [
                            when(v.t),
                            link(s),
                            ANSWER[v.kind],
                            esc(v.reason),
                            cents(asked_cost(s, v)),
                        ]
                        for s, v in failed
                    ],
                    numeric=(4,),
                ),
            )
        )
    dropped = [(s, v) for s, v in verdicts if v.kind == "dropped"]
    if dropped:
        where = Counter(id(s) for s, _ in dropped)
        names = {id(s): s for s, _ in dropped}
        top = where.most_common(10)
        out.append(
            problem(
                "Verdicts that came after the conversation moved on, so sparkjoy set them aside",
                f"{len(dropped):,}",
                cents(sum(asked_cost(s, v) for s, v in dropped)),
                "<p>The cost is what those checks cost. "
                + (
                    f"The {len(top)} sessions with the most of them, of {len(where):,}:"
                    if len(where) > len(top)
                    else "By session:"
                )
                + "</p>"
                + table(
                    ["Session", "Dropped", "Of its checks", "Cost"],
                    [
                        [
                            link(names[i]),
                            f"{k:,}",
                            f"{len(names[i].verdicts):,}",
                            cents(
                                sum(asked_cost(s, v) for s, v in dropped if id(s) == i)
                            ),
                        ]
                        for i, k in top
                    ],
                    numeric=(1, 2, 3),
                ),
            )
        )
    # Those where compacting while the session sat idle would have cost less than writing the
    # whole context again.
    unasked = [
        r
        for r in returned
        if r.then == "not asked" and r.rewrote and r.usd is not None and r.usd > 0
    ]
    if unasked:
        out.append(
            problem(
                f"Returns after an hour or more idle to a context of {tokens(floor)} or more, "
                "with no idle check between",
                f"{len(unasked):,}",
                cents(sum(round(r.usd, 2) for r in unasked)),
                "<p>Each return wrote its whole context to the cache again. The cost is what "
                "compacting while the session sat idle would have saved: that write, less the "
                "compaction's summary and the write of the smaller context after it. "
                f"{tokens(floor)} is where sparkjoy checks idle sessions by default. It checks only "
                "while its session's Claude Code is running and awake, so a session closed, or a "
                "machine asleep, through the wait gets no check.</p>"
                + table(
                    ["When", "Session", "Idle", "Left at", "Wrote", "Cost"],
                    [
                        [
                            when(r.s.t[r.j]),
                            link(r.s),
                            duration(r.s.idle[r.j]),
                            tokens(r.context),
                            tokens(r.s.write[r.j]),
                            cents(r.usd),
                        ]
                        for r in sorted(unasked, key=lambda r: -(r.usd or 0))
                    ],
                    numeric=(2, 3, 4, 5),
                ),
            )
        )
    # Sessions sparkjoy asked or sampled in, since only there did it change what they cost.
    worse = [
        r
        for r in rows
        if (r.s.verdicts or r.s.samples)
        and r.ran.usd is not None
        and r.ran.usd > r.full.usd
    ]
    if worse:
        shown = sorted(worse, key=lambda r: r.full.usd - r.ran.usd)[:12]
        out.append(
            problem(
                "Sessions that cost more with sparkjoy than at the full window",
                f"{len(worse):,}",
                cents(sum(round(r.ran.usd, 2) - round(r.full.usd, 2) for r in worse)),
                "<p>The cost is what these sessions cost with sparkjoy over the full window. A "
                "compaction costs its summary and the cache write after it, so it costs more than "
                "it saves where the session ends, or moves on to other work, soon after; sparkjoy's "
                "checks, and any that missed the cache, add to it. "
                + (
                    f"The {len(shown)} that cost most more, of {len(worse):,}:"
                    if len(worse) > len(shown)
                    else ""
                )
                + "</p>"
                + table(
                    [
                        "Session",
                        "Compactions",
                        "With sparkjoy",
                        "Full 1M window",
                        "Difference",
                    ],
                    [
                        [
                            link(r.s),
                            f"{sum(by == 'sparkjoy' for _, by, _ in r.s.compactions):,}",
                            cents(r.ran.usd),
                            cents(r.full.usd),
                            cents(round(r.ran.usd, 2) - round(r.full.usd, 2)),
                        ]
                        for r in shown
                    ],
                    numeric=(1, 2, 3, 4),
                ),
            )
        )
    if not out:
        return ""
    head = (
        '<div class="problem-head"><span></span><span></span><span class="count">How many</span>'
        '<span class="cost">Cost</span></div>'
    )
    return section(
        "problems",
        "Where sparkjoy fell short",
        "Open a row for its cases. A case can count in more than one row, so the costs don't "
        "add up.",
        head,
        "".join(out),
    )


def figures_section(S, p, c, fitted, saved, kept_reason, saved_to):
    """The figures fitted to these sessions beside sparkjoy's defaults, and whether they were
    saved for the question to use."""
    dp, dc = fit.defaults()
    q, cq = fit.priced(fitted["figures"])
    turn, idle = fitted["starts"]
    default_figures = figures(dp, dc)
    mine = figures(p, c)
    # Measured here, but not a figure sparkjoy can use, so it keeps its default.
    unused = {name for name in mine if name not in fitted["taken"]}

    def show(kind, v):
        return {
            "tokens": tokens,
            "count": "{:,.0f}".format,
            "decimal": "{:.1f}".format,
            "ratio": "{:.3f}".format,
            "price": "{:g}".format,
            "share": "{:.0%}".format,
        }[kind](v)

    def shown(kind, v):
        """`v` rounded as `show` rounds it."""
        return {
            "tokens": round(v, -2) if v < 10_000 else round(v, -3),
            "count": round(v),
            "decimal": round(v, 1),
            "ratio": round(v, 3),
            "price": v,
            "share": round(v, 2),
        }[kind]

    def change(kind, a, b):
        """The change from `a` to `b` as they show, "same" where they show alike."""
        if not np.isfinite(b):
            return ""
        a, b = shown(kind, a), shown(kind, b)
        if kind == "share":
            return (
                "same"
                if a == b
                else f"{'+' if b > a else '−'}{abs(b - a) * 100:.0f} points"
            )
        return "same" if a == b or not a else pct(b / a - 1)

    def moved(a, b):
        """The change in tokens between two starts, as they show, to the thousand."""
        if not (np.isfinite(a) and np.isfinite(b)):
            return "same" if a == b else "—"
        d = round(b, -3) - round(a, -3)
        return "same" if not d else f"{'+' if d > 0 else '−'}{abs(d) / 1000:,.0f}k"

    rows = [
        [
            "At turn ends, from",
            tokens(fit.default_start()),
            tokens(turn),
            moved(fit.default_start(), turn),
        ],
        [
            "In idle sessions, from",
            tokens(fit.default_idle_start()),
            tokens(idle),
            moved(fit.default_idle_start(), idle),
        ],
    ]
    rows.insert(0, "Where sparkjoy checks")
    rows.append("At a turn end, compact when Claude puts the work ahead's β below this")
    for x in BETA_AT:
        a, b = fit.beta_threshold(dp, dc, x), fit.beta_threshold(q, cq, x)
        rows.append(
            [
                f"at {tokens(x)}",
                f"{a:.2f}",
                f"{b:.2f}",
                "same" if a == b else f"{'+' if b > a else '−'}{abs(b - a):.2f}",
            ]
        )
    rows.append(
        "In an idle session, compact when Claude puts the work ahead's β below this"
    )
    for x in BETA_AT:
        # As the idle question states it, to two decimals.
        a, b = round(fit.idle_beta(dp, dc, x), 2), round(fit.idle_beta(q, cq, x), 2)
        rows.append(
            [
                f"at {tokens(x)}",
                f"{a:.2f}",
                f"{b:.2f}",
                "same" if a == b else f"{'+' if b > a else '−'}{abs(b - a):.2f}",
            ]
        )
    rows.append("Measured in the sessions")
    for name, field, label, kind in FIGURES:
        if field is None:
            continue
        a, b = getattr(dp, field), getattr(p, field)
        rows.append(
            [
                f'{label} <span class="small">({SYMBOLS[field]})</span>'
                if SYMBOLS[field]
                else label,
                show(kind, a),
                show(kind, b) if np.isfinite(b) else "not measured",
                "default used" if name in unused else change(kind, a, b),
            ]
        )
    body = table(
        ["", "Default", "Your sessions", "Change"],
        rows,
        numeric=(1, 2, 3),
        cls="fit",
    )
    prices = (
        f"Priced at {model_name(fitted['model'])} list prices, "
        f"{'1-hour' if fitted['ttl'] == 3600 else '5-minute'} cache, where a cached read costs "
        f"${mine['PRICE'] * 1e6:.2f} a million: an output token costs "
        f"{mine['OUTPUT']:g} cache reads, a cache write {mine['WRITE']:g} and an uncached input token "
        f"{mine['INPUT']:g}"
        + (
            ", as the defaults do."
            if all(mine[k] == default_figures[k] for k in ("OUTPUT", "WRITE", "INPUT"))
            else f" (the defaults: {default_figures['OUTPUT']:g}, {default_figures['WRITE']:g} and "
            f"{default_figures['INPUT']:g})."
        )
    )
    more = lambda saved: compare(1 / (1 - saved), "work per dollar", digits=1)
    replay = (
        "A replay of these sessions at those prices compacts wherever sparkjoy checks, as if every "
        "verdict were compact. With your figures' starts, it gets "
        f"{more(fitted['saved'])} compacting only at the end of the full window; with the default "
        f"starts, it gets {more(fitted['saved_author'])} at the full window. "
        "The idle start is the size at which that replay costs least: compacting an idle session "
        "saves writing its context again, which work done doesn't change."
    )
    status = (
        "Saved: from the next turn end, sparkjoy checks from these starts using these figures "
        "in place of its defaults"
        + (
            ", but for those marked “default used”, which it can't use."
            if unused
            else "."
        )
        if saved and saved_to == fit.DATA / "figures.json"
        else f"Saved to {esc(saved_to)}, which sparkjoy doesn't read."
        if saved
        else f"Not saved, so sparkjoy keeps the figures it has: {esc(kept_reason)}."
    )
    note = (
        f"Fitted to {'this session' if len(S) == 1 else f'these {len(S):,} sessions'}. The "
        f'<a href="{DOC}">cost model</a> explains each figure.'
    )
    return section(
        "figures",
        "Fitted figures",
        note,
        f'<p class="status">{status}</p>',
        body,
        f'<p class="small">{prices} {replay}</p>',
    )


# The biases the chart of the bias toward compacting draws a line for, beside the one last used.
DRAWN = (-2, 0, 2)


def bias_chart(biases):
    """The β below which sparkjoy's question tells Claude to compact at a turn end, against the
    context the session holds there, as an SVG line for each bias in DRAWN and the one last used,
    with the figures and window of the latest question; and a dot for each turn-end answer in the
    window that gave β, filled where Claude compacted."""
    p, c, window = biases["priced"]
    mine = biases["bias"]
    answers = biases["answers"]
    W, H, left, right, top, bottom = 900, 250, 52, 96, 10, 36
    x0, x1 = 100_000, window
    top_beta = max([1.0, *(np.ceil(b * 4) / 4 for _, _, b, _ in answers)])
    top_beta = min(top_beta, fit.BETA_TOP)
    bot_beta = min([0.0, *(np.floor(b * 4) / 4 for _, _, b, _ in answers)])
    bot_beta = max(bot_beta, -fit.BETA_TOP)
    step = 0.25
    if top_beta - bot_beta > 3:
        step = 0.5
        top_beta = min(fit.BETA_TOP, float(np.ceil(top_beta * 2) / 2))
        bot_beta = max(-fit.BETA_TOP, float(np.floor(bot_beta * 2) / 2))
    x = lambda v: left + (v - x0) / (x1 - x0) * (W - left - right)
    y = lambda b: top + (top_beta - b) / (top_beta - bot_beta) * (H - top - bottom)
    parts = []
    for b in np.arange(bot_beta, top_beta + 1e-9, step):
        tick = beta_text(b, "g")
        cls = "ref" if b == 0 and bot_beta < 0 else "grid"
        parts.append(
            f'<line class="{cls}" x1="{left}" x2="{W - right}" y1="{y(b):.1f}" y2="{y(b):.1f}"/>'
            f'<text class="tick" x="{left - 6}" y="{y(b) + 4:.1f}" text-anchor="end">{tick}</text>'
        )
    for v in range(x0, x1 + 1, 100_000):
        parts.append(
            f'<text class="tick" x="{x(v):.1f}" y="{H - bottom + 16}" text-anchor="middle">'
            f"{tokens(v) if v < 1_000_000 else '1M'}</text>"
        )
    parts.append(
        f'<text class="axis" x="{(left + W - right) / 2:.0f}" y="{H - 4}" text-anchor="middle">'
        "context at a turn end</text>"
        f'<text class="axis" x="12" y="{(top + H - bottom) / 2:.0f}" text-anchor="middle" '
        f'transform="rotate(-90 12 {(top + H - bottom) / 2:.0f})">β</text>'
        # Which side of a line is which: work whose β lies below it compacts.
        f'<text class="axis" x="{x(0.8 * x1):.0f}" y="{y(0.1):.0f}" text-anchor="middle">'
        "β below the line: Claude compacts</text>"
        f'<text class="axis" x="{x(0.6 * x1):.0f}" y="{y(0.92 * top_beta):.0f}" '
        'text-anchor="middle">β above the line: Claude keeps the context</text>'
    )
    ends = []
    # Each line from where sparkjoy starts asking at that bias, where its β threshold leaves 0, to
    # the end of the context window, where the session compacts whatever the work.
    for bias in sorted({*DRAWN, mine}):
        start = fit.asks_from(p, c, bias, window)
        if not np.isfinite(start):
            continue
        xs = [start, *range(int(start // 5_000 + 1) * 5_000, fit.AUTO, 5_000)]
        bs = [fit.beta_below(p, c, v, bias, window) for v in xs]
        points = " ".join(f"{x(v):.1f},{y(b):.1f}" for v, b in zip(xs, bs, strict=True))
        cls = "iso mine" if bias == mine else "iso"
        name = f"bias {beta_text(bias, 'g')}" + (", last used" if bias == mine else "")
        parts.append(
            f'<polyline class="{cls}" points="{x(start):.1f},{y(0):.1f} {points}">'
            f"<title>{name}: checks from {tokens(start)}</title></polyline>"
        )
        ends.append((y(bs[-1]), name, bias == mine))
    # The lines end close together, so their labels stack in the lines' order, 13px apart, around
    # where the lines end.
    ends.sort()
    middle = np.mean([at for at, _, _ in ends])
    for i, (_, name, is_mine) in enumerate(ends):
        parts.append(
            f'<text class="tick{" mine" if is_mine else ""}" x="{x(fit.AUTO) + 6:.1f}" '
            f'y="{middle + 13 * (i - (len(ends) - 1) / 2) + 4:.1f}">{name}</text>'
        )
    for t, at, b, kind in answers:
        code = "k" if kind == "kept" else "c"
        parts.append(
            f'<circle class="d {code}" cx="{x(min(at, x1)):.1f}" cy="{y(max(bot_beta, min(b, top_beta))):.1f}" '
            f'r="4"><title>{when(t)} · {tokens(at)} · β {beta_text(b, "g")} · {ANSWER[kind]}</title></circle>'
        )
    return (
        f'<svg class="chart" viewBox="0 0 {W} {H}" role="img" aria-label="The β below which '
        f'Claude compacts at a turn end, against the context, at each bias toward compacting">'
        f"{''.join(parts)}</svg>"
    )


def bias_section(biases):
    """At each bias toward compacting in BIASES and the one last used, where sparkjoy starts asking at a turn
    end and how many of the window's turn-end verdicts would have compacted (`recount`)."""
    n = biases["verdicts"]
    mine = lambda bias, cell: f"<b>{cell}</b>" if bias == biases["bias"] else cell
    rows = [
        [
            mine(
                bias, f"{bias:g}" + (" (last used)" if bias == biases["bias"] else "")
            ),
            mine(bias, tokens(start)),
            mine(bias, f"{compacted:,} of {n:,}"),
        ]
        for bias, start, compacted in biases["rows"]
    ]
    answers = biases["answers"]
    note = (
        "The bias toward compacting sets how readily Claude compacts at a turn end. Each check asks "
        "Claude for β, how much the work ahead gains from context, and tells it to compact where "
        "β is below the line for the context the session holds. A higher bias raises the line, so "
        "Claude compacts at more turn ends and sparkjoy starts checking at a smaller context; a "
        "lower one does the opposite, and 0 is the default. Set it under sparkjoy in "
        "<code>/config</code>."
    )
    dots = (
        f'<p class="small">Each dot is one of the {plural(len(answers), "turn-end verdict")} in '
        "this window, filled where Claude compacted. The lines take the figures of the latest "
        "check.</p>"
        if answers
        else ""
    )
    return section(
        "compact-bias",
        "Bias toward compacting",
        note,
        bias_chart(biases)
        + dots
        + table(
            ["Bias", "Starts checking at", "Would have compacted"],
            rows,
            numeric=(1, 2),
        ),
        f'<p class="small">The table replays at each bias the {plural(n, "turn end")} in this '
        "window where Claude estimated β for the work ahead, and the conversation waited for its "
        "verdict. A bias of 2 counts each compaction at half its cost, 4 at a quarter and -2 at "
        "twice, so every two steps halve or double it, which moves the line. The replay compacts "
        "where Claude's β is below the line at that bias, as the check tells it to; at the "
        "thresholds those checks stated, this rule matches what Claude decided at "
        f"{biases['matched']:,} of the {n:,} turn ends. It holds each β as Claude gave it, at any "
        "bias, and a bias that starts checking earlier would also check at turn ends where Claude gave "
        "no β to replay. Where sparkjoy starts checking takes the figures of the latest check.</p>",
    )


def beta_text(b, fmt=".2f"):
    """Format a β value with a real minus sign and no negative zero."""
    v = 0.0 if abs(b) < 1e-9 else b
    return f"{v:{fmt}}".replace("-", "−")


# Dot order inside each stacked column of `beta_chart`: compactions on the bottom, keeps above,
# dropped on top, so each column reads as a small stacked bar.
STACK_ORDER = {"c": 0, "w": 1, "k": 2, "o": 3, "f": 4}


def beta_chart(streams):
    """Horizontal dotplot of Claude's β estimates across non-empty `streams`, each
    `(label, noun, [(s, v)])`. Equal β values stack upward from each stream's baseline
    in non-overlapping columns, with the middle 50% (IQR) band and median tick in a separate strip
    below the baseline."""
    W, left, right, top, bottom = 900, 148, 22, 18, 38
    clamp = lambda b: max(-fit.BETA_TOP, min(fit.BETA_TOP, b))
    all_b = [clamp(v.beta) for _, _, items in streams for _, v in items]
    lo = max(-fit.BETA_TOP, min(0.0, float(np.floor(min(all_b) * 2) / 2)))
    hi = min(fit.BETA_TOP, max(2.0, float(np.ceil(max(all_b) * 2) / 2)))
    step = 0.5 if hi - lo <= 4.0 else 1.0
    if step == 1.0:
        lo = max(-fit.BETA_TOP, float(np.floor(lo)))
        hi = min(fit.BETA_TOP, float(np.ceil(hi)))
    x = lambda b: left + (b - lo) / (hi - lo) * (W - left - right)

    # Bin each stream into pixel columns wide enough for non-overlapping dots, then size each row
    # to hold its tallest column above the baseline plus the IQR/median strip below it.
    strip_below, row_gap = 20, 14
    prepared = []
    for label, noun, items in streams:
        r = 3.2 if len(items) <= 40 else 2.7 if len(items) <= 180 else 2.2
        pitch = 2 * r + 1.0
        bins = {}
        for s, v in items:
            col = round((x(clamp(v.beta)) - left) / pitch)
            bins.setdefault(col, []).append((s, v))
        tallest = max(len(col) for col in bins.values())
        col_h = min(max(tallest * pitch, 24.0), 84.0)
        dy = pitch if tallest <= 1 else min(pitch, (col_h - 2 * r) / (tallest - 1))
        prepared.append((label, noun, items, r, pitch, bins, col_h, dy))

    H = (
        top
        + sum(col_h + strip_below for *_, col_h, _ in prepared)
        + row_gap * max(len(prepared) - 1, 0)
        + bottom
    )
    parts = []
    for tick in np.arange(lo, hi + 1e-9, step):
        tx = x(tick)
        if abs(tick) < 1e-9 and lo < 0:
            line = f'<line class="ref" x1="{tx:.1f}" x2="{tx:.1f}" y1="{top}" y2="{H - bottom}"/>'
        elif abs(tick - 1.0) < 1e-9:
            line = (
                f'<line class="ref" stroke-dasharray="3 3" x1="{tx:.1f}" x2="{tx:.1f}" '
                f'y1="{top}" y2="{H - bottom}"/>'
            )
        else:
            line = f'<line class="grid" x1="{tx:.1f}" x2="{tx:.1f}" y1="{top}" y2="{H - bottom}"/>'
        parts.append(
            line
            + f'<text class="tick" x="{tx:.1f}" y="{H - bottom + 16}" text-anchor="middle">'
            f"{beta_text(tick, 'g')}</text>"
        )
    parts.append(
        f'<text class="axis" x="{(left + W - right) / 2:.0f}" y="{H - 4}" text-anchor="middle">'
        "Claude's β estimate</text>"
    )
    codes_seen = set()
    has_iqr = False
    y_cursor = top
    for label, noun, items, r, pitch, bins, col_h, dy in prepared:
        y_base = y_cursor + col_h
        bs = np.array([v.beta for _, v in items], dtype=float)
        p25, p50, p75 = np.percentile(bs, [25, 50, 75])
        sub = (
            f"{plural(len(items), noun)} · β {beta_text(bs[0])}"
            if len(bs) == 1
            else f"{plural(len(items), noun)} · med {beta_text(p50)}"
        )
        parts.append(
            f'<line class="grid" x1="{left}" x2="{W - right}" y1="{y_base:.1f}" y2="{y_base:.1f}"/>'
            f'<text class="stream" x="{left - 12}" y="{y_base - 6:.1f}" text-anchor="end">'
            f"{esc(label)}</text>"
            f'<text class="tick" x="{left - 12}" y="{y_base + 10:.1f}" text-anchor="end">'
            f"{sub}</text>"
        )
        for col, col_items in bins.items():
            col_items.sort(
                key=lambda item: (
                    STACK_ORDER.get(CODES.get(item[1].kind, "o"), 4),
                    item[1].t,
                )
            )
            cx = left + col * pitch
            for k, (_, v) in enumerate(col_items):
                code = CODES.get(v.kind, "o")
                codes_seen.add(code)
                tok = f" · {tokens(v.tokens)}" if v.tokens is not None else ""
                verdict_label = (
                    "compact, none followed"
                    if v.kind == "would compact"
                    else ANSWER[v.kind]
                )
                why = (
                    f" · {v.reason[:140]}{'…' if len(v.reason) > 140 else ''}"
                    if v.reason
                    else ""
                )
                tip = f"{when(v.t)}{tok} · β {beta_text(v.beta, 'g')} · {verdict_label}{why}"
                parts.append(
                    f'<circle class="d {code}" cx="{cx:.1f}" cy="{y_base - r - 1.5 - k * dy:.1f}" '
                    f'r="{r:g}"><title>{esc(tip)}</title></circle>'
                )
        strip_y = y_base + 9.0
        if len(bs) >= 2 and p75 > p25:
            has_iqr = True
            x25, x75 = x(clamp(p25)), x(clamp(p75))
            parts.append(
                f'<rect class="iqr" x="{x25:.1f}" y="{strip_y - 3.5:.1f}" '
                f'width="{max(x75 - x25, 1.0):.1f}" height="7" rx="3"/>'
            )
        med_tip = (
            f"{label} median β {beta_text(p50)} (IQR {beta_text(p25)}–{beta_text(p75)})"
            if len(bs) >= 2
            else f"{label} β {beta_text(p50)}"
        )
        parts.append(
            f'<line class="med" x1="{x(clamp(p50)):.1f}" x2="{x(clamp(p50)):.1f}" '
            f'y1="{strip_y - 6.5:.1f}" y2="{strip_y + 6.5:.1f}">'
            f"<title>{esc(med_tip)}</title></line>"
        )
        y_cursor = y_base + strip_below + row_gap
    chart = (
        f'<svg class="chart dotplot" viewBox="0 0 {W} {H:.0f}" role="img" aria-label="Distribution '
        f"of Claude's β estimates across turn ends, idle sessions and mid-turn samples\">"
        f"{''.join(parts)}</svg>"
    )
    keys = [
        f"<span>{mark(cls)}{text}</span>"
        for code, cls, text in (
            ("c", "compacted", "compact"),
            ("w", "would compact", "compact, none followed"),
            ("k", "kept", "keep"),
            ("o", "other", "dropped"),
        )
        if code in codes_seen
    ]
    if has_iqr:
        keys.append('<span><i class="sw iqr"></i>middle 50% (IQR)</span>')
    keys.append('<span><i class="bar"></i>median</span>')
    return chart + f'<p class="legend">{"".join(keys)}</p>'


BOUNDARY = 3


def turn_ends_to_check(turn_ends):
    """Up to BOUNDARY turn-end compactions and BOUNDARY decisions to keep closest to their β
    threshold (with any decision that went against its stated threshold listed first)."""
    priced = [(s, v) for s, v in turn_ends if v.turn_end]
    compacted = sorted(
        (sv for sv in priced if sv[1].kind in ("compacted", "would compact")),
        key=lambda sv: (sv[1].turn_end.threshold - sv[1].beta, -sv[1].t),
    )[:BOUNDARY]
    kept = sorted(
        (sv for sv in priced if sv[1].kind == "kept"),
        key=lambda sv: (sv[1].beta - sv[1].turn_end.threshold, -sv[1].t),
    )[:BOUNDARY]
    if not compacted and not kept:
        return ""
    rows = []
    for title, group in (
        (f"{mark('compacted')}Compacted above or nearest the threshold", compacted),
        (f"{mark('kept')}Kept below or nearest the threshold", kept),
    ):
        if not group:
            continue
        rows.append(title)
        for s, v in group:
            beta_cell = beta_text(v.beta) + (
                '<span class="hint">classify mode</span>'
                if v.kind == "would compact"
                else ""
            )
            ctx = tokens(v.tokens) if v.tokens is not None else "—"
            rows.append(
                [
                    beta_cell,
                    beta_text(v.turn_end.threshold),
                    ctx,
                    f'{link(s)}<span class="hint">{when(v.t)}</span>',
                    esc(v.reason),
                ]
            )
    return (
        "<h3>Turn ends to check</h3>"
        + table(
            ["β", "Threshold", "Context", "Session", "Reason"],
            rows,
            numeric=(0, 1, 2),
            cls="boundary",
        )
        + '<p class="small">If Claude compacted context you still needed at these turn ends, '
        "lower the bias toward compacting or add a rule under Instructions in "
        "<code>/config</code>. If Claude kept finished work, raise the bias or add a rule for "
        "when to compact.</p>"
    )


def work_mix(S, verdicts):
    """Claude's β estimates across turn ends, idle sessions and mid-turn samples: a dotplot of
    every stream with data, the turn-end summary and two-kind fit (`fit.mix_of`) beside the cost
    model's base case (`fit.MIX`), and the turn-end verdicts closest to the threshold; "" where no
    answer or sample gave β. Idle questions and mid-turn samples stay out of the turn-end fit so
    turn ends are not double-counted."""
    turn_ends = [(s, v) for s, v in verdicts if v.beta is not None and v.idle is None]
    idle = [(s, v) for s, v in verdicts if v.beta is not None and v.idle is not None]
    mid_turn = mid_turn_samples(S)
    streams = [
        (label, noun, items)
        for label, noun, items in (
            ("Turn ends", "verdict", turn_ends),
            ("Idle", "verdict", idle),
            ("Mid-turn", "sample", mid_turn),
        )
        if items
    ]
    if not streams:
        return ""
    if turn_ends:
        sessions = len({id(s) for s, _ in turn_ends})
        dropped = sum(v.kind == "dropped" for _, v in turn_ends)
        dropped_note = (
            f", including {dropped:,} where the conversation moved on before the verdict came"
            if dropped
            else ""
        )
        extra = [
            name
            for name, items in (("idle sessions", idle), ("mid-turn samples", mid_turn))
            if items
        ]
        also = (
            f" The chart also shows Claude's β in {' and '.join(extra)}, which the table leaves "
            "out so that no turn end counts twice."
            if extra
            else ""
        )
        lead_text = f"At {plural(len(turn_ends), 'turn end')} in {plural(sessions, 'session')}{dropped_note}"
    else:
        lead_text = "In " + " and ".join(
            plural(len(items), noun)
            for noun, items in (("idle check", idle), ("mid-turn sample", mid_turn))
            if items
        )
        also = ""
    note = (
        f"{lead_text}, Claude estimated β for the work ahead: how much more a request gets done "
        f"with more context, where doubling the context makes a request 2<sup>β</sup> times as "
        f"effective.{also}"
    )
    body = [beta_chart(streams)]
    if turn_ends:
        betas = np.array([v.beta for _, v in turn_ends])
        sized = [v.tokens for _, v in turn_ends if v.tokens is not None]
        fitted, base = fit.mix_of(betas), fit.MIX
        kind = lambda share, beta: f"{share:.0%} at β = {beta_text(beta)}"
        fitted_kind = lambda i: kind(*fitted[i]) if fitted else "—"
        range_note = ""
        if sized:
            lo, hi = tokens(min(sized)), tokens(max(sized))
            range_note = (
                " sparkjoy checks at a turn end only where compacting can be worthwhile, so these "
                f"estimates come from contexts of {lo if lo == hi else f'{lo} to {hi}'} and miss "
                "the work at smaller ones."
            )
        body.append(
            table(
                ["", "These turn ends", "The cost model's base case"],
                [
                    [
                        "Mean β",
                        beta_text(betas.mean()),
                        beta_text(sum(w * b for w, b in base)),
                    ],
                    [
                        "Turns above β = 1",
                        f"{(betas > 1).mean():.0%}",
                        f"{sum(w for w, b in base if b > 1):.0%}",
                    ],
                    ["Kind of work that gains less", fitted_kind(0), kind(*base[0])],
                    ["Kind of work that gains more", fitted_kind(1), kind(*base[1])],
                ],
                numeric=(1, 2),
            )
        )
        body.append(
            '<p class="small">The cost model\'s base case where work differs, which no session '
            "measures, splits the turns into two kinds of work, each with its own β. The last two "
            "rows give the two kinds with the same mean, spread and skew as these turn-end "
            "estimates: they are fitted, not counted, so no estimate need lie at either kind's β."
            f"{range_note} Each β is Claude's estimate rather than a measurement, and nothing "
            "sparkjoy decides uses this fit yet.</p>"
        )
        if edges := turn_ends_to_check(turn_ends):
            body.append(edges)
    return section("mix-of-work", "Mix of work", note, *body)


def page(S, since, until, headline, sections, data, notes):
    zone = datetime.now().astimezone().strftime("%Z")
    window = (
        f"{days(since, until)} · {plural(len(S), 'session')} · "
        f"{sum(len(s.size) for s in S):,} requests · times in {zone}"
    )
    nav = "".join(
        f'<a href="#{key}">{label}</a>'
        for key, label in (
            ("cost", "Cost"),
            ("compactions", "Compactions"),
            ("problems", "Fell short"),
            ("figures", "Figures"),
            ("compact-bias", "Bias toward compacting"),
            ("mix-of-work", "Mix of work"),
            ("sessions", "Sessions"),
        )
        if f'id="{key}"' in sections
    )
    parts = [
        f'<header><h1>{logo()}</h1><span class="window">{window}</span><nav>{nav}</nav></header>',
        f'<p class="lead">{bold(headline)}</p>',
        sections,
    ]
    if notes:
        parts.append(
            "<footer><b>Notes</b><ul>"
            + "".join(f"<li>{n}</li>" for n in notes)
            + "</ul></footer>"
        )
    payload = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    script = (
        f'<script type="application/json" id="data">{payload}</script><script>{SCRIPT}</script>'
        if data
        else ""
    )
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>sparkjoy report</title>{icon()}<style>{CSS}</style></head><body><main>"
        f"{''.join(parts)}</main>{script}</body></html>"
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
        help="also save the figures sparkjoy's checks use, fitted to these sessions, to this "
        "JSON file; with no file named, to the one the plugin reads",
    )
    a = ap.parse_args()
    found, since, until = fit.read(a)
    S, p, c, model, ttl = prepare(found)
    verdicts = sorted(((s, v) for s in S for v in s.verdicts), key=lambda sv: -sv[1].t)
    fitted = saved = None
    unfit = (
        "Where to check idle sessions from can be fitted once these sessions include a compaction, "
        "which shows how large the context is after one."
    )
    # Why the question keeps the figures it has.
    kept = (
        "the window holds no compactions to fit them to"
        if a.figures
        else "the report ran without --figures"
    )
    if p is not None:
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
    used = fit.each(fit.subagents, [s.path for s in S], since, until) if S else []
    sub_usd = [
        None
        if None in (prices_ := [fit.dollars(m, u) for m, u in sub.items()])
        else sum(prices_)
        for sub in used
    ]
    replays, rows = replayed(S, p, subagents=sub_usd)
    compacted = [s for s in S if (s.made == "sparkjoy").any()]
    priced = [r for r in rows if r.ran.usd is not None]
    # As they ran, at the full window and at the default, and the checks, summed over the sessions
    # with a price.
    saving = (
        (
            sum(r.ran.usd for r in priced),
            sum(r.full.usd for r in priced),
            sum(r.default.usd for r in priced),
            sum(r.checks for r in priced),
        )
        if replays and any(s.model in fit.PRICES for s in compacted)
        else None
    )
    unpriced = Counter(
        model_name(s.model) for s in compacted if s.model not in fit.PRICES
    )
    # Where sparkjoy asks idle sessions from by default: where it asked during the window is
    # unknown where it asked nothing.
    floor = fit.default_idle_start()
    returned = returns(S, floor, p if replays else fit.defaults()[0])
    missed = misses(found, verdicts)
    x = arms(rows) if saving else None
    headline = lead(
        found,
        S,
        verdicts,
        saving,
        unpriced,
        fitted,
        a.projects,
        len(priced),
        x,
    )

    sections, data = [], {}
    if saving:
        sections.append(glance(S, rows, missed, verdicts, saving))
        sections.append(cost_section(rows, since, until))
    if verdicts or any(s.compactions for s in S):
        sections.append(compactions_section(S, verdicts, fitted))
    sections.append(problems_section(S, verdicts, missed, rows, returned, floor))
    if fitted:
        sections.append(figures_section(S, p, c, fitted, saved, kept, a.figures))
    elif S:
        sections.append(section("figures", "Fitted figures", "", f"<p>{unfit}</p>"))
    if biases := recount(verdicts):
        sections.append(bias_section(biases))
    if mix := work_mix(S, verdicts):
        sections.append(mix)
    if rows:
        listing, data = sessions_list(rows, replays)
        sections.append(
            section(
                "sessions",
                "Sessions",
                "Open a session for its context at each request and each of sparkjoy's checks "
                "and Claude Code's compactions in it. Costs replay its requests at its model's "
                "list prices.",
                listing,
            )
        )

    notes = []
    if saving:
        notes.append(
            "Costs replay each session's logged requests at the list prices of its model: as they "
            "ran, with every compaction where it ran and sparkjoy's checks included "
            f"({usd(saving[3])} of the total); and without sparkjoy's compactions, with each "
            f"session compacting after any request from {tokens(fit.DEFAULT)}, Claude Code's 400K "
            "default since "
            f"2.1.334, or at about {tokens(fit.AUTO)}, the end of the full window. In both, Claude "
            f"Code also compacts an idle context from {tokens(fit.CC_IDLE)} in a session someone "
            "had open. On a subscription the same tokens count against usage limits "
            "rather than a bill."
        )
    if (small := len(found) - len(S)) and S:
        notes.append(
            f"{small:,} of these {len(found):,} sessions compacted before {tokens(SMALL)}, at the "
            "end of a 200k context window or of a smaller auto-compact window, so this page leaves "
            f"{'it' if small == 1 else 'them'} out: sparkjoy acts only in sessions with a 1M "
            "window."
        )
    if any(v.plugin == "compact-when-done" for _, v in verdicts):
        old = sum(v.plugin == "compact-when-done" for _, v in verdicts)
        notes.append(
            f"{old:,} of these verdicts came from the plugin under its old name, compact-when-done, "
            "which logged only verdicts to compact."
        )
    if verdicts and any(not v.measured for _, v in verdicts):
        notes.append(
            "sparkjoy's log records whether a check read the prompt cache since 28 November "
            "2026, so the miss rate counts only the checks since then."
        )

    # A file of its own, readable by this user alone: the page quotes prompts and reasons.
    fd, path = tempfile.mkstemp(prefix="sparkjoy-report-", suffix=".html")
    with open(fd, "w") as out:
        out.write(page(S, since, until, headline, "".join(sections), data, notes))

    # The summary: the headline, then a line each for the compactions, the questions and the
    # figures, as the page puts them.
    print(headline.replace("**", ""))
    if compacted or verdicts:
        k = sum(by == "sparkjoy" for s in S for _, by, _ in s.compactions)
        counts = Counter(v.kind for _, v in verdicts)
        measured = sum(v.measured for _, v in verdicts)
        logged = [m for m in missed if m.v.measured]
        others = sum(1 for m in logged if m.others)
        print(
            f"{plural(len(verdicts), 'check')}: "
            + ", ".join(
                f"{n:,} {name}"
                for _, kinds, name in ANSWERS
                if (n := sum(counts[x] for x in kinds))
            )
            + f"; {plural(k, 'compaction')} by sparkjoy"
            + (
                f"; {len(logged):,} of {measured:,} missed the prompt cache"
                + (
                    f", {'all' if others == len(logged) else others} while other sessions "
                    "lost their cache too"
                    if logged
                    else ""
                )
                if measured
                else ""
            )
            + "."
        )
    if saved and fitted:
        turn, idle = fitted["starts"]
        print(
            (
                "Saved figures fitted to these sessions: sparkjoy now checks"
                if a.figures == fit.DATA / "figures.json"
                else f"Saved figures fitted to these sessions to {a.figures}, which would check"
            )
            + f" from {tokens(turn)} at turn ends (default {tokens(fit.default_start())}) and "
            f"{tokens(idle)} in idle sessions (default {tokens(fit.default_idle_start())})."
        )
    elif saved:
        print(
            "Saved the figures these sessions measured; the plugin keeps its own for the rest: "
            + ", ".join(sorted(saved))
            + "."
        )
    elif a.figures:
        print(f"sparkjoy keeps the figures it has: {kept}")
    print(path)
    if not a.no_open:  # with no desktop to open it on, the path above is the way to it
        webbrowser.open(Path(path).as_uri())


if __name__ == "__main__":
    main()
