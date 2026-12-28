---
name: running-tend
description: Project-specific instructions for tend workflows running on this repo.
---

## Running the checks locally

The repo has no `pyproject.toml`, so `uv run pytest` and `python -m pytest` both fail with pytest missing. That doesn't mean the tests can't run. Use the command CI's `report` job uses, from the repo root, where `bun` (which `docs/embed.py` needs) is already on PATH:

```bash
uvx pytest tests              # or: uvx pytest tests/test_report.py
```

The entry-point scripts under `model/` (`bug.py`, `docs.py`, `report.py`, `sparkjoy_assets.py`) declare their dependencies inline (`# /// script`), so run them with `uv run --script model/<name>.py`. The rest (`fit.py`, `charts.py`, `context.py`, `harnesses.py`, `replay_charts.py`) are modules those scripts import and declare nothing, so don't run them directly. For an ad hoc check that imports numpy or scipy, use `uv run --with numpy python -c '...'`, not the system `python3`.

The mod's tests (`tests/*.test.ts`) run under `claude plugin test`, which CI runs on Claude Code's `latest` and `stable` releases and on 2.1.321, the oldest release sparkjoy supports. The `claude` on the sandbox's PATH is the harness's own. Where it is older than the release the mod's hooks need, it fails to load the mod and almost every test errors, which says nothing about the change. Then install a current release under `$TMPDIR` and run the tests with its binary:

```bash
mkdir -p "$TMPDIR/cc" && npm install --prefix "$TMPDIR/cc" --silent @anthropic-ai/claude-code@latest
"$TMPDIR/cc/node_modules/.bin/claude" plugin test
```

The Pi adapters' tests run as CI's `pi` job runs them: `pi/*.spec.ts` under bun, and the Pi Roam plugin's (`roam/test/`) under Node 26. `bun run build` type-checks the published entry points with `tsc`, which `bun test` doesn't, so run it too:

```bash
bun install && bun run build && bun run test
```

## Filing in other repositories

`max-sixty/tend` is a standing exception to asking first: file a defect in tend's runtime, workflows, or bundled skills directly in `max-sixty/tend`, without opening an issue here to ask permission. Before filing, check tend's `main` and its open and closed issues and PRs for the same defect; a fix merged but not yet released needs no issue, only a note on the thread that prompted the filing. Every other repository still follows the ask-first default.
