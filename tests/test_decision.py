"""Ties the threshold on β in hooks/decision.ts to the cost model in model/fit.py, whose costs it
restates: `uvx pytest tests`. It needs bun and uv."""

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).parents[1]

# Contexts, biases and windows at which the threshold is checked against fit.cycle.
POINTS = [
    (280_000, 0, 1_000_000),
    (300_000, 0, 1_000_000),
    (400_000, 0, 1_000_000),
    (604_049, 0, 1_000_000),
    (853_000, 0, 1_000_000),
    (500_000, 2, 1_000_000),
    (450_000, -2, 1_000_000),
    (700_000, 6, 1_000_000),
    (500_000, -12, 600_000),
]

# Biases, windows and figures in place of the author's at which where sparkjoy starts asking in an
# idle session is checked against fit.idle_start: at a bias of 4 it starts at K, at -14 near the full
# window, at -20 nowhere short of it, and on a 200k window below where it starts on 1M. With hardly
# any idle question followed by a cache write and no session ending after one, it starts in the last
# thousand tokens short of the 200k window.
IDLE_POINTS = [
    (0, 1_000_000, {}),
    (1, 1_000_000, {}),
    (-2, 1_000_000, {}),
    (4, 1_000_000, {}),
    (-14, 1_000_000, {}),
    (-20, 1_000_000, {}),
    (0, 200_000, {}),
    (0, 200_000, {"LAPSED": 0.001, "ENDED": 0}),
]

# Contexts, windows and figures in place of the author's at which the β threshold the idle question
# states is checked against fit.idle_beta: 0 below where sparkjoy starts asking, rising steeply above
# it, and highest near the end of the window, where keeping is worth little and the cache write it
# risks is largest, past 3 at 950k, past 12 at 960k and 57 at 964k, and 520 at 199,900 on a 200k
# window, all past where a context's raw power would overflow. With a large K and costly requests, the
# cheapest cycle compacts soon after K, yet at β 1.46 keeping the context at 600k is worth more
# than its cache write, since a cycle that runs from there to the window's end gets more done for
# its cost. Where keeping risks no cache write and no session ends, the rule is the turn end's,
# whose threshold at 750,035 is 0.76: keeping is worth nothing past X*(β), within rounding.
IDLE_BETAS = [
    (150_000, 1_000_000, {}),
    (166_000, 1_000_000, {}),
    (200_000, 1_000_000, {}),
    (400_000, 965_000, {}),
    (600_000, 1_000_000, {}),
    (900_000, 965_000, {}),
    (950_000, 965_000, {}),
    (960_000, 965_000, {}),
    (964_000, 965_000, {}),
    (199_900, 200_000, {}),
    (750_035, 965_000, {"LAPSED": 0, "ENDED": 0}),
    (
        600_000,
        1_000_000,
        {
            "K": 200_000,
            "P": 190_000,
            "READ": 3,
            "G": 300,
            "OUT": 200,
            "SUMMARY": 3_000,
            "ENDED": 0.05,
        },
    ),
]

TS = f"""
import {{ AUTHOR, betaBreakEven, firstAsked, idleStart, idleThreshold, terms }} from './hooks/decision'
import {{ modelFigures }} from './pi/shared'
const piFigures = modelFigures({{ contextWindow: 1_000_000, cost: {{ input: 4, output: 20, cacheRead: 0.2, cacheWrite: 8 }} }} as never)
console.log(JSON.stringify({{
  figures: AUTHOR,
  terms: terms(AUTHOR),
  betas: {json.dumps(POINTS)}.map(([x, bias, window]) => betaBreakEven(x, AUTHOR, bias, window)),
  first_asked: firstAsked(() => AUTHOR),
  first_asked_never: [firstAsked(() => AUTHOR, 0, 200_000) ?? null, firstAsked(() => AUTHOR, -14) ?? null],
  idle_starts: {json.dumps(IDLE_POINTS)}.map(([bias, window, put]) => idleStart({{ ...AUTHOR, ...put }}, bias, window) ?? null),
  idle_betas: {json.dumps(IDLE_BETAS)}.map(([x, window, put]) => idleThreshold(x, {{ ...AUTHOR, ...put }}, 0, window)),
  below_k: idleThreshold(200_000, {{ ...AUTHOR, K: 210_000 }}, 4),
  saturated: idleThreshold(964_999, AUTHOR, 0, 965_000),
  pi_turn_start: firstAsked(() => piFigures),
  pi_idle_start: idleStart(piFigures),
}}))
"""

# The same costs from fit.terms, where sparkjoy starts asking at a turn end (fit.asks_from) and in an
# idle session (fit.idle_start, at each of IDLE_POINTS), and at each point whether compacting now costs
# no more per unit of work than the cheapest later compaction at each hundredth of β up to 3: fit.cycle
# at that β, with the bias (fit.beta_is_cheapest).
PY = """
import json, sys
sys.path.insert(0, "model")
import fit
import numpy as np

d = json.load(sys.stdin)
p, c = fit.priced(d["figures"])
_, c0, F0 = fit.terms(p, c)
betas = [
    [fit.beta_is_cheapest(p, c, x, b, bias, window) for b in np.arange(0, 3, 0.01)]
    for x, bias, window in d["points"]
]

# The long-run cost per unit of work of a session that compacts at turn ends from the most efficient
# threshold X* and in an idle session from `start`, where each request is followed by an idle
# question with probability `lam`. Below `start`, keeping the context risks its cache write, and the
# cycle ends where the session does; from it, the cycle ends at the first idle question, with a
# compaction whose summary is written again only where the session goes on. A cycle's expected cost
# over its expected work, from the probability that it reaches each request; a session that ends
# starts the next cycle as a compaction does.
def renewal(start, beta, lam=1e-4):
    _, _, F0 = fit.terms(p, c)
    e = p.idle_ended
    X = fit.steady(p, c, beta)
    y = np.arange(p.K, X, p.g)
    below = y < start
    reach = np.cumprod(np.append(1, np.where(below, 1 - lam * e, 1 - lam)[:-1]))
    risk = p.idle_lapsed * (c.write - 1) * (y - p.P)
    compact = (1 - e) * (y + F0) + e * (y + c.output * p.N)
    cost = reach * (p.h * y + c0 + lam * np.where(below, risk, compact))
    last = reach[-1] * (1 - lam * (e if below[-1] else 1))
    return (cost.sum() + last * (X + F0)) / (reach * fit.eta(y, beta)).sum()

# Where the renewal costs least, every 500 tokens, beside where fit.idle_compacts first compacts.
starts = np.arange(140_000, 260_000, 500)
renewals = {
    f"{b:g}": [
        int(starts[np.argmin([renewal(x, b) for x in starts])]),
        fit.least(lambda x: fit.idle_compacts(p, c, x, b), int(np.ceil(p.K)), fit.WINDOW),
    ]
    for b in (0, 0.5)
}
print(json.dumps({
    "c0": c0,
    "F0": F0,
    "beta_cheapest": betas,
    "asks_from": fit.asks_from(p, c),
    "asks_from_never": [fit.asks_from(p, c, 0, 200_000), fit.asks_from(p, c, -14)],
    "turn_start": fit.default_start(),
    "idle_starts": [
        fit.idle_start(*fit.priced({**d["figures"], **put}), bias, window)
        for bias, window, put in d["idle_points"]
    ],
    "idle_start": fit.default_idle_start(),
    "pi_turn_start": fit.default_start("pi"),
    "pi_idle_start": fit.default_idle_start("pi"),
    "idle_betas": [
        fit.idle_beta(*fit.priced({**d["figures"], **put}), x, window=window)
        for x, window, put in d["idle_betas"]
    ],
    "renewals": renewals,
}))
"""


def decision():
    return json.loads(
        subprocess.run(
            ["bun", "-e", TS], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
    )


def model(ts):
    return json.loads(
        subprocess.run(
            ["uv", "run", "-q", "--with", "numpy", "python", "-c", PY],
            cwd=ROOT,
            input=json.dumps(
                {
                    **ts,
                    "points": POINTS,
                    "idle_points": IDLE_POINTS,
                    "idle_betas": IDLE_BETAS,
                }
            ),
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )


def test_the_threshold_restates_the_cost_model():
    ts = decision()
    py = model(ts)
    assert abs(ts["terms"]["c0"] - py["c0"]) < 1e-6 * py["c0"]
    assert abs(ts["terms"]["F0"] - py["F0"]) < 1e-6 * py["F0"]
    # Compacting now is cheapest at every β below each point's threshold and at none above it, leaving
    # out the hundredths within half of one of it, where the cycle's coarser grid can't tell.
    for (x, bias, _), threshold, row in zip(
        POINTS, ts["betas"], py["beta_cheapest"], strict=True
    ):
        for i, cheapest in enumerate(row):
            if abs(i - 100 * threshold) >= 0.5:
                assert cheapest == (i < 100 * threshold), (x, bias, i / 100, threshold)


def test_sparkjoy_starts_asking_at_a_turn_end_where_the_cost_model_says():
    """Where the plugin first asks at a turn end with its default figures is where the cost model's
    rounded threshold first rises above 0, with those figures and with the docs' fit they round,
    from which the report takes where sparkjoy asks by default, to within the grids' steps."""
    ts = decision()
    py = model(ts)
    assert abs(py["turn_start"] - ts["first_asked"]) < 1_000
    assert abs(py["asks_from"] - ts["first_asked"]) < 1_000
    assert abs(py["pi_turn_start"] - ts["pi_turn_start"]) < 1_000
    assert abs(py["pi_idle_start"] - ts["pi_idle_start"]) < 100


def test_sparkjoy_asks_at_no_turn_end_where_the_cost_model_finds_none_worthwhile():
    """On a 200k window, short of the most efficient threshold at any β, and on 1M at a bias of
    -14, which counts a compaction at 128 times its cost, neither the plugin nor model/fit.py asks
    at any turn end, the last token short of the window included."""
    ts = decision()
    py = model(ts)
    assert ts["first_asked_never"] == [None, None]
    assert py["asks_from_never"] == [float("inf"), float("inf")]


def test_sparkjoy_starts_asking_in_an_idle_session_where_the_cost_model_says():
    """Where the plugin first asks in an idle session is where model/fit.py's model of one first
    finds compacting cheapest, with the plugin's figures at each bias and window and with the docs'
    fit they round, to within a hundred tokens, the width of fit.py's grid."""
    ts = decision()
    py = model(ts)
    for point, plugin, fitted in zip(
        IDLE_POINTS, ts["idle_starts"], py["idle_starts"], strict=True
    ):
        if plugin is None:
            assert fitted == float("inf"), point
        else:
            assert abs(plugin - fitted) < 100, point
    assert ts["idle_starts"][-1] > 199_000
    assert abs(py["idle_start"] - ts["idle_starts"][0]) < 100


def test_the_idle_question_states_the_cost_model_s_threshold():
    """The β below which the plugin's idle question says to compact is where model/fit.py's model of
    an idle session stops compacting, to within the plugin's rounding to two decimals and fit.py's
    bisection to a thousandth."""
    ts = decision()
    py = model(ts)
    for point, plugin, fitted in zip(
        IDLE_BETAS, ts["idle_betas"], py["idle_betas"], strict=True
    ):
        assert abs(plugin - fitted) < 0.007, point
    assert ts["idle_betas"][0] == 0
    assert 0 < ts["idle_betas"][1] < ts["idle_betas"][2] < ts["idle_betas"][3]
    assert ts["idle_betas"][6] > 3
    assert ts["idle_betas"][7] > 12
    assert ts["idle_betas"][8] == 57.72
    assert ts["idle_betas"][9] == 520.91
    assert ts["idle_betas"][10] == 0.76
    # Below K, where compacting would leave the context no smaller, even with a compaction counted
    # at a quarter of its cost.
    assert ts["below_k"] == 0
    # A token short of where the session compacts on its own, compacting is cheaper up to a β of
    # about 56,000, past the most the search reaches, so the question states that.
    assert ts["saturated"] == 1536


def test_the_idle_rule_is_where_a_session_with_rare_idle_questions_costs_least():
    """fit.idle_compacts compacts an idle session where the cache write keeping risks comes to what
    compacting gives up: what keeping is worth, pricing work at the least cost per unit of any
    cycle, where the session goes on, and the compaction itself where it ends. A session whose
    requests are each followed by an idle question with a small probability, and that compacts in
    one from some size, costs least per unit of work from where that rule first compacts, to within
    two of the 1,627 tokens a request adds: the renewal sums its requests where the cycle model
    integrates over them, which puts J(X*) 0.2% lower and moves where the two choices cost the same
    by about one request."""
    py = model(decision())
    for beta, (cheapest, rule) in py["renewals"].items():
        assert abs(cheapest - rule) < 2 * 1_627, beta


# Figures saved by the report that sparkjoy can and can't use: none saved, all usable, then each kind
# of figure it falls back for, alone or with the figure it pairs with.
SAVED = [
    {},
    {"K": 150_000, "P": 30_000, "G": 2_000, "READ": 1.2, "LAPSED": 0.4, "ENDED": 0.1},
    {"WRITE": 1, "READ": 30},
    {"WRITE": 20, "READ": 30},
    {"K": 1_000_000, "P": 30_000},
    {"K": 150_000, "P": 150_000},
    {"K": 150_000, "P": -1},
    {"K": 150_000},
    {"G": 0, "OUT": -1, "IN": -1, "SUMMARY": 0},
    {"INPUT": 0, "OUTPUT": 0, "PRICE": 0},
    {"LAPSED": 0.7, "ENDED": 0.4},
    {"LAPSED": -0.1, "ENDED": 0.1},
    {"G": "2000", "K": None, "P": 30_000},
]


def test_the_report_uses_the_figures_sparkjoy_would():
    """fit.resolved takes each saved figure that `resolveFigures` in hooks/decision.ts takes, and
    keeps the default for the rest."""
    ts = json.loads(
        subprocess.run(
            [
                "bun",
                "-e",
                "import { AUTHOR, resolveFigures } from './hooks/decision'\n"
                f"console.log(JSON.stringify({{ figures: AUTHOR, resolved: {json.dumps(SAVED)}"
                ".map(saved => resolveFigures(saved)) }))",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    py = json.loads(
        subprocess.run(
            [
                "uv",
                "run",
                "-q",
                "--with",
                "numpy",
                "python",
                "-c",
                "import json, sys\nsys.path.insert(0, 'model')\nimport fit\n"
                "d = json.load(sys.stdin)\n"
                "print(json.dumps([dict(zip(('figures', 'fitted'), fit.resolved(saved, d['figures']))) "
                "for saved in d['saved']]))",
            ],
            cwd=ROOT,
            input=json.dumps({"figures": ts["figures"], "saved": SAVED}),
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    assert py == ts["resolved"]
    # A cached read is checked against the cache write sparkjoy uses, its default where it can't
    # use the saved one.
    assert [r["fitted"] for r in py[2:4]] == [["READ"], ["WRITE"]]
