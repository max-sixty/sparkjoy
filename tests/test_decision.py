"""Ties the turn-end rule in hooks/decision.ts to the cost model in model/fit.py, whose costs it restates:
`uvx pytest tests`. It needs bun and uv."""

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).parents[1]

# Sizes and shares read back at which the bar lies well inside 0 and 1.
POINTS = [(500_000, 0.1), (604_049, 0.2), (853_000, 0.3)]

# The author's figures, the costs decision.ts works out from them, and the bar at each point.
TS = f"""
import {{ AUTHOR, bar, terms }} from './hooks/decision'
const points = {json.dumps(POINTS)}
console.log(JSON.stringify({{
  figures: AUTHOR,
  terms: terms(AUTHOR),
  bars: points.map(([x, s]) => bar(x, s, AUTHOR, 0)),
}}))
"""

# The same costs from fit.terms, and at each point the cheapest threshold, every 10 tokens, of the cycle that restarts
# at k = K + s (x - K) with each compaction costing the bar's chance of a mistake more: fit.cycle with k for K, which
# makes the cache write of what is read back, and the mistake's cost added to the compaction's output.
PY = """
import json, sys
from dataclasses import replace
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
thresholds = []
for (x, s), b in zip(d["points"], d["bars"]):
    k = p.K + s * (x - p.K)
    q = replace(p, K=k, N=p.N + b * f["MISTAKE"] / c.output)
    X = np.arange(k + 1_000, fit.AUTO, 10.0)
    thresholds.append(float(X[fit.per_unit(q, c, X, 0.5).argmin()]))
print(json.dumps({"c0": c0, "F0": F0, "thresholds": thresholds}))
"""


def test_the_rule_restates_the_cost_model():
    ts = json.loads(
        subprocess.run(
            ["bun", "-e", TS], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
    )
    py = json.loads(
        subprocess.run(
            ["uv", "run", "-q", "--with", "numpy", "python", "-c", PY],
            cwd=ROOT,
            input=json.dumps({**ts, "points": POINTS}),
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    assert abs(ts["terms"]["c0"] - py["c0"]) < 1e-6 * py["c0"]
    assert abs(ts["terms"]["F0"] - py["F0"]) < 1e-6 * py["F0"]
    # Each point's bar is a chance of a mistake that puts the cheapest threshold at that point's size.
    for (x, _), threshold in zip(POINTS, py["thresholds"], strict=True):
        assert abs(threshold - x) <= 20
