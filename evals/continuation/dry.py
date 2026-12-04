"""Build a case's bodies without sending them, and count their tokens with the
free count_tokens endpoint, which also checks that the API accepts them."""

import http.client
import json
import sys

import pilot
import run

case = sys.argv[1]
c = pilot.load(case)
fork = c["fork"]
print("next input:")
for m in c["next_input"]:
    for b in pilot.blocks_of(m):
        print(
            "  ", m["role"], b.get("type"), repr((b.get("text") or json.dumps(b))[:300])
        )
replay = pilot.real_calls(c)
print("replayable calls:", len(replay))
for k in list(replay)[:6]:
    print("   ", k[:160])
headers = run.headers_of(fork, run.credential())
summary = pilot.summary_message(
    "<summary>\n1. Primary Request and Intent:\n   placeholder\n</summary>", c
)
compacted = pilot.compacted_messages(c, summary)
n = len(fork["messages"])
full = [*fork["messages"], *c["next_input"]]
bodies = {
    "compaction": pilot.compaction_body(fork),
    "full": pilot.body_of(fork, full, [pilot.split_of(fork), n - 1, len(full) - 1]),
    "compacted (placeholder summary)": pilot.body_of(
        fork, compacted, [len(compacted) - 1]
    ),
}
if c["real_compacted"] is not None:
    rm = c["real_compacted"]["messages"]
    bodies["real compacted"] = pilot.body_of(c["real_compacted"], rm, [len(rm) - 1])
for name, body in bodies.items():
    b = {
        k: v
        for k, v in body.items()
        if k not in ("stream", "max_tokens", "context_management")
    }
    conn = http.client.HTTPSConnection("api.anthropic.com", timeout=300)
    conn.request("POST", "/v1/messages/count_tokens", json.dumps(b).encode(), headers)
    r = conn.getresponse()
    print(name, r.status, r.read()[:400])
_, system = pilot.reattached(fork)
print(
    "reattached text chars", len(system[0]["text"]), "tool additions", len(system) - 1
)
