"""Runs a real Claude Code session with sparkjoy through a check, a compaction and a report:
`python3 tests/session.py [<branch>]`.

sparkjoy is installed from GitHub, as a user installs it, and an API on this machine answers the
session, so it costs nothing. It needs `claude`, `tmux` and `uv`."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KEY = "a-key-for-the-stand-in-api"
VERDICT = {"next": "nothing", "beta": 0.1, "compact": True, "reason": "all done"}
SUMMARY = "The user said hello."
turns = []


class API(BaseHTTPRequestHandler):
    """Answers sparkjoy's check with a verdict to compact, a compaction with a summary, and any
    other request as a turn. Each reports about 500k tokens of context."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if not self.path.startswith("/v1/messages") or "count_tokens" in self.path:
            return self.reply("application/json", "{}")
        last = json.dumps(request["messages"][-1])
        if "from the sparkjoy plugin" in last:
            text = json.dumps(VERDICT)
        elif "summary of the conversation" in last:
            text = f"<summary>{SUMMARY}</summary>"
        else:
            text = "Done."
            turns.append(json.dumps(request["messages"]))
        usage = {
            "input_tokens": 2,
            "cache_read_input_tokens": 500_000,
            "cache_creation_input_tokens": 3_000,
            "cache_creation": {"ephemeral_1h_input_tokens": 3_000},
            "output_tokens": 60,
        }
        message = {
            "id": f"msg_{time.time_ns()}",
            "type": "message",
            "role": "assistant",
            "model": request["model"],
            "content": [{"type": "text", "text": text}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": usage,
        }
        if not request.get("stream"):
            return self.reply("application/json", json.dumps(message))
        events = [
            {"type": "message_start", "message": {**message, "content": []}},
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": text},
            },
            {"type": "content_block_stop", "index": 0},
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": usage,
            },
            {"type": "message_stop"},
        ]
        self.reply(
            "text/event-stream",
            "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events),
        )

    def reply(self, kind, text):
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(text)))
        self.end_headers()
        self.wfile.write(text.encode())


def run(*command, env):
    return subprocess.run(
        command, env=env, check=True, stdout=subprocess.PIPE, text=True
    ).stdout


def main(root):
    branch = sys.argv[1] if len(sys.argv) > 1 else "main"
    api = ThreadingHTTPServer(("127.0.0.1", 0), API)
    threading.Thread(target=api.serve_forever, daemon=True).start()
    config, project = root / "config", root / "project"
    project.mkdir()
    env = {
        "PATH": os.environ["PATH"],
        "HOME": os.environ["HOME"],
        "TERM": "xterm-256color",
        "TMPDIR": str(root),
        "CLAUDE_CONFIG_DIR": str(config),
        "ANTHROPIC_API_KEY": KEY,
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{api.server_port}",
        "DISABLE_AUTOUPDATER": "1",
    }
    run(
        *["claude", "plugin", "install", "sparkjoy"],
        *["--marketplace", f"max-sixty/sparkjoy#{branch}"],
        env=env,
    )

    # What a user answers the first time they run Claude Code.
    state = config / ".claude.json"
    answered = {
        "hasCompletedOnboarding": True,
        "customApiKeyResponses": {"approved": [KEY[-20:]], "rejected": []},
        "projects": {str(project): {"hasTrustDialogAccepted": True}},
    }
    before = json.loads(state.read_text()) if state.exists() else {}
    state.write_text(json.dumps({**before, **answered}))

    data = config / "plugins/data/sparkjoy-sparkjoy"

    def logged(event, **fields):
        """The events of this kind in sparkjoy's log."""
        events = [
            json.loads(line)
            for file in data.glob("log/*/*.jsonl")
            for line in file.read_text().splitlines()
        ]
        return [e for e in events if {"event": event, **fields}.items() <= e.items()]

    def tmux(*command):
        server = ["tmux", "-u", "-f", "/dev/null", "-S", str(root / "tmux")]
        return run(*server, *command, env=env)

    def until(what, happened):
        for _ in range(120):
            if happened():
                print(f"ok: {what}", flush=True)
                return
            time.sleep(0.5)
        sys.exit(f"Never happened: {what}. The screen:\n{tmux('capture-pane', '-p')}")

    def send(text):
        tmux("send-keys", "-l", text)
        until(f"the prompt shows {text!r}", lambda: text in tmux("capture-pane", "-p"))
        tmux("send-keys", "Enter")

    tmux(
        # Keeps the screen to print if Claude Code exits.
        *["start-server", ";", "set-option", "-g", "remain-on-exit", "on", ";"],
        *["new-session", "-d", "-x", "130", "-y", "50", "-c", str(project)],
        *["claude", "--model", "claude-opus-5-5"],
    )
    try:
        until("sparkjoy starts with the session", lambda: logged("session.start"))
        send("Hello there")
        until("a check says to compact", lambda: logged("verdict", kind="Compacting"))
        until("the compaction ends", lambda: logged("compaction", phase="end"))
        send("Hello again")
        until(
            "the next turn starts from the summary",
            lambda: any("Hello again" in t and SUMMARY in t for t in turns),
        )
        until("that turn ends", lambda: len(logged("turn.complete")) == 2)
    finally:
        tmux("kill-server")

    (plugin,) = config.glob("plugins/cache/sparkjoy/sparkjoy/*")
    report = run(
        *["uv", "run", "--script", "--locked", str(plugin / "model/report.py")],
        *["--data", str(data), "--figures", "--draft"],
        env=env,
    )
    if '"compacted_sessions": 1' not in report:
        sys.exit(f"The report doesn't count the compaction:\n{report}")
    print("ok: the report counts the compaction")


with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    main(Path(folder).resolve())
