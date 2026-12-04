"""Checks that evals/question.ts asks a scratch copy's question, as
`evals/run.py --question-from <file>` passes it: `uvx pytest tests`."""

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).parents[1]
QUESTION = "This request comes from the sparkjoy plugin, not from the user"


def ask(path: Path, *args: str) -> str:
    return subprocess.run(
        ["bun", ROOT / "evals/question.ts", path, *args],
        input="reply",
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_a_scratch_copy_of_decision_ts_asks_its_own_question(tmp_path):
    variant = tmp_path / "variant.ts"
    source = (ROOT / "hooks/decision.ts").read_text()
    assert QUESTION in source
    variant.write_text(source.replace(QUESTION, "A VARIANT QUESTION."))
    assert "A VARIANT QUESTION." in ask(variant, "500000")
    assert json.loads(ask(variant, "0", "--bounds")) == json.loads(
        ask(ROOT / "hooks/register.ts", "0", "--bounds")
    )


def test_the_checkout_asks_the_committed_question():
    assert QUESTION in ask(ROOT / "hooks/register.ts", "500000")
    bounds = json.loads(ask(ROOT / "hooks/register.ts", "0", "--bounds"))
    assert bounds["turnEnd"] and bounds["idle"]
