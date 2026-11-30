---
name: running-tend
description: Project-specific instructions for tend workflows running on this repo.
---

## Running the checks locally

The repo has no `pyproject.toml`, so `uv run pytest` and `python -m pytest` both fail with pytest missing. That doesn't mean the tests can't run. Use the command CI's `report` job uses, from the repo root, where `bun` (which `docs/embed.py` needs) is already on PATH:

```bash
uvx pytest tests              # or: uvx pytest tests/test_report.py
```

The entry-point scripts under `model/` (`bug.py`, `calibrate.py`, `docs.py`, `report.py`, `sparkjoy_assets.py`) declare their dependencies inline (`# /// script`), so run them with `uv run --script model/<name>.py`. The rest (`fit.py`, `charts.py`, `context.py`, `replay_charts.py`) are modules those scripts import and declare nothing, so don't run them directly. For an ad hoc check that imports numpy or scipy, use `uv run --with numpy python -c '...'`, not the system `python3`.

The mod's tests (`tests/*.test.ts`) run under `claude plugin test`, which CI runs on Claude Code's `latest` and `stable` releases. The `claude` on the sandbox's PATH is the harness's own and can be older than both, in which case it fails to load the mod and almost every test errors. That says nothing about the change. Install a current release under `$TMPDIR` and run the tests with its binary:

```bash
mkdir -p "$TMPDIR/cc" && npm install --prefix "$TMPDIR/cc" --silent @anthropic-ai/claude-code@latest
"$TMPDIR/cc/node_modules/.bin/claude" plugin test
```
