"""Runs evals/build.py's checks on its inputs, and takes out of a text what it keeps out of a
published request: `uvx pytest tests`. It needs uv."""

import json
import subprocess

from test_report import ROOT, isolated


def test_unknown_case_stops(tmp_path):
    """A case id cases.json doesn't have stops the build with its name, rather than building
    nothing and succeeding."""
    run = subprocess.run(
        ["uv", "run", "--script", ROOT / "evals/build.py", "no-such-case"],
        capture_output=True,
        text=True,
        env=isolated(tmp_path),
    )
    assert run.returncode != 0
    assert "Unknown cases: ['no-such-case']" in run.stderr


def test_empty_terms_stops(tmp_path):
    """A private-terms file with no terms stops the build with a message, rather than compiling
    an empty pattern that matches everywhere."""
    terms = tmp_path / "private-terms"
    terms.write_text("\n  \n")
    code = (
        "import pathlib, sys; sys.path.insert(0, 'evals'); import build; "
        "build.TERMS = pathlib.Path(sys.argv[1]); build.private_spans('some text')"
    )
    run = subprocess.run(
        [
            *("uv", "run", "--no-project", "--with-requirements", "evals/build.py"),
            *("python", "-c", code, str(terms)),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=isolated(tmp_path),
    )
    assert run.returncode != 0
    assert "lists no terms" in run.stderr


def test_a_line_of_claude_codes_source_goes_whole_and_a_private_term_its_sentence(
    tmp_path,
):
    """A minified bundle's strings hold ". ", so a sentence there would end
    inside a line of grep's output and leave the rest of it."""
    terms = tmp_path / "private-terms"
    terms.write_text("acme corp\n")
    grep = (
        'var A=1;throw Error("Failed to load. Try again");let k=require("x");'
        'function Ab(c){return c.y}const z=()=>{fetch("/v1/messages")};'
        'Error("Done. Now")+q.map(e=>e*2)'
    )
    text = f"grep output:\n{grep}\n\nWe met Acme Corp. They liked it."
    code = (
        "import json, pathlib, sys; sys.path.insert(0, 'evals'); import build; "
        "build.TERMS = pathlib.Path(sys.argv[1]); removed = []; "
        "print(json.dumps([build.scrub_text(sys.argv[2], removed), removed]))"
    )
    run = subprocess.run(
        [
            *("uv", "run", "--no-project", "--with-requirements", "evals/build.py"),
            *("python", "-c", code, str(terms), text),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=isolated(tmp_path),
        check=True,
    )
    assert json.loads(run.stdout) == [
        "grep output:\n\nThey liked it.",
        [f"{grep}\n", "We met Acme Corp. "],
    ]


def test_scrub_transcript_remaps_hashes_and_omits_non_eval_images(tmp_path):
    """Scrubbing a JSONL transcript drops sidechains, progress lines, thinking
    blocks, and `toolUseResult` copies, scrubs private terms, omits images
    outside `keep_images`, preserves `api-request` hash chains (with blob
    precedence over rebuilt messages), and rebuilds the same `fork_request`
    payload as `scrub(fork_request(raw))`."""
    terms = tmp_path / "private-terms"
    terms.write_text("acme corp\n")
    code = """
import base64, hashlib, json, pathlib, sys
sys.path[:0] = ["evals", "model"]
import build, fit

build.TERMS = pathlib.Path(sys.argv[1])
keep_b64 = base64.b64encode(b"\\x89PNG\\r\\n\\x1a\\n\\x00\\x00\\x00\\rIHDR" + b"keep-image-bytes" * 4).decode()
drop_b64 = base64.b64encode(b"\\x89PNG\\r\\n\\x1a\\n\\x00\\x00\\x00\\rIHDR" + b"drop-image-bytes" * 4).decode()
keep_h = hashlib.sha256(base64.b64decode(keep_b64)).hexdigest()[:12]

u1_content = [
    {"type": "text", "text": "Hello from Acme Corp. Keep this sentence."},
    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": keep_b64}},
    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": drop_b64}},
]
# Blob stored with str content under list-form hash (mirrors Claude Code transcripts).
u2_str = "follow up"
u2_list_hash = fit.digest({"role": "user", "content": [{"type": "text", "text": u2_str}]})
a1_blocks = [
    {"type": "thinking", "thinking": "secret thought", "signature": "sig"},
    {"type": "text", "text": "Sure, noted."},
]
h_u1 = fit.digest({"role": "user", "content": u1_content})
h_a1 = fit.digest({"role": "assistant", "content": a1_blocks})

entries = [
    {"type": "api-request-shape", "shapeHash": "s1", "shape": {
        "system": [{"type": "text", "text": "System note about Acme Corp. Stay public."}],
        "tools": [],
    }},
    {"type": "progress", "uuid": "p1", "data": "Acme Corp progress"},
    {"type": "user", "uuid": "sc1", "isSidechain": True, "message": {"role": "user", "content": "Acme Corp sidechain"}},
    {"type": "user", "uuid": "u1", "message": {"role": "user", "content": u1_content},
     "toolUseResult": {"type": "image", "file": {"base64": drop_b64}}},
    {"type": "assistant", "uuid": "a1", "message": {"id": "m1", "role": "assistant", "content": a1_blocks}},
    {"type": "api-request-blob", "hash": u2_list_hash, "message": {"role": "user", "content": u2_str}},
    {"type": "user", "uuid": "u2", "message": {"role": "user", "content": u2_str}},
    {"type": "api-request", "id": "r1", "version": "2.1.336", "params": {"model": "claude-opus-5-5"},
     "shapeHash": "s1", "tail": [h_u1, h_a1, u2_list_hash]},
    {"type": "assistant", "uuid": "a2", "requestRef": "r1", "message": {
        "id": "m2", "role": "assistant", "content": [
            {"type": "thinking", "thinking": "final thought", "signature": "sig2"},
            {"type": "text", "text": "Done."},
        ]
    }},
]

raw_req = build.fork_request(entries)
scrubbed, _ = build.scrub_transcript(entries, keep_images={keep_h})
assert build.left_over(scrubbed, keep_images={keep_h}) == []
assert all(
    e.get("type") != "progress"
    and not e.get("isSidechain")
    and "toolUseResult" not in e
    for e in scrubbed
)
assert drop_b64 not in json.dumps(scrubbed)
# Confirm left_over catches an unstripped base64 PNG even inside a type:image
# dict with an unfamiliar shape, and rejects unkept image blocks.
assert build.left_over([{"type": "image", "file": {"base64": drop_b64}}])
assert build.left_over(
    [{"type": "image", "source": {"type": "base64", "data": drop_b64}}],
    keep_images={keep_h},
)
got = build.fork_request(build.entries_until(scrubbed, "a2"))
expected = build.scrub(raw_req, [], keep_images={keep_h})
assert got == expected, f"mismatch:\\n{got}\\nvs\\n{expected}"
assert got["messages"][2]["content"] == u2_str
assert build.image_hashes(scrubbed) == {keep_h}
print("OK")
"""
    run = subprocess.run(
        [
            *("uv", "run", "--no-project", "--with-requirements", "evals/build.py"),
            *("python", "-c", code, str(terms)),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=isolated(tmp_path),
        check=True,
    )
    assert run.stdout.strip() == "OK"
