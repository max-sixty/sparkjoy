"""Ties the share threshold in hooks/decision.ts to the cost model in model/fit.py, whose costs it restates:
`uvx pytest tests`. It needs bun and uv."""

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).parents[1]

# Contexts at a turn end, each with the threshold, in percent and to the tenth, that a separate
# computation gave for the share fading to its mean over 200k, which Max picked.
PICKED = {
    316_000: 0.0,
    350_000: 14.4,
    400_000: 25.3,
    480_000: 33.2,
    500_000: 34.4,
    600_000: 38.1,
    800_000: 40.5,
    855_000: 40.7,
}

# Contexts, leans and windows at which the threshold is checked against fit.cycle. On a 600k window,
# at 500k and a lean of -6, the cheapest later compaction would lie past the window, which raises the
# threshold from 2 to 6.
POINTS = [
    (280_000, 0, 1_000_000),
    (300_000, 0, 1_000_000),
    (400_000, 0, 1_000_000),
    (604_049, 0, 1_000_000),
    (853_000, 0, 1_000_000),
    (500_000, 1, 1_000_000),
    (450_000, -1, 1_000_000),
    (700_000, 3, 1_000_000),
    (500_000, -6, 600_000),
]

TS = f"""
import {{ AUTHOR, BETA, betaBreakEven, breakEven, FADE, firstAsked, MEAN_SHARE, shareThreshold, terms }} from './hooks/decision'
const picked = {json.dumps(list(PICKED))}
console.log(JSON.stringify({{
  figures: AUTHOR,
  terms: terms(AUTHOR),
  model: {{ beta: BETA, fade: FADE, mean_share: MEAN_SHARE }},
  thresholds: {json.dumps(POINTS)}.map(([x, lean, window]) => breakEven(x, AUTHOR, lean, window)),
  betas: {json.dumps(POINTS)}.map(([x, lean, window]) => betaBreakEven(x, AUTHOR, lean, window)),
  picked: picked.map(x => breakEven(x, AUTHOR)),
  stated: picked.map(x => shareThreshold(x, AUTHOR)),
  first_asked: firstAsked(() => AUTHOR),
}}))
"""

# The same costs from fit.terms, the model's constants, at each point whether compacting now costs no
# more per unit of work than the cheapest later compaction at each whole percentage the work ahead
# needs (fit.is_cheapest), and where sparkjoy starts asking at a turn end (fit.asks_from). Then whether
# compacting now is cheapest at each hundredth of beta up to 3 with nothing read back: fit.cycle at that
# beta, with the lean.
PY = """
import json, sys
sys.path.insert(0, "model")
import fit
import numpy as np

d = json.load(sys.stdin)
f = d["figures"]
p = fit.Params(K=f["K"], E=0, P=f["P"], N=f["SUMMARY"], rereads=0, g=f["G"], out=f["OUT"], inp=f["IN"],
               h=f["READ"], lapse_turn_end=0, turn=1, turn_median=1, turn_growth=1, idle_turns=0,
               compactions=0, duration=0)
c = fit.Prices(input=f["INPUT"], output=f["OUTPUT"], write=f["WRITE"], read=2e-7)
_, c0, F0 = fit.terms(p, c)
cheapest = [
    [fit.is_cheapest(p, c, x, s, lean, window) for s in np.arange(0, 0.99, 0.01)]
    for x, lean, window in d["points"]
]

def beta_cheapest(x, beta, lean, window):
    def J(X):
        cost, effectiveness = fit.cycle(p, c, X, beta)
        return (cost - (1 - 2.0 ** -lean) * p.g * (X + F0)) / effectiveness

    return bool(J(x) <= J(np.arange(x + 100, window + 1, 100.0)).min())

betas = [
    [beta_cheapest(x, b, lean, window) for b in np.arange(0, 3, 0.01)]
    for x, lean, window in d["points"]
]
print(json.dumps({
    "c0": c0,
    "F0": F0,
    "model": {"beta": fit.BASE, "fade": fit.FADE, "mean_share": fit.MEAN_SHARE},
    "cheapest": cheapest,
    "beta_cheapest": betas,
    "asks_from": fit.asks_from(p, c),
    "turn_start": fit.default_start(),
    "floor": fit.FLOOR,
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
            input=json.dumps({**ts, "points": POINTS}),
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
    assert py["model"] == ts["model"]
    # Compacting now is cheapest at every share below each point's threshold and at none above it, leaving
    # out the shares within half a point of it, where the cycle's coarser grid can't tell.
    for (x, lean, _), threshold, row in zip(
        POINTS, ts["thresholds"], py["cheapest"], strict=True
    ):
        for i, cheapest in enumerate(row):
            if abs(i - threshold) >= 0.5:
                assert cheapest == (i < threshold), (x, lean, i, threshold)
    # The same for beta, leaving out the hundredths within half of one of it.
    for (x, lean, _), threshold, row in zip(
        POINTS, ts["betas"], py["beta_cheapest"], strict=True
    ):
        for i, cheapest in enumerate(row):
            if abs(i - 100 * threshold) >= 0.5:
                assert cheapest == (i < 100 * threshold), (x, lean, i / 100, threshold)


def test_sparkjoy_starts_asking_at_a_turn_end_where_the_cost_model_says():
    """Where the plugin first asks at a turn end with its default figures is where the cost model's
    rounded threshold first rises above 0, with those figures and with the docs' fit they round,
    from which the report takes where sparkjoy asks by default, to within the grids' steps."""
    ts = decision()
    py = model(ts)
    assert abs(py["turn_start"] - ts["first_asked"]) < 1_000
    assert abs(py["asks_from"] - ts["first_asked"]) < 1_000
    assert ts["first_asked"] > py["floor"]


def test_the_threshold_is_the_one_picked():
    ts = decision()
    for (x, picked), threshold, stated in zip(
        PICKED.items(), ts["picked"], ts["stated"], strict=True
    ):
        assert abs(threshold - picked) < 0.06, x
        assert stated == round(threshold)
