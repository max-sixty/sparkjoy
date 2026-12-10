#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy>=2.1"]
# ///
"""Writes each real eval session's scrubbed Claude Code transcript for
publishing.

    uv run --script evals/build.py [case-id ...]

Claude Code records each request a session sends in the session's transcript
(the `api-request`, `api-request-shape` and `api-request-blob` lines). A real
case in `cases.json` names a session and the `uuid` of its turn's reply.
`build.py` slices each session through its latest case, strips private text,
thinking blocks, sidechains, progress lines, `toolUseResult` payloads, and
images outside the cases' rebuilt requests, and remaps `api-request` message
hashes so `fork_request` (used by `evals/run.py`) and `fit.transcript` /
`context.measure` both read the published transcripts directly. Only I can run
the build, since the raw transcripts are mine; it is here to show what the
transcripts hold and to add cases.

The transcripts are published in the evals' data repository
(`sparkjoy_assets.py`), so before writing one the build (`scrub_transcript`)
removes:

- each sentence that names my work outside open source, and the whole list
  item where that sentence opens one, such as a skill in Claude Code's
  listing. The terms are in a file of mine outside the repository (`TERMS`),
  one to a line, since a list here would name them, hashed or not;
- each line that holds Claude Code's own source, as a grep of its binary
  prints it;
- email addresses, other than those that name no person, private hostnames,
  page tokens and credentials;
- every image in `OMITTED_IMAGES`, plus images from earlier compacted-away
  cycles that no case's rebuilt request sends;
- every thinking block. Its signature carries reasoning the build can't read
  and is bound to the preceding prefix and generating account, so the API
  would reject it after scrubbing or on another user's key anyway;
- sidechain, `progress`, and `file-history-snapshot` lines, and the unread
  `toolUseResult` field on transcript entries (which duplicates tool outputs
  and raw base64 images).

It then searches every string again for the terms, Claude Code's source,
email addresses, and unstripped base64 image payloads outside kept image
blocks, verifies that `fork_request` on the scrubbed transcript matches the
scrubbed raw request for every case in the session, and stops on any mismatch
or leftover. Each transcript waits, named for the hash of its JSONL, until
`sparkjoy_assets.py publish` publishes it after a look at any new image kept
in a case's request.
"""

import base64
import functools
import gzip
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "model"))
import fit  # noqa: E402
import sparkjoy_assets  # noqa: E402

TERMS = Path.home() / ".claude/sparkjoy/private-terms"

# The first 12 hex digits of sha256 of each image left out: two captures that
# show a local page's token.
OMITTED_IMAGES = {"d41e653d1e22", "6ecf715fb997"}
OMITTED_IMAGE = "[An image is omitted from this request.]"

THINKING = ("thinking", "redacted_thinking")
DROP_TYPES = frozenset({"progress", "file-history-snapshot"})

# Addresses that name no person.
PUBLIC_EMAIL = re.compile(
    r"(?i)^git@github\.com$|^noreply@|@users\.noreply\.github\.com$|@example\.com$|\.example$"
)
EMAIL = re.compile(
    r"\b[A-Za-z0-9](?:[A-Za-z0-9._%+-]*[A-Za-z0-9])?@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"
)
SCRUB = [
    (re.compile(r"\b[\w-]+\.tail[0-9a-f]{4,}\.ts\.net\b"), "localhost"),
    (re.compile(r"(?<=://)[\w-]+\.local\b"), "localhost"),
    (re.compile(r"([?&]t=)[A-Za-z0-9_-]{16,}"), r"\1<token>"),
    (re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{16,}"), "<api-key>"),
    (
        re.compile(
            r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"
        ),
        "<github-token>",
    ),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "<slack-token>"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "<aws-key>"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{20,}"), "Bearer <token>"),
    (re.compile(r"\bop://[^\s\"'`)]+"), "<1password-reference>"),
]
# Claude Code ships as a bundle under its own license; a session that greps
# the installed binary pulls minified source into the transcript: its event
# names, and the functions the minifier names in three characters or fewer.
CLAUDE_CODE_SOURCE = re.compile(
    r"\btengu_\w+|\bfunction [A-Za-z_$][\w$]{0,2}\([\w$,]{0,20}\)\{"
)
# Base64 PNG, JPEG, GIF, or WebP payloads outside kept image blocks.
BASE64_IMAGE = re.compile(r"(?:iVBORw0KGgo|/9j/|R0lGOD|UklGR)[A-Za-z0-9+/]{40,}")
# The line that holds it goes whole, with its newline: grep prints a line of
# the binary for each match, and a sentence there would end wherever one of
# the bundle's strings holds ". ".
SOURCE_LINE = re.compile(rf"^.*(?:{CLAUDE_CODE_SOURCE.pattern}).*\n?", re.MULTILINE)

WORD = re.compile(r"[a-z0-9]+")
PARAGRAPH = re.compile(r"\n[ \t]*\n")
ITEM = re.compile(r"\n[ \t]*(?:[-*+]|\d+\.)[ \t]")
SENTENCE_END = re.compile(r"[.!?][\"')\]`*]*(?=\s|$)")


@functools.cache
def terms() -> frozenset[str]:
    """The private terms, each as its lowercase words joined by single spaces."""
    if not TERMS.is_file():
        sys.exit(f"{TERMS} is missing: it lists the terms the build removes.")
    lines = (
        " ".join(WORD.findall(line.lower())) for line in TERMS.read_text().splitlines()
    )
    found = frozenset(line for line in lines if line)
    if not found:
        sys.exit(f"{TERMS} lists no terms: it lists the terms the build removes.")
    return found


@functools.cache
def term_pattern() -> re.Pattern:
    """The private terms as plain text, inside words too: each one's words
    with anything but letters and digits between them, longest first."""
    return re.compile(
        "|".join(
            r"[^a-z0-9]+".join(map(re.escape, term.split()))
            for term in sorted(terms(), key=len, reverse=True)
        )
    )


def private_spans(text: str) -> list[tuple[int, int]]:
    """Where in `text` the private terms are, but for those inside an opaque
    id."""
    lower = text.lower()
    return [
        m.span()
        for m in term_pattern().finditer(lower)
        if not is_id(lower, m.start(), m.end())
    ]


def unit(text: str, start: int, end: int) -> tuple[int, int]:
    """The span to remove for a private term at `start:end`: its sentence, or
    the list item that sentence opens."""
    paragraph = max([0] + [m.end() for m in PARAGRAPH.finditer(text, 0, start)])
    # The text past `start` is searched too, as a sentence ends only where a
    # space or the end of the text follows.
    left = max(
        [paragraph]
        + [m.end() for m in SENTENCE_END.finditer(text, paragraph) if m.end() <= start]
    )
    items = [m for m in ITEM.finditer(text, 0, start)]
    stops = [len(text)] + [
        m.start() for p in (PARAGRAPH, ITEM) if (m := p.search(text, end))
    ]
    if items and items[-1].end() >= left:
        # The sentence opens a list item: the item goes, from its newline.
        return items[-1].start(), min(stops)
    sentence = SENTENCE_END.search(text, end)
    right = min(stops + ([sentence.end()] if sentence else []))
    if left == paragraph:
        # It opens its paragraph: the space after it goes too.
        while right < len(text) and text[right] in " \t\n":
            right += 1
    return left, right


def scrub_text(text: str, removed: list[str]) -> str:
    """`text` without its lines of Claude Code's source and its private
    sentences, which go on `removed`, and with emails, hostnames, tokens and
    credentials replaced."""
    removed.extend(SOURCE_LINE.findall(text))
    text = SOURCE_LINE.sub("", text)
    while spans := private_spans(text):
        left, right = unit(text, *spans[0])
        removed.append(text[left:right])
        text = text[:left] + text[right:]
    text = EMAIL.sub(
        lambda m: m.group() if PUBLIC_EMAIL.search(m.group()) else "user@example.com",
        text,
    )
    for pattern, replacement in SCRUB:
        text = pattern.sub(replacement, text)
    return text


def image_hash(value: dict) -> str | None:
    """The first 12 hex digits of sha256 for a base64 image block, or None."""
    if (
        value.get("type") == "image"
        and isinstance(value.get("source"), dict)
        and value["source"].get("type") == "base64"
    ):
        return hashlib.sha256(base64.b64decode(value["source"]["data"])).hexdigest()[
            :12
        ]
    return None


def image_hashes(value) -> set[str]:
    """The 12-hex-digit sha256 prefixes of every base64 image in `value`."""
    if isinstance(value, list):
        out: set[str] = set()
        for item in value:
            out.update(image_hashes(item))
        return out
    if isinstance(value, dict):
        if digest := image_hash(value):
            return {digest}
        out = set()
        for item in value.values():
            out.update(image_hashes(item))
        return out
    return set()


def scrub(value, removed: list[str], keep_images: set[str] | None = None):
    """`value` with what mustn't be published removed from every string in it
    (`scrub_text`), images in `OMITTED_IMAGES` (or outside `keep_images`, when
    given) replaced by a line saying so, and every thinking block dropped."""
    if isinstance(value, str):
        return scrub_text(value, removed)
    if isinstance(value, list):
        out = []
        for item in value:
            if isinstance(item, dict) and item.get("type") in THINKING:
                continue
            item = scrub(item, removed, keep_images)
            if (
                isinstance(item, dict)
                and item.get("type") == "text"
                and not item["text"].strip()
            ):
                continue
            out.append(item)
        return out
    if isinstance(value, dict):
        if digest := image_hash(value):
            if digest in OMITTED_IMAGES or (
                keep_images is not None and digest not in keep_images
            ):
                return {"type": "text", "text": OMITTED_IMAGE}
            return value
        return {k: scrub(v, removed, keep_images) for k, v in value.items()}
    return value


def strings(value):
    """Every string in a decoded JSON value except `source.data` of a base64
    image block."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)
    elif isinstance(value, dict):
        if image_hash(value) is not None:
            return
        for item in value.values():
            yield from strings(item)


def is_id(text: str, start: int, end: int) -> bool:
    """Whether `start:end` lies inside an opaque id, such as a tool call's: a
    run of 20 or more letters, digits and underscores that holds a digit."""
    while start > 0 and (text[start - 1].isalnum() or text[start - 1] == "_"):
        start -= 1
    while end < len(text) and (text[end].isalnum() or text[end] == "_"):
        end += 1
    token = text[start:end]
    return len(token) >= 20 and any(c.isdigit() for c in token)


def left_over(request: dict | list, keep_images: set[str] | None = None) -> list[str]:
    """What a search finds in `request` that mustn't be published: the private
    terms anywhere in the text, inside words too, emails that name a person,
    Claude Code's source, omitted or unkept image blocks, and base64 image
    payloads anywhere else."""
    found = []
    for digest in sorted(image_hashes(request)):
        if digest in OMITTED_IMAGES or (
            keep_images is not None and digest not in keep_images
        ):
            found.append(f"unstripped image block {digest}")
    for text in strings(request):
        lower = text.lower()
        found += [
            f"private term at {text[max(0, m.start() - 40) : m.end() + 40]!r}"
            for m in term_pattern().finditer(lower)
            if not is_id(lower, m.start(), m.end())
        ]
        found += [
            f"email {m.group()}"
            for m in EMAIL.finditer(text)
            if not PUBLIC_EMAIL.search(m.group())
        ]
        found += [
            f"Claude Code source at {text[max(0, m.start() - 40) : m.end() + 40]!r}"
            for m in CLAUDE_CODE_SOURCE.finditer(text)
        ]
        found += [
            f"unstripped base64 image at {text[max(0, m.start() - 20) : m.start() + 30]!r}"
            for m in BASE64_IMAGE.finditer(text)
        ]
    return found


def uncached(value):
    """`value` without the cache breakpoints the main thread placed."""
    if isinstance(value, dict):
        return {k: uncached(v) for k, v in value.items() if k != "cache_control"}
    if isinstance(value, list):
        return [uncached(v) for v in value]
    return value


def made_up(case: dict) -> bool:
    """Whether the case in cases.json is a frozen made-up fixture with no
    session transcript behind it."""
    return "source" not in case


def transcript_path(session: str) -> Path:
    """The raw transcript of `session` on this machine."""
    path = next(fit.PROJECTS.glob(f"*/{session}.jsonl"), None)
    if path is None:
        raise LookupError(f"no transcript of session {session}")
    return path


def entries_until(entries: list[dict], uuid: str) -> list[dict]:
    """`entries` sliced through the entry whose `uuid` matches."""
    for i, entry in enumerate(entries):
        if entry.get("uuid") == uuid:
            return entries[: i + 1]
    raise LookupError(f"entry {uuid} not found in transcript")


def session_entries(session: str, uuids: set[str]) -> list[dict]:
    """Raw entries of `session` through the latest entry in `uuids`."""
    path = transcript_path(session)
    entries, remaining = [], set(uuids)
    with path.open() as f:
        for raw in f:
            entry = json.loads(raw)
            entries.append(entry)
            remaining.discard(entry.get("uuid"))
            if not remaining:
                break
    if remaining:
        raise LookupError(f"entries {sorted(remaining)} not found in {session}")
    return entries


def fork_request(entries: list[dict]) -> dict:
    """The recorded request the turn's reply answered, with the reply after its
    messages and the main thread's cache breakpoints removed."""
    shapes = {
        e["shapeHash"]: e["shape"]
        for e in entries
        if e.get("type") == "api-request-shape"
    }
    requests, messages = fit.request_messages(entries)
    reply = entries[-1]
    if "requestRef" not in reply:
        raise LookupError("its session has no request records")
    request = requests[reply["requestRef"]]
    r = request
    while r.get("base"):
        if r["base"] not in requests:
            raise LookupError(f"the record of request {r['base']} is missing")
        r = requests[r["base"]]
    rebuilt = messages(request["id"])
    if None in rebuilt:
        raise LookupError(
            f"message {rebuilt.index(None)} of the recorded request is in no blob or line"
        )
    blocks = [
        b
        for e in entries
        if e.get("type") == "assistant"
        and e["message"].get("id") == reply["message"]["id"]
        for b in e["message"]["content"]
    ]
    shape = shapes[request["shapeHash"]]
    return uncached(
        {
            # The Claude Code release that recorded the request.
            "version": request["version"],
            "params": request["params"],
            "system": shape["system"],
            "tools": shape["tools"],
            "messages": [*rebuilt, {"role": "assistant", "content": blocks}],
        }
    )


def scrub_transcript(
    entries: list[dict], keep_images: set[str] | None = None
) -> tuple[list[dict], list[str]]:
    """Scrub a Claude Code JSONL transcript while keeping `api-request` message
    hashes valid for `fit.request_messages` and `fork_request`."""
    removed: list[str] = []
    _, messages = fit.request_messages(entries)
    out: list[dict] = []

    for entry in entries:
        if entry.get("isSidechain") or entry.get("type") in DROP_TYPES:
            continue
        cleaned = scrub(
            {k: v for k, v in entry.items() if k != "toolUseResult"},
            removed,
            keep_images,
        )
        kind = cleaned.get("type")
        if kind == "api-request-blob":
            cleaned["hash"] = fit.digest(cleaned["message"])
        elif kind == "api-request":
            msgs = messages(cleaned["id"])
            tail_msgs = msgs[len(msgs) - len(cleaned["tail"]) :]
            if None in tail_msgs:
                raise RuntimeError(
                    f"api-request {cleaned['id']}: unresolved message in tail"
                )
            cleaned["tail"] = [fit.digest(scrub(m, [], keep_images)) for m in tail_msgs]
        out.append(cleaned)
    return out, removed


def build_session(session: str, scases: list[dict]) -> Path:
    """Scrub `session` through its latest eval case, verify every case in
    `scases`, and leave the gzipped JSONL waiting to publish."""
    raw_entries = session_entries(session, {c["source"]["uuid"] for c in scases})
    raw_requests: dict[str, dict] = {}
    keep_images: set[str] = set()
    for case in scases:
        sliced = entries_until(raw_entries, case["source"]["uuid"])
        # The question states the context's size as the plugin does: what the
        # reply's request held, not counting the reply.
        usage = sliced[-1]["message"]["usage"]
        size = sum(
            usage.get(k) or 0
            for k in (
                "input_tokens",
                "cache_read_input_tokens",
                "cache_creation_input_tokens",
            )
        )
        if case["tokens"] != size:
            raise SystemExit(
                f"{case['id']}: cases.json says {case['tokens']} tokens, but the reply's request held {size}"
            )
        req = fork_request(sliced)
        raw_requests[case["id"]] = req
        keep_images.update(image_hashes(req) - OMITTED_IMAGES)

    scrubbed, removed = scrub_transcript(raw_entries, keep_images)
    if found := left_over(scrubbed, keep_images):
        raise SystemExit(f"{session}: " + "\n".join(found))
    for case in scases:
        expected = scrub(raw_requests[case["id"]], [])
        got = fork_request(entries_until(scrubbed, case["source"]["uuid"]))
        if got != expected:
            raise SystemExit(
                f"{case['id']}: scrubbed transcript rebuilt a different request than scrub()"
            )
    body = (
        "\n".join(json.dumps(entry, ensure_ascii=False) for entry in scrubbed) + "\n"
    ).encode()
    target = sparkjoy_assets.wait(
        f"evals/transcripts/{session}",
        body,
        # mtime=0, and no file name in the header, so that an unchanged
        # transcript writes the same bytes.
        gzip.compress(body, compresslevel=9, mtime=0),
        ".jsonl.gz",
    )
    print(
        f"{session[:8]} ({len(scases)} cases): {target.stat().st_size / 1e6:.1f} MB, "
        f"{len(removed)} sentences and lines ({sum(map(len, removed))} characters) removed, "
        f"{len(keep_images)} images"
    )
    return target


def main() -> None:
    cases = json.loads((HERE / "cases.json").read_text())
    wanted = set(sys.argv[1:])
    if unknown := wanted - {c["id"] for c in cases}:
        sys.exit(f"Unknown cases: {sorted(unknown)}")
    by_session: dict[str, list[dict]] = {}
    for case in cases:
        if made_up(case):
            if wanted and case["id"] in wanted:
                print(f"{case['id']}: frozen made-up fixture in sparkjoy-assets")
            continue
        by_session.setdefault(case["source"]["session"], []).append(case)
    for session, scases in by_session.items():
        if wanted and not any(c["id"] in wanted for c in scases):
            continue
        build_session(session, scases)


if __name__ == "__main__":
    main()
