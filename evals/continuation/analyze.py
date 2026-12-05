"""Summarise a case's pilot: contexts, costs, the judge's scores by arm, and the
β they imply under the cost model, where the work a request gets done after
compacting from t to K is (K/t)^β of what it gets done keeping t.

    uv run --with numpy python evals/continuation/analyze.py CASE [CASE ...] [--results FILE ...]

The β the evals' runs gave at each case comes from every batch of results
(`sparkjoy_assets.results`), and from any other results file given, such as a
batch another checkout is running.

A run's work per request is reaches_outcome * n / (n + extra_requests), with n
the requests the real session's next turn took: a run that would need the
user's correction counts as losing the turn's work, and recovery stretches the
turn by the requests it adds.
"""

import argparse
import json
import math
import statistics
from pathlib import Path

import pilot  # puts model/ and evals/ on the path

# isort: split
import fit
import sparkjoy_assets


def turn_requests(c: dict) -> int:
    """Requests from the next turn's start to the next message the user typed.
    The turn can start with that message or with one they didn't type, such as
    a task notification. Claude Code writes a line per block of a reply, each
    with its usage, so lines are counted by their message's id."""
    requests = set()
    for e in c["entries"][c["line"] + 1 :]:
        if e.get("isSidechain"):
            continue
        if (
            requests
            and e.get("type") == "user"
            and (fit.typed(e) or "").strip()
            and not fit.typed(e).startswith("/")
        ):
            break
        if fit.is_request(e):
            requests.add(e["message"]["id"])
    return max(len(requests), 1)


def model_betas(case: str, files: list[Path]) -> list[float]:
    """The β every question that asks for it gave at the case."""
    out = []
    for f in files:
        for line in f.open():
            r = json.loads(line)
            b = (r.get("answer") or {}).get("beta")
            if r["case"] == case and isinstance(b, (int, float)):
                out.append(float(b))
    return out


def arm(what: str) -> str:
    return what.rsplit(" ", 1)[0].split(" s")[0]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("cases", nargs="+")
    p.add_argument("--results", type=Path, action="append", default=[])
    args = p.parse_args()
    files = [*sparkjoy_assets.results(), *args.results]
    for case in args.cases:
        c = pilot.load(case)
        rec = json.loads((pilot.OUT / f"{case}.json").read_text())
        t = c["case"]["tokens"]
        n = turn_requests(c)
        betas = model_betas(case, files)
        print(
            f"\n=== {case}: t = {t // 1000}k, label {c['case']['expected']}, next turn {n} requests"
        )
        if betas:
            print(
                f"model β: median {statistics.median(betas):.2f}, range {min(betas):.2f}-{max(betas):.2f}, n = {len(betas)}"
            )
        contexts = {}
        for r in rec["runs"]:
            contexts.setdefault(arm(r["what"]), []).append(r["usage"].get("context", 0))
        for a, xs in contexts.items():
            print(f"  {a}: first-request context {statistics.median(xs) // 1000}k")
        for s in rec["summaries"]:
            text = pilot.formatted(s["text"])
            print(
                f"  summary: {len(text)} characters, output {s['usage'].get('output_tokens')} tokens"
            )
        judges = sorted(pilot.OUT.glob(f"{case}.judge*.json"))
        for jf in judges:
            j = json.loads(jf.read_text())
            v = j["verdict"]
            if not v:
                print("  judge gave no JSON")
                continue
            by = {}
            for label, what in j["labels"].items():
                s = v["runs"].get(label) or {}
                by.setdefault(arm(what), []).append(
                    {
                        "what": what,
                        "q": float(s.get("reaches_outcome", 0)),
                        "e": int(s.get("extra_requests", 0)),
                        "mistakes": len(s.get("mistakes") or []),
                        "errors": len(s.get("state_errors") or []),
                        "recovery": len(s.get("recovery") or []),
                        # A run the judge left unranked counts as last.
                        "rank": v["ranking"].index(label) + 1
                        if label in v["ranking"]
                        else len(j["labels"]),
                    }
                )
            print(f"  {jf.name}:")
            work = {}
            for a, rows in by.items():
                w = [r["q"] * n / (n + r["e"]) for r in rows]
                work[a] = statistics.mean(w)
                print(
                    f"    {a}: reaches {statistics.mean(r['q'] for r in rows):.2f}, extra {statistics.mean(r['e'] for r in rows):.1f}, "
                    f"mistakes {sum(r['mistakes'] for r in rows)}/{len(rows)} runs' total, state errors {sum(r['errors'] for r in rows)}, "
                    f"recovery steps {statistics.mean(r['recovery'] for r in rows):.1f}, mean rank {statistics.mean(r['rank'] for r in rows):.1f}, work {work[a]:.2f}"
                )
            full = work.get("full")
            for a in work:
                if a == "full" or not full:
                    continue
                K = statistics.median(contexts[a])
                ratio = work[a] / full
                beta = math.log(ratio) / math.log(K / t) if 0 < ratio else float("inf")
                print(
                    f"    {a} vs full: work ratio {ratio:.2f}, K/t {K / t:.2f}, implied β {beta:.2f}"
                )


if __name__ == "__main__":
    main()
