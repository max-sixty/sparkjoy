"""Runs evals/build.py's checks on its inputs, before it reads any transcript: `uvx pytest
tests`. It needs uv."""

import subprocess

from test_report import ROOT, isolated


def test_unknown_case_stops(tmp_path):
    """A case id cases.json doesn't have stops the build with its name, rather than building
    nothing and succeeding."""
    run = subprocess.run(
        ["uv", "run", "--script", ROOT / "evals/build.py", "no-such-case"],
        capture_output=True,
        text=True,
        env=isolated(tmp_path),
    )
    assert run.returncode != 0
    assert "Unknown cases: ['no-such-case']" in run.stderr


def test_empty_terms_stops(tmp_path):
    """A private-terms file with no terms stops the build with a message, rather than failing in
    `max` or matching an empty pattern everywhere."""
    terms = tmp_path / "private-terms"
    terms.write_text("\n  \n")
    script = (
        "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import build;"
        " build.TERMS = Path(sys.argv[2]); build.private_spans('some text')"
    )
    uv = ("uv", "run", "--no-project", "--with", "numpy>=2.1")
    run = subprocess.run(
        [*uv, "python", "-c", script, ROOT / "evals", terms],
        capture_output=True,
        text=True,
        env=isolated(tmp_path),
    )
    assert run.returncode != 0
    assert "lists no terms" in run.stderr
