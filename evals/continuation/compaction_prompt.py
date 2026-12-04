"""Claude Code's compaction prompt, assembled from the installed binary's JS as
its main compaction path (`NYr`, with no custom instructions, no reworded flag
and no messages from another session) builds it: Jx(Yx) + Zx + tA(Yx).

    python evals/continuation/compaction_prompt.py

The names are those of Claude Code 2.1.336's minified bundle. 2.1.337 renamed
them, and `assemble` fails on it, so a run on a later release first needs
`assemble` rebuilt against that release's bundle, with the prompt's parts
checked again. The prompt is written to .tmp/continuation/, out of the
repository, since it is Claude Code's own text.
Claude Code sends it as a user message after the messages it summarizes, and
records neither in the transcript (`skipTranscript`).
"""

import re
from pathlib import Path

BINARY = Path.home() / ".local/share/claude-stable/bin/claude"
OUT = Path(__file__).resolve().parents[2] / ".tmp/continuation/compaction_prompt.txt"


def assemble() -> str:
    data = BINARY.read_bytes()
    anchor = data.find(b'var qx="CRITICAL: Respond with TEXT ONLY"')
    assert anchor != -1, "the bundle has moved on from 2.1.336's names"
    js = data[anchor - 200 : anchor + 40_000].decode("utf-8", "replace")

    def template(name: str) -> str:
        m = re.search(rf"[,\s]{name}=`(.*?)`", js, re.S)
        assert m, name
        return m[1]

    def string(name: str) -> str:
        m = re.search(rf"[,\s]{name}=(['\"])(.*?)\1[,;]", js, re.S)
        assert m, name
        return m[2]

    def fn(name: str) -> str:
        m = re.search(rf"function {name}\(e\)\{{return`(.*?)`(\+`(.*?)`)?\}}", js, re.S)
        assert m, name
        return m[1] + (m[3] or "")

    qx, yx, dl, ll = string("qx"), string("Yx"), string("dl"), string("ll")
    jh = template("jh").replace("${ll}", ll)
    zx = template("Zx").replace("${jh}", jh).replace("${dl}", dl)
    jx = fn("Jx").replace("${qx}", qx).replace("${e}", yx)
    ta = fn("tA").replace("${e}", yx)

    def unescaped(s: str) -> str:
        return re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), s)

    prompt = unescaped(jx + zx + ta)
    assert "\\" not in prompt
    # NYr appends ll and dl only where the base prompt lacks them; Zx holds both.
    assert unescaped(ll) in prompt and unescaped(dl).strip() in prompt
    return prompt


def prompt() -> str:
    """The prompt, assembled once and kept in OUT."""
    if not OUT.exists():
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(assemble())
    return OUT.read_text()


if __name__ == "__main__":
    text = prompt()
    print(f"{len(text)} characters in {OUT}")
