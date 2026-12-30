#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["markdown-it-py>=3", "numpy>=2.1"]
# ///
"""Writes a page about what sparkjoy did in your sessions (Claude Code, Pi, or Pi Durable), and opens it.

    uv run --script model/report.py                                    # Claude Code, last 14 days
    uv run --script model/report.py --figures --draft                  # print facts and Markdown, write bundle.json
    uv run --script model/report.py --render DIR < page.md             # render edited Markdown + bundle.json to HTML
    uv run --script model/report.py --harness pi                       # Pi sessions
    uv run --script model/report.py --harness durable --projects DIR   # Pi Durable, as generateReport exports it
    uv run --script model/report.py --since 2026-11-01 --until 2026-11-08
    uv run --script model/report.py --no-open                          # write it without opening it

The page answers, in this order: how efficient sparkjoy made these sessions, against running without
it (and on Claude Code against its 400k default), what they cost and how often they compacted in the
middle of a turn, as tiles, a table and a chart; where sparkjoy fell short, such as checks that
missed the prompt cache; which verdicts came nearest to going the other way; and each session, which
opens into its checks and compactions. What those rest on waits closed below them: the cost per
day, the compactions and checks, the model's estimates of the value of context, the bias toward
compacting, the figures fitted to these sessions beside sparkjoy's defaults, and how the comparison
is worked out. When a window has fewer than 5 sparkjoy compactions or fewer than 2 compacted
sessions, the default draft states coverage and activity instead of a savings claim, leaves out the
comparison, the cost per day, the value of context, the bias, the fitted figures and how the
comparison is worked out, and lists each session's cost as it ran without comparing it, while
keeping all sections available in bundle.json.

With --draft it prints structured facts about the window as JSON, for an agent, and the page as a
short editable Markdown template with {{section}} placeholders, and writes bundle.json
(pre-rendered HTML/SVG sections and session explorer data) into a new private temp directory,
without writing HTML. With --render DIR it renders the Markdown it reads from stdin
against bundle.json to a private HTML file and opens it. Running without --draft or --render runs
the same template and renderer in one shot.

On Claude Code it leaves out sessions compacted before 200k, as in a 200k context window, where
sparkjoy doesn't act; on Pi and Pi Durable sparkjoy acts on any context window. With --figures it
also saves, as JSON, the figures sparkjoy's check uses, fitted to the same sessions, to
figures.json in sparkjoy's data folder (--data, or else the harness's own). It prints a short
summary and the page's (or draft directory's) path.
"""

import argparse
import base64
import html
import json
import re
import sys
import tempfile
import warnings
import webbrowser
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

import fit
import harnesses
import numpy as np

CLAUDE = harnesses.HARNESSES["claude"]
# Price keys left out of saved `figures.json` on Pi and Pi Durable so each model keeps live per-model
# and per-tier pricing from `modelFigures()` in pi/shared.ts.
PRICE_KEYS = ("INPUT", "WRITE", "OUTPUT", "PRICE")

RETURN = (
    3600  # seconds a session sits idle before taking it up again counts as a return
)
DOC = "https://github.com/max-sixty/sparkjoy/blob/main/docs/cost-model.md"
ASSETS = Path(__file__).resolve().parents[1] / "assets"
ROWS = 10  # the sessions the list shows until the reader asks for the rest
# A session with a 200k context window compacts at its end before the context reaches this, at
# about 165k in my sessions of January to March 2026, and Claude Code's idle compaction starts
# here.
SMALL = 200_000
KINDS = list(dict.fromkeys(fit.KINDS.values()))
# How the page names each verdict, from `judge` in hooks/register.ts: what the model answered.
ANSWER = {
    "compacted": "to compact",
    "would compact": "to compact (classify mode)",
    "kept": "to keep",
    "unreadable": "unreadable",
    "no verdict": "no verdict",
    "dropped": "dropped",
    "failed": "failed",
}
# How the page groups the verdicts wherever it counts them (the checks table, the histogram and
# the printed summary): each group's swatch class, the verdicts in it, and its name.
ANSWERS = (
    ("compact", ("compacted", "would compact"), "to compact"),
    ("keep", ("kept",), "to keep"),
    ("other", ("dropped",), "dropped"),
    ("bad", ("failed", "unreadable", "no verdict"), "failed or no verdict"),
)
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
    default: fit.Run | None
    subagents: (
        float | None
    )  # what its subagents cost in dollars, None if any used an unpriced model
    logged: float | None  # what it cost as its log records it (`logged_usd`)
    # Each request's β, for a session whose `ran` is a simulation (`simulation`); None to take them
    # from its checks and the β lines (`fit.judged_betas`).
    beta: np.ndarray | None = None


@dataclass
class Arm:
    """One way of running the sessions, summed over them."""

    usd: float  # over the sessions with a price
    # Over the same sessions, the work the requests got done (`fit.geks`), in a unit common to
    # the arms.
    work: float
    requests: int
    compactions: int  # every compaction (fit.Run.compactions)
    mid_turn: int  # of them, those in the middle of a turn


def mid_turn_samples(S):
    """Each mid-turn sample in `S` that recorded β, as `(session, verdict)`."""
    return [(s, v) for s in S for v in s.samples if v.beta is not None]


# How many logged β sparkjoy's default β lines count as when `beta_lines` blends them with a
# user's own, so that a new user's lines stay near the defaults through about their first hundred
# checks. The β a simulation draws from (`check_pool`) blends the same way.
BETA_PRIOR = 100


def logged_checks(records, sampled=False):
    """The answer of each check in sparkjoy's log `records` (`fit.every_logged`) that logged β, at a
    turn end or in a session sitting idle, and with `sampled`, of each sample at a turn end below
    where sparkjoy asks (`fit.is_sample`)."""
    return [
        v
        for v in (
            fit.logged_verdict(r)
            for r in records
            if r["event"] == "verdict" or (sampled and fit.is_sample(r, True))
        )
        if v.kind in ("kept", "compacted", "would compact")
        and v.beta is not None
        and v.tokens
    ]


def by_model(S, records, fitted, prior):
    """For each model the sessions `S` ran on, what `fitted` (`beta_lines` or `check_pool`) makes of
    `prior` and the checks and samples in sparkjoy's log `records` (`fit.every_logged`) that the
    model answered. Models rate the same kind of work at different β: before a session's first
    compaction, my mid-turn samples of December averaged 1.35 on Opus 5.5 and 0.86 on Opus 5.6.
    Leaves out the mid-turn samples whose question didn't count the interruption toward β
    (`interruption` in hooks/register.ts), as those answers run lower."""
    answered = defaultdict(list)
    for r in records:
        if r.get("model") and (not fit.is_sample(r) or r.get("interruption")):
            answered[fit.model_key(r["model"])].append(r)
    return {
        model: fitted(answered[fit.model_key(model)], prior)
        for model in dict.fromkeys(s.model for s in S)
    }


def check_pool(records, prior):
    """The Pool (`fit.Pool`) a simulation draws each check's β from (`simulation`): the β of every
    check in sparkjoy's log `records` that logged one, with `prior` counting as BETA_PRIOR more
    (`fit.fit_pool`); with `prior` None, as docs.py fits sparkjoy's default, the log alone. Samples
    at turn ends are left out: they come below where sparkjoy asks, where the answers a check gives
    don't reach."""
    return fit.fit_pool([v.beta for v in logged_checks(records)], prior, BETA_PRIOR)


def beta_lines(records, prior):
    """The Lines (`fit.Line`) the replay takes a β from where no check logged one: `turn`, on the
    context of each check and each sample at a turn end that logged β, and `mid_turn`, a constant,
    the mean of each mid-turn sample that did. They rest on every such check and sample in
    sparkjoy's log `records` (`fit.every_logged`), in any session, so a replay of a short window
    still rests on all the β logged. Each starts from `prior`'s line of its name, which counts as
    BETA_PRIOR more (`fit.fit_line`); with `prior` None, as docs.py fits sparkjoy's defaults, the
    lines rest on the records alone. Returns the lines, and how many logged β each rests on."""
    checks = logged_checks(records, sampled=True)
    # A sample at a turn end was asked with a chance that grows with the tokens its turn added
    # (`sampleChance` in hooks/decision.ts), so it counts as one over that chance, scaled so that
    # the samples together count as many as they are. Drawn the same way from my checks of December
    # 4 to 13, a line counting each once fell from a slope of 0.45 per doubling to 0.27 at 10
    # samples per 1M tokens and to -0.09 at 1, while one weighted so averaged 0.46 to 0.48.
    sampled = np.array([bool(v.chance) for v in checks], bool)
    counts = np.ones(len(checks))
    if sampled.any():
        odds = np.array([1 / v.chance for v in checks if v.chance])
        counts[sampled] = odds * len(odds) / odds.sum()
    samples = [
        v
        for v in (fit.logged_verdict(r) for r in records if fit.is_sample(r))
        if v.beta is not None
    ]
    prior = prior or {}
    lines = {
        # On the context alone, which every turn has, so that the line gives a β to turns no check
        # judged, and to a new user's sessions before their checks have logged many. Samples at
        # turn ends below where sparkjoy asks give it β there, where checks give none.
        "turn": fit.fit_line(
            [v.beta for v in checks],
            [v.tokens for v in checks],
            prior=prior.get("turn"),
            weight=BETA_PRIOR,
            weights=counts,
        ),
        # A constant: on my samples of December 4 to 13, a slope on the log of the context wasn't
        # significant (95% interval -0.50 to +0.16 per doubling, bootstrapped by session) and
        # predicted held-out samples no better than the mean. The slope moves the gain over the
        # full window most, as its mid-turn compactions come at 967k, past the largest sample
        # (874k), so revisit it once samples reach there.
        "mid_turn": fit.fit_line(
            [v.beta for v in samples],
            prior=prior.get("mid_turn"),
            weight=BETA_PRIOR,
        ),
    }
    return lines, {"turn": len(checks), "mid_turn": len(samples)}


def priced_work(r, lines, mid, h=CLAUDE):
    """A session's requests in each of `h.arms`, as `Comparison` counts them: each request's work at
    its turn's β (fit.judged_betas, taking a β from `lines` for a turn no check logged one for, and
    fit.request_work, pricing mid-turn compactions on the Line `mid`, or not at all where it is
    None), and the price of that work (fit.work_price). Over the requests that carry context in
    every arm; returns which those are too."""
    beta = fit.judged_betas(r.s, lines) if r.beta is None else r.beta
    c = fit.session_prices(r.s)
    runs = {name: getattr(r, name) for name in h.arms}
    ok = np.all([run.trace > 0 for run in runs.values()], axis=0)
    work = {
        name: fit.request_work(r.s, run.trace, run.compacted, beta, mid)[ok]
        for name, run in runs.items()
    }
    price = {name: fit.work_price(r.s, run.trace, c)[ok] for name, run in runs.items()}
    return ok, work, price


class Comparison:
    """One replay comparison. Requests and compactions cover all sessions,
    work and cost only the sessions with a price. `betas` holds each model's β lines and how many
    logged β they rest on (`by_model`, `beta_lines`), from the whole log rather than these rows."""

    def __init__(self, rows, betas, mid_turn=True, h=CLAUDE):
        self.rows, self.betas, self.h = rows, betas, h
        self.priced = [r for r in rows if r.ran.usd is not None]
        self.check_usd = sum(r.checks for r in self.priced)
        # What the checks sparkjoy only logs cost, within that.
        self.samples = [
            (r.s, v) for r in rows for v in (*r.s.samples, *r.s.turn_end_samples)
        ]
        self.sample_usd = sum(asked_cost(s, v) for s, v in self.samples)
        self.subagents = [r.subagents for r in self.priced if r.subagents is not None]
        # Turns no check logged β for, which take their β from the turn line instead.
        self.filled = sum(
            len(
                {
                    t
                    for t, v in zip(
                        fit.turn_of(r.s), fit.judged(r.s, sampled=True), strict=True
                    )
                    if v is None or v.beta is None
                }
            )
            for r in self.priced
        )
        parts = []
        for r in self.priced:
            lines, _ = betas[r.s.model]
            mid = lines["mid_turn"] if mid_turn else None
            parts.append(priced_work(r, lines, mid, h))
        self.masks = [ok for ok, _, _ in parts]
        self.work = {
            name: np.concatenate([w[name] for _, w, _ in parts]) for name in h.arms
        }
        self.price = {
            name: np.concatenate([q[name] for _, _, q in parts]) for name in h.arms
        }
        levels = fit.geks(self.work, self.price)
        self.arms = {}
        for name in h.arms:
            usd = 0.0
            requests = made = mid = 0
            for r in rows:
                run = getattr(r, name)
                if r.ran.usd is not None:
                    usd += run.usd
                requests += len(run.trace)
                made += run.compactions
                mid += int(fit.mid_turn(r.s, run.compacted > 0).sum())
            self.arms[name] = Arm(usd, levels[name], requests, made, mid)
        self.efficiency = efficiency(self.arms)

    def without_mid_turn(self):
        """`efficiency` with each request at its turn's β alone, so that a compaction in the middle
        of a turn sets the work back no more than one at a turn's end."""
        return Comparison(self.rows, self.betas, mid_turn=False, h=self.h).efficiency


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


def who(by, idle, h=CLAUDE):
    """The row of the compactions table a compaction counts in."""
    if by == "sparkjoy":
        return "sparkjoy, in an idle session" if idle else "sparkjoy, at a turn end"
    return h.who_label(by)


def follows(S):
    """What came after each compaction sparkjoy made, by its session's next request, for compactions
    at a turn end and in an idle session: "warm" where, without the compaction, that request would
    still have found the prompt cache (fit.lapsed, which times the cache from the request before,
    or for an idle compaction from its question, which refreshed the cache);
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


def returns(S, floor, p, h=CLAUDE):
    """Each Return in these sessions to a context of `floor` or more, newest first, with what an
    idle compaction would have saved by the figures `p`. Skips sessions where sparkjoy was off,
    and—when lifecycle logs show sparkjoy is loaded—unlogged sessions from before install."""
    rows = []
    has_lifecycle = any(s.lifecycle_logged for s in S)
    for s in S:
        if s.mode == "off" or (has_lifecycle and s.mode == ""):
            continue
        c = fit.session_prices(s)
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
                    else h.made_by(by)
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
                        - fit.compaction_cost(context, False, p, c)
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
        c = fit.session_prices(s)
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


def reached(s, h=CLAUDE):
    """sparkjoy would have asked in the session with its default figures within the window: at a
    turn end whose last request read where it starts asking at turn ends or more, or after a turn
    end at which it sets its idle timer (`fit.idle_turn_ends`), once the session had sat idle as
    long as it waits for that turn's cache lifetime (`fit.idle_asked`). In Claude Code it never
    asks in a session its log records on a window smaller than 1M."""
    if h.name == "claude" and s.window < fit.WINDOW:
        return False
    c = fit.session_prices(s)
    turn_start = fit.default_start(h.name, s.window, c)
    idle_s = fit.default_idle_start(h.name, s.window, c)
    turn_end = s.end & (s.size >= turn_start) & (s.done < s.until)
    idle = any(fit.idle_asked(s, j, ttl) for j, ttl in fit.idle_turn_ends(s, idle_s))
    return bool(turn_end.any() or idle)


MIN_COMPACTIONS = 5
MIN_COMPACTED_SESSIONS = 2
# What each reason sparkjoy logs for asking nothing at a turn end (`skipped`) says.
SKIPS = {
    "threshold 0": "the context was below where its figures and bias toward compacting start checks",
    "window": "the context window was smaller than 1M",
    "moved on": "the conversation had moved on",
    "no size": "Claude Code hadn't measured the context yet",
    "off": "sparkjoy was off",
    "aborted": "the turn was interrupted",
    "error": "the turn ended in an error",
}
# The sections a thin window's default draft leaves out: they compare costs, or rest on more
# verdicts and compactions than it has. They stay in bundle.json for an agent to put back.
THIN_LEAVES_OUT = (
    "glance",
    "cost",
    "work_against_cost",
    "daily",
    "mix_of_work",
    "bias",
    "figures",
    "method",
)


def coverage(S, found):
    """Per-session sparkjoy coverage over `S` (1M sessions on Claude Code, all on Pi/Durable)."""
    on = sum(s.mode == "on" for s in S)
    classify = sum(s.mode == "classify" for s in S)
    off = sum(s.mode == "off" for s in S)
    unlogged = len(S) - on - classify - off
    return {
        "total": len(S),
        "excluded_200k": len(found) - len(S),
        "on": on,
        "classify": classify,
        "off": off,
        "unlogged": unlogged,
        "compacted_sessions": sum(
            any(by == "sparkjoy" for _, by, _ in s.compactions) for s in S
        ),
        "sparkjoy_compactions": sum(
            by == "sparkjoy" for s in S for _, by, _ in s.compactions
        ),
        "lifecycle_logged": any(s.lifecycle_logged for s in S),
    }


def thin_reasons(cov):
    """Why a window has too few sparkjoy compactions for a default savings claim; empty when the
    window has enough data."""
    reasons = []
    if cov["sparkjoy_compactions"] < MIN_COMPACTIONS:
        reasons.append(
            f"only {plural(cov['sparkjoy_compactions'], 'compaction')} by sparkjoy "
            f"(fewer than {MIN_COMPACTIONS})"
        )
    if cov["compacted_sessions"] < MIN_COMPACTED_SESSIONS:
        reasons.append(
            f"sparkjoy compacted in only {plural(cov['compacted_sessions'], 'session')}"
        )
    return reasons


def usual_model(S):
    """The model most of the sessions' requests used, of those with a price here, or Opus 5.5."""
    use = Counter()
    for s in S:
        if fit.session_prices(s) is not None:
            use[s.model] += len(s.size)
    return use.most_common(1)[0][0] if use else "claude-opus-5-5"


def usual_window(S):
    """The context window most of the sessions' requests ran in, or fit.WINDOW."""
    use = Counter()
    for s in S:
        use[s.window] += len(s.size)
    return use.most_common(1)[0][0] if use else fit.WINDOW


def usual_prices(S, model, ttl):
    """The prices for `model` at `ttl` across `S`: a session's derived prices when present, else
    `fit.prices(model, ttl)`."""
    for s in S:
        if s.model == model and s.ttl == ttl and s.prices is not None:
            return s.prices
    for s in S:
        if s.model == model and s.prices is not None:
            return s.prices
    key = fit.model_key(model)
    if fit.list_price(key):
        return fit.prices(key, ttl)
    return fit.prices("claude-opus-5-5", ttl)


def beta_points(window):
    """Context sizes at which the figures table compares the β threshold."""
    if window == fit.WINDOW:
        return BETA_AT
    step = 10_000 if window >= 200_000 else 5_000
    return tuple(
        max(step, round(window * f / step) * step) for f in (0.3, 0.4, 0.5, 0.7)
    )


def prepare(found, h=CLAUDE):
    """The sessions of `found` sparkjoy can act in (leaving out 200k sessions on Claude Code, where
    sparkjoy doesn't act), with the cost-model parameters `p`, prices `c`, usual `model` and cache
    lifetime `ttl` fitted to them (all None when the sessions hold no compactions)."""
    if h.has_default:
        S = [s for s in found if not cramped(s)]
        if len(S) < len(found) and not any(
            s.verdicts or s.size.max() >= SMALL for s in S
        ):
            S = []
    else:
        S = list(found)
    if not any(((s.kind == fit.USER) | (s.kind == fit.POLICY)).any() for s in S):
        return S, None, None, None, None
    ttl = fit.usual(s.ttl for s in S)
    model = usual_model(S)
    c = usual_prices(S, model, ttl)
    with (
        warnings.catch_warnings()
    ):  # a short window leaves some parameters without data
        warnings.simplefilter("ignore", RuntimeWarning)
        p = fit.measure(S, ttl, c)
    return S, p, c, model, ttl


def can_replay(p, window):
    """Whether raw `p` has valid finite K, P and N for `fit.replay` on `window`."""
    shape = {"K": p.K, "P": p.P, "SUMMARY": p.N} if p is not None else {}
    return {"K", "SUMMARY"} <= set(fit.resolved(shape, {}, window)[1])


def logged_usd(s):
    """What session `s`'s main conversation cost as its log records it, with sparkjoy's checks in
    it as the replay prices them (`fit.asked`), or None for a model with no price here: at the
    prices its harness recorded where it recorded them (Pi), and otherwise at its model's list
    prices, each cache write at its own lifetime's. A compaction's summary is left out."""
    c = fit.session_prices(s)
    if c is None:
        return None
    if s.prices is None:
        # A write not split by lifetime counts as a one-hour one, as `fit.subagents` takes it.
        split = (s.write5.sum(), (s.write - s.write5).sum())
        main = fit.dollars(s.model, [s.inp.sum(), s.read.sum(), *split, s.out.sum()])
    else:
        paid = s.read + c.write * s.write + c.input * s.inp + c.output * s.out
        main = float(paid.sum()) * c.read
    return main + float(fit.asked(s, c).sum()) * c.read


def replayed(S, p, *, opened=None, subagents=None, h=CLAUDE, window=None):
    """Replay `S` with `fit.as_run` at `p`, returning `(replays, rows)` where `replays` is False
    when `p` lacks valid finite K, P and N and each row carries unreplayed runs instead."""
    replays = can_replay(p, usual_window(S) if window is None else window)
    unreplayed = lambda s: fit.Run(
        None, s.size, np.zeros(len(s.size)), None, len(s.compactions)
    )
    subs = subagents if subagents is not None else [None] * len(S)
    rows = []
    for s, sub in zip(S, subs, strict=True):
        if replays:
            checks, ran, without = fit.as_run(s, p, opened=opened)
            full = without[0]
            default = without[1] if len(without) > 1 else None
        else:
            checks, ran, full = None, unreplayed(s), unreplayed(s)
            default = unreplayed(s) if h.has_default else None
        rows.append(Row(s, checks, ran, full, default, sub, logged_usd(s)))
    return replays, rows


def compared(rows):
    """The rows the cost comparison counts: on harnesses that log session lifecycle (Claude Code),
    only sessions where sparkjoy was on, so off, classify, and pre-install sessions never dilute
    the arms."""
    if any(r.s.lifecycle_logged for r in rows):
        return [r for r in rows if r.s.mode == "on"]
    return rows


def unrun(rows):
    """The rows of the sessions sparkjoy didn't run in. Where the harness logs sessions' lifecycle
    (Claude Code), those from before it was installed or while it was off. Elsewhere a session
    sparkjoy ran in logs nothing until it checks, so only where no session shows sparkjoy at all:
    then every session."""
    if any(r.s.lifecycle_logged for r in rows):
        return [r for r in rows if r.s.mode in ("", "off")]
    return [] if any(r.s.mode for r in rows) else rows


# How many times the report simulates the sessions sparkjoy didn't run in (`simulation`). On my
# sessions of December 4 to 13, one simulation's efficiency against either arm varies by less than
# a point, so the mean of 20 holds to about a fifth of one.
SIMULATIONS = 20


@dataclass
class Simulation:
    """How sparkjoy might have done in the sessions it didn't run in (`simulation`)."""

    rows: list  # the sessions, as Rows of how they ran
    arms: dict  # each of `h.arms`, an Arm of the means over the simulations, "ran" simulated
    efficiency: dict  # `efficiency(arms)`
    draws: int


def simulation(rows, p, compacts, betas, checks, h=CLAUDE, draws=SIMULATIONS):
    """How sparkjoy might have done in the sessions of `rows` it didn't run in, before it was
    installed or while it was off, on a model with a price: each simulated
    `draws` times (`fit.simulated`), with the replay's figures `p`, compacting where `compacts`
    (`fit.compacts_from`) says, with each check's β drawn from its model's pool in `checks`
    (`check_pool`) and every other turn's from its model's turn line in `betas` (`beta_lines`),
    against the arms the rows replay, as `Comparison` compares them. Each arm's cost, work done and
    compactions are the means over the simulations. None where no such session reached where
    sparkjoy would have asked (`reached`)."""
    rows = [r for r in unrun(rows) if r.ran.usd is not None]
    if not any(reached(r.s, h) for r in rows):
        return None
    asks = (compacts[0][0], compacts[1][0])
    rng = np.random.default_rng(0)
    runs = []
    for _ in range(draws):
        drawn = [
            fit.simulated(
                r.s,
                p,
                fit.session_prices(r.s),
                betas[r.s.model][0],
                checks[r.s.model],
                rng,
                compacts,
                asks,
            )
            for r in rows
        ]
        runs.append(
            Comparison(
                [
                    replace(r, ran=run, beta=beta, checks=0.0)
                    for r, (run, beta) in zip(rows, drawn, strict=True)
                ],
                betas,
                h=h,
            ).arms
        )
    arms = {
        name: Arm(
            float(np.mean([a[name].usd for a in runs])),
            float(np.mean([a[name].work / a["full"].work for a in runs])),
            runs[0][name].requests,
            round(np.mean([a[name].compactions for a in runs])),
            round(np.mean([a[name].mid_turn for a in runs])),
        )
        for name in h.arms
    }
    return Simulation(rows, arms, efficiency(arms), draws)


def thresholds(S, p, model, ttl, c=None, h=CLAUDE, window=fit.WINDOW):
    """Where sparkjoy asks with the figures fitted to these sessions, at `model`'s prices, as it
    would use them: each it can use, and its default for the rest (`fit.resolved`). It asks at turn
    ends from where the β threshold its question states first rises above 0 (fit.asks_from),
    and in idle sessions from where compacting one first costs less than keeping it
    (fit.idle_start). Then what the sessions cost in dollars compacting wherever sparkjoy asks,
    its questions included, from there, from where it asks with its default figures and never, and
    what the first two save per unit of effectiveness against never compacting, at the base case
    for β."""
    c = fit.prices(model, ttl) if c is None else c
    used, taken = shrink_figures(p, c, h, window)
    q, cq = fit.priced(used)
    starts = (
        fit.asks_from(q, cq, window=window),
        fit.idle_start(q, cq, window=window),
    )
    author_starts = (
        fit.default_start(h.name, window, c),
        fit.default_idle_start(h.name, window, c),
    )
    # Replay with raw K, P, E and N when valid so the replay reflects what these sessions did;
    # fall back to resolved defaults if raw K/P/N failed validation (e.g. negative K).
    replay_p = p if can_replay(p, window) else replace(p, K=q.K, P=q.P, E=0.0, N=q.N)
    arms = {
        name: [
            v.sum()
            for v in fit.arm(S, replay_p, c, ttl, threshold, idle=idle, asks=asks)
        ]
        for name, (threshold, idle, asks) in (
            ("never", (np.inf, None, None)),
            ("fitted", (*starts, starts)),
            ("author", (*author_starts, author_starts)),
        )
    }
    unit = {name: cost / work for name, (cost, work) in arms.items()}
    return {
        "model": model,
        "ttl": ttl,
        "window": window,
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
    """How the turn-end verdicts that recorded the model's β, and that the conversation didn't move on
    from, would have gone at each bias in BIASES and at the latest question's own, by the rule each
    question states: compact where β is below the threshold. For each bias, where sparkjoy starts
    asking at a turn end with the latest question's figures, and how many of the verdicts would have
    compacted, with each question's figures and window. Also the latest question's figures and
    window, which the chart draws its lines with, and the verdicts it draws: those the rule gives as
    the model gave them, at the thresholds their questions stated (`followed`), and those where the
    model went against it (`against`). None where no verdict recorded β.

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
    followed, against = [], []
    for v in asked:
        e = v.turn_end
        (followed if rule(e, e.threshold) == e.compact else against).append(v)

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
        "priced": (p, c, latest.window),
        "compacts_at": latest.compacts_at,
        "followed": followed,
        "against": against,
    }


# The figures sparkjoy's question uses, by the names of their constants in hooks/decision.ts, each
# with the Params field it comes from (None for list prices), how the page names it, how it shows
# it, and for measured figures `(count_field, singular[, plural])` for shrinkage and display.
FIGURES = (
    ("K", "K", "Context after a compaction", "tokens", ("compactions", "compaction")),
    (
        "P",
        "P",
        "System prompt and tools within it",
        "tokens",
        ("compactions", "compaction"),
    ),
    (
        "SUMMARY",
        "N",
        "Output of the request that writes the summary",
        "tokens",
        ("summaries", "summary", "summaries"),
    ),
    (
        "G",
        "g",
        "Tokens a request adds to the context",
        "count",
        ("growth_sessions", "session"),
    ),
    ("OUT", "out", "Output tokens per request", "count", ("sessions", "session")),
    (
        "IN",
        "inp",
        "Uncached input tokens per request",
        "decimal",
        ("sessions", "session"),
    ),
    (
        "READ",
        "h",
        "A context token's cost to a request, in cached reads",
        "ratio",
        ("sessions", "session"),
    ),
    ("INPUT", None, "An uncached input token, in cached reads", "price", None),
    ("WRITE", None, "A cache write, in cached reads", "price", None),
    ("OUTPUT", None, "An output token, in cached reads", "price", None),
    ("PRICE", None, "Dollars a million cached reads cost", "price", None),
    (
        "LAPSED",
        "idle_lapsed",
        "Idle checks after which you returned once the cache had expired",
        "share",
        ("idle_samples", "idle pause"),
    ),
    (
        "ENDED",
        "idle_ended",
        "Idle checks after which you never returned",
        "share",
        ("idle_samples", "idle pause"),
    ),
)

# Prior weight for shrinking each measured parameter toward sparkjoy's default:
# `(n * measured + SHRINK_PRIOR * default) / (n + SHRINK_PRIOR)`.
SHRINK_PRIOR = 5


def shrink_figures(p, c, h=CLAUDE, window=fit.WINDOW):
    """Resolve and shrink `p`'s valid measured figures toward sparkjoy's defaults at `(h, c)`:
    each blends as `(n * measured + SHRINK_PRIOR * default) / (n + SHRINK_PRIOR)` where `n` is
    its sample count on `p`. List prices (`PRICE_KEYS`) stay exact. Returns `(used, taken)`."""
    defaults = figures(*fit.defaults(h.name, c))
    raw, raw_taken = fit.resolved(figures(p, c), defaults, window)
    samples = {name: sample[0] for name, _, _, _, sample in FIGURES if sample}
    blended = {}
    for name in raw_taken:
        if name not in samples:
            blended[name] = raw[name]
            continue
        n = getattr(p, samples[name])
        blended[name] = (n * raw[name] + SHRINK_PRIOR * defaults[name]) / (
            n + SHRINK_PRIOR
        )
    return fit.resolved(blended, defaults, window)


def figures(p, c):
    """The raw figures measured in these sessions at the prices `c`, by the names of their
    constants in hooks/decision.ts. Any the window couldn't measure is left out; `shrink_figures`
    blends the rest toward sparkjoy's defaults before the report saves or uses them."""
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
    sign, mag = ("−" if n < 0 else ""), abs(n)
    if mag >= 1_000_000:
        return f"{sign}{mag / 1e6:,.1f}M"
    return f"{sign}{mag / 1000:,.1f}k" if mag < 10_000 else f"{sign}{mag / 1000:,.0f}k"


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
    """Each arm's work done and efficiency (work done per dollar) as the page shows them, in
    percent of the full window's: work done to a tenth, and efficiency from that and the costs as
    `usd` shows them, so that a reader's own division agrees."""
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
    bare = model.removeprefix("anthropic/")
    if bare.startswith("claude-"):
        # A dated id names the same model as one without its date.
        family, *version = re.sub(r"-\d{8}$", "", bare.removeprefix("claude-")).split(
            "-"
        )
        return f"{family.title()} {'.'.join(version)}"
    return model


def times(k):
    return "once" if k == 1 else f"{k:,} times"


def plural(k, noun, nouns=None):
    return f"{k:,} {noun if k == 1 else nouns or noun + 's'}"


def esc(text):
    return html.escape(str(text), quote=True)


def lead(
    found,
    S,
    verdicts,
    comparison,
    unpriced,
    projects,
    h=CLAUDE,
    window=fit.WINDOW,
    default_c=None,
    *,
    cov,
    thin=False,
):
    """The page's headline and the summary's first line, with what reads in bold between **: how
    efficient sparkjoy made these sessions against the comparison arms, what they cost and got done,
    and how many of their compactions came in the middle of a turn; or, where data is thin, a plain coverage and activity statement without a savings
    claim; or, where it made no compaction, classify-mode activity, or that it hasn't checked yet,
    where it starts, and which sessions reached that."""
    if not found:
        what = (
            "interactive Claude Code session"
            if h.name == "claude"
            else "Pi session"
            if h.name == "pi"
            else "Pi Durable conversation"
        )
        # Pi Durable's storage arrives as a temporary export that generateReport deletes, so
        # naming its folder would point the reader at a path they never chose and can't open.
        where = "" if h.name == "durable" else f" in {projects}"
        return (
            f"**No sessions to report.** No {what} of more than one "
            f"request{where} ran in this window."
        )
    n, small = len(S), len(found) - len(S)
    these = "this session" if n == 1 else f"these {n:,} sessions"
    starts = (
        f"{tokens(fit.default_start(h.name, window, default_c))} at a turn end, or "
        f"{tokens(fit.default_idle_start(h.name, window, default_c))} in a session that sits idle"
    )
    compacted = cov["sparkjoy_compactions"]
    if not S:
        k = sum(map(cramped, found))
        cause = (
            f"before {tokens(SMALL)}, at the end of a 200k context window or of a smaller "
            "auto-compact window"
        )
        which = "this session" if small == 1 else f"these {small:,} sessions"
        return (
            f"**sparkjoy checked nothing in {which}, so it cost nothing there.** "
            + (
                f"{'It' if small == 1 else 'They'} compacted {cause}."
                if k == small
                else f"{k:,} of them compacted {cause}, and none of them passed {tokens(SMALL)}."
            )
            + f" sparkjoy checks from {starts}. To have it act, use a model with a 1M context "
            "window, and set no auto-compact window below where it checks."
        )
    if comparison and not thin:
        a, e = comparison.arms, comparison.efficiency
        k, total = len(comparison.priced), cov["total"]
        one = k == 1
        noun = "main conversation" if one else "main conversations"
        # The sessions the figures cover, wherever that isn't every one on the page.
        whose = (
            f"your {noun}"
            if k == total
            else f"the {noun} of {k:,} of your {total:,} sessions"
        )
        other = "default" if h.has_default else "full"
        ran, full = as_shown(a["ran"].usd), as_shown(a["full"].usd)

        def cost(x):
            return compare(
                ran / x,
                equal="the same" if ran == x else "about the same",
                bold=True,
            )

        per = lambda name: compare(
            e["ran"][1] / e[name][1], "efficient", equal="just as", bold=True
        )
        work = compare(
            e["ran"][0] / e[other][0], "work done", equal="as much", bold=True
        ).rsplit(" ", 1)[0]
        mid = a["ran"].mid_turn, a[other].mid_turn
        return (
            f"With sparkjoy, {whose} {'was' if one else 'were'} "
            + (
                f"{per('default')} at Claude Code's 400k default and {per('full')} at the full "
                "1M window"
                if h.has_default
                else f"{per('full')} without it"
            )
            + ", by the cost model's estimate of work done per dollar. "
            + f"{'It' if one else 'They'} cost **{usd(ran)}**: "
            + (
                f"{cost(as_shown(a['default'].usd))} at the 400k default, for {work}, and "
                f"{cost(full)} at the full window."
                if h.has_default
                else f"{cost(full)} without sparkjoy, for {work}."
            )
            + (
                f" **{mid[0]:,}** of {'its' if one else 'their'} compactions came in the middle "
                f"of a turn, against **{mid[1]:,}** "
                f"{'at the 400k default' if h.has_default else 'without sparkjoy'}."
                if any(mid)
                else ""
            )
        )
    if unpriced and not comparison:
        return (
            f"sparkjoy compacted only in sessions on {', '.join(unpriced)}, which this report has "
            "no price for."
        )
    if cov["classify"] > 0 and cov["on"] == 0:
        if verdicts:
            would = sum(v.kind == "would compact" for _, v in verdicts)
            outcome = (
                "would have compacted after that check"
                if would == 1 and len(verdicts) == 1
                else f"would have compacted after **{would:,}** of those checks"
                if would
                else "kept the context each time"
                if all(v.kind == "kept" for _, v in verdicts)
                else "would have compacted after none of them"
            )
            return (
                f"In classify mode, sparkjoy checked **{times(len(verdicts))}** in "
                f"**{plural(cov['classify'], 'session')}** and {outcome}. "
                "Classify mode logs each verdict without compacting."
            )
        return (
            f"In classify mode across **{plural(cov['classify'], 'session')}**, "
            "sparkjoy logged no checks yet. Classify mode logs each verdict without compacting."
        )
    if (comparison and thin) or compacted or verdicts:
        n_checks = (
            sum(len(s.verdicts) for s in S if s.mode == "on")
            if cov["lifecycle_logged"]
            else len(verdicts)
        )
        if compacted and n_checks:
            activity = (
                f"checked **{times(n_checks)}** and compacted **{times(compacted)}**"
            )
        elif compacted:
            activity = f"compacted **{times(compacted)}**"
        elif n_checks:
            activity = f"checked **{times(n_checks)}** and compacted nothing"
        else:  # checks only in sessions in classify mode, which the next sentence counts
            activity = "logged no checks yet"
        if cov["lifecycle_logged"] and cov["on"] < cov["total"]:
            subject = (
                f"sparkjoy was on in **{cov['on']:,} of these {cov['total']:,} sessions**, "
                f"where it {activity}."
            )
        elif cov["lifecycle_logged"]:
            subject = f"sparkjoy was on in {these}, where it {activity}."
        else:
            subject = f"sparkjoy {activity} across {these}."
        # The page's tables count the checks of sessions in classify mode too.
        if cov["lifecycle_logged"] and (
            classified := sum(len(s.verdicts) for s in S if s.mode == "classify")
        ):
            subject += (
                f" In classify mode, in {plural(cov['classify'], 'session')}, it checked "
                f"**{times(classified)}** without compacting."
            )
        if not thin and not any((s.made == "sparkjoy").any() for s in S):
            return (
                f"{subject} The report compares costs once a session goes on after one of "
                "sparkjoy's compactions, and none of these did."
            )
        if compacted >= MIN_COMPACTIONS:
            need = f"compacted in at least {MIN_COMPACTED_SESSIONS} sessions"
        elif cov["compacted_sessions"] >= MIN_COMPACTED_SESSIONS:
            need = f"compacted at least {MIN_COMPACTIONS} times"
        else:
            need = (
                f"compacted at least {MIN_COMPACTIONS} times across "
                f"{MIN_COMPACTED_SESSIONS} or more sessions"
            )
        return f"{subject} The report compares costs once sparkjoy has {need}."
    if cov["off"] > 0 and cov["on"] == 0 and cov["classify"] == 0:
        off_scope = (
            these
            if cov["off"] == cov["total"]
            else f"**{cov['off']:,} of these {cov['total']:,} sessions**"
        )
        return f"sparkjoy was off in {off_scope}. `/sparkjoy on` turns it back on."
    # No check and no compaction of sparkjoy's: whether it was running, where it starts checking,
    # and which sessions reached that. One that reached it with sparkjoy on points to a fault, and
    # one that reached it with no log of sparkjoy's at all, to a plugin that isn't loaded.
    on = [s for s in S if s.mode == "on"] if cov["lifecycle_logged"] else []
    rest = [s for s in S if s.mode != "on"] if on else S
    k_on, k_rest = (sum(reached(s, h) for s in x) for x in (on, rest))
    if on:
        scope = these if len(on) == n else f"**{len(on):,} of these {n:,} sessions**"
        out = f"sparkjoy was on in {scope} and hasn't checked yet."
    else:
        out = f"sparkjoy hasn't checked in {these}."
    out += f" It checks from {starts}."
    if narrow := [s for s in on if s.window < fit.WINDOW]:
        out += (
            " It acts only in sessions with a 1M window, and "
            + ("this one" if n == 1 else f"{len(narrow):,} of them")
            + " ran in a smaller one."
        )
    if k_on:
        who_ = "It" if len(on) == 1 else f"{k_on:,} of them"
        # The turn ends sparkjoy logged from that start on: where it asked and no verdict came,
        # a fault; where it says why it asked nothing, that reason.
        first = fit.default_start(h.name, window, default_c)
        past = [
            why
            for s in on
            if reached(s, h)
            for x, why in s.logged_turns
            if x is not None and x >= first
        ]
        reasons = dict.fromkeys(why for why in past if why)
        out += f" {who_} reached that default start with sparkjoy on" + (
            ", where sparkjoy asked and no verdict came, which points to a fault: `/sparkjoy "
            "bug` drafts a report of it."
            if None in past
            else ", and its log gives why it didn't check: "
            + "; ".join(SKIPS.get(x, f"“{x}”") for x in reasons)
            + "."
            if reasons
            else ". If it should have checked, `/sparkjoy bug` drafts a report of it."
        )
    if k_rest and on:
        who_ = (
            "The other session"
            if len(rest) == 1
            else f"{k_rest:,} of the other {len(rest):,}"
        )
        # Only where none of them was in classify mode or off can sparkjoy have been not running.
        out += f" {who_} reached that" + (
            " while sparkjoy wasn't running." if all(not s.mode for s in rest) else "."
        )
    elif k_rest:
        out += f" {'It' if n == 1 else f'{k_rest:,} of them'} reached that."
        if h.name == "claude":  # with no log of sparkjoy's at all
            out += " Check that the plugin is enabled."
    if not (k_on or k_rest or len(narrow) == n):
        out += (
            " It hasn't reached that yet."
            if n == 1
            else " None of them has reached that yet."
        )
    return out


def simulated_lead(sim, h=CLAUDE):
    """The headline's sentence on how sparkjoy might have done in the sessions it didn't run in
    (`simulation`), for a page with no comparison of sessions it ran in."""
    n = len(sim.rows)
    e = sim.efficiency
    per = lambda name: compare(
        e["ran"][1] / e[name][1], "efficient", equal="just as", bold=True
    )
    which = "the session" if n == 1 else f"the {n:,} sessions"
    against = (
        f"{per('full')} at the full 1M window and {per('default')} at Claude Code's 400k "
        "default"
        if h.has_default
        else f"{per('full')} running without it"
    )
    return (
        f"Simulated in {which} it didn't run in, sparkjoy would have been {against}, by the "
        "cost model's estimate of work done per dollar."
    )


# HTML pieces.


def logo():
    """sparkjoy's lockup from assets/, its brackets and name in the page's ink and its dots in the
    accent, so it follows the page's colour scheme as the README's pair of lockups does."""
    svg = (ASSETS / "logo-light.svg").read_text(encoding="utf-8")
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


def fold(key, heading, gist, note, *body):
    """A section that waits closed under its heading and `gist`, the line that serves a reader who
    leaves it so. Its id is on what it holds, so that a link there opens it."""
    note = f'<p class="note">{note}</p>' if note else ""
    return (
        f'<details class="fold"><summary><span class="chev">›</span><h2>{heading}</h2>'
        f'<span class="gist">{gist}</span></summary>'
        f'<section id="{key}">{note}{"".join(body)}</section></details>'
    )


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


def _bar_chart(edges, series, tips, step, tick_every, marks, aria, axis, overflow=True):
    """Shared SVG bar histogram with optional `+` overflow bin and non-crossing marks."""
    lo, hi = int(edges[0]), int(edges[-1]) if overflow else int(edges[-1] + step)
    steps = ticks(max(int(sum(col for _, col in series).max()), 4))
    W, H, left, bottom, top = 900, 250, 48, 40, 44
    right = 0 if overflow else 20
    y_base = H - bottom
    slot = (W - left - right) / len(edges)
    width = min(slot - 2, 24)
    y = lambda v: y_base - v / steps[-1] * (y_base - top)
    x = lambda tok: left + (tok - lo) / step * slot
    parts = [
        f'<line class="grid" x1="{left}" x2="{W - right}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
        f'<text class="tick" x="{left - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{v:,.0f}</text>'
        for v in steps
    ]
    for i, start in enumerate(edges):
        base, cx = 0, x(start) + (slot - width) / 2
        label = (
            f"{tokens(start)}+"
            if overflow and start == hi
            else f"{tokens(start)}–{tokens(start + step)}"
        )
        for cls, col in series:
            if not (k := int(col[i])):
                continue
            parts.append(
                f'<rect class="{cls}" x="{cx:.1f}" y="{y(base + k):.1f}" width="{width:.1f}" '
                f'height="{y(base) - y(base + k):.1f}" rx="1.5"><title>{label}: {tips[i]}</title></rect>'
            )
            base += k
    tick_y = y_base + 16
    if overflow:
        hi_x = x(hi) + slot / 2
        for start in edges:
            if start == hi:
                parts.append(
                    f'<text class="tick" x="{min(hi_x, W - 18):.1f}" y="{tick_y}" text-anchor="middle">{tokens(hi)}+</text>'
                )
            elif start % tick_every == 0 and hi_x - x(start) >= 34:
                parts.append(
                    f'<text class="tick" x="{x(start):.1f}" y="{tick_y}" text-anchor="middle">{tokens(start)}</text>'
                )
    else:
        for val in range(
            int(np.ceil(lo / tick_every)) * tick_every, hi + 1, tick_every
        ):
            parts.append(
                f'<text class="tick" x="{x(val):.1f}" y="{tick_y}" text-anchor="middle">{tokens(val)}</text>'
            )
    # Left-anchored marks run top-down left-to-right, right-anchored right-to-left, so labels never cross lines.
    shown = [(at, text) for at, text in marks if lo <= at <= hi]
    ordered = [
        (False, m)
        for m in sorted(
            (m for m in shown if x(m[0]) <= W - right - 160), key=lambda m: m[0]
        )
    ] + [
        (True, m)
        for m in sorted(
            (m for m in shown if x(m[0]) > W - right - 160), key=lambda m: -m[0]
        )
    ]
    for row, (flip, (at, text)) in enumerate(ordered):
        mx, ly = x(at), top - 30 + 12 * (row % 3)
        parts.append(
            f'<line class="ref" x1="{mx:.1f}" x2="{mx:.1f}" y1="{ly + 3}" y2="{y_base}"/>'
            f'<text class="ref-label" x="{mx - 4 if flip else mx + 4:.1f}" y="{ly:.0f}" '
            f'text-anchor="{"end" if flip else "start"}">{esc(text)}</text>'
        )
    return (
        f'<div class="chart-box"><svg class="chart" viewBox="0 0 {W} {H}" role="img" '
        f'aria-label="{aria}">{"".join(parts)}'
        f'<text class="axis" x="{(left + W - right) / 2:.0f}" y="{H - 4}" text-anchor="middle">'
        f"{axis}</text></svg></div>"
    )


def histogram(questions, marks, window=fit.WINDOW):
    """Questions by the context they were asked at, each bar split by the answer, as an SVG, with
    the questions from HI on in one bar. `questions` is [(context, kind)]; `marks` is
    [(tokens, label)], each drawn as a line across."""
    if window >= 800_000:
        step, hi, tick_every = 25_000, 800_000, 100_000
    else:
        step = 10_000 if window <= 300_000 else 25_000
        hi = max(step * 4, int(window // step) * step)
        tick_every = 50_000 if window <= 300_000 else 100_000
    lo = min(max(step * int(min(x for x, _ in questions) // step), 0), hi)
    edges = np.arange(lo, hi + step, step)
    counts = {
        g: np.histogram(
            np.minimum([x for x, k in questions if k in kinds], hi + step - 1),
            np.append(edges, hi + step),
        )[0]
        for g, kinds, _ in ANSWERS
    }
    tips = [
        ", ".join(f"{counts[g][i]:,} {name}" for g, _, name in ANSWERS if counts[g][i])
        for i in range(len(edges))
    ]
    return _bar_chart(
        edges,
        [(g, counts[g]) for g, _, _ in ANSWERS],
        tips,
        step,
        tick_every,
        marks,
        "Checks by the context they ran at, split by verdict",
        "context when checked",
    )


def compaction_bins(values, marks):
    """The bars' edges, their width, how far apart the axis labels are, and whether the last bar
    holds everything past it, for histograms of contexts after a compaction that share an axis:
    `values` is all their contexts and `marks` where they draw a line."""
    arr = np.asarray(values, dtype=float)
    lo_raw, upper = min(arr.min(), *marks), max(np.percentile(arr, 99), *marks)
    # Fold extreme high outliers into a trailing overflow bin so the bulk of compactions stays legible.
    overflow = bool(arr.max() > upper + max(40_000.0, 0.5 * (upper - arr.min())))
    hi_raw = upper if overflow else max(arr.max(), *marks)
    span = max(hi_raw - lo_raw, 40_000.0)
    step = next(
        (s for s in (2_000, 5_000, 10_000, 20_000, 25_000, 50_000) if span / s <= 32),
        50_000,
    )
    lo = max(0, int(lo_raw // step) * step)
    hi = max(lo + step * 8, int(np.ceil(hi_raw / step)) * step)
    tick_every = next(
        (
            t
            for t in (5_000, 10_000, 20_000, 25_000, 50_000, 100_000, 200_000)
            if t >= step and (hi - lo) / t <= 8
        ),
        200_000,
    )
    return (
        np.arange(lo, hi + step if overflow else hi, step),
        step,
        tick_every,
        overflow,
    )


def compaction_histogram(values, marks, bins, aria, axis):
    """Contexts after a compaction, as an SVG histogram on `bins` (`compaction_bins`) with vertical
    reference marks `[(tokens, label)]` above the bars."""
    edges, step, tick_every, overflow = bins
    top = edges[-1] + step
    counts = np.histogram(np.clip(values, edges[0], top - 1), np.append(edges, top))[0]
    return _bar_chart(
        edges,
        [("compact", counts)],
        [plural(int(k), "compaction") for k in counts],
        step,
        tick_every,
        marks,
        aria,
        axis,
        overflow=overflow,
    )


DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def daily(rows, since, until, h=CLAUDE):
    """Each of `h.arms`' cost in dollars on each local day of the window, by the day of the request
    it counts at, over the sessions with a price, as [(day, {arm: dollars}, whether the window
    starts or ends within the day)]."""
    first, last = since.astimezone(), until.astimezone()
    out = {
        first.date() + timedelta(days=k): dict.fromkeys(h.arms, 0.0)
        for k in range((last.date() - first.date()).days + 1)
    }
    for r in rows:
        if r.ran.paid is None:
            continue
        days = [datetime.fromtimestamp(t).astimezone().date() for t in r.s.t]
        for name in h.arms:
            for d, x in zip(days, getattr(r, name).paid, strict=True):
                if d in out:
                    out[d][name] += x
    midnight = lambda t: t == t.replace(hour=0, minute=0, second=0, microsecond=0)
    partial = {t.date() for t in (first, last) if not midnight(t)}
    return [(d, v, d in partial) for d, v in out.items()]


def ticks(top, n=4, *, integer=False):
    """Round steps from 0 that reach `top` in about `n` of them."""
    raw = max(float(top) / n, 1.0 if integer else 1e-9 / n)
    base = 10 ** np.floor(np.log10(raw))
    step = next(
        m * base
        for m in (1, 2, 2.5, 5, 10)
        if m * base >= raw and (not integer or float(m * base).is_integer())
    )
    return np.arange(0, top + step, step)


def lines(days, h=CLAUDE):
    """Each of `h.arms`' cost per day, as an SVG line chart."""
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
    # The arms in reverse, so sparkjoy's line, often within a few dollars of the default's, is
    # drawn on top.
    for name, label in reversed(h.arms.items()):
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
    aria = (
        "Cost per day with sparkjoy, at the 400k default and at the full window"
        if h.has_default
        else "Cost per day with sparkjoy and without sparkjoy"
    )
    return (
        f'<div class="chart-box"><svg class="chart" viewBox="0 0 {W} {H}" role="img" '
        f'aria-label="{aria}">{"".join(parts)}</svg></div>'
    )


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


def work_scatter(
    points,
    *,
    lo=50,
    hi=100,
    step=10,
    base="full window",
    palette=None,
    scale=1,
):
    """Square work-done-against-cost SVG scatter shared by `/sparkjoy report` and the README's
    `work.svg`. Each entry in `points` is `(arm, cost_pct, work_pct, lines, place, title)`, where
    `place` is `"above"`, `"left"`, `"top-left"`, `"bottom-left"`, or `"below-right"` and `lines`
    is one or two label strings. Passing `palette` (CSS custom-property values) emits a standalone
    SVG whose declared width and height are scaled by `scale`."""
    side, left, top, right, bottom = 376, 56, 44, 28, 50
    W, H = left + side + right, top + side + bottom
    span = hi - lo
    x = lambda v: left + (v - lo) / span * side
    y = lambda v: top + (hi - v) / span * side

    parts = []
    if palette is not None:
        tokens = ";".join(f"--{k}:{v}" for k, v in palette.items())
        parts.append(f"<style>.square{{{tokens}}}{WORK_SCATTER_CSS}</style>")
    parts.append(
        f'<text class="title" x="10" y="22">Work done (% of {esc(base)})</text>'
        f'<polygon class="wash" points="{left},{top} {left + side},{top} {left},{top + side}"/>'
    )

    first_tick = step * np.ceil(lo / step)
    for v in np.arange(first_tick, hi + 1e-9, step):
        if v > lo + 1e-9:
            parts.append(
                f'<line class="grid" x1="{left}" x2="{left + side}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
                f'<line class="grid" x1="{x(v):.1f}" x2="{x(v):.1f}" y1="{top}" y2="{top + side}"/>'
            )
        parts.append(
            f'<text class="tick" x="{left - 8}" y="{y(v) + 3.8:.1f}" text-anchor="end">{v:.0f}%</text>'
            f'<text class="tick" x="{x(v):.1f}" y="{top + side + 18}" text-anchor="middle">{v:.0f}%</text>'
        )

    # Equal-efficiency diagonal labelled in the open lower-right triangle below it.
    at = lo + 0.69 * span
    dx, dy = x(at) + 10, y(at) + 10
    parts.append(
        f'<line class="ref" x1="{left}" y1="{top + side}" x2="{left + side}" y2="{top}" stroke-dasharray="4 3"/>'
        f'<text class="tick" x="{dx:.1f}" y="{dy:.1f}" text-anchor="middle" '
        f'transform="rotate(-45 {dx:.1f} {dy:.1f})">equal efficiency</text>'
    )

    # Open-chevron arrow toward more work for less cost.
    tx, ty = x(lo + 0.075 * span), y(lo + 0.935 * span)
    hx, hy = tx - 15, ty - 15
    parts.append(
        f'<line class="cue" x1="{tx:.1f}" y1="{ty:.1f}" x2="{hx:.1f}" y2="{hy:.1f}"/>'
        f'<polyline class="cue" fill="none" '
        f'points="{hx + 7.1:.1f},{hy + 2.1:.1f} {hx:.1f},{hy:.1f} {hx + 2.1:.1f},{hy + 7.1:.1f}"/>'
        f'<text class="cue-text" x="{tx + 8:.1f}" y="{ty - 3:.1f}">MORE EFFICIENT</text>'
    )

    for arm, cost_pct, work_pct, lines, place, title in points:
        px, py = x(cost_pct), y(work_pct)
        r = 6 if arm == "ran" else 5
        parts.append(
            f'<circle class="pt {arm}" cx="{px:.1f}" cy="{py:.1f}" r="{r}"'
            + (f"><title>{esc(title)}</title></circle>" if title else "/>")
        )
        if place == "above":
            lx, ly, anchor = max(px, left + 52), py - 24, "middle"
        elif place == "left":
            lx, ly, anchor = px - (r + 7), py + 4, "end"
        elif place == "bottom-left":
            lx, ly, anchor = px - 10, py + 15, "end"
        elif place == "below-right":
            lx, ly, anchor = min(px + 10, left + side - 84), py + 16, "start"
        else:  # "top-left"
            lx, ly, anchor = px + 4, py - 22, "end"
        for i, line in enumerate(lines):
            cls = f"pt-name {arm}" if i == 0 else "pt-sub"
            parts.append(
                f'<text class="{cls}" x="{lx:.1f}" y="{ly + 14 * i:.1f}" text-anchor="{anchor}">'
                f"{esc(line)}</text>"
            )

    parts.append(
        f'<line class="axis-line" x1="{left}" x2="{left + side}" y1="{top + side}" y2="{top + side}"/>'
        f'<text class="axis" x="{left + side / 2:.1f}" y="{H - 8}" text-anchor="middle">'
        f"Cost (% of {esc(base)})</text>"
    )
    has_default = any(arm == "default" for arm, *_ in points)
    aria = (
        "Work done against cost with sparkjoy, at the 400k default and at the full window"
        if has_default
        else "Work done against cost with sparkjoy and without sparkjoy"
    )
    attrs = (
        f'class="square" xmlns="http://www.w3.org/2000/svg" '
        f'width="{round(W * scale)}" height="{round(H * scale)}" viewBox="0 0 {W} {H}"'
        if palette is not None
        else f'class="chart square" viewBox="0 0 {W} {H}"'
    )
    return f'<svg {attrs} role="img" aria-label="{aria}">{"".join(parts)}</svg>'


def work_against_cost(a, e, h=CLAUDE):
    """Each of `h.arms`' work done against its cost, both in percent of the baseline arm's, as a
    square SVG scatter, so that the two shares read alike, as the README's chart draws them: the
    diagonal along which efficiency is the same, and an arrow toward more work for less cost."""
    full = as_shown(a["full"].usd)
    point = {
        name: (100 * as_shown(x.usd) / full, e[name][0], e[name][1])
        for name, x in a.items()
    }
    # The least share stands 13 points or more from the axis, so that a label left of it fits.
    lo = max(0, 10 * np.floor(min(min(c, w) for c, w, _ in point.values()) / 10 - 1.3))
    peak = max(max(c, w) for c, w, _ in point.values())
    hi = 105 if peak <= 105 else 10 * np.ceil(peak / 10 + 0.5)
    span = hi - lo
    step = 10 if span <= 80 else 20 if span <= 160 else 50
    # Place sparkjoy centered above its point when above the diagonal (matching the README) and
    # below-right when on or below it so the diagonal stays clear; the 400k default sits below-left
    # and the baseline above-left of (100%, 100%).
    place_for = {
        "ran": "above" if point["ran"][1] > point["ran"][0] else "below-right",
        "default": "bottom-left",
        "full": "top-left",
    }
    points = [
        (
            name,
            c,
            w,
            (h.arms[name], f"{per:.1f}% efficiency"),
            place_for[name],
            f"{h.arms[name]}: cost {c:.1f}%, work done {w:.1f}%, efficiency {per:.1f}%",
        )
        for name, (c, w, per) in point.items()
    ]
    svg = work_scatter(
        points,
        lo=lo,
        hi=hi,
        step=step,
        base="full window" if h.has_default else "running without sparkjoy",
    )
    return section(
        "work-against-cost",
        "Work done against cost",
        "The table's shares as a chart. A point above the diagonal got more done per dollar than "
        + ("the full window" if h.has_default else "running without sparkjoy")
        + " did, and one below it less.",
        f'<div class="chart-box">{svg}</div>',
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


def chart_data(r, replayed, h=CLAUDE):
    """What the page's script draws for a session: its context as it ran, logged, and where the
    sessions were `replayed`, its comparison arms; a dot for each question, at the request before
    it; and a mark for each compaction that wasn't sparkjoy's."""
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
                [
                    j,
                    round(y / 1000),
                    "x",
                    f"{when(t)} · {tokens(y)} · {who(by, False, h)}",
                ]
            )
    extra = {}
    if replayed:
        extra["full"] = squeeze(r.full.trace)
        if h.has_default and r.default is not None:
            extra["default"] = squeeze(r.default.trace)
    if s.window != fit.WINDOW:
        extra["ymax"] = max(1, round(s.window / 1000))
    return {
        "n": len(s.size),
        "ran": squeeze(s.size),
        **extra,
        "dots": dots,
        "from": when(s.t[0]),
        "to": when(s.t[-1]),
    }


def events(s, h=CLAUDE):
    """The session's questions and compactions, newest first, as a table. Each answer to compact
    says whether a compaction followed it; a compaction of sparkjoy's that no answer asked for in
    the window, as one it finished after a restart, has a row of its own."""
    made = made_at(s)
    asked = asking(s)
    answered = {id(v) for v in asked.values()}
    rows = []
    for v in s.verdicts:
        lone = v.kind == "compacted" and id(v) not in answered
        status = ' <span class="small">· no compaction followed</span>' if lone else ""
        comp = beta_comparison(v.beta, v.threshold)
        reason = esc(v.reason) + (
            f' <span class="small">· {esc(comp)}</span>' if comp else ""
        )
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
                reason,
            )
        )
    for t, by, before, mid, idle in made:
        if by == "sparkjoy" and t in asked:
            continue
        what = h.event_what(by)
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


def legend(replayed, h=CLAUDE):
    """The legend of an opened session's chart, naming the replayed lines where there are any."""
    replayed_lines = (
        '<span><i class="line default"></i>400k default</span>'
        '<span><i class="line full"></i>full 1M window</span>'
        if h.has_default
        else '<span><i class="line full"></i>without sparkjoy</span>'
    )
    return (
        '<span class="legend"><span><i class="line ran"></i>'
        + ("as run</span>" if replayed else "context per request</span>")
        + (replayed_lines if replayed else "")
        + MARKS
    )


# How the charts' legends name each mark, by its dot's code (CODES): the mark's class and words.
MARK_KEYS = (
    ("c", "compacted", "to compact"),
    ("w", "would compact", "to compact, none followed"),
    ("k", "kept", "to keep"),
    ("o", "other", "dropped"),
    ("x", "square", "another's compaction"),
    ("f", "failed", "failed or no verdict"),
)
# Each mark carries its code, so an opened session's legend keeps only the marks its chart draws.
MARKS = (
    "".join(
        f'<span data-code="{code}">{mark(cls)}{label}</span>'
        for code, cls, label in MARK_KEYS
    )
    + "</span>"
)


MODE_LABELS = {
    "off": " · sparkjoy off",
    "classify": " · classify mode",
    "": " · sparkjoy not running",
}


def sessions_list(
    rows, replayed, h=CLAUDE, *, show_mode=False, foot_rows=None, compare=True
):
    """Every session, each a row that opens into its chart and its questions, sortable and
    searchable by the page's script. Its costs compare the arms where `compare`, as where the page
    compares costs, every arm replayed alike; otherwise each session's cost is what its log
    records."""
    data = {}
    items = []
    arms = list(h.arms) if compare else ["ran"]
    usd = {arm: lambda r, arm=arm: getattr(r, arm).usd for arm in arms}
    if not compare:
        usd["ran"] = lambda r: r.logged
    for i, r in enumerate(sorted(rows, key=lambda r: -(usd["ran"](r) or 0))):
        s = r.s
        data[i] = chart_data(r, replayed, h)
        model = (
            ""
            if h.name == "claude" and s.model == "claude-opus-5-5"
            else f" · {model_name(s.model)}"
        )
        mode_tag = MODE_LABELS.get(s.mode, "") if show_mode else ""
        span = (
            day(s.t[0])
            if day(s.t[0]) == day(s.t[-1])
            else f"{day(s.t[0])}–{day(s.t[-1])}"
        )
        keys = {
            "search": f"{s.title} {span}{model}{mode_tag}".lower(),
            "name": s.title.lower(),
            "last": f"{s.t[-1]:.0f}",
            "requests": len(s.size),
            "compactions": len(s.compactions),
            "questions": len(s.verdicts),
            **{arm: f"{usd[arm](r) or 0:.2f}" for arm in arms},
            "subagents": f"{r.subagents or 0:.2f}",
        }
        attrs = " ".join(f'data-{k}="{esc(v)}"' for k, v in keys.items())
        body = (
            '<div class="detail">'
            + (
                f'<p class="small">Its subagents cost {dollars(r.subagents)} more, on top of '
                + ("each column.</p>" if compare else "its cost.</p>")
                if r.subagents
                else ""
            )
            + f'<div class="big" data-i="{i}"></div>'
            + (
                events(s, h)
                if s.verdicts or s.compactions
                else '<p class="note">sparkjoy decided nothing in this session.</p>'
            )
            + "</div>"
        )
        costs = "".join(
            f'<span class="num{" strong" if arm == "ran" else ""}">{dollars(usd[arm](r))}</span>'
            for arm in arms
        )
        items.append(
            f'<details class="session" id="s-{esc(s.session_id)}" {attrs}'
            f"{' hidden="until-found"' if i >= ROWS else ''}>"
            f'<summary><span class="name"><span class="title">{esc(s.title)}</span>'
            f'<span class="meta">{span} · {len(s.size):,} requests{esc(model)}{esc(mode_tag)}</span></span>'
            f'<span class="spark" data-i="{i}"></span>'
            f'<span class="num">{len(s.compactions) or ""}</span>'
            f'<span class="num">{len(s.verdicts) or ""}</span>'
            f"{costs}"
            f'<span class="num">{dollars(r.subagents)}</span></summary>{body}</details>'
        )
    cols = [
        ("name", "Session", "name"),
        (None, "Context per request", "spark-head"),
        ("compactions", "Compactions", "num"),
        ("questions", "Checks", "num"),
        *((arm, h.arms[arm], "num") for arm in arms),
        ("subagents", "Subagents", "num"),
    ]
    head = (
        '<div class="list-head" role="row">'
        + "".join(
            f'<button type="button" class="{cls}" data-sort="{key}">{label}</button>'
            if key
            else f'<span class="{cls}">{label}</span>'
            for key, label, cls in cols
        )
        + "</div>"
    )
    totals = rows if foot_rows is None else foot_rows
    priced = [r for r in totals if usd["ran"](r) is not None]
    total = lambda arm: sum(usd[arm](r) for r in priced)
    unpriced = len(totals) - len(priced)
    subs = [r.subagents for r in totals if r.subagents is not None]
    foot_label = (
        f"All {plural(len(totals), 'session')} with sparkjoy on"
        if len(totals) < len(rows)
        else f"All {plural(len(totals), 'session')}"
    )
    foot = (
        f'<div class="list-foot"><span class="name">{foot_label}'
        + (f", costs of the {len(priced):,} with a price" if unpriced else "")
        + "</span>"
        f'<span></span><span class="num">{sum(len(r.s.compactions) for r in totals):,}</span>'
        f'<span class="num">{sum(len(r.s.verdicts) for r in totals):,}</span>'
        + "".join(
            f'<span class="num{" strong" if arm == "ran" else ""}">{dollars(total(arm))}</span>'
            for arm in arms
        )
        + f'<span class="num">{dollars(sum(subs)) if subs else "—"}</span></div>'
    )
    more = (
        f'<button type="button" class="more" data-total="{len(rows)}">Show all {len(rows):,} sessions</button>'
        if len(rows) > ROWS
        else ""
    )
    foot = more + foot
    # The legends name a replayed line only where one parts from a session as it ran: elsewhere
    # it lies under that session's own.
    parted = replayed and any(
        not np.array_equal(r.ran.trace, arm.trace)
        for r in rows
        for arm in (r.full, r.default)
        if arm is not None
    )
    full_legend = (
        f'<span><i class="line full"></i>'
        f"{'at the full 1M window' if h.has_default else 'without sparkjoy'}</span>"
        if parted
        else ""
    )
    search = (
        '<div class="list-tools"><input type="search" class="find" placeholder="Find a session" '
        'aria-label="Find a session"><span class="matches small" aria-live="polite"></span>'
        '<span class="legend"><span><i class="line ran"></i>context as run</span>'
        f"{full_legend}</span></div>"
    )
    list_cls = {3: "list", 2: "list two-arms", 1: "list one-arm"}[len(arms)]
    return (
        search
        + f'<template id="legend">{legend(parted, h)}</template>'
        + f'<div class="{list_cls}">{head}{"".join(items)}{foot}</div>',
        data,
    )


CSS = (
    """
:root { color-scheme: light dark; --page: #ffffff; --ink: #18181b; --muted: #62605a; --faint: #8a8983;
  --rule: #eae8e2; --axis: #b8b5ab; --tile: #f6f5f2; --ran: #bf397a; --default: #3b78b8; --full: #c97452;
  --keep: #e9b3cc; --other: #a3a9b3; --bad: #d23b3c; --against: #1f6feb; --good: #247e63; --wash: 0.035;
  --link: #b0306e; --hover: #faf9f7; }
@media (prefers-color-scheme: dark) { :root { --page: #0d1117; --ink: #ecebe6; --muted: #9e9c93;
  --faint: #7d7c74; --rule: #21262d; --axis: #4a4e57; --tile: #161b22; --ran: #e05b9c; --default: #60a0e6;
  --full: #dc8766; --keep: #f0b8d2; --other: #8d97a6; --bad: #eb6263; --against: #58a6ff; --good: #3cb38d; --wash: 0.055;
  --link: #ec6da9; --hover: #12171e; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink);
  font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }
p { overflow-wrap: break-word; }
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
main > ul, main > ol { margin: 8px 0 14px; padding-left: 22px; }
main > :is(ul, ol) li { margin: 4px 0; }
blockquote { margin: 12px 0; padding: 6px 14px; border-left: 3px solid var(--rule); color: var(--muted); }
blockquote p { margin: 4px 0; }
pre { margin: 10px 0; padding: 10px 14px; background: var(--tile); border-radius: 6px; overflow-x: auto; font-size: 12.5px; }
pre code { background: none; padding: 0; }
hr { border: 0; border-top: 1px solid var(--rule); margin: 24px 0; }
.note { color: var(--muted); margin: 2px 0 14px; }
.small { font-size: 12.5px; color: var(--muted); }
.share { display: inline-block; min-width: 5.6em; font-size: 12.5px; color: var(--muted); }
.lead { font-size: 22px; line-height: 1.35; margin: 26px 0 18px; letter-spacing: -0.01em; }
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
table.arms.two-arms td:first-child, table.arms.two-arms th:first-child { width: 56%; }
table.arms.two-arms td.num, table.arms.two-arms th.num { width: 22%; }
table.arms :is(td, th) { padding: 9px 12px; }
table.arms :is(td, th):first-child { padding-left: 0; } table.arms :is(td, th):last-child { padding-right: 0; }
table.arms :is(td, th):nth-child(2) { background: var(--tile); }
table.arms td:nth-child(2) { font-weight: 600; }
.hint { display: block; color: var(--muted); font-size: 12px; font-weight: 400; }
.arms th .key { display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 6px; }
.key.ran { background: var(--ran); } .key.default { background: var(--default); } .key.full { background: var(--full); }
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
.split .none { background: var(--axis); }
.outcomes { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 14px 20px; margin: 10px 0 12px; }
.outcomes .split { height: 18px; margin-top: 2px; } .outcomes .legend { margin: 5px 0 0; gap: 2px 14px; }
@media (max-width: 600px) { .outcomes { grid-template-columns: minmax(0, 1fr); gap: 4px; } .outcomes > :nth-child(2n) { margin-bottom: 12px; } }
.chart .l { stroke-width: 2; } .chart .pt { stroke: var(--page); stroke-width: 1.5; }
.chart .pt.ran { fill: var(--ran); } .chart .pt.default { fill: var(--default); } .chart .pt.full { fill: var(--full); }
.chart .pt.partial { fill: var(--page); stroke-width: 1.5; } .chart .pt.partial.ran { stroke: var(--ran); }
.chart .pt.partial.default { stroke: var(--default); } .chart .pt.partial.full { stroke: var(--full); }
.legend { display: inline-flex; gap: 14px; flex-wrap: wrap; color: var(--muted); font-size: 12.5px; align-items: center; }
.chart-box + .legend { margin: 8px 0 18px; }
/* A chart keeps its labels legible on a narrow screen and scrolls sideways within its box, which
   shades the edge where more of it lies and shows its scrollbar. */
.chart-box, .detail .big { overflow-x: auto; scrollbar-width: thin; scrollbar-color: var(--faint) transparent;
  background:
    linear-gradient(to right, color-mix(in srgb, var(--ink) 22%, transparent), transparent) left / 0 100% no-repeat,
    linear-gradient(to left, color-mix(in srgb, var(--ink) 22%, transparent), transparent) right / 0 100% no-repeat;
  animation: shade-edges linear; animation-timeline: scroll(self x); animation-range: 0% 125%; }
/* The scroll position sets each shade's width. A chart that fits can't scroll, so both stay at 0.
   The scroll ends at 80% of the animation: Chrome and Firefox can keep the last frame of one that
   finishes, which would leave a shade when the window widens and the chart fits. */
@keyframes shade-edges {
  0% { background-size: 0 100%, 16px 100%; }
  8%, 72% { background-size: 16px 100%; }
  80% { background-size: 16px 100%, 0 100%; }
}
:is(.chart-box, .detail .big)::-webkit-scrollbar { height: 6px; }
:is(.chart-box, .detail .big)::-webkit-scrollbar-thumb { background: var(--faint); border-radius: 3px; }
.chart-box > .chart:not(.square), .detail .big svg { min-width: 720px; }
.chart.square { max-width: 460px; }
.chart.square .title { fill: var(--muted); font-size: 11.5px; font-weight: 400; letter-spacing: 0; }
.legend i.line { display: inline-block; width: 14px; height: 0; border-top: 2px solid; vertical-align: 3px; margin-right: 5px; }
.legend i.sw, th i.sw { display: inline-block; width: 10px; height: 10px; border-radius: 3px; vertical-align: -1px; margin-right: 5px; }
i.ran, i.compact { color: var(--ran); background: var(--ran); }
i.default { color: var(--default); } i.full { color: var(--full); }
i.keep { background: var(--keep); } i.other { background: var(--other); } i.bad { background: var(--bad); }
i.none { background: var(--axis); } i.against { background: var(--against); }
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
/* Sections that wait closed, one line each. */
details.fold { border-bottom: 1px solid var(--rule); }
details.fold > summary { display: grid; grid-template-columns: 18px 230px minmax(0, 1fr); gap: 12px;
  padding: 11px 0; cursor: pointer; list-style: none; align-items: baseline; }
details.fold > summary:hover { background: var(--hover); }
details.fold h2 { font-size: 15px; margin: 0; }
details.fold .gist { color: var(--muted); font-size: 13px; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin: 0 0 26px; }
.tile { background: var(--tile); border-radius: 8px; padding: 12px 16px 14px; display: grid;
  grid-row: span 3; grid-template-rows: subgrid; row-gap: 2px; align-content: start; }
.tile .label { color: var(--muted); font-size: 12.5px; }
.tile b { font-size: 28px; font-weight: 600; margin: 2px 0; letter-spacing: -0.02em; }
.tile .sub { color: var(--muted); font-size: 12.5px; }
details.fold > section { padding: 2px 0 28px; scroll-margin-top: 60px; }
:not(details.fold) + details.fold { margin-top: 44px; border-top: 1px solid var(--rule); }
@media (max-width: 600px) { details.fold > summary { grid-template-columns: 18px minmax(0, 1fr); }
  details.fold .gist { grid-column: 2; } }
summary::-webkit-details-marker { display: none; }
summary .chev, .list summary::before { color: var(--faint); transition: transform .12s; display: inline-block; }
details[open] > summary .chev { transform: rotate(90deg); }
/* Sessions. */
.list-tools { display: flex; gap: 16px; align-items: center; flex-wrap: wrap; margin: 6px 0 10px; }
.find { font: inherit; padding: 5px 10px; border: 1px solid var(--rule); border-radius: 6px; background: var(--page);
  color: var(--ink); width: 220px; }
.list-head, .list summary, .list-foot { display: grid; gap: 10px; align-items: center;
  grid-template-columns: minmax(0, 1fr) 110px repeat(6, 66px); padding: 6px 0 6px 26px; }
.list.two-arms :is(.list-head, summary, .list-foot) {
  grid-template-columns: minmax(0, 1fr) 110px repeat(5, 66px); }
.list.one-arm :is(.list-head, summary, .list-foot) {
  grid-template-columns: minmax(0, 1fr) 110px repeat(4, 66px); }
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
  .list:not(.two-arms, .one-arm) :is(.list-head, summary, .list-foot) { grid-template-columns: minmax(120px, 1fr) 64px 84px 84px 84px; }
  .list:not(.two-arms, .one-arm) :is(.list-head, summary, .list-foot) > :is(:nth-child(2), :nth-child(4), :nth-child(8)) { display: none; }
  .list.two-arms :is(.list-head, summary, .list-foot) { grid-template-columns: minmax(120px, 1fr) 64px 84px 84px; }
  .list.two-arms :is(.list-head, summary, .list-foot) > :is(:nth-child(2), :nth-child(4), :nth-child(7)) { display: none; }
  .list.one-arm :is(.list-head, summary, .list-foot) { grid-template-columns: minmax(120px, 1fr) 64px 84px; }
  .list.one-arm :is(.list-head, summary, .list-foot) > :is(:nth-child(2), :nth-child(4), :nth-child(6)) { display: none; }
  .list-tools .legend { display: none; }
}
/* On a phone, the name and the costs with sparkjoy and without. */
@media (max-width: 600px) {
  .list:not(.two-arms, .one-arm) :is(.list-head, summary, .list-foot) { grid-template-columns: minmax(0, 1fr) 72px 72px; }
  .list:not(.two-arms, .one-arm) :is(.list-head, summary, .list-foot) > :is(:nth-child(3), :nth-child(6)) { display: none; }
  .list.two-arms :is(.list-head, summary, .list-foot) { grid-template-columns: minmax(0, 1fr) 72px 72px; }
  .list.two-arms :is(.list-head, summary, .list-foot) > :is(:nth-child(3), :nth-child(7)) { display: none; }
  .list.one-arm :is(.list-head, summary, .list-foot) { grid-template-columns: minmax(0, 1fr) 72px; }
  .list.one-arm :is(.list-head, summary, .list-foot) > :nth-child(3) { display: none; }
  .list .meta { white-space: normal; }
}
.spark svg { display: block; }
.detail { padding: 4px 0 18px 26px; }
.detail .big svg { width: 100%; height: auto; display: block; margin: 4px 0 10px; }
.events { font-size: 12.5px; }
.events td:nth-child(-n+4) { white-space: nowrap; }
:is(.events, .boundary) td:last-child { min-width: 260px; }
/* On a phone each row's reason takes a line of its own under the row's figures. */
@media (max-width: 600px) {
  :is(table.events, table.boundary), :is(table.events, table.boundary) > :is(thead, tbody) { display: block; }
  :is(table.events, table.boundary) tr { display: grid; gap: 0 10px; }
  table.boundary tr { grid-template-columns: 3em 4.5em 4em minmax(0, 1fr); }
  table.events tr { grid-template-columns: 7.5em 4em minmax(0, 1fr) 4.5em; }
  :is(table.events, table.boundary) tr > :last-child { grid-column: 1 / -1; min-width: 0; }
  :is(table.events, table.boundary) thead th:last-child { display: none; }
}
.chart .iqr { fill: var(--rule); fill-opacity: 0.85; }
.chart .med { stroke: var(--ink); stroke-width: 2; stroke-linecap: round; }
.chart text.stream { fill: var(--ink); font-weight: 600; font-size: 12px; }
.detail .scroll { max-height: 340px; overflow-y: auto; border-top: 1px solid var(--rule); }
.detail thead th { position: sticky; top: 0; background: var(--page); }
button.more { margin: 10px 0 10px 26px; font: inherit; font-size: 13px; color: var(--link); background: none;
  border: 1px solid var(--rule); border-radius: 6px; padding: 6px 12px; cursor: pointer; }
.chart .group { stroke: var(--ran); stroke-width: 0.8; } .chart .group.compact { fill: var(--ran); } .chart .group.keep { fill: var(--keep); }
.chart .pt.against { fill: var(--against); }
svg .l { fill: none; stroke-width: 1.6; stroke-linejoin: round; vector-effect: non-scaling-stroke; pointer-events: none; }
svg .l.ran { stroke: var(--ran); } svg .l.default { stroke: var(--default); stroke-width: 1.1; }
svg .l.full { stroke: var(--full); stroke-width: 1.1; }
svg .d { stroke: var(--page); stroke-width: 1.5; } svg .d.c { fill: var(--ran); } svg .d.w { fill: color-mix(in srgb, var(--ran) 45%, var(--page)); }
/* A session chart draws its marks under its lines, where a halo would only erase a dense run's
   neighbours; keeps stay rings. */
.big svg .d:not(.k) { stroke: none; }
svg .d.k { fill: var(--page); stroke: var(--ran); } svg .d.o, svg .d.x { fill: var(--other); } svg .d.f { fill: var(--bad); }
.detail > .legend { margin: 6px 0 0; }
svg .g { stroke: var(--rule); }
.chart .iso { fill: none; stroke: var(--muted); stroke-width: 1.2; } .chart .iso.mine { stroke: var(--ink); stroke-width: 2; } .chart text.mine { fill: var(--ink); }
svg .t { fill: var(--muted); font-size: 11px; }
footer { margin-top: 48px; border-top: 1px solid var(--rule); padding-top: 12px; color: var(--muted); font-size: 12.5px; }
footer li { margin: 4px 0; }
"""
    + WORK_SCATTER_CSS
    + "\n"
)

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
  const ymax = d.ymax || 1000
  const x = (i, n) => l + (n > 1 ? i / (n - 1) : 0) * (W - l - r)
  const y = k => H - b - Math.min(k, ymax) / ymax * (H - t - b)
  if (full) {
    for (let i = 0; i <= 4; i++) {
      const k = Math.round(ymax * i / 4)
      el('line', { class: 'g', x1: l, x2: W - r, y1: y(k), y2: y(k) }, svg)
      const label = !k ? '0' : k >= 1000 ? (k % 1000 ? (k / 1000).toFixed(1) : k / 1000) + 'M' : k + 'k'
      el('text', { class: 't', x: l - 6, y: y(k) + 4, 'text-anchor': 'end' }, svg).textContent = label
    }
    el('text', { class: 't', x: l, y: H - 4 }, svg).textContent = d.from
    el('text', { class: 't', x: W - r, y: H - 4, 'text-anchor': 'end' }, svg).textContent = d.to + ` · ${d.n.toLocaleString()} requests`
  }
  const radius = d.dots.length > 150 ? 2.5 : d.dots.length > 60 ? 3 : 4
  // The marks go under the lines, which take no pointer: a run of checks at every turn end
  // would otherwise draw a band of dots over the line it marks.
  if (full) for (const [j, k, code, tip] of d.dots) {
    // Another's compaction is a square, each answer a circle.
    const c = code === 'x'
      ? el('rect', { class: 'd x', x: x(j, d.n) - radius, y: y(k) - radius, width: 2 * radius, height: 2 * radius }, svg)
      : el('circle', { class: 'd ' + code, cx: x(j, d.n), cy: y(k), r: radius }, svg)
    el('title', {}, c).textContent = tip
  }
  for (const name of lines.filter(name => d[name])) {
    const v = d[name].match(/../g).map(p => parseInt(p, 36))
    el('polyline', { class: 'l ' + name, points: v.map((k, i) => `${x(i, v.length).toFixed(1)},${y(k).toFixed(1)}`).join(' ') }, svg)
  }
  return svg
}
for (const box of document.querySelectorAll('.spark[data-i]'))
  box.appendChild(draw(data[box.dataset.i], 110, 30, [1, 1, 2, 2], ['full', 'ran'], false))
for (const det of document.querySelectorAll('details.session')) det.addEventListener('toggle', () => {
  const box = det.querySelector('.big')
  if (det.open && !box.firstChild) {
    const d = data[box.dataset.i]
    const key = document.getElementById('legend').content.cloneNode(true)
    const drawn = new Set(d.dots.map(([, , code]) => code))
    for (const span of key.querySelectorAll('[data-code]')) if (!drawn.has(span.dataset.code)) span.remove()
    box.before(key)
    box.appendChild(draw(d, 900, 190, [40, 2, 8, 22], ['full', 'default', 'ran'], true))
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


def glance(comparison, misses_, verdicts, h=CLAUDE):
    """Tiles for what these sessions did beside their cost, which the headline gives: how often they
    compacted in the middle of a turn and at all, what sparkjoy's questions cost, and how often they
    missed the prompt cache against the main conversations' requests."""
    a = comparison.arms
    ran = a["ran"]
    if h.has_default:
        default = a["default"]
        mid_sub = (
            f"{default.mid_turn:,} at the 400k default, {a['full'].mid_turn:,} at the full window; "
            "fewer is better"
        )
        comp_other = (
            f"; the 400k default would compact every {default.requests / default.compactions:,.0f}"
            if default.compactions
            else ""
        )
    else:
        full = a["full"]
        mid_sub = f"{full.mid_turn:,} without sparkjoy; fewer is better"
        comp_other = (
            f"; without sparkjoy, every {full.requests / full.compactions:,.0f}"
            if full.compactions
            else ""
        )
    tiles = [
        tile(f"{ran.mid_turn:,}", "Mid-turn compactions", mid_sub),
        tile(
            f"{ran.compactions:,}",
            "Compactions",
            f"one every {ran.requests / ran.compactions:,.0f} requests{comp_other}"
            if ran.compactions
            else "none",
        ),
        tile(
            usd(comparison.check_usd),
            "Cost of checks",
            f"{plural(len(verdicts), 'check')}"
            + (
                f", plus {plural(samples, 'sample')} logged but never acted on;"
                if (
                    samples := sum(
                        len(r.s.samples) + len(r.s.turn_end_samples)
                        for r in comparison.rows
                    )
                )
                else ","
            )
            + f" {pct(comparison.check_usd / ran.usd, False)} of the main conversations' cost",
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
                f"{len(logged):,} of the {plural(measured, 'check')} whose cache use was logged"
                + (
                    f", {'all' if shared == len(logged) else shared} while other sessions lost "
                    "their cache too"
                    if shared
                    else ""
                ),
            )
        )
    return f'<div class="tiles">{"".join(tiles)}</div>'


def arms_table(rows, a, e, labels, h=CLAUDE, checks=None):
    """The table that sets the Arms `a` of the sessions `rows` side by side, each under its label in
    `labels`: their work done for each dollar and in all (`e`), their cost, with their subagents'
    and what of it went on sparkjoy's checks (`checks`, a hint and dollars), and compactions."""
    subs = [
        r.subagents for r in rows if r.ran.usd is not None and r.subagents is not None
    ]
    sub = sum(subs)
    covers = (
        ""
        if len(subs) == len(rows)
        else f", in the {plural(len(subs), 'session')} with a price"
    )
    # The compactions every arm keeps, as the session ran: a typed /compact, or another tool's.
    kept = Counter(
        by for r in rows for _, by, _ in r.s.compactions if by not in fit.DECIDED
    )
    user_noun = "manual compaction" if h.name == "durable" else "typed /compact"
    other_noun = (
        "compaction by another tool"
        if h.name == "claude"
        else "compaction by another extension"
    )
    kept = " and ".join(
        plural(kept[by], noun, noun.replace("compaction", "compactions", 1))
        for by, noun in (("user", user_noun), ("other", other_noun))
        if kept[by]
    )

    def row(label, hint, cells):
        return [f'{label}<span class="hint">{hint}</span>', *cells]

    body = [
        row(
            "Efficiency",
            "higher is better; work done per dollar, relative to "
            + ("the full window" if h.has_default else "running without sparkjoy"),
            [f"{per:.1f}%" for _, per in e.values()],
        ),
        row(
            "Work done",
            "higher is better; more where the model said the work needed the context",
            [f"{work:.1f}%" for work, _ in e.values()],
        ),
        row("Cost", "lower is better", [usd(x.usd) for x in a.values()]),
    ]
    if checks:
        hint, spent = checks
        body.append(
            row("Cost of checks, included", hint, [usd(spent), *["—"] * (len(a) - 1)])
        )
    if sub:
        # Each total from the figures as shown, so that the row adds up as the reader adds it.
        body.append(
            row(
                "With subagents",
                f"their {usd(sub)} as they ran, counted the same in each{covers}",
                [usd(as_shown(x.usd) + as_shown(sub)) for x in a.values()],
            )
        )
    body += [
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
        f'<span class="key {name}"></span>{label}' for name, label in labels.items()
    ]
    return table(
        head,
        body,
        numeric=tuple(range(1, 1 + len(labels))),
        cls="arms" if h.has_default else "arms two-arms",
    )


def cost_section(comparison, unpriced, h=CLAUDE, *, excluded_sessions=0, simulated=0):
    """How efficient the sessions were, what they got done and what they cost in each of `h.arms`,
    side by side, with which way each row is better. `unpriced` counts the sessions left out for
    want of a price, by model, and `simulated` of the `excluded_sessions` have a simulation of
    their own (`simulation_section`)."""
    rows, a, e = comparison.rows, comparison.arms, comparison.efficiency
    scope = (
        f" across the {plural(len(rows), 'session')} where sparkjoy was on"
        if excluded_sessions
        else ""
    )
    note = (
        f"The same {a['ran'].requests:,} requests{scope} as they ran with sparkjoy, and replayed "
        "without its compactions"
        + (
            ": at Claude Code's 400k default, which compacts after any request from "
            f"{tokens(fit.DEFAULT)}, and at the full 1M window, which compacts at about "
            f"{tokens(fit.AUTO)}."
            if h.has_default
            else f", letting {h.label} compact on its own as the context nears its limit."
        )
    )
    if simulated:
        note += (
            f" {plural(simulated, 'session')} it didn't run in "
            f'{"is" if simulated == 1 else "are"} <a href="#simulation">simulated with it</a> '
            "instead."
        )
    if unpriced:
        n = sum(unpriced.values())
        note += (
            f" {plural(n, 'session')} on {' and '.join(unpriced)}, which this report has no price "
            f"for, {'counts' if n == 1 else 'count'} only toward the compactions."
        )
    n_checks, n_samples = (
        sum(len(r.s.verdicts) for r in rows),
        len(comparison.samples),
    )
    checks = plural(n_checks, "check") + (
        f", and {usd(comparison.sample_usd)} on {plural(n_samples, 'sample')} it logs without "
        "acting on"
        if n_samples
        else ""
    )
    out = arms_table(rows, a, e, h.arms, h, (checks, comparison.check_usd))
    if h.has_default and a["default"].mid_turn:
        plain = comparison.without_mid_turn()
        out += (
            "<p>How sparkjoy compares with the 400k default depends on how far a compaction in the "
            "middle of a turn sets the work back, which the model estimates. If one set it back no "
            "more than a compaction at a turn's end, sparkjoy would have been "
            f"{compare(plain['ran'][1] / plain['default'][1], 'efficient', equal='just as')} the "
            "400k default.</p>"
        )
    return section("cost", "Efficiency and cost", note, out)


def daily_section(comparison, since, until, h=CLAUDE):
    """What the sessions cost on each day in each of `h.arms`, or nothing for a single day."""
    days = daily(comparison.rows, since, until, h)
    if len(days) < 2:
        return ""
    whole = [v for _, v, part in days if not part and any(v.values())] or [
        v for _, v, _ in days
    ]
    ran = [v["ran"] for v in whole]
    legend = "".join(
        f'<span><i class="line {name}"></i>{label}</span>'
        for name, label in h.arms.items()
    )
    return fold(
        "daily",
        "Cost per day",
        f"{usd(min(ran))} to {usd(max(ran))} a day in the "
        f"{plural(len(comparison.priced), 'session')} compared above",
        "Their main conversations, checks included, subagents left out, each request on the day it was "
        "made. A hollow point marks a day the window starts or ends within.",
        lines(days, h),
        f'<p class="legend">{legend}</p>',
    )


def method_section(comparison, h=CLAUDE):
    """What the comparison in `cost_section` rests on: how the replay prices requests and counts
    work, and which turns the difference from the 400k default came in (`against_default`)."""
    models = [m for m, _ in Counter(r.s.model for r in comparison.priced).most_common()]
    betas = [comparison.betas[m] for m in models]
    sources = [
        plural(n, noun)
        for kind, noun in (("turn", "check"), ("mid_turn", "mid-turn sample"))
        if (n := sum(logged[kind] for _, logged in betas))
    ]
    source = (
        "These β come from sparkjoy's defaults, fitted to its author's sessions"
        + (
            " and moved toward the β that each session's own model gave across all your sessions "
            f"({' and '.join(sources)}), with the defaults weighing as much as {BETA_PRIOR} more "
            "of each"
            if sources
            else ""
        )
        + "."
    )
    mid_at = [
        f"{beta_text(lines['mid_turn'].a)} on {model_name(m)}"
        for m, (lines, logged) in zip(models, betas, strict=True)
        if logged["mid_turn"]
    ]
    # sparkjoy's default comes from samples asked before the question gave the model an average.
    told = (
        " The check behind those samples tells the model what β averages in the middle of a "
        "turn, with examples, so their mean rests partly on what it was told."
        if mid_at
        else ""
    )
    default = beta_text(fit.default_lines()["mid_turn"].a)
    if not mid_at:
        mid_at = [default]
    elif len(mid_at) < len(models):
        mid_at.append(f"and sparkjoy's default of {default} on the others")
    work = (
        f'Work done is the <a href="{DOC}">cost model</a>\'s estimate of what the requests got '
        "done, as a share of "
        + ("the full window's" if h.has_default else "running without sparkjoy")
        + ". A request with context x does (x&nbsp;/&nbsp;1M)<sup>β</sup> of what it would with "
        "1M. A turn after a check that gave β counts at that β, as if the model's estimates were "
        "right. Every other turn"
        + (f" ({comparison.filled:,} of them)" if comparison.filled else "")
        + " counts at the β that a line fitted to those checks gives at the context the turn "
        "starts at. After a compaction in the middle of a turn, the rest of that turn, until its "
        "context grows back to the size before the compaction, counts at the mean β that mid-turn "
        f"samples gave ({', '.join(mid_at)}), and never above what it would do at the turn's own "
        f"β. {source}{told} A compaction's summary and the cache write after it count as cost but "
        "not as work."
    )
    cost = (
        "Costs replay each session's logged requests at "
        + (
            "the list prices of its model"
            if h.has_default
            else "the prices recorded for its model"
        )
        + ": as they ran, with every compaction where it ran and sparkjoy's checks included; and "
        "without sparkjoy's compactions."
        + (
            " Without them, Claude Code also compacts an idle context from "
            f"{tokens(fit.CC_IDLE)} in a session someone had open."
            if h.has_default
            else ""
        )
        + " On a subscription the same tokens count against usage limits rather than a bill."
    )
    return fold(
        "method",
        "How it's worked out",
        "how work done and cost are estimated"
        + (
            ", and where the difference from the 400k default came from"
            if h.has_default
            else ""
        ),
        "",
        f"<p>{work}</p><p>{cost}</p>",
        against_default(comparison) if h.has_default else "",
    )


def simulation_section(sim, h=CLAUDE):
    """How sparkjoy might have done in the sessions it didn't run in (`simulation`), in each of
    `h.arms`, side by side, and how the simulation works."""
    a, e, n = sim.arms, sim.efficiency, len(sim.rows)
    these = "this session" if n == 1 else f"these {n:,} sessions"
    labels = {**h.arms, "ran": "With sparkjoy, simulated"}
    against = (
        "at Claude Code's 400k default, which compacts after any request from "
        f"{tokens(fit.DEFAULT)}, and at the full 1M window, which compacts at about "
        f"{tokens(fit.AUTO)}"
        if h.has_default
        else f"as they ran, with {h.label} compacting on its own as the context nears its limit"
    )
    they = "it" if n == 1 else "they"
    note = (
        f"sparkjoy didn't run in {these}: {they} came before it was installed, or while it was "
        f"off. Here {they} {'is' if n == 1 else 'are'} replayed as if sparkjoy had been on, "
        f"against the same {a['ran'].requests:,} requests {against}."
    )
    out = arms_table(sim.rows, a, e, labels, h) + (
        f'<p class="small">The model\'s verdicts in {these} are unknown, so the replay '
        "draws them. At each check sparkjoy would have made, it takes a β at random from "
        f"sparkjoy's author's checks, which count as {BETA_PRIOR} checks, and any that the "
        "session's own model answered in your sessions. It compacts where that β is below the "
        "check's threshold, as the model's verdicts do. Where "
        f"the next request came within {fit.VERDICT_SECONDS} seconds of a turn's end, it drops "
        "the verdict, as sparkjoy does once the conversation has moved on. Work done counts each "
        "turn a verdict judged at its β, and every other turn at the β that a line fitted to the "
        "same checks gives at the context the turn starts at. Every figure is the mean of "
        f"{sim.draws} such replays.</p>"
    )
    return section("simulation", "Simulated with sparkjoy", note, out)


def against_default(comparison):
    """Where the sessions with sparkjoy cost more or less than at the 400k default, and got more or
    less done, by the turns the difference came in: those a verdict judged, by its answer; those
    the default cuts in the middle; the rest; the request after each compaction in either; and
    sparkjoy's questions. Each column's All row is the difference the cost table shows."""
    labels = {
        "keep": "Turns after the model chose to keep the context",
        "compact": "Turns after the model chose to compact",
        "cut": "Turns with no check before them, which the 400k default cuts in the middle",
        "other": "Other turns with no check before them",
        "compaction": "The request after each compaction",
        "questions": "sparkjoy's checks",
    }
    # Requests, the context they carried with sparkjoy and at the default, and dollars.
    acc = {key: np.zeros(4) for key in labels}
    a, e = comparison.arms, comparison.efficiency
    parts = []
    for r, ok in zip(comparison.priced, comparison.masks, strict=True):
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
        parts.append(label[ok])
    r, d, full = a["ran"], a["default"], a["full"]
    label = np.concatenate(parts)
    work, price = comparison.work, comparison.price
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
                "From comparing all three columns at once",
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
        "<h3>Against the 400k default</h3>"
        + table(
            [
                "",
                "Requests",
                "Mean context as run",
                "Mean context at the 400k default",
                "Cost",
                "Work done, points",
            ],
            body,
            numeric=(1, 2, 3, 4, 5),
            foot=foot,
        )
        + '<p class="small">Work done is in percentage points of the full window, showing each '
        "group's share of the difference between sparkjoy and the 400k default. With sparkjoy the "
        f"requests carry {tokens(total[1] / total[0])} on average, against "
        f"{tokens(total[2] / total[0])} at the default. sparkjoy "
        "keeps more context than the default in the turns after the model chose to keep the context, and in long turns that "
        "start below where it checks, which the default cuts in the middle and sparkjoy leaves to "
        "end."
        + (
            " The cost table compares all three columns at once rather than sparkjoy with the "
            "default alone, and its row here is what that moves the total by."
            if round(agree, 1)
            else ""
        )
        + "</p>"
    )


def after_compaction(S, fitted, h=CLAUDE, default_c=None):
    """The context on the first request after each compaction, as a histogram that marks the median,
    and under it, on the same axis, the figure sparkjoy's checks take for a compaction (K), one
    compaction at a time (`fit.settled`), marked with the K they use and the default; nothing for
    fewer than two compactions."""
    sizes = [int(s.size[j]) for s, j in fit.first_after_compaction(S)]
    if len(sizes) < 2:
        return ""
    p25, median, p75 = np.percentile(sizes, [25, 50, 75])
    spread = (
        f"; half fell between {tokens(p25)} and {tokens(p75)}"
        if len(sizes) >= 10
        else ""
    )
    note = f"Context on the first request after each of {len(sizes):,} compactions{spread}."
    first = [(median, f"your median: {tokens(median)}")]
    default = fit.defaults(h.name, default_c)[0].K
    own = fitted["figures"]["K"] if fitted and "K" in fitted["taken"] else default
    planned = [(default, f"sparkjoy default: {tokens(default)}")]
    if tokens(own) != tokens(default):
        planned.insert(0, (own, f"fitted from these sessions: {tokens(own)}"))
    settled = fit.settled(S)
    if len(settled) < 2:
        settled = planned = []
    else:
        note += (
            " The context then grows faster than usual for a while, for example as files are read "
            "again, and sparkjoy counts that growth too. The second chart adds the extra growth over "
            f"{fit.SPAN} requests, for the {len(settled):,} compactions whose next turn ran that "
            "long."
        )
    bins = compaction_bins([*sizes, *settled], [at for at, _ in first + planned])
    charts = compaction_histogram(
        sizes,
        first,
        bins,
        "Distribution of context on the first request after a compaction",
        "first request after a compaction",
    )
    if settled:
        charts += compaction_histogram(
            settled,
            planned,
            bins,
            f"Distribution of context after a compaction once {fit.SPAN} requests have grown it",
            f"first request, plus the extra growth over the next {fit.SPAN}",
        )
    return (
        '<div class="hist"><h3>Context after a compaction</h3>'
        f'<p class="small">{note} The smaller the context, the more a compaction saves.</p>'
        f"{charts}</div>"
    )


# What came after a compaction, by its name in `follows`: its color, and how the page names it.
OUTCOMES = (
    ("lapsed", "compact", "cache expired by the next request"),
    ("warm", "other", "cache still warm at the next request"),
    ("none", "none", "no request since"),
)


def outcome_row(label, k):
    """A bar of one kind of sparkjoy's compactions, split by when the next request came (the Counter
    `k`, from `follows`), with each part's count and share under it."""
    n = sum(k.values())
    parts = [(cls, k[key], name) for key, cls, name in OUTCOMES if k[key]]
    return (
        f'<div>{label}<span class="hint">{plural(n, "compaction")}</span></div>'
        f'<div>{split(parts)}<p class="legend">'
        + "".join(
            f'<span><i class="sw {cls}"></i>{name}: {v:,} ({v / n:.1%})</span>'
            for cls, v, name in parts
        )
        + "</p></div>"
    )


def compactions_section(
    S, verdicts, fitted, h=CLAUDE, window=fit.WINDOW, default_c=None
):
    """How often the sessions compacted and who compacted them, the median context they compacted,
    whether the next request after each of sparkjoy's compactions came before the cache expired,
    and what sparkjoy's questions answered, by what prompted them."""
    made = [m for s in S for m in made_at(s)]
    by = {}
    for _, origin, before, mid, idle in made:
        by.setdefault(who(origin, idle, h), []).append((before, mid))
    order = [
        "sparkjoy, at a turn end",
        "sparkjoy, in an idle session",
        h.who_label("auto"),
        h.who_label("idle"),
        h.who_label("user"),
        h.who_label("other"),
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
    # The answers these checks gave, so a column or swatch no check fills stays off the page.
    given = Counter(v.kind for _, v in verdicts)
    answers = [a for a in ANSWERS if any(given[kind] for kind in a[1])]
    q_rows = []
    for label, vs in counted:
        k = Counter(v.kind for v in vs)
        parts = [(cls, sum(k[x] for x in kinds), name) for cls, kinds, name in answers]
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
                    for cls, _, name in answers
                ),
                "",
            ],
            q_rows,
            numeric=range(1, 2 + len(answers)),
            foot=foot,
        )
        if q_rows
        else ""
    )
    said = given["compacted"]
    ran = sum(by == "sparkjoy" for s in S for _, by, _ in s.compactions)
    notes = [
        "A verdict is dropped when the conversation moved on before it came."
        if given["dropped"]
        else "",
        "A check failed or got no verdict when an error stopped it, or when "
        "the model's reply was missing or not in the form the check asks for."
        if any(given[kind] for kind in ANSWERS[-1][1])
        else "",
        f"{plural(said, 'verdict')} said to compact and {plural(ran, 'compaction')} followed: "
        f"{h.refusal_hint}"
        if said > ran
        else "",
    ]
    if any(notes):
        asked += f'<p class="small">{" ".join(n for n in notes if n)}</p>'
    defaults = (
        fit.default_start(h.name, window, default_c),
        fit.default_idle_start(h.name, window, default_c),
    )
    starts = fitted["starts"] if fitted else defaults
    whose = "fitted" if fitted else "default"
    sizes = [(v.tokens, v.kind) for _, v in verdicts if v.tokens]
    unsized = len(verdicts) - len(sizes)
    marks = [
        (starts[1], f"idle, {whose}: {tokens(starts[1])}"),
        (starts[0], f"turn ends, {whose}: {tokens(starts[0])}"),
    ]
    if h.has_default:
        marks.append(
            (
                fit.DEFAULT,
                f"Claude Code's 400k default compacts at {tokens(fit.DEFAULT)}",
            )
        )
    chart = (
        '<div class="hist"><h3>Checks by the context they ran at</h3>'
        + histogram(sizes, marks, window=window)
        + '<p class="legend">'
        + "".join(
            f'<span><i class="sw {cls}"></i>{name}</span>'
            for cls, kinds, name in answers
            if any(kind in kinds for _, kind in sizes)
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
    outcomes = "".join(
        outcome_row(label, after[key])
        for key, label in (("turn end", "At turn ends"), ("idle", "In idle sessions"))
        if sum(after[key].values())
    )
    after_html = (
        "<h3>What came after sparkjoy's compactions</h3>"
        f'<div class="outcomes">{outcomes}</div>'
        '<p class="small">Where the next request came after the cache expired, the '
        "compaction saved writing the whole context to the cache again. Where it came before, the "
        "compaction cost its summary and the cache write of the smaller context, and each request "
        "after it read less.</p>"
        if outcomes
        else ""
    )

    def checks(turn, idle, wait=""):
        """Where sparkjoy checks at turn ends from `turn` and in idle sessions from `idle`, leaving
        out a kind of check whose size is never, as where an idle check can't pay."""
        return ", and ".join(
            f"{where} from {tokens(at)}"
            for where, at in (("at turn ends", turn), (f"in idle sessions{wait}", idle))
            if np.isfinite(at)
        )

    # Pi and Pi Roam keep an idle session's 5-minute cache warm for a while, and sparkjoy asks after
    # (`idlePlan` in pi/shared.ts).
    kept_warm = "" if h.name == "claude" else ", or 31 where Pi keeps it warm"
    wait = (
        f" ({fit.IDLE[3600] // 60} minutes idle, {fit.IDLE[300] // 60} on the 5-minute cache"
        f"{kept_warm})"
    )
    note = (
        (
            f"By default, sparkjoy checks {by_default}: where compacting can first be "
            "worthwhile."
            if (by_default := checks(*defaults, wait))
            else ""
        )
        + (
            f" With the figures fitted below, it checks {with_fit}. Each check here ran under "
            "the figures sparkjoy had at the time."
            if fitted and (with_fit := checks(*starts)) and verdicts
            else f" With the figures fitted below, it checks {with_fit}."
            if fitted and with_fit
            else ""
        )
    ).strip()
    mid = sum(m[3] for m in made)
    gist = plural(len(made), "compaction") + (f", {mid:,} mid-turn" if mid else "")
    if verdicts:
        gist += (
            f"; {said + given['would compact']:,} of {plural(len(verdicts), 'check')} said to "
            "compact"
        )
    return fold(
        "compactions",
        "Compactions and checks",
        gist,
        note,
        who_table,
        after_compaction(S, fitted, h, default_c),
        after_html,
        asked,
        chart,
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
    return f'<a href="#s-{esc(s.session_id)}">{esc(s.title)}</a>'


def asked_cost(s, v):
    """What a question cost in dollars, at its session's model's list prices, or 0 for a model
    with no price here or a question that names no context."""
    c = fit.session_prices(s)
    if c is None or not v.tokens:
        return 0.0
    return fit.check(v, c) * c.read


def problems_section(S, verdicts, missed, unasked, floor, h=CLAUDE, worse=()):
    """Where sparkjoy fell short, each a row that opens into its cases: checks that missed the
    prompt cache or failed, verdicts that came too late, returns to a large context of `floor`
    or more with no idle check between, and the sessions `worse` off for it. Each row's cost is what the cases cost over what they would
    have, as its rows say."""
    out = []
    measured = sum(v.measured for _, v in verdicts)
    if missed or measured:
        shared = [m for m in missed if m.others]
        lost, due = cache_lost(S)
        body = (
            "<p>A check reads the context from the prompt cache that the session's last turn "
            "wrote. Beside each miss are the sessions that sent a request between that turn's end "
            "and the check (this one included, if it sent any), and how many of them had to write "
            f"their whole context to the cache again. {h.miss_hint} "
            "The cost is what reading the "
            "rest of the context from a cache write cost over reading it from the cache.</p>"
            + (
                f'<p class="small">For comparison, {lost:,} of the {plural(due, "request")} these '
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
                f"{tokens(floor)} is where sparkjoy checks idle sessions by default. {h.unasked_hint}</p>"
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
    if worse:
        shown = sorted(worse, key=lambda r: r.full.usd - r.ran.usd)[:12]
        without = "at the full window" if h.has_default else "without sparkjoy"
        out.append(
            problem(
                f"Sessions that cost more with sparkjoy than {without}",
                f"{len(worse):,}",
                cents(sum(round(r.ran.usd, 2) - round(r.full.usd, 2) for r in worse)),
                "<p>A compaction costs its summary and the cache write after it, so it costs more "
                "than it saves where the session ends, or moves on to other work, soon after; "
                "sparkjoy's checks, and any that missed the cache, add to it. "
                + (
                    f"The {len(shown)} with the largest difference, of {len(worse):,}:"
                    if len(worse) > len(shown)
                    else ""
                )
                + "</p>"
                + table(
                    [
                        "Session",
                        "Compactions",
                        h.arms["ran"],
                        h.arms["full"],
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


def figures_section(S, p, c, fitted, saved, kept_reason, h=CLAUDE):
    """The figures fitted to these sessions beside sparkjoy's defaults, and whether they were
    saved for the question to use."""
    window = fitted.get("window", fit.WINDOW)
    dp, dc = fit.defaults(h.name, c)
    q, cq = fit.priced(fitted["figures"])
    turn, idle = fitted["starts"]
    default_turn = fit.default_start(h.name, window, c)
    default_idle = fit.default_idle_start(h.name, window, c)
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
            tokens(default_turn),
            tokens(turn),
            moved(default_turn, turn),
        ],
        [
            "In idle sessions, from",
            tokens(default_idle),
            tokens(idle),
            moved(default_idle, idle),
        ],
    ]
    rows.insert(0, "Where sparkjoy checks")
    points = beta_points(window)
    rows.append(
        "At a turn end, compact when the model puts the work ahead's β below this"
    )
    for x in points:
        a = fit.beta_threshold(dp, dc, x, window=window)
        b = fit.beta_threshold(q, cq, x, window=window)
        rows.append(
            [
                f"at {tokens(x)}",
                f"{a:.2f}",
                f"{b:.2f}",
                "same" if a == b else f"{'+' if b > a else '−'}{abs(b - a):.2f}",
            ]
        )
    rows.append(
        "In an idle session, compact when the model puts the work ahead's β below this"
    )
    for x in points:
        # As the idle question states it, to two decimals.
        a = round(fit.idle_beta(dp, dc, x, window=window), 2)
        b = round(fit.idle_beta(q, cq, x, window=window), 2)
        rows.append(
            [
                f"at {tokens(x)}",
                f"{a:.2f}",
                f"{b:.2f}",
                "same" if a == b else f"{'+' if b > a else '−'}{abs(b - a):.2f}",
            ]
        )
    taken = set(fitted["taken"])
    body = table(
        ["", "Default", "Fitted", "Change"],
        rows,
        numeric=(1, 2, 3),
        cls="fit",
    )
    param_rows = []
    for name, field, label, kind, sample in FIGURES:
        if field is None:
            continue
        a = default_figures[name]
        raw = getattr(p, field)
        used = fitted["figures"][name]
        n = getattr(p, sample[0])
        title = (
            f'{label} <span class="small">({SYMBOLS[field]})</span>'
            if SYMBOLS[field]
            else label
        )
        if np.isfinite(raw):
            measured_cell = (
                f'{show(kind, raw)}<span class="hint">{plural(n, *sample[1:])}</span>'
            )
        else:
            measured_cell = "not measured"
        if name in taken:
            weight = n / (n + SHRINK_PRIOR)
            fitted_cell = (
                f'{show(kind, used)}<span class="hint">{weight:.0%} yours</span>'
            )
            delta_cell = change(kind, a, used)
        else:
            fitted_cell = f'{show(kind, a)}<span class="hint">default</span>'
            delta_cell = "default used" if name in unused else ""
        param_rows.append(
            [title, show(kind, a), measured_cell, fitted_cell, delta_cell]
        )
    body += "<h3>Measured in the sessions</h3>" + table(
        ["", "Default", "Measured", "Fitted", "Change"],
        param_rows,
        numeric=(1, 2, 3, 4),
        cls="fit",
    )
    prices = (
        f"Priced at {model_name(fitted['model'])} list prices, "
        f"{'1-hour' if fitted['ttl'] == 3600 else '5-minute'} cache, where a cached read costs "
        f"${mine['PRICE'] * 1e6:.2f} a million: an output token costs "
        f"{mine['OUTPUT']:g} cached reads, a cache write {mine['WRITE']:g} and an uncached input token "
        f"{mine['INPUT']:g}"
        + (
            ". Prices are left out of the saved file so each model keeps its own."
            if h.name != "claude"
            else ", as the defaults do."
            if all(mine[k] == default_figures[k] for k in ("OUTPUT", "WRITE", "INPUT"))
            else f" (the defaults: {default_figures['OUTPUT']:g}, {default_figures['WRITE']:g} and "
            f"{default_figures['INPUT']:g})."
        )
    )
    more = lambda saved, gloss="": compare(
        1 / (1 - saved), f"efficient{gloss}", equal="just as", digits=1
    )
    replay = (
        "To weigh these sizes against the defaults, the report replays these sessions at those "
        "prices compacting at every check, as if every verdict said to compact, unlike the replay "
        "at the top of the page, which keeps each compaction where it ran. Checking from the sizes "
        f"your figures set, this replay is {more(fitted['saved'], ' (work done per dollar)')} "
        "compacting only at the end of the full window; checking from the default sizes, it is "
        f"{more(fitted['saved_author'])} at the full window. Idle sessions are checked from the smallest size at which compacting one costs "
        "less than keeping it for work that barely depends on what came before; work that depends "
        "more on it is better kept until the session is larger. From that size on, the likely cost "
        "of writing the context to the cache again once the cache expires can outweigh what "
        "compacting costs: the compaction itself, and the context the work ahead loses."
    )
    unused_clause = (
        ", but for those marked “default used”, which it can't use." if unused else "."
    )
    if saved and h.name == "durable":
        status = (
            "Saved: pass these figures to "
            "<code>createSparkjoyDurableExtension({ figures })</code> so checks use them in "
            f"place of the defaults{unused_clause}"
        )
    elif saved:
        status = (
            "Saved: from the next turn end, sparkjoy checks from these sizes using these figures "
            f"in place of its defaults{unused_clause}"
        )
    else:
        status = f"Not saved, so sparkjoy keeps the figures it has: {esc(kept_reason)}."
    example_n = SHRINK_PRIOR * 10
    note = (
        f"Fitted to {'this session' if len(S) == 1 else f'these {len(S):,} sessions'}. "
        "Each figure averages what your sessions measured with sparkjoy's default, which "
        f"counts as much as {SHRINK_PRIOR} of the compactions, summaries, sessions or idle "
        f"pauses the figure was measured from. With {SHRINK_PRIOR} of yours, your measurement "
        f"and the default count equally; with {example_n}, yours counts for "
        f"{example_n / (example_n + SHRINK_PRIOR):.0%}. The "
        f'<a href="{DOC}">cost model</a> explains each figure.'
    )
    return fold(
        "figures",
        "Fitted figures",
        # Pi Durable uses saved figures only once they are passed to it (`status`).
        f"sparkjoy {'now checks' if saved and h.name != 'durable' else 'would check'} from "
        f"{tokens(turn)} at turn ends "
        f"(default {tokens(default_turn)}) and {tokens(idle)} in idle sessions (default "
        f"{tokens(default_idle)})",
        note,
        f'<p class="status">{status}</p>',
        body,
        f'<p class="small">{prices} {replay}</p>',
    )


# The biases the chart of the bias toward compacting draws a line for, beside the one last used.
DRAWN = (-2, 0, 2)


def bias_chart(biases, h=CLAUDE):
    """The β below which sparkjoy's question tells the model to compact at a turn end, against the
    context the session holds there, as an SVG line for each bias in DRAWN and the one last used,
    with the figures and window of the latest question; and under them the turn-end answers in the
    window that gave β, in dots by context, β and answer, each as large as its count: a dot for
    each answer would pile thousands into one block. An answer that went against the threshold its
    question stated has a dot of its own over them, since the lines are the latest question's and
    can't show it."""
    p, c, window = biases["priced"]
    compacts_at = biases.get("compacts_at")
    mine = biases["bias"]
    answers = [
        (v.tokens, v.turn_end.beta) for v in biases["followed"] + biases["against"]
    ]
    W, H, left, right, top, bottom = 900, 330, 52, 96, 26, 36
    drawn = sorted({*DRAWN, mine})
    drawn_starts = {bias: fit.asks_from(p, c, bias, window) for bias in drawn}
    x1 = window
    if window >= 500_000:
        min_x = min(
            [200_000]
            + [s for s in drawn_starts.values() if np.isfinite(s)]
            + [at for at, _ in answers]
        )
        x_tick, x_step = 100_000, 5_000
        x0 = int(min_x // x_tick) * x_tick
    else:
        x0 = 0
        x_tick = 50_000 if window >= 150_000 else 25_000
        x_step = 2_000
    if compacts_at and x0 + x_step <= compacts_at < window:
        end = compacts_at
    elif h.has_default and window == fit.WINDOW:
        end = fit.AUTO
    else:
        end = max(x0 + x_step, window - harnesses.PI_RESERVE)
    top_beta = max([1.0, *(np.ceil(b * 4) / 4 for _, b in answers)])
    top_beta = min(top_beta, fit.BETA_TOP)
    bot_beta = min([0.0, *(np.floor(b * 4) / 4 for _, b in answers)])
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
    for v in range(x0, x1 + 1, x_tick):
        parts.append(
            f'<text class="tick" x="{x(v):.1f}" y="{H - bottom + 16}" text-anchor="middle">'
            f"{tokens(v) if v < 1_000_000 else '1M'}</text>"
        )
    parts.append(
        f'<text class="axis" x="{(left + W - right) / 2:.0f}" y="{H - 4}" text-anchor="middle">'
        "context at a turn end</text>"
        f'<text class="axis" x="8" y="{top - 12}">β</text>'
        # Which side of a line is which: work whose β lies below it compacts.
        f'<text class="axis" x="{x(x0 + 0.8 * (x1 - x0)):.0f}" y="{y(0.1):.0f}" text-anchor="middle">'
        "β below the line: the model compacts</text>"
        f'<text class="axis" x="{x(x0 + 0.6 * (x1 - x0)):.0f}" y="{y(0.92 * top_beta):.0f}" '
        'text-anchor="middle">β above the line: the model keeps the context</text>'
    )
    inside = lambda v: (
        max(x0, min(v.tokens, x1)),
        max(bot_beta, min(v.turn_end.beta, top_beta)),
    )
    groups = {}
    for v in biases["followed"]:
        at, b = inside(v)
        cell = (
            round(b * 10),
            int(at // 25_000),
            "keep" if v.kind == "kept" else "compact",
        )
        groups.setdefault(cell, []).append((at, b))
    most = max(map(len, groups.values()), default=1)
    radius = lambda k: max(12 * np.sqrt(k / most), 2)
    for (_, _, cls), found in sorted(groups.items(), key=lambda g: -len(g[1])):
        at, b = np.mean(found, axis=0)
        name = "to keep" if cls == "keep" else "to compact"
        parts.append(
            f'<circle class="group {cls}" cx="{x(at):.1f}" cy="{y(b):.1f}" r="{radius(len(found)):.1f}">'
            f"<title>{len(found):,} {name}, around {tokens(at)} and β {beta_text(b)}</title></circle>"
        )
    ends = []
    # Each line from where sparkjoy starts asking at that bias, where its β threshold leaves 0, to
    # the end of the context window, where the session compacts whatever the work.
    for bias in drawn:
        start = drawn_starts[bias]
        if not np.isfinite(start) or start >= end:
            continue
        xs = [start, *range(int(start // x_step + 1) * x_step, int(end), x_step)]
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
    if ends:
        ends.sort()
        middle = np.mean([at for at, _, _ in ends])
        for i, (_, name, is_mine) in enumerate(ends):
            parts.append(
                f'<text class="tick{" mine" if is_mine else ""}" x="{x(end) + 6:.1f}" '
                f'y="{middle + 13 * (i - (len(ends) - 1) / 2) + 4:.1f}">{name}</text>'
            )
    for v in biases["against"]:
        at, b = inside(v)
        did, side = (
            ("Compacted", "wasn't below")
            if v.turn_end.compact
            else ("Kept", "was below")
        )
        parts.append(
            f'<circle class="pt against" cx="{x(at):.1f}" cy="{y(b):.1f}" r="5">'
            f"<title>{did} at {tokens(v.tokens)}, though its β of {beta_text(v.turn_end.beta)} {side} "
            f"the threshold of {beta_text(v.turn_end.threshold)}: {esc(v.reason)}</title></circle>"
        )
    return (
        f'<div class="chart-box"><svg class="chart" viewBox="0 0 {W} {H}" role="img" '
        'aria-label="The β below which the model compacts at a turn end, against the context, at '
        f'each bias toward compacting">{"".join(parts)}</svg></div>'
        + '<p class="legend">'
        + (
            '<span><i class="sw compact"></i>to compact</span>'
            '<span><i class="sw keep"></i>to keep</span>'
            f"<span>the largest dot is {plural(most, 'verdict')}</span>"
            if groups
            else ""
        )
        + (
            '<span><i class="sw against"></i>went against the threshold it was told: '
            f"{len(biases['against']):,}</span>"
            if biases["against"]
            else ""
        )
        + "</p>"
    )


def bias_section(biases, h=CLAUDE):
    """At each bias toward compacting in BIASES and the one last used, where sparkjoy starts asking at a turn
    end and how many of the window's turn-end verdicts would have compacted (`recount`)."""
    n = biases["verdicts"]
    mine = lambda bias, cell: f"<b>{cell}</b>" if bias == biases["bias"] else cell
    rows = [
        [
            mine(
                bias,
                beta_text(bias, "g")
                + (" (last used)" if bias == biases["bias"] else ""),
            ),
            mine(bias, tokens(start)),
            mine(bias, f"{compacted:,} of {n:,}"),
        ]
        for bias, start, compacted in biases["rows"]
    ]
    last = beta_text(biases["bias"], "g")
    note = (
        "This is sparkjoy's <code>compact_bias</code> setting, the one dial for compacting more or "
        "less often. A bias of 2 makes sparkjoy count a compaction at half its cost, and −2 at "
        "twice its cost. "
        + (
            "Yours was 0, the default, when it last checked. "
            if last == "0"
            else f"Yours was {last} when it last checked, and the default is 0. "
        )
        + "Each check asks the model for β, how much the work ahead gains from context, and tells it "
        "to compact where β is below the line for the context the session holds. A higher bias "
        "raises the line, so the model compacts at more turn ends and sparkjoy starts checking at a "
        f"smaller context. {h.config_bias_hint}"
    )
    compacted = {bias: k for bias, _, k in biases["rows"]}
    gist = (
        f"{last} when last checked; a bias of 2 would have compacted at "
        f"{compacted[2]:,} of {plural(n, 'turn end')}, and −2 at {compacted[-2]:,}"
    )
    return fold(
        "compact-bias",
        "Bias toward compacting",
        gist,
        note,
        bias_chart(biases, h)
        + table(
            [
                "Bias",
                "Starts checking at, with the latest check's figures",
                "Would have compacted",
            ],
            rows,
            numeric=(1, 2),
        ),
        f'<p class="small">The table replays at each bias the {plural(n, "turn end")} in this '
        "window where the model estimated β for the work ahead, and the conversation waited for its "
        "verdict. It compacts where the model's β is below the line at that bias, as the check tells it to. "
        "At the thresholds those checks stated, the model went against that rule at "
        f"{len(biases['against']):,} of the {n:,} turn ends"
        + (", each a dot of its own on the chart" if biases["against"] else "")
        + ". It holds each β as the model gave it, at any "
        "bias, and a bias that starts checking earlier would also check at turn ends where the model gave "
        "no β to replay. Where sparkjoy starts checking takes the figures of the latest check.</p>",
    )


def beta_text(b, fmt=".2f"):
    """Format a β value with a real minus sign and no negative zero."""
    v = 0.0 if abs(b) < 1e-9 else b
    return f"{v:{fmt}}".replace("-", "−")


def beta_comparison(beta, threshold):
    """Compare a verdict's β with its threshold in the words of its line in the transcript
    (`betaComparison` in hooks/decision.ts): 'value of context 1.50 > 0.37 threshold'."""
    if beta is None or threshold is None:
        return ""
    sign = "<" if beta < threshold else ">" if beta > threshold else "="
    return f"value of context {beta_text(beta)} {sign} {beta_text(threshold)} threshold"


# The bars of `beta_chart`, from the baseline up: a class, its name, and the kinds of verdict it
# counts.
BETA_BARS = (
    ("compact", "to compact", ("compacted", "would compact")),
    ("keep", "to keep", ("kept",)),
)
BETA_STEP = 0.05


def beta_chart(streams):
    """The model's β estimates in each non-empty stream of `streams`, `(label, noun, [(s, v)])`: a
    row of bars BETA_STEP wide, each split by answer and as tall as its count beside the row's
    tallest, with the middle 50% and the median in a strip below."""
    W, left, right, top, bottom, tall = 900, 172, 22, 26, 38, 84
    strip, gap = 20, 24
    clamp = lambda b: max(-fit.BETA_TOP, min(fit.BETA_TOP, b))
    all_b = [clamp(v.beta) for _, _, items in streams for _, v in items]
    lo = float(np.floor(min([0.0, *all_b]) * 2) / 2)
    hi = float(np.ceil(max([2.0, *all_b]) * 2) / 2)
    x = lambda b: left + (b - lo) / (hi - lo) * (W - left - right)
    width = max(x(BETA_STEP) - x(0) - 2, 2)
    H = top + len(streams) * (tall + strip + gap) - gap + bottom
    parts = []
    for tick in np.arange(lo, hi + 1e-9, 0.5 if hi - lo <= 4 else 1.0):
        cls = "ref" if abs(tick) < 1e-9 and lo < 0 else "grid"
        parts.append(
            f'<line class="{cls}" x1="{x(tick):.1f}" x2="{x(tick):.1f}" y1="{top}" y2="{H - bottom}"/>'
            f'<text class="tick" x="{x(tick):.1f}" y="{H - bottom + 16}" text-anchor="middle">'
            f"{beta_text(tick, 'g')}</text>"
        )
    parts.append(
        f'<text class="axis" x="{(left + W - right) / 2:.0f}" y="{H - 4}" text-anchor="middle">'
        "The model's β estimate</text>"
    )
    seen = set()
    for row, (label, noun, items) in enumerate(streams):
        base = top + row * (tall + strip + gap) + tall
        bins = {}
        for _, v in items:
            bins.setdefault(round(clamp(v.beta) / BETA_STEP), Counter())[v.kind] += 1
        most = max(sum(c.values()) for c in bins.values())
        median = float(np.median([v.beta for _, v in items]))
        parts.append(
            f'<line class="grid" x1="{left}" x2="{W - right}" y1="{base}" y2="{base}"/>'
            f'<text class="stream" x="{left - 12}" y="{base - 6}" text-anchor="end">{esc(label)}</text>'
            f'<text class="tick" x="{left - 12}" y="{base + 10}" text-anchor="end">'
            f"{plural(len(items), noun)} · median {beta_text(median)}</text>"
        )
        named = False
        for at, counts in sorted(bins.items()):
            b, y = at * BETA_STEP, base
            split = [
                (cls, name, sum(counts[kind] for kind in kinds))
                for cls, name, kinds in BETA_BARS
            ]
            tip = f"β {beta_text(b)}: " + ", ".join(
                f"{k:,} {name}" for _, name, k in split if k
            )
            for cls, _, k in split:
                if not k:
                    continue
                seen.add(cls)
                height = max(k / most * tall, 1)
                y -= height
                parts.append(
                    f'<rect class="{cls}" x="{x(b) - width / 2:.1f}" y="{y:.1f}" '
                    f'width="{width:.1f}" height="{height:.1f}"><title>{tip}</title></rect>'
                )
            # The tallest bar's count gives the row its scale.
            if (n := sum(counts.values())) == most and not named:
                named = True
                parts.append(
                    f'<text class="tick" x="{x(b):.1f}" y="{y - 4:.1f}" text-anchor="middle">{n:,}</text>'
                )
        p25, p75 = (
            clamp(float(q)) for q in np.percentile([v.beta for _, v in items], [25, 75])
        )
        parts.append(
            f'<rect class="iqr" x="{x(p25):.1f}" y="{base + 5.5}" width="{x(p75) - x(p25):.1f}" '
            f'height="7" rx="3"/><line class="med" x1="{x(clamp(median)):.1f}" '
            f'x2="{x(clamp(median)):.1f}" y1="{base + 2.5}" y2="{base + 15.5}"/>'
        )
    keys = [
        f'<span><i class="sw {cls}"></i>{name}</span>'
        for cls, name, _ in BETA_BARS
        if cls in seen
    ]
    keys.append('<span><i class="sw iqr"></i>middle 50%</span>')
    keys.append('<span><i class="bar"></i>median</span>')
    return (
        f'<div class="chart-box"><svg class="chart" viewBox="0 0 {W} {H}" role="img" '
        "aria-label=\"The model's β estimates at turn ends, in idle sessions and in mid-turn "
        f'samples, split by verdict">{"".join(parts)}</svg></div>'
        f'<p class="legend">{"".join(keys)}</p>'
    )


BOUNDARY = 3


def turn_ends_to_check(turn_ends, h=CLAUDE):
    """Up to BOUNDARY turn-end compactions and BOUNDARY decisions to keep closest to their β
    threshold: every verdict that went against the threshold its check stated first, then each
    session's nearest before any session's second, so one long session doesn't fill the table."""
    priced = [(s, v) for s, v in turn_ends if v.turn_end]

    def nearest(kinds, gap, against):
        """The verdicts of `kinds` by `gap` from their threshold, those `against` it first."""
        ranked = sorted(
            (sv for sv in priced if sv[1].kind in kinds),
            key=lambda sv: (not against(sv[1]), gap(sv[1]), -sv[1].t),
        )
        firsts, rest, seen = [], [], set()
        for i, (s, v) in enumerate(ranked):
            (firsts if against(v) or id(s) not in seen else rest).append(i)
            seen.add(id(s))
        return [ranked[i] for i in sorted((firsts + rest)[:BOUNDARY])]

    # A check says to compact where β is below its threshold, and to keep otherwise.
    compacted = nearest(
        ("compacted", "would compact"),
        lambda v: v.turn_end.threshold - v.beta,
        lambda v: v.beta >= v.turn_end.threshold,
    )
    kept = nearest(
        ("kept",),
        lambda v: v.beta - v.turn_end.threshold,
        lambda v: v.beta < v.turn_end.threshold,
    )
    if not compacted and not kept:
        return ""
    rows = []
    for title, group in (
        (
            f"{mark('compacted')}Said to compact: any with β at or above the threshold, then "
            "those nearest it",
            compacted,
        ),
        (
            f"{mark('kept')}Said to keep: any with β below the threshold, then those nearest it",
            kept,
        ),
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
        table(
            ["β", "Threshold", "Context", "Session", "Reason"],
            rows,
            numeric=(0, 1, 2),
            cls="boundary",
        )
        + f'<p class="small">{h.boundary_hint}</p>'
    )


def review_section(verdicts, h=CLAUDE):
    """The turn-end verdicts nearest to going the other way, with the model's reasons
    (`turn_ends_to_check`), as a section of their own, which a thin window's page keeps; "" where
    no turn-end verdict gave β."""
    if not (rows := turn_ends_to_check(verdicts, h)):
        return ""
    return section(
        "review",
        "Closest calls",
        "At each check the model estimated β, how much the work ahead gains from context, and the "
        "check asked it to compact where β fell below the threshold the check stated. These are "
        "the turn ends whose verdicts came nearest to going the other way, with the model's "
        "reasons.",
        rows,
    )


def work_mix(S, verdicts, h=CLAUDE):
    """The model's β estimates across turn ends, idle sessions and mid-turn samples: a chart of
    every stream with data and the turn-end summary; "" where no answer or sample gave β. Idle checks and mid-turn samples stay out of
    the turn-end summary so turn ends are not double-counted. Verdicts the conversation moved on
    from stay out too, as they do from the bias section's recount: a session whose turns end
    faster than a check answers, such as one answering a stream of notifications, yields a dropped
    verdict at every turn end and would otherwise outweigh the rest of the window's work."""
    answered = [
        (s, v) for s, v in verdicts if v.beta is not None and v.kind != "dropped"
    ]
    turn_ends = [(s, v) for s, v in answered if v.idle is None]
    idle = [(s, v) for s, v in answered if v.idle is not None]
    dropped = sum(
        v.beta is not None and v.kind == "dropped" and v.idle is None
        for _, v in verdicts
    )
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
        dropped_note = (
            f", leaving out {dropped:,} where the conversation moved on before the verdict came"
            if dropped
            else ""
        )
        extra = [
            name
            for name, items in (("idle sessions", idle), ("mid-turn samples", mid_turn))
            if items
        ]
        also = (
            f" The chart also shows the model's β in {' and '.join(extra)}, which the averages below "
            "leave out so that no turn end counts twice."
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
        f"{lead_text}, the model estimated β, the value of context for the work ahead: how much more "
        "a request gets done with more context, where doubling the context makes a request 2<sup>β</sup> times as "
        f"effective.{also}"
    )
    body = [beta_chart(streams)]
    if turn_ends:
        betas = np.array([v.beta for _, v in turn_ends])
        sized = [v.tokens for _, v in turn_ends if v.tokens is not None]
        range_note = ""
        if sized:
            lo, hi = tokens(min(sized)), tokens(max(sized))
            range_note = (
                "sparkjoy checks at a turn end only where compacting can be worthwhile, so these "
                f"estimates come from contexts of {lo if lo == hi else f'{lo} to {hi}'} and miss "
                "the work at smaller ones. "
            )
        summary = (
            f"At these turn ends, β averaged {beta_text(betas.mean())}, with a median of "
            f"{beta_text(float(np.median(betas)))}, and {(betas > 1).mean():.0%} were above 1. "
        )
        body.append(
            f'<p class="small">{summary}{range_note}Each β is the model\'s estimate rather '
            "than a measurement.</p>"
        )
    medians = ", ".join(
        f"{beta_text(float(np.median([v.beta for _, v in items])))} {where}"
        for where, items in (
            ("at turn ends", turn_ends),
            ("in idle sessions", idle),
            ("mid-turn", mid_turn),
        )
        if items
    )
    return fold(
        "mix-of-work",
        "Value of context (β)",
        f"the model's median estimate: {medians}",
        note,
        *body,
    )


NAV_SECTIONS = (
    ("cost", "Efficiency"),
    ("simulation", "Simulated"),
    ("problems", "Fell short"),
    ("review", "Closest calls"),
    ("sessions", "Sessions"),
    ("daily", "By day"),
    ("compactions", "Compactions"),
    ("mix-of-work", "β"),
    ("compact-bias", "Bias"),
    ("figures", "Figures"),
    ("method", "Method"),
)


def render_markdown(md_text, bundle):
    """Render an edited Markdown template against precomputed HTML components in `bundle`."""
    # Imported lazily so model/bug.py and model/docs.py can import helpers without markdown-it-py.
    from markdown_it import MarkdownIt

    md = MarkdownIt("js-default")
    md.disable("image")
    md.validateLink = lambda url: url.startswith(("https://", "http://", "#"))
    body = re.sub(r"<!--.*?-->", "", md_text, flags=re.DOTALL)
    sections = bundle.get("sections") or {}
    blocks, placed, prose, in_fence = [], set(), [], False

    def flush_prose():
        if not prose:
            return
        chunk = "\n".join(prose).strip()
        prose.clear()
        if not chunk:
            return
        rendered_chunk = md.render(chunk)
        # Header holds the page's only <h1> (the logo), so bump any # heading to <h2>.
        rendered_chunk = re.sub(r"<(/?)h1>", r"<\1h2>", rendered_chunk)
        if not blocks and rendered_chunk.startswith("<p>"):
            rendered_chunk = '<p class="lead">' + rendered_chunk[3:]
        blocks.append(rendered_chunk)

    for raw in body.splitlines():
        stripped = raw.strip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
        if not in_fence and (
            m := re.fullmatch(r"\{\{\s*([a-z0-9_]+)\s*\}\}", stripped)
        ):
            flush_prose()
            key = m[1]
            if key not in sections:
                avail = ", ".join(sections) or "none"
                raise ValueError(
                    f"Unknown section placeholder '{{{{{key}}}}}'; available: {avail}"
                )
            if key in placed:
                raise ValueError(f"Duplicate section placeholder '{{{{{key}}}}}'")
            blocks.append(sections[key])
            placed.add(key)
        else:
            prose.append(raw)
    flush_prose()

    rendered = "".join(blocks)
    window = bundle["window"]
    nav = "".join(
        f'<a href="#{key}">{label}</a>'
        for key, label in NAV_SECTIONS
        if f'id="{key}"' in rendered
    )
    parts = [
        f'<header><h1>{logo()}</h1><span class="window">{esc(window)}</span><nav>{nav}</nav></header>',
        rendered,
    ]
    notes = bundle.get("notes") or []
    if notes:
        parts.append(
            "<footer><b>Notes</b><ul>"
            + "".join(f"<li>{n}</li>" for n in notes)
            + "</ul></footer>"
        )
    data = bundle.get("data") if "sessions" in placed else None
    script = ""
    if data:
        payload = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
        script = f'<script type="application/json" id="data">{payload}</script><script>{SCRIPT}</script>'
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>sparkjoy report</title>{icon()}<style>{CSS}</style></head><body><main>"
        f"{''.join(parts)}</main>{script}</body></html>"
    )


def _arm_summary(comparison):
    subs = comparison.subagents
    return {
        "priced_sessions": len(comparison.priced),
        "subagents_usd": round(sum(subs), 2) if subs else None,
        **_arms_facts(comparison.arms, comparison.efficiency),
    }


def _arms_facts(arms, efficiency_):
    out = {}
    for key, arm in arms.items():
        work, eff = efficiency_[key]
        out[key] = {
            "usd": round(arm.usd, 2),
            "work_pct": round(work, 1),
            "efficiency_pct": round(eff, 1),
            "mid_turn": arm.mid_turn,
            "compactions": arm.compactions,
            "requests": arm.requests,
        }
    return out


def draft_markdown(headline, default_order):
    """Build the editable Markdown template with the default lead and section placeholders."""
    placeholders = "\n".join(f"{{{{{key}}}}}" for key in default_order)
    return "\n\n".join(p for p in (headline, placeholders) if p) + "\n"


def _round_param(v):
    if v is None or not np.isfinite(v):
        return None
    return float(f"{v:.4g}")


def build_summary(
    S,
    rows,
    since,
    until,
    cov,
    thin,
    verdicts,
    missed,
    unasked,
    worse,
    comparison,
    sim,
    p,
    c,
    fitted,
    saved,
    kept,
    figures_path,
    h,
    window,
    default_c,
    sections_map,
):
    """Compact JSON facts --draft prints for the agent editing the page's Markdown."""
    counts = Counter(v.kind for _, v in verdicts)
    measured = sum(v.measured for _, v in verdicts)
    turn_betas = [
        v.beta
        for _, v in verdicts
        if v.beta is not None and v.idle is None and v.kind != "dropped"
    ]
    idle_betas = [
        v.beta
        for _, v in verdicts
        if v.beta is not None and v.idle is not None and v.kind != "dropped"
    ]
    sample_betas = [v.beta for s in S for v in s.samples if v.beta is not None]
    mix_info = None
    if turn_betas or idle_betas or sample_betas:
        mix_info = {
            "turn_end_estimates": len(turn_betas),
            "turn_end_mean_beta": round(float(np.mean(turn_betas)), 2)
            if turn_betas
            else None,
            "turn_end_median_beta": round(float(np.median(turn_betas)), 2)
            if turn_betas
            else None,
            "turn_end_above_1_share": round(
                sum(b > 1 for b in turn_betas) / len(turn_betas), 3
            )
            if turn_betas
            else None,
            "idle_estimates": len(idle_betas),
            "mid_turn_samples": len(sample_betas),
        }
    fig_info = {
        "saved": bool(saved),
        "saved_path": str(figures_path) if saved and figures_path else None,
        "kept_reason": None if saved else kept,
        "prior_weight": SHRINK_PRIOR,
    }
    if fitted:
        dp, dc = fit.defaults(h.name, c)
        defaults = figures(dp, dc)
        taken = set(fitted["taken"])
        fig_info.update(
            {
                "model": model_name(fitted["model"]),
                "ttl_seconds": fitted["ttl"],
                "starts": {
                    "turn": fitted["starts"][0],
                    "idle": fitted["starts"][1],
                    "default_turn": fit.default_start(h.name, window, default_c),
                    "default_idle": fit.default_idle_start(h.name, window, default_c),
                },
                "parameters": [
                    {
                        "name": name,
                        "label": label,
                        "default": _round_param(defaults[name]),
                        "measured": _round_param(getattr(p, field)),
                        "n": getattr(p, sample[0]),
                        "unit": sample[1],
                        "fitted": _round_param(fitted["figures"][name]),
                        "weight_yours": round(
                            getattr(p, sample[0])
                            / (getattr(p, sample[0]) + SHRINK_PRIOR),
                            3,
                        )
                        if name in taken
                        else 0.0,
                    }
                    for name, field, label, _, sample in FIGURES
                    if field is not None
                ],
            }
        )
    top = []
    # As the session list does: replayed where the page compares costs, and otherwise as logged.
    compare = bool(comparison and not thin)
    cost = (lambda r: r.ran.usd) if compare else (lambda r: r.logged)
    for r in sorted(rows, key=lambda r: -(cost(r) or 0))[:5]:
        s = r.s
        top.append(
            {
                "id": f"s-{s.session_id}",
                "title": s.title,
                "mode": s.mode or "unlogged",
                "requests": len(s.size),
                "compactions": len(s.compactions),
                "sparkjoy_compactions": sum(
                    by == "sparkjoy" for _, by, _ in s.compactions
                ),
                "checks": len(s.verdicts),
                "ran_usd": round(cost(r), 2) if cost(r) is not None else None,
                "default_usd": round(r.default.usd, 2)
                if compare and r.default is not None and r.default.usd is not None
                else None,
                "full_usd": round(r.full.usd, 2)
                if compare and r.full.usd is not None
                else None,
            }
        )
    reasons = thin if comparison else (thin or ["no priced replay available"])
    return fit.jsonable(
        {
            "window": {
                "harness": h.name,
                "since": since.isoformat(),
                "until": until.isoformat(),
                "label": days(since, until),
                "requests": sum(len(s.size) for s in S),
            },
            "coverage": cov,
            "thin_data": bool(thin) or comparison is None,
            "thin_reasons": reasons,
            "arms": _arm_summary(comparison) if comparison else None,
            # How sparkjoy might have done in the sessions it didn't run in (`simulation`), "ran"
            # simulated.
            "simulation": {
                "sessions": len(sim.rows),
                "draws": sim.draws,
                **_arms_facts(sim.arms, sim.efficiency),
            }
            if sim
            else None,
            "checks": {
                "total": len(verdicts),
                "compact": sum(counts[k] for k in ("compacted", "would compact")),
                "would_compact": counts["would compact"],
                "keep": counts["kept"],
                "cost_usd": round(comparison.check_usd, 2) if comparison else None,
                "mid_turn_samples": sum(len(s.samples) for s in S),
            },
            "shortfalls": {
                "cache_misses": {
                    "count": len(missed),
                    "measured": measured,
                    "shared": sum(1 for m in missed if m.others),
                    "usd": round(sum(m.usd for m in missed if m.usd is not None), 2),
                },
                "failed_checks": sum(
                    counts[k] for k in ("failed", "unreadable", "no verdict")
                ),
                "late_verdicts": counts["dropped"],
                "unasked_idle_returns": {
                    "count": len(unasked),
                    "usd": round(sum(round(r.usd, 2) for r in unasked), 2),
                },
                "cost_more_sessions": {
                    "count": len(worse),
                    "usd": round(
                        sum(round(r.ran.usd, 2) - round(r.full.usd, 2) for r in worse),
                        2,
                    ),
                },
            },
            "mix_of_work": mix_info,
            "figures": fig_info,
            "top_sessions": top,
            "sections_available": list(sections_map),
        }
    )


def write_html(html_text):
    """Write a private HTML report file (`0600`) in the temp directory and return its path."""
    fd, path = tempfile.mkstemp(prefix="sparkjoy-report-", suffix=".html")
    with open(fd, "w", encoding="utf-8") as out:
        out.write(html_text)
    return path


def main():
    # Before Python 3.15, a pipe on Windows takes the system's code page, which has no β.
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument(
        "--harness",
        choices=tuple(harnesses.HARNESSES),
        default="claude",
        help="harness whose sessions to report on (default: %(default)s)",
    )
    ap.add_argument(
        "--since",
        help="ISO time; a bound with no offset is local (default: 14 days ago)",
    )
    ap.add_argument("--until", help="ISO time (default: now)")
    ap.add_argument(
        "--projects",
        type=Path,
        default=None,
        help="where the harness stores sessions (defaults to the harness's own)",
    )
    ap.add_argument(
        "--data",
        type=Path,
        action="append",
        help="sparkjoy's data folder, which holds its log and figures.json, the figures its checks "
        "use (defaults to the harness's own)",
    )
    ap.add_argument(
        "--no-open", action="store_true", help="write the page without opening it"
    )
    ap.add_argument(
        "--figures",
        action="store_true",
        help="also save the figures sparkjoy's checks use, fitted to these sessions, to "
        "figures.json in sparkjoy's data folder",
    )
    mode_group = ap.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--draft",
        action="store_true",
        help="print the window's facts as JSON and the page as Markdown, and write the page's "
        "sections to bundle.json in a new private temp directory, without rendering HTML",
    )
    mode_group.add_argument(
        "--render",
        type=Path,
        metavar="DIR",
        help="render the page's Markdown, read from stdin, against bundle.json in DIR to a "
        "self-contained HTML file",
    )
    a = ap.parse_args()

    if a.render is not None:
        if a.figures or a.since or a.until or a.projects is not None or a.data:
            ap.error(
                "--render cannot be combined with --figures, --since, --until, --projects, or "
                "--data"
            )
        bundle_path = a.render / "bundle.json"
        if not bundle_path.is_file():
            ap.error(f"--render expects bundle.json in {a.render}")
        md_text = sys.stdin.read()
        if not md_text.strip():
            ap.error("--render reads the page's Markdown from stdin, and got none")
        try:
            html_text = render_markdown(
                md_text, json.loads(bundle_path.read_text(encoding="utf-8"))
            )
        except (ValueError, json.JSONDecodeError) as e:
            ap.error(str(e))
        path = write_html(html_text)
        print(path)
        if not a.no_open:
            webbrowser.open(Path(path).as_uri())
        return

    h = harnesses.HARNESSES[a.harness]
    source_dir = a.projects if a.projects is not None else h.default_projects()
    if source_dir is None:
        ap.error(
            f"--harness {h.name} requires --projects (run through sparkjoy/report generateReport)"
        )
    # The report's skill pre-approves a command that names sparkjoy's data folder first, so a
    # second one, which would otherwise take its place, is refused.
    if a.data and len(a.data) > 1:
        ap.error("--data names one folder")
    data_dir = a.data[0] if a.data else h.default_data()
    if a.figures and data_dir is None:
        ap.error(f"--harness {h.name} saves figures only to the folder --data names")
    figures_path = data_dir / "figures.json" if a.figures else None

    since, until = fit.parse_window(a)
    found = harnesses.load(h.name, source_dir, data_dir, since, until)
    S, p, c, model, ttl = prepare(found, h)
    # sparkjoy acts only on a 1M window in Claude Code, so it states its thresholds there, whatever
    # window a session's log records.
    window = fit.WINDOW if h.name == "claude" else usual_window(S)
    cov = coverage(S, found)
    verdicts = sorted(((s, v) for s in S for v in s.verdicts), key=lambda sv: -sv[1].t)
    fitted = saved = None
    # Why the question keeps the figures it has.
    kept = (
        "the window holds no compactions to fit them to"
        if figures_path
        else "the report ran without --figures"
    )
    if p is not None:
        if np.isfinite([p.K, p.P, p.N, p.g, p.out, p.h]).all():
            fitted = thresholds(S, p, model, ttl, c=c, h=h, window=window)
        if figures_path:
            used_fig, taken_fig = (
                (fitted["figures"], fitted["taken"])
                if fitted
                else shrink_figures(p, c, h, window)
            )
            values = {k: used_fig[k] for k in taken_fig}
            if h.name != "claude":
                values = {k: v for k, v in values.items() if k not in PRICE_KEYS}
            try:
                figures_path.parent.mkdir(parents=True, exist_ok=True)
                figures_path.write_text(json.dumps(values), encoding="utf-8")
                saved = values
            except (
                OSError
            ) as e:  # such as a sandbox that keeps writes to the working directory
                kept = f"saving them failed: {e}"
    if h.name == "claude":
        used = fit.each(fit.subagents, [s.path for s in S], since, until) if S else []
        sub_usd = [
            None
            if None in (prices_ := [fit.dollars(m, u) for m, u in sub.items()])
            else sum(prices_)
            for sub in used
        ]
    else:
        sub_usd = [s.subagent_usd for s in S]
    # Where sparkjoy asks idle sessions from by default: where it asked during the window is
    # unknown where it asked nothing.
    default_c = (
        None
        if h.name == "claude"
        else c
        if c is not None
        else usual_prices(S, usual_model(S), fit.usual(s.ttl for s in S))
        if S
        else None
    )
    default_p = fit.defaults(h.name, default_c)[0]
    # The replay takes sparkjoy's defaults for the figures of a compaction (K, P, E and N) where
    # the window measured none, as with no compaction, or none it can use, as with too few
    # requests after one, so each session still has a cost (as `thresholds` does).
    replay_p = (
        default_p
        if p is None
        else p
        if can_replay(p, window)
        else replace(p, K=default_p.K, P=default_p.P, E=0.0, N=default_p.N)
    )
    replays, rows = replayed(S, replay_p, subagents=sub_usd, h=h, window=window)
    cost_rows = compared(rows)
    compacted = [r.s for r in cost_rows if (r.s.made == "sparkjoy").any()]
    log = data_dir and data_dir / fit.LOG
    records = fit.every_logged(log)
    betas = by_model(S, records, beta_lines, fit.default_lines())
    comparison = (
        Comparison(cost_rows, betas, h=h)
        if replays and any(fit.session_prices(s) is not None for s in compacted)
        else None
    )
    # The figures sparkjoy asks with, as `thresholds` takes them, which say where it compacts.
    asked_with = (
        fitted["figures"]
        if fitted
        else shrink_figures(p, c, h, window)[0]
        if p is not None
        else figures(*fit.defaults(h.name, default_c))
    )
    sim = (
        simulation(
            rows,
            replay_p,
            fit.compacts_from(*fit.priced(asked_with), window),
            betas,
            by_model(S, records, check_pool, fit.default_pool()),
            h,
        )
        if replays
        else None
    )
    unpriced = Counter(
        model_name(s.model) for s in compacted if fit.session_prices(s) is None
    )
    floor = fit.default_idle_start(h.name, window, default_c)
    returned = returns(S, floor, replay_p if replays else default_p, h)
    missed = misses(found, verdicts)
    unasked = [
        r
        for r in returned
        if r.then == "not asked" and r.rewrote and r.usd is not None and r.usd > 0
    ]
    worse = [
        r
        for r in cost_rows
        if (r.s.verdicts or r.s.samples or r.s.turn_end_samples)
        and r.ran.usd is not None
        and r.ran.usd > r.full.usd
    ]
    thin = thin_reasons(cov)
    headline = lead(
        found,
        [r.s for r in cost_rows] if comparison and not thin else S,
        verdicts,
        comparison,
        unpriced,
        source_dir,
        h,
        window,
        default_c,
        cov=cov,
        thin=bool(thin),
    )
    if sim and not (comparison and not thin):
        headline += " " + simulated_lead(sim, h)

    sections_map, data = {}, {}
    on_only = cov["lifecycle_logged"]
    if comparison:
        sections_map["glance"] = glance(
            comparison,
            [m for m in missed if m.s.mode == "on"] if on_only else missed,
            [(s, v) for s, v in verdicts if s.mode == "on"] if on_only else verdicts,
            h,
        )
        sections_map["cost"] = cost_section(
            comparison,
            Counter(model_name(r.s.model) for r in cost_rows if r.ran.usd is None),
            h,
            excluded_sessions=len(rows) - len(cost_rows),
            simulated=len(sim.rows) if sim else 0,
        )
        sections_map["work_against_cost"] = work_against_cost(
            comparison.arms, comparison.efficiency, h
        )
    if sim:
        sections_map["simulation"] = simulation_section(sim, h)
    if probs := problems_section(
        S,
        verdicts,
        missed,
        unasked,
        floor,
        h,
        worse if comparison and not thin else (),
    ):
        sections_map["problems"] = probs
    if review := review_section(verdicts, h):
        sections_map["review"] = review
    if rows:
        # The list compares costs only where the page does.
        compare = bool(comparison and not thin)
        listing, data = sessions_list(
            rows,
            replays,
            h,
            show_mode=cov["lifecycle_logged"] and cov["on"] < cov["total"],
            foot_rows=cost_rows if compare and len(cost_rows) < len(rows) else None,
            compare=compare,
        )
        costs = (
            "Costs replay its requests at its model's list prices as they ran"
            + (
                f", at Claude Code's 400k default, its default auto-compact window, which "
                f"compacts after any request from {tokens(fit.DEFAULT)}, and at the full 1M "
                f"window, which compacts at about {tokens(fit.AUTO)}."
                if h.has_default
                else ", and without sparkjoy's compactions."
            )
            if compare
            else "Costs are what its requests cost as its log records them, with sparkjoy's "
            "checks in it as the report estimates them, and leave out writing a compaction's "
            "summary."
        )
        sections_map["sessions"] = section(
            "sessions",
            "Sessions",
            "Open a session to see its context at each request, with each of sparkjoy's checks "
            f"and {h.label}'s compactions. {costs}",
            listing,
        )
    # What the page rests on, each closed until the reader opens it.
    if comparison and (by_day := daily_section(comparison, since, until, h)):
        sections_map["daily"] = by_day
    if verdicts or any(s.compactions for s in S):
        comp_sessions, comp_verdicts = (
            (
                [r.s for r in cost_rows],
                [(s, v) for s, v in verdicts if s.mode == "on"],
            )
            if comparison
            and not thin
            and len(cost_rows) < len(rows)
            and cov["classify"] == 0
            else (S, verdicts)
        )
        # A thin window's page has no fitted figures to point to, so where sparkjoy checks is its
        # default alone.
        sections_map["compactions"] = compactions_section(
            comp_sessions, comp_verdicts, None if thin else fitted, h, window, default_c
        )
    if mix := work_mix(S, verdicts, h):
        sections_map["mix_of_work"] = mix
    if biases := recount(verdicts):
        sections_map["bias"] = bias_section(biases, h)
    # A window with nothing to fit them to has no figures section: what the report kept or saved
    # is in its summary.
    if fitted:
        sections_map["figures"] = figures_section(S, p, c, fitted, saved, kept, h)
    if comparison:
        sections_map["method"] = method_section(comparison, h)

    notes = []
    if (small := len(found) - len(S)) and S:
        notes.append(
            f"This page leaves out {plural(small, 'more session')}, which compacted before "
            f"{tokens(SMALL)}, at the end of a 200k context window or of a smaller auto-compact "
            "window: sparkjoy acts only in sessions with a 1M window."
        )
    if any(v.plugin == "compact-when-done" for _, v in verdicts):
        old = sum(v.plugin == "compact-when-done" for _, v in verdicts)
        notes.append(
            f"{old:,} of these verdicts came from the plugin under its old name, compact-when-done, "
            "which logged only verdicts to compact."
        )
    if verdicts and any(not v.measured for _, v in verdicts):
        notes.append(
            "sparkjoy's log records whether a check read the prompt cache since November 28, "
            "2026, so the miss rate counts only the checks since then."
        )

    default_order = [k for k in sections_map if not (thin and k in THIN_LEAVES_OUT)]
    zone = datetime.now().astimezone().strftime("%Z")
    # With no session on the page, as where the opening counts sessions it leaves out, the header
    # gives only the window.
    win_text = (
        f"{days(since, until)} · {plural(len(S), 'session')} · "
        f"{sum(len(s.size) for s in S):,} requests · times in {zone}"
        if S
        else days(since, until)
    )
    md_text = draft_markdown(headline, default_order)
    bundle = {
        "window": win_text,
        "sections": sections_map,
        "data": data,
        "notes": notes,
    }

    # The summary: the headline, then a line each for the compactions, the checks and the
    # figures, as the page puts them.
    summary_lines = [headline.replace("**", "")]
    if compacted or verdicts:
        counts = Counter(v.kind for _, v in verdicts)
        measured = sum(v.measured for _, v in verdicts)
        logged = [m for m in missed if m.v.measured]
        others = sum(1 for m in logged if m.others)
        summary_lines.append(
            f"{plural(len(verdicts), 'check')}: "
            + ", ".join(
                f"{n:,} {name}"
                for _, kinds, name in ANSWERS
                if (n := sum(counts[x] for x in kinds))
            )
            + f"; {plural(cov['sparkjoy_compactions'], 'compaction')} by sparkjoy"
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
        def_turn = fit.default_start(h.name, window, default_c)
        def_idle = fit.default_idle_start(h.name, window, default_c)
        if h.name == "durable":
            prefix = (
                "Saved figures fitted to these sessions. "
                "Passed to createSparkjoyDurableExtension, they start checks"
            )
        else:
            prefix = "Saved figures fitted to these sessions: sparkjoy now checks"
        summary_lines.append(
            f"{prefix} from {tokens(turn)} at turn ends (default {tokens(def_turn)}) and "
            f"{tokens(idle)} in idle sessions (default {tokens(def_idle)})."
        )
    elif saved:
        # Prices aren't saved off Claude Code, so each model keeps its own rather than a default.
        unmeasured = [
            label[0].lower() + label[1:]
            for name, _, label, _, _ in FIGURES
            if name not in saved and (h.name == "claude" or name not in PRICE_KEYS)
        ]
        summary_lines.append(
            "Saved the figures fitted to these sessions; sparkjoy keeps its defaults for those "
            "they couldn't measure: " + "; ".join(unmeasured) + "."
        )
    elif figures_path:
        summary_lines.append(f"sparkjoy keeps the figures it has: {kept}")

    for line in summary_lines:
        print(line)

    if a.draft:
        draft_dir = Path(tempfile.mkdtemp(prefix="sparkjoy-report-"))
        summary_data = build_summary(
            S,
            rows,
            since,
            until,
            cov,
            thin,
            verdicts,
            missed,
            unasked,
            worse,
            comparison,
            sim,
            p,
            c,
            fitted,
            saved,
            kept,
            figures_path,
            h,
            window,
            default_c,
            sections_map,
        )
        (draft_dir / "bundle.json").write_text(
            json.dumps(bundle, separators=(",", ":"), ensure_ascii=False),
            encoding="utf-8",
        )
        print("\nFacts about this window, as JSON:")
        print(json.dumps(summary_data, indent=2, ensure_ascii=False))
        print("\nThe page as Markdown, which --render reads from stdin:")
        print(md_text.rstrip("\n"))
        print()
        print(draft_dir)
        return

    path = write_html(render_markdown(md_text, bundle))
    print(path)
    if not a.no_open:  # with no desktop to open it on, the path above is the way to it
        webbrowser.open(Path(path).as_uri())


if __name__ == "__main__":
    main()
