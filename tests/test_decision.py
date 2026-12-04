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

TS = f"""
import {{ AUTHOR, betaBreakEven, firstAsked, terms }} from './hooks/decision'
console.log(JSON.stringify({{
  figures: AUTHOR,
  terms: terms(AUTHOR),
  betas: {json.dumps(POINTS)}.map(([x, bias, window]) => betaBreakEven(x, AUTHOR, bias, window)),
  first_asked: firstAsked(() => AUTHOR),
}}))
"""

# The same costs from fit.terms, where sparkjoy starts asking at a turn end (fit.asks_from), and at
# each point whether compacting now costs no more per unit of work than the cheapest later compaction
# at each hundredth of β up to 3: fit.cycle at that β, with the bias (fit.beta_is_cheapest).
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
print(json.dumps({
    "c0": c0,
    "F0": F0,
    "beta_cheapest": betas,
    "asks_from": fit.asks_from(p, c),
    "turn_start": fit.default_start(),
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
