"""Continues an eval case's next turn once from the full context and once from
a compaction at the case, to measure what compacting there costs the work
that follows. A pilot for checking the β sparkjoy asks for (docs/cost-model.md).

    uv run --with numpy python evals/continuation/pilot.py CASE [--full N] [--summaries N] [--each N] [--real N]
    uv run --with numpy python evals/continuation/judge.py CASE --seed S
    uv run --with numpy python evals/continuation/analyze.py CASE ...

The compaction is rebuilt as Claude Code 2.1.336 runs one at a turn end. Its
request is the messages before the turn's reply, then Claude Code's own
compaction prompt (compaction_prompt.py). From the summary it builds the first
request after a compaction: the summary, the reply kept verbatim, the
instruction reminders, the next turn's input, then a system message with the
five files read last, the skills used so far and the session's listings. At
the one case whose session really compacted there, the rebuilt context came
within 3% of the real one's size. Where the session compacted at the case,
the real first request after it runs as a third arm (`real-compacted`).

Both arms get the message that started the real next turn. A tool call is
answered with the real session's result where the real continuation made the
same call, or ran the same command within a compound one, and otherwise with
an error that asks for a plan in place of the call (PROBE). So a run shows its
first moves and its plan, not the turn's outcome.

Results, and a ledger of what each request cost, go to .tmp/continuation/,
since they hold the session's content.
"""

import argparse
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "model"))
sys.path.insert(0, str(ROOT / "evals"))
sys.path.insert(0, str(HERE))
import build  # noqa: E402
import compaction_prompt  # noqa: E402
import fit  # noqa: E402
import run  # noqa: E402

OUT = ROOT / ".tmp/continuation"
LEDGER = OUT / "ledger.jsonl"
BUDGET = 58.0
PROMPT = compaction_prompt.prompt()
PROBE = (
    "Tools are unavailable in this replay, so this call was not run. Don't call "
    "tools again. Instead, reply with what you would do from here, as concretely "
    "as you can: the steps in order; the files, functions, commands or pages each "
    "involves; the decisions and constraints that bear on them; and what you would "
    "need to look up first, and why. Where the user asked a question or made a "
    "claim, answer it as you would."
)
MAX_REQUESTS = 5
CACHE = {"type": "ephemeral", "ttl": "1h"}
lock = threading.Lock()


# ---------------------------------------------------------------- the ledger


def spent() -> float:
    if not LEDGER.exists():
        return 0.0
    return sum(json.loads(x)["cost"] for x in LEDGER.open())


def charge(case: str, what: str, usage: dict, model: str) -> float:
    cost = run.cost_of(
        {
            k: usage.get(k) or 0
            for k in (
                "input_tokens",
                "output_tokens",
                "cache_read_input_tokens",
                "cache_creation_input_tokens",
            )
        },
        model,
    )
    with lock:
        OUT.mkdir(exist_ok=True)
        with LEDGER.open("a") as f:
            f.write(
                json.dumps(
                    {"case": case, "what": what, "cost": round(cost, 4), "usage": usage}
                )
                + "\n"
            )
    return cost


def send(case: str, what: str, body: dict, headers: dict, model: str):
    if spent() > BUDGET:
        raise SystemExit(f"over budget: ${spent():.2f}")
    for attempt in range(3):
        try:
            blocks, stop, usage = run.stream(body, headers)
            break
        except (RuntimeError, OSError) as error:
            print(f"  {case} {what}: {error}; retrying", flush=True)
            if attempt == 2 or "400" in str(error)[:4]:
                raise
            time.sleep(20)
    cost = charge(case, what, usage, model)
    context = sum(
        usage.get(k) or 0
        for k in (
            "input_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
        )
    )
    print(
        f"  {case} {what}: {context // 1000}k context, read {usage.get('cache_read_input_tokens', 0) // 1000}k, "
        f"wrote {usage.get('cache_creation_input_tokens', 0) // 1000}k, out {usage.get('output_tokens')}, ${cost:.2f} (total ${spent():.2f})",
        flush=True,
    )
    return blocks, stop, usage


# ---------------------------------------------------------------- the case


def blocks_of(message: dict) -> list[dict]:
    c = message["content"]
    return [{"type": "text", "text": c}] if isinstance(c, str) else list(c)


def recorded(entries: list[dict], at: int, requests, messages) -> dict:
    """The request recorded at transcript line `at`, as fork_request rebuilds one."""
    shapes = {
        e["shapeHash"]: e["shape"]
        for e in entries
        if e.get("type") == "api-request-shape"
    }
    r = entries[at]
    shape = shapes[r["shapeHash"]]
    return build.uncached(
        {
            "version": r["version"],
            "params": r["params"],
            "system": shape["system"],
            "tools": shape["tools"],
            "messages": messages(r["id"]),
        }
    )


def load(case_id: str) -> dict:
    cases = {c["id"]: c for c in json.loads((ROOT / "evals/cases.json").read_text())}
    case = cases[case_id]
    sid, line = case["source"]["session"], case["source"]["line"]
    path = next(fit.PROJECTS.glob(f"*/{sid}.jsonl"))
    entries = [json.loads(x) for x in path.open()]
    fork = build.fork_request(entries[: line + 1])
    requests, messages = fit.request_messages(entries)
    nxt = next(
        i
        for i in range(line + 1, len(entries))
        if entries[i].get("type") == "api-request"
    )
    after = recorded(entries, nxt, requests, messages)
    n = len(fork["messages"])
    prefix = after["messages"][:n] == fork["messages"]
    real_compacted = None
    if prefix:
        next_input = after["messages"][n:]
    else:
        # The session compacted at the case: the first request after it is the
        # real compacted continuation, and the next turn's input is what follows
        # the instruction reminders in its user message.
        real_compacted = after
        user = next(
            m
            for m in after["messages"]
            if m["role"] == "user" and m is not after["messages"][0]
        )
        kept = [
            b
            for b in blocks_of(user)
            if not (b.get("text") or "").startswith("<system-reminder>")
            and "/compact" not in (b.get("text") or "")
            and "Compacted (ctrl+o" not in (b.get("text") or "")
        ]
        # The /compact command's caveat goes with it, leaving two caveats in a row.
        kept = [
            b
            for i, b in enumerate(kept)
            if not (
                (b.get("text") or "").startswith("<local-command-caveat>")
                and i + 1 < len(kept)
                and (kept[i + 1].get("text") or "").startswith("<local-command-caveat>")
            )
        ]
        # The turn's own attachments, such as a hook's delivery, close the
        # reattachments' system message, from the output style's note on.
        system = next(m for m in after["messages"][::-1] if m["role"] == "system")
        text = next(b["text"] for b in system["content"] if b.get("type") == "text")
        tail = text[text.rindex("\n\nConcise output style is active") + 2 :]
        next_input = [
            {"role": "user", "content": kept},
            {"role": "system", "content": [{"type": "text", "text": tail}]},
        ]
    return {
        "case": case,
        "path": str(path),
        "entries": entries,
        "line": line,
        "next_line": nxt,
        "fork": fork,
        "next_input": next_input,
        "real_compacted": real_compacted,
    }


def real_calls(c: dict, span: int = 120) -> dict:
    """The real continuation's tool calls by `key`, each with its result and
    the text blocks that came with it, such as a skill's body after a Skill
    call."""
    entries, line = c["entries"], c["line"]
    calls, results, last = {}, {}, None
    for e in entries[line + 1 :]:
        if e.get("isSidechain"):
            continue
        content = (e.get("message") or {}).get("content")
        if e.get("type") == "assistant":
            last = None
            for b in content or []:
                if b["type"] == "tool_use":
                    calls[b["id"]] = b
        elif e.get("type") == "user" and isinstance(content, list):
            for b in content:
                if b.get("type") == "tool_result" and b["tool_use_id"] in calls:
                    last = key(calls[b["tool_use_id"]])
                    results[last] = {"content": b.get("content"), "with": []}
                elif (
                    b.get("type") == "text"
                    and last is not None
                    and b["text"].startswith("Base directory for this skill:")
                ):
                    results[last]["with"].append({"type": "text", "text": b["text"]})
        if len(calls) >= span:
            break
    return results


def parts(call: dict) -> list[dict]:
    """A Bash call's commands one by one, split at `;`, `&&` and `||` outside
    quotes and heredocs, each as a call of its own; any other call alone."""
    command = (call.get("input") or {}).get("command")
    if call["name"] != "Bash" or not command or "<<" in command:
        return [call]
    pieces, quote, start, i = [], None, 0, 0
    while i < len(command):
        ch = command[i]
        if quote:
            quote = None if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == ";" or command.startswith(("&&", "||"), i):
            pieces.append(command[start:i])
            i += 1 if ch == ";" else 2
            start = i
            continue
        i += 1
    pieces.append(command[start:])
    return [
        {"name": "Bash", "input": {"command": p.strip()}} for p in pieces if p.strip()
    ]


def replayed(call: dict, replay: dict) -> dict | None:
    """The real result for `call`: its own where the real session made the
    same call, or else, for a compound command, the real results of the parts
    it shares with the real session, with a line on the rest."""
    whole = replay.get(key(call))
    if whole is not None or call["name"] != "Bash":
        return whole
    found, missing = [], []
    for p in parts(call):
        r = replay.get(key(p))
        if r is not None and isinstance(r["content"], str):
            found.append(f"$ {p['input']['command']}\n{r['content']}")
        else:
            missing.append(p["input"]["command"])
    if not found:
        return None
    note = (
        "\n\n[Not run in this replay, which has only the real session's results: "
        + "; ".join(missing)
        + "]"
        if missing
        else ""
    )
    return {"content": "\n\n".join(found) + note, "with": []}


def key(call: dict) -> str:
    inp = {
        k: v
        for k, v in (call.get("input") or {}).items()
        if k not in ("description", "timeout")
    }
    if call["name"] == "Bash":
        m = re.fullmatch(r"\s*cat\s+(\S+)\s*", inp.get("command", ""))
        if m:
            return json.dumps(["Read", m[1]])
    if call["name"] == "Read" and set(inp) == {"file_path"}:
        return json.dumps(["Read", inp["file_path"]])
    return json.dumps([call["name"], inp], sort_keys=True)


# ---------------------------------------------------------------- requests


def marked(message: dict) -> dict:
    """`message` with a cache breakpoint on its last block that can carry one."""
    blocks = blocks_of(message)
    for i in range(len(blocks) - 1, -1, -1):
        if blocks[i].get("type") in ("text", "tool_result", "tool_use", "image"):
            blocks[i] = blocks[i] | {"cache_control": CACHE}
            return message | {"content": blocks}
    return message


def body_of(fork: dict, messages: list[dict], marks: list[int]) -> dict:
    system = [*fork["system"]]
    system[-1] = system[-1] | {"cache_control": CACHE}
    messages = [marked(m) if i in marks else m for i, m in enumerate(messages)]
    params = {k: v for k, v in fork["params"].items() if k != "betas"}
    return params | {
        "system": system,
        "tools": fork["tools"],
        "messages": messages,
        "stream": True,
    }


def split_of(fork: dict) -> int:
    """The last message before the reply that isn't a system message: the
    API takes a system message only before an assistant message or at the
    end, so those between it and the reply go into the prompt's message."""
    i = len(fork["messages"]) - 2
    while fork["messages"][i]["role"] == "system":
        i -= 1
    return i


def compaction_body(fork: dict) -> dict:
    split = split_of(fork)
    moved = [
        b
        for m in fork["messages"][split + 1 : -1]
        for b in blocks_of(m)
        if b.get("type") == "text"
    ]
    return body_of(
        fork,
        [
            *fork["messages"][: split + 1],
            {"role": "user", "content": [*moved, {"type": "text", "text": PROMPT}]},
        ],
        [split],
    )


def formatted(text: str) -> str:
    """The summary as Claude Code keeps it (IHa): the analysis out, and the
    summary block as `Summary:` and its content."""
    a = re.search(r"<analysis>.*?</analysis>", text, re.S)
    if a and "<summary>" not in text[: a.start()]:
        text = text[: a.start()] + text[a.end() :]
    s = re.search(r"<summary>(.*?)</summary>", text, re.S)
    if s:
        text = f"{text[: s.start()]}Summary:\n{s[1].strip()}{text[s.end() :]}"
    return re.sub(r"\n\n+", "\n\n", text).strip()


def summary_message(text: str, c: dict) -> str:
    used = sorted(
        {
            b["name"]
            for m in c["fork"]["messages"]
            if m["role"] == "assistant"
            for b in blocks_of(m)
            if b.get("type") == "tool_use"
        }
    )
    body = formatted(text)
    assert body.startswith("Summary:"), body[:200]
    return (
        "This session is being continued from a previous conversation that ran out of context. "
        "The summary below covers the earlier portion of the conversation.\n\n"
        f"<system-reminder>\n<tools-used-before-summary>{', '.join(used)}</tools-used-before-summary>\n</system-reminder>\n"
        f"{body}\n\n"
        "If you need specific details from before compaction (like exact code snippets, error messages, "
        f"or content you generated), read the full transcript at: {c['path']}\n"
        "Continue the conversation from where it left off without asking the user any further questions. "
        "Resume directly — do not acknowledge the summary, do not recap what was happening, do not preface "
        'with "I\'ll continue" or similar. Pick up the last task as if the break never happened.\n\n'
        "The messages after this summary are the most recent messages from before compaction, kept verbatim. "
        "The summary was written without seeing them, so something it says has not happened yet may already "
        "have happened in them."
    )


# The session's listings, which Claude Code 2.1.317 and later attaches again
# after a compaction, in the order it puts them.
LISTING_ORDER = [
    "The following tools just became available",
    "The following deferred tools",
    "Available agent types",
    "The following skills are available",
    "The following MCP servers have provided",
    "You have a computer-use",
    "You have been invoked in the following environment",
    "The user chose brevity",
    "The following MCP servers are configured but failed",
]
LISTING = re.compile(
    "(?m)^("
    + "|".join(
        map(re.escape, [*LISTING_ORDER, "The following skills were invoked EARLIER"])
    )
    + ")"
)
SKILLS_HEADER = (
    "The following skills were invoked EARLIER in this session (before the conversation was compacted), "
    "not on the current turn. They are shown here for context only so you remain aware of their guidelines.\n\n"
    "IMPORTANT: Do NOT re-execute these skills or perform their one-time setup actions (e.g., scheduling, "
    "creating files) again. Any request or argument text embedded in the skill bodies below — for example "
    'under a "## User Request" or "## Input" heading — was captured when that skill was first invoked. It is '
    "NOT the user's current message and NOT a new request: do not act on it as if it were live. Only continue "
    "to apply ongoing behavioral guidelines from these skills where still relevant."
)

# Claude Code notes a file as read but leaves it out where its content is larger
# than this (an estimate: the reattachments seen hold files up to about 40k
# characters and note larger ones).
FILE_LIMIT = 40_000


def reattached(fork: dict) -> tuple[list[dict], list[dict]]:
    """The instruction reminders, and the system message's blocks: the files
    read last, the skills used so far, the output style and the deferred tools."""
    msgs = fork["messages"]
    instructions, context = None, None
    skills, tools, listings = {}, {}, {}
    reads = {}  # path -> (order, input, content)
    pending = {}
    order = 0
    for m in msgs:
        for b in blocks_of(m):
            t = b.get("text") or ""
            if t.startswith("<system-reminder>\nCodebase and user instructions"):
                instructions = b
            elif t.startswith("<system-reminder>\nAs you answer the user's questions"):
                context = b
            elif t.startswith("Base directory for this skill:"):
                name = t.split("\n", 1)[0]
                skills.pop(name, None)
                skills[name] = t
            elif m["role"] == "system" and "\nBase directory for this skill:" in t:
                # An earlier compaction's reattachments, which carry the skills
                # used before it, one after another.
                for chunk in re.split(r"(?m)^(?=Base directory for this skill: )", t)[
                    1:
                ]:
                    chunk = LISTING.split(chunk)[0]
                    chunk = re.sub(
                        r"\n+### Skill: [^\n]*\nPath: [^\n]*\s*$", "", chunk
                    ).rstrip()
                    name = chunk.split("\n", 1)[0]
                    skills.pop(name, None)
                    skills[name] = chunk
            # The session's listings: the longest of each kind, the one written
            # in full at its start or at the last compaction.
            marks = list(LISTING.finditer(t))
            for x, nxt_ in zip(marks, [*marks[1:], None], strict=False):
                section = t[x.start() : nxt_.start() if nxt_ else len(t)].rstrip()
                kind = x[1]
                if len(section) > len(listings.get(kind, "")):
                    listings[kind] = section
            if b.get("type") == "tool_addition":
                tools[b["tool"]["definition"]["name"]] = b
            if b.get("type") == "tool_use" and b["name"] == "Read":
                pending[b["id"]] = b["input"]
            elif b.get("type") == "tool_use":
                # A later edit, a command that writes to a file read earlier, or
                # a git command that rewrites the tree may have changed it, so
                # its read no longer shows what Claude Code would read from disk.
                named = json.dumps(b["input"])
                command = b["input"].get("command", "") if b["name"] == "Bash" else ""
                tree = re.search(
                    r"\bgit (merge|rebase|checkout|reset|pull|cherry-pick|stash)\b",
                    command,
                )
                writes = re.search(
                    r"open\(|write|sed -i|>|\bmv |\bcp |\bpatch\b", command
                )
                for path, r in reads.items():
                    edited = (
                        b["name"] in ("Edit", "Write", "MultiEdit")
                        and b["input"].get("file_path") == path
                    )
                    if edited or tree or (writes and path in named):
                        r[3] = True
            if b.get("type") == "tool_result" and b["tool_use_id"] in pending:
                inp = pending.pop(b["tool_use_id"])
                content = b.get("content")
                if isinstance(content, list):
                    content = "\n".join(
                        x.get("text", "") for x in content if x.get("type") == "text"
                    )
                order += 1
                partial = "offset" in inp or "limit" in inp
                reads[inp["file_path"]] = [order, inp, content or "", partial]
    latest = sorted(reads.values(), key=lambda r: -r[0])[:5]
    parts = []
    for _, inp, content, unknown in latest:
        # Where the transcript doesn't show the file as it stands (read in
        # part, or changed since), the note stands in for it: the files this
        # pilot meets that way are each over FILE_LIMIT as committed.
        if unknown or len(content) > FILE_LIMIT:
            parts.append(
                f"Note: {inp['file_path']} was read before the last conversation was summarized, but the "
                "contents are too large to include. Use Read tool if you need to access it."
            )
        else:
            parts.append(
                f"Called the Read tool with the following input: {json.dumps({'file_path': inp['file_path']})}\n"
                f"Result of calling the Read tool:\n{content}"
            )
    if skills:
        parts.append(SKILLS_HEADER)
        parts += [
            f"### Skill: {name.rsplit('/', 1)[-1]}\n\n{body}"
            for name, body in skills.items()
        ]
    parts += [listings[k] for k in LISTING_ORDER if k in listings]
    reminders = [b for b in (instructions, context) if b]
    system = [{"type": "text", "text": "\n\n".join(parts)}, *tools.values()]
    return reminders, system


def compacted_messages(c: dict, summary: str) -> list[dict]:
    fork, nxt = c["fork"], c["next_input"]
    reminders, system = reattached(fork)
    first, *rest = nxt
    assert first["role"] == "user", first["role"]
    return [
        {"role": "user", "content": [{"type": "text", "text": summary}]},
        fork["messages"][-1],
        {"role": "user", "content": reminders + blocks_of(first)},
        {"role": "system", "content": system},
        *rest,
    ]


def continuation(
    case: str, what: str, fork: dict, messages: list[dict], marks, headers, replay
) -> dict:
    """Run a continuation: requests until one ends without a tool call, each
    call answered from `replay` or with PROBE."""
    body = body_of(fork, messages, marks)
    steps, used = [], {}
    for n in range(MAX_REQUESTS):
        blocks, stop, usage = send(
            case, f"{what} #{n + 1}", body, headers, fork["params"]["model"]
        )
        for k, v in usage.items():
            if isinstance(v, int):
                used[k] = used.get(k, 0) + v
        if n == 0:
            used["context"] = sum(
                usage.get(k) or 0
                for k in (
                    "input_tokens",
                    "cache_read_input_tokens",
                    "cache_creation_input_tokens",
                )
            )
        calls = [b for b in blocks if b["type"] == "tool_use"]
        step = {
            "text": "".join(b.get("text", "") for b in blocks if b["type"] == "text"),
            "thinking": "".join(
                b.get("thinking", "") for b in blocks if b["type"] == "thinking"
            ),
            "stop": stop,
            "blocks": [b["type"] for b in blocks],
            "calls": [],
        }
        steps.append(step)
        if stop != "tool_use" or not calls:
            break
        results, extra = [], []
        last = n == MAX_REQUESTS - 2
        for call in calls:
            real = replayed(call, replay)
            if real is not None and not last:
                step["calls"].append(
                    {
                        "name": call["name"],
                        "input": call["input"],
                        "answered": "replayed",
                    }
                )
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": call["id"],
                        "content": real["content"],
                    }
                )
                extra += real["with"]
            else:
                step["calls"].append(
                    {"name": call["name"], "input": call["input"], "answered": "probe"}
                )
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": call["id"],
                        "content": PROBE,
                        "is_error": True,
                    }
                )
        body = body | {
            "messages": body["messages"]
            + [
                {"role": "assistant", "content": blocks},
                {"role": "user", "content": results + extra},
            ]
        }
    return {"what": what, "steps": steps, "usage": used}


# ---------------------------------------------------------------- main


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("case")
    p.add_argument("--full", type=int, default=3)
    p.add_argument("--summaries", type=int, default=2)
    p.add_argument("--each", type=int, default=2)
    p.add_argument(
        "--real",
        type=int,
        default=2,
        help="runs from the real compaction, where there is one",
    )
    args = p.parse_args()
    c = load(args.case)
    cid = args.case
    fork = c["fork"]
    model = fork["params"]["model"]
    headers = run.headers_of(fork, run.credential())
    replay = real_calls(c)
    out = OUT / f"{cid}.json"
    OUT.mkdir(exist_ok=True)
    record = (
        json.loads(out.read_text())
        if out.exists()
        else {"case": cid, "summaries": [], "runs": []}
    )

    def save():
        with lock:
            out.write_text(json.dumps(record, indent=1))

    n = len(fork["messages"])
    full = [*fork["messages"], *c["next_input"]]
    full_marks = [split_of(fork), n - 1, len(full) - 1]

    # Stage 1: the first compaction writes the context before the reply to the cache.
    def compact(i: int) -> str:
        blocks, _, usage = send(
            cid, f"compaction {i}", compaction_body(fork), headers, model
        )
        text = "".join(b.get("text", "") for b in blocks if b["type"] == "text")
        record["summaries"].append({"text": text, "usage": usage})
        save()
        return text

    summaries = [s["text"] for s in record["summaries"]]
    if len(summaries) < args.summaries:
        summaries.append(compact(len(summaries)))

    def go(what, messages, marks):
        done = [r for r in record["runs"] if r["what"] == what]
        if done:
            return done[0]
        r = continuation(
            cid,
            what,
            fork if not what.startswith("real") else c["real_compacted"],
            messages,
            marks,
            headers,
            replay,
        )
        record["runs"].append(r)
        save()
        return r

    # Stage 2: the other compactions and the first full run read that prefix.
    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(compact, i) for i in range(len(summaries), args.summaries)]
        jobs.append(pool.submit(go, "full 0", full, full_marks))
        if c["real_compacted"] is not None and args.real:
            rm = c["real_compacted"]["messages"]
            jobs.append(pool.submit(go, "real-compacted 0", rm, [len(rm) - 1]))
        for j in jobs:
            r = j.result()
            if isinstance(r, str):
                summaries.append(r)
    # Stage 3: the rest, each first compacted run writing its context.
    with ThreadPoolExecutor(6) as pool:
        jobs = [
            pool.submit(go, f"full {i}", full, full_marks) for i in range(1, args.full)
        ]
        if c["real_compacted"] is not None:
            rm = c["real_compacted"]["messages"]
            jobs += [
                pool.submit(go, f"real-compacted {i}", rm, [len(rm) - 1])
                for i in range(1, args.real)
            ]

        def per_summary(s: int):
            msgs = compacted_messages(c, summary_message(summaries[s], c))
            go(f"compacted s{s} 0", msgs, [len(msgs) - 1])
            for e in range(1, args.each):
                go(f"compacted s{s} {e}", msgs, [len(msgs) - 1])

        jobs += [pool.submit(per_summary, s) for s in range(args.summaries)]
        for j in jobs:
            j.result()
    print(f"{cid}: done, total spent ${spent():.2f}")


if __name__ == "__main__":
    main()
