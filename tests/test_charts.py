"""Draws the cost-model and replay charts and exercises docs.py and context.py in CI without local
transcripts: `uvx pytest tests`. It needs uv."""

import hashlib
import json
import subprocess
import xml.etree.ElementTree as ET

import pytest
from test_report import (
    DAY,
    ROOT,
    _turn,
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


def run_script(tmp_path, code, *args, **env_extra):
    run = subprocess.run(
        [
            "uv",
            "run",
            "-q",
            "--no-project",
            "--with",
            "numpy",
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
        env=isolated(tmp_path, **env_extra),
    )
    assert run.returncode == 0, run.stderr
    assert "Warning" not in run.stderr, run.stderr
    return run.stdout


def _point_in_polygon(px, py, pts):
    """Ray-casting check for whether `(px, py)` lies strictly inside the polygon `pts`."""
    inside = False
    for (x1, y1), (x2, y2) in zip(pts, [*pts[1:], pts[0]], strict=True):
        if (y1 > py) != (y2 > py) and px < (x2 - x1) * (py - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _halos_over_fills(svg_text):
    """Return every `.halo` text label whose span hits a filled `<polygon>` (where the
    page-coloured halo would paint a visible outline over the fill)."""
    ns = "{http://www.w3.org/2000/svg}"
    root = ET.fromstring(svg_text)
    polygons = [
        [tuple(map(float, pair.split(","))) for pair in el.attrib["points"].split()]
        for el in root.iter(f"{ns}polygon")
        if el.attrib.get("fill") not in (None, "none")
    ]
    hits = []
    for el in root.iter(f"{ns}text"):
        if "halo" not in el.attrib.get("class", "").split():
            continue
        label = "".join(el.itertext()).strip()
        x, y = float(el.attrib["x"]), float(el.attrib["y"]) - 5.0
        w = max(len(label) * 7.0, 10.0)
        anchor = el.attrib.get("text-anchor", "start")
        x0 = x - w if anchor == "end" else x - w / 2 if anchor == "middle" else x
        xs = (x0, x0 + w / 2, x0 + w)
        if any(_point_in_polygon(px, y, poly) for poly in polygons for px in xs):
            hits.append(label)
    return hits


def test_charts_draw_produces_every_svg_with_plain_labels(tmp_path):
    """charts.draw renders every cost-model SVG in both themes with plain labels and no
    page-colour halos painted over filled areas."""
    out = tmp_path / "charts"
    run_script(tmp_path, DRAW_CHARTS, out)
    expected = {
        f"model-{name}-{theme}.svg"
        for name in CHART_NAMES
        for theme in ("light", "dark")
    }
    assert {p.name for p in out.glob("*.svg")} == expected
    assert "Lowest cost per request" in (out / "model-cycles-light.svg").read_text()
    assert "lowest:" in (out / "model-average-light.svg").read_text()
    for path in sorted(out.glob("*-light.svg")):
        assert _halos_over_fills(path.read_text()) == [], path.name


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


MEASURE_CONTEXT = """
import json, sys
from pathlib import Path
sys.path.insert(0, "model")
import context, fit

s = fit.transcript(Path(sys.argv[1]))
c = fit.prices(fit.MODEL, s.ttl)
p = fit.measure([s], s.ttl, c)
parts = context.measure([s], p)
print(json.dumps(fit.jsonable(parts)))
"""


def _digest(message):
    return hashlib.sha256(
        json.dumps(
            message, separators=(",", ":"), sort_keys=True, ensure_ascii=False
        ).encode()
    ).hexdigest()


def _msg_chars(message):
    """Characters in a message's text and tool_result blocks (4 chars per synthetic token)."""
    content = message["content"]
    if isinstance(content, str):
        return len(content)
    return sum(
        len(b.get("text") or "")
        if b.get("type") == "text"
        else len(b.get("content") or "")
        if b.get("type") == "tool_result"
        else 0
        for b in content
    )


def _with_api_requests(entries, shape_after=()):
    """Annotate synthetic transcript entries with `api-request-shape` and `api-request` records,
    turn each compaction summary into an `api-request-blob`, and derive each request's token usage
    from its messages at 4 characters per token so `context.measure` recovers closed-form ratios
    and attributions."""
    prompt_read = 20_000
    out = [
        {
            "type": "api-request-shape",
            "shapeHash": name,
            "shape": {
                "system": [{"text": "a" * 400}, {"text": "b" * 400}, {"text": text}]
            },
        }
        for name, text in (("sh1", "c" * 1_000), ("sh2", "d" * 2_000))
    ]
    base, keep, msg_count, tail = None, 0, 0, []
    compactions, req_n = 0, 0
    shape = "sh1"
    prev_size, prev_out, pending_chars = 0, 0, 0
    for e in entries:
        if e.get("subtype") == "compact_boundary":
            compactions += 1
            base, keep, msg_count, tail = None, 0, 0, []
            pending_chars = 0
            if compactions in shape_after:
                shape = "sh2"
            out.append(e)
        elif e.get("type") == "api-request-blob":
            tail.append(e["hash"])
            pending_chars += _msg_chars(e["message"])
            out.append(e)
        elif e.get("type") == "user":
            msg = {"role": "user", "content": e["message"]["content"]}
            if e.get("isCompactSummary"):
                out.append(
                    {
                        "type": "api-request-blob",
                        "hash": "blob-summary",
                        "message": msg,
                    }
                )
                tail.append("blob-summary")
            else:
                tail.append(_digest(msg))
            pending_chars += _msg_chars(msg)
            out.append(e)
        elif e.get("type") == "assistant":
            req_id = f"req_{req_n}"
            req_n += 1
            out.append(
                {
                    "type": "api-request",
                    "id": req_id,
                    "shapeHash": shape,
                    "base": base,
                    "keep": keep,
                    "tail": tail,
                }
            )
            # First request after a compaction (or session start) writes its messages at 4 chars/tok
            # plus the changed session block on sh2; later requests grow by prev_out + new chars/4.
            msg_tokens = pending_chars / 4
            if base is None:
                extra = 500 if shape == "sh2" else 0
                read_tok, write_tok = prompt_read - extra, msg_tokens + extra
            else:
                read_tok, write_tok = prev_size, prev_out + msg_tokens
            usage = {
                **e["message"]["usage"],
                "input_tokens": 0,
                "cache_read_input_tokens": read_tok,
                "cache_creation_input_tokens": write_tok,
                "cache_creation": {"ephemeral_1h_input_tokens": write_tok},
            }
            entry = {
                **e,
                "requestRef": req_id,
                "message": {**e["message"], "usage": usage},
            }
            out.append(entry)
            prev_size = read_tok + write_tok
            prev_out = usage["output_tokens"]
            pending_chars = 0
            msg_count += len(tail)
            base, keep = req_id, msg_count
            tail = [_digest({"role": "assistant", "content": e["message"]["content"]})]
        else:
            out.append(e)
    return out


def _read_turn(minute, step, file_path):
    """A 20-request turn that reads `file_path` on every tool step, adding `step * 4` characters of
    file text per step."""
    first, *steps, last = _turn(minute, 100_000, step)
    out = [first]
    for i, req in enumerate(steps):
        tid = f"tool_{minute}_{i}"
        req["message"]["content"] = [
            {
                "type": "tool_use",
                "id": tid,
                "name": "Read",
                "input": {"file_path": file_path},
            }
        ]
        result = {
            "type": "tool_result",
            "tool_use_id": tid,
            "content": "x" * (step * 4),
        }
        out.extend([req, prompt(req["timestamp"][len(DAY) :], [result])])
    out.append(last)
    return out


def test_context_measure_runs_on_synthetic_transcript(tmp_path):
    """`context.measure` recovers the planted 4 chars/token ratios, attributes post-compaction
    writes (instructions with CLAUDE_CONFIG_DIR, tag-stripped system-role skill blob, summary blob,
    and shape-changed system prompt), and decomposes E into exact per-source tokens."""
    config = tmp_path / "config"
    home = tmp_path / "home"
    user_md = "U" * 800
    proj_md = "P" * 1_200
    rendered_instructions = f"<system-reminder>\n{user_md}{proj_md}\n</system-reminder>"
    skill_body = "S" * 1_600
    summary_tokens = len(compact_summary("10:02:05Z")["message"]["content"]) / 4

    entries = [
        # Turn 0 (session start) and Turn 1 (20-request turn after a turn end, reading a.py).
        prompt("10:00:00Z", "start"),
        request("10:00:05Z", 0, 0),
        *_read_turn(1, 1_000, "/repo/a.py"),
        # Compaction 1 (cached, sh1): instructions + tag-stripped skill blob + 20-request turn.
        boundary("10:02:00Z"),
        {
            "type": "attachment",
            "isSidechain": False,
            "attachment": {
                "type": "instructions",
                "files": [
                    {"path": str(config / "CLAUDE.md"), "content": user_md},
                    # ~/.claude/CLAUDE.md counts as Project when CLAUDE_CONFIG_DIR is set.
                    {"path": str(home / ".claude" / "CLAUDE.md"), "content": proj_md},
                ],
            },
            "rendered": [{"content": rendered_instructions}],
        },
        {
            "type": "attachment",
            "isSidechain": False,
            "attachment": {"type": "invoked_skills"},
            "rendered": [
                {"content": f"<system-reminder>\n{skill_body}\n</system-reminder>"}
            ],
        },
        {
            "type": "api-request-blob",
            "hash": "blob-skill",
            "message": {
                "role": "system",
                "content": [{"type": "text", "text": skill_body}],
            },
        },
        compact_summary("10:02:05Z"),
        prompt("10:02:06Z", rendered_instructions),
        *_read_turn(3, 3_000, "/repo/a.py"),
        # Compaction 2 (cached, sh1) so LOO and bootstrap have >= 2 cached compactions.
        boundary("10:04:00Z"),
        compact_summary("10:04:05Z"),
        prompt("10:04:10Z", "another task" + "z" * 400),
        request("10:04:15Z", 0, 0),
        # Compaction 3 (shape changes to sh2) to exercise the changed_or_lapsed path.
        boundary("10:05:00Z"),
        compact_summary("10:05:05Z"),
        prompt("10:05:10Z", "after shape change"),
        request("10:05:15Z", 0, 0),
        # One >1h gap before a normal request so fit.measure observes a cache lapse.
        prompt("12:06:00Z", "later"),
        request("12:06:05Z", 0, 0),
    ]
    projects = transcript(
        tmp_path,
        _with_api_requests(entries, shape_after=(3,)),
        session="ctx-session",
    )
    session_path = projects / "project" / "ctx-session.jsonl"

    parts = json.loads(
        run_script(
            tmp_path,
            MEASURE_CONTEXT,
            session_path,
            CLAUDE_CONFIG_DIR=str(config),
            HOME=str(home),
        )
    )
    assert parts["compactions"] == 3
    assert parts["first_request_ratios"]["compactions"] == 2
    assert parts["first_request_ratios"]["characters_per_token"][
        "prose"
    ] == pytest.approx(4.0)
    assert parts["first_request_ratios"]["median_abs_relative_error"] == pytest.approx(
        0.0, abs=1e-6
    )
    assert parts["checks"]["cached"]["remainder_p90_abs"] == pytest.approx(
        0.0, abs=1e-6
    )
    assert parts["checks"]["changed_or_lapsed"]["compactions"] == 1
    assert parts["checks"]["changed_or_lapsed"]["remainder_median"] == pytest.approx(
        500.0
    )
    assert parts["checks"]["changed_or_lapsed"][
        "session_block_median"
    ] == pytest.approx(500.0)

    first_means = {
        k: v["mean"]["value"]
        for k, v in parts["first_request"].items()
        if abs(v["mean"]["value"]) > 1e-6
    }
    assert first_means == pytest.approx(
        {
            "summary": summary_tokens,
            "skill_bodies": 400 / 3,
            "user_claude_md": 200 / 3,
            "project_instructions": 300 / 3,
            "instructions_wrapper": 37 / 4 / 3,
            "next_message": (4 + 412 + 18) / 4 / 3,
            "system_prompt": 500 / 3,
        }
    )

    assert parts["growth_ratios"]["characters_per_token"]["file_text"] == pytest.approx(
        4.0
    )
    assert parts["growth_ratios"]["response_tokens_per_output_token"] == pytest.approx(
        1.0
    )
    assert parts["growth_ratios"]["median_abs_error"] == pytest.approx(0.0, abs=1e-6)

    e_nonzero = {
        f"{k} {col}": val
        for k, row in parts["E"].items()
        for col, val in (
            ("after_compaction", row["after_compaction"]),
            ("after_turn_end", row["after_turn_end"]),
            ("difference", row["difference"]["value"]),
        )
        if abs(val) > 1e-6
    }
    assert e_nonzero == pytest.approx(
        {
            "response_before after_compaction": 9_500.0,
            "response_before after_turn_end": 9_500.0,
            "read_across_compaction after_compaction": 3_000.0,
            "read_across_compaction difference": 3_000.0,
            "read_since_compaction after_compaction": 54_000.0,
            "read_since_compaction after_turn_end": 18_000.0,
            "read_since_compaction difference": 36_000.0,
            "read_new_file after_turn_end": 1_000.0,
            "read_new_file difference": -1_000.0,
        }
    )
