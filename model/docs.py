#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy>=2.1", "matplotlib>=3.9", "scipy>=1.14"]
# ///
"""Regenerates the figures and charts the README and docs/cost-model.md quote, from one read of my
sessions over the docs' window, SINCE to UNTIL.

    uv run --script model/docs.py

It reads the main thread of each interactive session in the window (`claude -p` runs are left
out), at low priority, and fits the cost model to them with fit.py, at fit.MODEL's list prices and
the cache lifetime most sessions used. It writes every figure to docs/figures.json, by section:

  window    the window, and the sessions and requests in it
  fit       the model's parameters, with 90% intervals from resampling sessions; at the base case
            fit.BASE for β, the steady state's most efficient threshold and how it moves with each
            parameter and with β; the replay's most efficient turn-end threshold and pairs of
            floors; what sparkjoy saved as the sessions ran, against Claude Code's full window and
            its 400K default; compacting mid-turn against at turn ends; work that differs, by how
            often sparkjoy's judgment is right; work that differs in lost detail; and each model's
            prices
  context   what fills the context after a compaction (context.py)
  charts    the figures the cost model quotes from its charts (charts.py)
  replay    the figures the README quotes from its charts (replay_charts.py)

calibrate.py writes its own section, `calibrate`, which measures u over a longer window. It draws each chart in a
light and a dark theme, and publishes them to sparkjoy-assets with sparkjoy_assets.py, which points the README's
and docs' links at them. Figures keep their units: tokens, dollars under keys ending in `_usd`,
and shares and savings as fractions; a threshold never reached is null.
"""

import argparse
import json
import tempfile
from dataclasses import replace
from functools import partial
from pathlib import Path

import charts
import context
import fit
import numpy as np
import replay_charts
import sparkjoy_assets
from fit import (
    ASKS,
    AUTO,
    BASE,
    CC_IDLE,
    CHART_BETAS,
    DEFAULT,
    FLOOR,
    IDLE,
    IDLE_FLOOR,
    IDLE_FLOORS,
    MIX,
    MIX_DRAWS,
    RIGHT,
    STRETCH,
    THRESHOLDS,
)

SINCE, UNTIL = "2026-11-18T00:00Z", "2026-11-23T00:00Z"
# A prefix of the id of the session the README's session chart shows.
SESSION = "00e0c1c4"


def k(x):
    """A context as the figures name it: "250k", or "never" for no threshold."""
    return "never" if x == np.inf else f"{x / 1e3:.0f}k"


def interval(v, values, **kw):
    return {"value": v, "interval_90": np.percentile(values, [5, 95], **kw)}


def parameters(S, p, c, boot):
    """The parameters, the terms of the cost model they give, and the steady state's closed form."""
    _, c0, F0 = fit.terms(p, c)
    _, chars, summaries = fit.summary_output(S)
    size, grew = (
        np.concatenate([getattr(s, f)[s.kind == fit.NORMAL] for s in S])
        for f in ("size", "grew")
    )
    return {
        "parameters": {
            name: interval(getattr(p, name), [getattr(b, name) for b in boot])
            for name in (
                "K",
                "first_request",
                "P",
                "E",
                "N",
                "rereads",
                "g",
                "out",
                "h",
                "turn",
                "turn_median",
                "turn_growth",
                "idle_turns",
            )
        },
        "compactions": {
            "count": p.compactions,
            # Of them, those that came in the middle of a turn.
            "mid_turn": int(sum(fit.mid_turn(s, s.made != "").sum() for s in S)),
            "median_seconds": p.duration,
            # N is the median summary's characters at fit.SUMMARY_TOKENS output tokens each.
            "summary_chars_median": chars,
            "summaries": summaries,
        },
        "growth_by_context": {
            f"{k(lo)}-{k(lo + 100_000)}": grew[
                (size >= lo) & (size < lo + 100_000)
            ].mean()
            for lo in range(100_000, 800_000, 100_000)
        },
        "terms": {
            "c0": c0,
            "F0": F0,
            "F0_usd": F0 * c.read,
            "rho": fit.redo(p, c),
        },
        "closed_form_threshold": interval(
            fit.closed_form(p, c), [fit.closed_form(b, c) for b in boot]
        ),
        "idle_break_even": fit.idle_break_even(p, c),
    }


def steady_state(p, c, boot, BX):
    """The steady state at the base case: its most efficient threshold, X*, how far it moves with each
    parameter, and the β and u that would put it elsewhere."""
    ib = list(CHART_BETAS).index(BASE)
    X0 = fit.steady(p, c, BASE)

    def J0(x, u=0.0):  # cost per unit of effectiveness against the full window
        return fit.per_unit(p, c, x, BASE, u) / fit.per_unit(p, c, AUTO, BASE, u)

    near = [x for x in range(150_000, AUTO, 1_000) if J0(x) <= J0(X0) + 0.01]
    x0, Xl, Jl = fit.log_steady(p, c, BASE)
    u = fit.u_for(p, c, 700_000, BASE)
    reach = {}
    for level in (300_000, 400_000, 600_000, 700_000, AUTO):
        beta = next(
            (b for b in np.arange(0, 5.001, 0.01) if fit.steady(p, c, b) >= level), None
        )
        if beta is None:
            reach[k(level)] = None
            continue
        X = fit.steady(p, c, beta)
        reach[k(level)] = {
            "beta": beta,
            "threshold": X,
            "effectiveness_after_compaction": fit.eta(p.K, beta),
            "gain_against_claude_code": fit.per_unit(p, c, AUTO, beta)
            / fit.per_unit(p, c, X, beta)
            - 1,
        }
    return {
        # A request's effectiveness against one at the full window.
        "effectiveness": {
            "250k": fit.eta(250_000, BASE),
            "150k": fit.eta(150_000, BASE),
            "K": fit.eta(p.K, BASE),
        },
        "threshold": interval(X0, BX[:, ib]),
        "saved": 1 - J0(X0),
        "within_a_point": [min(near), max(near)],
        "threshold_with_twice_the_summary": fit.steady(replace(p, N=2 * p.N), c, BASE),
        # As for a user with few instructions.
        "threshold_with_K": {
            k(K): fit.steady(replace(p, K=K), c, BASE) for K in (60_000, 70_000)
        },
        "sensitivity": {
            ("beta" if field == "β" else field): {
                "halved": half,
                "doubled": twice,
                "across_interval_90": span,
            }
            for field, (half, twice, span) in fit.sensitivity(p, c, boot, BASE).items()
        },
        # With η = ln(x / x0), x0 set so a request at 150k is as effective against 1M as at the base case.
        "log_effectiveness": {"x0": x0, "threshold": Xl, "saved": 1 - Jl},
        "u_for_700k": None
        if u is None
        else {
            "u": u,
            # What a compaction at 700k then loses.
            "usd": fit.redo(p, c) * u * 700_000 * c.read,
            "gain_against_claude_code": 1 / J0(700_000, u) - 1,
        },
        "beta_for_threshold": reach,
    }


def replayed(p, c, cost, effectiveness, cost_r, work_r, BT):
    """The replay at the base case: the most efficient threshold at turn ends and after any request,
    and what other thresholds give up."""
    ib = list(CHART_BETAS).index(BASE)
    T, saved = fit.best(cost, effectiveness)
    Tr, _ = fit.best(cost_r, work_r)
    at = {x: list(THRESHOLDS).index(x) for x in THRESHOLDS}
    J = cost.sum(0)[:, None] / effectiveness.sum(0)
    Jb = J[:, ib] / J[-1, ib]  # at the base case, against the full window
    X0 = fit.steady(p, c, BASE)
    near = THRESHOLDS[Jb[:-1] <= Jb[:-1].min() + 0.01]
    return {
        "threshold_after_any_request": Tr[0],
        # Its interval resamples sessions with K, P and N held at their fitted values.
        "threshold": interval(T[ib], BT[:, ib], method="nearest"),
        "saved": 1 - saved[ib],
        "saved_from": {k(x): 1 - Jb[at[x]] for x in (250_000, 400_000)},
        "within_a_point": [near.min(), near.max()],
        # How much more than the best compacting at each threshold costs.
        "extra_cost": {
            k(x): {
                "steady": fit.per_unit(p, c, x, BASE) / fit.per_unit(p, c, X0, BASE)
                - 1,
                "replay": Jb[at[x]] / Jb.min() - 1,
            }
            for x in (400_000, 600_000)
        },
        "threshold_by_beta": {f"{b:g}": t for b, t in zip(CHART_BETAS, T, strict=True)},
        # The saving each turn-end threshold gives up against the most efficient one, by β.
        "saving_given_up_by_beta": {
            k(x): {
                f"{b:g}": v
                for b, v in zip(CHART_BETAS, J[at[x]] / J[-1] - saved, strict=True)
            }
            for x in (250_000, 400_000)
        },
    }


def pairs_of_floors(S, p, c, ttl, cost, effectiveness):
    """Turn-end and idle floors chosen together at the base case, the turn-end floors running to
    compacting only idle sessions, against the full window; and the pair `floors` fits by cost
    alone, as the report does."""
    ib = list(CHART_BETAS).index(BASE)
    turns, idles = (*range(100_000, 600_001, 50_000), np.inf), (None, *IDLE_FLOORS)
    never = cost[:, -1].sum()
    Jn = never / effectiveness[:, -1, ib].sum()
    saved = {
        key: 1 - v[0] / v[1][0] / Jn
        for key, v in fit.pairs(S, p, c, ttl, turns, idles).items()
    }
    # Claude Code's own idle compaction, which asks nothing, in a session someone has open.
    cc_cost, cc_work = fit.arm(S, p, c, ttl, np.inf, (BASE,), idle=CC_IDLE)
    claude_open = 1 - cc_cost.sum() / cc_work.sum() / Jn
    top = max(saved, key=saved.get)
    near = [key for key in saved if (saved[top] - saved[key]) * 100 <= 1]
    cheapest = tuple(fit.floors(S, p, c, ttl)[0])
    saved |= {
        key: 1 - v[0] / v[1][0] / Jn
        for key, v in fit.pairs(S, p, c, ttl, *([x] for x in cheapest)).items()
    }

    def pair(t, i):
        """The pair's saving, and in a session someone has open, where Claude Code compacts idle
        sessions itself, the saving that is left where the idle floor is below Claude Code's."""
        return {
            "turn_floor": t,
            "idle_floor": i,
            "saved": saved[t, i],
            "saved_open": None
            if i is None or i > CC_IDLE
            else 1 - (1 - saved[t, i]) / (1 - claude_open),
        }

    policies = {}
    for t, i in (
        (FLOOR, None),
        (FLOOR, IDLE_FLOOR),
        (400_000, None),
        (400_000, 200_000),
        (200_000, None),
    ):
        policies[f"{k(t)}_and_{k(i) if i else 'none'}"] = pair(t, i)
    return {
        "claude_code_usd": never * c.read,
        "policies": policies,
        "best_pair": pair(*top),
        "saving_sparkjoy_gives_up": saved[top] - saved[FLOOR, IDLE_FLOOR],
        "within_a_point": {
            "turn_floors": [min(t for t, _ in near), max(t for t, _ in near)],
            "idle_floors": [
                min(i or np.inf for _, i in near),
                max(i or np.inf for _, i in near),
            ],
        },
        "cost_alone_pair": pair(*cheapest),
        # Saved by pair: rows the turn-end floor, columns the idle floor, "none" for none.
        "saved_by_pair": {
            k(t): {(k(i) if i else "none"): saved[t, i] for i in idles} for t in turns
        },
        "claude_code_idle_compaction_saved": claude_open,
    }


# The README's arms: Claude Code at its full window and at its 400K default, each without sparkjoy,
# and sparkjoy as the sessions ran.
WINDOWS = ("full_window", "default", "sparkjoy")


def windows(S, p, draws):
    """The README's Work per dollar: what the sessions cost at Claude Code's full window, at its 400K
    default, and with sparkjoy's compactions as they ran, its questions included. Each window's replay
    takes each session as it ran, and then as if every session were in the background or open, which
    changes only whether Claude Code compacts its idle context. Against each window: sparkjoy's
    saving, with its 90% interval over the sessions resampled, and how much each of the quarter of
    sessions that cost most with sparkjoy saved; how much more work per dollar sparkjoy gets at β = 0
    and the base case; and the share Δu of its context a mid-turn compaction must lose beyond one at a
    turn end, at a cost of ρ Δu x (fit.redo), for sparkjoy to get as much work per dollar. With them,
    each arm's compactions, those of them in the middle of a turn, and its share of requests from
    400k. Returns those figures and, for the README's charts, each arm's fit.Run in each session as it
    ran."""
    betas = (0.0, BASE)
    rho = fit.redo(p, fit.prices(fit.MODEL, fit.usual(s.ttl for s in S)))
    out, charted = {}, None
    for opened, name in ((None, "as_ran"), (False, "background"), (True, "open")):
        # Per arm and session: dollars, work at each of `betas`, the context its mid-turn compactions
        # compacted in dollars at a cached read a token, and how many they were.
        rows = {arm: [] for arm in WINDOWS}
        runs = {arm: [] for arm in WINDOWS}
        made = dict.fromkeys(WINDOWS, 0)  # each arm's compactions
        questions = []
        for s in S:
            read = fit.prices(fit.MODEL, s.ttl).read
            checks, ran, (full, default) = fit.as_run(s, p, opened, fit.MODEL)
            questions.append(checks)
            for arm, run in (
                ("full_window", full),
                ("default", default),
                ("sparkjoy", ran),
            ):
                during = fit.mid_turn(s, run.compacted > 0)
                rows[arm].append(
                    [
                        run.usd,
                        *(fit.eta(run.trace, b).sum() for b in betas),
                        run.compacted[during].sum() * read,
                        during.sum(),
                    ]
                )
                runs[arm].append(run)
                # sparkjoy's arm keeps every compaction the log has, its own among them, while its
                # Run.compacted holds only Claude Code's.
                made[arm] += int(
                    (
                        np.isin(s.made, fit.DECIDED)
                        if arm == "sparkjoy"
                        else run.compacted > 0
                    ).sum()
                )
        a = {arm: np.array(v) for arm, v in rows.items()}
        ran = a["sparkjoy"][:, 0]
        entry = {
            "with_usd": ran.sum(),
            "questions_usd": sum(questions),
            "questions_share": sum(questions) / ran.sum(),
            "compactions": made,
            "mid_turn_compactions": {arm: int(a[arm][:, -1].sum()) for arm in WINDOWS},
            "share_from_400k": {
                arm: float(
                    (np.concatenate([r.trace for r in runs[arm]]) >= 400_000).mean()
                )
                for arm in WINDOWS
            },
        }

        # Dollars per unit of work, each mid-turn compaction losing Δu more.
        def J(arm, i, du, a=a):
            v = a[arm].sum(0)
            return (v[0] + rho * du * v[-2]) / v[1 + i]

        # The quarter of sessions that cost most with sparkjoy, one set against both windows.
        costly = ran > np.percentile(ran, 75)
        for base in ("full_window", "default"):
            without = a[base][:, 0]
            each = 1 - ran[costly] / without[costly]
            # The Δu, to a twentieth of a point, from which sparkjoy gets as much work per dollar.
            even = {
                f"beta_{b:g}": next(
                    (
                        du
                        for du in np.arange(0, 1001) / 2000
                        if J("sparkjoy", i, du) <= J(base, i, du)
                    ),
                    None,
                )
                for i, b in enumerate(betas)
            }
            entry[base] = {
                "without_usd": without.sum(),
                "saved": interval(
                    1 - ran.sum() / without.sum(),
                    [1 - ran[d].sum() / without[d].sum() for d in draws],
                ),
                "saved_usd": without.sum() - ran.sum(),
                "costliest_quarter_saved": {
                    "median": np.median(each),
                    "p10": np.percentile(each, 10),
                    "p90": np.percentile(each, 90),
                },
                "more_work_per_dollar": {
                    f"beta_{b:g}": J(base, i, 0) / J("sparkjoy", i, 0) - 1
                    for i, b in enumerate(betas)
                },
                "break_even_u": even,
            }
        out[name] = entry
        if opened is None:
            charted = runs
    return out, charted


PLACES = {
    "after_any_request": lambda t, y: t == y,
    "turn_ends_only": lambda t, y: y == np.inf,
    "turn_ends_with_backstop": lambda t, y: t < y < np.inf,
}


def mid_turn(S, p, c, ttl, cost, effectiveness):
    """Compacting after any request, only at turn ends, or at turn ends with a backstop after any
    request, each at its most efficient thresholds and compacting idle sessions from IDLE_FLOOR, with
    each mid-turn compaction losing a share Δu of its context more than one at a turn end, which
    costs ρ Δu x (fit.redo)."""
    betas = (0.0, BASE)
    mo = fit.moments(S, p, c, ttl, betas)
    rho = fit.redo(p, c)

    def unit(key, i, du):  # cost per unit of work
        cost, _, compacted, effectiveness = mo[key]
        return (cost + rho * du * compacted) / effectiveness[i]

    nothing = [
        cost[:, -1].sum() / effectiveness[:, -1, list(CHART_BETAS).index(b)].sum()
        for b in betas
    ]

    def lowest(kind, i, du):
        return min(
            (key for key in mo if PLACES[kind](*key)), key=lambda key: unit(key, i, du)
        )

    def policy(key, i, du):
        return {
            "turn_threshold": key[0],
            "any_request_threshold": key[1],
            "saved": 1 - unit(key, i, du) / nothing[i],
            "mid_turn_compactions": mo[key][1],
        }

    out = {}
    for i, b in enumerate(betas):
        # The Δu, to half a point, from which each costs as little as compacting after any request.
        even = {
            kind: next(
                (
                    du
                    for du in np.arange(0, 201) / 200
                    if unit(lowest(kind, i, du), i, du)
                    <= unit(lowest("after_any_request", i, du), i, du)
                ),
                None,
            )
            for kind in ("turn_ends_only", "turn_ends_with_backstop")
        }
        out[f"beta_{b:g}"] = {
            "policies": {kind: policy(lowest(kind, i, 0), i, 0) for kind in PLACES},
            "break_even_u": even,
            "backstops_from_floor": {
                k(y): policy((t, y), i, 0)
                for t, y in mo
                if t == FLOOR and FLOOR < y < np.inf
            },
            "after_any_request_by_threshold": {
                k(t): policy((t, y), i, 0)
                for t, y in mo
                if t == y and t % 50_000 == 0 and t >= 200_000
            },
        }
    return out


# How often the judgment names the next turn's kind rightly, from a coin flip to always, for the
# chart of how the replay where work differs moves with it.
ACCURACIES = (0.5, 0.6, 0.7, 0.8, 0.9, 1.0)
# How far β varies across turns, for the chart of how the replay moves with it: each mix keeps MIX's
# shares and its mean β, BASE, with most of the work at BASE − d and the rest so far above BASE that
# the mean holds. MIX is d = 0.25; at 0, every request gains alike.
SPREADS = (0, 0.0625, 0.125, 0.1875, 0.25, 0.3125, 0.375, 0.4375, 0.5)


def spread(d):
    """The mix of SPREADS at d: MIX's shares, the larger at BASE − d and the smaller above BASE by as
    much as keeps the mean at BASE."""
    (most, _), (rest, _) = MIX
    return ((most, BASE - d), (rest, BASE + d * most / rest))


def mixed_work(S, p, c, ttl):
    """Work that differs: MIX's kinds of turns, the judgment naming the kind of the work ahead at
    each request, and the session compacting after any request from that kind's threshold. Each
    policy is set against Claude Code's full window and its 400K default, the latter compacting after
    any request from DEFAULT; in a session someone has open on the one-hour cache, Claude Code also
    compacts each of its own windows' idle contexts from CC_IDLE, a compaction sparkjoy holds off in
    the sessions it asks about (hooks/register.ts). The judgment doesn't know which kind of session
    it is in, so it compacts from the same pair of thresholds in both. Every policy of sparkjoy's
    pays the questions it asks from FLOOR, at turn ends, as sparkjoy asks them. The replay runs at
    each of ACCURACIES, each with its own most efficient pair of thresholds, with the base case's
    judgment in longer stretches, on each mix of SPREADS, and compacting only at turn ends, as
    sparkjoy does, where it finds the Δu, the share of its context a mid-turn compaction loses beyond
    one at a turn end, from which waiting for turn ends gets as much work done per dollar."""
    # The steady state on the same mix, each kind running whole cycles, as under "Work that differs
    # in β", where the full window compacts at AUTO, the last point of `curve`.
    X = fit.curve(p, c, 0)[0]
    Js = np.array([fit.curve(p, c, b)[1] for _, b in MIX])
    Jq = np.array(
        [fit.curve(p, c, b, asks=FLOOR)[1] for _, b in MIX]
    )  # with its questions
    w = np.array([share for share, _ in MIX])
    single = (w[:, None] * Js).sum(0)

    def judged(a):  # J with the judgment right a of the time in each kind
        keep = np.array([1 - a, a]) * w
        return (keep[:, None] * Jq).sum(0).min() + ((w - keep)[:, None] * Jq).sum(
            0
        ).min()

    at_floor = sum(share * fit.per_unit(p, c, FLOOR, b, asks=FLOOR) for share, b in MIX)

    def replay(stretch, right, mix=MIX, anywhere=True, against=None):
        """The replay's entry; with `against`, the pair of thresholds compacting after any request,
        also the Δu from which this pair of thresholds gets as much work per dollar."""
        rng = np.random.default_rng(0)
        draws = [fit.kinds(S, rng, mix, stretch, right) for _ in range(MIX_DRAWS)]
        pair, _ = fit.judging(
            S, p, c, ttl, draws, (400_000, 800_000), mix, every=anywhere
        )
        at_floors = fit.shared(
            fit.mixed(
                S,
                p,
                c,
                ttl,
                draws,
                FLOOR,
                mix,
                every=anywhere,
                idle=IDLE_FLOOR,
                asks=ASKS,
            ),
            mix,
        )
        entry = {"stretch": stretch, "right": right, "pair": list(pair)}
        for where, claude in (("background", None), ("open", CC_IDLE)):
            full, default = (
                fit.mixed(S, p, c, ttl, draws, threshold, mix, every=every, idle=claude)
                for threshold, every in map(fit.claude_code, (AUTO, DEFAULT))
            )

            def judgment(pair, anywhere, du=0.0):
                return fit.shared(
                    fit.mixed(
                        S,
                        p,
                        c,
                        ttl,
                        draws,
                        pair,
                        mix,
                        judged=True,
                        every=anywhere,
                        asks=ASKS,
                        du=du,
                    ),
                    mix,
                )

            arms = {
                "full_window": full,
                "default": default,
                "judgment": fit.mixed(
                    S,
                    p,
                    c,
                    ttl,
                    draws,
                    pair,
                    mix,
                    judged=True,
                    every=anywhere,
                    asks=ASKS,
                ),
            }
            J = {arm: fit.shared(v, mix) for arm, v in arms.items()}
            cost = {arm: v.cost.sum() for arm, v in arms.items()}
            # How much more work per dollar each gets than each of Claude Code's windows.
            entry[where] = {
                "judgment": {
                    "full_window": J["full_window"] / J["judgment"] - 1,
                    "default": J["default"] / J["judgment"] - 1,
                },
                "floors": {
                    "full_window": J["full_window"] / at_floors - 1,
                    "default": J["default"] / at_floors - 1,
                },
                "default_against_full_window": J["full_window"] / J["default"] - 1,
                # Each arm's sessions: what they cost, and the work they get done, its cost over its
                # cost per unit of work, each as a share of the full window's; how many requests
                # they make for each compaction; and a request's mean context, over all requests
                # and in each kind of work in `mix`.
                "arms": {
                    arm: {
                        "cost": cost[arm] / cost["full_window"],
                        "work": cost[arm]
                        / J[arm]
                        / (cost["full_window"] / J["full_window"]),
                        "requests_per_compaction": v.requests.sum() / v.compactions,
                        "context": v.context.sum() / v.requests.sum(),
                        "context_by_kind": v.context / v.requests,
                    }
                    for arm, v in arms.items()
                },
            }
            if against is not None:
                # Cost per unit of work is linear in Δu, so the two lines cross where
                # J_here(0) + Δu·slope_here = J_there(0) + Δu·slope_there.
                here0, there0 = J["judgment"], judgment(against, True)
                here1 = judgment(pair, anywhere, 1.0)
                there1 = judgment(against, True, 1.0)
                entry[where]["anywhere"] = here0 / there0 - 1
                entry[where]["break_even_u"] = (here0 - there0) / (
                    (there1 - there0) - (here1 - here0)
                )
        return entry

    by_accuracy = {f"{a:g}": replay(STRETCH, a) for a in ACCURACIES}
    base = by_accuracy[f"{RIGHT:g}"]
    return {
        "mix": [{"share": share, "beta": b} for share, b in MIX],
        "stretch": STRETCH,
        "right": RIGHT,
        "draws": MIX_DRAWS,
        "steady": {
            "saved_at_floor": 1 - at_floor / single[-1],
            "best_single_threshold": X[single.argmin()],
            "saved_best_single": 1 - single.min() / single[-1],
            "judgment_saved": 1 - judged(RIGHT) / single[-1],
            "judgment_saved_nine_in_ten": 1 - judged(0.9) / single[-1],
            # How often the judgment must be right to save more than the best single threshold.
            "judgment_beats_single_from": next(
                a for a in np.arange(0.5, 1.0001, 0.005) if judged(a) < single.min()
            ),
        },
        "replay": {
            "base": base,
            # sparkjoy as it runs, compacting only at turn ends, against compacting after any
            # request: "anywhere" is how much more work per dollar compacting after any request gets.
            "turn_ends": replay(
                STRETCH, RIGHT, anywhere=False, against=tuple(base["pair"])
            ),
            "long_stretches": replay(20, RIGHT),
            "by_accuracy": by_accuracy,
            "by_spread": {
                f"{d:g}": {"mix": spread(d)} | replay(STRETCH, RIGHT, spread(d))
                for d in SPREADS
            },
        },
    }


# Work that differs in lost detail: each row's share of the work in progress a compaction loses and
# its tasks' mean length in tokens, after the row measured from my sessions.
LOST = (
    (0.0, 50_000),
    (0.5, 50_000),
    (1.0, 50_000),
    (0.25, 150_000),
    (0.5, 150_000),
    (1.0, 150_000),
)
TASK_DRAWS = 5  # draws of where tasks end, pooled

# Substantial mistakes after a compaction, such as work built on a constraint the summary dropped or
# a fixed bug brought back. Opus read what followed 56 compactions in my sessions against
# mistake_rubric.md, without being told who compacted: all 16 of Claude Code's own near 367k and 20
# of sparkjoy's, from 18 November to 2 December, and 20 of my typed /compact past 200k from 17
# September. It found one mistake a compaction caused, which cost 12 requests, and none in 20
# stretches past 250k with no compaction; the costliest mistake of any cause cost MISTAKE_COSTLIEST
# requests. MISTAKES is the Jeffreys mean of that count, the chance a compaction that loses work in
# progress causes one, and each costs the requests of a session grown to MISTAKE_SIZE.
# MISTAKES_OTHERS leaves out sparkjoy's, some of which compacted where a task had just ended, which
# loses nothing here, so counting them understates the chance where a compaction does lose work.
MISTAKES_FOUND, MISTAKES_JUDGED, MISTAKES_SPARKJOY = 1, 56, 20
MISTAKES = (MISTAKES_FOUND + 0.5) / (MISTAKES_JUDGED + 1)
MISTAKES_OTHERS = (MISTAKES_FOUND + 0.5) / (MISTAKES_JUDGED - MISTAKES_SPARKJOY + 1)
MISTAKE_COSTLIEST = 40
MISTAKE_SIZE = 400_000


def lost_detail(S, p, c, ttl, beta_gain):
    """Work that differs in lost detail, with β at BASE for every request. A compaction loses a share of
    the work in progress (fit.lost_work), each token costing ρ to redo (fit.redo), and nothing just after
    a task ends (fit.task_ends). sparkjoy's judgment sees each task end: the session compacts after any
    request past the first of a pair of thresholds where a task has just ended, and past the second
    elsewhere, the most efficient pair, and an idle session compacts from IDLE_FLOOR
    whatever the moment, as sparkjoy's idle question tells the model to. Claude Code compacts at its
    windows whatever the moment, and in a terminal also compacts idle sessions from CC_IDLE, which
    sparkjoy holds off in the sessions it asks about. Each row gives sparkjoy's work per dollar against
    each window, in agent view and in a terminal, and the mean share of its context each of the 400K
    default's compactions loses.

    The measured row takes the tasks' mean length from how long sparkjoy kept a context before it
    compacted it, from the first verdict that kept it to the verdict that compacted: the rest of a task
    in progress, which for tasks that end at a constant rate is as long as a task on average. Its share
    lost is what accounts for the wasted requests calibrate.py measures after compactions (its section
    of DOC_FIGURES), as a share of the work in progress at their mean size.

    At the measured row, it also prices substantial mistakes: each compaction that loses work in
    progress causes one with the chance MISTAKES, at the cost of a session grown to MISTAKE_SIZE, and it
    finds the chance at which sparkjoy would get `beta_gain`, the β model's lead over the 400K default
    in agent view, with the pair most efficient at each chance."""
    runs = []
    for s in S:
        kept = None
        for v in sorted(s.verdicts, key=lambda v: v.t):
            if v.tokens is None or v.kind not in ("kept", "compacted"):
                continue
            if v.kind == "kept":
                kept = v.tokens if kept is None else kept
            elif kept is not None:
                runs.append(v.tokens - kept)
                kept = None
    runs = np.array(runs, float)
    length = float(runs.mean())
    calibrated = json.loads(fit.DOC_FIGURES.read_text())["calibrate"]
    loss = calibrated["loss"]["user_and_claude_code"]
    in_progress = length * -np.expm1(-(loss["context_compacted"] - p.K) / length)

    def share_lost(wasted):
        return wasted * p.g / in_progress

    rho = fit.redo(p, c)
    draws, seen = {}, {}

    def replayed(length, policy):
        """Summed over the sessions and TASK_DRAWS draws of where tasks end: the cost, the tokens of
        work in progress the compactions lost, the effectiveness, the sum and count of what each
        compaction lost as a share of its context, and the count of compactions that lost any.
        `policy` is ("window", x, idle) for Claude Code at x, compacting idle sessions from `idle` or
        None, or sparkjoy's pair."""
        key = (length, policy)
        if key in seen:
            return seen[key]
        if length not in draws:
            rng = np.random.default_rng(0)
            draws[length] = [fit.task_ends(S, rng, length) for _ in range(TASK_DRAWS)]
        cost = lost = work = shares = count = losing = 0.0
        for i, s in enumerate(S):
            window = isinstance(policy[0], str)
            if window:
                threshold, every = fit.claude_code(policy[1])
                _, trace, paid, at = fit.replay(
                    s, p, c, threshold, ttl, every, policy[2]
                )
            for d in draws[length]:
                ends = d[i]
                if not window:
                    _, trace, paid, at = fit.replay(
                        s,
                        p,
                        c,
                        np.where(ends, *policy),
                        ttl,
                        True,
                        IDLE_FLOOR,
                        asks=ASKS,
                    )
                tokens = fit.lost_work(s, at, ends)
                cost += paid.sum()
                lost += tokens.sum()
                work += fit.eta(trace, BASE).sum()
                shares += (tokens[at > 0] / at[at > 0]).sum()
                count += (at > 0).sum()
                losing += (tokens > 0).sum()
        seen[key] = cost, lost, work, shares, count, losing
        return seen[key]

    h, c0, _ = fit.terms(p, c)
    mistake = (h * (MISTAKE_SIZE**2 - p.P**2) / 2 + c0 * (MISTAKE_SIZE - p.P)) / p.g

    def J(policy, length, share, mistakes=0.0):
        cost, lost, work, _, _, losing = replayed(length, policy)
        return (cost + rho * share * lost + mistake * mistakes * losing) / work

    def compared(length, share, mistakes=0.0):
        """sparkjoy's most efficient pair, and its work per dollar against each window."""
        J_ = partial(J, length=length, share=share, mistakes=mistakes)
        pair = fit.most_efficient(J_, (350_000, np.inf))
        return pair, {
            where: {
                name: J_(("window", window, idle)) / J_(pair) - 1
                for name, window in (("default", DEFAULT), ("full_window", AUTO))
            }
            for where, idle in (("agent", None), ("terminal", CC_IDLE))
        }

    measured = share_lost(loss["wasted_requests"]["value"])
    rows = []
    for share, tasks in ((measured, length), *LOST):
        pair, against = compared(tasks, share)
        _, _, _, shares, count, _ = replayed(tasks, ("window", DEFAULT, None))
        rows.append(
            {
                "lost": share,
                "task_length": tasks,
                "pair": [k(x) for x in pair],
                "default_compaction_lost": share * shares / count,
            }
            | against
        )
    pair, against = compared(length, measured, MISTAKES)
    lo, hi = MISTAKES, 1.0
    for _ in range(12):
        mid = (lo + hi) / 2
        if compared(length, measured, mid)[1]["agent"]["default"] < beta_gain:
            lo = mid
        else:
            hi = mid
    _, _, _, _, count, losing = replayed(length, ("window", DEFAULT, None))
    return {
        "keep_runs": {
            "count": len(runs),
            "median": float(np.median(runs)),
            "mean": length,
            "p90": float(np.percentile(runs, 90)),
            "max": float(runs.max()),
        },
        "calibrated": {
            "compactions": sum(
                calibrated["compactions"][by]["count"]
                for by in ("user", "idle", "auto")
            ),
            "typed": calibrated["compactions"]["user"]["count"],
            "u": loss["u"]["value"],
            "lost": share_lost(loss["wasted_requests"]["value"]),
            "lost_interval_90": [
                share_lost(w) for w in loss["wasted_requests"]["interval_90"]
            ],
        },
        "rows": rows,
        "mistakes": {
            "found": MISTAKES_FOUND,
            "judged": MISTAKES_JUDGED,
            "chance": MISTAKES,
            "costliest_requests": MISTAKE_COSTLIEST,
            "cost_requests": (MISTAKE_SIZE - p.P) / p.g,
            "cost_usd": mistake * c.read,
            "pair": [k(x) for x in pair],
            **against,
            "without_sparkjoy": {
                "judged": MISTAKES_JUDGED - MISTAKES_SPARKJOY,
                "chance": MISTAKES_OTHERS,
                **compared(length, measured, MISTAKES_OTHERS)[1],
            },
            # The chance at which sparkjoy gets the β model's lead over the 400K default, in agent
            # view, and the share of the default's compactions that would then cause a mistake.
            "needed": {
                "lead": beta_gain,
                "chance": hi,
                "per_default_compaction": hi * losing / count,
            },
        },
    }


def models(S):
    """The base case's thresholds and savings at each model's prices, on each cache lifetime."""
    gaps = np.concatenate(
        [np.append(s.gap[1:], 0)[s.end] for s in S]
    )  # from each turn end to the next request
    out = {}
    for model in (
        "claude-opus-5-5",
        "claude-sonnet-5-5",
        "claude-fable-5-2",
        "claude-haiku-5-5",
    ):
        out[model] = {}
        for t in (3600, 300):
            cq = fit.prices(model, t)
            q = fit.measure(S, t, cq)
            gc, ge = fit.grid(S, q, cq, t, betas=(BASE,))
            (tt,), (sv,) = fit.best(gc, ge)
            never = gc[:, -1].sum() / ge[:, -1, 0].sum()
            from_floor = {
                i: v[0] / v[1][0] / never
                for (_, i), v in fit.pairs(
                    S, q, cq, t, (FLOOR,), (None, IDLE_FLOOR)
                ).items()
            }
            _, _, F0 = fit.terms(q, cq)
            out[model][f"{t // 60}m"] = {
                "lapse_turn_end": q.lapse_turn_end,
                "h": q.h,
                "F0_usd": F0 * cq.read,
                "idle_break_even": fit.idle_break_even(q, cq),
                "idle_turns": q.idle_turns,
                # Of the pauses past the idle wait before sparkjoy asks, the share the cache doesn't outlive.
                "pauses_outliving_cache": np.mean(gaps[gaps > IDLE[t]] > t),
                "steady_threshold": fit.steady(q, cq, BASE),
                "replay_threshold": tt,
                "replay_saved": 1 - sv,
                "saved_from_floor": 1 - from_floor[None],
                "saved_from_floors": 1 - from_floor[IDLE_FLOOR],
            }
    return out


def main():
    S, since, until = fit.read(
        argparse.Namespace(since=SINCE, until=UNTIL, projects=fit.PROJECTS)
    )
    ttl = fit.usual(s.ttl for s in S)
    c = fit.prices(fit.MODEL, ttl)
    p = fit.measure(S, ttl, c)
    rng = np.random.default_rng(0)
    draws = [rng.integers(0, len(S), len(S)) for _ in range(fit.DRAWS)]
    boot = [fit.measure([S[i] for i in d], ttl, c) for d in draws]
    BX = np.array([[fit.steady(b, c, beta) for beta in CHART_BETAS] for b in boot])
    cost, effectiveness = fit.grid(S, p, c, ttl)
    cost_r, work_r = fit.grid(S, p, c, ttl, betas=(BASE,), every=True)
    BT = np.array([fit.best(cost, effectiveness, d)[0] for d in draws])
    saved, charted = windows(S, p, draws)

    parts = context.measure(S, p)
    mixed = mixed_work(S, p, c, ttl)
    # The β model's lead over the 400K default in agent view, which lost_detail finds the mistake
    # chance for.
    beta_gain = mixed["replay"]["base"]["background"]["judgment"]["default"]
    fitted = {
        "prices": {
            "model": fit.MODEL,
            "cache_minutes": ttl // 60,
            # A cache write and an output token, in cached reads.
            "write_in_reads": c.write,
            "output_in_reads": c.output,
        },
        **parameters(S, p, c, boot),
        "steady": steady_state(p, c, boot, BX),
        "replay": replayed(p, c, cost, effectiveness, cost_r, work_r, BT),
        "floors": pairs_of_floors(S, p, c, ttl, cost, effectiveness),
        "as_ran": saved,
        "mid_turn": mid_turn(S, p, c, ttl, cost, effectiveness),
        "mixed_work": mixed,
        "lost_detail": lost_detail(S, p, c, ttl, beta_gain),
        "models": models(S),
    }
    with tempfile.TemporaryDirectory() as scratch:
        drawn = Path(scratch)
        drawings = {
            "charts": charts.draw(drawn, p, c, boot, cost, effectiveness, BT, BX, parts)
            | {
                "accuracy": charts.accuracy(drawn, fitted["mixed_work"]),
                "spread": charts.spread(drawn, fitted["mixed_work"]),
            },
            "replay": replay_charts.draw(
                drawn, S, charted, SESSION, fitted["mixed_work"]["replay"]["base"]
            ),
        }
        for chart in sorted(drawn.glob("*.svg")):
            sparkjoy_assets.image(chart)
    fit.save_figures(
        {
            "window": {
                "since": f"{since:%Y-%m-%dT%H:%M}Z",
                "until": f"{until:%Y-%m-%dT%H:%M}Z",
                "sessions": len(S),
                # In the background (`claude --bg`, agent view), where Claude Code compacts no idle session.
                "background_sessions": sum(s.background for s in S),
                "requests": sum(len(s.size) for s in S),
            },
            "fit": fitted,
            "context": parts,
            **drawings,
        }
    )
    print(f"wrote {fit.DOC_FIGURES}")
    sparkjoy_assets.publish(sparkjoy_assets.IMAGES)


if __name__ == "__main__":
    main()
