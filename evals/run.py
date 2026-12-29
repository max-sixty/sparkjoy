#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy>=2.1"]
# ///
"""Asks a checkout's question at each case, as the plugin's fork asks it,
and scores the verdicts.

    uv run --script evals/run.py [--question-from CHECKOUT ...] [--case ID ...] [--repeat N] [--told TOKENS] [--model ID]
    uv run --script evals/run.py --report

A case's request is the one the turn's reply answered, with the reply after
it. `$.model.fork` sends that request again with its prompt after the reply,
so a run sends the same straight to the API, with the question the checkout's
`question()` renders (from `hooks/decision.ts`, or `hooks/register.ts` in a
checkout from before it) for the case's recorded context size
(`question.ts`), or for `--told` tokens. It asks every question at every case
it runs, and `--report` shows runs below where that checkout's plugin asks as
"not asked" and counts them in no total. Every run reads the published scrubbed
transcript (or frozen made-up request) from the evals' data repository
(`sparkjoy_assets.py`), without thinking blocks or the passages `build.py`
removed, and rebuilds the fork request via `build.fork_request`. A tool call is
answered as the fork answers it, with the error the fork returns, and the
request sent again. Each result is appended to a file of
the batch's results, which the batch publishes to that repository's
`evals/results/` when it ends (`sparkjoy_assets.batch`). `--report` prints the table
README.md shows from every batch's results, and for each question asked at
several `--told` sizes, how often it compacted at each.

Runs of one case go in sequence and share one cache write of its context, so
each run after the first costs about a fortieth of it, whatever question it
asks. The cache keeps a context for an hour after the last run that read it,
and a later batch that runs the case within that hour reads it rather than
writing it again. Cases run `--jobs` at a time.

`--question-from` takes a checkout, or a file that `question.ts` reads: a
scratch copy of `hooks/decision.ts`, so a variant of the question can be tried
before it is committed, or an older checkout's `register.ts`.

`--model` sends each case's request to that model rather than the one its
session ran on, with everything else as recorded, effort included.

Credentials come from `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` when set,
or else from the local Claude Code login's access token (never its refresh
token): the macOS keychain item `Claude Code-credentials` (named with a hash
of `CLAUDE_CONFIG_DIR` when that is set), or `.credentials.json` in Claude
Code's configuration folder (`CLAUDE_CONFIG_DIR`, or else `~/.claude`).
"""

import argparse
import getpass
import gzip
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "model"))
import build  # noqa: E402
import fit  # noqa: E402
import sparkjoy_assets  # noqa: E402

# How long an idle case's session has sat untouched when it is asked: the
# plugin's wait on a one-hour cache (IDLE_MS).
IDLE_MINUTES = 55
# What the fork answers a tool call with.
DENIED = "A model fork cannot use tools"
# The requests a run may make, the first and one after each denied tool call,
# before it gives up.
MAX_REQUESTS = 5


def keychain_item() -> str:
    """The macOS keychain item that holds Claude Code's login. Claude Code names the item
    for a CLAUDE_CONFIG_DIR with the first eight hex digits of that folder's SHA-256."""
    folder = os.environ.get("CLAUDE_CONFIG_DIR")
    if not folder:
        return "Claude Code-credentials"
    digest = hashlib.sha256(unicodedata.normalize("NFC", folder).encode()).hexdigest()
    return f"Claude Code-credentials-{digest[:8]}"


def credential() -> dict[str, str]:
    """The headers a request authenticates with."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return {"x-api-key": os.environ["ANTHROPIC_API_KEY"]}
    token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
    if not token:
        if sys.platform == "darwin":
            found = subprocess.run(
                [
                    "security",
                    "find-generic-password",
                    "-s",
                    keychain_item(),
                    "-a",
                    os.environ.get("USER") or getpass.getuser(),
                    "-w",
                ],
                capture_output=True,
                text=True,
            )
            blob = found.stdout if found.returncode == 0 else None
        else:
            path = fit.CONFIG / ".credentials.json"
            blob = path.read_text() if path.is_file() else None
        token = (
            (json.loads(blob).get("claudeAiOauth") or {}).get("accessToken")
            if blob
            else None
        )
    if not token:
        sys.exit(
            "No credentials: set CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY, or log in to Claude Code."
        )
    return {"authorization": f"Bearer {token}"}


def headers_of(request: dict, auth: dict[str, str]) -> dict[str, str]:
    """The headers to send `request` with, authenticated with `auth`."""
    return auth | {
        "anthropic-version": "2023-06-01",
        "anthropic-beta": ",".join(
            request["params"]["betas"]
            + (["oauth-2025-04-20"] if "authorization" in auth else [])
        ),
        "content-type": "application/json",
    }


def cost_of(used: dict, model: str) -> float:
    """What a run's requests cost, in dollars, at `model`'s list prices. A
    run's cache writes last an hour (`body_of`)."""
    return fit.dollars(
        model,
        (
            used["input_tokens"],
            used["cache_read_input_tokens"],
            0,
            used["cache_creation_input_tokens"],
            used["output_tokens"],
        ),
    )


def body_of(request: dict, question: str) -> dict:
    """The fork's request: the recorded one, the reply, then the question, with
    the cache breakpoints on the system prompt and the reply. Both write for an
    hour, at twice the input price rather than 1.25 times for five minutes,
    since batches that run the same case often start minutes to an hour apart."""
    cache = {"cache_control": {"type": "ephemeral", "ttl": "1h"}}
    system = [*request["system"]]
    system[-1] = system[-1] | cache
    *messages, reply = request["messages"]
    reply = reply | {"content": [*reply["content"][:-1], reply["content"][-1] | cache]}
    params = {k: v for k, v in request["params"].items() if k != "betas"}
    return params | {
        "system": system,
        "tools": request["tools"],
        "messages": [*messages, reply, {"role": "user", "content": question}],
        "stream": True,
    }


def stream(body: dict, headers: dict) -> tuple[list[dict], str | None, dict]:
    """One streamed request: the reply's content blocks, its stop reason, and its usage."""
    conn = http.client.HTTPSConnection("api.anthropic.com", timeout=900)
    conn.request("POST", "/v1/messages", json.dumps(body).encode(), headers)
    response = conn.getresponse()
    if response.status != 200:
        raise RuntimeError(f"{response.status}: {response.read()[:500]!r}")
    blocks, stop, usage, inputs = [], None, {}, {}
    for raw in response:
        line = raw.decode().strip()
        if not line.startswith("data: "):
            continue
        event = json.loads(line[6:])
        kind = event["type"]
        if kind == "message_start":
            usage = event["message"].get("usage") or {}
        elif kind == "content_block_start":
            blocks.append(dict(event["content_block"]))
        elif kind == "content_block_delta":
            block, delta = blocks[event["index"]], event["delta"]
            field = delta["type"].removesuffix("_delta")
            if field in ("text", "thinking", "signature"):
                block[field] = block.get(field, "") + delta[field]
            elif field == "input_json":
                inputs[event["index"]] = (
                    inputs.get(event["index"], "") + delta["partial_json"]
                )
            else:
                raise RuntimeError(f"a delta this runner can't read: {delta['type']}")
        elif kind == "content_block_stop" and event["index"] in inputs:
            blocks[event["index"]]["input"] = json.loads(
                inputs.pop(event["index"]) or "{}"
            )
        elif kind == "message_delta":
            stop = event["delta"].get("stop_reason")
            usage = usage | (event.get("usage") or {})
        elif kind == "error":
            raise RuntimeError(json.dumps(event)[:500])
    conn.close()
    return blocks, stop, usage


def ask(body: dict, headers: dict) -> tuple[str, dict]:
    """The fork's answer and what its requests used, summed: requests until one
    ends without a tool call. `context` is the first request's input."""
    used = {"requests": 0, "thinking": 0}
    while True:
        if used["requests"] == MAX_REQUESTS:
            raise RuntimeError(f"still calling tools after {MAX_REQUESTS} requests")
        blocks, stop, usage = stream(body, headers)
        used["requests"] += 1
        used.setdefault(
            "context",
            sum(
                usage.get(k) or 0
                for k in (
                    "input_tokens",
                    "cache_read_input_tokens",
                    "cache_creation_input_tokens",
                )
            ),
        )
        for k in (
            "input_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
            "output_tokens",
        ):
            used[k] = used.get(k, 0) + (usage.get(k) or 0)
        used["thinking"] += (usage.get("output_tokens_details") or {}).get(
            "thinking_tokens"
        ) or 0
        calls = [b for b in blocks if b["type"] == "tool_use"]
        if stop != "tool_use" or not calls:
            return "".join(
                b.get("text", "") for b in blocks if b["type"] == "text"
            ), used
        denied = [
            {
                "type": "tool_result",
                "tool_use_id": c["id"],
                "content": DENIED,
                "is_error": True,
            }
            for c in calls
        ]
        body = body | {
            "messages": body["messages"]
            + [
                {"role": "assistant", "content": blocks},
                {"role": "user", "content": denied},
            ]
        }


def register(source: Path) -> Path:
    return source if source.is_file() else source / "hooks/register.ts"


def render(source: Path, reply: str, case: dict, told: int | None) -> str:
    args = [
        "bun",
        str(HERE / "question.ts"),
        str(register(source)),
        str(told or case["tokens"]),
    ]
    if case["kind"] == "idle":
        args += ["--idle", str(IDLE_MINUTES)]
    return subprocess.run(
        args, input=reply, capture_output=True, text=True, check=True
    ).stdout


def bounds(source: Path) -> dict:
    """The sizes from which the checkout's plugin asks at all (`question.ts
    --bounds`)."""
    return json.loads(
        subprocess.run(
            ["bun", str(HERE / "question.ts"), str(register(source)), "0", "--bounds"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )


def asks(case: dict, stated: int, bound: dict) -> bool:
    """Whether the plugin asks at the case with `stated` tokens: at a turn end
    from where its threshold first rises above 0, and in an idle session from
    where it asks idle sessions from."""
    return bound["idle" if case["kind"] == "idle" else "turnEnd"] <= stated


def stated_of(row: dict, case: dict) -> int:
    """The size a row's question stated: its `--told` size, or the case's."""
    m = re.search(r"-told-(\d+)k", row["question"])
    return int(m[1]) * 1000 if m else case["tokens"]


def parse(text: str) -> dict | None:
    """The verdict in `text`, read as the plugin reads it, or None."""
    try:
        value = json.loads(text[text.index("{") : text.rindex("}") + 1])
    except ValueError:
        return None
    ok = (
        isinstance(value, dict)
        and isinstance(value.get("compact"), bool)
        and isinstance(value.get("reason"), str)
    )
    return value if ok else None


def label(source: Path, told: int | None = None) -> str:
    """The checkout's branch and commit, e.g. `main@02beed1`, or a file's name,
    with the size the question states where it isn't the case's own, as in
    `main@02beed1-told-500k`. A checkout whose `register.ts` differs from its
    commit's adds the hash of the file it asks from, as in
    `main@02beed1+3f9a1c2e`, so two texts never share a label."""
    suffix = f"-told-{told // 1000}k" if told else ""
    if source.is_file():
        return source.stem + suffix

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(source), *args], capture_output=True, text=True
        )

    commit = f"{git('rev-parse', '--abbrev-ref', 'HEAD').stdout.strip()}@{git('rev-parse', '--short', 'HEAD').stdout.strip()}"
    watched = ["hooks/register.ts"]
    if (source / "hooks/decision.ts").exists():
        watched.append("hooks/decision.ts")
    if git("diff", "--quiet", "HEAD", "--", *watched).returncode:
        h = hashlib.sha256()
        for rel in watched:
            h.update((source / rel).read_bytes())
        commit += "+" + h.hexdigest()[:8]
    return commit + suffix


def request_of(case: dict) -> dict | None:
    """The case's request from sparkjoy-assets: rebuilt via `build.fork_request`
    from its published scrubbed transcript for real cases, or read directly for
    frozen made-up fixtures. None where unpublished."""
    if source := case.get("source"):
        found = sparkjoy_assets.transcript(source["session"])
        if not found:
            return None
        entries = [
            json.loads(line) for line in gzip.decompress(found).decode().splitlines()
        ]
        return build.fork_request(build.entries_until(entries, source["uuid"]))
    found = sparkjoy_assets.request(case["id"])
    return json.loads(gzip.decompress(found)) if found else None


def row_of(case: dict, question: str, request: dict, text: str, used: dict) -> dict:
    verdict = parse(text)
    got = None if verdict is None else ("compact" if verdict["compact"] else "keep")
    row = {
        "case": case["id"],
        "question": question,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "expected": case["expected"],
        "got": got,
        "reason": verdict["reason"] if verdict else text[:300],
        "context": used["context"],
        "cache_read": used["cache_read_input_tokens"],
        "output": used["output_tokens"],
        # Thinking tokens among the output; zero where the model answered
        # without thinking.
        "thinking": used["thinking"],
        "requests": used["requests"],
        "cost": round(cost_of(used, request["params"]["model"]), 4),
        "model": request["params"]["model"],
        # The Claude Code release that recorded the request.
        "client": request["version"],
        "request": "published",
    }
    # The answer's other fields, such as whether the next turns need the
    # transcript's detail, for a question that asks for them, apart from the
    # measured ones whatever their names.
    if verdict is not None:
        row["answer"] = {
            k: v for k, v in verdict.items() if k not in ("compact", "reason")
        }
    return row


def run(
    cases: list[dict],
    sources: list[Path],
    told: list[int | None],
    repeat: int,
    jobs: int,
    model: str | None,
) -> None:
    labels = [label(source, size) for source in sources for size in told]
    if len(set(labels)) < len(labels):
        sys.exit(
            f"Two questions would share a label: {labels}. Give their files other names."
        )
    auth = credential()
    # Before the cases' threads start, so that none of them clones.
    sparkjoy_assets.fetch()

    def one_case(case: dict) -> list[dict]:
        pairs = [(source, size) for source in sources for size in told]
        if (request := request_of(case)) is None:
            print(f"SKIP {case['id']}: no published request", flush=True)
            return []
        if model:
            request["params"]["model"] = model
        if request["params"]["model"] not in fit.PRICES:
            print(
                f"SKIP {case['id']}: fit.PRICES has no price for its model", flush=True
            )
            return []
        headers = headers_of(request, auth)
        reply = "\n\n".join(
            b["text"] for b in request["messages"][-1]["content"] if b["type"] == "text"
        )
        bodies = {
            label(source, size): body_of(request, render(source, reply, case, size))
            for source, size in pairs
        }
        rows = []
        # The questions take turns, so drift over a batch falls on each alike.
        for _ in range(repeat):
            for question, body in bodies.items():
                try:
                    text, used = ask(body, headers)
                except (RuntimeError, OSError) as error:
                    print(f"ERROR {case['id']} [{question}]: {error}", flush=True)
                    continue
                row = row_of(case, question, request, text, used)
                results.write(json.dumps(row) + "\n")
                results.flush()
                mark = "PASS" if row["got"] == row["expected"] else "FAIL"
                print(
                    f"{mark} {row['case']} [{row['question']}] expected {row['expected']}, got {row['got']} "
                    f"at {row['context'] // 1000}k (${row['cost']:.2f}): {row['reason']}",
                    flush=True,
                )
                rows.append(row)
        return rows

    try:
        with sparkjoy_assets.batch() as results, ThreadPoolExecutor(jobs) as pool:
            rows = [row for rows in pool.map(one_case, cases) for row in rows]
        print(
            f"{sum(r['got'] == r['expected'] for r in rows)}/{len(rows)} passed, ${sum(r['cost'] for r in rows):.2f}"
        )
    finally:
        # The batch's results, with any an earlier batch didn't publish; a
        # scrubbed transcript waits for a look first.
        sparkjoy_assets.publish(sparkjoy_assets.RESULTS)


def column(row: dict) -> str:
    """The question a row asked, marked where it sent a published request, and
    the model it asked."""
    # Rows from before `--model` name no model. They all asked Opus 5.5, which
    # every case was recorded on.
    model = row.get("model", "claude-opus-5-5")
    published = " (published)" if row.get("request") == "published" else ""
    return f"{row['question']}{published} on {model}"


def report(cases: list[dict]) -> None:
    """The results table: per case and question, how many runs matched the
    label, and how many of them thought before answering."""
    rows = [
        json.loads(line) for path in sparkjoy_assets.results() for line in path.open()
    ]
    questions = list(dict.fromkeys(column(r) for r in rows))
    # A run at a size where the plugin, as this checkout has it, doesn't ask
    # scores nothing the plugin does, so it shows apart and counts in no total.
    bound = bounds(HERE.parent)
    by_id = {case["id"]: case for case in cases}

    def scored(r: dict) -> bool:
        case = by_id.get(r["case"])
        return case is not None and asks(case, stated_of(r, case), bound)

    print("| case | kind | context | expected | " + " | ".join(questions) + " |")
    print("|---|---|---|---|" + "---|" * len(questions))
    for case in cases:
        mine = [r for r in rows if r["case"] == case["id"]]
        cells = []
        for q in questions:
            runs = [r for r in mine if column(r) == q]
            passed = sum(r["got"] == case["expected"] for r in runs)
            thought = sum(r["thinking"] > 0 for r in runs)
            cell = f"{passed}/{len(runs)} ({thought} thought)" if runs else ""
            cells.append(cell if not runs or scored(runs[0]) else f"not asked: {cell}")
        print(
            f"| {case['id']} | {case['kind']} | {round(case['tokens'] / 1000)}k | {case['expected']} | "
            + " | ".join(cells)
            + " |"
        )
    # Scored against the labels as they stand, at the cases listed, where the
    # plugin asks.
    for q in questions:
        runs = [r for r in rows if column(r) == q and scored(r)]
        if runs:
            print(
                f"\n{q}: {sum(r['got'] == by_id[r['case']]['expected'] for r in runs)}/{len(runs)} runs passed, ${sum(r['cost'] for r in runs):.2f}"
            )
    by_size(cases, rows)


def by_size(cases: list[dict], rows: list[dict]) -> None:
    """For each question asked at several `--told` sizes, how many runs at each
    case compacted at each size. Each case holds its work fixed, so a question
    that weighs the context's size compacts more often the larger the size it
    states."""
    told: dict[str, dict[tuple[str, int], list[dict]]] = {}
    for r in rows:
        m = re.fullmatch(r"(.*)-told-(\d+)k(.*)", column(r))
        if m:
            told.setdefault(m[1] + m[3], {}).setdefault(
                (r["case"], int(m[2])), []
            ).append(r)
    for question, runs in told.items():
        sizes = sorted({size for _, size in runs})
        if len(sizes) < 2:
            continue
        print(f"\n{question}, runs that compacted at each size it stated:\n")
        print("| case | " + " | ".join(f"{s}k" for s in sizes) + " |")
        print("|---|" + "---|" * len(sizes))
        for case in cases:
            cells = [runs.get((case["id"], s), []) for s in sizes]
            if any(cells):
                print(
                    f"| {case['id']} | "
                    + " | ".join(
                        f"{sum(r['got'] == 'compact' for r in c)}/{len(c)}" if c else ""
                        for c in cells
                    )
                    + " |"
                )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--question-from",
        type=Path,
        action="append",
        help="checkout, or file (a copy of decision.ts, or an older register.ts), whose question to ask (default: this checkout)",
    )
    parser.add_argument("--case", action="append", help="case id to run (default: all)")
    parser.add_argument(
        "--repeat", type=int, default=1, help="runs per case and question"
    )
    parser.add_argument(
        "--told",
        action="append",
        help="context size the question states, in tokens, or `recorded` for the case's own (default: recorded)",
    )
    parser.add_argument("--jobs", type=int, default=3, help="cases run at once")
    parser.add_argument(
        "--model", help="model to ask (default: the one each case's session ran on)"
    )
    parser.add_argument(
        "--report", action="store_true", help="print the results table and exit"
    )
    args = parser.parse_args()
    cases = json.loads((HERE / "cases.json").read_text())
    if args.case:
        unknown = set(args.case) - {c["id"] for c in cases}
        if unknown:
            sys.exit(f"Unknown cases: {sorted(unknown)}")
        cases = [c for c in cases if c["id"] in args.case]
    if args.report:
        return report(cases)
    sources = [p.expanduser().resolve() for p in args.question_from or [HERE.parent]]
    told = [None if t == "recorded" else int(t) for t in args.told or ["recorded"]]
    run(cases, sources, told, args.repeat, args.jobs, args.model)


if __name__ == "__main__":
    main()
