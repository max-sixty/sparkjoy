"""Checks that the README's copies of docs/cost-model.md, the plugin's question, and CI's
oldest Claude Code release are current: `uvx pytest tests`."""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_readme_holds_the_cost_model_and_question_as_written():
    result = subprocess.run([sys.executable, ROOT / "docs/embed.py", "--check"])
    assert result.returncode == 0, (
        "run `python3 docs/embed.py` after editing docs/cost-model.md or question() in hooks/decision.ts"
    )


def test_readme_names_the_oldest_claude_code_release_ci_tests():
    ci = (ROOT / ".github/workflows/ci.yaml").read_text()
    matrix = re.search(r"^\s*release:\s*\[([^\]]+)\]", ci, flags=re.M)
    assert matrix, "expected a release matrix in .github/workflows/ci.yaml"
    pinned = re.findall(r"\d+\.\d+\.\d+", matrix[1])
    assert len(pinned) == 1, (
        f"expected one pinned Claude Code release in CI, got {pinned}"
    )

    readme = (ROOT / "README.md").read_text()
    floor = re.search(r"requires Claude Code (\d+\.\d+\.\d+) or later", readme)
    assert floor, "expected minimum Claude Code release in README.md"
    assert floor[1] == pinned[0], (
        f"README.md requires Claude Code {floor[1]}, but CI pins {pinned[0]}"
    )
