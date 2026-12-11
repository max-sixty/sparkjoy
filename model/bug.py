#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy>=2.1"]
# ///
"""Drafts a bug report on sparkjoy from one session's transcript.

    uv run --script --locked model/bug.py --data <sparkjoy's data folder> <session id>

Its dependencies are locked in bug.py.lock, which `uv lock --script model/bug.py` updates.

It prints the draft, in Markdown, and then where to file it: the model that edits the
draft reads it there, since the skill that runs it can't read files outside the user's
project without asking. The draft has a section for the user's account of what went
wrong and one for sparkjoy's settings, which the model fills in, and then the evidence:
the releases of sparkjoy and Claude Code, the last lines sparkjoy wrote in the session,
each beside the session's requests before and after it, and the session's compactions.
It quotes nothing of the conversation but sparkjoy's lines, whose reasons describe the
work, and gives only counts of tokens for the requests.
"""

import argparse
import html
import json
import platform
import sys
from datetime import datetime
from pathlib import Path

import fit
import numpy as np
from report import duration, tokens, when

ROOT = Path(__file__).resolve().parents[1]
LINES = 20  # the most recent lines of sparkjoy's the draft quotes
TTL = {3600: "one-hour", 300: "five-minute"}


def request(s, j, t):
    """The session's `j`th request, beside a line written at `t`."""
    if not 0 <= j < len(s.t):
        return "none"
    side = "earlier" if s.t[j] <= t else "later"
    return f"{duration(abs(s.t[j] - t))} {side}: {tokens(s.size[j])}, {tokens(s.read[j])} read from the cache"


def draft(s):
    """The bug report's Markdown, with placeholders for what only the user and the model know,
    and the evidence from the session `s`, None where its transcript is missing or holds no more
    than one request."""
    head = [
        "## What happened",
        "",
        "_What the user saw and expected, and which of the lines below it concerns._",
        "",
        "## Settings",
        "",
        "_What `/sparkjoy` says._",
        "",
        "## Evidence",
        "",
    ]
    if s is None:
        return "\n".join(
            [
                *head,
                f"sparkjoy {ROOT.name}, {platform.platform(terse=True)}. No transcript evidence "
                "was available.",
                "",
                "Drafted with `/sparkjoy bug`.",
                "",
            ]
        )
    shown = s.lines[-LINES:]
    zone = datetime.fromtimestamp(shown[0][0] if shown else s.t[-1]).astimezone()
    rows = []
    for t, text in shown:
        # The last request before the line.
        j = int(np.searchsorted(s.t, t, side="right")) - 1
        # A table cell is one line of Markdown, which renders HTML: a model's reply can hold
        # several lines, a pipe ends the cell, and a tag would vanish.
        cell = html.escape(text, quote=False).replace("|", r"\|").replace("\n", "<br>")
        rows.append(
            f"| {when(t)} | {cell} | {request(s, j, t)} | {request(s, j + 1, t)} |"
        )
    since = shown[0][0] if shown else -np.inf
    compactions = [
        f"| {when(t)} | {by} | {tokens(before) if before else 'unknown'} |"
        for t, by, before in s.compactions
        if t >= since
    ]
    return "\n".join(
        [
            *head,
            f"sparkjoy {ROOT.name}, Claude Code {s.version}, {platform.platform(terse=True)}. "
            f"The session ran on {s.model}, with a {TTL[s.ttl]} prompt cache.",
            "",
            f"The session's last {len(shown)} lines from sparkjoy, in local time ({zone:%Z}), each with "
            "the session's request that started before it and the one after it: how far from the "
            "line it started, its context, and how much of that it read from the prompt cache.",
            "",
            "| Time | Line | Request before | Request after |",
            "| --- | --- | --- | --- |",
            *rows,
            "",
            *(
                [
                    "Compactions since the first of those lines:",
                    "",
                    "| Time | By | Context before |",
                    "| --- | --- | --- |",
                    *compactions,
                    "",
                ]
                if compactions
                else []
            ),
            "Drafted with `/sparkjoy bug`.",
            "",
        ]
    )


def main():
    # Before Python 3.15, a pipe on Windows takes the system's code page, which has no β.
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("session", help="the session's id")
    fit.projects_arg(ap)
    ap.add_argument(
        "--data",
        type=Path,
        default=fit.DATA,
        help="sparkjoy's data folder, which holds its log (default: %(default)s)",
    )
    a = ap.parse_args()
    # A transcript can be missing, as where Claude Code keeps none.
    paths = list(a.projects.glob(f"*/{a.session}.jsonl"))
    manifest = json.loads(
        (ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8")
    )
    print(draft(fit.transcript(paths[0], data=a.data) if paths else None))
    print(f"File it at {manifest['repository']}/issues/new")


if __name__ == "__main__":
    main()
