"""Draws the cost-model and replay charts and exercises docs.py in CI without local transcripts:
`uvx pytest tests`. It needs uv."""

import subprocess

from test_report import (
    ROOT,
    boundary,
    compact_summary,
    isolated,
    line,
    prompt,
    request,
    transcript,
)

CHART_NAMES = (
    "cycles",
    "inputs",
    "payback",
    "lapse",
    "average",
    "idle",
    "effectiveness",
    "beta-threshold",
    "cost",
    "sensitivity",
    "threshold",
)

DRAW_CHARTS = """
import json, sys
from dataclasses import replace
from pathlib import Path
sys.path.insert(0, "model")
import charts, fit
import numpy as np

out = Path(sys.argv[1])
p, c = fit.defaults()
parts = json.loads(fit.DOC_FIGURES.read_text())["context"]
# Small synthetic bootstrap and replay arrays so every chart runs without session transcripts.
boot = [p, replace(p, K=p.K * 0.95, g=p.g * 1.05), replace(p, K=p.K * 1.05, g=p.g * 0.95)]
betas = np.array(fit.CHART_BETAS)
ts = np.array(fit.THRESHOLDS)
cost = np.ones((2, len(ts)))
effectiveness = np.ones((2, len(ts), len(betas)))
BT = np.tile([fit.steady(p, c, b) for b in betas], (3, 1))
BX = np.array([[fit.steady(b, c, beta) for beta in betas] for b in boot])
charts.draw(out, p, c, boot, cost, effectiveness, BT, BX, parts)
"""

DRAW_REPLAY_AND_DOCS = """
import copy, json, sys
from pathlib import Path
sys.path.insert(0, "model")
import charts, docs, fit, replay_charts
import numpy as np

out, path = Path(sys.argv[1]), Path(sys.argv[2])
recent = json.loads(fit.DOC_FIGURES.read_text())["report"]
p, c = fit.defaults()
s = fit.transcript(path)
_, ran, (full, default) = fit.as_run(s, p, None, fit.MODEL)
runs = {"sparkjoy": [ran], "default": [default], "full_window": [full]}
replay_charts.draw(out, [s], runs, "synth", recent)

scaled = copy.deepcopy(recent["as_ran"])
scaled["checks_usd"] *= 5
for arm in scaled["arms"].values():
    arm["usd"] *= 5
    arm["mid_turn_compactions"] *= 5
replay_charts.summary_chart(scaled, charts.THEMES["light"], out / "replay-summary-scaled.svg")

# Exercise docs.py's figure builders on the synthetic sessions.
s2 = fit.transcript(Path(sys.argv[3]))
S = [s, s2]
boot = [p, p]
BX = np.tile([fit.steady(p, c, b) for b in fit.CHART_BETAS], (2, 1))
cost, effectiveness = fit.grid(S, p, c, s.ttl)
cost_r, work_r = fit.grid(S, p, c, s.ttl, betas=(fit.BASE,), every=True)
BT = np.tile(fit.best(cost, effectiveness)[0], (2, 1))
docs.parameters(S, p, c, boot)
docs.steady_state(p, c, boot, BX)
docs.replayed(p, c, cost, effectiveness, cost_r, work_r, BT)
docs.pairs_of_starts(S, p, c, s.ttl, cost, effectiveness)
docs.idle_model(S, p, c, s.ttl, boot)
docs.windows(S, p, [np.array([0, 1]), np.array([1, 0])])
docs.mid_turn(S, p, c, s.ttl, cost, effectiveness)
"""


def run_script(tmp_path, code, *args):
    run = subprocess.run(
        [
            "uv",
            "run",
            "-q",
            "--no-project",
            "--with",
            "numpy",
            "--with",
            "matplotlib",
            "--with",
            "scipy",
            "python",
            "-c",
            code,
            *map(str, args),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=isolated(tmp_path),
    )
    assert run.returncode == 0, run.stderr
    assert "Warning" not in run.stderr, run.stderr


def test_charts_draw_produces_every_svg_with_plain_labels(tmp_path):
    """charts.draw renders every cost-model SVG in both themes with plain labels."""
    out = tmp_path / "charts"
    run_script(tmp_path, DRAW_CHARTS, out)
    expected = {
        f"model-{name}-{theme}.svg"
        for name in CHART_NAMES
        for theme in ("light", "dark")
    }
    assert {p.name for p in out.glob("*.svg")} == expected
    assert "Lowest cost per request" in (out / "model-cycles-light.svg").read_text()
    assert "lowest cost per request" in (out / "model-average-light.svg").read_text()


def test_replay_charts_and_docs_run_on_synthetic_session(tmp_path):
    """replay_charts.draw renders every replay SVG, summary_chart scales its x-ticks to cover
    larger dollar totals and compaction counts without clipping, and docs.py's figure builders
    run cleanly."""
    entries = [prompt("10:00:00Z", "work")]
    for i in range(16):
        size = 150_000 + i * 40_000
        entries.append(request(f"10:{i + 1:02d}:00Z", size - 40_000, 40_000))
    entries.extend(
        [
            line("10:17:00Z", "sparkjoy: Keeping context at 750k tokens: mid-task"),
            line("10:18:00Z", "sparkjoy: Compacting at 750k tokens: task done"),
            boundary("10:18:30Z"),
            compact_summary("10:18:30Z"),
            prompt("10:25:00Z", "next"),
        ]
    )
    for i in range(15):
        size = 140_000 + i * 20_000
        entries.append(request(f"10:{26 + i:02d}:00Z", size - 20_000, 20_000))
    # One gap over 5 minutes so docs.idle_model's 5-minute cache fit observes a lapse.
    entries.append(request("10:48:00Z", 420_000, 20_000))
    projects = transcript(tmp_path, entries, session="synth-session")
    transcript(
        tmp_path,
        [
            prompt("11:00:00Z", "short"),
            request("11:01:00Z", 120_000, 20_000),
            request("11:02:00Z", 140_000, 20_000),
        ],
        session="short-session",
    )
    session_path = projects / "project" / "synth-session.jsonl"
    short_path = projects / "project" / "short-session.jsonl"

    out = tmp_path / "replay"
    run_script(tmp_path, DRAW_REPLAY_AND_DOCS, out, session_path, short_path)
    for name in ("session", "work", "replay-summary"):
        for theme in ("light", "dark"):
            assert "<svg" in (out / f"{name}-{theme}.svg").read_text()

    scaled_svg = (out / "replay-summary-scaled.svg").read_text()
    assert "$100k" in scaled_svg
    assert "$20k" not in scaled_svg
    assert "3,750" in scaled_svg
    assert "4,000" in scaled_svg
