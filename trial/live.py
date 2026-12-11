"""Drives an interactive Claude Code with sparkjoy installed, against a fake API, in a pty."""
import json, os, re, sys, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pyte

sys.stdout.reconfigure(encoding="utf-8")
CFG, CLAUDE, WORK = sys.argv[1:4]
KEY = "sk-ant-api03-" + "x" * 73 + "fakefakefakefakefake"[:20]
seen = []

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def _json(self, o):
        b = json.dumps(o).encode()
        self.send_response(200); self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self._json({"data": []})
    def do_HEAD(self): self._json({})
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length", 0)))
        if "/v1/messages" not in self.path or "count_tokens" in self.path:
            return self._json({"input_tokens": 1000})
        r = json.loads(body)
        last = json.dumps(r["messages"][-1], ensure_ascii=False)
        if "from the sparkjoy plugin" in last:
            kind, text = "check", json.dumps({"next": "nothing", "beta": 0.1, "compact": True, "reason": "the β fix landed — naïve"}, ensure_ascii=False)
        elif "summary of the conversation" in last or "<summary>" in last:
            kind, text = "summary", "<summary>We discussed β.</summary>"
        else:
            kind, text = "turn", "Done: naïve β → 1."
        seen.append((kind, r["model"], r.get("max_tokens"), len(body)))
        u = {"input_tokens": 2, "cache_read_input_tokens": 500000 if kind != "x" else 0, "cache_creation_input_tokens": 3000,
             "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 3000}, "output_tokens": 1}
        if any(k == "summary" for k, *_ in seen[:-1]) and kind == "turn": u["cache_read_input_tokens"] = 30000
        m = {"id": "msg_" + uuid.uuid4().hex, "type": "message", "role": "assistant", "model": r["model"], "content": [], "stop_reason": None, "stop_sequence": None, "usage": u}
        if not r.get("stream"):
            return self._json({**m, "content": [{"type": "text", "text": text}], "stop_reason": "end_turn"})
        ev = [("message_start", {"message": m}), ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
              ("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": text}}), ("content_block_stop", {"index": 0}),
              ("message_delta", {"delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {**u, "output_tokens": 60}}), ("message_stop", {})]
        b = "".join(f"event: {n}\ndata: {json.dumps({'type': n, **d})}\n\n" for n, d in ev).encode()
        self.send_response(200); self.send_header("content-type", "text/event-stream")
        self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)

srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

path = os.path.join(CFG, ".claude.json") if os.environ.get("CLAUDE_CONFIG_DIR") else os.path.join(os.path.expanduser("~"), ".claude.json")
conf = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
for w in {WORK, WORK.replace("\\", "/")}:
    conf.setdefault("projects", {})[w] = {"hasTrustDialogAccepted": True, "allowedTools": []}
conf.update(hasCompletedOnboarding=True, lastOnboardingVersion="2.1.346", theme="dark", customApiKeyResponses={"approved": [KEY[-20:]], "rejected": []})
json.dump(conf, open(path, "w", encoding="utf-8"))

env = {k: v for k, v in os.environ.items() if not re.match(r"CLAUDE_(?!CONFIG_DIR)|CLAUDECODE|AI_AGENT|SPARKJOY|PYTHONUTF8", k)}
env.update(ANTHROPIC_API_KEY=KEY, ANTHROPIC_BASE_URL=f"http://127.0.0.1:{srv.server_port}", TERM="xterm-256color", DISABLE_AUTOUPDATER="1",
           CLAUDE_CODE_GIT_BASH_PATH=os.environ.get("CLAUDE_CODE_GIT_BASH_PATH", ""))
if not env["CLAUDE_CODE_GIT_BASH_PATH"]: del env["CLAUDE_CODE_GIT_BASH_PATH"]
ROWS, COLS = 50, 130
argv = [CLAUDE, "--model", "claude-opus-5-5"]
if os.name == "nt":
    from winpty import PtyProcess
    p = PtyProcess.spawn(argv, cwd=WORK, env=env, dimensions=(ROWS, COLS)); enc = lambda s: s
else:
    from ptyprocess import PtyProcess
    p = PtyProcess.spawn(argv, cwd=WORK, env=env, dimensions=(ROWS, COLS)); enc = lambda s: s.encode()
screen = pyte.Screen(COLS, ROWS); stream = pyte.Stream(screen)
import codecs
dec = codecs.getincrementaldecoder("utf-8")("replace")
def pump():
    while True:
        try: d = p.read(65536)
        except EOFError: return
        s = d if isinstance(d, str) else dec.decode(d)
        try: stream.feed(re.sub(r"\x1b\[[<>=?][0-9;]*[a-ln-z]", "", s))
        except Exception as e: print("feed", e)
threading.Thread(target=pump, daemon=True).start()
def shot(title):
    print(f"\n===== {title} =====")
    for l in screen.display:
        if l.strip(): print(l.rstrip())
    sys.stdout.flush()
def send(text, wait):
    p.write(enc(text)); time.sleep(1.0); p.write(enc("\r")); time.sleep(wait)
time.sleep(15); shot("start")
send("/sparkjoy", 5); shot("/sparkjoy")
send("naïve β please", 20); shot("after a turn at 500k")
send("again", 8); shot("after another turn")
send("/sparkjoy", 5); shot("/sparkjoy again")
send("/exit", 5)
print("\nrequests:", *seen, sep="\n  ")
if p.isalive(): p.terminate(force=True)
