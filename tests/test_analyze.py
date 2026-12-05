"""Checks how evals/continuation/analyze.py counts the requests of the turn a
case continues: `uvx pytest tests`. It needs uv."""

import json
import subprocess

from test_report import ROOT, isolated


def user(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def reply(id):
    return {
        "type": "assistant",
        "message": {
            "id": id,
            "role": "assistant",
            "content": [{"type": "text", "text": "Done."}],
            "usage": {"input_tokens": 2, "output_tokens": 5},
        },
    }


def turn_requests(tmp_path, entries):
    """analyze.turn_requests over a case at line 0 followed by `entries`. pilot
    is stubbed, since importing it builds Claude Code's compaction prompt from
    the installed binary."""
    code = """
import json, sys, types
sys.path[:0] = ["model", "evals", "evals/continuation"]
sys.modules["pilot"] = types.ModuleType("pilot")
import analyze
print(analyze.turn_requests({"line": 0, "entries": json.loads(sys.argv[1])}))
"""
    run = subprocess.run(
        [
            *("uv", "run", "-q", "--no-project", "--with", "numpy"),
            *("python", "-c", code, json.dumps([{}, *entries])),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=isolated(tmp_path),
        check=True,
    )
    return int(run.stdout)


def test_a_turn_the_user_starts_ends_at_their_next_message(tmp_path):
    entries = [user("Fix it."), reply("a"), reply("a"), reply("b"), user("Next.")]
    assert turn_requests(tmp_path, [*entries, reply("c")]) == 2


def test_a_turn_a_task_notification_starts_ends_at_the_users_next_message(
    tmp_path,
):
    """A -wait case's next turn starts with a notification, not a message the
    user typed, so the user's first message ends it."""
    entries = [
        user("<task-notification>The build finished.</task-notification>"),
        reply("a"),
        reply("b"),
        user("Now deploy it."),
        reply("c"),
        reply("d"),
        reply("e"),
        user("Thanks."),
    ]
    assert turn_requests(tmp_path, entries) == 2
