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
import {{ AUTHOR, BETA, betaBreakEven, breakEven, FADE, MEAN_SHARE, shareThreshold, terms }} from './hooks/decision'
const picked = {json.dumps(list(PICKED))}
console.log(JSON.stringify({{
  figures: AUTHOR,
  terms: terms(AUTHOR),
  model: {{ beta: BETA, fade: FADE, mean_share: MEAN_SHARE }},
  thresholds: {json.dumps(POINTS)}.map(([x, lean, window]) => breakEven(x, AUTHOR, lean, window)),
  betas: {json.dumps(POINTS)}.map(([x, lean, window]) => betaBreakEven(x, AUTHOR, lean, window)),
  picked: picked.map(x => breakEven(x, AUTHOR)),
  stated: picked.map(x => shareThreshold(x, AUTHOR)),
}}))
"""

# The same costs from fit.terms, and at each point whether compacting now costs no more per unit of
# work than the cheapest later compaction, every 100 tokens up to the window, at each whole percentage
# the work ahead needs: fit.cycle with K + r for K, which makes the cache write of r, what the
# compaction reads back as `readBack` in hooks/decision.ts restates it, and the lean taking
# 1 - 2^-lean of the compaction's g F(X) off. Then the same, with nothing read back, at each hundredth
# of beta up to 3.
PY = """
import json, sys
from dataclasses import replace
sys.path.insert(0, "model")
import fit
import numpy as np

d = json.load(sys.stdin)
f, m = d["figures"], d["model"]
p = fit.Params(K=f["K"], E=0, P=f["P"], N=f["SUMMARY"], rereads=0, g=f["G"], out=f["OUT"], inp=f["IN"],
               h=f["READ"], lapse_turn_end=0, turn=1, turn_median=1, turn_growth=1, idle_turns=0,
               compactions=0, duration=0)
c = fit.Prices(input=f["INPUT"], output=f["OUTPUT"], write=f["WRITE"], read=2e-7)
_, c0, F0 = fit.terms(p, c)

def J(X, r, lean, beta=m["beta"]):
    q = replace(p, K=p.K + r)
    cost, effectiveness = fit.cycle(q, c, X, beta)
    cost = cost - (1 - 2.0 ** -lean) * q.g * (X + fit.terms(q, c)[2])
    return cost / effectiveness

pays = []
for x, lean, window in d["points"]:
    X = np.arange(x + 100, window + 1, 100.0)
    row = []
    for s in np.arange(0, 0.99, 0.01):
        share = m["mean_share"] + (s - m["mean_share"]) * np.exp(-(X - x) / m["fade"])
        row.append(bool(J(x, s * (x - p.K), lean) <= J(X, share * (X - p.K), lean).min()))
    pays.append(row)
beta_pays = []
for x, lean, window in d["points"]:
    X = np.arange(x + 100, window + 1, 100.0)
    beta_pays.append([bool(J(x, 0, lean, b) <= J(X, 0, lean, b).min()) for b in np.arange(0, 3, 0.01)])
print(json.dumps({"c0": c0, "F0": F0, "pays": pays, "beta_pays": beta_pays}))
"""


def decision():
    return json.loads(
        subprocess.run(
            ["bun", "-e", TS], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
    )


def test_the_threshold_restates_the_cost_model():
    ts = decision()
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
    # Compacting now pays at every share below each point's threshold and at none above it, leaving
    # out the shares within half a point of it, where the cycle's coarser grid can't tell.
    for (x, lean, _), threshold, row in zip(
        POINTS, ts["thresholds"], py["pays"], strict=True
    ):
        for i, pays in enumerate(row):
            if abs(i - threshold) >= 0.5:
                assert pays == (i < threshold), (x, lean, i, threshold)
    # The same for beta, leaving out the hundredths within half of one of it.
    for (x, lean, _), threshold, row in zip(
        POINTS, ts["betas"], py["beta_pays"], strict=True
    ):
        for i, pays in enumerate(row):
            if abs(i - 100 * threshold) >= 0.5:
                assert pays == (i < 100 * threshold), (x, lean, i / 100, threshold)


def test_the_threshold_is_the_one_picked():
    ts = decision()
    for (x, picked), threshold, stated in zip(
        PICKED.items(), ts["picked"], ts["stated"], strict=True
    ):
        assert abs(threshold - picked) < 0.06, x
        assert stated == round(threshold)
