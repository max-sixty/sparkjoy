"""Checks where evals/run.py finds the local Claude Code login, without sending a request:
`uvx pytest tests`. It needs uv."""

import hashlib
import json
import subprocess

from test_report import ROOT, isolated


def run_python(tmp_path, code, **env):
    """Runs `code` in Python with evals/run.py's dependencies, from the repo root, and returns
    what it prints."""
    return subprocess.run(
        [
            *("uv", "run", "--no-project", "--with-requirements", "evals/run.py"),
            *("python", "-c", code),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=isolated(tmp_path, HOME=str(tmp_path / "home"), **env),
        check=True,
    ).stdout.strip()


def test_the_login_file_comes_from_claude_config_dir(tmp_path):
    """With CLAUDE_CONFIG_DIR set, Claude Code keeps .credentials.json in that folder, so the
    run reads its token there rather than from ~/.claude."""
    config = tmp_path / "config"
    config.mkdir()
    login = {"claudeAiOauth": {"accessToken": "from-config-dir"}}
    (config / ".credentials.json").write_text(json.dumps(login))
    code = (
        "import sys; sys.path.insert(0, 'evals'); import run; "
        "run.sys.platform = 'linux'; print(run.credential()['authorization'])"
    )
    assert run_python(tmp_path, code, CLAUDE_CONFIG_DIR=str(config)) == (
        "Bearer from-config-dir"
    )


def test_the_keychain_item_is_named_for_claude_config_dir(tmp_path):
    """On macOS, Claude Code suffixes the keychain item's name with a hash of CLAUDE_CONFIG_DIR,
    and uses the plain name without it."""
    code = "import sys; sys.path.insert(0, 'evals'); import run; print(run.keychain_item())"
    folder = str(tmp_path / "config")
    digest = hashlib.sha256(folder.encode()).hexdigest()[:8]
    assert run_python(tmp_path, code, CLAUDE_CONFIG_DIR=folder) == (
        f"Claude Code-credentials-{digest}"
    )
    assert run_python(tmp_path, code) == "Claude Code-credentials"
