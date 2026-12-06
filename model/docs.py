#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy>=2.1", "matplotlib>=3.9", "scipy>=1.14"]
# ///
"""Regenerates the figures and charts the README and docs/cost-model.md quote, from my sessions
over the cost model's window (SINCE to UNTIL) and the 14-day actual-run report window
(REPORT_SINCE to REPORT_UNTIL).

    uv run --script model/docs.py

It reads the main thread of each interactive session in each window (`claude -p` runs are left
out), at low priority, and fits the cost model to SINCE..UNTIL with fit.py, at fit.MODEL's list
prices and the cache lifetime most sessions used. It writes every figure to docs/figures.json, by
section:

  window    the cost model's window, and the sessions and requests in it
  fit       the model's parameters, with 90% intervals from resampling sessions; at the base case
            fit.BASE for β, the steady state's most efficient threshold and how it moves with each
            parameter and with β; the replay's most efficient turn-end threshold and pairs of starts;
            what sparkjoy saved as the sessions ran, against the full window and Claude Code's 400K
            default; compacting mid-turn against at turn ends; the model of an idle session; work
            that differs, by how often sparkjoy's judgment is right; and each model's prices
  report    the 14-day actual-run report (REPORT_SINCE to REPORT_UNTIL), computed with report.py's
            exact pipeline, supplying the README's headline work-per-dollar figures and work.svg
  context   what fills the context after a compaction (context.py)
  charts    the figures the cost model quotes from its charts (charts.py)
  replay    the figures the README quotes from its session chart (replay_charts.py)

It draws each chart in a light and a dark theme, and publishes them to sparkjoy-assets with
sparkjoy_assets.py, which points the README's and docs' links at them. Figures keep their units: tokens, dollars under keys ending in `_usd`,
and shares and savings as fractions; a threshold never reached is null.
"""

import argparse
import tempfile
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import charts
import context
import fit
import numpy as np
import replay_charts
import report
import sparkjoy_assets
from fit import (
    AUTO,
    BASE,
    CC_IDLE,
    CHART_BETAS,
    DEFAULT,
    MIX,
    MIX_DRAWS,
    RIGHT,
    STRETCH,
    THRESHOLDS,
)

SINCE, UNTIL = "2026-11-18T00:00Z", "2026-11-23T00:00Z"
# Fixed 14-day actual-run window for the README headline and work.svg.
REPORT_SINCE, REPORT_UNTIL = "2026-11-22T21:30Z", "2026-12-06T21:30Z"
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
                "inp",
                "h",
                "turn",
                "turn_median",
                "turn_growth",
                "idle_turns",
                "idle_lapsed",
                "idle_ended",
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
        },
        "closed_form_threshold": interval(
            fit.closed_form(p, c), [fit.closed_form(b, c) for b in boot]
        ),
    }


def steady_state(p, c, boot, BX):
    """The steady state at the base case: its most efficient threshold, X*, how far it moves with each
    parameter, and the β that would put it elsewhere."""
    ib = list(CHART_BETAS).index(BASE)
    X0 = fit.steady(p, c, BASE)

    def J0(x):  # cost per unit of effectiveness against the full window
        return fit.per_unit(p, c, x, BASE) / fit.per_unit(p, c, AUTO, BASE)

    near = [x for x in range(150_000, AUTO, 1_000) if J0(x) <= J0(X0) + 0.01]
    x0, Xl, Jl = fit.log_steady(p, c, BASE)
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


# The idle starts the replay tries, from K at the least: every 25k for pairs with turn-end starts,
# and every 5k for the check of where sparkjoy starts asking in an idle session.
IDLE_STARTS = range(100_000, 250_001, 25_000)
IDLE_CHECK = range(140_000, 250_001, 5_000)


def pairs_of_starts(S, p, c, ttl, cost, effectiveness):
    """Turn-end and idle starts chosen together at the base case, the turn-end starts running to
    compacting only idle sessions, against the full window, with sparkjoy's own pair among them:
    at turn ends from where the threshold on β is above 0 (`fit.asks_from`), and in idle sessions
    from where the model of an idle session first compacts one (`fit.idle_start`). Each start is
    held at those or above, as sparkjoy asks nowhere below them."""
    ib = list(CHART_BETAS).index(BASE)
    start, idle = fit.asks_from(p, c), fit.idle_start(p, c)
    at = lambda t: max(t, start)
    turns = (*sorted({at(t) for t in range(100_000, 600_001, 50_000)}), np.inf)
    idles = (None, *sorted({max(i, idle) for i in IDLE_STARTS}))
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

    def pair(t, i):
        """The pair's saving, and in a session someone has open, where Claude Code compacts idle
        sessions itself, the saving that is left where the idle start is below Claude Code's."""
        return {
            "turn_start": t,
            "idle_start": i,
            "saved": saved[t, i],
            "saved_open": None
            if i is None or i > CC_IDLE
            else 1 - (1 - saved[t, i]) / (1 - claude_open),
        }

    # Sparkjoy's pair, and 400k with and without the 200k from which Claude Code compacts an idle
    # session, which the grid lacks where sparkjoy starts asking idle sessions past it.
    shown = ((start, None), (start, idle), (400_000, None), (400_000, 200_000))
    for t, i in shown:
        if (t, i) not in saved:
            ((cost, work),) = fit.pairs(S, p, c, ttl, (t,), (i,)).values()
            saved[t, i] = 1 - cost / work[0] / Jn
    policies = {f"{k(t)}_and_{k(i) if i else 'none'}": pair(t, i) for t, i in shown}
    return {
        "claude_code_usd": never * c.read,
        "policies": policies,
        "best_pair": pair(*top),
        "saving_sparkjoy_gives_up": saved[top] - saved[start, idle],
        "within_a_point": {
            "turn_starts": [min(t for t, _ in near), max(t for t, _ in near)],
            "idle_starts": [
                min(i or np.inf for _, i in near),
                max(i or np.inf for _, i in near),
            ],
        },
        # Where sparkjoy starts asking at a turn end and in an idle session.
        "turn_start": start,
        "idle_start": idle,
        # Saved by pair: rows the turn-end start, columns the idle start, "none" for none.
        "saved_by_pair": {
            k(t): {(k(i) if i else "none"): saved[t, i] for i in idles} for t in turns
        },
        "claude_code_idle_compaction_saved": claude_open,
    }


# Context size where docs/cost-model.md quotes the idle β threshold.
IDLE_SIZES = (200_000,)


def idle_model(S, p, c, ttl, boot):
    """The model of an idle session (`fit.idle_compacts`): the shares of idle questions after which
    keeping the context cost a cache write, ℓ, and after which the session ended, e; where sparkjoy starts asking in an idle session, with
    its 90% interval over `boot`, the sessions resampled, and on the five-minute cache; at each of
    IDLE_SIZES the β below which compacting an idle session is cheapest and the β below which
    compacting at a turn end is (ℓ = e = 0), with the cache write keeping risks and what compacting
    gives up at β = 0, in dollars; and a check by the replay, compacting every idle session from each
    of IDLE_CHECK and at turn ends from where sparkjoy asks, by cost alone, against compacting no
    idle session."""
    turn = fit.asks_from(p, c)
    idle = fit.idle_start(p, c)
    fast = fit.prices(fit.MODEL, 300)
    p5 = fit.measure(S, 300, fast)
    at_turn_end = replace(p, idle_lapsed=0, idle_ended=0)
    starts = (None, *sorted({*IDLE_CHECK, idle}))
    cost = {
        i: v[0]
        for (_, i), v in fit.pairs(S, p, c, ttl, (turn,), starts, betas=()).items()
    }
    saved = {i: 1 - cost[i] / cost[None] for i in starts[1:]}
    best = max(saved, key=saved.get)
    near = [i for i in saved if (saved[best] - saved[i]) * 100 <= 0.1]
    return {
        "lapsed": interval(p.idle_lapsed, [b.idle_lapsed for b in boot]),
        "start": interval(idle, [fit.idle_start(b, c) for b in boot]),
        "start_five_minutes": fit.idle_start(p5, fast),
        "lapsed_five_minutes": p5.idle_lapsed,
        "ended": interval(p.idle_ended, [b.idle_ended for b in boot]),
        "closed_form_threshold": fit.closed_form(p, c),
        "by_size": {
            k(x): {
                "beta": fit.idle_beta(p, c, x, window=AUTO),
                "beta_at_turn_end": fit.idle_beta(at_turn_end, c, x, window=AUTO),
                "cache_write_usd": p.idle_lapsed * (c.write - 1) * (x - p.P) * c.read,
                "gives_up_usd": fit.gives_up(p, c, x, 0, window=AUTO) * c.read,
            }
            for x in IDLE_SIZES
        },
        "replay": {
            "saved_at_start": saved[idle],
            "cheapest": best,
            "saved_at_cheapest": saved[best],
            "within_a_tenth_of_a_point": [min(near), max(near)],
        },
    }


# The README's arms: the full window, compacting at its end, and Claude Code's 400K default, each
# without sparkjoy, and sparkjoy as the sessions ran.
WINDOWS = ("full_window", "default", "sparkjoy")


def windows(S, p, draws):
    """What the `SINCE`..`UNTIL` sessions cost at the full window, at Claude Code's 400K default,
    and with sparkjoy's compactions as they ran, its questions included. Each window's replay takes
    each session as it ran, and then as if every session were in the background or open, which
    changes only whether Claude Code compacts its idle context. Against each window: sparkjoy's
    saving, with its 90% interval over the sessions resampled, and how much each of the quarter of
    sessions that cost most with sparkjoy saved. With them, each arm's compactions, those of them
    in the middle of a turn, and its share of requests from 400k. Returns those figures and, for
    the README's session chart, each arm's fit.Run in each session as it ran."""
    out, charted = {}, None
    for opened, name in ((None, "as_ran"), (False, "background"), (True, "open")):
        # Per arm and session: dollars and mid-turn compactions.
        rows = {arm: [] for arm in WINDOWS}
        runs = {arm: [] for arm in WINDOWS}
        made = dict.fromkeys(WINDOWS, 0)  # each arm's compactions
        questions = []
        for s in S:
            checks, ran, (full, default) = fit.as_run(s, p, opened, fit.MODEL)
            questions.append(checks)
            for arm, run in (
                ("full_window", full),
                ("default", default),
                ("sparkjoy", ran),
            ):
                rows[arm].append([run.usd, fit.mid_turn(s, run.compacted > 0).sum()])
                runs[arm].append(run)
                made[arm] += int((run.compacted > 0).sum())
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

        # The quarter of sessions that cost most with sparkjoy, one set against both windows.
        costly = ran > np.percentile(ran, 75)
        for base in ("full_window", "default"):
            without = a[base][:, 0]
            each = 1 - ran[costly] / without[costly]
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
    request, each at its most efficient thresholds and compacting idle sessions from where sparkjoy
    asks them (`fit.idle_start`)."""
    betas = (0.0, BASE)
    mo = fit.moments(S, p, c, ttl, betas)

    def unit(key, i):  # cost per unit of work
        cost, _, effectiveness = mo[key]
        return cost / effectiveness[i]

    nothing = [
        cost[:, -1].sum() / effectiveness[:, -1, list(CHART_BETAS).index(b)].sum()
        for b in betas
    ]

    def lowest(kind, i):
        return min(
            (key for key in mo if PLACES[kind](*key)), key=lambda key: unit(key, i)
        )

    def policy(key, i):
        return {
            "turn_threshold": key[0],
            "any_request_threshold": key[1],
            "saved": 1 - unit(key, i) / nothing[i],
            "mid_turn_compactions": mo[key][1],
        }

    out = {}
    for i, b in enumerate(betas):
        out[f"beta_{b:g}"] = {
            "policies": {kind: policy(lowest(kind, i), i) for kind in PLACES},
            "after_any_request_by_threshold": {
                k(t): policy((t, y), i)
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
    """Mixed-β replays for docs/cost-model.md's My sessions: MIX's kinds of turns, the judgment
    naming the kind of the work ahead at each turn end, and sparkjoy compacting only at turn ends
    and when idle, as it runs: at a turn end from X*(β) (`fit.compacts_from`), and in an idle
    session from where the model of an idle session first compacts it (`fit.idle_compacts_from`).
    Each policy is set against the full window and Claude Code's 400K default, the latter compacting
    after any request from DEFAULT; in a session someone has open on the one-hour cache, Claude
    Code also compacts each of its own windows' idle contexts from CC_IDLE, a compaction sparkjoy
    holds off in the sessions it asks about (hooks/register.ts). The judgment doesn't know which
    kind of session it is in, so it compacts from the same thresholds in both. Every policy of
    sparkjoy's counts the cost of the questions it asks, from where it starts asking at turn ends
    (`fit.asks_from`) and in idle sessions (`fit.idle_start`), and compacts nowhere below them.
    Every arm prices mid-turn compactions identically over the remainder of each interrupted turn
    (`fit.request_work` at `fit.MID_BETA`), and work done compares arms by the GEKS Fisher index
    (`fit.work_levels`), matching `/sparkjoy report`. The replay runs at each of ACCURACIES and on
    each mix of SPREADS."""
    asks = (fit.asks_from(p, c), fit.idle_start(p, c))

    def replay(stretch, right, mix=MIX, compare=False):
        """The replay's entry. Each kind of work compacts where the threshold the question states
        there, to two decimals, first lies above its β: at a turn end on the 1M window the turn-end
        question is priced on, and in an idle session to AUTO, where the session compacts on its
        own, as the idle question is priced. With `compare`, also how much more work per dollar the
        replay's own most efficient thresholds get."""
        rng = np.random.default_rng(0)
        draws = [fit.kinds(S, rng, mix, stretch, right) for _ in range(MIX_DRAWS)]
        n = len(mix)
        turn = tuple(fit.compacts_from(p, c, fit.stated_above(b)) for _, b in mix)
        idle = tuple(
            fit.idle_compacts_from(p, c, fit.stated_above(b), window=AUTO)
            for _, b in mix
        )
        at = (*turn, *idle)
        judged = fit.mixed(
            S,
            p,
            c,
            ttl,
            draws,
            at[:n],
            mix,
            judged=True,
            idle=at[n:],
            asks=asks,
        )

        entry = {
            "stretch": stretch,
            "right": right,
            "pair": list(turn),
            "idle": list(idle),
        }
        policies = {}
        if compare:
            # The thresholds, at turn ends and in idle sessions, with the least cost per unit of
            # work in this replay, which needn't be the rule's, since the steady state the rule
            # comes from runs whole cycles from K.
            best, best_arm = fit.judging(
                S,
                p,
                c,
                ttl,
                draws,
                (400_000, 800_000, asks[1], asks[1]),
                asks,
                mix,
            )
            entry["best"] = {"pair": list(best[:n]), "idle": list(best[n:])}
            policies = {"best": best_arm}
        for where, claude in (("background", None), ("open", CC_IDLE)):
            full, default = (
                fit.mixed(S, p, c, ttl, draws, threshold, mix, every=every, idle=claude)
                for threshold, every in map(fit.claude_code, (AUTO, DEFAULT))
            )

            arms = {
                "full_window": full,
                "default": default,
                "judgment": judged,
            }
            levels = fit.work_levels(arms)
            e = {arm: levels[arm] / v.cost for arm, v in arms.items()}
            # How much more work per dollar each gets than each of the windows.
            entry[where] = {
                "judgment": {
                    "full_window": e["judgment"] / e["full_window"] - 1,
                    "default": e["judgment"] / e["default"] - 1,
                },
                "default_against_full_window": e["default"] / e["full_window"] - 1,
                # Each arm's sessions: what they cost, and the work they get done (GEKS index),
                # each as a share of the full window's; how many requests they make for each
                # compaction; and a request's mean context, over all requests and in each kind of
                # work in `mix`.
                "arms": {
                    arm: {
                        "cost": v.cost / full.cost,
                        "work": levels[arm] / levels["full_window"],
                        "requests_per_compaction": v.requests.sum() / v.compactions,
                        "context": v.context.sum() / v.requests.sum(),
                        "context_by_kind": v.context / v.requests,
                    }
                    for arm, v in arms.items()
                },
            }
            if policies:
                entry[where]["policies"] = {}
                for name, arm_data in policies.items():
                    ep = fit.per_dollar(
                        {"full_window": full, "default": default, name: arm_data}
                    )
                    entry[where]["policies"][name] = {
                        "full_window": ep[name] / ep["full_window"] - 1,
                        "default": ep[name] / ep["default"] - 1,
                    }
        return entry

    by_accuracy = {f"{a:g}": replay(STRETCH, a, compare=a == RIGHT) for a in ACCURACIES}
    return {
        "mix": [{"share": share, "beta": b} for share, b in MIX],
        "stretch": STRETCH,
        "right": RIGHT,
        "draws": MIX_DRAWS,
        "mid_beta": fit.MID_BETA,
        "replay": {
            "base": by_accuracy[f"{RIGHT:g}"],
            "by_accuracy": by_accuracy,
            "by_spread": {
                f"{d:g}": {"mix": spread(d)} | replay(STRETCH, RIGHT, spread(d))
                for d in SPREADS
            },
        },
    }


def recent_report(projects):
    """The 14-day report (`REPORT_SINCE` to `REPORT_UNTIL`) that supplies the README's headline
    work-per-dollar figures and `work.svg`, calling `/sparkjoy report`'s pipeline (`report.prepare`,
    `report.replayed`, `report.arms`, `report.efficiency`, `report.mid_turn_beta`)."""
    since, until = (
        datetime.fromisoformat(t).astimezone(UTC) for t in (REPORT_SINCE, REPORT_UNTIL)
    )
    found = fit.load(projects, since, until)
    S, p, _, _, _ = report.prepare(found)

    def summarize(opened):
        replays, rows = report.replayed(S, p, opened=opened)
        if not replays:
            raise RuntimeError("14-day report window lacks compactions to replay")
        priced = [r for r in rows if r.ran.usd is not None]
        a = report.arms(rows)
        e = report.efficiency(a)
        mapping = (
            ("full_window", "full"),
            ("default", "default"),
            ("sparkjoy", "ran"),
        )
        full_usd = report.as_shown(a["full"].usd)
        traces = {
            arm: np.concatenate([getattr(r, key).trace for r in priced])
            for arm, key in mapping
        }
        judged = np.concatenate([fit.judged(r.s) for r in priced])
        kept = np.array([v is not None and v.kind == "kept" for v in judged])
        compacted = np.array(
            [v is not None and v.kind in ("compacted", "would compact") for v in judged]
        )
        arms_out = {}
        for arm, key in mapping:
            x = a[key]
            work_pct, per_pct = e[key]
            arms_out[arm] = {
                "usd": x.usd,
                "cost": report.as_shown(x.usd) / full_usd,
                "work": work_pct / 100,
                "work_per_dollar": per_pct / 100,
                "mid_turn_compactions": x.mid_turn,
                "requests_per_compaction": x.requests / x.compactions
                if x.compactions
                else np.inf,
                "mean_context_after_keep": float(traces[arm][kept].mean()),
                "mean_context_after_compact": float(traces[arm][compacted].mean()),
                "share_from_400k": float((traces[arm] >= 400_000).mean()),
            }
        checks_usd = sum(r.checks for r in priced)
        return rows, {
            "checks_usd": checks_usd,
            "checks_share": checks_usd / a["ran"].usd,
            "arms": arms_out,
            "sparkjoy_vs": {
                arm: {
                    "cost_change": report.as_shown(a["ran"].usd)
                    / report.as_shown(a[key].usd)
                    - 1,
                    "work_per_dollar": e["ran"][1] / e[key][1] - 1,
                }
                for arm, key in (("default", "default"), ("full_window", "full"))
            },
        }

    rows, as_ran = summarize(None)
    _, open_ = summarize(True)
    # Without the mid-turn penalty (each request at its turn's β alone), backing the README caveat.
    priced = [r for r in rows if r.ran.usd is not None]
    parts = [report.priced_work(r, -np.inf) for r in priced]
    plain_work = fit.geks(
        {name: np.concatenate([w[name] for _, w, _ in parts]) for name in report.ARMS},
        {name: np.concatenate([q[name] for _, _, q in parts]) for name in report.ARMS},
    )
    plain_per = {
        name: plain_work[name] / sum(getattr(r, name).usd for r in priced)
        for name in report.ARMS
    }
    mid_beta, mid_samples = report.mid_turn_beta(rows)
    judged_beta_turns = len(
        {
            id(v)
            for s in S
            for v in fit.judged(s)
            if v is not None and v.beta is not None
        }
    )
    return {
        "window": {
            "since": f"{since:%Y-%m-%dT%H:%M}Z",
            "until": f"{until:%Y-%m-%dT%H:%M}Z",
            "sessions": len(S),
            "background_sessions": sum(s.background for s in S),
            "requests": sum(len(s.size) for s in S),
        },
        "verdicts": sum(len(s.verdicts) for s in S),
        "sparkjoy_compactions": sum(
            by == "sparkjoy" for s in S for _, by, _ in s.compactions
        ),
        "judged_beta_turns": judged_beta_turns,
        "mid_beta": mid_beta,
        "mid_turn_samples": mid_samples,
        "without_mid_turn_penalty": {
            "default": plain_per["ran"] / plain_per["default"] - 1,
            "full_window": plain_per["ran"] / plain_per["full"] - 1,
        },
        "as_ran": as_ran,
        "open": open_,
    }


def models(S):
    """The base case's thresholds and savings at each model's prices, on each cache lifetime."""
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
            # Where sparkjoy starts asking at a turn end at these prices, which the two savings
            # after it ask from.
            start, idle = fit.asks_from(q, cq), fit.idle_start(q, cq)
            from_start = {
                i: v[0] / v[1][0] / never
                for (_, i), v in fit.pairs(S, q, cq, t, (start,), (None, idle)).items()
            }
            _, _, F0 = fit.terms(q, cq)
            out[model][f"{t // 60}m"] = {
                "lapse_turn_end": q.lapse_turn_end,
                "h": q.h,
                "F0_usd": F0 * cq.read,
                "idle_turns": q.idle_turns,
                "steady_threshold": fit.steady(q, cq, BASE),
                "replay_threshold": tt,
                "replay_saved": 1 - sv,
                "turn_start": start,
                "idle_start": idle,
                "saved_from_start": 1 - from_start[None],
                "saved_from_starts": 1 - from_start[idle],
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
        "starts": pairs_of_starts(S, p, c, ttl, cost, effectiveness),
        "as_ran": saved,
        "mid_turn": mid_turn(S, p, c, ttl, cost, effectiveness),
        "idle_returns": {
            f"{t // 60}m": fit.idle_returns(S, t, p.K) for t in (3600, 300)
        },
        "idle": idle_model(S, p, c, ttl, boot),
        "mixed_work": mixed_work(S, p, c, ttl),
        "models": models(S),
    }
    recent = recent_report(fit.PROJECTS)
    with tempfile.TemporaryDirectory() as scratch:
        drawn = Path(scratch)
        drawings = {
            "charts": charts.draw(drawn, p, c, boot, cost, effectiveness, BT, BX, parts)
            | {
                "accuracy": charts.accuracy(drawn, fitted["mixed_work"]),
                "spread": charts.spread(drawn, fitted["mixed_work"]),
            },
            "replay": replay_charts.draw(drawn, S, charted, SESSION, recent),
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
            "report": recent,
            "context": parts,
            **drawings,
        }
    )
    print(f"wrote {fit.DOC_FIGURES}")
    sparkjoy_assets.publish(sparkjoy_assets.IMAGES)


if __name__ == "__main__":
    main()
