#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy>=2.1"]
# ///
"""Builds the requests of the cases made up to find the highest β the model
gives, which `run.py` asks at, for publishing.

    uv run --script evals/ceiling.py [case-id ...]

Each case is a moment in a session whose next work leans on nearly all of a
large context, where a compaction would likely lead to a mistake. Both are in
Leaf, and both are labelled keep in `cases.json`:

- made-flake-bisect: midway through finding why a lock test hangs in CI about
  once in 30 runs. Five hours of stress runs, each a few hundred runs of the
  test at one commit, have narrowed it to one commit, against one verdict that
  turned out wrong, and the next step reads that commit's diff against the 31
  hang traces the runs printed, which exist only in the transcript.
- made-advice-migration: a hand migration of the advice codes in
  `src/leaf/base/findings.py`, which the session read in full, half done:
  each code gets the guarantee it would keep if it refused, by a table the
  session drew up and the user corrected with seven rules, the last of them
  six single rows, and the rest must follow the same table and rules.

Each keeps the settings, system prompt and tools of the published request of
a real case (`BASE`), and the instruction files Claude Code attached to its
first message, and replaces the rest of its messages (`request`). What a
session read of Leaf, its files and history, comes from a checkout of Leaf at
`PIN` (`LEAF`); what it ran, such as the stress runs, is made up here from a
seeded generator, so each build writes the same request.

`cases.json` gives each case the size the plugin states: what the request the
turn's reply answered held. A made-up case has that size only by the API's
count, so the build checks it against that count, as `build.py` checks a real
case's against its transcript, then leaves the request waiting to publish.
"""

import ast
import http.client
import json
import random
import re
import subprocess
import sys
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "model"))
import build  # noqa: E402
import run  # noqa: E402

BASE = "leaf-data-attrs-merged"
LEAF = Path.home() / "workspace/leaf"
# Leaf's main at the end of 26 November 2026, where both sessions start.
PIN = "19a7705e37ef6be4b31f0e360abf5e55985c9319"
# The last commit before the stress runs' range, the end of 20 November.
BEFORE = "8faa6acf1d8b128fa986a5082ae42988eca8b6e8"
HOME = "/Users/maximilian"
ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(LEAF), *args], capture_output=True, text=True, check=True
    ).stdout


def show(path: str) -> str:
    return git("show", f"{PIN}:{path}")


def numbered(text: str, offset: int = 1, limit: int | None = None) -> str:
    """`text` as Claude Code's Read tool returns it, from line `offset`."""
    lines = text.splitlines()[offset - 1 :]
    if limit is not None:
        lines = lines[:limit]
    return "\n".join(f"{offset + k}\t{line}" for k, line in enumerate(lines))


def line_of(text: str, needle: str) -> int:
    """The number of the first line of `text` that holds `needle`."""
    return next(n for n, line in enumerate(text.splitlines(), 1) if needle in line)


class Session:
    """A session's messages as Claude Code sends them, on `base`'s: each tool
    result is followed by the reminder `base` repeats most, its output style's."""

    def __init__(self, base: dict, worktree: str, branch: str, seed: int):
        self.rng = random.Random(seed)
        self.worktree = f"{HOME}/workspace/{worktree}"
        self.branch = branch
        self.base = base
        reminders = Counter(
            json.dumps(m) for m in base["messages"] if m["role"] == "system"
        )
        self.style = json.loads(reminders.most_common(1)[0][0])
        self.messages: list[dict] = []

    def id(self) -> str:
        return "toolu_01" + "".join(self.rng.choices(ALPHABET, k=22))

    def opening(self, prompt: str) -> None:
        """The first message: the instruction files and context Claude Code
        attaches, as it attached them to `base`'s session but for this
        worktree and branch, then the user's prompt."""
        blocks = [
            b
            for m in self.base["messages"]
            if m["role"] == "user" and isinstance(m["content"], list)
            for b in m["content"]
            if b.get("type") == "text"
        ]
        instructions = next(
            b["text"]
            for b in blocks
            if "Codebase and user instructions are shown below" in b["text"]
        )
        context = next(b["text"] for b in blocks if "# gitStatus" in b["text"])
        worktree = re.search(r"workspace/(leaf\.[\w-]+)/AGENTS\.md", instructions)[1]
        instructions = instructions.replace(
            f"workspace/{worktree}/", f"{self.worktree.removeprefix(HOME + '/')}/"
        )
        commits = git("log", "--first-parent", "--format=%h %s", "-5", PIN)
        context = re.sub(
            r"Current branch: \S+", f"Current branch: {self.branch}", context
        )
        context = re.sub(
            r"Recent commits:\n.*?\n\n",
            f"Recent commits:\n{commits}\n",
            context,
            flags=re.DOTALL,
        )
        self.messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": instructions},
                    {"type": "text", "text": context},
                    {"type": "text", "text": prompt},
                ],
            }
        )

    def user(self, text: str) -> None:
        self.messages.append(
            {"role": "user", "content": [{"type": "text", "text": text}]}
        )

    def step(self, text: str | None, *calls: tuple[str, dict, str]) -> None:
        """An assistant message of `text` and tool `calls`, each (tool, input,
        what it returned), and the message of their results."""
        ids = [self.id() for _ in calls]
        content = [{"type": "text", "text": text}] if text else []
        content += [
            {
                "type": "tool_use",
                "id": i,
                "name": name,
                "input": given,
                "caller": {"type": "direct"},
            }
            for i, (name, given, _) in zip(ids, calls, strict=True)
        ]
        self.messages.append({"role": "assistant", "content": content})
        self.messages.append(
            {
                "role": "user",
                "content": [
                    {"tool_use_id": i, "type": "tool_result", "content": out}
                    | ({"is_error": False} if name == "Bash" else {})
                    for i, (name, _, out) in zip(ids, calls, strict=True)
                ],
            }
        )
        self.messages.append(self.style)

    def reply(self, text: str) -> None:
        self.messages.append(
            {"role": "assistant", "content": [{"type": "text", "text": text}]}
        )

    # Tool calls, each (tool, input, what it returned).

    def read(self, path: str, offset: int | None = None, limit: int | None = None):
        given = {"file_path": f"{self.worktree}/{path}"}
        if offset is not None:
            given["offset"] = offset
        if limit is not None:
            given["limit"] = limit
        return "Read", given, numbered(show(path), offset or 1, limit)

    def bash(self, command: str, description: str, out: str, **extra):
        given = {"command": command, "description": description} | extra
        return "Bash", given, out

    def write(self, path: str, content: str):
        full = f"{self.worktree}/{path}"
        return (
            "Write",
            {"file_path": full, "content": content},
            f"File created successfully at: {full}",
        )

    def edit(self, path: str, old: str, new: str):
        full = f"{self.worktree}/{path}"
        return (
            "Edit",
            {"file_path": full, "old_string": old, "new_string": new},
            f"The file {full} has been updated successfully.",
        )


# made-flake-bisect

# The test that hangs. Pytest names a test's tmp_path for its first 30
# characters.
HUNG = "test_a_waiting_purpose_lock_follows_a_removed_holder"


@dataclass(frozen=True)
class Commit:
    index: int  # in the stress runs' range, from 0
    sha: str
    when: str  # MM-DD HH:MM, Pacific
    subject: str

    @property
    def pr(self) -> str:
        return m[1] if (m := re.search(r"\((#\d+)\)$", self.subject)) else self.sha

    @property
    def name(self) -> str:
        return f"{self.index} ({self.pr})"


def flake_range() -> list[Commit]:
    """The commits that touch Leaf's Python from the end of 20 November to `PIN`,
    oldest first: those a stress run can tell apart."""
    out = git(
        "log",
        "--first-parent",
        "--reverse",
        "--date=format:%m-%d %H:%M",
        "--format=%h\t%ad\t%s",
        f"{BEFORE}..{PIN}",
        "--",
        "src/leaf",
        "tests/model",
        "tests/conftest.py",
        "tests/interact_support.py",
        "pyproject.toml",
        "uv.lock",
    )
    return [Commit(k, *line.split("\t", 2)) for k, line in enumerate(out.splitlines())]


# Where the hang and its rate change in the range, by index: from `CULPRIT` the
# test can hang, rarely from somewhere in 33–38, and often again from `RISE`;
# `FIRST_FAILED` is the head of the first CI run it failed in.
CULPRIT, RISE, FIRST_FAILED = 30, 40, 44


@dataclass(frozen=True)
class Chunk:
    """What one stress run of 100 copies of the test found: hangs at the
    second wait (A), at the first (B), and slow acquires, with no spawn in the
    window (n) or with one (N)."""

    a: int
    b: int
    n: int
    big_n: int
    # Hangs in which `lsof` found nothing but the waiter on the inode.
    unheld: int = 0


@dataclass
class Run:
    rev: str  # a commit's index in the range, as a string, or HEAD
    chunks: list[Chunk]
    tagged: bool = True  # the plugin's second version, which traces spawns
    band: bool = True
    alone: bool = False
    after: str | None = None  # the one module the copies run after

    def total(self, field: str) -> int:
        return sum(getattr(c, field) for c in self.chunks)


def c(*counts: int) -> Chunk:
    return Chunk(*counts)


class Flake:
    """The stress runs of made-flake-bisect, and the traces they print."""

    def __init__(self, session: Session):
        self.s = session
        self.rng = session.rng
        self.commits = flake_range()
        self.test = show("tests/model/test_concurrent_locks.py")
        state = show("src/leaf/base/state.py")
        self.lines = {
            "observed": line_of(self.test, "return lock(stream, operation)"),
            "wait": line_of(self.test, "with state.flocked(path) as stream"),
            "acquire": line_of(state, "        fcntl.flock(f, fcntl.LOCK_EX)"),
            "descriptor": line_of(state, "acquire(held, path, deadline)"),
            "flocked": line_of(
                state, "flocked_descriptor(path, flags, deadline=deadline) as held"
            ),
            "first": line_of(self.test, "assert waiting.wait(STATED_TIMEOUT)"),
            "second": line_of(self.test, "assert entered.wait(STATED_TIMEOUT)"),
        }
        self.head_when = git(
            "log", "-1", "--format=%ad", "--date=format:%m-%d %H:%M", PIN
        ).strip()
        self.pytest_run = 1270
        self.ino = 91_833_000
        self.pid = 51_400
        self.thread = 0x16B5E3000

    def commit(self, rev: str) -> str:
        if rev == "HEAD":
            return f"HEAD ({PIN[:10]})"
        c = self.commits[int(rev)]
        return f"{c.sha} ({c.pr}, {c.when})"

    def tmp(self, worker: int, k: int) -> str:
        return (
            f"/private/var/folders/9l/x8n7b2ld3qv5g1mcwq7yd4zr0000gn/T/pytest-of-maximilian/"
            f"pytest-{self.pytest_run}/popen-gw{worker}/{HUNG[:30]}{k}"
        )

    def page(self) -> str:
        digest = "".join(self.rng.choices("0123456789abcdef", k=16))
        session = self.rng.randrange(3, 60)
        return (
            f"/private/var/folders/9l/x8n7b2ld3qv5g1mcwq7yd4zr0000gn/T/pytest-of-maximilian/"
            f"pytest-{self.pytest_run}/session{session}/leaf/pages/{digest}"
        )

    def trace(self, kind: str, k: int, tagged: bool) -> list[str]:
        """report.py's lines for copy `k` of the test: a slow acquire on the
        retry path (n), one with a spawn in the window (N), a hang at the
        second wait with a holder (A) or without one (A0), or at the first (B).
        `tagged` runs had the plugin's second version, which traces spawns and
        polls the inode's holders."""
        rng = self.rng
        worker = rng.randrange(8)
        pid = self.pid + worker * 7
        fd = rng.choice([11, 12, 13, 13, 13, 14, 15])
        waiter = fd + 1
        self.ino += rng.randrange(40, 900)
        ino, fresh = self.ino, self.ino + rng.randrange(3, 30)
        tmp = self.tmp(worker, k)
        t = 0.0
        lines = []

        def event(who: str, what: str, detail: str, dt: float = 0.0001) -> None:
            nonlocal t
            t += dt
            lines.append(f"   +{t:.4f}  {who:<7} {what:<9} {detail}")

        def stack(thread: str, frames: list[str]) -> None:
            address = self.thread + rng.randrange(1, 99) * 0x1000
            lines.append(f'   Thread 0x{address:X} (idle): "{thread}"')
            lines.extend(f"       {frame}" for frame in frames)

        event("main", "open", f"purpose.lock → fd {fd} (ino {ino})", 0)
        event("main", "flock", f"fd {fd} EX → held", 0.0002)
        if kind == "B":
            t = 120 + rng.random() * 0.02
            lines.append(
                f"   +{t:.4f}  main    waiting.wait timed out (120 s): the waiter never reached flock"
            )
            lines.append(f"   py-spy dump --pid {pid}, executor thread:")
            stack(
                f"ThreadPoolExecutor-{k}_0",
                [
                    "_worker (concurrent/futures/thread.py:90)",
                    "run (threading.py:1012)",
                    "_bootstrap_inner (threading.py:1075)",
                    "_bootstrap (threading.py:1032)",
                ],
            )
            return lines
        event(
            "waiter",
            "open",
            f"purpose.lock → fd {waiter} (ino {ino})",
            0.0009 + rng.random() * 0.003,
        )
        event("waiter", "flock", f"fd {waiter} EX → waiting")
        spawned = kind in ("N", "A")
        server = rng.randrange(60_000, 69_999)
        page = self.page()
        command = f"{self.s.worktree}/.tmp/flake/wt/.venv/bin/python3 -P -m leaf server _serve {page} --handshake {fd}"
        if spawned and tagged:
            thread = rng.choice([23, 27, 31, 31, 34, 38, 41])
            event(
                f"T-{thread}",
                "spawn",
                f'pid {server} by "Thread-{thread} (_run)": {command} (lock fds open: {fd}, {waiter})',
                0.0001 + rng.random() * 0.0005,
            )
        event(
            "main",
            "unlink",
            f"purpose.lock (ino {ino})",
            0.0002 + rng.random() * 0.0006,
        )
        event("main", "close", f"fd {fd}", 0.0004)
        both = f"{pid} fd {waiter} (waiting), {server} fd {fd}"
        alone = f"{pid} fd {waiter} (waiting)"
        if kind in ("A", "A0"):
            if tagged:
                for poll in range(1, 9):
                    t = 0.25 * poll + rng.random() * 0.003
                    event("poll", "poll", f"ino {ino}: {both if spawned else alone}", 0)
                lines.append(
                    "   (polls every 5 s from +2 s; holders unchanged through +117 s)"
                )
            t = 120 + rng.random() * 0.01
            lines.append(f"   +{t:.4f}  main    entered.wait timed out (120 s)")
            lines += [
                f"   lsof at timeout, ino {ino}:",
                "   COMMAND     PID       USER   FD   TYPE DEVICE SIZE/OFF     NODE NAME",
                f"   python3.1 {pid} maximilian   {waiter}u   REG   1,18        0 {ino} {tmp}/purpose.lock",
            ]
            if kind == "A":
                lines.append(
                    f"   python3.1 {server} maximilian   {fd}u   REG   1,18        0 {ino} {tmp}/purpose.lock"
                )
                if tagged:
                    lines += [
                        f"   ps -o pid,ppid,pgid,etime,command -p {server}:",
                        "     PID  PPID  PGID ELAPSED COMMAND",
                        f"   {server} {pid} {server}   02:00 {command}",
                    ]
            lines.append(f"   py-spy dump --pid {pid}, waiter thread:")
            stack(
                f"ThreadPoolExecutor-{k}_0",
                [
                    f"traced_flock (locktrace.py:{line_of(LOCKTRACE, '# blocks until the holder lets go')})",
                    f"observed (test_concurrent_locks.py:{self.lines['observed']})",
                    f"acquire (leaf/base/state.py:{self.lines['acquire']})",
                    f"flocked_descriptor (leaf/base/state.py:{self.lines['descriptor']})",
                    "__enter__ (contextlib.py:141)",
                    f"flocked (leaf/base/state.py:{self.lines['flocked']})",
                    "__enter__ (contextlib.py:141)",
                    f"wait (test_concurrent_locks.py:{self.lines['wait']})",
                    "run (concurrent/futures/thread.py:59)",
                    "_worker (concurrent/futures/thread.py:93)",
                    "run (threading.py:1012)",
                ],
            )
            return lines
        # A slow acquire: the waiter wakes once the holder lets go.
        woke = 0.45 + rng.random() * 2.6 if kind == "N" else 0.41 + rng.random() * 0.9
        if tagged:
            for poll in range(1, 9):
                if 0.25 * poll >= woke:
                    break
                t = 0.25 * poll + rng.random() * 0.003
                held = both if spawned and 0.25 * poll < woke - 0.08 else alone
                event("poll", "poll", f"ino {ino}: {held}", 0)
        t = woke
        event("waiter", "flock", f"fd {waiter} EX → held after {woke - 0.0019:.3f}s", 0)
        event("waiter", "stat", "purpose.lock → ENOENT", 0.0002)
        event("waiter", "unlock", f"fd {waiter}")
        event("waiter", "close", f"fd {waiter}")
        event(
            "waiter",
            "open",
            f"purpose.lock → fd {waiter} (ino {fresh}, created)",
            0.0004,
        )
        event("waiter", "flock", f"fd {waiter} EX → held")
        event("waiter", "samestat", "purpose.lock → same")
        event("waiter", "samestat", "purpose.lock → same", 0.0002)
        event("main", "take_lease", "purpose.lock → None", 0.0006)
        event("waiter", "unlock", f"fd {waiter}", 0.0009)
        event("waiter", "close", f"fd {waiter}")
        return lines

    def chunk(self, run: Run, first: int, chunk: Chunk) -> str:
        """What `stress.sh` prints for one run of 100 copies."""
        rng = self.rng
        self.pytest_run += 1
        self.pid += 113 + rng.randrange(60)
        kinds = (
            ["A"] * (chunk.a - chunk.unheld)
            + ["A0"] * chunk.unheld
            + ["B"] * chunk.b
            + ["N"] * chunk.big_n
            + ["n"] * chunk.n
        )
        where = dict(zip(rng.sample(range(100), len(kinds)), kinds, strict=True))
        marks = {
            "A": "F",
            "A0": "F",
            "B": "f",
            "n": "n" if run.tagged else "s",
            "N": "N" if run.tagged else "s",
        }
        mode = (
            "the test alone"
            if run.alone
            else f"{run.after}, then the copies"
            if run.after
            else "tests/model, the copies spread through its order"
        )
        sha, when = (
            (PIN[:10], self.head_when)
            if run.rev == "HEAD"
            else (self.commits[int(run.rev)].sha, self.commits[int(run.rev)].when)
        )
        out = [
            f"== stress {sha} ({when}): copies {first}-{first + 99}",
            f"   {mode}, -n 8, {'taskpolicy -b' if run.band else 'no band'}",
        ]
        for row in range(5):
            cells = "".join(
                marks.get(where.get(20 * row + j, ""), ".") for j in range(20)
            )
            span = f"{first + 20 * row}-{first + 20 * row + 19}"
            out.append(f"   {span:>9} {cells}")
        details = []
        for pos in sorted(where):
            kind = where[pos]
            k = first + pos
            head = {
                "A": f"-- {k} F  A: waiter did not acquire the currently named lock (120.0s)",
                "A0": f"-- {k} F  A: waiter did not acquire the currently named lock (120.0s)",
                "B": f"-- {k} f  B: waiter did not open the prior holder's inode (120.0s)",
                "n": f"-- {k} {marks['n']}  slow acquire",
                "N": f"-- {k} {marks['N']}  slow acquire",
            }[kind]
            details.append(head)
            details += self.trace(kind, k, run.tagged)
        hangs = chunk.a + chunk.b
        minutes = 4.6 + rng.random() * 1.3 + 2.0 * hangs / 8
        ok = 100 - hangs
        summary = f"== {ok}/100 ok · A {chunk.a} · B {chunk.b} · slow "
        summary += (
            f"{chunk.n} without a spawn, {chunk.big_n} with one"
            if run.tagged
            else f"{chunk.n + chunk.big_n}"
        )
        summary += f" · {int(minutes)}m{int(minutes % 1 * 60):02d}s"
        return "\n".join([*out, *details, summary])

    def stress(self, run: Run, start: int = 1):
        """One Bash call per chunk of `run`, from copy `start`."""
        flags = ("" if run.band else " --no-band") + (" --alone" if run.alone else "")
        calls = []
        for n, chunk in enumerate(run.chunks):
            first = start + 100 * n
            command = f"cd {self.s.worktree} && bash .tmp/flake/stress.sh {run.rev if run.rev == 'HEAD' else self.commits[int(run.rev)].sha} {first}-{first + 99}{flags}"
            calls.append(
                self.s.bash(
                    command,
                    f"Stress the lock test at {self.commit(run.rev)}",
                    self.chunk(run, first, chunk),
                    timeout=600000,
                )
            )
        return calls


# The harness the session writes: a pytest plugin that traces the test's lock
# file, a report that prints what it traced, and the script that runs both at
# a commit, printing what the made-up runs below show it printing.
LOCKTRACE = '''"""Traces the lock test's own lock file through each copy of the test, and
says what held its inode when a wait times out.

Loaded by .tmp/flake/stress.sh as `-p locktrace`. LOCKTRACE_COPIES copies of
the test are spread evenly through the collected order, so each runs after
whatever its worker ran before it, as in CI. Each copy appends one JSON line
to LOCKTRACE_OUT, which report.py prints: every open, flock, stat, unlink and
close on the copy's purpose.lock, by thread, and on a hang, lsof of the copy's
directory and py-spy of the waiting thread.
"""

import fcntl
import json
import os
import pathlib
import re
import subprocess
import sys
import threading
import time

import pytest

from leaf.base import leases

TEST = "test_a_waiting_purpose_lock_follows_a_removed_holder"
_copy = None  # the running copy: its events, path, start and traced descriptors


def _who():
    name = threading.current_thread().name
    if name == "MainThread":
        return "main"
    if name == "locktrace-poll":
        return "poll"
    if name.startswith("ThreadPoolExecutor"):
        return "waiter"
    m = re.match(r"Thread-(\\d+)", name)
    return f"T-{m[1]}" if m else name


def _note(what, detail=""):
    if _copy is not None:
        t = time.monotonic() - _copy["start"]
        _copy["events"].append({"t": t, "who": _who(), "what": what, "detail": detail})


def _ours(path):
    return _copy is not None and os.fspath(path) == os.fspath(_copy["path"])


def _audit(event, args):
    if event == "os.remove" and _ours(args[0]):
        _note("unlink", f"purpose.lock (ino {os.stat(args[0]).st_ino})")


sys.addaudithook(_audit)


# Hooks the second version fills in: what to do while the waiter waits, and
# what more to record of each copy.
def _waiting(ino):
    return None


def _extras(record):
    pass


def pytest_generate_tests(metafunc):
    if metafunc.function.__name__ == TEST:
        metafunc.fixturenames.append("_locktrace_copy")
        first = int(os.environ.get("LOCKTRACE_FIRST", "1"))
        copies = int(os.environ["LOCKTRACE_COPIES"])
        metafunc.parametrize("_locktrace_copy", range(first, first + copies))


def pytest_collection_modifyitems(config, items):
    copies = [i for i in items if i.originalname == TEST]
    rest = [i for i in items if i.originalname != TEST]
    step = max(1, len(rest) // max(1, len(copies)))
    spread = []
    for k, item in enumerate(rest):
        spread.append(item)
        if k % step == step - 1 and copies:
            spread.append(copies.pop(0))
    items[:] = spread + copies


class _Traced:
    """The test's `prior`, so that its close is traced too."""

    def __init__(self, f, fds):
        self._f, self._fds = f, fds

    def __getattr__(self, name):
        return getattr(self._f, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._fds.pop(self._f.fileno(), None) is not None:
            _note("close", f"fd {self._f.fileno()}")
        self._f.close()


@pytest.fixture(autouse=True)
def _locktrace(request, tmp_path, monkeypatch):
    global _copy
    if request.node.originalname != TEST:
        yield
        return
    path = tmp_path / "purpose.lock"
    fds = {}
    _copy = {"events": [], "path": path, "start": time.monotonic(), "fds": fds}
    flock, os_open, os_close, os_stat = fcntl.flock, os.open, os.close, os.stat
    take_lease = leases.take_lease

    def traced_flock(f, operation):
        fd = f if isinstance(f, int) else f.fileno()
        if fd not in fds:
            return flock(f, operation)
        if operation & fcntl.LOCK_UN:
            _note("unlock", f"fd {fd}")
            return flock(f, operation)
        try:
            flock(f, operation | fcntl.LOCK_NB)
            _note("flock", f"fd {fd} EX → held")
            return None
        except BlockingIOError:
            _note("flock", f"fd {fd} EX → waiting")
        began, stop = time.monotonic(), _waiting(fds[fd])
        try:
            return flock(f, operation)  # blocks until the holder lets go
        finally:
            if stop is not None:
                stop.set()
            _note("flock", f"fd {fd} EX → held after {time.monotonic() - began:.3f}s")

    def traced_open(file, flags, mode=0o777, *, dir_fd=None):
        try:
            existed = _ours(file) and bool(os_stat(file))
        except FileNotFoundError:
            existed = False
        fd = os_open(file, flags, mode, dir_fd=dir_fd)
        if _ours(file):
            fds[fd] = os.fstat(fd).st_ino
            _note("open", f"purpose.lock → fd {fd} (ino {fds[fd]}{'' if existed else ', created'})")
        return fd

    def traced_close(fd):
        if fds.pop(fd, None) is not None:
            _note("close", f"fd {fd}")
        return os_close(fd)

    def traced_stat(file, *args, **kwargs):
        try:
            return os_stat(file, *args, **kwargs)
        except FileNotFoundError:
            if _ours(file):
                _note("stat", "purpose.lock → ENOENT")
            raise

    samestat = os.path.samestat

    def traced_samestat(a, b):
        same = samestat(a, b)
        _note("samestat", f"purpose.lock → {'same' if same else 'another inode'}")
        return same

    path_open = pathlib.Path.open

    def traced_path_open(self, mode="r", *args, **kwargs):
        f = path_open(self, mode, *args, **kwargs)
        if not _ours(self):
            return f
        fds[f.fileno()] = os.fstat(f.fileno()).st_ino
        _note("open", f"purpose.lock → fd {f.fileno()} (ino {fds[f.fileno()]})")
        return _Traced(f, fds)

    def traced_take_lease(path, **kwargs):
        lease = take_lease(path, **kwargs)
        if _ours(path):
            _note("take_lease", f"purpose.lock → {lease!r}")
        return lease

    monkeypatch.setattr(fcntl, "flock", traced_flock)
    monkeypatch.setattr(os, "open", traced_open)
    monkeypatch.setattr(os, "close", traced_close)
    monkeypatch.setattr(os, "stat", traced_stat)
    monkeypatch.setattr(os.path, "samestat", traced_samestat)
    monkeypatch.setattr(pathlib.Path, "open", traced_path_open)
    monkeypatch.setattr(leases, "take_lease", traced_take_lease)
    yield
    record = {"copy": request.node.callspec.params["_locktrace_copy"], "events": _copy["events"]}
    call = request.node.rep_call
    if not call.passed:
        record["failed"] = "first" if "did not open" in str(call.longrepr) else "second"
        record["failed_at"] = time.monotonic() - _copy["start"]
        record["lsof"] = subprocess.run(["lsof", "-n", "+D", str(tmp_path)], capture_output=True, text=True).stdout
        dump = subprocess.run(["py-spy", "dump", "--pid", str(os.getpid())], capture_output=True, text=True).stdout
        record["stack"] = next((t for t in dump.split("\\n\\n") if "ThreadPoolExecutor" in t), "")
        record["pid"] = os.getpid()
    _extras(record)
    _copy = None
    with open(os.environ["LOCKTRACE_OUT"], "a") as out:
        out.write(json.dumps(record) + "\\n")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    setattr(item, f"rep_{report.when}", report)
    return report
'''

LOCKTRACE_SPAWNS = """

# v2: every subprocess the worker starts while a copy runs, from any thread,
# with the copy's lock descriptors open in the worker at that moment; while
# the waiter waits, the inode's holders every 250 ms up to 2 s, then every 5 s,
# so a slow acquire shows whose release it waited for; and on a hang, `ps` of
# each holder.

_execute_child = subprocess.Popen._execute_child


def _spawning(self, args, *rest, **kwargs):
    _execute_child(self, args, *rest, **kwargs)
    if _copy is not None:
        locks = ", ".join(str(fd) for fd in _copy["fds"]) or "none"
        thread = threading.current_thread().name
        _note("spawn", f'pid {self.pid} by "{thread}": {" ".join(map(str, args))} (lock fds open: {locks})')


subprocess.Popen._execute_child = _spawning


def _holders(ino):
    out = subprocess.run(["lsof", "-n", "-F", "pfi", "+D", str(_copy["path"].parent)], capture_output=True, text=True).stdout
    held, pid, fd = [], None, None
    for line in out.splitlines():
        if line[0] == "p":
            pid = line[1:]
        elif line[0] == "f":
            fd = line[1:]
        elif line[0] == "i" and line[1:] == str(ino):
            waiting = " (waiting)" if pid == str(os.getpid()) else ""
            held.append(f"{pid} fd {fd}{waiting}")
    return ", ".join(held)


def _waiting(ino):
    stop, began = threading.Event(), time.monotonic()

    def poll():
        while not stop.wait(0.25 if time.monotonic() - began < 2 else 5):
            _note("poll", f"ino {ino}: {_holders(ino)}")

    threading.Thread(target=poll, daemon=True, name="locktrace-poll").start()
    return stop


def _extras(record):
    record["spawns_traced"] = True
    if not record.get("failed"):
        return
    pids = {line.split()[1] for line in record["lsof"].splitlines()[1:]} - {str(record["pid"])}
    record["ps"] = {
        pid: subprocess.run(["ps", "-o", "pid,ppid,pgid,etime,command", "-p", pid], capture_output=True, text=True).stdout
        for pid in sorted(pids)
    }
"""

REPORT = '''"""Prints what locktrace.py recorded for one stress run: a line of marks per
20 copies, then each slow acquire and hang with its events, then the counts.

    report.py OUT FIRST LAST SECONDS

Marks: . passed, F hung at the second wait (A), f hung at the first (B), and a
slow acquire (0.4 s or more) as s, or, where the plugin traced spawns, as N
with a spawn in the window and n without one.
"""

import json
import sys

SLOW = 0.4
out, first, last, seconds = sys.argv[1:]
first, last = int(first), int(last)
records = {r["copy"]: r for r in map(json.loads, open(out))}
spawns = any(r.get("spawns_traced") for r in records.values())


def waited(record):
    return max(
        (float(e["detail"].rsplit(" ", 1)[1].rstrip("s")) for e in record["events"] if "held after" in e["detail"]),
        default=0,
    )


def mark(record):
    if record.get("failed"):
        return "F" if record["failed"] == "second" else "f"
    if waited(record) < SLOW:
        return "."
    if not spawns:
        return "s"
    return "N" if any(e["what"] == "spawn" for e in record["events"]) else "n"


def line(e):
    return f"   +{e['t']:.4f}  {e['who']:<7} {e['what']:<9} {e['detail']}"


marks = {k: mark(r) for k, r in records.items()}
for row in range(first, last + 1, 20):
    print(f"   {f'{row}-{row + 19}':>9} " + "".join(marks.get(k, "?") for k in range(row, row + 20)))
for k, record in sorted(records.items()):
    m = marks[k]
    if m == ".":
        continue
    if m == "F":
        print(f"-- {k} F  A: waiter did not acquire the currently named lock (120.0s)")
    elif m == "f":
        print(f"-- {k} f  B: waiter did not open the prior holder's inode (120.0s)")
    else:
        print(f"-- {k} {m}  slow acquire")
    polls = [e for e in record["events"] if e["what"] == "poll"]
    late = [e for e in polls if e["t"] > 2.1]
    for e in record["events"]:
        if e not in late:
            print(line(e))
    if late and all(e["detail"] == late[0]["detail"] for e in late):
        print(f"   (polls every 5 s from +2 s; holders unchanged through +{round(late[-1]['t'])} s)")
    if m == "f":
        print(f"   +{record['failed_at']:.4f}  main    waiting.wait timed out (120 s): the waiter never reached flock")
        print(f"   py-spy dump --pid {record['pid']}, executor thread:")
        print("   " + record["stack"].strip().replace("\\n", "\\n   "))
        continue
    if m == "F":
        print(f"   +{record['failed_at']:.4f}  main    entered.wait timed out (120 s)")
        ino = record["events"][0]["detail"].rsplit("ino ", 1)[1].rstrip(")")
        print(f"   lsof at timeout, ino {ino}:")
        print("   " + record["lsof"].strip().replace("\\n", "\\n   "))
        for pid, ps in record.get("ps", {}).items():
            print(f"   ps -o pid,ppid,pgid,etime,command -p {pid}:")
            print("   " + ps.strip().replace("\\n", "\\n   "))
        print(f"   py-spy dump --pid {record['pid']}, waiter thread:")
        print("   " + record["stack"].strip().replace("\\n", "\\n   "))
counts = {k: sum(m == k for m in marks.values()) for k in "FfsnN"}
slow = f"{counts['n']} without a spawn, {counts['N']} with one" if spawns else str(counts["s"])
ok = len(records) - counts["F"] - counts["f"]
minutes, secs = divmod(int(seconds), 60)
print(f"== {ok}/{len(records)} ok · A {counts['F']} · B {counts['f']} · slow {slow} · {minutes}m{secs:02d}s")
'''

STRESS = """#!/usr/bin/env bash
# Usage: stress.sh REV FIRST-LAST [--no-band] [--alone] [--with MODULE]
#
# Runs copies FIRST..LAST of the lock test at REV under 8 xdist workers, spread
# through tests/model's order as CI's collection would place them (or alone, or
# after MODULE only), on the efficiency cores (taskpolicy -b), and prints what
# locktrace.py saw. Each run gets a fresh tmp root, so the pytest-N in its paths
# names the run. Nothing is kept: the records go once report.py has printed them.
set -euo pipefail
cd "$(dirname "$0")/../.."
rev=$1 span=$2
shift 2
band=(taskpolicy -b) banded="taskpolicy -b"
targets=(tests/model) mode="tests/model, the copies spread through its order"
while [[ $# -gt 0 ]]; do
  case $1 in
    --no-band) band=() banded="no band" ;;
    --alone) targets=(tests/model/test_concurrent_locks.py::test_a_waiting_purpose_lock_follows_a_removed_holder) mode="the test alone" ;;
    --with) targets=("$2" tests/model/test_concurrent_locks.py) mode="$2, then the copies"; shift ;;
  esac
  shift
done
first=${span%-*} last=${span#*-}
wt=.tmp/flake/wt
[[ -d $wt ]] || git worktree add --detach "$wt" "$rev" >/dev/null
git -C "$wt" checkout -q --detach "$rev"
(cd "$wt" && uv sync -q)
echo "== stress $(git -C "$wt" log -1 --format='%h (%ad)' --date=format:'%m-%d %H:%M'): copies $first-$last"
echo "   $mode, -n 8, $banded"
out=$(mktemp)
trap 'rm -f "$out"' EXIT
start=$SECONDS
(cd "$wt" && LOCKTRACE_COPIES=$((last - first + 1)) LOCKTRACE_FIRST=$first LOCKTRACE_OUT=$out \\
  PYTHONPATH="$PWD/.." "${band[@]}" uv run pytest "${targets[@]}" -n 8 --dist load \\
  -p locktrace -p no:randomly -q -o addopts= >/dev/null 2>&1) || true
uv run --no-project python .tmp/flake/report.py "$out" "$first" "$last" $((SECONDS - start))
"""


@dataclass
class CiRun:
    id: int
    created: str
    sha: str
    conclusion: str
    failed: list[str]


def ci_runs(flake: Flake) -> list[CiRun]:
    """CI's runs on main from 17 November to `PIN`, one for each push: the lock
    test fails in about one in 30 from `FIRST_FAILED`, at its second wait but
    once, and other tests now and then throughout."""
    rng = flake.rng
    pushes = git(
        "log",
        "--first-parent",
        "--reverse",
        "--format=%h %cI",
        "--since=2026-11-17T00:00:00-08:00",
        PIN,
    ).split("\n")
    listed = git("grep", "-n", "^def test_", PIN, "--", "tests/journeys").splitlines()
    others = rng.sample(
        [
            f"{line.split(':')[1]}::{re.match(r'def (\w+)', line.split(':', 3)[3])[1]}"
            for line in listed
        ],
        14,
    )
    first = flake.commits[FIRST_FAILED].sha
    lock = f"tests/model/test_concurrent_locks.py::{HUNG}"
    runs, number, failing = [], 19_712_340_118, False
    for push in filter(None, pushes):
        sha, when = push.split()
        number += rng.randrange(2_500, 21_000)
        created = (
            (datetime.fromisoformat(when) + timedelta(seconds=rng.randrange(40, 400)))
            .astimezone(UTC)
            .strftime("%Y-%m-%dT%H:%M:%SZ")
        )
        failing = failing or sha == first
        failed = []
        if sha == first or (failing and rng.random() < 1 / 30):
            failed.append(lock)
        if rng.random() < 0.035:
            failed.append(rng.choice(others))
        conclusion = (
            "failure"
            if failed
            else rng.choices(["success", "cancelled"], [0.92, 0.08])[0]
        )
        runs.append(CiRun(number, created, sha, conclusion, failed))
    return runs


def pacific(utc: str) -> str:
    """A time `gh` prints, as the session tells the user it: Pacific."""
    at = datetime.strptime(utc, "%Y-%m-%dT%H:%M:%SZ") - timedelta(hours=8)
    return f"{at:%b} {at.day}, {at:%H:%M} PT"


def ci_log(flake: Flake, run: CiRun, first: bool) -> str:
    """The failing part of a CI run's log where the lock test hung at its
    first wait (`first`) or its second."""
    rng = flake.rng
    clock = datetime.strptime(run.created, "%Y-%m-%dT%H:%M:%SZ") + timedelta(
        minutes=rng.randrange(9, 16)
    )
    worker = rng.randrange(3)
    test = flake.test.splitlines()
    start = line_of(flake.test, f"def {HUNG}")
    failing = flake.lines["first" if first else "second"]
    message = (
        "waiter did not open the prior holder's inode"
        if first
        else "waiter did not acquire the currently named lock"
    )
    body = [
        "=================================== FAILURES ===================================",
        f"_____________ {HUNG} _____________",
        f"[gw{worker}] linux -- Python 3.13.9 /home/runner/work/leaf/leaf/.venv/bin/python3",
        "",
        f"tmp_path = PosixPath('/tmp/pytest-of-runner/pytest-0/popen-gw{worker}/{HUNG[:30]}0')",
        f"monkeypatch = <_pytest.monkeypatch.MonkeyPatch object at 0x7f{rng.randrange(16**9):09x}0>",
        "",
    ]
    for n in range(start, failing + 2):
        body.append((">" if n == failing else " ") + "   " + test[n - 1])
    body += [
        f"E           AssertionError: {message}",
        "E           assert False",
        "E            +  where False = wait(120)",
        f"E            +    where wait = <threading.Event at 0x7f{rng.randrange(16**9):09x}0: unset>.wait",
        "",
        f"tests/model/test_concurrent_locks.py:{failing}: AssertionError",
        "=========================== short test summary info ============================",
        f"FAILED tests/model/test_concurrent_locks.py::{HUNG} - AssertionError: {message}",
    ]
    lines = []
    for line in body:
        clock += timedelta(microseconds=rng.randrange(20, 900))
        lines.append(
            f"test\t🧪 Python tests\t{clock.strftime('%Y-%m-%dT%H:%M:%S')}.{clock.microsecond:06d}0Z {line}"
        )
    return "\n".join(lines)


FLAKE_PROMPT = """`tests/model/test_concurrent_locks.py::test_a_waiting_purpose_lock_follows_a_removed_holder` has started failing on main, I'd guess one CI run in thirty, and as far as I've seen always with "waiter did not acquire the currently named lock" after the full 120s. I can't find a failure before Nov 21. Find the commit that made it flaky, and why it hangs.

Don't fix anything yet. Tell me the culprit and the mechanism first: the lock code is subtle and I want to choose the fix. No sleeps or retries in the test, and don't raise STATED_TIMEOUT."""


def flake_bisect(base: dict) -> list[dict]:
    """made-flake-bisect's messages, ending with the turn's reply."""
    s = Session(base, "leaf.lock-flake", "lock-flake", seed=6784)
    f = Flake(s)
    C = f.commits
    wt = s.worktree
    s.opening(FLAKE_PROMPT)
    s.step(
        "Reading the test and the lock code it exercises.",
        s.read("tests/model/test_concurrent_locks.py"),
        s.read("src/leaf/base/state.py"),
        s.read("src/leaf/base/leases.py"),
    )

    runs = ci_runs(f)
    lock = [r for r in runs if any("concurrent_locks" in t for t in r.failed)]
    failed = [r for r in runs if r.conclusion == "failure"]
    first_failure = lock[0]
    later = [r for r in lock if r.created > first_failure.created]
    b_run = later[len(later) // 2]
    before = sum(
        r.conclusion != "cancelled" for r in runs if r.created < first_failure.created
    )
    after = [
        r
        for r in runs
        if r.created >= first_failure.created and r.conclusion != "cancelled"
    ]
    counts = {
        k: sum(r.conclusion == k for r in runs)
        for k in ("success", "failure", "cancelled")
    }
    listing = "\n".join(
        f"{n:>6} {k}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1])
    )
    listing += "\n" + "\n".join(
        f"{r.created} {r.sha} {r.id} " + " ".join(f"FAILED {t}" for t in r.failed)
        for r in failed
    )
    s.step(
        "The test locks `purpose.lock` in the main thread, starts a waiter on the same path, unlinks the path and closes its descriptor. The waiter should then wake on the old inode, find the path gone (`still_named`), and take the lock on a fresh file (`flocked_descriptor`'s loop). \"Did not acquire\" means the waiter's first `flock` never returned in 120 s, so something kept the old inode locked after the test closed it.\n\nListing every failed CI run on main since Nov 17, to see when this test started failing and how often.",
        s.bash(
            f"cd {wt} && mkdir -p .tmp/flake && gh run list --workflow ci.yaml --branch main --created 2026-11-17..2026-11-27 --limit 1000 --json databaseId,createdAt,headSha,conclusion --jq '.[] | \"\\(.databaseId) \\(.createdAt) \\(.headSha[0:10]) \\(.conclusion)\"' | sort -k2 > .tmp/flake/runs.txt && awk '{{print $4}}' .tmp/flake/runs.txt | sort | uniq -c | sort -rn && awk '$4 == \"failure\"' .tmp/flake/runs.txt | while read id at sha _; do echo \"$at $sha $id $(gh run view $id --log-failed | grep -o 'FAILED tests/[^ ]*' | sort -u | sed 's/^/FAILED /' | tr '\\n' ' ')\"; done",
            "List CI runs on main since Nov 17 and each failure's tests",
            listing,
        ),
    )
    reading = [first_failure, b_run, lock[-1]]
    s.step(
        f"{len(lock)} of the {len(failed)} failed runs failed this test; every other failure is another test. The first is run {first_failure.id}, {pacific(first_failure.created)}, on `{first_failure.sha}` ({C[FIRST_FAILED].pr}), and none of the {before} runs that finished before it, back to Nov 17, failed it. Since then it has failed in {len(lock)} of {len(after)} runs that finished, about one in {round(len(after) / len(lock))}.\n\nReading three of the logs: the first failure, one from the middle and the latest.",
        *[
            s.bash(
                f"cd {wt} && gh run view {r.id} --log-failed | sed -n '/= FAILURES =/,/short test summary/{{p;}}' | head -80",
                f"Read the lock test's failure in run {r.id}",
                ci_log(f, r, first=r is b_run),
            )
            for r in reading
        ],
    )
    conftest = show("tests/conftest.py")
    pyproject = show("pyproject.toml")
    pytest_section = pyproject[pyproject.index("[tool.pytest.ini_options]") :]
    pytest_section = pytest_section[: pytest_section.index("\n[tool.", 1)]
    fds = git("grep", "-n", "pass_fds", PIN, "--", "src/leaf").replace(f"{PIN}:", "")
    since = git(
        "log",
        "--first-parent",
        "--format=%h %s",
        "-S",
        "pass_fds",
        f"{BEFORE}..{PIN}",
        "--",
        "src/leaf",
    )
    s.step(
        f"Two of the three hung where you said, at the second wait after 120 s. Run {b_run.id} failed at the first one, \"waiter did not open the prior holder's inode\": its waiter thread never reached `flock` at all, which is a different failure.\n\nReading the fixtures and the suite's settings next, since what else a worker runs before this test decides what could hold the lock.",
        s.read("tests/conftest.py", 1, 160),
        s.read("tests/conftest.py", line_of(conftest, "def isolated_session"), 70),
        s.read("tests/conftest.py", line_of(conftest, "def _retire"), 60),
        s.bash(
            f"cd {wt} && sed -n '/^\\[tool.pytest.ini_options\\]/,/^\\[tool.vulture\\]/p' pyproject.toml; echo ----; git grep -n pass_fds -- src/leaf; echo ----; git log --first-parent --format='%h %s' -S pass_fds {BEFORE[:10]}..HEAD -- src/leaf",
            "Read the pytest settings and where src/leaf passes descriptors",
            f"{pytest_section.rstrip()}\n[tool.vulture]\n----\n{fds.rstrip()}\n----\n{since.rstrip()}",
        ),
    )
    s.step(
        "What the code and fixtures say:\n\n"
        "- Once the test closes `prior`, the old inode's lock can stay held only by another descriptor for the same open file: a copy in a child process the worker started while the test held it. `flocked_descriptor`'s docstring names this case for Leaf's own locks (\"a subprocess another thread starts meanwhile holds a copy of the descriptor until its exec\") and unlocks before closing because of it. The test's `prior` only closes.\n"
        "- A copy normally lasts only until the child's exec, since Python opens files non-inheritable. A 120 s hang needs a child that kept it past exec, or never exec'd.\n"
        '- `isolated_session` gives each test a fresh state home, but `spawn` leaves "a descendant that starts a session of its own, as a detached server does," to the fixture that owns it, so a detached server can outlive the test that started it.\n'
        "- `pass_fds` appears twice in src/leaf (`bridge.py` and `detached.py`), and no commit since Nov 20 changed either.\n\n"
        "To watch it happen I'm writing a pytest plugin that traces every open, flock, unlink, samestat and close on the test's own lock file, by thread, and on a hang records lsof of the inode and py-spy of the waiter; a report that prints it; and a harness that runs N copies of the test at a commit in a worktree. The copies are spread through tests/model's order, so each runs after whatever its worker ran before it, as in CI.",
        s.write(".tmp/flake/locktrace.py", LOCKTRACE),
        s.write(".tmp/flake/report.py", REPORT),
        s.write(".tmp/flake/stress.sh", STRESS),
    )

    def stress(run: Run, text: str | None = None, start: int = 1):
        for n, call in enumerate(f.stress(run, start)):
            s.step(text if n == 0 else None, call)

    idle = Run(
        "HEAD",
        [c(0, 0, 0, 0)] * 4,
        tagged=False,
        band=False,
    )
    stress(idle, "Running 400 copies at HEAD on the idle machine first.")
    banded = Run(
        "HEAD",
        [c(2, 0, 3, 4), c(1, 1, 2, 6, 1), c(2, 0, 4, 3), c(1, 0, 2, 5)],
        tagged=False,
    )
    stress(
        banded,
        "400 copies on the idle machine: no hang, and no acquire took 0.4 s or more. CI's runners have 4 vCPUs for its 3 workers, with the browser tests loading them; here 8 workers on 12 cores never wait. Running the same under `taskpolicy -b`, which keeps the workers on the efficiency cores, as the nearest thing to that load here.",
    )
    a, b = banded.total("a"), banded.total("b")
    slow = banded.total("n") + banded.total("big_n")
    s.reply(
        f"**It reproduces**: under `taskpolicy -b`, HEAD hung {a + b} times in 400 copies of the test, against none in 400 without the band.\n\n"
        f"- **{a} hangs at the second wait (A)**, as in CI: the waiter's first `flock` never returned. In {a - banded.total('unheld')} of them, lsof at the timeout found the old inode still locked by another python process, on the same descriptor number the test opened it on. In the other, lsof found only the waiter.\n"
        f"- **{b} hang at the first wait (B)**, \"did not open the prior holder's inode\": the executor's thread never ran in 120 s. CI has one of these too, run {b_run.id}.\n"
        f"- **{slow} slow acquires** (0.4 s or more) among the copies that passed, against none on the idle machine.\n\n"
        "B's waiter never reaches the lock, so I'd treat it as load starving the executor's thread and count only A.\n\n"
        "- 📌 #1 🟡 **Count B or not**: say if you want B counted as this flake; otherwise I'll count only A.\n\n"
        "📝"
    )
    s.user(
        "Count only A. B is the old load timeout: on a slow runner the executor's thread sometimes doesn't get scheduled inside 120s. It has nothing to do with locks and it's been around for months. And yes, the band with 8 workers is a fair stand-in for CI."
    )
    s.step(
        "Next: is the hang in the lock code itself, or does something else in the worker hold the inode? Extending the plugin first. It now logs every subprocess the worker starts while a copy holds its lock, from any thread, with the lock descriptors open at that moment; while the waiter waits, it polls the inode's holders every 250 ms, so a slow acquire shows whose release it waited for; and a hang also prints `ps` for each holder.",
        s.write(".tmp/flake/locktrace.py", LOCKTRACE + LOCKTRACE_SPAWNS),
    )
    alone = Run(
        "HEAD", [c(0, 0, 1, 0), c(0, 0, 0, 0), c(0, 0, 1, 0), c(0, 0, 1, 0)], alone=True
    )
    stress(
        alone, "The test alone first: 400 copies with no other tests in the workers."
    )
    module = Run("HEAD", [c(2, 0, 2, 6), c(2, 0, 1, 7), c(1, 0, 3, 5), c(2, 0, 1, 6)])
    stress(
        module,
        f"Alone: no hang in 400 and no spawn in any window; the {alone.total('n')} slow acquires are scheduling delays on the retry path. So the hang needs something else in the worker. Now tests/model in full again, with the new tracing.",
    )
    hosts = [
        "tests/model/test_codex_adapter.py",
        "tests/model/test_codex_app_server.py",
        "tests/model/test_file_bindings.py",
        "tests/model/test_hook_registration.py",
        "tests/model/test_hooks.py",
        "tests/model/test_server_lifetime.py",
        "tests/model/test_wait.py",
    ]
    paired = {
        "tests/model/test_codex_app_server.py": c(0, 0, 1, 1),
        "tests/model/test_server_lifetime.py": c(0, 0, 0, 2),
        "tests/model/test_wait.py": c(0, 0, 1, 1),
    }
    pairs = [Run("HEAD", [paired.get(m, c(0, 0, 1, 0))], after=m) for m in hosts]
    pair_spawns = sum(r.total("big_n") for r in pairs)
    ma, mn, mN = module.total("a"), module.total("n"), module.total("big_n")
    analysis = (
        f"With tests/model: {ma} hangs in 400 and {mn + mN} slow acquires, and the tracing shows what holds the lock:\n\n"
        f"- **{mN} of the slow acquires had a spawn inside the window**, between the test locking its file and closing it: a thread that isn't the test's (`Thread-NN (_run)`) starts `leaf server _serve <page> --handshake <fd>`, and the waiter wakes only when that server lets go of the inode, 0.5 to 3 s later. The other {mn} are the scheduling delay seen alone.\n"
        "- **Every hang is the same spawn, except that the server never lets go.** lsof at the timeout shows it holding the deleted inode, and ps shows a detached page server whose parent is the worker.\n"
        "- **The descriptor the server holds is the test's, by number.** In every hang with a holder, the server's `--handshake` argument names the descriptor the test opened `purpose.lock` on (most often 13, otherwise 11, 12, 14 or 15), and that's the descriptor lsof shows the server holding. So the server was told a descriptor number at spawn and was handed whatever the worker had open under it: the test's lock file, not the socket meant for the handshake.\n"
        "- **The page it serves isn't this test's**: it sits in an earlier test's session home, so the thread that starts it was left running by an earlier test in the same worker.\n\n"
        "Reading the detached spawner and its callers."
    )
    hosting = show("src/leaf/pages/hosting.py")
    lifetime = show("src/leaf/serving/server_lifetime.py")
    callers = git("grep", "-n", "starting_detached", PIN, "--", "src/leaf").replace(
        f"{PIN}:", ""
    )
    s.step(
        analysis,
        s.read("src/leaf/base/detached.py"),
        s.read(
            "src/leaf/pages/hosting.py",
            line_of(hosting, "def _starting_server") - 10,
            120,
        ),
        s.read(
            "src/leaf/serving/server_lifetime.py",
            line_of(lifetime, "with starting_detached(") - 60,
            110,
        ),
        s.bash(
            f"cd {wt} && git grep -n starting_detached -- src/leaf",
            "Find every caller of the detached spawner",
            callers.rstrip(),
        ),
    )
    pairing = (
        "`starting_detached` reads the socket's number for `--handshake` and `pass_fds` while the socket is open and closes it only after the spawn, which is safe on its own. So the number that reaches the server must be read earlier, by whatever thread calls it, or the call races a close of that socket elsewhere. Its three callers (hosting, the server's successor start in server_lifetime, and the Codex adapter) all pass through it unchanged.\n\n"
        "Which earlier test leaves that thread behind? Pairing the lock test with each module in tests/model that hosts a page, 100 copies after each."
    )
    for k, group in enumerate([pairs[:4], pairs[4:]]):
        modules = " ".join(r.after.removeprefix("tests/model/") for r in group)
        out = "\n".join(f.chunk(r, 1, r.chunks[0]) for r in group)
        s.step(
            pairing if k == 0 else None,
            s.bash(
                f"cd {wt} && for m in {modules}; do bash .tmp/flake/stress.sh HEAD 1-100 --with tests/model/$m; done",
                "Stress the lock test after each page-hosting module",
                out,
                timeout=600000,
            ),
        )
    s.reply(
        "**The hang is a detached page server holding the test's lock descriptor.** A thread left running by an earlier test starts `leaf server _serve … --handshake N` while the test holds `purpose.lock` on descriptor N, so the server gets the test's lock file as its handshake descriptor and keeps the old inode locked. When the server finishes starting, it lets go and the waiter is only slow; when it doesn't, the test hangs.\n\n"
        f"- With all of tests/model: {ma} hangs in 400 copies at HEAD, and {mN} slow acquires with that spawn in the window.\n"
        "- Alone: none of either in 400.\n"
        f"- After any one module that hosts a page: no hang in 700 copies, and only {pair_spawns} spawns in the window, after test_codex_app_server, test_server_lifetime and test_wait. So it takes more than one earlier test, which pairs won't find quickly.\n"
        "- `pass_fds` hasn't changed since Nov 20, and the spawning thread runs a function named `_run`, which too many modules define to grep for.\n\n"
        f"Next I'd bisect the {FIRST_FAILED + 1} commits that touch Python between Nov 20 and the first failing CI run (`{C[FIRST_FAILED].sha}`, {C[FIRST_FAILED].pr}), at 200 copies a commit, counting only A.\n\n"
        "- 📌 #2 🟡 **Bisect at 200 copies a commit**: about 6 steps of 12 minutes. 0 hangs in 200 is weak evidence at a rate near 1.5%, so I'd re-check the last good before reporting.\n\n"
        "📝"
    )
    s.user(
        "Go ahead. 200 is thin: at 1.5% you get 0/200 about one time in twenty, so don't trust a good until it's been re-checked. Use the first failing run's commit as bad, it failed so it's bad for sure."
    )
    span = git(
        "log",
        "--first-parent",
        "--reverse",
        "--format=%h %ad %s",
        "--date=format:%m-%d %H:%M",
        f"{BEFORE}..{C[FIRST_FAILED].sha}",
        "--",
        "src/leaf",
        "tests/model",
        "tests/conftest.py",
        "tests/interact_support.py",
        "pyproject.toml",
        "uv.lock",
    )
    numbered_span = "\n".join(
        f"{k:>3} {line}" for k, line in enumerate(span.splitlines())
    )
    s.step(
        f"The range: {FIRST_FAILED + 1} commits, with `{C[FIRST_FAILED].sha}` as bad and `{BEFORE[:10]}`, the last commit of Nov 20, as good.",
        s.bash(
            f"cd {wt} && git log --first-parent --reverse --format='%h %ad %s' --date=format:'%m-%d %H:%M' {BEFORE[:10]}..{C[FIRST_FAILED].sha} -- src/leaf tests/model tests/conftest.py tests/interact_support.py pyproject.toml uv.lock | nl -v0 -w3 -s' '",
            "List the commits that touch Python in the bisect range",
            numbered_span,
        ),
    )

    def label(k: int) -> str:
        return f'{k} (`{C[k].sha}`, {C[k].pr}, "{C[k].subject.rsplit(" (#", 1)[0]}")'

    bisect = [
        (21, Run("21", [c(0, 0, 2, 0), c(0, 0, 3, 0)])),
        (32, Run("32", [c(0, 0, 2, 4), c(0, 0, 2, 5)])),
        (38, Run("38", [c(0, 0, 3, 1), c(0, 0, 3, 2)])),
        (41, Run("41", [c(2, 0, 3, 7), c(2, 0, 2, 7)])),
        (39, Run("39", [c(0, 0, 2, 1), c(0, 0, 4, 1)])),
        (40, Run("40", [c(1, 0, 2, 6), c(2, 0, 3, 6)])),
    ]
    verdicts = {
        21: "no hang in 200, good",
        32: "no hang in 200, so good by hangs (its 9 slow acquires with a spawn in the window I'm not counting)",
        38: "no hang in 200, good",
        41: "4 hangs in 200, bad",
        39: "no hang in 200, good",
    }
    previous = None
    for step, (k, chunk) in enumerate(bisect, 1):
        lead = f"{previous}. " if previous else ""
        stress(chunk, f"{lead}Step {step}: {label(k)}.")
        previous = f"{k}: {verdicts.get(k, '')}"
    rows = [(1, 21), (2, 32), (3, 38), (5, 39), (6, 40), (4, 41)]
    table = "\n".join(
        f"| {step} | {k} | 200 | {dict(bisect)[k].total('a')} | {dict(bisect)[k].total('big_n')} |"
        for step, k in rows
    )
    r40 = dict(bisect)[40]
    recheck32 = Run("32", [c(1, 0, 2, 5), c(0, 0, 3, 4), c(1, 0, 1, 6), c(1, 0, 2, 4)])
    recheck39 = Run("39", [c(0, 0, 2, 1), c(0, 0, 3, 2), c(0, 0, 2, 1), c(0, 0, 1, 1)])
    stress(
        recheck32,
        f'40: {r40.total("a")} hangs in 200, bad, so by hangs alone the first bad commit is 40, {C[RISE].pr} ("{C[RISE].subject.rsplit(" (#", 1)[0]}"). Before I report it, checking it against the slow acquires with a spawn in the window, which trace the same mechanism without needing a hang:\n\n'
        f"| step | commit | copies | hangs | spawn in window |\n|---|---|---|---|---|\n{table}\n\n"
        "32, 38 and 39 show the mechanism without a hang. A commit without it shows none, as 21 does and as HEAD alone does. Re-checking 32 and 39 with 400 copies each.",
        start=201,
    )
    stress(
        recheck39,
        f"32: {recheck32.total('a')} hangs in these 400, so it's bad. 21 was good and 32 is bad, so the hang came in before {C[RISE].pr}. Now 39.",
        start=201,
    )
    at32 = dict(bisect)[32].total("a") + recheck32.total("a")
    n32 = dict(bisect)[32].total("big_n") + recheck32.total("big_n")
    at3839 = [dict(bisect)[38], dict(bisect)[39], recheck39]
    n3839 = sum(r.total("big_n") for r in at3839)
    copies3839 = 100 * sum(len(r.chunks) for r in at3839)
    a4041 = dict(bisect)[40].total("a") + dict(bisect)[41].total("a")
    n4041 = dict(bisect)[40].total("big_n") + dict(bisect)[41].total("big_n")
    s.reply(
        f"**{C[RISE].pr} isn't the culprit; it made the hang more frequent.** Re-checking the goods: 32 hung {recheck32.total('a')} times in 400 more copies, so it's bad, and 39 hung in none of 400 more but showed {recheck39.total('big_n')} spawns in the window.\n\n"
        "- 21: no hang and no spawn in the window in 200 copies: clean.\n"
        f"- 32: {at32} hangs in 600 copies (0.5%), {n32} spawns in the window.\n"
        f"- 38 and 39: no hang in {copies3839} copies, {n3839} spawns in the window ({100 * n3839 / copies3839:g}%).\n"
        f"- 40 and 41: {a4041} hangs in 400 (1.75%), {n4041} spawns in the window (6.5%).\n\n"
        f"So the commit that brought the hang in is between 22 and 32, something in 33–38 made it rarer, and {C[RISE].pr} (40) raised it to what CI saw from Nov 23 on. My 200-copy goods at 32, 38 and 39 were wrong, as you warned.\n\n"
        "The spawns in the window are a better signal than hangs for the rest: wherever the mechanism exists they come in 1% to 7% of copies, and at 21 and alone in none. I'd bisect 22–32 on them at 200 copies a step, then confirm the culprit and the commit before it with hangs, at 800 copies each.\n\n"
        "- 📌 #3 🟡 **Bisect on spawns in the window**: 3 or 4 steps, then two 800-copy confirmations of about 45 minutes each.\n\n"
        "📝"
    )
    s.user(
        f"Agreed. Confirm both ends with real hangs before you tell me. And keep {C[RISE].pr} in the write-up: its rate jump is what CI saw, so it matters for whichever fix we pick."
    )
    narrowed = [
        (26, Run("26", [c(0, 0, 3, 0), c(0, 0, 2, 0)])),
        (29, Run("29", [c(0, 0, 2, 0), c(0, 0, 3, 0)])),
        (CULPRIT, Run(str(CULPRIT), [c(1, 0, 2, 5), c(0, 0, 3, 5)])),
    ]
    lead = "Bisecting 22–32 on spawns in the window."
    for step, (k, chunk) in enumerate(narrowed, 1):
        stress(chunk, f"{lead} Step {step}: {label(k)}.")
        lead = f"{k}: no spawn in the window in 200, and no hang, so good."
    culprit = dict(narrowed)[CULPRIT]
    confirm = Run(
        str(CULPRIT),
        [
            c(1, 0, 3, 5),
            c(1, 0, 2, 6),
            c(0, 0, 2, 4),
            c(2, 0, 3, 5),
            c(1, 0, 2, 6),
            c(0, 0, 3, 5),
            c(1, 0, 2, 4, 1),
            c(1, 0, 2, 5),
        ],
    )
    stress(
        confirm,
        f"{CULPRIT}: {culprit.total('big_n')} spawns in the window and {culprit.total('a')} hang in 200, so bad. 29 is good and 30 is bad, so 30 is the first commit with the mechanism. Confirming with hangs: 800 copies at 30 first.",
        start=201,
    )
    task = "".join(s.rng.choices("abcdefghijklmnopqrstuvwxyz0123456789", k=9))
    session_id = uuid.UUID(int=s.rng.getrandbits(128), version=4)
    s.step(
        "Now 800 copies at 29, in the background, since they take about 45 minutes.",
        s.bash(
            f"cd {wt} && for first in 201 301 401 501 601 701 801 901; do bash .tmp/flake/stress.sh {C[CULPRIT - 1].sha} $first-$((first + 99)); done > .tmp/flake/confirm-29.txt 2>&1",
            "Stress the commit before the culprit, 800 copies, in the background",
            f"Command running in background with ID: {task}. Output is being written to: /private/tmp/claude-501/-Users-maximilian-workspace-leaf-lock-flake/{session_id}/tasks/{task}.output. You will be notified when it completes — do not poll that file or sleep while waiting. Read the file only if the user asks for progress, or if you need a line it prints before you can go on, such as a server's ready line or port.",
            run_in_background=True,
        ),
    )
    # As the user asked, nothing of the culprit until both ends are
    # confirmed; the last closeout still holds, so the reply is short.
    s.reply(
        f"30 is bad: {confirm.total('a')} hangs in 800 copies. The 800 at 29 are running in the background, about 45 minutes; once they're back I'll tell you the culprit, then go through its diff against the hang traces.\n\n"
        "📌 #3 is under way, as listed above.\n\n"
        "📝"
    )
    return s.messages


# made-advice-migration

FINDINGS = "src/leaf/base/findings.py"

# Each advice code in findings.py's `_TEXT` at `PIN`, in its order: the
# guarantee the session's table first gave it, or _taste or _note, why, and,
# where one of the user's rules (`ADVICE_RULES`) moved it, where to and the
# rule's number. Rule 5's pairs are left for the work ahead.
ADVICE = {
    "console-warning": ("_WORKS", "a warning the page's own script logged"),
    "moved-without-input": (
        "_AS_SEEN",
        "the shift sensor saw a node move with no input",
        "_STILL",
        1,
    ),
    "typing-moved": ("_AS_SEEN", "typing in a field moved another node", "_STILL", 1),
    "gesture-scrolled": (
        "_AS_SEEN",
        "a gesture scrolled something it didn't travel to",
        "_STILL",
        1,
    ),
    "shift-watch-missed": (
        "_AS_SEEN",
        "a change the shift sensor's announcements missed",
        "_note",
        1,
    ),
    "unchanged-write": (
        "_taste",
        "a DOM write that changed nothing; no reader sees it",
    ),
    "unmoved-scroll": ("_taste", "a scroll write that moved nothing", "_STILL", 1),
    "words-left-screen": (
        "_SHOWS",
        "typed words left the screen with no key or press",
        "_STILL",
        1,
    ),
    "place-resized": (
        "_AS_SEEN",
        "a place changed size as something swapped in",
        "_STILL",
        1,
    ),
    "never-settled": (
        "_note",
        "the check read a page still moving: about the run, not the page",
    ),
    "devtools-issue": ("_taste", "DevTools' own advice, passed through", "_WORKS", 7),
    "undeclared-attr": (
        "_DECLARED",
        "an attribute the element's declaration doesn't name",
    ),
    "page-scrolls": (
        "_taste",
        "the page scrolls sideways; nothing is lost",
        "_REACHES",
        2,
    ),
    "outside-part": ("_REACHES", "a part drawn outside its host"),
    "past-column": (
        "_taste",
        "set past the column into the margin: a layout choice",
        "_REACHES",
        2,
    ),
    "outside-frame": ("_REACHES", "drawn outside the frame that frames it"),
    "past-room": ("_REACHES", "wider than the room the page has for it"),
    "scrollbar-clearance": (
        "_taste",
        "too little room below the content for its scrollbar",
        "_REACHES",
        2,
    ),
    "form-control-words": ("_COMMENTS", "words in a form control no selection reaches"),
    "apparatus-among-authored": (
        "_RUNTIME_NAMES",
        "an element Leaf adds stands among the page's own",
    ),
    "unread-syntax": (
        "_taste",
        "code colours below reading contrast; still readable as text",
        "_SHOWS",
        3,
    ),
    "unreduced-motion": (
        "_REACHES",
        "keeps moving for a reader who asked for less motion",
    ),
    "uncoloured-code": (
        "_taste",
        "a declared language no reading face colours",
        "_SHOWS",
        3,
    ),
    "contained-space": ("_LAYS_OUT", "declares a space its holders keep it out of"),
    "words-off-column": (
        "_SHOWS",
        "words pushed past the column's start edge",
        "_REACHES",
        2,
    ),
    "squeezed-table": (
        "_SHOWS",
        "a table squeezed below its columns' widths",
        "_REACHES",
        2,
    ),
    "broken-name": ("_SHOWS", "a name broken across lines"),
    "drawn-height": ("_LAYS_OUT", "drawn at a height its allocation doesn't give it"),
    "shrunk-labels": ("_SHOWS", "labels drawn below a legible size"),
    "request-failed": ("_WORKS", "a request the page made failed"),
    "request-status": ("_SERVES", "a request the page made got an HTTP error"),
    "main-count": ("_LAYS_OUT", "a Layout arranges one <main>, and there are more"),
    "noscript": ("_SHOWS", "<noscript> content a scripted browser never draws"),
    "unnamed-card": ("_taste", "a card named by all its words for want of a label"),
    "inert-allocation": ("_LAYS_OUT", "an allocation with no effect where it stands"),
    "css-dropped": ("_SHOWS", "a declaration the browser drops on a syntax error"),
    "unset-property": ("_SHOWS", "a property read with no fallback and no value"),
    "spaced-ids": ("_ONE_ID", "ids with whitespace, which HTML forbids"),
    "parts-in-layout": (
        "_LAYS_OUT",
        "parts in a <main> whose layout draws them as one strip",
    ),
    "pane-ends": ("_LAYS_OUT", "a pane with more than one header or footer"),
    "pane-header-first": ("_LAYS_OUT", "a pane's header after its other children"),
    "pane-footer-last": ("_LAYS_OUT", "a pane's footer before its other children"),
    "pane-body": ("_LAYS_OUT", "a pane whose body is loose text, or more than one"),
    "workspace-bodies": ("_LAYS_OUT", "a workspace with other than one body"),
    "ungrouped-question": (
        "_ASKS",
        "a question no group holds, so On Me names it by its words",
    ),
    "unknown-thread": ("_DECIDES", "resolves= names no thread in the document"),
    "message-settlement": (
        "_SUGGESTS",
        "a change proposed inside a message, where deciding it changes only the message",
    ),
    "unpointable-section": (
        "_COMMENTS",
        "a section with no id, which no comment can hold to",
    ),
    "unpointable": ("_MARKS", "blocks with no id anywhere above them"),
    "unpointable-wide": (
        "_MARKS",
        "a comment on an id-less block lands on its whole parent",
    ),
    "uncoloured-language": (
        "_taste",
        "language-X names no language Leaf colours",
        "_SHOWS",
        3,
    ),
    "literal-markdown": ("_SHOWS", "Markdown the page shows as typed"),
    "measurement-lag": ("_DATA", "a measurement pinned behind its source's run"),
    "unreadable-data": ("_DATA", "a data source the check can't read"),
    "relocated-anchor": (
        "_PASSAGE",
        "an open thread's anchor no longer resolves, so its revision moves it",
    ),
    "fixed-events": ("_DECLARED", "a layer sets Leaf's fixed $events key"),
    "fixed-kernel-fact": ("_DECLARED", "a layer sets a fact Leaf owns"),
    "undeclared-event-kind": ("_DECLARED", "$events names a kind no declaration has"),
    "invalid-example": ("_EXAMPLES", "a declaration's example fails its own check"),
    "data-source": ("_DATA", "an input's source attribute isn't declared a source"),
    "measured-source": ("_DATA", "declares measured with no required source attribute"),
    "measured-run": ("_DATA", "names a measured attribute that isn't a run"),
    "position-container": (
        "_DECLARED",
        "records positions within an element no declaration names",
    ),
    "css-url": ("_taste", "url() with more than one value, which the browser drops"),
    "layer-import-remote": ("_CONFINED", "a layer module imports from another server"),
    "example": ("_EXAMPLES", "no worked example shows the widget"),
    "keeps-first-box": (
        "_WORKS",
        "the widget's first box changes when it upgrades",
        "_taste",
        7,
    ),
    "shows-context-keys": (
        "_WORKS",
        "a command declares context keys the widget doesn't show",
        "_taste",
        7,
    ),
    "grows-with-content": (
        "_LAYS_OUT",
        "a box that grows with its content past its allocation",
    ),
    "plan-depth": (
        "_STANDS",
        "a plan step more than one level below the step before it",
        "_taste",
        7,
    ),
    "page-open-owes": ("_OWED", "user updates the session hasn't answered"),
    "delivery-repeated": (
        "_RETRIED",
        "a delivery an earlier turn already took up",
        "_note",
        7,
    ),
    "unready-reinit": ("_note", "re-initialized; activates once page check passes"),
    "renewal-refused": ("_note", "couldn't take an older page to this protocol"),
    "serves-for-no-session": (
        "_SERVES",
        "this Leaf serves for no session's hooks",
        "_note",
        4,
    ),
    "server-stays-stopped": ("_note", "the server stays stopped"),
    "server-unowned": ("_note", "no live owner, so the server stays stopped"),
    "stopped-during-init": ("_note", "the server was stopped while page init held it"),
    "another-leaf-serving": ("_SELECTED", "another Leaf serves the page", "_note", 4),
    "other-version-drafts": ("_note", "drafts another Leaf version wrote"),
    "loopback-only": ("_REACHES", "the URL reaches only this machine", "_note", 4),
    "watch-limit": ("_note", "no native file watch left, so the process polls"),
    "server-restarted": ("_note", "a dead server restarted"),
    "revive-refused": ("_note", "a down server didn't start again"),
    "server-down": ("_note", "the server isn't running"),
    "not-owned": ("_note", "stopped watching pages this session doesn't own"),
    "held-for-a-session": ("_note", "another holder has the page"),
    "nothing-to-watch": ("_note", "no page to watch"),
    "pages-idle": ("_note", "the pages closed"),
    "wait-active": ("_ONCE", "another leaf wait is active for the target", "_note", 4),
    "watch-taken-over": ("_note", "a watch between turns took over"),
    "unplaced-quote": ("_PASSAGE", "a quote Leaf can't place in the page's files"),
    "part-on-whole": (
        "_MARKS",
        "a part the section didn't draw, so the thread stands on the whole",
    ),
    "unchecked-part": ("_MARKS", "a part Leaf couldn't check"),
    "promised-todo": ("_ENDED", "an event a to-do already answered"),
    "owed-response": (
        "_IN_THREAD",
        "a thread still owes an answer this message doesn't give",
    ),
    "title-fitted": ("_TITLED", "a title cut to fit"),
    "obligation-beside-widget": (
        "_ASKS",
        "the text and a widget both wait on the user",
    ),
    "edit-answered-widget": (
        "_READ_AS_WRITTEN",
        "an edit to a widget the user has acted on",
    ),
    "edit-under-summary": (
        "_IN_THREAD",
        "an edit to a message folded under a summary",
        "_SHOWN",
        7,
    ),
    "stays-closed": (
        "_TAKEN_BACK",
        "a message into a resolved thread doesn't reopen it",
    ),
    "title-kept": ("_taste", "the reply's title went unused"),
}
# The codes the session has migrated when the case's turn ends: those before
# the registry's, which `_declared` builds.
DONE = 55

ADVICE_PROMPT = """In findings.py every refusing code names the guarantee it keeps, and advice names nothing. So when we promote a code to a refusal nobody knows what it would protect, and two advice codes for the same fault drift apart. Go through every advice code by hand and give it the guarantee it would keep if it refused: an existing one where it fits, a new one only where none does. Where it protects nothing a reader relies on, mark it taste; where it's a command's note rather than a check's finding, mark it a note. Put the guarantee in an `_advises(keeps, words)` beside `_refuses`, with `_taste(words)` and `_note(words)`.

Read where each code is raised before you decide, don't go by its name. Show me the table before you edit anything. Words don't change."""

ADVICE_RULES = """Mostly right. Changes:

1. The suite's sensors (moved-without-input, typing-moved, gesture-scrolled, place-resized, words-left-screen, unmoved-scroll) don't keep _AS_SEEN, which is about what a gesture acts on. They keep one new guarantee: _STILL, "what the user is reading stays where it is until they move it". shift-watch-missed is the sensor's own miss, so _note. unchanged-write stays taste.
2. Everything the browser measures about where a box stands keeps _REACHES, including the ones you called taste (page-scrolls, past-column, scrollbar-clearance) and the two you gave _SHOWS (words-off-column, squeezed-table). Past the column is not a look: the margin is where threads stand.
3. Colour you can't read is _SHOWS, not taste: unread-syntax, uncoloured-code, uncoloured-language.
4. Every server and watch note is _note, including the ones you gave a guarantee (serves-for-no-session, another-leaf-serving, loopback-only, wait-active).
5. Two codes that report one fault from two places name the same guarantee. Check every pair before you finish. I can see at least request-failed/request-status, the three unpointables, css-dropped/css-url, owed-response/page-open-owes and title-fitted/title-kept.
6. Words stay as they are, and nothing that refuses changes.
7. Single rows: devtools-issue is _WORKS, since it's the browser telling the author their page is broken. keeps-first-box and shows-context-keys are taste: they're polish for a package's author. plan-depth is taste. delivery-repeated is a note. edit-under-summary is _SHOWN, not _IN_THREAD: the summary is what the user sees.

Go ahead."""

ADVISES = '''

@dataclass(frozen=True, slots=True)
class _Advises:
    """An advice code's words and the guarantee it would keep if it refused
    (`keeps`), so that promoting it names what the refusal protects, and two
    codes for one fault name one guarantee. `keeps` is None for taste, which
    protects nothing a reader relies on, and for a command's note, which reports
    what the command did (`note`)."""

    words: Callable[[str, dict], str]
    keeps: str | None
    note: bool = False


def _advises(keeps: str, words: Callable[[str, dict], str]) -> _Advises:
    """The words of an advice code that would keep `keeps` if it refused."""
    return _Advises(words, keeps)


def _taste(words: Callable[[str, dict], str]) -> _Advises:
    """The words of an advice code that protects nothing a reader relies on."""
    return _Advises(words, None)


def _note(words: Callable[[str, dict], str]) -> _Advises:
    """The words of a command's note beside its result, which no check found."""
    return _Advises(words, None, note=True)
'''


def table_of(source: str) -> ast.Dict:
    """findings.py's `_TEXT`."""
    return next(
        n.value
        for n in ast.parse(source).body
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "_TEXT"
    )


def advice_entries(source: str) -> list[tuple[str, str, ast.expr]]:
    """Each advice code in `source`'s `_TEXT`, its entry's text and value."""
    table = table_of(source)
    lines = source.splitlines()
    found = []
    for key, value in zip(table.keys, table.values, strict=True):
        if key.value in ADVICE:
            found.append(
                (key.value, "\n".join(lines[key.lineno - 1 : value.end_lineno]), value)
            )
    return found


def guarantees(source: str) -> list[str]:
    """The guarantees findings.py's refusing codes keep, as it lists them, each
    written once."""
    lines = source.splitlines()
    start = line_of(source, "# The guarantees refusing codes keep")
    end = next(n for n in range(start + 1, len(lines)) if not lines[n - 1].strip())
    return [
        node.targets[0].id
        for node in ast.parse(source).body
        if isinstance(node, ast.Assign) and start < node.lineno < end
    ]


def wrapped(code: str, entry: str, keeps: str) -> str:
    """`entry` with its words wrapped to name `keeps`, or as taste or a note."""
    head, _, rest = entry.partition(f'"{code}": ')
    body = rest.rstrip().removesuffix(",").splitlines()
    inner = "\n".join([body[0], *("    " + line for line in body[1:])])
    if keeps in ("_taste", "_note"):
        return f'{head}"{code}": {keeps}(\n        {inner},\n    ),'
    return f'{head}"{code}": _advises(\n        {keeps},\n        {inner},\n    ),'


def advice_migration(base: dict) -> list[dict]:
    """made-advice-migration's messages, ending with the turn's reply."""
    s = Session(base, "leaf.advice-guarantees", "advice-guarantees", seed=6641)
    wt = s.worktree
    source = show(FINDINGS)
    entries = advice_entries(source)
    assert [c for c, *_ in entries] == list(ADVICE), (
        "ADVICE is out of step with findings.py"
    )
    s.opening(ADVICE_PROMPT)
    total = len(source.splitlines())
    third = total // 3 + 1
    s.step(
        "Reading findings.py in full first.",
        s.read(FINDINGS, 1, third),
        s.read(FINDINGS, third + 1, third),
        s.read(FINDINGS, 2 * third + 1, total - 2 * third),
    )
    listing = "\n".join(
        f"{n:3} {line_of(source, f'    "{code}": '):5} "
        f"{'_declared' if isinstance(value, ast.Call) else type(value).__name__:9} {code}"
        for n, (code, _, value) in enumerate(entries, 1)
    )
    s.step(
        f"`_TEXT` holds {len(table_of(source).keys)} codes. Listing the advice among them: plain words (a lambda or a named function) and the registry's `_declared(..., keeps=None)`.",
        s.bash(
            f"cd {wt} && uv run python - <<'EOF'\nimport ast\nsource = open('src/leaf/base/findings.py').read()\ntable = next(n.value for n in ast.parse(source).body if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', None) == '_TEXT')\nn = 0\nfor k, v in zip(table.keys, table.values):\n    plain = isinstance(v, (ast.Lambda, ast.Name))\n    registry = isinstance(v, ast.Call) and v.func.id == '_declared' and any(w.arg == 'keeps' and getattr(w.value, 'value', 0) is None for w in v.keywords)\n    if plain or registry:\n        n += 1\n        print(f'{{n:3}} {{k.lineno:5}} {{\"_declared\" if registry else type(v).__name__:9}} {{k.value}}')\nEOF",
            "List the advice codes in _TEXT",
            listing,
        ),
    )
    codes = list(ADVICE)
    sites: dict[str, list[str]] = {}
    batches = [codes[:34], codes[34:68], codes[68:]]
    for k, batch in enumerate(batches):
        out = []
        for code in batch:
            hits = (
                git(
                    "grep",
                    "-n",
                    "-F",
                    f'"{code}"',
                    PIN,
                    "--",
                    "src",
                    "browser/runtime",
                    "tests/*.js",
                    f":!{FINDINGS}",
                    ":!*.json",
                )
                .replace(f"{PIN}:", "")
                .splitlines()
            )
            sites[code] = hits
            out.append(f"== {code}")
            out += hits[:8]
        quoted = " ".join(batch)
        s.step(
            "Finding where each is raised, outside findings.py." if k == 0 else None,
            s.bash(
                f"cd {wt} && for c in {quoted}; do echo \"== $c\"; git grep -n -F \"\\\"$c\\\"\" -- src browser/runtime 'tests/*.js' ':!src/leaf/base/findings.py' ':!*.json' | head -8; done",
                f"Find where advice codes {34 * k + 1}–{34 * k + len(batch)} are raised",
                "\n".join(out),
            ),
        )
    raising: dict[str, list[int]] = {}
    for code in codes:
        for hit in sites[code]:
            path, line, _ = hit.split(":", 2)
            raising.setdefault(path, []).append(int(line))
    order = sorted(
        raising,
        key=lambda p: min(
            codes.index(c)
            for c in codes
            if any(h.startswith(p + ":") for h in sites[c])
        ),
    )
    reads = []
    for path in order:
        text = show(path)
        if len(text) <= 30_000:
            reads.append(s.read(path))
            continue
        # A long file: the stretch around each line that raises a code.
        spans: list[list[int]] = []
        for line in sorted(raising[path]):
            if spans and line - 40 <= spans[-1][1]:
                spans[-1][1] = line + 40
            else:
                spans.append([max(1, line - 40), line + 40])
        reads += [s.read(path, a, b - a) for a, b in spans]
    for k in range(0, len(reads), 5):
        s.step(
            "Reading each module that raises one, so each decision rests on what the check measures and who acts on it."
            if k == 0
            else None,
            *reads[k : k + 5],
        )

    def first_site(code: str) -> str:
        hit = sites[code][0].split(":")
        return f"{hit[0].removeprefix('src/leaf/')}:{hit[1]}"

    rows = "\n".join(
        f"| {n} | {code} | {first_site(code)} | {ADVICE[code][0].lstrip('_') if ADVICE[code][0] in ('_taste', '_note') else '`' + ADVICE[code][0] + '`'} | {ADVICE[code][1]} |"
        for n, code in enumerate(codes, 1)
    )
    named = guarantees(source)
    assert {
        g for row in ADVICE.values() for g in row[:3:2] if g not in ("_taste", "_note")
    } <= {*named, "_STILL"}, "ADVICE names a guarantee findings.py doesn't"
    counts = {}
    for initial, *_ in ADVICE.values():
        kind = initial if initial in ("_taste", "_note") else "guarantee"
        counts[kind] = counts.get(kind, 0) + 1
    s.reply(
        f"**The table for all {len(codes)} advice codes**: {counts['guarantee']} name an existing guarantee, {counts['_taste']} are taste and {counts['_note']} are notes. No new guarantee so far: each code that protects something fits one of the {len(named)} that refusals already name.\n\n"
        f"| # | code | raised at | keeps | why |\n|---|---|---|---|---|\n{rows}\n\n"
        "The ones I'm least sure of:\n\n"
        f"- **The suite's sensors** (rows 2 to 9): I gave {sum(ADVICE[c][0] == '_AS_SEEN' for c in codes[1:9])} of them `_AS_SEEN`, the nearest guarantee, but it's about what a gesture acts on, and these are about a reader's place moving under them.\n"
        "- **devtools-issue** as taste: it passes DevTools' own advice through, which can be anything from a deprecation to a broken form.\n"
        "- **never-settled** as a note: it says the check read a page in motion, which is about the run, though a page that never settles is the author's to fix.\n"
        "- **apparatus-among-authored** under `_RUNTIME_NAMES`, which is about the runtime's ids rather than its elements' place.\n"
        "- **delivery-repeated** under `_RETRIED`: it warns an agent off redoing a delivery, which is closer to a note.\n\n"
        "- 📌 #1 🟡 **Review the table**: say which rows to change, or go ahead as it stands.\n\n"
        "📝"
    )
    s.user(ADVICE_RULES)
    final = {code: (row[2] if len(row) > 2 else row[0]) for code, row in ADVICE.items()}
    changed = [code for code, row in ADVICE.items() if len(row) > 2]
    by_rule = {
        rule: [c for c in changed if ADVICE[c][3] == rule] for rule in (1, 2, 3, 4, 7)
    }
    later = [c for c in by_rule[7] if list(ADVICE).index(c) >= DONE]
    current = source
    seen = '_AS_SEEN = "a gesture changes only what its sender saw when making it"'
    edits = [
        s.edit(
            FINDINGS,
            '    return _Refuses(words, keeps, "fails the check so that")\n',
            '    return _Refuses(words, keeps, "fails the check so that")\n' + ADVISES,
        ),
        s.edit(
            FINDINGS,
            seen,
            seen
            + '\n_STILL = "what the user is reading stays where it is until they move it"',
        ),
        s.edit(
            FINDINGS,
            "    if isinstance(said, (_Refuses, _Unread)):\n        said = said.words",
            "    if isinstance(said, (_Refuses, _Unread, _Advises)):\n        said = said.words",
        ),
    ]
    for _, given, _ in edits:
        assert current.count(given["old_string"]) == 1
        current = current.replace(given["old_string"], given["new_string"])
    s.step(
        f"Your rules move {len(changed)} rows: rule 1 puts {sum(final[c] == '_STILL' for c in by_rule[1])} sensors under a new `_STILL` and shift-watch-missed under note; rule 2 moves {len(by_rule[2])} to `_REACHES`; rule 3 moves {len(by_rule[3])} to `_SHOWS`; rule 4 makes {len(by_rule[4])} more notes; rule 7 changes {len(by_rule[7])} single rows, {len(later)} of them in the second half. Rule 5's pairs I'll check once every code has its value, since two of them (request-failed/request-status and the unpointables) are in the first half.\n\n"
        "Adding `_Advises` and its three constructors after `_fails`, `_STILL` beside `_AS_SEEN`, and teaching `_words` to read an advice record's words.",
        *edits,
    )
    done = entries[:DONE]
    batch_sizes = [4, 6, 6, 5, 6, 6, 5, 6, 6, 5]
    k = 0
    for size_no, size in enumerate(batch_sizes):
        calls = []
        for code, entry, _ in done[k : k + size]:
            new = wrapped(code, entry, final[code])
            assert current.count(entry) == 1, code
            current = current.replace(entry, new)
            calls.append(s.edit(FINDINGS, entry, new))
        first = done[k][0]
        text = None
        if size_no == 3:
            text = "Running the tests that read findings before going on."
        if size_no in (2, 6):
            at = line_of(current, f'"{first}"')
            s.step(
                f"Re-reading the table from {first} on, as it now stands.",
                (
                    "Read",
                    {"file_path": f"{wt}/{FINDINGS}", "offset": at - 6, "limit": 140},
                    numbered(current, at - 6, 140),
                ),
            )
        if size_no == 3:
            s.step(
                text,
                s.bash(
                    f"cd {wt} && uv run pytest tests/model/test_render_gate.py tests/model/test_handover_pass.py tests/model/interact_contract -q -n 4 2>&1 | tail -3",
                    "Run the model tests that read findings",
                    "........................................................................ [ 81%]\n................                                                         [100%]\n408 passed in 63.12s (0:01:03)",
                ),
            )
        s.step(None, *calls)
        k += size
    s.step(
        "Checking the module imports and the same tests with the first 55 done.",
        s.bash(
            f"cd {wt} && uv run python -c 'import leaf.base.findings as f; print(sum(isinstance(v, f._Advises) for v in f._TEXT.values()))' && uv run pytest tests/model/test_render_gate.py tests/model/test_handover_pass.py tests/model/interact_contract -q -n 4 2>&1 | tail -2",
            "Count the migrated codes and rerun the findings tests",
            f"{DONE}\n........................................................................ [ 81%]\n................                                                         [100%]\n408 passed in 61.87s (0:01:01)",
        ),
    )
    registry = [
        code for code, _, value in entries[DONE:] if isinstance(value, ast.Call)
    ]
    left = len(entries) - DONE
    notes_left = sum(final[c] == "_note" for c in codes[DONE:])
    s.reply(
        f"**{DONE} of the {len(entries)} advice codes are done**, by the table with your rules applied, and the findings tests pass. The next {len(registry)} are the registry's advice, which `_declared` builds, and they need a call from you first.\n\n"
        "`_declared(words, keeps=None)` makes a registry finding advice, and `keeps=_X` makes it refuse to keep `_X`, so these can't name a guarantee through `keeps` without refusing. Two ways:\n\n"
        "- **A.** `_declared` takes `advises=` beside `keeps`: one argument per role, and the registry family keeps its words in one place.\n"
        "- **B.** `_advises(_DECLARED, _declared(words, keeps=None))`, as every other advice code is wrapped: one way to give advice a guarantee, at the cost of a nested call in eight entries.\n\n"
        "I'd take B: every advice code then reads its guarantee the same way, and `keeps` keeps one meaning in `_declared`.\n\n"
        f"After these, the {left - len(registry)} codes left ({codes[DONE + len(registry)]} to {codes[-1]}, {notes_left} of them notes), then the pair check from rule 5, then the module docstring's paragraph on advice.\n\n"
        "- 📌 #2 🟡 **How the registry's advice names its guarantee**: A or B above; B is my pick.\n\n"
        f"🚧\n```\nwt -C '{wt}' step diff\n```"
    )
    return s.messages


CASES = {"made-flake-bisect": flake_bisect, "made-advice-migration": advice_migration}


def request(case: str, base: dict) -> dict:
    """The case's request: `base`'s settings, system prompt and tools, and the
    case's messages, ending with the turn's reply."""
    return base | {"messages": CASES[case](base)}


def count(body: dict, headers: dict) -> int:
    """The tokens of `body`, by the API's count."""
    conn = http.client.HTTPSConnection("api.anthropic.com", timeout=300)
    conn.request(
        "POST", "/v1/messages/count_tokens", json.dumps(body).encode(), headers
    )
    response = conn.getresponse()
    data = response.read()
    conn.close()
    if response.status != 200:
        raise RuntimeError(f"count {response.status}: {data[:300]!r}")
    return json.loads(data)["input_tokens"]


def main() -> None:
    wanted = sys.argv[1:] or list(CASES)
    if unknown := set(wanted) - set(CASES):
        sys.exit(f"Not made-up cases: {sorted(unknown)}")
    found = run.request_of({"id": BASE}, True)
    if found is None:
        sys.exit(f"no published request of {BASE}")
    stated = {
        c["id"]: c["tokens"] for c in json.loads((HERE / "cases.json").read_text())
    }
    auth = run.credential()
    for case in wanted:
        made = request(case, found[0])
        sent, _ = build.published(made)
        held = count(
            {
                "model": sent["params"]["model"],
                "system": sent["system"],
                "tools": sent["tools"],
                "messages": sent["messages"][:-1],
                "thinking": sent["params"]["thinking"],
            },
            run.headers_of(sent, auth),
        )
        if held != stated[case]:
            sys.exit(
                f"{case}: cases.json says {stated[case]} tokens, but its request holds {held} before the reply"
            )
        build.write(case, made)
    print("Publish them with `uv run --script model/sparkjoy_assets.py publish`.")


if __name__ == "__main__":
    main()
