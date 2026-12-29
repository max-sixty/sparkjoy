"""The compaction model of docs/cost-model.md, fitted to Claude Code sessions: reading the
transcripts, measuring the model's parameters, and replaying the sessions under other policies.
docs.py fits it to my sessions for the docs, and report.py to the user's.

It reads the main thread of each interactive session (`claude -p` runs are left out). Only
transcripts modified since the window's start are opened, and `read` lowers the process's
priority, since a full scan of ~/.claude/projects is heavy.
"""

import hashlib
import json
import os
import re
import time
import urllib.request
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import suppress
from dataclasses import dataclass, fields, replace
from datetime import UTC, datetime, timedelta
from functools import cache
from itertools import repeat
from pathlib import Path

import numpy as np

# $/MTok: input, output, 5-minute cache write, 1-hour cache write, cache read.
# https://platform.claude.com/docs/en/about-claude/pricing (December 2026), for the models with a
# 1M context window, where sparkjoy acts. Of these only Claude Haiku 5.5 has a long-context tier,
# from 100k, and its row is that tier's: the context after a compaction is above 100k, so nearly
# every request is. `list_price` looks up any other Claude model.
PRICES = {
    "claude-opus-5-6": (4, 20, 5, 8, 0.20),
    "claude-sonnet-5-6": (2, 10, 2.5, 4, 0.10),
    "claude-opus-5-5": (4, 20, 5, 8, 0.20),
    "claude-sonnet-5-5": (2, 10, 2.5, 4, 0.10),
    "claude-fable-5-2": (8, 40, 10, 16, 0.20),
    "claude-fable-5-1": (10, 50, 12.5, 20, 0.25),
    "claude-fable-5": (10, 50, 12.5, 20, 1),
    "claude-mythos-5-2": (8, 40, 10, 16, 0.20),
    "claude-mythos-5-1": (10, 50, 12.5, 20, 0.25),
    "claude-mythos-5": (10, 50, 12.5, 20, 1),
    "claude-opus-5": (5, 25, 6.25, 10, 0.50),
    "claude-opus-4-8": (5, 25, 6.25, 10, 0.50),
    "claude-opus-4-7": (5, 25, 6.25, 10, 0.50),
    "claude-opus-4-6": (5, 25, 6.25, 10, 0.50),
    "claude-sonnet-5": (2, 10, 2.5, 4, 0.20),
    "claude-sonnet-4-6": (3, 15, 3.75, 6, 0.30),
    "claude-haiku-5-5": (0.5, 2.5, 0.625, 1, 0.05),  # its long-context tier, above 100k
}
# Anthropic publishes its prices only as a page to read. models.dev, which Pi's model list also
# draws on, publishes them as data, and lists a new model on the day it is released.
MODELS_DEV = "https://models.dev/api.json"
CONFIG = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
PROJECTS = CONFIG / "projects"
# sparkjoy's data folder, where hooks/register.ts keeps its log and /sparkjoy report saves the figures
# it reads, unless --data names another: sparkjoy's skills pass the ${CLAUDE_PLUGIN_DATA} Claude Code
# substitutes in their text, and this is the folder Claude Code gives sparkjoy installed from its
# own marketplace. Not $CLAUDE_PLUGIN_DATA itself: a session's shell can hold another plugin's.
DATA = CONFIG / "plugins" / "data" / "sparkjoy-sparkjoy"
WINDOW = 1_000_000
AUTO = 967_000  # the end of a 1M context window (1M minus Claude Code's 33k buffer)
# Where Claude Code's default compacts a 1M-context model since 2.1.334 (1 December 2026), after any
# request: its sessions then compacted at 366.6k to 372.7k, on a window of about 400k.
DEFAULT = 367_000
SPAN = 20  # requests over which re-reads after a compaction are counted
# What the first request after a compaction grew by, at most, as though the session hadn't compacted:
# its growth can't be told from the compacted prompt, so a new message's worth stands in for it.
NEW_MESSAGE = 4_000
# β, the exponent of a request's effectiveness at context x, (x / WINDOW)^β: each doubling of the
# context makes a request 2^β times as effective, and at 0 every request is equally effective. No
# session measures it, so the cost model takes this base case (where a request at 250k gets half as
# much done as one at 1M); sensitivity to β is reported beside the measured parameters'. The
# replays take β from logged checks and the lines fitted to them instead (`judged_betas`). The
# threshold chart draws the most efficient threshold at each of CHART_BETAS.
BASE = 0.5
# The cost model's base case for β in the remainder of a turn interrupted by a mid-turn compaction,
# when higher than the turn's own β. `/sparkjoy report`'s comparison uses the mean β of mid-turn
# samples instead (`report.beta_lines`).
MID_BETA = 1.5
CHART_BETAS = tuple(i / 20 for i in range(21))
# From below K, where every turn end compacts, to just short of AUTO.
THRESHOLDS = np.arange(50_000, 960_001, 10_000)
DRAWS = 200  # bootstrap resamples of sessions
IDLE = {
    3600: 55 * 60,
    300: 4 * 60,
}  # seconds idle before sparkjoy asks, by cache lifetime (IDLE_MS, hooks/decision.ts)
# The line sparkjoy writes in the transcript for each verdict (`verdictLine` in hooks/decision.ts),
# under its current name and the one it had before it was published. A failure's line, and pre-β
# lines written before sparkjoy had a structured log, put a colon before their reason. A question
# that missed the prompt cache (MISSED in hooks/decision.ts) says how much of its input it read
# from it, then may say more. Where the answer gave β, the line ends by comparing it with the
# threshold, which stays part of the reason here: sparkjoy's log holds both as numbers.
VERDICT = re.compile(
    r"(?P<plugin>sparkjoy|compact-when-done): (?:"
    r"(?P<kind>Compacting|Would compact|Kept|Unreadable verdict|No verdict|Dropped the verdict) "
    r"at (?P<tokens>\d+)k tokens(?:, idle (?P<idle>\d+) minutes)?"
    r"(?:, after missing the prompt cache[^(]* \(read (?P<read>\d+)k of (?P<input>\d+)k(?:;[^)]*)?\))?"
    r"|Failed)(?: · |: )(?P<reason>.*)",
    re.S,
)
# Every line sparkjoy writes in the transcript, under either name, and those Claude Code writes
# about it there.
LINE = ("sparkjoy: ", "compact-when-done: ")
# The line sparkjoy writes as it starts a compaction: its verdict to compact, or, after Claude Code
# restarted before one landed, that it is finishing it (`resume` in hooks/register.ts).
COMPACTING = re.compile(
    r"(?:sparkjoy|compact-when-done): (?:Compacting|Finishing the compaction) at "
)
# The row a typed `/compact` draws. Until 8 November 2026 sparkjoy compacted by running `/compact`,
# which drew one too, beside its line. It does so again in the desktop app, where the row names it
# as its origin.
TYPED = "<command-name>/compact</command-name>"
# How Claude Code was started, as its transcripts name it, for the sessions a person is at: in a
# terminal, and in the desktop app. A `claude -p` run or an SDK host has another name.
ATTENDED = ("cli", "claude-desktop")
# The note Claude Code appends to a compaction's summary, on where the transcript is and what to do
# next.
SUMMARY_END = "\nIf you need specific details from before compaction"
# How long before a compaction starts each mark of its origin may have been logged, in seconds; a
# mark logged after it ended is another compaction's. A mark is placed by when it was logged rather
# than where: Claude Code can log the end of the turn a compaction follows, the mark among it, after
# the compaction's boundary. Of sparkjoy's 1,352 compactions in my sessions from 16 October to 27
# November 2026, all but 10 began within a second of its line and the rest within 60 s; 411 of the
# 421 typed `/compact` rows lie within a second of the start and the rest within 10 s; Claude
# Code's line about an idle compaction follows its boundary within 10 s.
BEFORE = {"sparkjoy": 60, "typed": 10}
IDLE_LINE = 10
KINDS = {
    "Compacting": "compacted",
    "Didn't compact": "compacted",
    "Would compact": "would compact",
    "Kept": "kept",
    "Unreadable verdict": "unreadable",
    "No verdict": "no verdict",
    "Dropped the verdict": "dropped",
    "Failed": "failed",
}
# The folder in sparkjoy's data folder of its log, whose records LOG in hooks/register.ts describes.
# Where a session has one, it is what `transcript` reads sparkjoy's verdicts and compactions from;
# the lines and marks above stand for it in sessions from before it, and a line for a verdict whose
# record was never written.
LOG = "log"

# Where a session's name comes from, in order of preference: one the user gave it, then
# the ones Claude Code generates. Failing all three, its first prompt names it.
TITLES = {
    "custom-title": "customTitle",
    "ai-title": "aiTitle",
    "agent-name": "agentName",
}

# Request kinds. A FIRST request opens the session; a USER request is the first
# after a compaction no replayed arm decides, which every arm keeps: one the user
# typed, or one another tool made; a POLICY request is the first after one that
# sparkjoy or Claude Code's auto-compaction made, which each arm decides for
# itself; NORMAL is every other request.
FIRST, USER, POLICY, NORMAL = range(4)


@dataclass
class TurnEnd:
    """What sparkjoy logged of a question at a turn end that asked for β: the figures and bias its
    threshold took, that threshold, and Claude's answer."""

    figures: dict  # by the names of their constants in hooks/decision.ts
    bias: float
    window: int  # the context window the threshold took
    threshold: float  # the β below which the question said to compact, to two decimals
    beta: float  # β in Claude's answer
    compact: bool
    compacts_at: int | None = None  # where the harness auto-compacts, when logged


@dataclass
class Verdict:
    """One line sparkjoy wrote in a session's transcript."""

    t: float  # seconds since the epoch
    plugin: str  # the name it was written under; as compact-when-done, it logged only compactions
    kind: str  # one of KINDS' values
    tokens: int | None  # the context it was asked at; a failure doesn't say
    idle: (
        int | None
    )  # minutes the session had sat idle, when it was asked for that reason
    reason: str
    missed: tuple | None = (
        None  # tokens of its question's input read from the cache, and in all, when it missed
    )
    turn_end: TurnEnd | None = (
        None  # from sparkjoy's log, where its question asked for β
    )
    # Whether sparkjoy's log records its question's use of the prompt cache, as it does for each
    # question since 28 November 2026. A line says so only when the question missed, so a line
    # alone can't tell a hit from a question asked before lines said it.
    measured: bool = False
    # The β its answer gave, and the β below which its check said to compact, each where
    # sparkjoy's log records one.
    beta: float | None = None
    threshold: float | None = None
    # A sample's chance of being asked (`sampleChance` in hooks/decision.ts), as its record logs it.
    chance: float | None = None


@dataclass
class Session:
    path: Path  # its transcript
    title: str
    model: str  # the model most of its requests used
    version: str  # the Claude Code release that wrote its last request
    background: bool  # it ran in the background (`claude --bg`), where Claude Code compacts no idle session itself
    verdicts: list  # what sparkjoy logged
    # sparkjoy's samples in the middle of a turn (`sample` records), which cost what a question does
    # and decide nothing.
    samples: list
    # Its samples at turn ends below where it asks (`sample` records at a turn end), which cost what
    # a question does, decide nothing, and give the β of the turn after them (`judged`).
    turn_end_samples: list
    lines: list  # every line in `LINE`, as (seconds since the epoch, text)
    t: np.ndarray  # when each request started, in seconds since the epoch
    done: np.ndarray  # when the last block of each request's reply was logged
    # When the prompt cache was last used after each request: its reply, or the last refresh Pi sent
    # before the next to keep the cache warm.
    used: np.ndarray
    made: np.ndarray  # who made the compaction just before the request (`origin`), or "" where none did
    # When that compaction started, in seconds since the epoch, or NaN where none did.
    began: np.ndarray
    kind: np.ndarray  # one of the request kinds above
    size: np.ndarray  # prompt tokens: uncached input + cache read + cache write
    read: np.ndarray  # cache-read tokens
    write: np.ndarray  # cache-write tokens
    write5: np.ndarray  # cache-write tokens at the five-minute lifetime
    write1h: np.ndarray  # cache-write tokens at the one-hour lifetime
    inp: np.ndarray  # uncached input tokens
    out: np.ndarray  # output tokens
    grew: np.ndarray  # tokens the context gained since the request before
    recent: np.ndarray  # among the SPAN requests after a compaction
    # Seconds since the request before, or since Pi last refreshed the cache after it.
    gap: np.ndarray
    # Seconds sparkjoy's idle timer could run after the turn end before this request: from that
    # reply to what started this request's turn, or to the session's end (`exited`) if sooner; or 0.
    idle: np.ndarray
    rewrote: np.ndarray  # the log shows the whole context written again
    end: np.ndarray  # the request ended a turn (stop_reason end_turn)
    begins: np.ndarray  # the first request after a prompt or a turn end
    ttl: int  # the cache lifetime the session's writes used, in seconds
    durations: list  # seconds each logged compaction took
    reads: list  # the files each request read with the Read tool
    calls: list  # each request's tool calls, as (name, digest of the input, the file_path it names or None)
    failed: list  # each request's tool calls whose result was an error, as the result's opening text
    said: list  # what the user typed, as (seconds since the epoch, text, whether it came mid-turn)
    compactions: list  # (seconds since the epoch, its origin (`origin`), tokens before)
    summaries: (
        list  # the characters of each compaction's summary, as its request wrote it
    )
    resumed: (
        float | None
    )  # when its first request after the window was logged, or None if none was
    # When the session's next turn started after the window's last request, in the window or after
    # it: the first prompt or request after that request's reply; None where neither came.
    returned: float | None
    # When sparkjoy logged the session's end (session.end) after that request, which stops its idle
    # timer; None where it logged none.
    exited: float | None
    until: float  # the end of the window it was read in, in seconds since the epoch
    session_id: str = (
        ""  # unique identifier within the report (path.stem for Claude Code)
    )
    harness: str = "claude"  # "claude", "pi", or "durable"
    # Per-session prices derived from logged usage.cost / verdict figures; None falls back to `list_price`.
    prices: "Prices | None" = None
    window: int = WINDOW  # model context window, in tokens
    auto: int = AUTO  # context size at which the harness auto-compacts without sparkjoy
    # Compaction summary output tokens where measured directly or estimated without Claude Code's
    # dropped analysis block; None uses SUMMARY_TOKENS * median(summaries).
    summary_tokens: list | None = None
    # Precomputed subagent cost in dollars for harnesses storing subagent usage inline (Pi, Pi Durable);
    # None on Claude Code, where `subagents()` reads separate files, or when an unpriced subagent ran.
    subagent_usd: float | None = None
    # Per-session sparkjoy mode observed in this window ("on", "classify", "off", or "" when no
    # sparkjoy log or verdict was observed), and whether lifecycle logs (session.start /
    # turn.complete) were written for this session.
    mode: str = ""
    lifecycle_logged: bool = False
    # Each turn end sparkjoy logged, as the context it measured there (None before Claude Code had)
    # and why it asked nothing (`skipped`, None where it asked).
    logged_turns: tuple = ()


@dataclass(frozen=True)
class Prices:
    """Each kind of token in cached reads: uncached input, output, and a cache write at `ttl`."""

    input: float
    output: float
    write: float
    read: float  # $ per token


MODEL = "claude-opus-5-5"  # whose list prices the docs' figures are at


def model_key(model):
    """The Claude model whose id `model` holds, as the ids providers give hold it: Amazon Bedrock's
    (`us.anthropic.claude-opus-5-5-v1:0`, or an inference profile's ARN), Google Vertex AI's
    (`claude-opus-5-5@20261101`) and a gateway's, prefixed and dotted
    (`anthropic/claude-opus-5.5`). Any other id, such as a gateway's alias, stays as it is, with no
    price here."""
    if not model:
        return model
    dashed = re.sub(r"(?<=\d)\.(?=\d)", "-", model)
    held = re.search(r"claude-[a-z]+-\d{1,2}(?!\d)(-\d{1,2}(?!\d))?", dashed)
    return held[0] if held else model


def list_price(model):
    """`model`'s row of PRICES, or for a Claude model it doesn't hold, one from models.dev; None
    where neither has it."""
    if model in PRICES or not (model or "").startswith("claude-"):
        return PRICES.get(model)
    return models_dev().get(model)


@cache
def models_dev():
    """A row like PRICES' for each Anthropic model that models.dev lists, or none where its list
    can't be fetched or read. Where a model has a long-context tier, the row is that tier's.
    models.dev gives the price of a 5-minute cache write; a 1-hour one costs twice the input price
    on every model."""
    # It refuses Python's own user-agent.
    request = urllib.request.Request(MODELS_DEV, headers={"User-Agent": "sparkjoy"})
    try:
        with urllib.request.urlopen(request, timeout=10) as reply:
            models = json.load(reply)["anthropic"]["models"]
        costs = {k: m["cost"].get("tiers", [m["cost"]])[-1] for k, m in models.items()}
        return {
            k: (
                c["input"],
                c["output"],
                c["cache_write"],
                2 * c["input"],
                c["cache_read"],
            )
            for k, c in costs.items()
        }
    except (OSError, ValueError, KeyError):
        return {}


def prices(model, ttl):
    i, o, w5, w1, r = list_price(model)
    return Prices(i / r, o / r, (w5 if ttl == 300 else w1) / r, r * 1e-6)


def session_prices(s):
    """Prices for session `s`: its own derived `Prices` if present, else its model's list prices at
    `s.ttl`, else None."""
    if s.prices is not None:
        return s.prices
    return prices(s.model, s.ttl) if list_price(s.model) else None


# Every figure the README and docs/cost-model.md quote, by section, as docs.py writes them.
DOC_FIGURES = Path(__file__).parents[1] / "docs" / "figures.json"


def jsonable(v):
    """`v` as JSON holds it: NumPy values as Python's, and an infinite threshold, one never reached,
    as null."""
    if isinstance(v, dict):
        return {str(k): jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, np.ndarray)):
        return [jsonable(x) for x in v]
    if v is None or isinstance(v, (bool, str)):
        return v
    if isinstance(v, np.bool_):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    v = float(v)
    return None if not np.isfinite(v) else v


def save_figures(sections):
    """Write `sections`, as {name: figures}, to DOC_FIGURES. A list of numbers, such as an interval,
    takes one line."""
    text = json.dumps(jsonable(sections), indent=2, ensure_ascii=False, allow_nan=False)
    text = re.sub(
        r"\[\n\s+([-\d.e+,\snul]+?)\n\s*\]",
        lambda m: "[" + ", ".join(v.strip() for v in m[1].split(",")) + "]",
        text,
    )
    DOC_FIGURES.write_text(text + "\n", encoding="utf-8")


def projects_arg(ap):
    """The argument that says where the transcripts are."""
    ap.add_argument(
        "--projects",
        type=Path,
        default=PROJECTS,
        help="where Claude Code keeps transcripts (default: %(default)s)",
    )


def parse_window(a):
    """Lower process priority where supported and resolve `[since, until)` from parsed CLI args."""
    # Windows has no `os.nice`, and a sandbox, such as Claude Code's on macOS, can refuse it.
    with suppress(AttributeError, OSError):
        os.nice(10)
    since = (
        datetime.fromisoformat(a.since).astimezone(UTC)
        if a.since
        else datetime.now(UTC) - timedelta(days=14)
    )
    until = (
        datetime.fromisoformat(a.until).astimezone(UTC)
        if a.until
        else datetime.now(UTC)
    )
    return since, until


def read(a):
    """The sessions `a` chose, and the window, read at low priority where the system allows it
    (`parse_window`)."""
    since, until = parse_window(a)
    return load(a.projects, since, until), since, until


def usual(values):
    """The most common of `values`."""
    return Counter(values).most_common(1)[0][0]


def text_of(content):
    """The text of a message's content, which is a string or a list of blocks."""
    if isinstance(content, str):
        return content
    return "\n".join(
        b.get("text") or ""
        for b in content or []
        if isinstance(b, dict) and b.get("type") == "text"
    )


def typed(e):
    """The text of a user line the user typed, or None: a skill body, another agent's message, a
    compaction's summary, a task notification and a slash command are not."""
    if e.get("isMeta") or e.get("isCompactSummary"):
        return None
    text = text_of((e.get("message") or {}).get("content"))
    # Some releases log another session's message, or a plugin's, without isMeta.
    return (
        text
        if text
        and not text.startswith(("<", "Another Claude session sent a message"))
        and not re.match(r"The [\w-]+ plugin sent a message", text)
        else None
    )


def digest(message):
    """A message's hash, as Claude Code's request records name it: sha256 of its JSON, keys sorted
    and compact."""
    return hashlib.sha256(
        json.dumps(
            message, separators=(",", ":"), sort_keys=True, ensure_ascii=False
        ).encode()
    ).hexdigest()


def request_messages(lines):
    """The requests a transcript records, by id, and a function giving a request's messages in
    order, each None where neither a blob nor the transcript's lines hold it.

    An `api-request` record lists its messages as its base's first `keep` and then the hashes of its
    `tail`. An `api-request-blob` holds a message by its hash; the rest are rebuilt from the user and
    assistant lines, whose hash names them: an assistant message from its lines merged by message
    id, a user message from one line or a run of consecutive ones, as for the results of parallel
    tool calls."""
    blobs, rebuilt, requests = {}, {}, {}
    run, by_id = [], {}

    def add(message):
        rebuilt[digest(message)] = message

    for e in lines:
        kind = e.get("type")
        if kind == "api-request-blob":
            blobs[e["hash"]] = e["message"]
        elif kind == "api-request":
            requests[e["id"]] = e
        elif (
            kind in ("user", "assistant")
            and isinstance(e.get("message"), dict)
            and not e.get("isSidechain")
        ):
            m = e["message"]
            content = m.get("content")
            add({"role": m.get("role"), "content": content})
            blocks = (
                [{"type": "text", "text": content}]
                if isinstance(content, str)
                else list(content or [])
            )
            if m.get("role") == "user":
                run.append(blocks)
                for start in range(len(run)):
                    add(
                        {"role": "user", "content": [b for c in run[start:] for b in c]}
                    )
            else:
                run = []
                merged = by_id.setdefault(m.get("id"), [])
                merged.extend(blocks)
                add({"role": "assistant", "content": list(merged)})
    memo = {}

    def messages(rid):
        # Down the chain of bases without recursion, since it runs hundreds of requests deep.
        chain, r = [], rid
        while r in requests and r not in memo:
            chain.append(r)
            r = requests[r].get("base")
        for r in reversed(chain):
            record = requests[r]
            base = record.get("base")
            head = memo[base][: record.get("keep", 0)] if base in memo else []
            memo[r] = head + [blobs.get(h) or rebuilt.get(h) for h in record["tail"]]
        return memo[rid]

    return requests, messages


def each(f, items, *args):
    """f(item, *args) for each of `items`, in order, spread over the machine's cores: reading a
    transcript is most of a report's time, and each is read on its own."""
    items = list(items)
    try:
        pool = ProcessPoolExecutor()
    except OSError:
        # A sandbox, such as Claude Code's on macOS, can deny the semaphores a pool needs, so
        # the transcripts are read one after another.
        return [f(item, *args) for item in items]
    with pool:
        return list(pool.map(f, items, *(repeat(a) for a in args), chunksize=4))


def load(root, since, until, data=DATA):
    """The main thread of each interactive session in [since, until), read in parallel (`present`),
    with sparkjoy's log from the data folder `data`."""
    # A subagent's transcript sits a level deeper. Sorted, so the resampling draws the same sessions
    # whatever order the filesystem lists them in.
    paths = sorted(root.glob("*/*.jsonl"))
    return [s for s in each(present, paths, since, until, data) if s]


def present(path, since, until, data):
    """`transcript` for a transcript modified since `since`, and None for an older one or one deleted
    between the listing and its reading, as a session in a temporary folder deletes its own when it
    ends."""
    try:
        return path.stat().st_mtime >= since.timestamp() and transcript(
            path, since, until, data
        )
    except FileNotFoundError:
        return None


# The usage `subagents` sums, in this order.
USAGE = ("input", "read", "write_5m", "write_1h", "output")


def subagents(path, since, until):
    """The tokens the subagents of the session whose transcript is at `path` used in [since,
    until), by model, each as USAGE's counts. A subagent's transcript sits in the session's folder,
    and logs each request's usage as the main thread's does, block by block."""
    lo, hi = (t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S") for t in (since, until))
    used = {}
    for f in (path.parent / path.stem / "subagents").glob("*.jsonl"):
        if f.stat().st_mtime < since.timestamp():
            continue
        last = {}  # each request's usage, which grows block by block, by message id
        for raw in f.open(encoding="utf-8", errors="replace"):
            if '"usage"' not in raw or '"assistant"' not in raw:
                continue
            try:
                e = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not (lo <= e.get("timestamp", "") < hi) or not is_request(e):
                continue
            m = e["message"]
            u = m["usage"]
            # A write not split by lifetime counts as a one-hour one, as `session` takes it.
            short = (u.get("cache_creation") or {}).get(
                "ephemeral_5m_input_tokens"
            ) or 0
            v = (
                u.get("input_tokens") or 0,
                u.get("cache_read_input_tokens") or 0,
                short,
                (u.get("cache_creation_input_tokens") or 0) - short,
                u.get("output_tokens") or 0,
            )
            model, old = last.get(m["id"], (model_key(m.get("model")), v))
            last[m["id"]] = model, tuple(map(max, old, v))
        for model, v in last.values():
            used[model] = used.get(model, np.zeros(len(USAGE))) + v
    return used


def dollars(model, usage):
    """What `usage`, USAGE's counts, costs at `model`'s list prices, or None for a model with no
    price here."""
    if (price := list_price(model)) is None:
        return None
    i, o, w5, w1, r = price
    return float(np.dot(usage, (i, r, w5, w1, o))) / 1e6


def is_request(e):
    """Whether the transcript entry `e` logs a request's reply: an assistant line with usage, which
    Claude Code's synthetic messages lack or mark."""
    m = e.get("message") or {}
    return (
        e.get("type") == "assistant"
        and bool(m.get("usage"))
        and m.get("model") != "<synthetic>"
    )


def transcript(path, since=None, until=None, data=DATA):
    """The main thread of the session whose transcript is at `path`, in [since, until) or all of
    it, or None for a `claude -p` run or a session of one request, with sparkjoy's log from the
    data folder `data`."""
    # Compared with each entry's ISO timestamp, which lies between "0" and "~" when it has one.
    lo, hi = (
        t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S") if t else default
        for t, default in ((since, "0"), (until, "~"))
    )
    title_lines = tuple(f'{{"type":"{t}"' for t in TITLES)
    reqs, prompts, verdicts, lines = {}, [], [], []
    entry, version, background = None, None, False
    # When each mark of a compaction's origin was logged, and each compaction's boundary.
    marks, bounds = {"sparkjoy": [], "typed": [], "idle": []}, []
    titles, first, models, said, failed, summaries = {}, None, Counter(), [], {}, []
    resumed = prompted = None
    for raw in path.open(encoding="utf-8", errors="replace"):
        summary = '"isCompactSummary":true' in raw  # its text may quote a tool result
        # A message that starts a turn. A compaction's summary is a user line too, which Claude Code
        # logs as the compaction ends, but it starts no turn.
        prompt = '"type":"user"' in raw and not ('"tool_result"' in raw or summary)
        title = raw.startswith(title_lines)
        error = '"is_error":true' in raw
        queued = '"queued_command"' in raw  # a message typed while the turn ran
        if not (
            prompt
            or title
            or error
            or queued
            or summary
            or '"assistant"' in raw
            or "compact_boundary" in raw
            or '"informational"' in raw
        ):
            continue
        try:
            e = json.loads(raw)
        except json.JSONDecodeError:
            continue
        # A skill's body is a user line Claude Code logs within the turn that loaded it.
        prompt = prompt and not e.get("turnCompanion")
        # The rows of a command sparkjoy ran are no message of the user's.
        prompt = prompt and (e.get("origin") or {}).get("name") != "sparkjoy"
        # A session's name and first prompt carry no time, or come before the window.
        if title:
            titles[e["type"]] = e.get(TITLES[e["type"]])
            continue
        if prompt and first is None and e.get("type") == "user":
            first = typed(e)
        if e.get("isSidechain"):
            continue
        if e.get("timestamp", "") >= hi:
            if is_request(e) and e["message"]["id"] in reqs:
                # The rest of a reply the window started, which finishes it.
                reqs[e["message"]["id"]][4] = epoch(e["timestamp"])
            elif resumed is None and is_request(e):
                resumed = epoch(e["timestamp"])
            if prompted is None and prompt and e.get("type") == "user":
                prompted = epoch(e["timestamp"])
            continue
        if e.get("timestamp", "") < lo:
            continue
        t = epoch(e["timestamp"])
        if e.get("isCompactSummary"):
            # From "Summary:", which Claude Code puts before what the request wrote, to the note it
            # appends on where the transcript is, which the summary can quote.
            text = text_of((e.get("message") or {}).get("content"))
            start = max(text.find("Summary:"), 0)
            end = text.rfind(SUMMARY_END, start)
            summaries.append((end if end >= 0 else len(text)) - start)
        if prompt and e.get("type") == "user":
            prompts.append(t)
            if text := typed(e):
                said.append((t, text, False))
            content = (e.get("message") or {}).get("content")
            if isinstance(content, str) and content.lstrip().startswith(TYPED):
                marks["typed"].append(t)
        elif e.get("type") == "attachment":
            # Plain text typed mid-turn is folded into the turn at its next tool result. Its
            # timestamp is when it was typed; another agent's message carries isMeta.
            a = e.get("attachment") or {}
            if (
                a.get("type") == "queued_command"
                and a.get("commandMode") == "prompt"
                and not a.get("isMeta")
            ):
                if text := text_of(a.get("prompt")):
                    said.append((t, text, True))
        elif error and e.get("type") == "user":
            for b in (e.get("message") or {}).get("content") or []:
                if (
                    isinstance(b, dict)
                    and b.get("type") == "tool_result"
                    and b.get("is_error")
                ):
                    c = b.get("content")
                    failed[b.get("tool_use_id")] = (
                        c if isinstance(c, str) else text_of(c)
                    )[:200]
        elif e.get("type") == "assistant":
            if not is_request(e):
                continue
            m = e["message"]
            u = m["usage"]
            entry = entry or e.get("entrypoint")
            background = background or e.get("sessionKind") == "bg"
            version = e.get("version") or version
            v = (
                u.get("input_tokens") or 0,
                u.get("cache_read_input_tokens") or 0,
                u.get("cache_creation_input_tokens") or 0,
                (u.get("cache_creation") or {}).get("ephemeral_5m_input_tokens") or 0,
                u.get("output_tokens") or 0,
                (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0,
            )
            # Claude Code logs each content block as an entry of its own,
            # each repeating the usage, which streaming grows.
            if m["id"] not in reqs:
                models[model_key(m.get("model"))] += 1
            q = reqs.setdefault(m["id"], [t, (0,) * 6, False, set(), t, {}])
            q[4] = t  # when its last block was logged
            q[1] = tuple(map(max, q[1], v))
            q[2] = q[2] or m.get("stop_reason") == "end_turn"
            for b in m.get("content") or []:
                if b.get("type") == "tool_use":
                    i = b.get("input") or {}
                    q[5][b.get("id")] = (
                        b.get("name"),
                        hash(json.dumps(i, sort_keys=True)),
                        i.get("file_path"),
                    )
                    if b.get("name") == "Read" and "file_path" in i:
                        q[3].add(i["file_path"])
        elif e.get("subtype") == "informational":
            text = str(e.get("content", ""))
            if text.startswith(LINE):
                lines.append((t, text))
            if COMPACTING.match(text):
                marks["sparkjoy"].append(t)
            elif text.startswith("Compacted while idle"):
                # Claude Code's idle compaction logs as an auto compaction, then says so.
                marks["idle"].append(t)
            if line := VERDICT.fullmatch(text):
                kind = KINDS[line["kind"] or "Failed"]
                verdicts.append(
                    Verdict(
                        t,
                        line["plugin"],
                        kind,
                        line["tokens"] and int(line["tokens"]) * 1000,
                        line["idle"] and int(line["idle"]),
                        line["reason"],
                        line["read"]
                        and (int(line["read"]) * 1000, int(line["input"]) * 1000),
                    )
                )
        elif e.get("subtype") == "compact_boundary":
            md = e.get("compactMetadata") or {}
            bounds.append(
                (
                    t,
                    (md.get("durationMs") or 0) / 1000,
                    md.get("trigger"),
                    md.get("preTokens"),
                )
            )
    if entry not in ATTENDED or len(reqs) < 2:
        return None
    name = (
        next((titles[k] for k in TITLES if titles.get(k)), None) or first or "untitled"
    )
    records = logged(path, lo, log_dir=data / LOG)
    # sparkjoy's idle timer stops where it logs the session's end.
    exits = [epoch(r["t"]) for r in records if r["event"] == "session.end"]
    records = [r for r in records if r["t"] < hi]
    if records:
        # A verdict's record stands for its line, timed within a second of it. A line whose record
        # was never written, as when the process exited with the write still queued, still counts.
        recorded = [logged_verdict(r) for r in records if r["event"] == "verdict"]
        verdicts = [
            v
            for v in verdicts
            if not any(r.kind == v.kind and abs(r.t - v.t) <= 1 for r in recorded)
        ] + recorded
        verdicts.sort(key=lambda v: v.t)
    samples = [logged_verdict(r) for r in records if is_sample(r)]
    turn_end_samples = [logged_verdict(r) for r in records if is_sample(r, True)]
    # A line marks a compaction of sparkjoy's unless the attempt the log records next, within
    # BEFORE of it, never ran, as when a turn had started: Claude Code's own compaction can follow
    # within BEFORE too. A line with no record after it, as before the log, still marks one.
    tried = attempts(records)
    made = [(a, b) for a, b, ran in tried if ran]
    marks["sparkjoy"] = [
        m
        for m in marks["sparkjoy"]
        if next(
            (ran for a, _, ran in tried if m - 1 <= a <= m + BEFORE["sparkjoy"]), True
        )
    ]
    comps = [
        (t, took, origin(t - took, t, trigger, marks, made), before)
        for t, took, trigger, before in bounds
    ]
    mode, lifecycle_logged = session_mode(records, verdicts, comps)
    # The context window the session ran in, where sparkjoy logged it at a turn's end.
    windows = [
        r["window"]
        for r in records
        if r["event"] == "turn.complete" and r.get("window")
    ]
    return session(
        sorted(reqs.values(), key=lambda q: q[0]),
        comps,
        sorted(prompts),
        failed,
        path=path,
        title=" ".join(name.split()),
        model=models.most_common(1)[0][0],
        version=version,
        background=background,
        verdicts=verdicts,
        samples=samples,
        turn_end_samples=turn_end_samples,
        lines=lines,
        said=sorted(said),
        summaries=summaries,
        resumed=resumed,
        prompted=prompted,
        exits=exits,
        until=until.timestamp() if until else np.inf,
        mode=mode,
        lifecycle_logged=lifecycle_logged,
        window=windows[-1] if windows else WINDOW,
        logged_turns=tuple(
            (r.get("tokens"), r.get("skipped"))
            for r in records
            if r["event"] == "turn.complete"
        ),
    )


def is_sample(r, turn_end=False):
    """Whether the record `r` in sparkjoy's log is a sample that asked, at a turn end below where
    sparkjoy asks where `turn_end`, and in the middle of a turn otherwise, as every sample logged
    before samples at turn ends was. A sample whose fork made no request, or one the API refused,
    logs no input and cost nothing; the rest are priced as questions are (`check`)."""
    return bool(
        r["event"] == "sample"
        and bool(r.get("turn_end")) == turn_end
        and r.get("tokens")
        and (u := r.get("usage"))
        and u["input_tokens"]
        + u["cache_read_input_tokens"]
        + u["cache_creation_input_tokens"]
    )


def every_logged(log_dir, hi="~"):
    """The records sparkjoy logged before the ISO time `hi` in the log at `log_dir`, across every
    session it holds; none where there is no log."""
    if log_dir is None or not log_dir.is_dir():
        return []
    return [
        r
        for d in sorted(log_dir.iterdir())
        for r in logged(d.name, "", hi, log_dir=log_dir)
    ]


def logged(path, lo, hi="~", *, log_dir):
    """The records sparkjoy logged in [lo, hi), ISO times, in the log at `log_dir` for the session
    whose transcript is at `path` (or whose session id is `path`), oldest first, each check and
    sample with the `model` that answered it."""
    found = []
    session_id = path.stem if isinstance(path, Path) else str(path)
    for f in (log_dir / session_id).glob("*.jsonl"):
        for raw in f.open(encoding="utf-8", errors="replace"):
            try:
                r = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if r.get("t"):
                found.append(r)
    found.sort(key=lambda r: r["t"])
    # Pi logs the model with each check. Claude Code's log holds it once a turn, in the record of the
    # turn's end: a sample names its turn, and a check asks about the turn that ended last. A sample
    # whose turn logged no end, as where the process stopped in it, has none.
    turns = {
        r["turn_id"]: (r.get("usage") or {}).get("model")
        for r in found
        if r["event"] == "turn.complete"
    }
    last = None
    for r in found:
        if r["event"] == "turn.complete":
            last = turns[r["turn_id"]] or last
        elif r["event"] == "sample":
            r.setdefault("model", turns.get(r["turn_id"]))
        elif r["event"] == "verdict":
            r.setdefault("model", last)
    return [r for r in found if lo <= r["t"] < hi]


def epoch(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def _usage_counts(u):
    """Extract (input, cache_read, cache_write) from a Claude Code or Pi usage dict."""
    if not isinstance(u, dict):
        return None
    if "cache_read_input_tokens" in u or "input_tokens" in u:
        return (
            u.get("input_tokens") or 0,
            u.get("cache_read_input_tokens") or 0,
            u.get("cache_creation_input_tokens") or 0,
        )
    if "cacheRead" in u or "input" in u:
        return (
            u.get("input") or 0,
            u.get("cacheRead") or 0,
            u.get("cacheWrite") or 0,
        )
    return None


def logged_verdict(r):
    """A verdict from its record in sparkjoy's log (Claude Code or Pi)."""
    counts = _usage_counts(r.get("usage"))
    inp, read, write = counts if counts is not None else (0, 0, 0)
    a = r.get("answer") or {}
    beta = a.get("beta")
    idle = r.get("idle_minutes")
    threshold = r.get("beta_threshold")
    bias = r.get("compact_bias")
    return Verdict(
        epoch(r["t"]),
        "sparkjoy",
        KINDS[r["kind"]],
        r.get("tokens"),
        idle,
        r["reason"],
        (read, inp + read + write) if r.get("missed") and counts is not None else None,
        TurnEnd(
            r["figures"],
            bias,
            r["window"],
            threshold,
            beta,
            a["compact"],
            r.get("compacts_at") if isinstance(r.get("compacts_at"), int) else None,
        )
        # The hook acts on an answer with no more than `compact` and `reason`, so an answer can
        # carry a β without the rest. An idle question states a threshold of its own model's.
        if idle is None
        and isinstance(r.get("figures"), dict)
        and isinstance(r.get("tokens"), int)
        and type(threshold) in (int, float)
        and isinstance(r.get("window"), int)
        and type(bias) in (int, float)
        and type(beta) in (int, float)
        and isinstance(a.get("compact"), bool)
        else None,
        measured=counts is not None,
        beta=beta if type(beta) in (int, float) else None,
        threshold=threshold if type(threshold) in (int, float) else None,
        chance=r.get("chance"),
    )


def attempts(records):
    """Each compaction sparkjoy logged starting, as its start and end in seconds since the epoch
    and whether it ran: its end reported no error or skip. A start whose process ended before its
    end leaves none; the next process logs its own."""
    out, start = [], None
    for r in records:
        if r["event"] != "compaction":
            continue
        if r["phase"] == "start":
            start = epoch(r["t"])
        elif start is not None:
            out.append((start, epoch(r["t"]), not r.get("error") and not r.get("skip")))
            start = None
    return out


def spans(records):
    """Each compaction sparkjoy logged making, from its start to its end (`attempts`)."""
    return [(a, b) for a, b, ran in attempts(records) if ran]


def session_mode(records, verdicts, compactions):
    """Per-session sparkjoy mode observed in this window and whether lifecycle records
    (`session.start` or `turn.complete`) were logged. Returns `(mode, lifecycle_logged)` where
    `mode` is `"on"`, `"classify"`, `"off"`, or `""` (no sparkjoy log or verdict observed)."""
    lifecycle_logged = any(
        r.get("event") in ("session.start", "turn.complete") for r in records
    )
    logged_modes = set()
    for r in records:
        ev = r.get("event")
        if ev == "session.start":
            m = (r.get("settings") or {}).get("mode")
        elif ev == "turn.complete":
            m = r.get("mode")
        else:
            continue
        if m in ("on", "classify", "off"):
            logged_modes.add(m)
    has_sj_comp = any(by == "sparkjoy" for _, _, by, _ in compactions)
    has_compacted = any(v.kind == "compacted" for v in verdicts)
    has_would_compact = any(v.kind == "would compact" for v in verdicts)
    has_active_record = any(
        (r.get("event") == "turn.complete" and r.get("skipped") != "off")
        or r.get("event") in ("verdict", "idle", "compaction", "sample")
        for r in records
    )
    has_off_record = "off" in logged_modes or any(
        r.get("event") == "turn.complete" and r.get("skipped") == "off" for r in records
    )
    if "on" in logged_modes or has_sj_comp or has_compacted:
        return "on", lifecycle_logged
    if "classify" in logged_modes or has_would_compact:
        return "classify", lifecycle_logged
    if verdicts or has_active_record:
        return "on", lifecycle_logged
    if has_off_record:
        return "off", lifecycle_logged
    return "", lifecycle_logged


# The origins of the compactions each replayed arm decides for itself (POLICY); the rest, "user"
# and "other", every arm keeps (USER), and the replay as the session ran keeps all (`as_logged`).
DECIDED = ("sparkjoy", "auto", "idle")


def origin(start, end, trigger, marks, made=()):
    """Who made a compaction that ran from `start` to `end`: "sparkjoy", where it lies within
    one sparkjoy logged (`made`, each from its start to its end) or its line marks it; "user", by a
    typed `/compact` row; Claude Code's own, "idle" where it said so and "auto" otherwise; or
    "other", another tool, such as a mod under test, where nothing marks it. `marks` holds the times
    the transcript logged each kind of mark."""

    def near(kind):
        return any(start - BEFORE[kind] <= m <= end for m in marks[kind])

    if any(a - 1 <= start and end <= b + 1 for a, b in made) or near("sparkjoy"):
        return "sparkjoy"
    if near("typed"):
        return "user"
    if trigger == "auto":
        idle = any(end - 1 <= m <= end + IDLE_LINE for m in marks["idle"])
        return "idle" if idle else "auto"
    return "other"


def session(
    reqs,
    comps,
    prompts,
    failed,
    prompted=None,
    exits=(),
    ttl=None,
    refreshes=(),
    **meta,
):
    n = len(reqs)
    t = np.array([q[0] for q in reqs])
    done = np.array([q[4] for q in reqs])
    last = t.copy()  # each request, or the last refresh of the cache before the next
    for r in refreshes:
        j = np.searchsorted(t, r) - 1
        if j >= 0:
            last[j] = max(last[j], r)
    k = np.searchsorted(prompts, reqs[-1][4], side="right")
    later = [x for x in (prompted, meta.get("resumed")) if x is not None]
    returned = prompts[k] if k < len(prompts) else min(later, default=None)

    def exit_after(reply):
        k = np.searchsorted(exits, reply)
        return exits[k] if k < len(exits) else None

    # After a turn ends, the session sits idle until the next message arrives (the user's,
    # or a notification's), and sparkjoy's timer runs from the reply to that message, or until
    # the session ends.
    idle = np.zeros(n)
    for j in range(1, n):
        if reqs[j - 1][2]:
            reply = done[j - 1]
            k = np.searchsorted(prompts, reply, side="right")
            stop = prompts[k] if k < len(prompts) and prompts[k] <= t[j] else t[j]
            idle[j] = min(stop, exit_after(reply) or stop) - reply
    inp, read, write, write5, out, write1h = (
        np.array([q[1][k] for q in reqs]) for k in range(6)
    )
    size = inp + read + write
    kind = np.full(n, NORMAL)
    kind[0] = FIRST
    made = np.full(n, "", dtype=object)
    began = np.full(n, np.nan)
    for ct, took, by, _ in comps:
        j = np.searchsorted(t, ct)  # the first request after the compaction
        if 0 < j < n:
            kind[j] = POLICY if by in DECIDED else USER
            made[j] = by
            began[j] = ct - took
    end = np.array([q[2] for q in reqs])
    # A turn starts at the first request after a prompt, or after the turn before it ended.
    begins = np.diff(np.searchsorted(prompts, t, side="right"), prepend=0) > 0
    begins[1:] |= end[:-1]
    grew = np.maximum(np.diff(size, prepend=0), 0)
    grew[kind != NORMAL] = 0
    grew[kind == POLICY] = np.minimum(write[kind == POLICY], NEW_MESSAGE)
    # The requests after a compaction, whose growth includes what it made them read again.
    recent = np.zeros(n, bool)
    for j in np.flatnonzero((kind == USER) | (kind == POLICY)):
        recent[j + 1 : j + SPAN] = True
    rewrote = (kind == NORMAL) & (write > 0.5 * size) & (size > 50_000)
    if ttl is None:
        ttl = 300 if 2 * write5.sum() >= write.sum() else 3600
    if not meta.get("session_id"):
        meta["session_id"] = meta["path"].stem
    return Session(
        **meta,
        t=t,
        done=done,
        used=np.maximum(done, last),
        made=made,
        began=began,
        kind=kind,
        size=size,
        read=read,
        write=write,
        write5=write5,
        write1h=write1h,
        inp=inp,
        out=out,
        grew=grew,
        recent=recent,
        gap=np.append(0, t[1:] - last[:-1]),
        idle=idle,
        rewrote=rewrote,
        end=end,
        begins=begins,
        ttl=ttl,
        durations=[took for _, took, _, _ in comps if took],
        reads=[q[3] for q in reqs],
        calls=[list(q[5].values()) for q in reqs],
        failed=[[failed[i] for i in q[5] if i in failed] for q in reqs],
        compactions=[(ct, by, before) for ct, _, by, before in comps],
        returned=returned,
        exited=exit_after(reqs[-1][4]),
    )


def lapsed(s, ttl):
    """Requests that write the whole context again when no compaction precedes them: the cache
    outlived (a gap over `ttl`), or, at the session's own lifetime, a rewrite the log shows for
    another reason. A POLICY request counts too, as each replayed arm drops its compaction."""
    return ((s.kind == NORMAL) | (s.kind == POLICY)) & (s.gap > ttl) | (
        s.rewrote & (ttl == s.ttl)
    )


@dataclass
class Params:
    K: float  # tokens of context after a compaction: the first request after it, plus E
    # The extra tokens the next few requests read again, part of K, which the replay takes out
    # of the growth after each compaction it drops.
    E: float
    P: float  # tokens of the first request read from a cache shared across sessions (system prompt, tools)
    N: float  # output tokens of the compaction request: its analysis, then the summary
    rereads: float  # extra requests, of the SPAN after a compaction, that read a file it dropped
    g: float  # tokens the context gains per request
    out: float  # output tokens per request
    inp: float  # uncached input tokens per request
    # What a token in the context costs a request, in cached reads at the prices `measure` was given:
    # one read, or a cache write where the request found the cache lapsed, blended over the requests.
    h: float
    lapse_turn_end: float  # share of the cache's lapses that come at a turn end
    turn: float  # requests per turn, mean
    turn_median: float
    turn_cv: float  # standard deviation over mean of requests per turn
    session_requests: float  # mean requests per session
    idle_turns: (
        float  # share of turn ends followed by a gap longer than the cache lives
    )
    # Of the turn ends from K after which the session sat idle long enough for sparkjoy's idle
    # question, the share where the next request came after the cache the question refreshed had
    # lapsed, ℓ in docs/cost-model.md, and the share where none came, e (`idle_returns`).
    idle_lapsed: float
    idle_ended: float
    compactions: int
    duration: float  # median seconds a compaction took
    summaries: int = 0  # summaries `N` was measured from
    sessions: int = 0  # sessions `out`, `inp` and `h` were measured from
    growth_sessions: int = 0  # sessions with requests `g` was measured from
    idle_samples: int = (
        0  # settled idle turn ends `idle_lapsed` and `idle_ended` were measured from
    )

    @property
    def first_request(self):
        """The first request's context after a compaction: K but E."""
        return self.K - self.E


def priced(figures):
    """The parameters and prices that the figures sparkjoy's question uses stand for, by the names
    of their constants in hooks/decision.ts, which `report.figures` gives them: what
    `beta_is_cheapest` reads to work out the question's threshold, and `idle_start` where sparkjoy
    asks an idle session from. A verdict logged before sparkjoy took LAPSED leaves it undefined
    (nan). The rest are left at no effect, and the prices are in cached reads alone, so no dollar
    figure comes from them."""
    f = figures
    p = Params(
        K=f["K"],
        E=0,
        P=f["P"],
        N=f["SUMMARY"],
        rereads=0,
        g=f["G"],
        out=f["OUT"],
        inp=f["IN"],
        h=f["READ"],
        lapse_turn_end=0,
        turn=1,
        turn_median=1,
        turn_cv=0,
        session_requests=0,
        idle_turns=0,
        idle_lapsed=f.get("LAPSED", np.nan),
        idle_ended=f.get("ENDED", np.nan),
        compactions=0,
        duration=0,
    )
    return p, Prices(f["INPUT"], f["OUTPUT"], f["WRITE"], np.nan)


def resolved(saved, defaults, window=WINDOW):
    """The figures sparkjoy's question uses where `/sparkjoy report` saved `saved`, by the names of
    their constants in hooks/decision.ts: each saved figure it can use, and the one in `defaults`
    for the rest; and the names of those it takes from `saved`. It falls back figure by figure, and
    K with P and LAPSED with ENDED in pairs, as `resolveFigures` in hooks/decision.ts says, which
    tests/test_decision.py checks this against."""
    used, taken = dict(defaults), []
    rules = (
        (("WRITE",), lambda w: w > 1),
        (("OUTPUT",), lambda o: o > 0),
        (("SUMMARY",), lambda n: n > 0),
        (("K", "P"), lambda K, P: 0 < K < window and 0 <= P < K),
        (("READ",), lambda h: 1 <= h <= used["WRITE"]),
        (("INPUT",), lambda i: i > 0),
        (("G",), lambda g: g > 0),
        (("OUT",), lambda o: o >= 0),
        (("IN",), lambda i: i >= 0),
        (("PRICE",), lambda d: d > 0),
        (
            ("LAPSED", "ENDED"),
            lambda lapsed, e: lapsed >= 0 and e >= 0 and lapsed + e <= 1,
        ),
    )
    number = lambda v: isinstance(v, (int, float)) and np.isfinite(v)
    for names, valid in rules:
        values = [saved.get(name) for name in names]
        if all(map(number, values)) and valid(*values):
            used.update(zip(names, values, strict=True))
            taken += names
    return used, taken


def first_after_compaction(S):
    """`(session, index)` for the first request after each compaction across sessions `S`."""
    return [
        (s, j) for s in S for j in np.flatnonzero((s.kind == USER) | (s.kind == POLICY))
    ]


def measure(S, ttl, c):
    """The parameters, for a cache that lives `ttl` seconds and the prices `c` at that lifetime."""
    first = first_after_compaction(S)
    normal = np.concatenate([s.kind == NORMAL for s in S])
    cat = lambda f: np.concatenate([f(s) for s in S])
    turns = [t for s in S for t in turn_list(s)]
    m = np.array([len(t[1]) for t in turns])
    gaps = cat(lambda s: np.append(s.gap[1:], 0)[s.end])
    outlived = cat(lambda s: np.isin(s.kind, (POLICY, NORMAL)) & (s.gap > ttl))
    E = excess(turns)
    # h: a token in the context costs a request one read, or a cache write where the request found the
    # cache lapsed (`lapsed`) and wrote its context again, blended over every request but each session's
    # first. A lapse at the first request after a compaction adds nothing, since F0 already counts
    # that request's cache write. Each request counts once, since a lapsed request writes each token
    # of its context again whatever the context's size; h pools them, though in my sessions lapses are
    # likelier below 250k (0.35% of requests) than from it (0.21%).
    lapses = cat(lambda s: lapsed(s, ttl) & (s.kind == NORMAL))
    requests = cat(lambda s: s.kind != FIRST)
    K = float(np.median([s.size[j] for s, j in first])) + E
    returns = idle_returns(S, ttl, K)
    N, _, n_summaries = summary_output(S)
    return Params(
        K=K,
        E=E,
        P=float(np.median([s.read[j] for s, j in first])),
        N=N,
        # g leaves out the requests just after a compaction, whose extra reading E counts.
        rereads=rereads(S),
        g=float(cat(lambda s: s.grew)[normal & ~cat(lambda s: s.recent)].mean()),
        out=float(cat(lambda s: s.out).mean()),
        inp=float(cat(lambda s: s.inp).mean()),
        h=float(1 + (c.write - 1) * lapses.sum() / requests.sum()),
        lapse_turn_end=float(cat(lambda s: np.roll(s.end, 1))[outlived].mean()),
        turn=float(m.mean()),
        turn_median=float(np.median(m)),
        turn_cv=float(m.std() / m.mean()),
        session_requests=float(np.mean([len(s.size) for s in S])),
        idle_turns=float((gaps > ttl).mean()),
        idle_lapsed=returns["after"],
        idle_ended=returns["never"],
        compactions=len(first),
        duration=float(np.median([d for s in S for d in s.durations])),
        summaries=n_summaries,
        sessions=len(S),
        growth_sessions=sum(1 for s in S if ((s.kind == NORMAL) & ~s.recent).any()),
        idle_samples=int(returns["turn_ends"]),
    )


# Output tokens of the request that writes a compaction's summary, per character of the summary its
# transcript logs. That request writes an analysis first, which Claude Code drops, and its text runs
# about 2.5 characters a token. Measured on 13 such requests, rebuilt at 13 of the evals' turn-end
# cases (evals/cases.json) and sent with Claude Code's summarization prompt, on Opus 5.5: their
# output over their summaries' characters, 0.40-0.71 among them, 0.49-0.59 as a 90% interval from
# resampling them. None of them used thinking.
SUMMARY_TOKENS = 0.54


def summary_output(S):
    """N, the output tokens of the request that writes a compaction's summary: for Pi, the
    recorded `compaction.usage.output` where present or ~len(summary)/4 without Claude Code's
    dropped analysis block; for Pi Durable, ~len(summary)/4 (its compaction entry stores the
    summary text without request usage); for Claude Code, the median summary in characters at
    SUMMARY_TOKENS each. Returns N, the median summary's characters, and the sample count."""
    toks = [n for s in S if s.summary_tokens for n in s.summary_tokens]
    chars = [n for s in S for n in s.summaries]
    if toks:
        return (
            float(np.median(toks)),
            float(np.median(chars)) if chars else np.nan,
            len(toks),
        )
    median = float(np.median(chars))
    return SUMMARY_TOKENS * median, median, len(chars)


def turn_list(s):
    """Each turn as (what it began after: "compaction", "turn" or "start", its requests' growth)."""
    turns, start = [], 0
    for j in np.flatnonzero(s.end):
        k = s.kind[start]
        after = (
            "start" if k == FIRST else "compaction" if k in (USER, POLICY) else "turn"
        )
        turns.append((after, s.grew[start : j + 1]))
        start = j + 1
    return turns


def grown(turns, after):
    """How much the first SPAN requests grew the context in each of `turns` (`turn_list`) that began
    after `after` and ran that long."""
    return [g[1:SPAN].sum() for b, g in turns if b == after and len(g) >= SPAN]


def excess(turns):
    """How much more the first SPAN requests of a turn grow when it begins after a
    compaction than when it begins after another turn."""
    compacted, other = grown(turns, "compaction"), grown(turns, "turn")
    return float(np.mean(compacted) - np.mean(other)) if compacted and other else 0.0


def settled(S):
    """What K measures, for each compaction that began a turn of SPAN requests or more: the context
    on its first request, plus how much more the turn's first SPAN requests grew it than they do on
    average after a turn that didn't compact (`excess`). None where no such turn followed another."""
    turns = [t for s in S for t in turn_list(s)]
    if not (other := grown(turns, "turn")):
        return []
    first = [
        s.size[end + 1 - len(g)]
        for s in S
        for end, (after, g) in zip(np.flatnonzero(s.end), turn_list(s), strict=True)
        if after == "compaction" and len(g) >= SPAN
    ]
    return list(first + np.array(grown(turns, "compaction")) - np.mean(other))


def rereads(S):
    """How many more of the SPAN requests after a compaction read a file the context had read before
    (one the compaction dropped) than of the SPAN after another turn end (one the context still holds)."""
    n = {"compaction": [], "turn": []}
    for s in S:
        resets, start = (s.kind == USER) | (s.kind == POLICY), 0
        for j in range(1, len(s.reads) - SPAN + 1):
            after = "compaction" if resets[j] else "turn" if s.end[j - 1] else None
            if (
                after
                and not resets[j + 1 : j + SPAN].any()
                and (before := set().union(*s.reads[start:j]))
            ):
                n[after].append(sum(bool(r & before) for r in s.reads[j : j + SPAN]))
            start = j if resets[j] else start
    return (
        float(np.mean(n["compaction"]) - np.mean(n["turn"])) if all(n.values()) else 0.0
    )


# The steady-state model. Costs are in cached reads; see docs/cost-model.md.


def terms(p, c):
    """c(x) = h x + c0 and F(x) = x + F0, from what a request and a compaction write and read:
    a request reads x at h per token, the cache writes after lapses included, and writes the g new
    tokens; the requests after a compaction write the context after it but the shared prefix,
    K - P. A request after a lapse writes its context but P, its g new tokens among them, so c0
    takes out the h - 1 that h charges for P + g. Returns h, c0 and F0."""
    c0 = (
        c.output * p.out
        + c.input * p.inp
        + (c.write - 1) * p.g
        - (p.h - 1) * (p.P + p.g)
    )
    F0 = c.output * p.N + (c.write - 1) * (p.K - p.P)
    return p.h, c0, F0


def eta(x, beta):
    """The effectiveness of a request with context x, (x / WINDOW)^β: 1 at the full window, and at any x
    where β is 0."""
    return (np.asarray(x, float) / WINDOW) ** beta


@dataclass(frozen=True)
class Line:
    """β as a line in the context's log, a + b·log2(x / WINDOW), held at its value at `lo`, the
    smallest context it was fitted to, for any x below that. With `b` at 0 it is a constant."""

    a: float
    b: float = 0.0
    lo: float = 0.0

    def at(self, x):
        if not self.b:
            return np.full(np.shape(x), self.a)
        return self.a + self.b * np.log2(
            np.maximum(np.asarray(x, float), self.lo) / WINDOW
        )


# The contexts a prior line's weight sits at when `fit_line` blends it with logged β: about where
# sparkjoy's checks and mid-turn samples are logged.
PRIOR_AT = (250_000, 500_000)


def fit_line(beta, x=None, prior=None, weight=0, weights=None):
    """The least-squares Line of logged β on the log of their contexts `x`, or their mean where `x` is
    None, each β counting as its entry in `weights`, or once. `prior`'s line counts as `weight` more
    observations, split evenly over PRIOR_AT, so that a few logged β move it only a little. Below the
    smallest context it rests on, its own or `prior`'s, the line holds its value there rather than
    extrapolate."""
    beta = np.asarray(beta, float)
    x = None if x is None else np.asarray(x, float)
    lo = [float(x.min())] if x is not None and len(x) else []
    w = np.ones(len(beta)) if weights is None else np.asarray(weights, float)
    if prior is not None and weight:
        px = np.asarray(PRIOR_AT, float)
        beta = np.append(beta, prior.at(px))
        x = None if x is None else np.append(x, px)
        w = np.append(w, np.full(len(px), weight / len(px)))
        lo += [prior.lo] if prior.lo else []
    X = np.ones((len(beta), 1))
    if x is not None:
        X = np.column_stack([X, np.log2(x / WINDOW)])
    root = np.sqrt(w)
    a, *b = map(float, np.linalg.lstsq(X * root[:, None], beta * root, rcond=None)[0])
    return Line(a, *b, lo=min(lo) if b and lo else 0.0)


@dataclass(frozen=True)
class Pool:
    """The β checks logged, as each value and the weight it carries, for a simulation to draw from
    (`simulated`)."""

    beta: tuple
    weight: tuple

    def draw(self, rng, n):
        w = np.asarray(self.weight, float)
        return rng.choice(np.asarray(self.beta, float), n, p=w / w.sum())


def fit_pool(beta, prior=None, weight=0):
    """The Pool of logged β, each counting once, with `prior`'s counting as `weight` more, shared
    among its values by their weights, so that a few logged β change it only a little."""
    weights = Counter(np.round(np.asarray(beta, float), 3).tolist())
    if prior is not None and weight:
        total = sum(prior.weight)
        for b, w in zip(prior.beta, prior.weight, strict=True):
            weights[b] += weight * w / total
    values = sorted(weights)
    return Pool(tuple(values), tuple(float(weights[b]) for b in values))


def cycle(p, c, X, beta, scale=WINDOW):
    """A cycle that compacts at X, as integrals over its context from K to X, so each is g times the sum
    over its (X - K) / g requests: its cost, the requests' c(x) plus g F(X) for the compaction, and its
    effectiveness, the requests' η(x) with exponent β."""
    h, c0, F0 = terms(p, c)
    K, X = p.K, np.asarray(X, float)
    cost = p.g * (X + F0) + h * (X**2 - K**2) / 2 + c0 * (X - K)
    # The integral of (x / WINDOW)^β from K to X, which is X - K at β = 0. `scale` in place of WINDOW
    # only scales it, and keeps a large β's powers of the context from underflowing on a smaller
    # window.
    effectiveness = (
        scale * ((X / scale) ** (beta + 1) - (K / scale) ** (beta + 1)) / (beta + 1)
    )
    return cost, effectiveness


def per_unit(p, c, X, beta):
    """J(X), the long-run cost per unit of effectiveness of compacting at X; at β = 0, a request's mean cost
    over the cycle, its share of the compaction included."""
    cost, effectiveness = cycle(p, c, X, beta)
    return cost / effectiveness


def payback(p, c, x):
    """Later requests a warm compaction at `x` tokens takes to offset its cost, counting cost per
    request only (β = 0): its cost `x + F0` over what each later request saves, `h (x - K)`."""
    h, _, F0 = terms(p, c)
    return (x + F0) / (h * (x - p.K))


def marginal_cost(p, c, x):
    """Cost of one more request before compacting at `x`, in cached reads: the request's own cost
    `h x + c0` plus the `g` tokens more the compaction will read, d(cycle cost)/d(requests)."""
    h, c0, _ = terms(p, c)
    return h * x + c0 + p.g


def curve(p, c, beta, step=1_000):
    """J on a grid of X from K to AUTO, every `step` tokens."""
    X = np.append(np.arange(p.K + step, AUTO, float(step)), AUTO)
    return X, per_unit(p, c, X, beta)


def steady(p, c, beta):
    """The compaction threshold that minimises cost per unit of effectiveness, to 100 tokens, which at β = 0
    is the closed form's; AUTO means not before the end of the context window."""
    X, J = curve(p, c, beta, step=100)
    return float(X[J.argmin()])


def points(p, c):
    """The compaction thresholds the cycles chart draws (cost per request only): 175k, the threshold
    minimizing cost per request, and the end of the context window."""
    return (175_000, closed_form(p, c), AUTO)


# The parameters measured in the sessions that the most efficient threshold depends on, with their symbols. The prices
# are list prices.
MEASURED = {"K": "K", "g": "g", "P": "P", "h": "h", "N": "N"}


def sensitivity(p, c, boot, beta):
    """For each of MEASURED, the steady-state most efficient threshold with the parameter halved and doubled, and at
    each end of its 90% interval over `boot`, the sessions resampled, in order; then the same for β,
    under "β", with None for the interval, since β isn't measured. h halves and doubles in what it
    adds to one read, the cache writes after lapses, since no token costs less than its read."""
    rows = {}
    for field in MEASURED:
        v = getattr(p, field)
        least = 1.0 if field == "h" else 0.0
        ends = np.percentile([getattr(b, field) for b in boot], [5, 95])
        half, twice, *interval = [
            steady(replace(p, **{field: x}), c, beta)
            for x in (least + (v - least) / 2, least + (v - least) * 2, *ends)
        ]
        rows[field] = half, twice, sorted(interval)
    rows["β"] = steady(p, c, beta / 2), steady(p, c, 2 * beta), None
    return rows


def log_steady(p, c, beta, at=150_000):
    """The steady state with η = ln(x / x0) in place of the power law, x0 set so that a request at `at`
    gets as much done against one at the full window as under the power law with exponent `beta`:
    x0, the most efficient threshold, and J there against the full window."""
    target = (at / WINDOW) ** beta
    lo, hi = 1.0, float(at)
    for _ in range(
        100
    ):  # ln(at / x0) / ln(WINDOW / x0) falls from near 1 to 0 as x0 rises to `at`
        x0 = (lo + hi) / 2
        lo, hi = (
            (x0, hi) if np.log(at / x0) / np.log(WINDOW / x0) > target else (lo, x0)
        )
    X = np.append(np.arange(p.K + 100, AUTO, 100.0), AUTO)
    F = lambda x: x * np.log(x / x0) - x  # the integral of ln(x / x0)
    J = cycle(p, c, X, 0)[0] / (F(X) - F(p.K))
    return x0, float(X[J.argmin()]), J.min() / J[-1]


def closed_form(p, c):
    """X* where every request is equally effective (β = 0): K + sqrt(2 g (F0 + K) / h)."""
    h, _, F0 = terms(p, c)
    return p.K + np.sqrt(2 * p.g * (F0 + p.K) / h)


def biased(bias):
    """The share of its cost a compaction counts at under a bias, as `biased` in hooks/decision.ts
    says: 2^(-bias/2)."""
    return 2.0 ** (-bias / 2)


def beta_is_cheapest(p, c, x, beta, bias=0, window=WINDOW):
    """Whether compacting at a turn end with `x` tokens of context costs no more per unit of work than
    the cheapest later compaction, every 100 tokens and at `window`, for work of `beta`: `cycle` at
    `beta`, each compaction's g F(X) counted at `biased(bias)`. The β threshold `betaBreakEven` in
    hooks/decision.ts restates this rule, which tests/test_decision.py checks."""
    F0 = terms(p, c)[2]

    def J(X):
        cost, effectiveness = cycle(p, c, X, beta, scale=window)
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where(
                X > p.K,
                (cost - (1 - biased(bias)) * p.g * (X + F0)) / effectiveness,
                np.inf,
            )

    return bool(J(x) <= J(np.append(np.arange(x + 100, window, 100.0), window)).min())


def least(holds, start, stop):
    """The least whole number from `start` short of `stop` at which `holds`, for a `holds` that is
    false below some number and true from it: the first of every 1,000 from `start`, and `stop` - 1,
    at which it holds, then a bisection within the step below; inf where it holds at none, or where
    `start` is past `stop`. `least` in hooks/decision.ts searches the same way."""
    if start >= stop:
        return np.inf
    lo = start
    for x in [*range(start, stop, 1_000), stop - 1]:
        if holds(x):
            hi = x
            while hi - lo > 1:
                mid = (lo + hi) // 2
                lo, hi = (lo, mid) if holds(mid) else (mid, hi)
            return hi
        lo = x
    return np.inf


def stated_above(beta):
    """The least threshold the question can work out at which it says to compact an answer of
    `beta`: it states the threshold to two decimals and compacts where β is below that, which holds
    exactly where the threshold is at least β's hundredths, rounded down, plus 0.005. A negative β
    compacts wherever sparkjoy asks, which is where the threshold rounds above 0, so from 0.005."""
    return (max(0, np.floor(round(beta * 100, 6))) + 0.5) / 100


BETA_TOP = 3  # the most a question lets β be (BETA_TOP in hooks/decision.ts)


def beta_below(p, c, x, bias=0, window=WINDOW):
    """The largest β, up to BETA_TOP, for which compacting at a turn end with `x` tokens of context
    is cheapest (`beta_is_cheapest`), by bisection; 0 where it is cheapest at no β."""
    holds = lambda beta: beta_is_cheapest(p, c, x, beta, bias, window)
    if not holds(0):
        return 0.0
    lo, hi = 0.0, BETA_TOP
    for _ in range(30):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if holds(mid) else (lo, mid)
    return lo


def beta_threshold(p, c, x, bias=0, window=WINDOW):
    """The β below which sparkjoy's question says to compact at a turn end with `x` tokens of
    context: `beta_below` to two decimals, as `betaThreshold` in hooks/decision.ts works it out."""
    return round(beta_below(p, c, x, bias, window), 2)


def asks_from(p, c, bias=0, window=WINDOW):
    """The least context at a turn end at which the β threshold sparkjoy's question states, rounded to
    two decimals, is above 0: where `beta_is_cheapest` holds for β = 0.005, searched as `firstAsked`
    in hooks/decision.ts searches (`least`); inf where it holds nowhere short of `window`. sparkjoy
    asks at a turn end from there."""
    return least(
        lambda x: beta_is_cheapest(p, c, x, 0.005, bias, window), 1_000, window
    )


def keep_worth(p, c, x, beta, bias=0, window=WINDOW):
    """V(x) in docs/cost-model.md ("Idle sessions"): what keeping the context at `x` tokens is worth
    over compacting there, in cached reads, for work at `beta`. J(X*), the least cost per unit of
    work of a cycle that compacts at any X up to `window` (`cycle`), prices the work each later
    request gets done. V is the most that the requests up to a later compaction get done at that
    price, less what they cost, their reads of the growing context and the g tokens each adds to
    the compaction's read; 0 where compacting now is cheapest. Over a cycle from K that is
    E(X) (J(X*) - J(X)), J and E its cost per unit of work and its effectiveness, at its most from
    x on, less its value at x. Each compaction counts at `biased(bias)` of its cost."""
    _, _, F0 = terms(p, c)

    def cost_and_work(X):
        cost, effectiveness = cycle(p, c, X, beta, scale=window)
        return cost - (1 - biased(bias)) * p.g * (X + F0), effectiveness

    X = np.append(np.arange(p.K + 100, window, 100.0), window)
    cost, effectiveness = cost_and_work(X)
    best = (cost / effectiveness).min()
    cost_x, work_x = cost_and_work(x)
    at = best * work_x - cost_x
    later = (best * effectiveness - cost)[X > x]
    return (later.max(initial=at) - at) / p.g


def gives_up(p, c, x, beta, bias=0, window=WINDOW):
    """What compacting an idle session with `x` tokens of context gives up, in cached reads, for work
    at `beta`: what keeping is worth (`keep_worth`) where the session goes on, and where it ends,
    after the share `p.idle_ended` of idle questions, the compaction's read of the context and its
    summary, which nothing uses."""
    return (1 - p.idle_ended) * keep_worth(
        p, c, x, beta, bias, window
    ) + p.idle_ended * biased(bias) * compaction_cost(x, False, p, c)


def idle_cache_write(p, c, x):
    """Expected cost, in cached reads, of keeping an idle session's `x` tokens of context: after the
    share `p.idle_lapsed` of idle checks, the cache has lapsed and the next request writes the
    context but P again."""
    return p.idle_lapsed * (c.write - 1) * (x - p.P)


def idle_compacts(p, c, x, beta, bias=0, window=WINDOW):
    """Whether compacting an idle session with `x` tokens of context costs less than keeping it,
    for work at `beta`: where the cache write that keeping risks (`idle_cache_write`) comes to at
    least what compacting gives up (`gives_up`). At a turn end, where keeping risks no cache write
    and the session goes on, the same rule compacts only from the most efficient threshold."""
    return x > p.K and idle_cache_write(p, c, x) >= gives_up(
        p, c, x, beta, bias, window
    )


def idle_compacts_from(p, c, beta, bias=0, window=WINDOW):
    """The least context from K at which compacting an idle session costs less than keeping it, for
    work of `beta` (`idle_compacts`); inf where it costs less at none short of `window`."""
    return least(
        lambda x: idle_compacts(p, c, x, beta, bias, window), int(np.ceil(p.K)), window
    )


def idle_start(p, c, bias=0, window=WINDOW):
    """Where sparkjoy starts asking in an idle session: the least context from K at which the β
    threshold its question states there (`idle_beta`), rounded to two decimals, is above 0, where
    compacting is cheapest for work of β 0.005 (`idle_compacts_from`), since a larger β only moves
    it later. `idleStart` in hooks/decision.ts finds the same, which tests/test_decision.py
    checks."""
    return idle_compacts_from(p, c, 0.005, bias, window)


def idle_beta(p, c, x, window=WINDOW):
    """The β below which compacting an idle session with `x` tokens of context costs less than
    keeping it to a later compaction up to `window` (`idle_compacts`), to within a thousandth: by
    bisection from 0 to 3, doubled while compacting still costs less there until past 1,000, as
    `betaBelow` in hooks/decision.ts searches; 0 where it costs more at every β. sparkjoy's idle
    question states it, to two decimals (`idleThreshold` in hooks/decision.ts)."""
    compacts = lambda beta: idle_compacts(p, c, x, beta, window=window)
    if not compacts(0):
        return 0.0
    lo, hi = 0.0, 3.0
    while hi < 1_000 and compacts(hi):
        lo, hi = hi, 2 * hi
    while hi - lo > 1e-3:
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if compacts(mid) else (lo, mid)
    return lo


# Default post-compaction parameters for Pi and Pi Durable (`modelFigures` in pi/shared.ts):
# default `keepRecentTokens` (20k) plus compact system prompt (4k) plus summary.
PI_KEEP_RECENT = 20_000
PI_SYSTEM_TOKENS = 4_000


@cache
def _doc_fit():
    """docs/figures.json's `fit`: what docs.py fitted to my sessions."""
    return json.loads(DOC_FIGURES.read_text(encoding="utf-8"))["fit"]


def _author_defaults():
    fitted = _doc_fit()
    values = {name: v["value"] for name, v in fitted["parameters"].items()}
    p = Params(**{f.name: values.get(f.name, 0) for f in fields(Params)})
    c = prices(fitted["prices"]["model"], 60 * fitted["prices"]["cache_minutes"])
    return p, c


def default_lines():
    """The β lines docs.py fitted to my logged checks (docs/figures.json's `fit.beta`), by kind of
    check (`report.beta_lines`), which each model's lines start from."""
    return {kind: Line(**line) for kind, line in _doc_fit()["beta"]["lines"].items()}


def default_pool():
    """The β docs.py read from my logged checks (docs/figures.json's `fit.beta.checks`), which a
    simulation draws from (`report.check_pool`)."""
    return Pool(**_doc_fit()["beta"]["checks"])


def defaults(harness="claude", c=None):
    """The parameters docs.py fitted to my sessions and their prices (docs/figures.json's `fit`),
    which `AUTHOR` in hooks/decision.ts rounds; for Pi and Pi Durable, with `modelFigures`'s
    smaller K and P (pi/shared.ts), priced at `c` when given."""
    p, dc = _author_defaults()
    if harness in ("pi", "durable"):
        use_c = dc if c is None else c
        k = min(p.K, PI_KEEP_RECENT + PI_SYSTEM_TOKENS + p.N)
        return replace(
            p, K=k, P=min(PI_SYSTEM_TOKENS, k * 0.5), h=min(p.h, use_c.write)
        ), use_c
    return p, dc


@cache
def default_start(harness="claude", window=WINDOW, c=None):
    """Where sparkjoy starts asking at a turn end with its default figures (`defaults`, `asks_from`).
    tests/test_decision.py checks it against `firstAsked` in hooks/decision.ts, which works it out
    from the rounded figures."""
    return asks_from(*defaults(harness, c), window=window)


@cache
def default_idle_start(harness="claude", window=WINDOW, c=None):
    """Where sparkjoy starts asking in an idle session with its default figures (`defaults`,
    `idle_start`). tests/test_decision.py checks it against `idleStart` in hooks/decision.ts."""
    return idle_start(*defaults(harness, c), window=window)


# How long after a session's last turn end, with no request since, it counts as ended, in seconds.
# Before then, `idle_returns` can't tell whether the user will return, and leaves the turn end out.
SETTLED = 24 * 3600


def idle_turn_ends(s, floor):
    """The turn ends after which sparkjoy sets its idle question's timer from `floor`, as
    hooks/register.ts decides, each with the cache lifetime its wait is for: where the turn's last
    request read `floor` or more, and the turn's requests (from `Session.begins`) wrote to the cache
    at one lifetime, an hour or five minutes, and not both. A turn that began before the window
    is left out, since its writes before the window are unknown."""
    begun = np.flatnonzero(s.begins)
    ends = []
    for j in np.flatnonzero(s.end):
        k = np.searchsorted(begun, j, side="right") - 1
        if k < 0:
            continue
        i = begun[k]
        hour, five = s.write1h[i : j + 1].any(), s.write5[i : j + 1].any()
        if s.size[j] >= floor:
            if hour != five:
                ends.append((j, 3600 if hour else 300))
            elif (
                not hour
                and not five
                and s.harness != "claude"
                and s.read[i : j + 1].any()
            ):
                # Pi and Pi Durable also arm their idle timer on pure cache hits and implicit-cache
                # providers whose usage reports cacheRead without cacheWrite (`idleWaitMs`).
                ends.append((j, s.ttl))
    return ends


def idle_after(s, j):
    """How long sparkjoy's idle timer could run after the turn end at request `j`: `Session.idle`,
    or after the window's last request, until the next turn started (`Session.returned`), the
    session ended (`Session.exited`) or now, whichever came first."""
    if j < len(s.size) - 1:
        return s.idle[j + 1]
    stop = time.time() if s.returned is None else s.returned
    return min(stop, s.exited or stop) - s.done[j]


def idle_wait(s, j, ttl):
    """How long after the turn end at request `j` sparkjoy asks its idle question, for a cache that
    lives `ttl`: IDLE[ttl] after the cache was last used, which is later than the turn end where Pi
    kept it warm (`Session.used`)."""
    return s.used[j] - s.done[j] + IDLE[ttl]


def idle_asked(s, j, ttl):
    """sparkjoy's idle question came after the turn end at request `j`, within the window: the
    session sat idle (`idle_after`) past the wait for a cache that lives `ttl` (`idle_wait`), and
    the wait ended before the window did."""
    wait = idle_wait(s, j, ttl)
    return idle_after(s, j) > wait and s.done[j] + wait < s.until


def idle_returns(S, ttl, floor):
    """Of the turn ends at which sparkjoy would set its idle question's timer (`idle_turn_ends`),
    after which a session sat idle long enough for that question (`idle_wait`), the shares where the
    next request came within `ttl` of the question, while the cache it refreshed still held, after
    that, and never. The question refreshes the cache by reading
    it, so keeping the context costs a cache write only in the second share. After a session's
    last turn end in the window, the next turn starts at `Session.returned` and the next request
    comes at `Session.resumed`; a last turn end with neither less than SETTLED before now is left out. Every
    session's turn ends count at `ttl`, whatever lifetime its own cache writes had, as `measure`
    counts each of its figures: how long a user stays away doesn't depend on the cache's lifetime."""
    within = after = never = 0
    now = time.time()
    for s in S:
        for j, _ in idle_turn_ends(s, floor):
            # The question comes `wait` after the turn end, and the cache it refreshes lives `ttl`.
            wait = idle_wait(s, j, ttl)
            if idle_after(s, j) <= wait:
                continue
            if j < len(s.size) - 1:
                back = s.t[j + 1] - s.done[j]
            elif s.returned is None:
                never += now - s.done[j] > SETTLED
                continue
            elif s.resumed is None:
                continue  # the user has typed, and no request has come yet
            else:
                back = s.resumed - s.done[j]
            if back <= wait + ttl:
                within += 1
            else:
                after += 1
    n = within + after + never
    share = lambda k: k / n if n else np.nan
    return {
        "turn_ends": n,
        "within": share(within),
        "after": share(after),
        "never": share(never),
    }


CHECK_OUTPUT = 100  # output tokens of a question


def question(size, c, read=None):
    """A question's cost in cached reads: its input, the context of `size` tokens, read from the cache, or
    where only `read` of them were, the rest priced as a cache write; and its output."""
    read = size if read is None else read
    return read + c.write * (size - read) + c.output * CHECK_OUTPUT


# The replay: every logged request stays, with its growth, output and timing,
# and only the compactions move.


def compaction_cost(ctx, cold, p, c):
    """Summary call's cost in cached reads: warm cache read, or cache write past `p.P` after a lapse."""
    input_cost = min(ctx, p.P) + c.write * max(ctx - p.P, 0.0) if cold else ctx
    return input_cost + c.output * p.N


def replay(s, p, c, threshold, ttl, anywhere=np.inf, idle=None, asks=None, auto=AUTO):
    """One session's cost under a policy, with the context each request then carried, what each
    request cost, a compaction before it included, the context each compaction the policy or
    Claude Code made before a request compacted (0 where none did), and the context the one after
    the session's last request compacted (0 where none did).
    The policy compacts at the end of any turn whose context reaches `threshold` (while the cache
    is warm), before sending the next request after any request whose input plus output reaches
    `anywhere` (paying a cold cache write if the cache lapsed), and with `idle`, at any turn end
    from that size after which the session sits idle for `idle_wait` seconds, as sparkjoy's timer
    does. `threshold`, `anywhere` and `idle` can instead hold one value per request. With `asks`, where
    sparkjoy starts asking at a turn end and in an idle session (None for no idle question), each
    request's cost also counts the `question` sparkjoy asks after it: at a turn end from the first,
    and once the session has sat idle, from the second, unless the turn end compacted. An idle
    question that keeps the context keeps its cache alive for `ttl` more. The session compacts at
    the end of its context window, before sending any request whose context reaches `auto`."""
    K, P = p.K, p.P
    threshold = np.broadcast_to(threshold, len(s.size))
    anywhere = np.broadcast_to(anywhere, len(s.size))
    idle_at = None if idle is None else np.broadcast_to(idle, len(s.size))
    lapse = lapsed(s, ttl)
    # A logged USER compaction is cold when it began more than `ttl` after the last cache read
    # (`t - gap` already reflects an idle check that `as_logged` placed between requests).
    user_cold = s.began - (s.t - s.gap) > ttl
    # Each compaction an arm makes brings the context to K, the E tokens read again included, all
    # at once, so
    # the requests after a dropped one give up E of their growth, the earliest first, where the
    # re-reading falls.
    growth = s.grew.astype(float)
    for j in np.flatnonzero(s.kind == POLICY):
        left = p.E
        for i in range(j + 1, min(j + SPAN, len(growth))):
            take = min(growth[i], left)
            growth[i], left = growth[i] - take, left - take
    trace, paid, compacted = (
        np.empty(len(s.size)),
        np.empty(len(s.size)),
        np.zeros(len(s.size)),
    )
    cost, ctx, pending_turn, pending_any, ended = 0.0, 0.0, False, False, False
    for j in range(len(s.size)):
        before = cost
        kind, grew, inp, out = s.kind[j], growth[j], s.inp[j], s.out[j]
        if kind in (FIRST, USER):
            if kind == USER:
                cost += compaction_cost(ctx, user_cold[j], p, c)
            ctx = s.size[j]
            cost += s.read[j] + c.write * s.write[j] + c.input * inp + c.output * out
        else:
            idled = idle_asked(s, j - 1, ttl)
            asked = (
                asks is not None
                and asks[1] is not None
                and idled
                and not pending_turn
                and ctx >= asks[1]
            )
            if asked:
                cost += question(ctx, c)
            # An idle question that keeps the context refreshes the cache, which then lives `ttl`
            # from the question, `idle_wait` after the turn end. A rewrite the log shows within `ttl`
            # had another cause, which the question doesn't prevent.
            cold = lapse[j] and not (
                asked and ttl < s.gap[j] and s.t[j] - s.used[j - 1] <= IDLE[ttl] + ttl
            )
            idle_hit = idle_at is not None and ctx >= idle_at[j - 1] and idled
            if pending_turn or idle_hit or pending_any:
                # Turn-end and idle compactions run while the cache is warm; any-request
                # compactions (such as Claude Code's 400k default) run before the next request, so
                # they pay a cold cache write after a lapse unless a turn-end or idle compaction
                # ran first.
                cost += compaction_cost(
                    ctx, cold and not pending_turn and not idle_hit, p, c
                )
                compacted[j] += ctx
                # After a compaction the context is K, or less where it held less to begin with,
                # which happens only below K, at a session's first turn ends.
                left = min(K, ctx)
                ctx, written = left + grew, max(left - P, 0) + grew
            else:
                ctx += grew
                # After a lapse the context is written again, but for the part of it, at most all
                # of it, read from a cache shared across sessions.
                written = max(ctx - P, 0) if cold else grew
            if ctx >= auto:
                cost += compaction_cost(ctx, cold, p, c)
                compacted[j] += ctx
                ctx, written = K + grew, K - P + grew
            cost += (
                max(ctx - written - inp, 0)
                + c.write * written
                + c.input * inp
                + c.output * out
            )
        # A reply that finished after the window's end leaves what follows it out of the window.
        inside = s.done[j] < s.until
        ended = bool(s.end[j]) and inside
        # sparkjoy weighs a turn end at its last request's input, as the hook logs it, though its
        # question and a compaction read the reply too. Claude Code weighs its next request by the
        # last one's input and output.
        if asks is not None and ended and ctx >= asks[0]:
            cost += question(ctx + out, c)
        trace[j], paid[j] = ctx, cost - before
        pending_turn = ended and ctx >= threshold[j]
        pending_any = inside and ctx + out >= anywhere[j]
    # A compaction after the session's last turn still runs its summary, and so does an idle
    # one within the window, with its question: the policy can't know the session is over.
    after = 0.0
    idled = idle_asked(s, len(s.size) - 1, ttl)
    if (
        asks is not None
        and asks[1] is not None
        and ended
        and idled
        and not pending_turn
        and ctx >= asks[1]
    ):
        after += question(ctx, c)
    closing = 0.0
    if (
        pending_turn
        or pending_any
        or (idle_at is not None and ended and idled and ctx >= idle_at[-1])
    ):
        after += compaction_cost(ctx, False, p, c)
        closing = ctx
    cost += after
    paid[-1] += after
    return cost, trace, paid, compacted, closing


def arm(S, p, c, ttl, threshold, betas=(BASE,), **kw):
    """Each session's cost under one policy, `replay`'s with these arguments, and its effectiveness, the sum
    of its requests' work (`request_work`), for each β in `betas`."""
    cost, effectiveness = np.empty(len(S)), np.empty((len(S), len(betas)))
    for i, s in enumerate(S):
        params = kw if "auto" in kw else {"auto": s.auto, **kw}
        cost[i], trace, _, compacted, _ = replay(s, p, c, threshold, ttl, **params)
        effectiveness[i] = [request_work(s, trace, compacted, b).sum() for b in betas]
    return cost, effectiveness


def grid(S, p, c, ttl, betas=CHART_BETAS, every=False, **kw):
    """cost[i, t] and effectiveness[i, t, k] for each session i, threshold t and β in `betas`, plus
    the full window, compacting only near AUTO, as the last threshold. With `every`, sweeps
    any-request thresholds (`anywhere=t`) rather than turn-end thresholds."""
    arms = [
        arm(
            S,
            p,
            c,
            ttl,
            np.inf if every else t,
            betas,
            anywhere=t if every else np.inf,
            **kw,
        )
        for t in [*THRESHOLDS, np.inf]
    ]
    return np.stack([a[0] for a in arms], 1), np.stack([a[1] for a in arms], 1)


def best(cost, effectiveness, rows=slice(None)):
    """Per β: the threshold with the least cost per unit of effectiveness (inf for leaving it to the
    end of the context window, AUTO), and that cost against the full window."""
    J = cost[rows].sum(0)[:, None] / effectiveness[rows].sum(0)
    t = J.argmin(0)
    return np.append(THRESHOLDS, np.inf)[t], J[t, np.arange(J.shape[1])] / J[-1]


def pairs(S, p, c, ttl, turns, idles, betas=(BASE,)):
    """Each pair of starts' cost and effectiveness at each β in `betas`, summed over the sessions,
    compacting wherever sparkjoy asks and counting what its questions cost, keyed (turn-end start,
    idle start): at turn ends from the first, and in an idle session from the second, None
    compacting none."""
    return {
        (t, i): tuple(
            v.sum(0) for v in arm(S, p, c, ttl, t, betas, idle=i, asks=(t, i))
        )
        for t in turns
        for i in idles
    }


# Where Claude Code compacts an idle session on its own: from 200k, just before a one-hour cache
# lapses, and only in a session someone is attending, not a background one (hooks/register.ts,
# `idleStart`'s comment).
CC_IDLE = 200_000


def check(v, c):
    """A logged question's cost in cached reads, `question`'s at the context it was asked at, with the
    part a logged miss didn't read from the cache."""
    read, size = v.missed or (v.tokens, v.tokens)
    return question(size, c, read)


def asked(s, c):
    """What sparkjoy's questions and samples cost in cached reads at the prices `c`, each at the
    request it was asked after."""
    out = np.zeros(len(s.size))
    for v in [*s.verdicts, *s.samples, *s.turn_end_samples]:
        if v.tokens:
            out[max(int(np.searchsorted(s.t, v.t)) - 1, 0)] += check(v, c)
    return out


def as_logged(s):
    """The session as it ran, with the compactions sparkjoy and Claude Code made (DECIDED) kept where
    the log has them, wherever sparkjoy held Claude Code's off or didn't, as compactions the user
    typed, and the `anywhere` value `replay` takes to keep them: one after the session's last
    request has no request after it to mark, so a value of 0 at that request stands in for it, and
    the replay prices its summary. A logged idle check that ran between requests refreshed the cache at
    its own timestamp, so the next request's gap runs from that check rather than the earlier turn."""
    last = np.full(len(s.size), np.inf)
    if any(by in DECIDED and t > s.t[-1] for t, by, _ in s.compactions):
        last[-1] = 0
    gap = s.gap.copy()
    for v in s.verdicts:
        if v.idle is not None and v.tokens:
            j = int(np.searchsorted(s.t, v.t))
            if 0 < j < len(s.t) and s.t[j - 1] < v.t < s.t[j]:
                gap[j] = min(gap[j], s.t[j] - v.t)
    return (
        replace(s, kind=np.where(np.isin(s.made, DECIDED), USER, s.kind), gap=gap),
        last,
    )


def claude_code(window, auto=AUTO):
    """`replay`'s `(threshold, anywhere)` pair for a session that compacts at `window`, the end of
    its window: before the next request from it, where it is short of `auto`, as Claude Code's 400k
    default does, and otherwise near `auto`, where `replay` compacts by default."""
    return (np.inf, window) if window < auto else (np.inf, np.inf)


def mid_turn(s, made):
    """Of the requests `made` marks as the first after a compaction, those whose compaction came in
    the middle of a turn: the request before it ended no turn."""
    return made & np.append(False, ~s.end[:-1])


@dataclass
class Run:
    """A session replayed under one arm of `as_run`."""

    usd: float | None  # its cost in dollars, None for a model with no price here
    trace: np.ndarray  # the context each request carried
    # The context each decided compaction (sparkjoy or Claude Code) compacted, at the request after it.
    compacted: np.ndarray
    # What each request cost in dollars, with a compaction before it and a question after it, or
    # None for a model with no price here.
    paid: np.ndarray | None
    # Every compaction the arm makes: Claude Code's and, as the session ran, sparkjoy's, with those
    # after the session's last request, and the ones every arm keeps, such as a typed /compact.
    compactions: int


def as_run(s, p, opened=None, model=None, windows=None, idle_compact=None):
    """The session replayed as it ran, with its compactions where the log has them and sparkjoy's
    questions (`as_logged`), and then without sparkjoy's compactions, compacting at the end of a
    context window at each of `windows` (`claude_code`), at the list prices of its model, or of
    `model`. Without sparkjoy, on Claude Code with a one-hour cache in an open session, Claude Code
    also compacts an idle context from CC_IDLE (`idle_compact`); `opened` says whether the session
    was open, and by default it is where it ran in the foreground. Returns the questions' cost in
    dollars, the Run as it ran, its questions included, and a Run for each of `windows`."""
    if windows is None:
        windows = (AUTO, DEFAULT) if s.harness == "claude" else (s.auto,)
    if idle_compact is None:
        idle_compact = s.harness == "claude"
    if model is not None:
        priced = list_price(model) is not None
        c = prices(model if priced else "claude-opus-5-5", s.ttl)
    else:
        c_own = session_prices(s)
        priced = c_own is not None
        c = c_own if priced else prices("claude-opus-5-5", s.ttl)
    usd = lambda cost: cost * c.read if priced else None
    opened = not s.background if opened is None else opened
    idle = CC_IDLE if idle_compact and opened and s.ttl == 3600 else None
    questions = asked(s, c)
    logged, last = as_logged(s)
    # The log holds every compaction the harness made, so the replay as it ran makes none of its own.
    # `anywhere=last` keeps one after the last request even where that request ended no turn, as
    # automatic compactions mostly do; `last` holds no threshold below inf anywhere else.
    cost, trace, paid, *_ = replay(
        logged, p, c, np.inf, s.ttl, anywhere=last, auto=np.inf
    )
    paid += questions
    # Decided compactions (sparkjoy and the harness), each of the context the request before it carried.
    compacted = np.where(np.isin(s.made, DECIDED), np.append(0, trace[:-1]), 0)
    ran = Run(
        usd(cost + questions.sum()), trace, compacted, usd(paid), len(s.compactions)
    )
    kept = sum(by not in DECIDED for _, by, _ in s.compactions)
    without = []
    for window in windows:
        threshold, anywhere = claude_code(window, auto=s.auto)
        cost, trace, paid, compacted, closing = replay(
            s, p, c, threshold, s.ttl, anywhere=anywhere, idle=idle, auto=s.auto
        )
        made = int((compacted > 0).sum()) + (closing > 0) + kept
        without.append(Run(usd(cost), trace, compacted, usd(paid), made))
    return usd(questions.sum()), ran, without


def hundredths(beta):
    """The hundredth below each β in `beta`, from 0 to BETA_TOP, as whole hundredths: the β a
    question's verdict turns on (`stated_above`), as an index into `compacts_from`'s tables."""
    return np.clip(
        np.floor(np.round(np.asarray(beta, float) * 100, 6)), 0, 100 * BETA_TOP
    ).astype(int)


def compacts_from(p, c, window=WINDOW):
    """Where sparkjoy's question says to compact, for an answer of each hundredth of β from 0 to
    BETA_TOP (`hundredths`): at a turn end, from the least context at which `beta_is_cheapest`
    holds for the least threshold that compacts it (`stated_above`), and in a session sitting idle,
    from the least context from K at which `idle_compacts` does; inf where it holds nowhere short
    of `window`. The first of each is where sparkjoy asks from (`asks_from`, `idle_start`).
    A larger β compacts only from a larger context, so each search starts where the last ended.
    Returns `(turn, idle)`."""
    levels = (np.arange(100 * BETA_TOP + 1) + 0.5) / 100

    def table(holds, start):
        out = np.full(len(levels), np.inf)
        for i, b in enumerate(levels):
            start = least(lambda x, b=b: holds(x, b), start, window)
            if not np.isfinite(start):
                break
            out[i] = start
        return out

    return (
        table(lambda x, b: beta_is_cheapest(p, c, x, b, window=window), 1_000),
        table(lambda x, b: idle_compacts(p, c, x, b, window=window), int(np.ceil(p.K))),
    )


# How long after its turn end a check's verdict comes. sparkjoy drops a verdict once the next turn
# has begun (`stands` in hooks/register.ts), as it did for about half of my 1,930 checks at turn
# ends from December 4 to 13. For 98% of them, whether the next request came within 10 s of the
# turn end matches whether the verdict was dropped.
VERDICT_SECONDS = 10


def simulated(s, p, c, lines, pool, rng, compacts, asks):
    """One draw of the session as sparkjoy might have run it, for a session it didn't run in, at the
    prices `c` in dollars per cached read. Each turn end and each idle pause after it compacts from
    where `compacts` (`compacts_from`) puts a β drawn from `pool` for the turn after it, as if a
    check had logged it; checks are asked from `asks` (`replay`'s); a turn end's verdict is dropped
    where the next request came within VERDICT_SECONDS; and Claude Code compacts at the end of the
    window. Returns the Run, as `as_run` makes them, and each request's β, as `judged_betas` takes
    them in a session as it ran: the drawn β in a turn a verdict judged, and otherwise
    `lines["turn"]`'s at the context the turn starts at in this run."""
    turn = turn_of(s)
    drawn = pool.draw(rng, turn[-1] + 2)
    level = hundredths(drawn[turn + 1])
    turn_at, idle_at = compacts
    dropped = np.append(s.t[1:] - s.done[:-1] < VERDICT_SECONDS, False)
    cost, trace, paid, compacted, closing = replay(
        s,
        p,
        c,
        np.where(dropped, np.inf, turn_at[level]),
        s.ttl,
        idle=idle_at[level],
        asks=asks,
        auto=s.auto,
    )
    kept = sum(by not in DECIDED for _, by, _ in s.compactions)
    made = int((compacted > 0).sum()) + (closing > 0) + kept
    run = Run(cost * c.read, trace, compacted, paid * c.read, made)
    # The turn ends a verdict came after: where sparkjoy asked at the turn end and the verdict
    # stood, or where it asked once the session had sat idle.
    ended = np.flatnonzero(s.end & (s.done < s.until))
    judging = ended[
        ((trace[ended] >= asks[0]) & ~dropped[ended])
        | (
            (trace[ended] >= asks[1])
            & np.array([idle_asked(s, j, s.ttl) for j in ended], bool)
        )
    ]
    judged = np.isin(turn, turn[judging] + 1)
    line = lines["turn"].at(turn_starts(s, trace))[turn]
    return run, np.where(judged, drawn[turn], line)


# The policies `moments` compares, as (turn-end threshold, any-request threshold), inf for none:
# after any request as `/autocompact` does, only at turn ends, and at turn ends with `/autocompact`
# set higher as a backstop for long turns. The backstop pairs take a coarser grid, as there are many.
MOMENTS = (
    [(t, t) for t in THRESHOLDS]
    + [(t, np.inf) for t in THRESHOLDS]
    + [(t, y) for t in THRESHOLDS[::5] for y in THRESHOLDS[::5] if y > t]
)


def moments(S, p, c, ttl, betas, policies=MOMENTS):
    """For each policy, keyed (turn-end threshold, any-request threshold): the cost summed over the
    sessions, the compactions made in the middle of a turn, those at the end of the context window
    included, and the effectiveness at each β in `betas`, all also compacting idle sessions from
    where sparkjoy asks them (`idle_start`)."""
    idle = idle_start(p, c)
    out = {}
    for turn, anywhere in policies:
        cost = mid = 0.0
        effectiveness = np.zeros(len(betas))
        for s in S:
            spent, trace, _, at, _ = replay(
                s,
                p,
                c,
                np.inf if turn >= anywhere else turn,
                ttl,
                anywhere=anywhere,
                idle=idle,
            )
            cost, mid = cost + spent, mid + mid_turn(s, at > 0).sum()
            effectiveness += [request_work(s, trace, at, b).sum() for b in betas]
        out[turn, anywhere] = cost, mid, effectiveness
    return out


def turn_of(s):
    """Each request's turn, counted by the turn ends before it."""
    return np.concatenate([[0], np.cumsum(s.end)[:-1]])


def judged(s, sampled=False):
    """Each request's verdict on the work of its turn: the answer to compact or keep the model gave
    at the turn end before it, or None in a turn no answer judged. With `sampled`, an answer to a
    sample at that turn end (`Session.turn_end_samples`) counts too, for the β it gives the turn,
    though sparkjoy acted on none."""
    out = np.full(len(s.size), None, dtype=object)
    turn = turn_of(s)
    answers = [*s.verdicts, *s.turn_end_samples] if sampled else s.verdicts
    for v in sorted(answers, key=lambda v: v.t):
        j = int(np.searchsorted(s.t, v.t))
        if v.kind in ("compacted", "would compact", "kept") and j < len(s.t):
            out[turn == turn[j]] = v
    return out


def turn_starts(s, size=None):
    """The context each of the session's turns (`turn_of`) starts at, from its first request that
    carries one, as it ran or at each request's context in `size`; 0 where none does."""
    turn = turn_of(s)
    size = np.asarray(s.size if size is None else size, float)
    start = np.zeros(turn[-1] + 1 if len(turn) else 0)
    carry = np.flatnonzero(size > 0)
    first, at = np.unique(turn[carry], return_index=True)
    start[first] = size[carry[at]]
    return start


def judged_betas(s, lines):
    """Each request's β, for the work it does: in a turn a check or a sample at its start judged
    (`judged`) and that logged β, that β, counting each as right about the work ahead; in every
    other turn, the β that `lines["turn"]` (`report.beta_lines`) gives at the context where a check
    was or would have been asked: the check's, or in a turn no check judged, the context the turn
    starts at (`turn_starts`)."""
    v = judged(s, sampled=True)
    x = np.array([u.tokens if u is not None and u.tokens else 0 for u in v], float)
    x = np.where(x > 0, x, turn_starts(s)[turn_of(s)])
    logged = np.array(
        [np.nan if u is None or u.beta is None else u.beta for u in v], float
    )
    return np.where(np.isnan(logged), lines["turn"].at(x), logged)


def request_work(s, trace, compacted, beta, mid=Line(MID_BETA)):
    """Each request's modeled work at context `trace` and its turn's β, `beta`. After a mid-turn
    compaction in `compacted` from `x_pre`, while the context is below `x_pre`, a request does what
    it would at `x_pre` times (x / x_pre)^b, for b on the Line `mid` at `x_pre`; capped at its own
    work, so a mid-turn compaction never raises work.
    Pass `mid=None` to omit the mid-turn penalty."""
    trace = np.asarray(trace, float)
    beta = np.broadcast_to(np.asarray(beta, float), trace.shape)
    with np.errstate(divide="ignore", invalid="ignore"):
        w = np.where(trace > 0, eta(trace, beta), 0.0)
    if mid is None:
        return w
    mt = mid_turn(s, np.asarray(compacted) > 0)
    if mt.any():
        turn = turn_of(s)
        arange = np.arange(len(trace))
        for j in np.flatnonzero(mt):
            x_pre = float(compacted[j])
            idx = (turn == turn[j]) & (arange >= j) & (trace > 0) & (trace < x_pre)
            if idx.any():
                w_mid = eta(x_pre, beta[idx]) * (trace[idx] / x_pre) ** mid.at(x_pre)
                w[idx] = np.minimum(w[idx], w_mid)
    return w


def work_price(s, trace, c):
    """What an ordinary request at `trace` costs in dollars: its context read from the cache plus
    its input and output. A compaction's summary and the cache write after it are cost, not work,
    so they stay out of the price."""
    return (np.maximum(trace - s.inp, 0) + c.input * s.inp + c.output * s.out) * c.read


def fisher(work, price, a, b):
    """The Fisher index of arm a's work over arm b's: the geometric mean of the two comparisons at
    each arm's prices, each request counting by what its work costs in that arm. The ratio of a
    request's work in two arms needs no unit; the prices weigh the requests against each other."""
    r = work[a] / work[b]
    at_b = (price[b] * r).sum() / price[b].sum()
    at_a = price[a].sum() / (price[a] / r).sum()
    return float(np.sqrt(at_b * at_a))


def geks(work, price):
    """Each arm's work done, in a unit common to the arms in `work`, from the Fisher index of each
    pair (`fisher`). Pairwise Fisher indexes don't chain, so each arm's level is the geometric mean
    of its index against every arm (the GEKS index), and any two arms compare as their levels do."""
    arms = tuple(work)
    F = {(a, a): 1.0 for a in arms}
    for i, a in enumerate(arms):
        for b in arms[i + 1 :]:
            F[a, b] = fisher(work, price, a, b)
            F[b, a] = 1.0 / F[a, b]
    return {a: float(np.prod([F[a, b] for b in arms]) ** (1 / len(arms))) for a in arms}


def estimate(
    p,
    c,
    betas,
    *,
    mid=Line(MID_BETA),
    stretch=3.1,
    opened=False,
    requests=500_000,
    seed=0,
):
    """Estimate relative cost, work done, and efficiency across `full`, `default`, `fixed_turn_end`,
    and `sparkjoy` from `Params`, prices, and one β per request in turns a verdict judged
    (`judged_betas(s, lines)[[v is not None for v in judged(s)]]`; raw verdicts overcount kept
    stretches) without transcripts.

    Generates synthetic sessions from `p.turn`, `p.turn_cv`, `p.session_requests`, `p.idle_turns`,
    `p.idle_lapsed`, `p.idle_ended`, and `stretch` (mean turns between independent redraws of β
    from `betas`, preserving its marginal distribution with lag-1 correlation `1 - 1 / stretch`;
    3.1 comes from `r = 0.68` across 343 consecutive turn-end verdicts in Dec 4–10), then runs
    them through `replay`, compacting where `compacts_from` puts each turn's β, `request_work`,
    `work_price`, and `geks`. Pass `mid=None` to omit the mid-turn penalty, and `opened=True` to
    enable Claude Code's idle compaction at `CC_IDLE` on `full` and `default`."""
    pool = np.round(np.asarray(betas, float), 2)
    # `replay` checks only `gap > ttl` and `gap <= IDLE[ttl] + ttl`, so any ttl reproduces the
    # same lapse outcomes from `p.idle_turns`, `p.idle_lapsed`, and `p.idle_ended`.
    ttl = 3600
    p_end_turn = min(p.turn / p.session_requests, 1.0)
    # `p.idle_turns` divides interior idle pauses by all turn ends (the last gets gap 0), so
    # rescale for the `n_turns - 1` interior turn ends.
    p_idle = min(p.idle_turns / (1.0 - p_end_turn), 1.0) if p_end_turn < 1 else 0.0
    p_after = p.idle_lapsed / (1.0 - p.idle_ended)
    m_nb = p.turn - 1.0
    v_nb = (p.turn_cv * p.turn) ** 2
    r_nb = m_nb * m_nb / (v_nb - m_nb)
    q_nb = m_nb / v_nb

    turn_at, idle_at = compacts_from(p, c)
    turn_start, idle_s = turn_at[0], idle_at[0]
    cc_idle = CC_IDLE if opened else None

    rng = np.random.default_rng(seed)
    arms = ("full", "default", "fixed_turn_end", "sparkjoy")
    costs = dict.fromkeys(arms, 0.0)
    work = {a: [] for a in arms}
    price = {a: [] for a in arms}
    req_tot = 0

    while req_tot < requests:
        n_turns = int(rng.geometric(p_end_turn))
        t_lens = 1 + rng.negative_binomial(r_nb, q_nb, size=n_turns)
        n = int(t_lens.sum())
        starts = rng.random(n_turns + 1) < (1.0 / stretch)
        starts[0] = True
        t_betas = rng.choice(pool, n_turns + 1)[np.cumsum(starts) - 1]
        rb = np.repeat(t_betas[:-1], t_lens)
        nb = np.repeat(t_betas[1:], t_lens)

        ends_idx = np.cumsum(t_lens) - 1
        end = np.zeros(n, bool)
        end[ends_idx] = True

        gap = np.full(n, 10.0)
        gap[0] = 0.0
        idle_arr = np.zeros(n)
        idled = rng.random(n_turns - 1) < p_idle
        after = rng.random(n_turns - 1) < p_after
        nxt = ends_idx[:-1] + 1
        g_sec = np.where(after[idled], float(IDLE[ttl] + ttl + 60), float(ttl + 60))
        gap[nxt[idled]] = g_sec
        idle_arr[nxt[idled]] = g_sec
        t = np.cumsum(gap)

        size = np.full(n, p.P + p.g)
        read = np.zeros(n)
        read[0] = p.P
        write = np.zeros(n)
        write[0] = p.g
        kind = np.full(n, NORMAL)
        kind[0] = FIRST
        grew = np.full(n, p.g)
        grew[0] = 0.0
        zeros = np.zeros(n)
        falses = np.zeros(n, bool)
        s = Session(
            path=Path("synthetic"),
            title="",
            model="",
            version="",
            background=False,
            verdicts=[],
            samples=[],
            turn_end_samples=[],
            lines=[],
            t=t,
            done=t,
            used=t,
            made=np.full(n, "", dtype=object),
            began=np.full(n, np.nan),
            kind=kind,
            size=size,
            read=read,
            write=write,
            write5=zeros,
            write1h=zeros,
            inp=np.full(n, p.inp),
            out=np.full(n, p.out),
            grew=grew,
            recent=falses,
            gap=gap,
            idle=idle_arr,
            rewrote=falses,
            end=end,
            begins=falses,
            ttl=ttl,
            durations=[],
            reads=[],
            calls=[],
            failed=[],
            said=[],
            compactions=[],
            summaries=[],
            resumed=None,
            returned=None,
            exited=None,
            until=np.inf,
        )
        sj_t = turn_at[hundredths(nb)]
        sj_i = idle_at[hundredths(nb)]
        for a, kw in (
            ("full", {"threshold": np.inf, "anywhere": np.inf, "idle": cc_idle}),
            ("default", {"threshold": np.inf, "anywhere": DEFAULT, "idle": cc_idle}),
            (
                "fixed_turn_end",
                {"threshold": DEFAULT, "anywhere": np.inf, "idle": idle_s},
            ),
            (
                "sparkjoy",
                {
                    "threshold": sj_t,
                    "anywhere": np.inf,
                    "idle": sj_i,
                    "asks": (turn_start, idle_s),
                },
            ),
        ):
            cost, trace, _, compacted, _ = replay(s, p, c, ttl=ttl, **kw)
            costs[a] += cost
            work[a].append(request_work(s, trace, compacted, rb, mid))
            price[a].append(work_price(s, trace, c))
        req_tot += n

    levels = geks(
        {a: np.concatenate(work[a]) for a in arms},
        {a: np.concatenate(price[a]) for a in arms},
    )
    return {
        a: {
            "cost": float(costs[a] / costs["full"]),
            "work": float(levels[a] / levels["full"]),
            "efficiency": float(
                (levels[a] / levels["full"]) / (costs[a] / costs["full"])
            ),
        }
        for a in arms
    }
