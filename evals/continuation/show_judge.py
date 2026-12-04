"""Print a judge's verdict for each run, grouped by arm."""

import json
import sys

import pilot

case, name = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "judge0"
j = json.loads((pilot.OUT / f"{case}.{name}.json").read_text())
v = j["verdict"]
for label, what in sorted(j["labels"].items(), key=lambda x: x[1]):
    s = v["runs"][label]
    rank = v["ranking"].index(label) + 1 if label in v["ranking"] else None
    print(
        f"===== {what} ({label}) rank {rank} reaches {s['reaches_outcome']} extra {s['extra_requests']}"
    )
    for k in ("state_errors", "mistakes", "recovery"):
        for x in s.get(k) or []:
            print(f"  {k}: {x}")
    print(f"  note: {s.get('note')}")
