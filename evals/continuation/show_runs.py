"""Print a case's runs: each step's calls and text."""

import json
import sys

import pilot

case = sys.argv[1]
which = sys.argv[2] if len(sys.argv) > 2 else ""
limit = int(sys.argv[3]) if len(sys.argv) > 3 else 4000
r = json.loads((pilot.OUT / f"{case}.json").read_text())
for x in r["runs"]:
    if which not in x["what"]:
        continue
    print("=====", x["what"], "context", x["usage"].get("context"))
    for st in x["steps"]:
        for c in st["calls"]:
            print(f"  [{c['answered']}] {c['name']} {json.dumps(c['input'])[:220]}")
        if st["text"].strip():
            print("  TEXT:", st["text"][:limit])
