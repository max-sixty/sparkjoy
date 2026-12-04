"""Takes out of a text what evals/build.py keeps out of a published request:
`uvx pytest tests`. It needs uv."""

import json
import subprocess

from test_report import ROOT, isolated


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
