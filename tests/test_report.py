"""Runs model/report.py on synthetic transcripts: `uvx pytest tests`. It needs uv."""

import json
import os
import re
import subprocess
from itertools import count
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
DAY = "2026-11-02T"
ids = count()
PROXY = [
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "no_proxy",
]


def isolated(tmp_path, **extra):
    """An environment for uv that keeps out the user's settings but keeps any proxy, which a
    sandbox may need to reach the script's dependencies."""
    env = {name: os.environ[name] for name in PROXY if name in os.environ}
    return {**env, "PATH": os.environ["PATH"], "TMPDIR": str(tmp_path), **extra}


def request(
    time,
    read,
    write,
    model="claude-opus-5-5",
    text="Done.",
    output=500,
    stop="end_turn",
):
    """A main-thread request with `read + write` tokens of context, which ends its turn unless
    `stop` says otherwise."""
    usage = {
        "input_tokens": 2,
        "cache_read_input_tokens": read,
        "cache_creation_input_tokens": write,
        "cache_creation": {"ephemeral_1h_input_tokens": write},
        "output_tokens": output,
    }
    return {
        "type": "assistant",
        "timestamp": DAY + time,
        "isSidechain": False,
        "entrypoint": "cli",
        "version": "2.1.330",
        "message": {
            "model": model,
            "id": f"msg_{next(ids)}",
            "usage": usage,
            "stop_reason": stop,
            "content": [{"type": "text", "text": text}],
        },
    }


def prompt(time, text):
    return {
        "type": "user",
        "timestamp": DAY + time,
        "isSidechain": False,
        "message": {"role": "user", "content": text},
    }


def compact_summary(time):
    """The summary Claude Code logs after a compaction: 4,000 characters from "Summary:", between
    its preamble and its note on where the transcript is, which the summary quotes once."""
    note = "\nIf you need specific details from before compaction, read the full transcript"
    return {
        "type": "user",
        "timestamp": DAY + time,
        "isSidechain": False,
        "isCompactSummary": True,
        "message": {
            "role": "user",
            "content": "This session is being continued from a previous conversation.\n\n"
            "Summary:\n"
            + "x" * (3_991 - len(note))
            + note
            + note
            + " at: session.jsonl",
        },
    }


def line(time, text):
    """A dim line in the transcript, as a mod's `$.ui.log` writes it."""
    return {
        "type": "system",
        "subtype": "informational",
        "timestamp": DAY + time,
        "isSidechain": False,
        "content": text,
    }


def boundary(time, trigger="manual", before=None):
    """A compaction's boundary, with the context it compacted, `before`, where given."""
    metadata = {"trigger": trigger, "durationMs": 60_000}
    return {
        "type": "system",
        "subtype": "compact_boundary",
        "timestamp": DAY + time,
        "isSidechain": False,
        "compactMetadata": metadata | ({"preTokens": before} if before else {}),
    }


def transcript(tmp_path, entries, session="session"):
    """Writes `entries` as Claude Code writes the transcript of the session with the id `session`,
    under the projects directory in `tmp_path`, and returns that directory."""
    path = tmp_path / "projects" / "project" / f"{session}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(e, separators=(",", ":")) + "\n" for e in entries)
    )
    return tmp_path / "projects"


def log(tmp_path, records, session="session"):
    """Writes `records` as sparkjoy logs them for the session with the id `session`, in the data
    folder in `tmp_path` that the report reads."""
    path = tmp_path / "plugin-data" / "log" / session / f"{DAY[:-1]}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


def logged(time, **facts):
    """A record in sparkjoy's log, at `time` on DAY."""
    return {"t": f"{DAY}{time}.000Z", "session": "session", **facts}


def report(tmp_path, entries, *args, others=(), data=None):
    """The report's summary and page on the session of `entries` and the sessions of `others`,
    with sparkjoy's data folder in `tmp_path` unless `data` gives the environment naming it."""
    projects = transcript(tmp_path, entries)
    for n, other in enumerate(others):
        transcript(tmp_path, other, f"other-{n}")
    run = subprocess.run(
        [
            "uv",
            "run",
            "--script",
            "--locked",
            ROOT / "model/report.py",
            "--projects",
            projects,
            "--since",
            "2026-11-01T00:00Z",
            "--until",
            "2026-11-03T00:00Z",
            "--no-open",
            *args,
        ],
        capture_output=True,
        text=True,
        env=isolated(
            tmp_path,
            **(
                {"SPARKJOY_DATA": str(tmp_path / "plugin-data")}
                if data is None
                else data
            ),
        ),
        check=True,
    )
    *summary, page = run.stdout.splitlines()
    return summary, Path(page).read_text()


def session_with_compactions():
    """A session with a verdict of each kind but two, compactions by sparkjoy, by its old name and by
    the user, and three returns after an hour or more idle."""
    return [
        {"type": "ai-title", "aiTitle": "Fix the parser", "sessionId": "s"},
        prompt("10:00:00Z", "fix the parser"),
        request("10:00:10Z", 290_000, 10_000),
        line("10:00:20Z", "sparkjoy: Kept at 300k tokens: the fix is half done"),
        line("10:00:30Z", "sparkjoy: hooks.json changed — reloaded"),
        prompt("10:01:00Z", "now test it"),
        request("10:01:10Z", 300_000, 150_000),
        line(
            "10:01:20Z", "compact-when-done: Compacting at 450k tokens: the fix landed"
        ),
        boundary("10:02:00Z"),
        compact_summary("10:02:00Z"),
        prompt("10:05:00Z", "next, the lexer"),
        request("10:05:10Z", 30_000, 210_000),
        line("10:05:20Z", "sparkjoy: No verdict at 240k tokens: empty-reply"),
        prompt("12:30:00Z", "back again"),  # after two and a half hours, at 240k
        request("12:30:10Z", 30_000, 230_000),
        line(
            "13:25:20Z",
            "sparkjoy: Compacting at 260k tokens, idle 55 minutes, after missing the prompt cache "
            "(read 30k of 262k; /sparkjoy report lists the misses): the lexer is done",
        ),
        boundary("13:26:00Z"),
        compact_summary("13:26:00Z"),
        prompt("15:00:00Z", "one more thing"),  # after sparkjoy's compaction
        request("15:00:10Z", 30_000, 195_000),
        line("15:00:20Z", "sparkjoy: Failed: Error: the fork failed"),
        line(
            "15:00:40Z",
            "sparkjoy: Compacting at 226k tokens, after missing the prompt cache the turn had just "
            "written to (read 30k of 227k): all done",
        ),  # a compaction that never ran
        line(
            "15:00:40Z",
            "sparkjoy: That looks like a bug: /sparkjoy bug drafts a report of it.",
        ),
        # A verdict to compact in the mode `classify`, just before the user's own compaction.
        line("15:29:50Z", "sparkjoy: Would compact at 226k tokens: the lexer is done"),
        prompt("15:30:00Z", "<command-name>/compact</command-name>"),
        boundary("15:31:00Z"),
        compact_summary("15:31:00Z"),
        prompt("17:00:00Z", "and again"),  # after the user's compaction, not sparkjoy's
        request("17:00:10Z", 30_000, 90_000),
    ]


def costs(page):
    """What the page's table of cost and work gives as the cost with sparkjoy, at Claude Code's
    400K default and at the full window."""
    row = re.search(r"<tr><td>Cost</td>(.*?)</tr>", page)[1]
    return tuple(re.findall(r'<td class="num">(\$[\d,.]+)<span', row))


def ran(summary):
    """What the summary's first line gives as the cost with sparkjoy."""
    return re.search(r"cost (\$[\d,.]+):", summary[0])[1]


def test_counts_questions_compactions_and_misses(tmp_path):
    summary, page = report(tmp_path, session_with_compactions())
    assert summary == [
        "With sparkjoy, this session cost $11: 90% more than keeping the full 1M window and 50% "
        "more than Claude Code's 400K default.",
        "Work per dollar (modeled): −50% against the full window, −33% against the 400K default.",
        "7 questions: 4 compact, 1 keep, 2 other; 2 compactions by sparkjoy.",
    ]
    assert costs(page) == ("$11", "$7.51", "$5.95")
    # Each question, under its session, with what prompted it; the line that isn't a verdict isn't.
    assert '<span class="mark would-compact"' in page
    assert "Fix the parser" in page
    assert "hooks.json" not in page
    assert "the lexer is done" in page
    # Each compaction by who made it, sparkjoy's by what prompted the question that asked for it.
    for who, n in (
        ("sparkjoy, at a turn end", 1),
        ("sparkjoy, in an idle session", 1),
        ("/compact", 1),
    ):
        assert f'<tr><td>{who}</td><td class="num">{n}</td>' in page
    # The questions by what prompted them: a failure doesn't say.
    assert '<tr><td>At turn ends</td><td class="num">5</td>' in page
    assert '<tr><td>In idle sessions</td><td class="num">1</td>' in page
    assert '<tr><td>Failed before saying</td><td class="num">1</td>' in page
    # Both misses are known from their lines alone, so they list but give no rate.
    assert '<td class="num">30k of 227k</td>' in page
    assert '<td class="num">30k of 262k</td>' in page
    assert "Questions that missed the prompt cache" in page
    assert "whose cache use sparkjoy logged" not in page
    # The lockup, its dots in the accent, and the icon as the favicon.
    assert '<svg class="logo"' in page and page.count('class="accent"') == 3
    assert '<link rel="icon"' in page


def test_counts_the_sessions_that_lost_their_cache_beside_each_miss(tmp_path):
    """The same session beside two others that sent requests while it sat idle before its question
    missed the cache: one wrote its whole context to the cache again within the cache's hour, as
    after a sign-in to another account, and one read its context from the cache."""
    _, page = report(
        tmp_path,
        session_with_compactions(),
        others=[
            [
                prompt("12:40:00Z", "start"),
                request("12:40:10Z", 0, 120_000),
                prompt("13:00:00Z", "go on"),
                request("13:00:10Z", 30_000, 100_000),
            ],
            [
                prompt("12:45:00Z", "start"),
                request("12:45:10Z", 0, 120_000),
                prompt("13:05:00Z", "go on"),
                request("13:05:10Z", 120_000, 1_000),
            ],
        ],
    )
    # The idle miss saw both other sessions, and one lose its cache; the miss at a turn end, none.
    assert (
        '<td>idle 55 min</td><td class="num">30k of 262k</td><td class="num">2</td>'
        '<td class="num">1</td>' in page
    )
    assert (
        '<td>turn end</td><td class="num">30k of 227k</td><td class="num">0</td>'
        '<td class="num">0</td>' in page
    )


def test_a_miss_at_a_turn_end_counts_its_own_session_losing_its_cache(tmp_path):
    """A question asked at a turn end that missed the cache, while the next turn's first request
    wrote the whole context to the cache again too, as both do after Claude Code signs in to
    another account. sparkjoy's log records the question's use of the cache, so it counts toward
    the miss rate."""
    log(
        tmp_path,
        [
            logged(
                "10:00:40",
                event="verdict",
                kind="Kept",
                reason="the fix is half done",
                tokens=300_000,
                usage={
                    "input_tokens": 2,
                    "cache_read_input_tokens": 30_000,
                    "cache_creation_input_tokens": 270_000,
                    "output_tokens": 90,
                },
                missed=True,
            )
        ],
    )
    summary, page = report(
        tmp_path,
        [
            prompt("10:00:00Z", "fix the parser"),
            request("10:00:10Z", 290_000, 10_000),
            prompt("10:00:25Z", "go on"),
            request("10:00:30Z", 30_000, 280_000),
        ],
    )
    assert summary[-1] == (
        "1 question: 0 compact, 1 keep, 0 other; 0 compactions by sparkjoy; 1 of 1 missed the "
        "prompt cache, 0 while other sessions lost their cache too."
    )
    assert (
        '<td>turn end</td><td class="num">30k of 300k</td><td class="num">1</td>'
        '<td class="num">1</td>' in page
    )


def test_a_compaction_after_the_last_request_ends_its_session_and_costs_its_summary(
    tmp_path,
):
    """The same session, closed right after one more compaction of sparkjoy's. The replay with
    sparkjoy's compactions prices that compaction's request, which raises what they cost by more
    than the question before it."""
    summary, page = report(
        tmp_path,
        [
            *session_with_compactions(),
            line(
                "17:00:20Z", "sparkjoy: Compacting at 120k tokens: the lexer has landed"
            ),
            boundary("17:01:00Z"),
            compact_summary("17:01:00Z"),
        ],
    )
    assert "92% more than keeping the full 1M window" in summary[0]
    # The turn end's compactions: one the next request found in the cache's lifetime, and one with
    # no request after it; the idle one's next request came after the cache would have lapsed.
    share = lambda n, of: f"{n} <span class=small>{n / of:.0%}</span>"
    assert (
        f'<tr><td>At turn ends</td><td class="num">2</td><td class="num"></td>'
        f'<td class="num">{share(1, 2)}</td><td class="num">{share(1, 2)}</td></tr>'
        in page
    )
    assert (
        f'<tr><td>In idle sessions</td><td class="num">1</td><td class="num">{share(1, 1)}</td>'
        in page
    )


def test_names_who_made_each_compaction_by_its_mark_wherever_the_log_puts_it(tmp_path):
    """Four compactions, each followed by a return after an hour or more idle. Claude Code can log
    the end of the turn before a compaction, sparkjoy's line or a typed `/compact` among it, after
    the compaction's boundary, so each mark counts by its time. sparkjoy's line marks its
    compaction, as does the line it writes on finishing one that Claude Code's restart cut short;
    a typed `/compact` row marks the user's; and a compaction nothing marks is another tool's, not
    the user's."""

    def turn(at, then):
        """A turn ending at 230k at `at`, and a return to it at `then`."""
        return [prompt(f"{at}:00Z", "go on"), request(f"{at}:10Z", 30_000, 200_000)], [
            prompt(f"{then}:00Z", "back again"),
            request(f"{then}:10Z", 30_000, 200_000),
        ]

    first, back1 = turn("10:00", "11:30")
    _, back2 = turn("11:30", "13:00")
    _, back3 = turn("13:00", "14:30")
    _, back4 = turn("14:30", "16:00")
    _, page = report(
        tmp_path,
        [
            *first,
            boundary("10:02:00Z"),
            line("10:00:59Z", "sparkjoy: Compacting at 230k tokens: the fix landed"),
            compact_summary("10:02:00Z"),
            *back1,
            boundary("11:32:00Z"),
            line(
                "11:30:59Z",
                "sparkjoy: Finishing the compaction at 230k tokens: Claude Code restarted before "
                "it landed",
            ),
            compact_summary("11:32:00Z"),
            *back2,
            boundary("13:02:00Z"),
            prompt("13:01:00Z", "<command-name>/compact</command-name>"),
            compact_summary("13:02:00Z"),
            *back3,
            boundary("14:32:00Z"),
            compact_summary("14:32:00Z"),
            *back4,
        ],
    )
    for who, n in (
        ("sparkjoy, at a turn end", 2),
        ("/compact", 1),
        ("Another tool", 1),
    ):
        assert f'<tr><td>{who}</td><td class="num">{n}</td>' in page
    # Each return found a compacted context, so none wrote the whole context again.
    assert "never asked about" not in page


def test_lists_the_returns_to_a_large_context_sparkjoy_never_asked_about(tmp_path):
    """A turn end at 300k that sparkjoy kept, and the user back two and a half hours later with no
    idle question between, as when the machine slept: the return wrote the whole context to the
    cache again."""
    _, page = report(
        tmp_path,
        [
            prompt("10:00:00Z", "fix the parser"),
            request("10:00:10Z", 290_000, 10_000),
            line("10:00:20Z", "sparkjoy: Kept at 300k tokens: the fix is half done"),
            prompt("12:30:00Z", "back again"),
            request("12:30:10Z", 30_000, 300_000),
        ],
    )
    assert re.search(
        r"with no idle question between</span><span class=\"count\">1</span>"
        r"<span class=\"cost\">\$2\.40</span>",
        page,
    )


def test_where_sparkjoy_compacted_doesnt_change_the_session_without_it(tmp_path):
    """A turn end at 300k that sparkjoy compacted before the user came back two hours later, once
    at the turn end and once after the session sat idle for 55 minutes. Without sparkjoy's
    compaction both are the same session, which Claude Code compacts on its own while it sits
    idle. The summary Claude Code logs as a compaction ends starts no turn, so it doesn't end the
    idle wait a minute after the turn end."""

    def without(where, compacted, idle=""):
        tmp = tmp_path / where
        tmp.mkdir()
        _, page = report(
            tmp,
            [
                prompt("10:00:00Z", "fix the parser"),
                request("10:00:10Z", 290_000, 10_000),
                line(
                    f"{compacted}:20Z",
                    f"sparkjoy: Compacting at 300k tokens{idle}: the fix landed",
                ),
                boundary(f"{compacted}:59Z"),
                compact_summary(f"{compacted}:59Z"),
                prompt("12:00:00Z", "next, the lexer"),
                request("12:00:10Z", 30_000, 20_000),
            ],
        )
        return costs(page)[1:]

    assert without("turn-end", "10:00") == without("idle", "10:55", ", idle 55 minutes")


def test_compares_with_claude_codes_400k_default_beside_the_full_window(tmp_path):
    """Without sparkjoy's compaction at 300k, the session would have passed 367k mid-turn, where
    Claude Code's 400K default compacts after any request, so its replay there costs something
    other than near the full window, and makes a compaction in the middle of a turn."""
    _, page = report(
        tmp_path,
        [
            prompt("10:00:00Z", "fix the parser"),
            request("10:00:10Z", 290_000, 10_000),
            line("10:00:20Z", "sparkjoy: Compacting at 300k tokens: the fix landed"),
            boundary("10:00:59Z"),
            compact_summary("10:00:59Z"),
            prompt("10:02:00Z", "next, the lexer"),
            *(
                request(f"10:{m:02d}:10Z", 30_000 + 10_000 * i, 10_000, stop="tool_use")
                for i, m in enumerate(range(3, 13))
            ),
            request("10:13:10Z", 140_000, 10_000),
        ],
    )
    _, default, full = costs(page)
    assert full != default
    assert re.search(
        r"<tr><td>In the middle of a turn</td><td class=\"num\">0<span[^>]*></span></td>"
        r"<td class=\"num\">1<span",
        page,
    )


def test_keeps_claude_codes_own_compactions_where_they_ran(tmp_path):
    """Claude Code compacted at 370k mid-turn after sparkjoy had compacted, as its 400K default does
    where sparkjoy can't hold it off. The replay as the session ran keeps that compaction where it
    ran, as it keeps one no one marked, rather than letting the context grow near the full window."""

    def cost(trigger, before=None):
        tmp = tmp_path / trigger
        tmp.mkdir()
        summary, _ = report(
            tmp,
            [
                prompt("10:00:00Z", "fix the parser"),
                request("10:00:10Z", 290_000, 10_000),
                line(
                    "10:00:20Z", "sparkjoy: Compacting at 300k tokens: the fix landed"
                ),
                boundary("10:00:59Z"),
                compact_summary("10:00:59Z"),
                prompt("10:02:00Z", "next, the lexer"),
                request("10:02:10Z", 30_000, 200_000),
                request("10:03:10Z", 230_000, 140_000, text=""),
                boundary("10:04:00Z", trigger, before),
                compact_summary("10:04:00Z"),
                request("10:04:10Z", 30_000, 40_000),
            ],
        )
        return ran(summary)

    assert cost("auto", 370_000) == cost("manual")


def compacted_then(*entries):
    """A session sparkjoy compacted at 300k, then `entries`."""
    return [
        prompt("10:00:00Z", "fix the parser"),
        request("10:00:10Z", 290_000, 10_000),
        line("10:00:20Z", "sparkjoy: Compacting at 300k tokens: the fix landed"),
        boundary("10:00:59Z"),
        compact_summary("10:00:59Z"),
        *entries,
    ]


def test_adds_no_compaction_the_log_lacks_to_the_session_as_it_ran(tmp_path):
    """After its compaction, sparkjoy held Claude Code's off until 967k, so the session ran on past
    965k, the end of the context window, where it compacts without sparkjoy, and ended at 976k. The
    replay as it ran keeps the 966k context to the end, and prices each request at the context the
    log gives it."""
    summary, _ = report(
        tmp_path,
        compacted_then(
            prompt("10:02:00Z", "next, the lexer"),
            request("10:02:10Z", 30_000, 200_000, text=""),
            request("10:03:10Z", 230_000, 400_000, text=""),
            request("10:04:10Z", 630_000, 336_000, text=""),
            request("10:05:10Z", 966_000, 10_000),
        ),
    )
    assert ran(summary) == "$9.85"


def test_models_no_idle_compaction_in_the_session_as_it_ran(tmp_path):
    """An open session sat idle for 70 minutes at 450k on a one-hour cache, and Claude Code logged
    no compaction, as where sparkjoy's idle question holds Claude Code's off. The replay as it ran
    follows the log whether or not the session was open; only the replays without sparkjoy model
    Claude Code compacting an open session's idle context."""

    def replayed(kind):
        tmp = tmp_path / kind
        tmp.mkdir()
        summary, page = report(
            tmp,
            [
                {**e, "sessionKind": kind}
                for e in compacted_then(
                    prompt("10:02:00Z", "next, the lexer"),
                    request("10:02:10Z", 30_000, 420_000),
                    prompt("11:12:00Z", "and the tests"),
                    request("11:12:10Z", 450_000, 10_000),
                )
            ],
        )
        return ran(summary), costs(page)[2]

    (open_ran, open_without), (bg_ran, bg_without) = (
        replayed("interactive"),
        replayed("bg"),
    )
    assert open_ran == bg_ran
    assert open_without != bg_without


def test_puts_what_each_sessions_subagents_cost_beside_it(tmp_path):
    """sparkjoy leaves subagents to Claude Code, so what they cost is the same in every column of
    the page, and it stands beside each session for scale. A subagent logs its requests in the
    session's folder, each block repeating the request's usage."""
    usage = {
        "input_tokens": 0,
        "cache_read_input_tokens": 1_000_000,
        "cache_creation_input_tokens": 1_000_000,
        "cache_creation": {"ephemeral_1h_input_tokens": 1_000_000},
        "output_tokens": 100_000,
    }
    block = {
        "type": "assistant",
        "timestamp": DAY + "10:00:30Z",
        "isSidechain": True,
        "message": {"model": "claude-opus-5-5", "id": "msg_sub", "usage": usage},
    }
    agent = (
        tmp_path / "projects" / "project" / "session" / "subagents" / "agent-a.jsonl"
    )
    agent.parent.mkdir(parents=True)
    agent.write_text(json.dumps(block) + "\n" + json.dumps(block) + "\n")
    _, page = report(tmp_path, session_with_compactions())
    # A read at $0.20, a one-hour cache write at $8 and output at $20 a million tokens.
    assert "These sessions' subagents cost $10 more" in page
    assert '<span class="num">$10</span></summary>' in page


def test_a_first_run_leads_with_what_the_fitted_starts_would_have_saved(tmp_path):
    """Before sparkjoy has run: the same session, with the user's compactions and none of
    sparkjoy's lines."""
    lines = ("sparkjoy: ", "compact-when-done: ")
    summary, page = report(
        tmp_path,
        [
            e
            for e in session_with_compactions()
            if not str(e.get("content", "")).startswith(lines)
        ],
    )
    assert summary == [
        "Compacting at every turn end from 651k and in every idle session from 250k would have left "
        "this session's cost at $7.60, the cost of compacting only at the end of the full window, "
        "replayed at Opus 5.5 list prices.",
    ]
    assert "<b>$7.60</b>" in page
    # The return at 12:30 to 240k wrote the whole context again, with no idle question before it.
    assert "with no idle question between" in page


def test_sessions_on_a_200k_window_say_sparkjoy_cannot_act(tmp_path):
    """An account on a 200k window: one session compacted at 165k, the end of that window, and
    another the user compacted before it got that far, which shows no window of its own."""
    transcript(
        tmp_path,
        [
            prompt("09:00:00Z", "plan it"),
            request("09:00:10Z", 70_000, 10_000),
            prompt("09:05:00Z", "<command-name>/compact</command-name>"),
            boundary("09:06:00Z"),
            compact_summary("09:06:00Z"),
            prompt("09:10:00Z", "carry on"),
            request("09:10:10Z", 20_000, 10_000),
        ],
        session="other",
    )
    summary, page = report(
        tmp_path,
        [
            prompt("10:00:00Z", "start"),
            request("10:00:10Z", 150_000, 15_000),
            boundary("10:01:00Z", trigger="auto", before=165_000),
            compact_summary("10:01:00Z"),
            prompt("10:05:00Z", "go on"),
            request("10:05:10Z", 20_000, 30_000),
        ],
    )
    assert summary == [
        "sparkjoy can't act in these 2 sessions. 1 of them compacted before 200k, at the end of a "
        "200k context window or of a smaller auto-compact window, and none of them passed 200k. "
        "sparkjoy acts only in sessions with a 1M window, from 175k."
    ]
    assert 'id="figures"' not in page


def test_a_session_below_where_sparkjoy_asks_had_nothing_to_ask(tmp_path):
    summary, _ = report(
        tmp_path,
        [
            prompt("10:00:00Z", "hello"),
            request("10:00:10Z", 0, 20_000),
            prompt("10:01:00Z", "and again"),
            request("10:01:10Z", 20_000, 1_000),
        ],
    )
    assert summary == [
        "No session reached where sparkjoy asks by default: 318k at a turn end, or 175k before the "
        "session sat idle."
    ]


def test_saves_the_figures_the_question_uses(tmp_path):
    # In sparkjoy's data folder, where the plugin reads them, which the report makes.
    figures = tmp_path / "plugin-data" / "figures.json"
    summary, page = report(tmp_path, session_with_compactions(), "--figures")
    # K is the median first request after the three compactions, 240k, 225k and 120k, as no turn is long
    # enough to measure what they read again; P what those requests read from the cache; SUMMARY the
    # 4,000-character summary at 0.54 output tokens a character. Every request ends its turn. Of the
    # five requests after the first, the one at 12:30 came more than an hour after the one before,
    # past the cache's lifetime, so READ is a read blended with a write to the hour-long cache, 40
    # reads on Opus 5.5, at one request in five. The request at 15:00 also came after an hour, but as
    # the first after a compaction, whose cache write the compaction's cost already counts.
    # IDLE_FLOOR is the replay's cheapest on fit.py's grid from K up, counting the questions each
    # asks, with turn ends asked from 651k, where these figures raise the question's threshold above
    # 0; with K at 225k, 250k is the grid's one start from K.
    # G is the 150k the context grew from 300k to 450k, the one request the fit counts growth at.
    # Every request outputs 500 tokens and reads 2 uncached, and an uncached input token costs 20
    # reads on Opus 5.5, where a read costs $0.20 a million.
    assert json.loads(figures.read_text()) == {
        "IDLE_FLOOR": 250_000,
        "K": 225_002,
        "P": 30_000,
        "SUMMARY": 2_160,
        "G": 150_000,
        "OUT": 500,
        "IN": 2,
        "READ": 1 + 39 / 5,
        "INPUT": 20,
        "WRITE": 40,
        "OUTPUT": 100,
        "PRICE": 0.2e-6,
    }
    assert summary[-1] == (
        "Saved figures fitted to these sessions: sparkjoy now asks from 651k at turn ends "
        "(default 318k) and 250k in idle sessions (default 175k)."
    )
    # Each figure beside sparkjoy's default.
    assert (
        '<tr><td>At turn ends, from</td><td class="num">318k</td><td class="num">651k</td>'
        in page
    )
    assert (
        '<tr><td>Context after a compaction <span class="small">K</span></td>'
        '<td class="num">139k</td><td class="num">225k</td>' in page
    )
    assert "Saved: from the next turn end, sparkjoy asks from these starts" in page


def test_keeps_to_sparkjoys_data_folder_whatever_plugins_shell_it_runs_in(tmp_path):
    # A session's shell can hold another plugin's $CLAUDE_PLUGIN_DATA; without $SPARKJOY_DATA, the
    # figures go to the folder Claude Code gives sparkjoy.
    config, other = tmp_path / "config", tmp_path / "other-plugin"
    report(
        tmp_path,
        session_with_compactions(),
        "--figures",
        data={"CLAUDE_CONFIG_DIR": str(config), "CLAUDE_PLUGIN_DATA": str(other)},
    )
    assert (config / "plugins/data/sparkjoy-sparkjoy/figures.json").exists()
    assert not other.exists()


def test_saves_no_figures_without_compactions(tmp_path):
    figures = tmp_path / "figures.json"
    summary, page = report(
        tmp_path,
        [prompt("10:00:00Z", "hello"), request("10:00:10Z", 0, 20_000)],
        "--figures",
        figures,
    )
    assert not figures.exists()
    # A session of one request is no session the report reads.
    assert summary[0] == (
        "No sessions to report. No interactive Claude Code session of more than one request in "
        f"{tmp_path / 'projects'} ran in this window."
    )
    assert (
        summary[-1]
        == "sparkjoy keeps the figures it has: the window holds no compactions to fit them to"
    )
    assert "Saved: from the next turn end" not in page


def test_a_figures_file_it_cannot_save_leaves_the_page(tmp_path):
    (tmp_path / "data").write_text("")  # a file where the figures' folder would go
    summary, page = report(
        tmp_path,
        session_with_compactions(),
        "--figures",
        tmp_path / "data" / "figures.json",
    )
    assert summary[-1].startswith(
        "sparkjoy keeps the figures it has: saving them failed: "
    )
    assert "Not saved, so sparkjoy keeps the figures it has: saving them failed" in page
    assert "Fix the parser" in page


def test_reads_verdicts_and_compactions_from_sparkjoys_log_where_a_session_has_one(
    tmp_path,
):
    """A session whose log records two verdicts to compact and the compactions. The first also has
    its line in the transcript, and counts once; the second has none, so only the log says the
    compaction after it was sparkjoy's. A question that missed the prompt cache reports the
    tokens it read exactly, as its record's usage gives them."""
    usage = {
        "input_tokens": 2,
        "cache_read_input_tokens": 30_000,
        "cache_creation_input_tokens": 200_011,
        "output_tokens": 90,
    }
    log(
        tmp_path,
        [
            logged(
                "10:00:59",
                event="verdict",
                kind="Compacting",
                reason="the fix landed",
                tokens=230_000,
                usage=usage,
                missed=True,
            ),
            logged("10:01:00", event="compaction", phase="start", tokens=230_000),
            logged("10:02:01", event="compaction", phase="end"),
            logged(
                "11:30:59",
                event="verdict",
                kind="Compacting",
                reason="the docs landed",
                tokens=230_000,
                usage={**usage, "cache_read_input_tokens": 230_000},
                missed=False,
            ),
            logged("11:31:00", event="compaction", phase="start", tokens=230_000),
            logged("11:32:01", event="compaction", phase="end"),
        ],
    )
    summary, page = report(
        tmp_path,
        [
            prompt("10:00:00Z", "go on"),
            request("10:00:10Z", 30_000, 200_000),
            line(
                "10:00:59Z",
                "sparkjoy: Compacting at 230k tokens, after missing the prompt cache the turn had "
                "just written to (read 30k of 230k): the fix landed",
            ),
            boundary("10:02:00Z"),
            compact_summary("10:02:00Z"),
            prompt("11:30:00Z", "back again"),
            request("11:30:10Z", 30_000, 200_000),
            boundary("11:32:00Z"),
            compact_summary("11:32:00Z"),
            prompt("13:00:00Z", "and again"),
            request("13:00:10Z", 30_000, 200_000),
        ],
    )
    assert summary[-1] == (
        "2 questions: 2 compact, 0 keep, 0 other; 2 compactions by sparkjoy; 1 of 2 missed the "
        "prompt cache, 0 while other sessions lost their cache too."
    )
    assert '<td class="num">30k of 230k</td>' in page
    assert '<tr><td>sparkjoy, at a turn end</td><td class="num">2</td>' in page
    # Neither question asked for the share, so there is nothing to recount at another bias.
    assert 'id="compact-bias"' not in page


# The figures sparkjoy's question uses by default, `AUTHOR` in hooks/decision.ts, with which the
# threshold at 400k is 13 at a bias of -2, 19 at -1, 25 at 0, 32 at 1 and 39 at 2.
AUTHOR = {
    "IDLE_FLOOR": 175_000,
    "INPUT": 20,
    "WRITE": 40,
    "OUTPUT": 100,
    "SUMMARY": 6428,
    "K": 138_730,
    "P": 33_453,
    "READ": 1.1073,
    "G": 1627,
    "OUT": 713,
    "IN": 2,
}


def test_recounts_the_turn_end_verdicts_at_each_bias(tmp_path):
    """Three questions at 400k under a bias of 1, which stated a threshold of 32: Claude compacted
    at shares of 20 and 30 and kept at 10, where it judged a mistake likely. Below a bias of 0 the
    threshold falls under 20, so neither compacts; at 0 it falls between them; from 1 both do. The
    mistake keeps the third at every bias. The recount leaves out a verdict the conversation moved
    on from, an answer that gave a share but no judgment of a mistake, which the hook still acts
    on, and a verdict whose record gives no bias."""

    def verdict(time, share, mistake, compact, kind=None):
        return logged(
            time,
            event="verdict",
            kind=kind or ("Compacting" if compact else "Kept"),
            reason="why",
            tokens=400_000,
            figures=AUTHOR,
            share_threshold=32,
            window=1_000_000,
            compact_bias=1,
            answer={
                "mistake_likely": mistake,
                "relevant_share": share,
                "compact": compact,
                "reason": "why",
            },
        )

    log(
        tmp_path,
        [
            verdict("10:00:59", 20, False, True),
            verdict("11:00:59", 30, False, True),
            verdict("12:00:59", 10, True, False),
            verdict("12:30:59", 5, False, True, kind="Dropped the verdict"),
            {
                **verdict("12:40:59", 5, False, True),
                "answer": {"relevant_share": 5, "compact": True, "reason": "why"},
            },
            {
                k: v
                for k, v in verdict("12:50:59", 5, False, True).items()
                if k != "compact_bias"
            },
        ],
    )
    _, page = report(
        tmp_path,
        [
            prompt("10:00:00Z", "go on"),
            request("10:00:10Z", 30_000, 370_000),
            prompt("11:00:00Z", "go on"),
            request("11:00:10Z", 30_000, 370_000),
            prompt("12:00:00Z", "go on"),
            request("12:00:10Z", 30_000, 370_000),
        ],
    )
    section = page.split('id="compact-bias"')[1]
    rows = re.findall(
        r'<tr><td>(?:<b>)?([^<]*)(?:</b>)?</td><td class="num">(?:<b>)?([^<]*)(?:</b>)?</td>'
        r'<td class="num">(?:<b>)?(\d+) of 3',
        section,
    )
    assert rows == [
        ("-2", "353k", "0"),
        ("-1", "335k", "0"),
        ("0", "318k", "1"),
        ("1 (last used)", "300k", "2"),
        ("2", "283k", "2"),
    ]
    assert "<td><b>1 (last used)</b></td>" in section
    assert "this rule matches what Claude decided at 3 of the 3 turn ends" in section


def test_a_verdict_whose_record_was_never_written_keeps_its_line(tmp_path):
    """A session whose log records the first and last of three verdicts to keep: the middle one's
    record was lost, as when its process exited with the write still queued. All three count, the
    recorded ones as their records give them."""
    log(
        tmp_path,
        [
            logged(
                "10:00:59",
                event="verdict",
                kind="Kept",
                reason="as recorded first",
                tokens=301_000,
            ),
            logged(
                "12:00:59",
                event="verdict",
                kind="Kept",
                reason="as recorded last",
                tokens=301_000,
            ),
        ],
    )
    summary, page = report(
        tmp_path,
        [
            prompt("10:00:00Z", "fix the parser"),
            request("10:00:10Z", 290_000, 10_000),
            line("10:00:59Z", "sparkjoy: Kept at 300k tokens: as the line said first"),
            prompt("11:00:00Z", "go on"),
            request("11:00:10Z", 290_000, 10_000),
            line("11:00:59Z", "sparkjoy: Kept at 300k tokens: the fix is half done"),
            prompt("12:00:00Z", "and on"),
            request("12:00:10Z", 290_000, 10_000),
            line("12:00:59Z", "sparkjoy: Kept at 300k tokens: as the line said last"),
        ],
    )
    assert (
        summary[-1]
        == "3 questions: 0 compact, 3 keep, 0 other; 0 compactions by sparkjoy."
    )
    assert "the fix is half done" in page
    assert "as recorded first" in page and "as recorded last" in page
    assert "as the line said" not in page


def turn_end(
    time, window, threshold, at, context=1_000_000, tokens=400_000, below=None
):
    """sparkjoy's record of a turn's end, with Claude Code's auto-compact window, the threshold it
    compacts at, where the session compacts at the end of its context window, the model's context
    window, the context's size, None where Claude Code hadn't measured it, and the context below
    which sparkjoy holds Claude Code's compactions off, None where it holds none off."""
    return logged(
        time,
        event="turn.complete",
        tokens=tokens,
        window=context,
        auto_compact_window=window,
        auto_compact_threshold=threshold,
        compacts_at=at,
        holds_below=below,
    )


def held_off(tmp_path, *later, other=()):
    """The report on a session whose log records sparkjoy holding off Claude Code's compaction at
    367k within a turn, twice, under the 400k window an account set, and its idle compaction
    between turns at 400k, which it leaves out, then the turn's end, where the session compacts
    at the end of its context window, 967k, and the records `later`. sparkjoy hasn't compacted it
    yet. `other` is the log of another session that ran beside it."""
    held = {"event": "session.compact", "trigger": "auto", "held": True}
    log(
        tmp_path,
        [
            logged(
                "10:01:05", **held, between_turns=False, auto_compact_threshold=367_000
            ),
            logged(
                "10:02:05", **held, between_turns=False, auto_compact_threshold=367_000
            ),
            turn_end("10:02:30", 400_000, 367_000, 967_000, below=967_000),
            logged(
                "12:00:00", **held, between_turns=True, auto_compact_threshold=400_000
            ),
            *later,
        ],
    )
    log(tmp_path, other, session="other-0")
    return report(
        tmp_path,
        [
            prompt("10:00:00Z", "go on"),
            request("10:00:10Z", 300_000, 10_000),
            request("10:01:10Z", 310_000, 70_000),
            request("10:02:10Z", 380_000, 40_000),
        ],
        # A session of two requests, which the report reads.
        others=[
            [
                prompt("12:29:00Z", "hi"),
                request("12:29:10Z", 0, 20_000),
                request("12:29:50Z", 20_000, 1_000),
            ]
        ]
        * bool(other),
    )


PERCENTAGE = (
    "Claude Code's context percentage counts against its 400k auto-compact window, though "
    "sparkjoy lets a session grow to 967k."
)


def test_says_where_sparkjoy_held_off_claude_codes_compaction(tmp_path):
    """The session's last turn end in a 1M window whose context Claude Code had measured finds
    Claude Code's context percentage counting against the account's 400k window, and the report
    says that /autocompact 1M makes it count against 1M. The turn ends after it, in a 200k window
    after a switch of model and right after a compaction, and the one before it, before the
    account's window applied, leave that standing."""
    summary, page = held_off(
        tmp_path,
        turn_end("10:00:30", 1_000_000, 967_000, 967_000),
        turn_end("12:30:00", 200_000, 167_000, 167_000, context=200_000),
        turn_end("12:45:00", None, None, None, tokens=None),
    )
    assert PERCENTAGE in summary
    assert (
        "sparkjoy also held off 2 compactions Claude Code started at its own threshold in 1 "
        "session" in page
    )
    assert "<b>Claude Code&#x27;s context percentage counts against its 400k" in page


@pytest.mark.parametrize(
    "later, other",
    [
        # A turn end in another session, after the user set the window to 1M, finds Claude Code
        # compacting at 967k itself.
        ((), [turn_end("12:30:00", 1_000_000, 967_000, 967_000)]),
        # The user turned Claude Code's automatic compaction off.
        ([turn_end("12:30:00", 1_000_000, None, None)], ()),
    ],
)
def test_says_nothing_of_the_percentage_where_the_session_compacts_at_claude_codes_threshold(
    tmp_path, later, other
):
    summary, page = held_off(tmp_path, *later, other=other)
    assert "sparkjoy also held off 2 compactions" in page
    assert not any("auto-compact window" in p for p in summary)


def compacted_by_claude_code(tmp_path, *records, marks=()):
    """The report on a session in which Claude Code compacts the context of 372k within a turn,
    with `marks` beside the compaction, under the 400k window an account set, where sparkjoy's log
    records `records`."""
    log(tmp_path, records)
    return report(
        tmp_path,
        [
            prompt("10:00:00Z", "go on"),
            request("10:00:10Z", 300_000, 10_000),
            prompt("10:01:00Z", "next"),
            request("10:01:10Z", 310_000, 60_000),
            boundary("10:02:30Z", trigger="auto", before=372_000),
            *marks,
            compact_summary("10:02:30Z"),
            request("10:02:40Z", 0, 30_000),
        ],
    )


def held_below(time, below, tokens):
    """sparkjoy's record of a turn's end where, never having heard one of Claude Code's
    compactions, it states that the session compacts at 367k, and holds Claude Code's compactions
    off below `below`, None where it holds none off."""
    return turn_end(time, 400_000, 367_000, 367_000, tokens=tokens, below=below)


BEFORE = held_below("10:00:20", 967_000, 310_000)
AFTER = held_below("10:02:50", 967_000, 30_000)


# The turn end before the compaction, or, where there is none, the one after it, finds sparkjoy
# holding Claude Code's compactions off.
@pytest.mark.parametrize("records", [[BEFORE], [AFTER]])
def test_says_where_claude_code_compacted_without_passing_the_compaction_to_sparkjoy(
    tmp_path, records
):
    summary, page = compacted_by_claude_code(tmp_path, *records)
    assert (
        "1 session compacted once at 367k, the end of Claude Code's 400k auto-compact window, "
        "where sparkjoy would have held the compaction off." in summary
    )
    assert "<b>1 session compacted once at 367k" in page
    assert "sets the auto-compact window to the full 1M for that session" in page


@pytest.mark.parametrize(
    "records, marks",
    [
        # Claude Code's compaction reached sparkjoy, which let it go ahead.
        (
            [
                BEFORE,
                logged(
                    "10:02:30",
                    event="session.compact",
                    trigger="auto",
                    held=False,
                    between_turns=False,
                    auto_compact_threshold=367_000,
                ),
            ],
            (),
        ),
        # sparkjoy, set to classify since its first turn end, held none off before the
        # compaction, and neither the turn end before that nor the one after stands in for it.
        ([BEFORE, held_below("10:00:40", None, 310_000), AFTER], ()),
        # Claude Code compacts the idle session, which sparkjoy leaves to it where it didn't ask.
        ([BEFORE], [line("10:02:31Z", "Compacted while idle")]),
        # The user has since run /autocompact 1M, so Claude Code compacts at 967k.
        (
            [BEFORE, turn_end("10:05:00", 1_000_000, 967_000, 967_000, tokens=40_000)],
            (),
        ),
    ],
)
def test_says_nothing_of_compactions_sparkjoy_leaves_to_claude_code(
    tmp_path, records, marks
):
    summary, _ = compacted_by_claude_code(tmp_path, *records, marks=marks)
    assert not any("would have held" in p for p in summary)


def test_draws_questions_past_800k_in_the_last_bar(tmp_path):
    """The chart of questions by context puts every question from 800k on in its last bar, so a
    window whose only question came at 900k still draws."""
    _, page = report(
        tmp_path,
        [
            prompt("10:00:00Z", "fix the parser"),
            request("10:00:10Z", 890_000, 10_000),
            line("10:00:20Z", "sparkjoy: Kept at 900k tokens: the fix is half done"),
            prompt("10:05:00Z", "go on"),
            request("10:05:10Z", 900_000, 1_000),
        ],
    )
    assert "800k+" in page


def test_saves_what_a_window_too_short_to_fit_measured(tmp_path):
    """Two requests with Claude Code's compaction between them measure the context after a
    compaction, but no request grows the context, so the threshold can't be fitted. The figures
    measured are saved, and the plugin keeps its own for the rest."""
    figures = tmp_path / "plugin-data" / "figures.json"
    summary, _ = report(
        tmp_path,
        [
            prompt("10:00:00Z", "fix the parser"),
            request("10:00:10Z", 390_000, 10_000),
            boundary("10:01:00Z", trigger="auto", before=400_000),
            compact_summary("10:01:00Z"),
            request("10:01:10Z", 30_000, 20_000),
        ],
        "--figures",
    )
    assert "G" not in json.loads(figures.read_text())
    assert summary[-1].startswith("Saved the figures these sessions measured;")
