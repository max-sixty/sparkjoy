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
