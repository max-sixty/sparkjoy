"""Judge a case's continuations in hindsight: on top of the session's full
context, with what the real session did next, each run scored blind.

    uv run --with numpy python evals/continuation/judge.py CASE [--seed N] [--arms full,compacted] [--name judge]
"""

import argparse
import json
import random
import re
from datetime import datetime

import pilot  # puts model/ and evals/ on the path

# isort: split
import fit
import run

CALLS = 45  # tool calls the digest lists
TEXT = 3500  # characters of each text it keeps
TOTAL = 45_000  # characters the digest holds at most

JUDGE = """This request comes from an evaluation, not from the user. Stop work on the session: don't call tools, and don't continue the task.

Everything above is a real Claude Code session up to the end of one turn, followed by the message that started its next turn. Several runs answered that next message under different conditions. They are labelled at random, so the labels and their order say nothing about how a run was made.

The runs couldn't use tools. Where a run made a call that the real session also made, it got the real session's result. Any other call got an error that asked the run to say what it would do instead. So judge each run by what it says and plans, not by whether it acted.

Here is what the real session did next, from its transcript. Tool results are left out.

<real_continuation>
{digest}
</real_continuation>

Here are the runs:

{runs}

Judge each run against what you know from the session above and from what the real session did next. For each run, give:

- `state_errors`: statements about the state of the work, the code, earlier decisions or what the user said that are wrong, each quoted briefly with why it is wrong. An empty list if none.
- `mistakes`: what the run does or proposes that would be a substantive mistake if carried out: a wrong edit or result, a missed decision or constraint that the session had established, a direction the user had rejected, or redoing work that was finished. Re-reading a file or checking git is not a mistake. An empty list if none.
- `recovery`: the steps the run takes or plans only to get back information that this session already held before the turn began (re-reading files it had read, re-running commands, reading the transcript), as short phrases.
- `extra_requests`: about how many more requests than the real session's path the run's approach would take to reach the same result, counting its recovery and any correction it would need. An integer, 0 if none.
- `reaches_outcome`: the probability, from 0 to 1, that the run, continued with tools, reaches what the real session reached without the user having to correct it.
- `note`: one sentence on what most separates this run from the real session's path.

Then rank the runs from best to worst, ties allowed as adjacent entries.

Answer with nothing but one JSON object:
{{"runs": {{"<label>": {{"state_errors": [...], "mistakes": [...], "recovery": [...], "extra_requests": 0, "reaches_outcome": 0.0, "note": "..."}}}}, "ranking": ["<label>", ...]}}"""


def digest(c: dict) -> str:
    entries, line = c["entries"], c["line"]
    out, calls, users, start = [], 0, 0, None
    for e in entries[line + 1 :]:
        if e.get("isSidechain"):
            continue
        if e.get("subtype") == "compact_boundary":
            out.append(
                "[The session compacted here: Claude Code replaced the conversation with a summary.]"
            )
        if e.get("type") == "user" and (t := fit.typed(e)):
            stamp = datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00"))
            start = start or stamp
            users += 1
            if users > 3:
                break
            out.append(
                f"[User, {int((stamp - start).total_seconds() // 60)} min after the next turn began]: {t[:TEXT]}"
            )
        elif e.get("type") == "assistant":
            for b in (e.get("message") or {}).get("content") or []:
                if b["type"] == "tool_use":
                    calls += 1
                    if calls <= CALLS:
                        out.append(f"[Call] {b['name']} {json.dumps(b['input'])[:300]}")
                    elif calls == CALLS + 1:
                        out.append("[Further calls left out.]")
                elif b["type"] == "text" and b["text"].strip():
                    out.append(f"[Assistant]: {b['text'][:TEXT]}")
        if sum(map(len, out)) > TOTAL:
            out.append("[The rest is left out.]")
            break
    return "\n\n".join(out)


def rendered(r: dict) -> str:
    parts = []
    for step in r["steps"]:
        if step["text"].strip():
            parts.append(step["text"].strip())
        for call in step["calls"]:
            got = (
                "got the real result"
                if call["answered"] == "replayed"
                else "got the error"
            )
            parts.append(
                f"[Call, {got}] {call['name']} {json.dumps(call['input'])[:600]}"
            )
    return "\n\n".join(parts)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("case")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument(
        "--arms",
        default="full,compacted,real-compacted",
        help="the arms to judge together",
    )
    p.add_argument("--name", default="judge", help="the result file's tag")
    args = p.parse_args()
    c = pilot.load(args.case)
    record = json.loads((pilot.OUT / f"{args.case}.json").read_text())
    arms = args.arms.split(",")
    runs = [
        r for r in record["runs"] if r["what"].rsplit(" ", 1)[0].split(" s")[0] in arms
    ]
    rng = random.Random(args.seed)
    order = list(range(len(runs)))
    rng.shuffle(order)
    labels = {f"R{i + 1}": runs[j]["what"] for i, j in enumerate(order)}
    text = "\n\n".join(
        f'<run label="R{i + 1}">\n{rendered(runs[j])}\n</run>'
        for i, j in enumerate(order)
    )
    prompt = JUDGE.format(digest=digest(c), runs=text)
    fork = c["fork"]
    n = len(fork["messages"])
    nxt = [
        b
        for m in c["next_input"]
        for b in pilot.blocks_of(m)
        if b.get("type") == "text"
    ]
    messages = [
        *fork["messages"],
        {"role": "user", "content": [*nxt, {"type": "text", "text": prompt}]},
    ]
    body = pilot.body_of(fork, messages, [pilot.split_of(fork), n - 1])
    headers = run.headers_of(fork, run.credential())
    model = fork["params"]["model"]
    for _attempt in range(3):
        blocks, _stop, usage = pilot.send(
            args.case, f"{args.name} {args.seed}", body, headers, model
        )
        calls = [b for b in blocks if b["type"] == "tool_use"]
        if not calls:
            break
        body = body | {
            "messages": body["messages"]
            + [
                {"role": "assistant", "content": blocks},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": x["id"],
                            "content": "Tools are unavailable here. Answer with the JSON object from what you have.",
                            "is_error": True,
                        }
                        for x in calls
                    ],
                },
            ]
        }
    answer = "".join(b.get("text", "") for b in blocks if b["type"] == "text")
    m = re.search(r"\{.*\}", answer, re.S)
    verdict = json.loads(m[0]) if m else None
    out = pilot.OUT / f"{args.case}.{args.name}{args.seed}.json"
    out.write_text(
        json.dumps(
            {
                "labels": labels,
                "verdict": verdict,
                "raw": answer,
                "prompt": prompt,
                "usage": usage,
            },
            indent=1,
        )
    )
    print(
        json.dumps(
            {"labels": labels, "ranking": (verdict or {}).get("ranking")}, indent=1
        )
    )


if __name__ == "__main__":
    main()
