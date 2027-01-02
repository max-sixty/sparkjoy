"""Runs model/report.py on synthetic transcripts: `uvx pytest tests`. It needs uv."""

import json
import math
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
WINDOWS = ["SYSTEMROOT", "USERPROFILE", "APPDATA", "LOCALAPPDATA"]


def isolated(tmp_path, **extra):
    """An environment for uv that keeps out the user's settings but keeps any proxy, which a
    sandbox may need to reach the script's dependencies, and the folders programs on Windows need."""
    env = {name: os.environ[name] for name in PROXY + WINDOWS if name in os.environ}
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


def jsonl(records):
    """`records` as Claude Code and sparkjoy write them, in which only JSON's own syntax is escaped."""
    return "".join(
        json.dumps(r, separators=(",", ":"), ensure_ascii=False) + "\n" for r in records
    )


def transcript(tmp_path, entries, session="session"):
    """Writes `entries` as Claude Code writes the transcript of the session with the id `session`,
    under the projects directory in `tmp_path`, and returns that directory."""
    path = tmp_path / "projects" / "project" / f"{session}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(jsonl(entries), encoding="utf-8")
    return tmp_path / "projects"


def log(tmp_path, records, session="session"):
    """Writes `records` as sparkjoy logs them for the session with the id `session`, in the data
    folder in `tmp_path` that the report reads."""
    path = tmp_path / "plugin-data" / "log" / session / f"{DAY[:-1]}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(jsonl(records), encoding="utf-8")


def logged(time, **facts):
    """A record in sparkjoy's log, at `time` on DAY, in the turn `t1` for the kinds that name one."""
    turn = {"turn_id": "t1"} if facts["event"] in ("sample", "turn.complete") else {}
    return {"t": f"{DAY}{time}.000Z", "session": "session", **turn, **facts}


def turn_end(time, turn_id="t1", model="claude-opus-5-5"):
    """The record of a turn's end, which names the model that ran the turn and so answered the
    samples in it and the check after it."""
    return logged(time, event="turn.complete", turn_id=turn_id, usage={"model": model})


def _run_report(tmp_path, entries, *args, others=(), env=None):
    """Run model/report.py on `entries` and `others` and return `(summary_lines, final_path)`, with
    sparkjoy's data folder in `tmp_path`, or, given `env`, with none named and `env` set."""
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
            *(["--data", tmp_path / "plugin-data"] if env is None else []),
            *args,
        ],
        capture_output=True,
        text=True,
        env=isolated(tmp_path, **(env or {})),
        check=True,
    )
    # numpy warns rather than raises on a division by zero, so a page can look right over one.
    assert "Warning" not in run.stderr, run.stderr
    *summary, written = run.stdout.splitlines()
    return summary, Path(written)


def report(tmp_path, entries, *args, others=(), env=None):
    """The report's summary and page on the session of `entries` and the sessions of `others`,
    with sparkjoy's data folder in `tmp_path`, or, given `env`, with none named and `env` set."""
    summary, page = _run_report(
        tmp_path, entries, "--no-open", *args, others=others, env=env
    )
    return summary, page.read_text()


def draft(tmp_path, entries, *args, others=(), env=None):
    """Run report.py --draft and return `(summary_lines, facts, markdown, bundle_json)`."""
    printed, written = _run_report(
        tmp_path, entries, "--draft", *args, others=others, env=env
    )
    return (*split_draft(printed), json.loads((written / "bundle.json").read_text()))


def split_draft(lines):
    """The lines --draft prints above its folder, as `(summary_lines, facts, markdown)`."""
    summary, rest = "\n".join(lines).split("\n\nFacts about this window, as JSON:\n", 1)
    facts, markdown = rest.split(
        "\n\nThe page as Markdown, which --render reads from stdin:\n", 1
    )
    return summary.split("\n"), json.loads(facts), markdown


def render(draft_dir, markdown):
    """Run report.py --render on `draft_dir` with `markdown` on stdin."""
    return subprocess.run(
        [
            "uv",
            "run",
            "--script",
            "--locked",
            ROOT / "model/report.py",
            "--render",
            draft_dir,
            "--no-open",
        ],
        input=markdown,
        capture_output=True,
        text=True,
        env=isolated(draft_dir),
    )


def full(tmp_path, entries, *args, others=(), env=None):
    """The report's summary and every section it drafted, as one page's HTML, whether or not the
    default page shows it: a thin window's page leaves some out."""
    summary, _, _, bundle = draft(tmp_path, entries, *args, others=others, env=env)
    return summary, "".join(bundle["sections"].values())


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
    """What the page's table of cost and efficiency gives as the cost with sparkjoy, at Claude
    Code's 400k default and at the full window."""
    row = re.search(
        r'<tr><td>Cost<span class="hint">[^<]*</span></td>(.*?)</tr>', page
    )[1]
    return tuple(re.findall(r'<td class="num">(\$[\d,.]+)</td>', row))


def test_counts_questions_compactions_and_misses(tmp_path):
    summary, page = report(tmp_path, session_with_compactions())
    assert summary == [
        "sparkjoy checked 7 times and compacted 2 times across this session. "
        "The report compares costs once sparkjoy has compacted at least 5 times across 2 or more sessions.",
        "7 checks: 4 to compact, 1 to keep, 2 failed or no verdict; 2 compactions by sparkjoy.",
    ]
    # Thin 1-session window omits Cost and At a glance from the default page, while --draft still
    # keeps the precomputed Cost component and exact replay arm totals available to the agent.
    assert 'id="cost"' not in page
    _, summary_json, _, bundle = draft(tmp_path, session_with_compactions())
    assert summary_json["thin_data"] is True
    assert costs(bundle["sections"]["cost"]) == ("$11.30", "$7.51", "$5.95")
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
    assert '<tr><td>Not recorded</td><td class="num">1</td>' in page
    # Both misses are known from their lines alone, so they list but give no rate.
    assert '<td class="num">30k of 227k</td>' in page
    assert '<td class="num">30k of 262k</td>' in page
    assert "Checks that missed the prompt cache" in page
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
        "1 check: 1 to keep; 0 compactions by sparkjoy; 1 of 1 missed the "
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
    _, summary_json, _, bundle = draft(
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
    arms_all = summary_json["arms"]
    assert round(100 * (arms_all["ran"]["usd"] / arms_all["full"]["usd"] - 1)) == 91
    comp_html = bundle["sections"]["compactions"]
    cost_html = bundle["sections"]["cost"]
    sess_html = bundle["sections"]["sessions"]
    # The turn end's compactions: one the next request found in the cache's lifetime, and one with
    # no request after it; the idle one's next request came after the cache would have lapsed.
    outcomes = re.sub(
        r"<[^>]+>",
        "|",
        comp_html.split('<div class="outcomes">')[1].split("</p></div>")[0],
    )
    assert re.findall(r"[^|]+", outcomes) == [
        "At turn ends",
        "2 compactions",
        "cache still warm at the next request: 1 (50.0%)",
        "no request since: 1 (50.0%)",
    ]
    assert "cache expired by the next request: 1 (100.0%)" in comp_html
    # Each compaction but the last left a context the next request showed, which the chart counts.
    assert "Context on the first request after each of 3 compactions" in comp_html
    assert "your median: " in comp_html
    # The days add up to what the cost table shows.
    by_day = re.findall(
        r'<circle class="pt ran[^"]*"[^>]*><title>[^<]*: \$([\d.,]+), ',
        bundle["sections"]["daily"],
    )
    assert len(by_day) > 1
    assert sum(float(x.replace(",", "")) for x in by_day) == pytest.approx(
        arms_all["ran"]["usd"], abs=0.02
    )
    # The cost table, the compactions table and the session list count the same compactions, the
    # one after the last request and the typed /compact among them.
    assert re.search(
        r'<tr><td>Compactions<span class="hint">how often[^<]*</span></td><td class="num">4<',
        cost_html,
    )
    assert '<tfoot><tr><td>All</td><td class="num">4</td>' in comp_html
    assert re.search(
        r'class="list-foot">.*?<span></span><span class="num">4</span>', sess_html
    )


def test_folds_an_outlying_context_after_a_compaction_into_the_last_bar(tmp_path):
    svg = loaded(
        tmp_path,
        "(lambda v, m: report.compaction_histogram(v, m, report.compaction_bins(v, [120_000]), '', ''))"
        "([120_000] * 100 + [650_000], [(120_000, 'median: 120k')])",
    )
    assert "136k+" in svg
    assert "1 compaction</title>" in svg


def test_charts_the_figure_sparkjoy_plans_with_beside_the_first_request(tmp_path):
    """Two sessions whose turns run 21 requests: one after a turn that didn't compact, growing 1k a
    request, and one after a compaction, growing 3k. Each compaction's context after 20 requests
    counts the extra 2k a request on top of its first request, and their mean is K as the report
    measures it. The second chart shares the first one's axis."""

    def turn(hour, start, step):
        return [
            prompt(f"{hour}:00:00Z", "go on"),
            *(
                request(
                    f"{hour}:{n + 1:02}:00Z",
                    start + step * n - 500,
                    500,
                    stop="end_turn" if n == 20 else "tool_use",
                )
                for n in range(21)
            ),
        ]

    for name, after in (("a", 60_000), ("b", 80_000)):
        transcript(
            tmp_path,
            [
                *turn("10", 200_000, 1_000),
                *turn("11", 221_000, 1_000),
                line(
                    "11:21:30Z", "sparkjoy: Compacting at 241k tokens: the fix landed"
                ),
                boundary("11:22:00Z"),
                compact_summary("11:22:00Z"),
                *turn("12", after, 3_000),
            ],
            session=name,
        )
    settled, firsts, extra, chart = loaded(
        tmp_path,
        "(fit.settled(S), [s.size[j] for s, j in fit.first_after_compaction(S)], "
        "fit.excess([t for s in S for t in fit.turn_list(s)]), report.after_compaction(S, None))",
    )
    assert firsts == [60_002, 80_002]
    assert extra == 19 * 2_000
    assert settled == [first + extra for first in firsts]
    first, second = chart.split("<svg")[1:]
    assert "your median: 70k" in first and "sparkjoy default" not in first
    assert "sparkjoy default: 139k" in second
    labels = lambda svg: re.findall(
        r'<text class="tick"[^>]*text-anchor="middle">[^<]*', svg
    )
    assert labels(first) == labels(second)
    assert "the 2 compactions whose next turn ran that long" in chart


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


def test_a_desktop_session_reads_as_the_same_session_in_a_terminal_would(tmp_path):
    """A turn end at 300k that sparkjoy compacted once the session had sat idle for 55 minutes, an
    hour and a half before the user came back. In the desktop app sparkjoy compacts by running
    `/compact`, whose rows are neither the user's compaction nor the user coming back."""
    log(
        tmp_path,
        [
            logged("10:55:10", event="compaction", phase="start", tokens=300_000),
            logged("10:56:10", event="compaction", phase="end"),
        ],
    )
    before = [prompt("10:00:00Z", "fix it"), request("10:00:10Z", 290_000, 10_000)]
    compacted = [boundary("10:56:10Z"), compact_summary("10:56:10Z")]
    after = [prompt("12:30:00Z", "back again"), request("12:30:10Z", 30_000, 110_000)]
    by_sparkjoy = {"origin": {"kind": "plugin", "name": "sparkjoy"}}
    rows = [
        prompt("10:55:10Z", "<command-name>/compact</command-name>") | by_sparkjoy,
        prompt("10:56:10Z", "<local-command-stdout>Compacted </local-command-stdout>")
        | by_sparkjoy,
    ]
    terminal = report(tmp_path, [*before, *compacted, *after])
    desktop = report(
        tmp_path,
        [
            {**e, "entrypoint": "claude-desktop"}
            for e in (*before, *compacted, *rows, *after)
        ],
    )

    assert desktop == terminal


def test_lists_the_returns_to_a_large_context_sparkjoy_never_asked_about(tmp_path):
    """A turn end at 300k that sparkjoy kept, and the user back two and a half hours later with no
    idle question between, as when the machine slept: the return wrote the whole context to the
    cache again. Compacting while it sat idle would have saved that write of 300k, at 40 reads a
    token, less the idle question and the compaction, each reading 300k, the summary's 6.4k of
    output at 100, and the write of the 139k left after it less the 33k of system prompt, at 40:
    about 6.5M reads, at $0.20 a million."""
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
        r"with no idle check between</span><span class=\"count\">1</span>"
        r"<span class=\"cost\">\$1\.31</span>",
        page,
    )
    # The sentence names everything the cost subtracts.
    assert (
        "that write, less the idle check, the compaction's summary and the write"
        in page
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
        _, _, _, bundle = draft(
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
        return costs(bundle["sections"]["cost"])[1:]

    assert without("turn-end", "10:00") == without("idle", "10:55", ", idle 55 minutes")


def test_compares_with_claude_codes_400k_default_beside_the_full_window(tmp_path):
    """Without sparkjoy's compaction at 300k, the session would have passed 367k mid-turn, where
    Claude Code's 400k default compacts after any request, so its replay there costs something
    other than near the full window, and makes a compaction in the middle of a turn."""
    _, summary_json, _, bundle = draft(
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
    cost_html = bundle["sections"]["cost"]
    _, default, full = costs(cost_html)
    assert full != default
    assert summary_json["arms"]["ran"]["mid_turn"] == 0
    assert summary_json["arms"]["default"]["mid_turn"] == 1
    assert re.search(
        r'<tr><td>Compactions in the middle of a turn<span class="hint">[^<]*</span></td>'
        r'<td class="num">0</td><td class="num">1</td>',
        cost_html,
    )


def test_breaks_the_difference_from_the_400k_default_down_by_turn(tmp_path):
    """The same session: the turn after sparkjoy's compaction is one the model chose to compact before,
    and the default compacts in the middle of it. The breakdown's All row is the difference between
    the costs the table shows, each rounded as the table shows it: to the cent below $100 and to the
    dollar from there. Each row above it is rounded on its own, to the cent when the table shows
    either cost in cents and to the dollar otherwise. So the rows add up to it only within half
    that unit each, plus half of each cost's own unit."""
    _, _, _, bundle = draft(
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
    ran, default, _ = (
        float(c.strip("$").replace(",", "")) for c in costs(bundle["sections"]["cost"])
    )
    page = bundle["sections"]["method"]
    table = page[page.index("<h3>Against the 400k default</h3>") :]
    table = table[: table.index("</table>")]
    assert "<td>Turns after the model chose to compact</td>" in table
    signed = lambda c: (
        (-1 if c[0] == "−" else 1) * float(c.lstrip("+−$").replace(",", ""))
    )
    rows = re.findall(
        r"<tr><td>[^<]*</td>(?:<td[^>]*>[^<]*</td>){3}<td class=\"num\">([^<]+)</td>",
        table,
    )
    *body, total = map(signed, rows)
    assert round(total, 2) == round(ran - default, 2)
    half_unit = 0.005 if ran < 100 or default < 100 else 0.5
    shown = lambda cost: 0.005 if cost < 100 else 0.5
    assert abs(sum(body) - total) <= half_unit * len(body) + shown(ran) + shown(default)


def test_counts_each_turn_at_the_beta_its_verdict_gave(tmp_path):
    """A turn after a verdict that gave β counts at that β. Every other turn counts at the turn line's
    β where a check was or would have been asked: at the context of a verdict without β, or the
    context a turn no verdict judged starts at, held at the line's smallest context below it."""
    log(
        tmp_path,
        [
            logged(
                "10:00:20",
                event="verdict",
                kind="Kept",
                reason="the fix is half done",
                tokens=300_000,
                answer={"beta": 1.1, "compact": False},
            ),
            logged(
                "10:01:30",
                event="verdict",
                kind="Compacting",
                reason="the fix landed",
                tokens=320_000,
                answer={"beta": 0.2, "compact": True},
            ),
        ],
    )
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "fix the parser"),
            request("10:00:10Z", 290_000, 10_000),
            line("10:00:20Z", "sparkjoy: Kept at 300k tokens · the fix is half done"),
            prompt("10:01:00Z", "go on"),
            request("10:01:10Z", 300_000, 10_000, stop="tool_use"),
            request("10:01:20Z", 310_000, 10_000),
            line("10:01:30Z", "sparkjoy: Compacting at 320k tokens · the fix landed"),
            prompt("10:02:00Z", "next"),
            request("10:02:10Z", 320_000, 10_000),
            line("10:02:20Z", "sparkjoy: Kept at 330k tokens: pre-beta verdict"),
            prompt("10:03:00Z", "and then"),
            request("10:03:10Z", 330_000, 10_000),
        ],
    )
    betas = loaded(
        tmp_path,
        "fit.judged_betas(S[0], {'turn': fit.Line(0.3, 0.2, lo=310_000)}).tolist()",
    )
    # The first turn starts at about 300k, below the line's smallest context, so it takes the β at
    # 310k; the last follows a verdict at 330k that gave no β.
    assert betas == pytest.approx(
        [
            0.3 + 0.2 * math.log2(0.31),
            1.1,
            1.1,
            0.2,
            0.3 + 0.2 * math.log2(0.33),
        ]
    )


def test_adds_up_requests_by_the_price_of_their_work_whatever_its_unit(tmp_path):
    """Two requests that cost the same count the same, so scaling one request's work in every arm,
    as a turn at another β does, leaves the comparison as it was."""
    transcript(
        tmp_path,
        [prompt("10:00:00Z", "fix the parser"), request("10:00:10Z", 290_000, 10_000)],
    )
    price = "{'a': fit.np.ones(2), 'b': fit.np.ones(2)}"
    work = "{'a': fit.np.array([1.5, 0.75]), 'b': fit.np.ones(2)}"
    scaled = "{'a': fit.np.array([15, 0.75]), 'b': fit.np.array([10, 1.0])}"
    expr = f"[fit.fisher(w, {price}, 'a', 'b') for w in ({work}, {scaled})]"
    assert loaded(tmp_path, expr) == [pytest.approx(1.125**0.5)] * 2


def test_replays_penalize_mid_turn_compactions(tmp_path):
    """`fit.arm` and `fit.moments` pass each replay's compactions through `fit.request_work`,
    lowering work below plain `eta` when a compaction lands mid-turn."""
    rows = [
        prompt("10:00:00Z", "routine task"),
        request("10:00:10Z", 290_000, 10_000),
        line(
            "10:00:20Z",
            "sparkjoy: Compacting at 300k tokens · done · value of context 0.20 < 0.30 threshold",
        ),
        compact_summary("10:00:30Z"),
        prompt("10:01:00Z", "deep task"),
        request("10:01:10Z", 140_000, 80_000, stop="tool_use"),
        request("10:01:20Z", 220_000, 180_000, stop="tool_use"),
        request("10:01:30Z", 400_000, 100_000, stop="tool_use"),
        request("10:01:40Z", 500_000, 50_000),
        line(
            "10:01:50Z",
            "sparkjoy: Kept at 550k tokens · active · value of context 1.40 > 0.64 threshold",
        ),
        prompt("10:02:00Z", "finish"),
        request("10:02:10Z", 550_000, 100_000),
    ]
    transcript(tmp_path, rows)
    expr = """(lambda: (
        p := fit.defaults()[0],
        s := S[0],
        c := fit.prices(s.model, s.ttl),
        cc := fit.claude_code(fit.DEFAULT),
        rep := fit.replay(s, p, c, cc[0], s.ttl, anywhere=cc[1]),
        eta_def := float(fit.eta(rep[1], fit.BASE).sum()),
        arm_eff := fit.arm(S, p, c, s.ttl, cc[0], (fit.BASE,), anywhere=cc[1])[1],
        mo := fit.moments(S, p, c, s.ttl, (fit.BASE,), policies=[(fit.DEFAULT, fit.DEFAULT)]),
        [
            eta_def,
            float(arm_eff[0, 0]),
            float(mo[fit.DEFAULT, fit.DEFAULT][2][0]),
        ]
    )[-1])()"""
    eta_work, arm_work, moments_work = loaded(tmp_path, expr)
    assert arm_work < eta_work
    assert moments_work < eta_work


def test_request_work_penalizes_mid_turn_compactions_over_turn_remainder(tmp_path):
    """`fit.request_work` penalizes mid-turn compactions over every remaining request in the
    interrupted turn (even past SPAN) at the mid-turn line's β at the pre-compaction context
    (capped at the turn's own `eta`), keeps the stricter penalty
    across multiple mid-turn compactions in one turn, leaves turn-end compactions and subsequent
    turns untouched, omits the penalty when `mid` is None, and keeps work <= eta when a negative-β
    turn recovers past pre-compaction size."""
    # Turn 0: 1 request (ends turn). Turn 1: 24 requests (past SPAN=20) with a mid-turn compaction
    # at request 2 (from 400k down to 140k, growing back across the turn). Turn 2: 1 request after
    # a turn-end compaction.
    entries = [
        prompt("10:00:00Z", "t0"),
        request("10:00:10Z", 290_000, 10_000),
        prompt("10:01:00Z", "t1"),
        request("10:01:10Z", 390_000, 10_000, stop="tool_use"),
        *(
            request(
                f"10:{2 + i // 6:02d}:{(i % 6) * 10:02d}Z",
                140_000 + 12_000 * i,
                10_000,
                stop="tool_use" if i < 22 else "end_turn",
            )
            for i in range(23)
        ),
        prompt("10:10:00Z", "t2"),
        request("10:10:10Z", 130_000, 10_000),
    ]
    transcript(tmp_path, entries)
    expr = """(lambda: (
        s := S[0],
        n := len(s.size),
        trace := s.size.astype(float),
        comp := fit.np.zeros(n),
        # Mid-turn compaction at j=2 (pre=400k), turn-end compaction at j=25 (pre=426k).
        comp.__setitem__(2, 400_000.0),
        comp.__setitem__(25, 426_000.0),
        w_base := fit.request_work(s, trace, comp, 0.5),
        eta_base := fit.eta(trace, 0.5),
        line := fit.Line(1.0, -0.5),
        w_dist := fit.request_work(s, trace, comp, 0.5, mid=line),
        w_none := fit.request_work(s, trace, comp, 0.5, mid=None),
        w_high := fit.request_work(s, trace, comp, 2.0, mid=line),
        eta_high := fit.eta(trace, 2.0),
        w_neg := fit.request_work(s, trace, comp, -0.2),
        eta_neg := fit.eta(trace, -0.2),
        # Second mid-turn compaction later in the same turn with a smaller x_pre keeps the stricter penalty.
        comp2 := comp.copy(),
        comp2.__setitem__(6, 250_000.0),
        w_two := fit.request_work(s, trace, comp2, 0.5),
        # Check j=2 (right after mid-turn compaction, trace=150k), j=23 (21 requests later, past SPAN=20,
        # trace=402k > 400k), j=22 (20 requests later, trace=390k < 400k), and j=25 (after turn-end compaction).
        [
            float(w_base[1] / eta_base[1]),
            float(w_base[2]),
            float(((400_000 / fit.WINDOW) ** 0.5) * ((trace[2] / 400_000) ** 1.5)),
            float(w_dist[2]),
            float(
                ((400_000 / fit.WINDOW) ** 0.5)
                * (trace[2] / 400_000) ** (1.0 - 0.5 * fit.np.log2(0.4))
            ),
            bool(fit.np.allclose(w_none, eta_base)),
            bool(fit.np.all(w_two <= w_base)),
            float(w_base[22] / eta_base[22]),
            float((trace[22] / 400_000) ** (1.5 - 0.5)),
            float(w_base[23] / eta_base[23]),
            float(w_base[25] / eta_base[25]),
            bool(fit.np.allclose(w_high, eta_high)),
            bool(w_neg[2] < eta_neg[2]),
            bool(w_neg[23] == eta_neg[23]),
        ]
    )[-1])()"""
    (
        pre_ratio,
        at_j2,
        expected_j2,
        dist_j2,
        expected_dist_j2,
        empty_unpenalized,
        two_compactions_monotonic,
        at_j22_ratio,
        expected_j22_ratio,
        at_j23_ratio,
        after_turn_end_ratio,
        high_unchanged,
        neg_penalized,
        neg_recovers_to_eta,
    ) = loaded(tmp_path, expr)
    assert pre_ratio == pytest.approx(1.0)
    assert at_j2 == pytest.approx(expected_j2)
    assert dist_j2 == pytest.approx(expected_dist_j2)
    assert empty_unpenalized
    assert two_compactions_monotonic
    assert at_j22_ratio == pytest.approx(expected_j22_ratio)
    assert (
        at_j22_ratio < 1.0
    )  # still penalized 20 requests after compaction (past SPAN)
    assert at_j23_ratio == pytest.approx(1.0)  # recovered past x_pre
    assert after_turn_end_ratio == pytest.approx(1.0)  # turn-end compaction unpenalized
    assert high_unchanged
    assert neg_penalized
    assert neg_recovers_to_eta


def test_report_uses_logged_mid_turn_samples_for_work_done(tmp_path):
    """The report prices a mid-turn compaction at the mid-turn β, which starts from sparkjoy's
    default and moves toward the mean of the user's logged mid-turn samples as they accrue, and says
    which samples it rests on."""
    entries = [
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
    ]
    d_default = tmp_path / "default"
    d_default.mkdir()
    _, _, _, b_default = draft(d_default, entries)
    page_default = b_default["sections"]["method"]
    assert re.search(
        r"the rest of that turn, until its context grows back to the size before the compaction, "
        r"counts at the mean β that mid-turn samples gave \([\d.]+\), and never above what it "
        r"would do at the turn's own β\. "
        r"These β come from sparkjoy's defaults, fitted to its author's sessions\. ",
        page_default,
    )

    usage = {
        "input_tokens": 100,
        "cache_read_input_tokens": 300_000,
        "cache_creation_input_tokens": 0,
    }
    sample_events = lambda betas, model="claude-opus-5-5", **kw: (
        [turn_end("10:12:00", model=model)]
        + [
            logged(
                f"10:0{i}:00",
                event="sample",
                kind="Kept",
                reason="mid-turn work",
                tokens=310_000,
                usage=usage,
                answer={"beta": b, "compact": False, "reason": "mid-turn work"},
                **{"interruption": True, **kw},
            )
            for i, b in enumerate(betas, start=4)
        ]
    )

    # A few low samples pull the line down only partway, as the default counts as 100 more.
    d_few = tmp_path / "few"
    d_few.mkdir()
    log(d_few, sample_events((0.25, 0.3, 0.4)))
    _, _, _, b_few = draft(d_few, entries)
    page_few = b_few["sections"]["method"]
    assert (
        "These β come from sparkjoy's defaults, fitted to its author's sessions and moved toward "
        "the β that each session's own model gave across all your sessions (3 mid-turn samples), "
        "with the defaults weighing as much as 100 more of each. The check behind those samples "
        "tells the model what β averages in the middle of a turn, with examples,"
        in page_few
    )
    assert "The check behind those samples" not in page_default

    # The lines rest on every sample in the log, as in a session from before the window.
    d_earlier = tmp_path / "earlier"
    d_earlier.mkdir()
    log(
        d_earlier,
        [
            {**r, "t": r["t"].replace(DAY, "2026-10-20T"), "session": "earlier"}
            for r in sample_events((0.25, 0.3, 0.4))
        ],
        session="earlier",
    )
    _, _, _, b_earlier = draft(d_earlier, entries)
    assert (
        "gave across all your sessions (3 mid-turn samples)"
        in b_earlier["sections"]["method"]
    )

    # Samples another model answered leave this session's lines at the defaults.
    d_other = tmp_path / "other"
    d_other.mkdir()
    log(d_other, sample_events((0.25, 0.3, 0.4), "claude-opus-5-6"))
    _, _, _, b_other = draft(d_other, entries)
    lines_text = lambda page: re.search(
        r"counts at the mean β .* A compaction's", page
    )[0]
    assert lines_text(b_other["sections"]["method"]) == lines_text(page_default)
    # So do samples whose question didn't count the interruption, which answer lower.
    d_uncounted = tmp_path / "uncounted"
    d_uncounted.mkdir()
    log(d_uncounted, sample_events((0.25, 0.3, 0.4), interruption=False))
    _, _, _, b_uncounted = draft(d_uncounted, entries)
    assert lines_text(b_uncounted["sections"]["method"]) == lines_text(page_default)
    # With a session on that model too, the page gives each model's figure.
    on_other = [
        {**e, "message": {**e["message"], "model": "claude-opus-5-6"}}
        if e.get("type") == "assistant"
        else e
        for e in entries
    ]
    _, _, _, b_both = draft(d_other, entries, others=[on_other])
    assert re.search(
        r"mid-turn samples gave \(1\.22 on Opus 5\.6, and sparkjoy's default of 1\.25 on the "
        r"others\), and never .* across all your sessions \(3 mid-turn samples\)",
        b_both["sections"]["method"],
    )

    # High samples, mean 2.20.
    d_sampled = tmp_path / "sampled"
    d_sampled.mkdir()
    log(d_sampled, sample_events((1.5, 2.0, 2.2, 2.5, 2.8)))
    _, _, _, b_sampled = draft(d_sampled, entries)

    work_row = lambda b: tuple(
        float(v)
        for v in re.findall(
            r'<td class="num">([\d.]+)%</td>',
            re.search(
                r'<tr><td>Work done<span class="hint">[^<]*</span></td>(.*?)</tr>',
                b["sections"]["cost"],
            )[1],
        )
    )
    ran_def, cc_def, _ = work_row(b_default)
    _, cc_few, _ = work_row(b_few)
    ran_smp, cc_smp, _ = work_row(b_sampled)
    # Low samples soften the 400k default's mid-turn penalty; high ones sharpen it.
    assert cc_few > cc_def
    assert cc_smp < cc_def
    assert ran_smp / cc_smp > ran_def / cc_def


def test_prices_a_mid_turn_sample_as_a_question_that_decides_nothing(tmp_path):
    """A turn-end verdict and a sample inside the next turn each cost a question; only the verdict
    is one of sparkjoy's decisions."""
    usage = {
        "input_tokens": 2,
        "cache_read_input_tokens": 300_000,
        "cache_creation_input_tokens": 0,
        "output_tokens": 90,
    }
    log(
        tmp_path,
        [
            logged(
                "10:00:20",
                event="verdict",
                kind="Kept",
                reason="the fix is half done",
                tokens=300_000,
                usage=usage,
                missed=False,
            ),
            logged(
                "10:01:15",
                event="sample",
                kind="Kept",
                reason="mid-fix",
                tokens=310_000,
                usage={**usage, "cache_read_input_tokens": 310_000},
                missed=False,
                turn_id="t2",
                step=0,
                grew=10_000,
                chance=0.01,
            ),
        ],
    )
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "fix the parser"),
            request("10:00:10Z", 290_000, 10_000),
            prompt("10:01:00Z", "go on"),
            request("10:01:10Z", 300_000, 10_000, stop="tool_use"),
            request("10:01:20Z", 310_000, 10_000),
        ],
    )
    prices = "fit.prices(S[0].model, S[0].ttl)"
    assert loaded(
        tmp_path,
        f"[[v.tokens for v in S[0].verdicts], [v.tokens for v in S[0].samples],"
        f" fit.asked(S[0], {prices}).sum() - fit.question(300_000, {prices})"
        f" - fit.question(310_000, {prices})]",
    ) == [[300_000], [310_000], 0]


def test_a_sample_at_a_turn_end_gives_its_turn_a_beta_and_the_turn_line_a_check(
    tmp_path,
):
    """A sample at a turn end below where sparkjoy asks costs a question, gives the turn after it
    the β it logged, and counts toward the turn line, not the mean of mid-turn samples. sparkjoy
    acted on none, so it is no verdict."""
    usage = {
        "input_tokens": 2,
        "cache_read_input_tokens": 200_000,
        "cache_creation_input_tokens": 0,
        "output_tokens": 90,
    }
    log(
        tmp_path,
        [
            logged(
                "10:00:20",
                event="sample",
                kind="Kept",
                reason="the fix is half done",
                tokens=200_000,
                usage=usage,
                missed=False,
                turn_end=True,
                turn_id="t1",
                chance=0.2,
                answer={
                    "beta": 0.7,
                    "compact": False,
                    "reason": "the fix is half done",
                },
            ),
        ],
    )
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "fix the parser"),
            request("10:00:10Z", 190_000, 10_000),
            prompt("10:01:00Z", "go on"),
            request("10:01:10Z", 200_000, 10_000),
            prompt("10:02:00Z", "and then"),
            request("10:02:10Z", 210_000, 10_000),
        ],
    )
    prices = "fit.prices(S[0].model, S[0].ttl)"
    log_dir = f"fit.Path({str(tmp_path / 'plugin-data' / 'log')!r})"
    assert loaded(
        tmp_path,
        f"[[v.tokens for v in S[0].verdicts], [v.tokens for v in S[0].samples],"
        f" [v.tokens for v in S[0].turn_end_samples],"
        f" fit.asked(S[0], {prices}).sum() - fit.question(200_000, {prices}),"
        f" fit.judged_betas(S[0], {{'turn': fit.Line(0.3)}}).tolist(),"
        f" report.beta_lines(fit.every_logged({log_dir}), None)[1]]",
    ) == [[], [], [200_000], 0, [0.3, 0.7, 0.3], {"turn": 1, "mid_turn": 0}]


def test_the_turn_line_counts_a_turn_end_sample_as_one_over_its_chance(tmp_path):
    """sparkjoy samples a turn end with a chance that grows with the tokens its turn added, so the
    turn line counts each sample as one over that chance: two samples at 200k, asked with chances
    of 0.5 and 0.1, count as 1/3 and 5/3, and the line there is 0.7 rather than their mean, 0.5."""
    usage = {
        "input_tokens": 2,
        "cache_read_input_tokens": 200_000,
        "cache_creation_input_tokens": 0,
        "output_tokens": 90,
    }
    log(
        tmp_path,
        [
            logged(
                t,
                event="sample",
                kind="Kept",
                reason="the fix is half done",
                tokens=200_000,
                usage=usage,
                missed=False,
                turn_end=True,
                turn_id=turn,
                chance=chance,
                answer={
                    "beta": beta,
                    "compact": False,
                    "reason": "the fix is half done",
                },
            )
            for t, turn, chance, beta in (
                ("10:00:20", "t1", 0.5, 0.2),
                ("10:01:20", "t2", 0.1, 0.8),
            )
        ],
    )
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "fix the parser"),
            request("10:00:10Z", 190_000, 10_000),
            prompt("10:01:00Z", "go on"),
            request("10:01:10Z", 200_000, 10_000),
        ],
    )
    log_dir = f"fit.Path({str(tmp_path / 'plugin-data' / 'log')!r})"
    assert (
        loaded(
            tmp_path,
            f"round(float(report.beta_lines(fit.every_logged({log_dir}), None)[0]['turn'].at(200_000)), 6)",
        )
        == 0.7
    )


def test_a_check_counts_for_the_model_of_the_turn_before_it_and_a_sample_for_its_own(
    tmp_path,
):
    """The session switched from Opus 5.5 to 5.6 after its first turn: the check at that turn's end
    counts for 5.5, the sample inside the next turn for 5.6, and the sample in a turn whose end was
    never logged, as where the process stopped, for neither."""
    answer = {"beta": 0.7, "compact": False, "reason": "half done"}
    asked = {
        "kind": "Kept",
        "reason": "half done",
        "tokens": 300_000,
        "usage": {
            "input_tokens": 2,
            "cache_read_input_tokens": 300_000,
            "cache_creation_input_tokens": 0,
        },
        "answer": answer,
    }
    sampled = asked | {"interruption": True}
    log(
        tmp_path,
        [
            turn_end("10:00:15", "t1"),
            logged("10:00:20", event="verdict", **asked),
            logged("10:01:20", event="sample", turn_id="t2", **sampled),
            turn_end("10:01:30", "t2", "claude-opus-5-6"),
            logged("10:02:20", event="sample", turn_id="t3", **sampled),
        ],
    )
    for session, model in (("a", "claude-opus-5-5"), ("b", "claude-opus-5-6")):
        transcript(
            tmp_path,
            [
                prompt("10:00:00Z", "fix the parser"),
                request("10:00:10Z", 290_000, 10_000, model=model),
                prompt("10:01:00Z", "go on"),
                request("10:01:10Z", 300_000, 10_000, model=model),
            ],
            session,
        )
    log_dir = f"fit.Path({str(tmp_path / 'plugin-data' / 'log')!r})"
    assert loaded(
        tmp_path,
        f"{{m: n for m, (_, n) in report.by_model("
        f"S, fit.every_logged({log_dir}), report.beta_lines, fit.default_lines()).items()}}",
    ) == {
        "claude-opus-5-5": {"turn": 1, "mid_turn": 0},
        "claude-opus-5-6": {"turn": 0, "mid_turn": 1},
    }


def test_keeps_claude_codes_own_compactions_where_they_ran(tmp_path):
    """Claude Code compacted at 370k mid-turn after sparkjoy had compacted, as its 400k default does
    where sparkjoy can't hold it off. The replay as the session ran keeps that compaction where it
    ran, as it keeps one no one marked, rather than letting the context grow near the full window."""

    def cost(trigger, before=None):
        tmp = tmp_path / trigger
        tmp.mkdir()
        _, summary_json, _, _ = draft(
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
        return summary_json["arms"]["ran"]["usd"]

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
    967k, the end of the context window, where it compacts without sparkjoy, and ended at 978k. The
    replay as it ran keeps the 968k context to the end, and prices each request at the context the
    log gives it."""
    _, summary_json, _, _ = draft(
        tmp_path,
        compacted_then(
            prompt("10:02:00Z", "next, the lexer"),
            request("10:02:10Z", 30_000, 200_000, text=""),
            request("10:03:10Z", 230_000, 400_000, text=""),
            request("10:04:10Z", 630_000, 338_000, text=""),
            request("10:05:10Z", 968_000, 10_000),
        ),
    )
    assert summary_json["arms"]["ran"]["usd"] == pytest.approx(9.87)


def test_models_no_idle_compaction_in_the_session_as_it_ran(tmp_path):
    """An open session sat idle for 70 minutes at 450k on a one-hour cache, and Claude Code logged
    no compaction, as where sparkjoy's idle question holds Claude Code's off. The replay as it ran
    follows the log whether or not the session was open; only the replays without sparkjoy model
    Claude Code compacting an open session's idle context."""

    def replayed(kind):
        tmp = tmp_path / kind
        tmp.mkdir()
        _, summary_json, _, _ = draft(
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
        arms_all = summary_json["arms"]
        return arms_all["ran"]["usd"], arms_all["full"]["usd"]

    (open_ran, open_without), (bg_ran, bg_without) = (
        replayed("interactive"),
        replayed("bg"),
    )
    assert open_ran == bg_ran
    assert open_without != bg_without


def test_logged_idle_keep_refreshes_cache_in_as_ran_replay(tmp_path):
    """An idle check that kept the context at 55 minutes refreshed the 1-hour cache, so a warm
    request arriving 20 minutes later (75 minutes after the earlier turn) is not billed as a cold
    cache rewrite in the as-ran replay, while a logged rewrite still is."""

    def replayed(name, *after_idle):
        tmp = tmp_path / name
        tmp.mkdir()
        _, summary_json, _, _ = draft(
            tmp,
            [
                {**e, "sessionKind": "bg"}
                for e in compacted_then(
                    prompt("10:02:00Z", "next, the lexer"),
                    request("10:02:10Z", 30_000, 420_000),
                    *after_idle,
                )
            ],
        )
        return summary_json["arms"]["ran"]["usd"]

    with_refresh = replayed(
        "refreshed",
        line(
            "10:57:10Z",
            "sparkjoy: Kept at 450k tokens, idle 55 minutes: mid-task",
        ),
        prompt("11:17:00Z", "and the tests"),
        request("11:17:10Z", 450_000, 10_000),
    )
    without_refresh = replayed(
        "cold",
        prompt("11:17:00Z", "and the tests"),
        request("11:17:10Z", 450_000, 10_000),
    )
    logged_rewrite = replayed(
        "rewrote",
        line(
            "10:57:10Z",
            "sparkjoy: Kept at 450k tokens, idle 55 minutes: mid-task",
        ),
        prompt("11:17:00Z", "and the tests"),
        request("11:17:10Z", 30_000, 430_000),
    )
    # Without refresh or when the log shows a rewrite, the 450k suffix pays a ~$3.30 cold write.
    assert without_refresh - with_refresh > 2.5
    assert logged_rewrite - with_refresh > 2.5


def test_cold_pre_send_compaction_pricing_for_pending_and_user(tmp_path):
    """Pre-send compactions (400k default `anywhere` and typed `/compact` after a lapse) price
    their summary input as a cold cache write past P, while warm turn-end and idle compactions
    (including 5-minute idle compactions that finish past TTL and turn-end-only `moments`) do not."""
    # 1. Background session hitting 400k default after a turn end, then sitting past 1h TTL:
    #    no idle compaction runs, so Claude Code's pre-send 400k compaction runs cold; foreground
    #    runs Claude Code's 200k idle compaction warm at 55 min.
    lapsed_rows = compacted_then(
        prompt("10:02:00Z", "start"),
        request("10:02:10Z", 30_000, 150_000),
        request("10:02:20Z", 180_000, 200_000),
        prompt("11:30:00Z", "after lapse"),
        request("11:30:10Z", 30_000, 360_000),
    )
    bg = tmp_path / "bg"
    bg.mkdir()
    _, s_bg, _, _ = draft(bg, [{**e, "sessionKind": "bg"} for e in lapsed_rows])
    fg = tmp_path / "fg"
    fg.mkdir()
    _, s_fg, _, _ = draft(fg, lapsed_rows)
    bg_def = s_bg["arms"]["default"]["usd"]
    fg_def = s_fg["arms"]["default"]["usd"]
    # Cold 380k compaction adds (40 - 1) * (380k - P) * $0.20/M ≈ $2.70 over warm idle compaction.
    assert bg_def - fg_def > 2.2

    # 2. Typed `/compact` after a >1h lapse runs cold, vs. a warm `/compact` 10s after the turn.
    def typed_cost(name, compact_ts):
        d = tmp_path / name
        d.mkdir()
        _, s_typed, _, _ = draft(
            d,
            compacted_then(
                prompt("10:02:00Z", "work"),
                request("10:02:10Z", 30_000, 350_000),
                line(compact_ts, "/compact"),
                boundary(compact_ts),
                compact_summary(compact_ts),
                prompt("11:30:00Z", "resume"),
                request("11:30:10Z", 30_000, 90_000),
            ),
        )
        return s_typed["arms"]["ran"]["usd"]

    cold_typed = typed_cost("typed-cold", "11:29:50Z")
    warm_typed = typed_cost("typed-warm", "10:02:20Z")
    assert cold_typed - warm_typed > 2.2

    # 3. 5-minute cache: sparkjoy idle check at 4m triggers a 60s compaction ending 5m10s after
    #    the last request, and the user returns 53m later. Compaction began warm (4m10s after the
    #    request and right after the idle check), so as-ran must price it warm, not cold.
    def idle_5m(name, idle_at, compact_end):
        d = tmp_path / name
        d.mkdir()
        rows = compacted_then(
            prompt("10:01:50Z", "work"),
            five_minutes(request("10:02:00Z", 30_000, 350_000)),
            *(
                [
                    line(
                        idle_at,
                        "sparkjoy: Compacting at 380k tokens, idle 4 minutes: done",
                    )
                ]
                if idle_at
                else []
            ),
            boundary(compact_end),
            compact_summary(compact_end),
            prompt("10:58:00Z", "resume"),
            five_minutes(request("10:58:10Z", 30_000, 90_000)),
        )
        _, s_5m, _, _ = draft(d, rows)
        return s_5m["arms"]["ran"]["usd"]

    warm_idle_5m = idle_5m("idle-5m-warm", "10:06:00Z", "10:07:10Z")
    cold_idle_5m = idle_5m("idle-5m-cold", None, "10:57:50Z")
    assert cold_idle_5m - warm_idle_5m > 1.0

    # 4. `moments()` turn-end-only policy compacts warm at turn end even when the next request
    #    meets a lapsed/invalidated cache (not idled long enough for `idle_start`), whereas an
    #    any-request policy at the same threshold compacts pre-send (cold).
    mo_dir = tmp_path / "moments"
    mo_dir.mkdir()
    transcript(
        mo_dir,
        [
            prompt("10:02:00Z", "work"),
            request("10:02:10Z", 30_000, 350_000),
            prompt("10:10:00Z", "after invalidation"),
            request(
                "10:10:10Z", 30_000, 360_000
            ),  # >50% write -> s.rewrote (cold, not idled)
        ],
    )
    mo_expr = """(lambda: (
        p := fit.defaults()[0],
        s := S[0],
        c := fit.prices(s.model, s.ttl),
        mo := fit.moments(S, p, c, s.ttl, (fit.BASE,), policies=[(300_000, float("inf")), (300_000, 300_000)]),
        [
            float(mo[300_000, float("inf")][0] * c.read),
            float(mo[300_000, 300_000][0] * c.read),
        ]
    )[-1])()"""
    turn_end_usd, any_req_usd = loaded(mo_dir, mo_expr)
    assert any_req_usd - turn_end_usd > 2.2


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
    _, _, _, bundle = draft(tmp_path, session_with_compactions())
    # A read at $0.20, a one-hour cache write at $8 and output at $20 a million tokens.
    assert (
        "their $10.20 as they ran, counted the same in each"
        in bundle["sections"]["cost"]
    )
    assert '<span class="num">$10</span></summary>' in bundle["sections"]["sessions"]


def test_counts_unpriced_sessions_but_excludes_their_subagent_costs(tmp_path):
    """A session on a model with no price here is left out of the Cost row, so its subagents,
    priced though their model is, stay out of the With subagents row built on it, and its checks
    stay out of the count beside the cost of checks."""
    usage = {
        "input_tokens": 0,
        "cache_read_input_tokens": 1_000_000,
        "output_tokens": 0,
    }
    block = {
        "type": "assistant",
        "timestamp": DAY + "10:00:30Z",
        "isSidechain": True,
        "message": {"model": "claude-opus-5-5", "id": "msg_sub", "usage": usage},
    }
    agent = (
        tmp_path / "projects" / "project" / "other-0" / "subagents" / "agent-a.jsonl"
    )
    agent.parent.mkdir(parents=True)
    agent.write_text(json.dumps(block) + "\n")
    unpriced = session_with_compactions()
    for entry in unpriced:
        if entry["type"] == "assistant":
            entry["message"]["model"] = "unpriced"
    _, facts, _, bundle = draft(tmp_path, session_with_compactions(), others=[unpriced])
    cost = bundle["sections"]["cost"]
    assert "With subagents" not in cost
    assert facts["arms"]["subagents_usd"] == 0
    assert facts["arms"]["priced_sessions"] == 1
    ran = facts["arms"]["ran"]
    assert ran["requests"] == 12
    assert ran["compactions"] == 6
    assert "The same 12 requests" in cost
    assert '6<span class="hint">one every 2 requests' in cost
    # The 7 checks of the priced session, not the 14 of both.
    assert 'Cost of checks, included<span class="hint">7 checks</span>' in cost
    assert '<span class="sub">7 checks,' in bundle["sections"]["glance"]


def test_a_first_run_says_sparkjoy_has_not_checked_and_where_it_starts(tmp_path):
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
    # No costs as the session ran with sparkjoy, which it never did; a simulation of it instead.
    assert summary == [
        "sparkjoy hasn't checked in this session. It checks from 259k at a turn end, or 164k in a "
        "session that sits idle. It reached that. Check that the plugin is enabled. Simulated in "
        "the session it didn't run in, sparkjoy would have been just as efficient as at the full "
        "1M window and just as efficient as at Claude Code's 400k default, by the cost model's "
        "estimate of work done per dollar.",
    ]
    assert 'id="figures"' not in page and 'id="cost"' not in page
    assert 'id="simulation"' in page and "With sparkjoy, simulated" in page
    assert "Here it is replayed as if sparkjoy had been on" in page
    assert "The model's verdicts in this session are unknown" in page
    # With no check and no fitted figures shown, the compactions say nothing of either.
    assert "Each check here ran under" not in page and "fitted below" not in page
    # The return at 12:30 to 240k wrote the whole context again, with no idle question before it.
    assert "with no idle check between" in page


def test_sessions_on_a_200k_window_say_what_happened(tmp_path):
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
        "sparkjoy checked nothing in these 2 sessions, so it cost nothing there. 1 of them "
        "compacted before 200k, at the end of a 200k context window or of a smaller auto-compact "
        "window, and none of them passed 200k. sparkjoy checks from 259k at a turn end, or 164k in "
        "a session that sits idle. To have it act, use a model with a 1M context window, and set "
        "no auto-compact window below where it checks."
    ]
    assert 'id="figures"' not in page
    # The header counts no sessions beside the opening's two.
    assert "0 sessions" not in page


def test_prices_a_model_by_the_name_bedrock_vertex_or_a_gateway_gives_it(tmp_path):
    """Amazon Bedrock, Google Vertex AI and gateways each name a model their own way. The report
    prices a session by the model whose whole id its id holds (a gateway's dotted Opus 5.5, not
    Opus 5), names it by that model, and leaves an alias it can't read unpriced."""
    ids = [
        "us.anthropic.claude-opus-5-5-v1:0",
        "claude-sonnet-5-5@20261101",
        "anthropic/claude-haiku-5-5",
        "arn:aws:bedrock:us-east-1:123456789012:inference-profile/global.anthropic.claude-opus-5-5-v1:0",
        "eu.anthropic.claude-opus-4-8-v1:0",
        "anthropic/claude-opus-5.5",
        "claude-haiku-5.5",
        "claude-opus-5-5-20261101",
        "team-opus",
    ]
    for n, model in enumerate(ids):
        transcript(
            tmp_path,
            [
                prompt("10:00:00Z", "start"),
                request("10:00:10Z", 0, 20_000, model=model),
                prompt("10:01:00Z", "go on"),
                request("10:01:10Z", 20_000, 1_000, model=model),
            ],
            session=f"s{n}",
        )
    assert loaded(
        tmp_path, "[(s.model, fit.session_prices(s) is not None) for s in S]"
    ) == [
        ["claude-opus-5-5", True],
        ["claude-sonnet-5-5", True],
        ["claude-haiku-5-5", True],
        ["claude-opus-5-5", True],
        ["claude-opus-4-8", True],
        ["claude-opus-5-5", True],
        ["claude-haiku-5-5", True],
        ["claude-opus-5-5", True],
        ["team-opus", False],
    ]
    # A Pi session keeps the id as its provider gave it, and the page names the model from that.
    assert loaded(tmp_path, f"[report.model_name(m) for m in {ids!r}]") == [
        "Opus 5.5",
        "Sonnet 5.5",
        "Haiku 5.5",
        "Opus 5.5",
        "Opus 4.8",
        "Opus 5.5",
        "Haiku 5.5",
        "Opus 5.5",
        "team-opus",
    ]


def test_looks_up_the_price_of_a_claude_model_newer_than_its_own_list(tmp_path):
    """A session on a Claude model that PRICES lacks takes models.dev's prices, of the long-context
    tier where the model has one, whatever name its provider gives it. A model that models.dev lacks
    too has no price, nor does any where the list can't be fetched."""
    flat = {"input": 6, "output": 30, "cache_read": 0.3, "cache_write": 7.5}
    tier = {"input": 1, "output": 5, "cache_read": 0.1, "cache_write": 1.25}
    models = {
        "claude-opus-9": {"cost": flat},
        "claude-haiku-9-1": {"cost": {**flat, "tiers": [tier]}},
    }
    listed = tmp_path / "models.json"
    listed.write_text(json.dumps({"anthropic": {"models": models}}))
    ids = [
        "claude-opus-9",
        "us.anthropic.claude-haiku-9-1-v1:0",
        "claude-opus-9-5",
        "claude-opus-5-5",
    ]
    for n, model in enumerate(ids):
        transcript(
            tmp_path,
            [
                prompt("10:00:00Z", "start"),
                request("10:00:10Z", 0, 20_000, model=model),
                prompt("10:01:00Z", "go on"),
                request("10:01:10Z", 20_000, 1_000, model=model),
            ],
            session=f"s{n}",
        )
    rows = "[fit.list_price(s.model) for s in S]"
    at = lambda url: loaded(tmp_path, f"setattr(fit, 'MODELS_DEV', {url!r}) or {rows}")
    known = [4, 20, 5, 8, 0.2]
    assert at(listed.as_uri()) == [
        [6, 30, 7.5, 12, 0.3],
        [1, 5, 1.25, 2, 0.1],
        None,
        known,
    ]
    assert at((tmp_path / "gone.json").as_uri()) == [None, None, None, known]


def test_a_compaction_the_log_says_sparkjoy_never_made_is_claude_codes(tmp_path):
    """sparkjoy's verdict to compact at 961k, which Claude Code refused as a turn had started, then
    Claude Code's own compaction at the end of the window a few seconds later: the log says
    sparkjoy's attempt failed, so its line marks no compaction, and the compaction is Claude
    Code's."""
    log(
        tmp_path,
        [
            # Recorded two seconds after its line, as some refusals are.
            logged("10:00:22", event="compaction", phase="start", tokens=961_000),
            logged(
                "10:00:22",
                event="compaction",
                phase="end",
                error="HooksError: a turn is in flight",
            ),
        ],
    )
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "go"),
            request("10:00:10Z", 900_000, 61_000),
            line("10:00:20Z", "sparkjoy: Compacting at 961k tokens · all done"),
            prompt("10:00:30Z", "one more"),
            request("10:00:40Z", 961_000, 6_000, stop="tool_use"),
            boundary("10:01:00Z", trigger="auto", before=967_000),
            compact_summary("10:01:00Z"),
            request("10:01:10Z", 30_000, 40_000),
        ],
    )
    assert loaded(tmp_path, "[by for _, by, _ in S[0].compactions]") == ["auto"]


def test_drafts_where_a_sandbox_refuses_a_lower_priority_and_a_process_pool(tmp_path):
    """Claude Code's sandbox on macOS refuses `os.nice` and the semaphores a process pool needs,
    so the report reads the transcripts one after another and still drafts."""
    projects = transcript(tmp_path, session_with_compactions())
    code = f"""
import concurrent.futures, os, runpy, sys
def refuse(*args, **kwargs):
    raise PermissionError(1, "Operation not permitted")
os.nice = concurrent.futures.ProcessPoolExecutor = refuse
sys.argv = ["report.py", "--projects", {str(projects)!r}, "--data", {str(tmp_path / "plugin-data")!r},
            "--since", "2026-11-01T00:00Z", "--until", "2026-11-03T00:00Z", "--draft"]
sys.path.insert(0, "model")
runpy.run_path("model/report.py", run_name="__main__")
"""
    run = subprocess.run(
        [
            "uv",
            "run",
            "-q",
            "--with",
            "numpy",
            "--with",
            "markdown-it-py",
            "python",
            "-c",
            code,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=isolated(tmp_path),
    )
    assert run.returncode == 0, run.stderr
    _, facts, _ = split_draft(run.stdout.splitlines()[:-1])
    assert facts["coverage"]["total"] == 1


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
        "sparkjoy hasn't checked in this session. It checks from 259k at a turn end, or 164k in a "
        "session that sits idle. It hasn't reached that yet."
    ]


def test_counts_one_of_a_kind_in_the_singular(tmp_path):
    """One verdict to compact that no compaction followed: the note under the checks counts it in
    the singular."""
    _, page = full(
        tmp_path,
        [
            prompt("10:00:00Z", "fix the parser"),
            request("10:00:10Z", 290_000, 10_000),
            line("10:00:20Z", "sparkjoy: Compacting at 300k tokens: the fix landed"),
            prompt("10:30:00Z", "next"),
            request("10:30:10Z", 290_000, 20_000),
        ],
    )
    assert "1 verdict said to compact and 0 compactions followed" in page


def test_prices_each_session_of_a_window_with_no_compaction(tmp_path):
    """A window with no compaction measures none of the figures a replay takes, so its sessions
    replay at sparkjoy's defaults: each shows what it cost, at $8 a million for its one-hour cache
    writes, rather than a dash and a footer counting it among sessions with no price."""
    _, _, _, bundle = draft(
        tmp_path,
        [
            prompt("10:00:00Z", "start"),
            request("10:00:10Z", 0, 200_000),
            prompt("10:01:00Z", "go on"),
            request("10:01:10Z", 200_000, 1_000),
        ],
    )
    sessions = bundle["sections"]["sessions"]
    assert '<span class="num strong">$2</span>' in sessions
    assert "with a price" not in sessions
    # No replayed line parts from the session as it ran, so no legend names one.
    assert "full 1M window" not in sessions
    # Nor is there a cost comparison, or a figures section with nothing fitted in it.
    assert "cost" not in bundle["sections"] and "figures" not in bundle["sections"]


def test_says_where_sparkjoy_on_with_no_check_starts_checking(tmp_path):
    """sparkjoy on, with no check logged: the opening says where it starts checking and whether
    the session reached that, since one that did and logged nothing points to a fault."""
    start = [logged("10:00:00", event="session.start", settings={"mode": "on"})]
    below = tmp_path / "below"
    log(below, start)
    summary, _ = report(
        below,
        [
            prompt("10:00:00Z", "hello"),
            request("10:00:10Z", 0, 20_000),
            prompt("10:01:00Z", "and again"),
            request("10:01:10Z", 20_000, 1_000),
        ],
    )
    assert summary[0] == (
        "sparkjoy was on in this session and hasn't checked yet. It checks from 259k at a turn "
        "end, or 164k in a session that sits idle. It hasn't reached that yet."
    )
    # On a 200k window, as its log records, a session at 170k that sat idle reached no check.
    narrow = tmp_path / "narrow"
    log(
        narrow,
        start
        + [
            logged(t, event="turn.complete", window=200_000, skipped="window")
            for t in ("10:00:15", "10:01:15")
        ],
    )
    summary, _ = report(
        narrow,
        [
            prompt("10:00:00Z", "hello"),
            request("10:00:10Z", 0, 170_000),
            prompt("12:00:00Z", "back after two hours"),
            request("12:00:10Z", 0, 172_000),
        ],
    )
    assert summary[0] == (
        "sparkjoy was on in this session and hasn't checked yet. It checks from 259k at a turn "
        "end, or 164k in a session that sits idle. It acts only in sessions with a 1M window, and "
        "this one ran in a smaller one."
    )
    above = tmp_path / "above"
    log(above, start)
    summary, _ = report(
        above,
        [
            prompt("10:00:00Z", "hello"),
            request("10:00:10Z", 0, 290_000),
            prompt("10:01:00Z", "and again"),
            request("10:01:10Z", 290_000, 10_000),
        ],
    )
    assert summary[0].endswith(
        "It reached that default start with sparkjoy on. If it should have checked, "
        "`/sparkjoy bug` drafts a report of it."
    )
    # Where the log says why it asked nothing, as a bias of −2 starting checks from 309k does, the
    # opening gives that reason rather than a fault.
    biased = tmp_path / "biased"
    log(
        biased,
        start
        + [
            logged(t, event="turn.complete", tokens=x, skipped="threshold 0")
            for t, x in (("10:00:15", 290_000), ("10:01:15", 300_000))
        ],
    )
    summary, _ = report(
        biased,
        [
            prompt("10:00:00Z", "hello"),
            request("10:00:10Z", 0, 290_000),
            prompt("10:01:00Z", "and again"),
            request("10:01:10Z", 290_000, 10_000),
        ],
    )
    assert summary[0].endswith(
        "It reached that default start with sparkjoy on, and its log gives why it didn't check: "
        "the context was below where its figures and bias toward compacting start checks."
    )
    # Every turn end below the start logs "threshold 0" too, so only those past it give the
    # reason: one where sparkjoy asked at 300k and no verdict came points to a fault.
    asked = tmp_path / "asked"
    log(
        asked,
        [
            *start,
            logged(
                "10:00:15", event="turn.complete", tokens=20_000, skipped="threshold 0"
            ),
            logged("10:01:15", event="turn.complete", tokens=300_000, skipped=None),
        ],
    )
    summary, _ = report(
        asked,
        [
            prompt("10:00:00Z", "hello"),
            request("10:00:10Z", 0, 20_000),
            prompt("10:01:00Z", "and again"),
            request("10:01:10Z", 20_000, 280_000),
        ],
    )
    assert summary[0].endswith(
        "It reached that default start with sparkjoy on, where sparkjoy asked and no verdict "
        "came, which points to a fault: `/sparkjoy bug` drafts a report of it."
    )
    # On at 20k and off at 300k: only the turn end past the start gives the reason.
    turned_off = tmp_path / "turned-off"
    log(
        turned_off,
        [
            *start,
            logged(
                "10:00:15", event="turn.complete", tokens=20_000, skipped="threshold 0"
            ),
            logged("10:01:15", event="turn.complete", tokens=300_000, skipped="off"),
        ],
    )
    summary, _ = report(
        turned_off,
        [
            prompt("10:00:00Z", "hello"),
            request("10:00:10Z", 0, 20_000),
            prompt("10:01:00Z", "and again"),
            request("10:01:10Z", 20_000, 280_000),
        ],
    )
    assert summary[0].endswith(
        "It reached that default start with sparkjoy on, and its log gives why it didn't check: "
        "sparkjoy was off."
    )


def test_a_thin_window_compares_no_costs(tmp_path):
    """One compaction of sparkjoy's is too few to compare costs, as the opening says, so the
    default page holds no cost comparison anywhere: no cost table, no β estimates, bias or
    fitted figures, and a session list with each session's cost as it ran and no other column."""
    log(tmp_path, [logged("10:00:00", event="session.start", settings={"mode": "on"})])
    summary, summary_json, md, bundle = draft(
        tmp_path,
        compacted_then(
            prompt("10:02:00Z", "next"), request("10:02:10Z", 30_000, 90_000)
        ),
        "--figures",
    )
    assert summary_json["thin_data"] is True
    assert "The report compares costs once sparkjoy has compacted" in summary[0]
    assert re.findall(r"\{\{(\w+)\}\}", md) == ["sessions", "compactions"]
    sessions = bundle["sections"]["sessions"]
    assert '<div class="list one-arm">' in sessions
    assert 'data-sort="default"' not in sessions and 'data-sort="full"' not in sessions
    assert "data-default=" not in sessions and "data-full=" not in sessions
    assert 'data-sort="ran">As run</button>' in sessions
    # Where sparkjoy checks is its default alone: the page has no fitted figures to point to.
    assert "fitted" not in bundle["sections"]["compactions"]


def test_sparkjoy_off_says_how_to_turn_it_on(tmp_path):
    log(
        tmp_path,
        [
            logged("10:00:00", event="session.start", settings={"mode": "off"}),
            logged("10:00:15", event="turn.complete", skipped="off"),
        ],
    )
    summary, page = report(
        tmp_path,
        [
            prompt("10:00:00Z", "hello"),
            request("10:00:10Z", 0, 20_000),
            prompt("10:01:00Z", "and again"),
            request("10:01:10Z", 20_000, 1_000),
        ],
    )
    assert (
        summary[0]
        == "sparkjoy was off in this session. `/sparkjoy on` turns it back on."
    )
    assert 'data-sort="ran">As run</button>' in page


def test_a_context_smaller_than_the_shared_prefix_costs_nothing_negative(tmp_path):
    """Sixteen short turns an hour and five minutes apart, each finding the cache expired, on a
    context of 20k, smaller than the 33k of system prompt and tools the replay takes to stay cached
    across sessions: no request is written back at less than nothing. The page compares no costs
    here, so the session's cost is what its log records: each request writing 20k to 27.5k at $8
    a million, with 500 tokens of output at $20, about $3.20."""
    _, summary_json, _, bundle = draft(
        tmp_path,
        [
            e
            for i in range(16)
            for e in (
                prompt(f"{i:02d}:{5 * (i % 12):02d}:00Z", "next"),
                request(f"{i:02d}:{5 * (i % 12):02d}:10Z", 0, 20_000 + 500 * i),
            )
        ],
    )
    assert '<span class="num strong">$3</span>' in bundle["sections"]["sessions"]
    # The facts the draft prints, which the skill's agent answers from, give the same figure.
    top = summary_json["top_sessions"][0]
    assert top["ran_usd"] == 3.2 and top["default_usd"] is None
    paid = loaded(
        tmp_path,
        "[float(x) for r in report.replayed(S, fit.defaults()[0])[1] "
        "for arm in (r.ran, r.default, r.full) for x in arm.paid]",
    )
    assert min(paid) >= 0


def test_compactions_no_session_went_on_after_say_so(tmp_path):
    """Five sessions, each ending as sparkjoy compacted it: enough compactions in enough sessions,
    but no request after any of them to replay, which is what the comparison waits for."""

    def ended(n):
        return [
            prompt("10:00:00Z", "start"),
            request("10:00:10Z", 0, 200_000),
            prompt("10:01:00Z", "fix the parser"),
            request("10:01:10Z", 200_000, 100_000),
            line("10:01:20Z", "sparkjoy: Compacting at 300k tokens: the fix landed"),
            boundary("10:01:59Z"),
            compact_summary("10:01:59Z"),
        ]

    summary, _ = report(tmp_path, ended(0), others=[ended(n) for n in range(1, 5)])
    assert summary[0].endswith(
        "The report compares costs once a session goes on after one of sparkjoy's compactions, "
        "and none of these did."
    )


def test_prices_each_cache_write_at_its_own_lifetime_as_logged(tmp_path):
    """Two writes of 500k, one to the five-minute cache at $5 a million and one to the one-hour
    cache at $8, cost $6.50 as logged, with $0.02 of output: not $5 or $8 for both."""
    _, summary_json, _, bundle = draft(
        tmp_path,
        [
            prompt("10:00:00Z", "start"),
            five_minutes(request("10:00:10Z", 0, 500_000)),
            prompt("10:01:00Z", "go on"),
            request("10:01:10Z", 0, 500_000),
        ],
    )
    assert summary_json["top_sessions"][0]["ran_usd"] == 6.52
    assert '<span class="num strong">$7</span>' in bundle["sections"]["sessions"]
    # A write the log doesn't split by lifetime, as some providers and releases before 2.1.326
    # log it, counts as a one-hour one: $8 for the two, with the output.
    unsplit = tmp_path / "unsplit"
    unsplit.mkdir()
    bare = [request("10:00:10Z", 0, 500_000), request("10:01:10Z", 0, 500_000)]
    for r in bare:
        del r["message"]["usage"]["cache_creation"]
    _, unsplit_json, _, _ = draft(
        unsplit,
        [prompt("10:00:00Z", "start"), bare[0], prompt("10:01:00Z", "go on"), bare[1]],
    )
    assert unsplit_json["top_sessions"][0]["ran_usd"] == 8.02


def test_saves_the_figures_the_question_uses(tmp_path):
    # In sparkjoy's data folder, where the plugin reads them, which the report makes.
    figures = tmp_path / "plugin-data" / "figures.json"
    summary, page = full(tmp_path, session_with_compactions(), "--figures")
    # K is the median first request after the three compactions, 240k, 225k and 120k, as no turn is long
    # enough to measure what they read again; P what those requests read from the cache; SUMMARY the
    # 4,000-character summary at 0.54 output tokens a character. Every request ends its turn. Of the
    # five requests after the first, the one at 12:30 came more than an hour after the one before,
    # past the cache's lifetime, so READ is a read blended with a write to the hour-long cache, 40
    # reads on Opus 5.5, at one request in five. The request at 15:00 also came after an hour, but as
    # the first after a compaction, whose cache write the compaction's cost already counts.
    # G is the 150k the context grew from 300k to 450k, the one request the fit counts growth at.
    # Every request outputs 500 tokens and reads 2 uncached, and an uncached input token costs 20
    # reads on Opus 5.5, where a read costs $0.20 a million. LAPSED is 1 and ENDED 0, since each turn
    # end from K that sat idle long enough for an idle question, at 10:05 and 12:30, was followed by
    # a request two and a half hours later, past the hour the question would have refreshed the cache
    # for; before shrinkage, compacting an idle session can first be worthwhile from 231k.
    # Each measured figure is blended with sparkjoy's default using prior weight 5:
    # `(n * measured + 5 * default) / (n + 5)` with n = 3 compactions/summaries for K, P and SUMMARY,
    # n = 1 session for G, OUT, IN and READ, and n = 2 settled idle pauses for LAPSED and ENDED.
    # List prices stay exact.
    defaults = json.loads((ROOT / "docs/figures.json").read_text())["fit"]["parameters"]
    blend = lambda raw, key, n: (n * raw + 5 * defaults[key]["value"]) / (n + 5)
    assert json.loads(figures.read_text()) == pytest.approx(
        {
            "K": blend(225_002, "K", 3),
            "P": blend(30_000, "P", 3),
            "SUMMARY": blend(2_160, "N", 3),
            "G": blend(150_000, "g", 1),
            "OUT": blend(500, "out", 1),
            "IN": blend(2, "inp", 1),
            "READ": blend(1 + 39 / 5, "h", 1),
            "INPUT": 20,
            "WRITE": 40,
            "OUTPUT": 100,
            "PRICE": 0.2e-6,
            "LAPSED": blend(1, "idle_lapsed", 2),
            "ENDED": blend(0, "idle_ended", 2),
        }
    )
    assert summary[-1] == (
        "Saved figures fitted to these sessions: sparkjoy now checks from 539k at turn ends "
        "(default 259k) and 208k in idle sessions (default 164k)."
    )
    # Thresholds and parameters show sparkjoy's default beside the measured and blended values.
    assert (
        '<tr><td>At turn ends, from</td><td class="num">259k</td><td class="num">539k</td>'
        in page
    )
    assert (
        "counts as much as 5 of the compactions, summaries, sessions or idle pauses the figure "
        "was measured from" in page
    )
    assert (
        '<tr><td>Context after a compaction <span class="small">(K)</span></td>'
        '<td class="num">139k</td>'
        '<td class="num">225k<span class="hint">3 compactions</span></td>'
        '<td class="num">171k<span class="hint">38% yours</span></td>' in page
    )
    assert "Saved: from the next turn end, sparkjoy checks from these sizes" in page


def test_keeps_to_sparkjoys_data_folder_whatever_plugins_shell_it_runs_in(tmp_path):
    # A session's shell can hold another plugin's $CLAUDE_PLUGIN_DATA; without --data, the figures go
    # to the folder Claude Code gives sparkjoy.
    config, other = tmp_path / "config", tmp_path / "other-plugin"
    report(
        tmp_path,
        session_with_compactions(),
        "--figures",
        env={"CLAUDE_CONFIG_DIR": str(config), "CLAUDE_PLUGIN_DATA": str(other)},
    )
    assert (config / "plugins/data/sparkjoy-sparkjoy/figures.json").exists()
    assert not other.exists()


def test_refuses_a_second_data_folder(tmp_path):
    # The report's skill pre-approves a command that names sparkjoy's data folder first.
    run = subprocess.run(
        [
            "uv",
            "run",
            "--script",
            "--locked",
            ROOT / "model/report.py",
            "--data",
            tmp_path / "plugin-data",
            "--figures",
            "--data",
            tmp_path / "elsewhere",
        ],
        capture_output=True,
        text=True,
        env=isolated(tmp_path),
    )
    assert run.returncode != 0 and "--data names one folder" in run.stderr


def test_saves_no_figures_without_compactions(tmp_path):
    figures = tmp_path / "plugin-data" / "figures.json"
    summary, page = report(
        tmp_path,
        [prompt("10:00:00Z", "hello"), request("10:00:10Z", 0, 20_000)],
        "--figures",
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
    (tmp_path / "plugin-data").write_text("")  # a file where the data folder would go
    summary, page = full(tmp_path, session_with_compactions(), "--figures")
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
        "2 checks: 2 to compact; 2 compactions by sparkjoy; 1 of 2 missed the "
        "prompt cache, 0 while other sessions lost their cache too."
    )
    assert '<td class="num">30k of 230k</td>' in page
    assert '<tr><td>sparkjoy, at a turn end</td><td class="num">2</td>' in page
    # Neither question recorded a turn-end β threshold, so there is nothing to recount at another bias.
    assert 'id="compact-bias"' not in page


# The figures sparkjoy's question uses by default, `AUTHOR` in hooks/decision.ts, with which the
# threshold at 400k is 13 at a bias of -2, 19 at -1, 25 at 0, 32 at 1 and 39 at 2.
AUTHOR = {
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
    """Three turn-end questions at 400k under a bias of 1, which stated a β threshold of 0.58:
    the model compacted at β of 0.48 and 0.55 and kept at 1.2. Below a bias of 0 the threshold falls
    under 0.48, so neither compacts; at 0 (0.53) it falls between them; from 1 both do, while 1.2
    stays kept at every bias. The recount leaves out a verdict the conversation moved on from, an
    idle verdict (which carries idle_minutes), an answer with no β, and a verdict whose record
    gives no bias."""

    def verdict(time, beta, compact, kind=None, beta_threshold=0.58, **extra):
        return logged(
            time,
            event="verdict",
            kind=kind or ("Compacting" if compact else "Kept"),
            reason="why",
            tokens=400_000,
            figures=AUTHOR,
            beta_threshold=beta_threshold,
            window=1_000_000,
            compact_bias=1,
            answer={
                "beta": beta,
                "compact": compact,
                "reason": "why",
            },
            **extra,
        )

    log(
        tmp_path,
        [
            verdict("10:00:59", 0.48, True),
            verdict("11:00:59", 0.55, True),
            verdict("12:00:59", 1.2, False),
            verdict("12:30:59", 0.1, True, kind="Dropped the verdict"),
            verdict("12:35:59", 0.1, True, idle_minutes=55, beta_threshold=0.86),
            {
                **verdict("12:40:59", 0.1, True),
                "answer": {"compact": True, "reason": "why"},
            },
            {
                k: v
                for k, v in verdict("12:50:59", 0.1, True).items()
                if k != "compact_bias"
            },
        ],
    )
    _, page = full(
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
    section = page.split('id="compact-bias"')[1].split("</section>")[0]
    rows = re.findall(
        r'<tr><td>(?:<b>)?([^<]*)(?:</b>)?</td><td class="num">(?:<b>)?([^<]*)(?:</b>)?</td>'
        r'<td class="num">(?:<b>)?(\d+) of 3',
        section,
    )
    assert rows == [
        ("−2", "309k", "0"),
        ("−1", "282k", "0"),
        ("0", "259k", "1"),
        ("1 (last used)", "240k", "2"),
        ("2", "224k", "2"),
    ]
    assert "<td><b>1 (last used)</b></td>" in section
    assert "the model went against that rule at 0 of the 3 turn ends" in section
    # The chart draws the β threshold from where the table says each bias starts asking, at -2, 0
    # and 2, and at the bias last used, which it draws heavier, and a dot for each group of answers,
    # sized by their count.
    assert sorted(
        re.findall(r"<title>(\d+ to \w+), around (\w+) and β ([\d.]+)</title>", section)
    ) == [
        ("1 to compact", "400k", "0.48"),
        ("1 to compact", "400k", "0.55"),
        ("1 to keep", "400k", "1.20"),
    ]
    assert re.findall(
        r'<polyline class="iso( mine)?" points="[^"]*"><title>([^<]*)</title>', section
    ) == [
        ("", "bias −2: checks from 309k"),
        ("", "bias 0: checks from 259k"),
        (" mine", "bias 1, last used: checks from 240k"),
        ("", "bias 2: checks from 224k"),
    ]


def test_bias_chart_draws_each_answer_against_its_threshold_apart(tmp_path):
    """Of three turn ends, the model kept one below the threshold its check stated and compacted
    another at it. Each has a dot of its own naming both numbers and the reason, and the third,
    which followed its threshold, stays among the grouped ones."""

    def answered(hour, kind, beta, reason):
        return logged(
            f"{hour}:00:59",
            event="verdict",
            kind=kind,
            reason=reason,
            tokens=400_000,
            figures=AUTHOR,
            beta_threshold=0.53,
            window=1_000_000,
            compact_bias=0,
            answer={"beta": beta, "compact": kind == "Compacting", "reason": reason},
        )

    log(
        tmp_path,
        [
            answered("10", "Kept", 0.3, "a <fix> is half done"),
            answered("11", "Compacting", 0.53, "the fix landed"),
            answered("12", "Kept", 1.1, "live work"),
        ],
    )
    _, page = full(
        tmp_path,
        [
            entry
            for hour in ("10", "11", "12")
            for entry in (
                prompt(f"{hour}:00:00Z", "go on"),
                request(f"{hour}:00:10Z", 30_000, 370_000),
            )
        ],
    )
    section = page.split('id="compact-bias"')[1].split("</section>")[0]
    assert re.findall(
        r'<circle class="pt against"[^>]*><title>([^<]*)</title>', section
    ) == [
        "Compacted at 400k, though its β of 0.53 wasn't below the threshold of 0.53: the fix landed",
        "Kept at 400k, though its β of 0.30 was below the threshold of 0.53: a &lt;fix&gt; is half done",
    ]
    assert re.findall(r'<circle class="group (\w+)"', section) == ["keep"]
    assert "went against the threshold it was told: 2" in section
    assert "went against that rule at 2 of the 3 turn ends" in section


def test_bias_chart_handles_negative_beta(tmp_path):
    """Negative β verdicts stay inside the bias chart's y-axis."""
    log(
        tmp_path,
        [
            logged(
                "10:00:59",
                event="verdict",
                kind="Compacting",
                reason="unrelated history hurts new task",
                tokens=400_000,
                figures=AUTHOR,
                beta_threshold=0.53,
                window=1_000_000,
                compact_bias=0,
                answer={
                    "beta": -0.3,
                    "compact": True,
                    "reason": "unrelated history hurts new task",
                },
            ),
            logged(
                "11:00:59",
                event="verdict",
                kind="Kept",
                reason="live work",
                tokens=400_000,
                figures=AUTHOR,
                beta_threshold=0.53,
                window=1_000_000,
                compact_bias=0,
                answer={"beta": 1.1, "compact": False, "reason": "live work"},
            ),
        ],
    )
    _, page = full(
        tmp_path,
        [
            prompt("10:00:00Z", "start new task"),
            request("10:00:10Z", 30_000, 370_000),
            prompt("11:00:00Z", "continue"),
            request("11:00:10Z", 30_000, 370_000),
        ],
    )
    section = page.split('id="compact-bias"')[1].split("</section>")[0]
    assert ">−0.5<" in section
    assert 'class="ref"' in section
    assert "β −0.3" in section
    cys = [
        float(v)
        for v in re.findall(
            r'<circle class="group \w+" cx="[^"]*" cy="([^"]*)"', section
        )
    ]
    assert len(cys) == 2
    assert all(26.0 <= cy <= 294.0 for cy in cys)


def test_a_verdict_whose_record_was_never_written_keeps_its_line(tmp_path):
    """A session whose log records the first and last of three verdicts to keep at turn ends, then
    one in the idle session after them: the middle one's record was lost, as when its process exited
    with the write still queued. All four count, the recorded ones as their records give them, and
    the middle one shows what its line said. The mix-of-work summary comes from the β recorded at
    the two turn ends; the idle question's β is left out."""
    log(
        tmp_path,
        [
            logged(
                "10:00:59",
                event="verdict",
                kind="Kept",
                reason="as recorded first",
                tokens=301_000,
                answer={"beta": 0.2, "compact": False, "reason": "as recorded first"},
            ),
            logged(
                "12:00:59",
                event="verdict",
                kind="Kept",
                reason="as recorded last",
                tokens=301_000,
                answer={"beta": 1.5, "compact": False, "reason": "as recorded last"},
            ),
            logged(
                "13:00:59",
                event="verdict",
                kind="Kept",
                reason="as recorded idle",
                tokens=301_000,
                idle_minutes=55,
                beta_threshold=0.77,
                answer={"beta": 3, "compact": False, "reason": "as recorded idle"},
            ),
        ],
    )
    summary, page = full(
        tmp_path,
        [
            prompt("10:00:00Z", "fix the parser"),
            request("10:00:10Z", 290_000, 10_000),
            line("10:00:59Z", "sparkjoy: Kept at 300k tokens · as the line said first"),
            prompt("11:00:00Z", "go on"),
            request("11:00:10Z", 290_000, 10_000),
            line(
                "11:00:59Z",
                "sparkjoy: Kept at 300k tokens · the fix is half done · value of context 0.40 > 0.17 threshold",
            ),
            prompt("12:00:00Z", "and on"),
            request("12:00:10Z", 290_000, 10_000),
            line("12:00:59Z", "sparkjoy: Kept at 300k tokens · as the line said last"),
        ],
    )
    assert summary[-1] == "4 checks: 4 to keep; 0 compactions by sparkjoy."
    assert "the fix is half done · value of context 0.40 &gt; 0.17 threshold" in page
    assert (
        'as recorded idle <span class="small">· value of context 3.00 &gt; 0.77 threshold</span>'
        in page
    )
    assert "as recorded first" in page and "as recorded last" in page
    assert "as the line said" not in page
    mix = page.split('<section id="mix-of-work">')[1].split("</section>")[0]
    assert "At 2 turn ends in 1 session," in mix
    assert (
        "At these turn ends, β averaged 0.85, with a median of 0.85, and 50% were above 1."
        in mix
    )
    assert "from contexts of 301k" in mix


def test_prices_claude_codes_compaction_after_a_last_request_that_ended_no_turn(
    tmp_path,
):
    """Claude Code compacted at 370k mid-turn, after the session's last request, and nothing came
    after. The replay as the session ran prices that compaction's summary, as it does sparkjoy's
    after a last turn end, so the session costs more as it ran than the same session without it."""

    mid_turn = request("10:03:10Z", 230_000, 140_000, text="")
    mid_turn["message"]["stop_reason"] = "tool_use"

    def cost(*after):
        tmp = tmp_path / str(len(after))
        tmp.mkdir()
        _, summary_json, _, _ = draft(
            tmp,
            compacted_then(
                prompt("10:02:00Z", "next, the lexer"),
                request("10:02:10Z", 30_000, 200_000),
                prompt("10:03:00Z", "and the printer"),
                mid_turn,
                *after,
            ),
        )
        return summary_json["arms"]["ran"]["usd"]

    assert (
        cost(boundary("10:04:00Z", "auto", 370_000), compact_summary("10:04:00Z"))
        > cost()
    )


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
    assert summary[-1] == (
        "Saved the figures fitted to these sessions; sparkjoy keeps its defaults for those they "
        "couldn't measure: tokens a request adds to the context."
    )


def loaded(tmp_path, expr):
    """The value of `expr` over `S`, the sessions `transcript` wrote under `tmp_path` as fit.load
    reads them from 1 to 3 November, in order of their ids, with model/fit.py and model/report.py
    imported and sparkjoy's data folder in `tmp_path`."""
    code = f"""
import json, sys
from datetime import datetime
from types import SimpleNamespace
sys.path.insert(0, "model")
import fit, report
S = fit.load(
    fit.Path({str(tmp_path / "projects")!r}),
    datetime.fromisoformat("2026-11-01T00:00+00:00"),
    datetime.fromisoformat("2026-11-03T00:00+00:00"),
    fit.Path({str(tmp_path / "plugin-data")!r}),
)
S = sorted(S, key=lambda s: s.path.stem)
print(json.dumps(fit.jsonable({expr})))
"""
    run = subprocess.run(
        ["uv", "run", "-q", "--with", "numpy", "python", "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=isolated(tmp_path),
        check=True,
    )
    return json.loads(run.stdout)


def dated(entry, day):
    """`entry` on `day` rather than DAY: "2026-11-03" is past the window `loaded` reads, and
    "2026-10-31" before it."""
    return {**entry, "timestamp": entry["timestamp"].replace(DAY, day + "T")}


def five_minutes(entry):
    """`entry`, a request, with its cache write at the five-minute lifetime."""
    usage = entry["message"]["usage"]
    usage["cache_creation"] = {
        "ephemeral_5m_input_tokens": usage["cache_creation_input_tokens"]
    }
    return entry


def test_idle_returns_count_the_turn_ends_where_sparkjoy_sets_its_idle_timer(tmp_path):
    """sparkjoy sets the idle question's timer after a turn whose last request read the idle start
    or more and whose requests wrote to the cache at one lifetime, as hooks/register.ts reads them,
    and the user's next prompt cancels it. Only the first turn counts: its last request wrote
    nothing, and its user returned three hours later, after the cache the question refreshed had
    lapsed. The second's last request read less than the start, though its reply takes the context
    past it. The third wrote at both lifetimes. The fourth's context is small. The last ends the
    window, and its user typed 54 minutes later, before the question, though the request came after
    the window, 65 minutes after the turn end."""
    tool_use = request("10:00:10Z", 150_000, 10_000)
    tool_use["message"]["stop_reason"] = "tool_use"
    both = request("13:56:10Z", 160_000, 5_000)
    both["message"]["stop_reason"] = "tool_use"
    five = request("13:56:20Z", 165_000, 5_000)
    five["message"]["usage"]["cache_creation"] = {"ephemeral_5m_input_tokens": 5_000}
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "go on"),
            tool_use,
            request("10:00:20Z", 160_000, 0),
            prompt("13:00:00Z", "next"),
            request("13:00:10Z", 140_000, 5_000, output=10_000),
            prompt("13:56:00Z", "and on"),
            both,
            five,
            prompt("17:00:00Z", "later"),
            request("17:00:10Z", 10_000, 1_000),
            prompt("22:59:00Z", "last"),
            request("23:00:00Z", 180_000, 1_000),
            prompt("23:54:00Z", "back"),
            dated(request("00:05:10Z", 185_000, 1_000), "2026-11-03"),
        ],
    )
    assert loaded(tmp_path, "fit.idle_returns(S, 3600, 150_000)") == {
        "turn_ends": 1,
        "within": 0.0,
        "after": 1.0,
        "never": 0.0,
    }


def test_idle_returns_start_a_turn_at_its_prompt_and_end_the_idle_at_the_next_request(
    tmp_path,
):
    """A turn starts at its prompt, as the hook's turns do, even where the turn before it was
    interrupted mid-tool call and never ended. Here the interrupted turn wrote at an hour and the
    next turn at five minutes alone; that turn's user returned three hours later, so it counts. In
    the other session, ten minutes after its last turn in the window, a request came with no prompt
    before it. That ended the idle before the question would have come, though the user's next
    prompt came only the next noon."""
    tool_use = request("10:00:10Z", 0, 150_000)
    tool_use["message"]["stop_reason"] = "tool_use"
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "edit it"),
            tool_use,
            prompt("10:01:00Z", "no, this instead"),
            five_minutes(request("10:01:10Z", 160_000, 5_000)),
            prompt("13:00:00Z", "next"),
            request("13:00:10Z", 10_000, 1_000),
        ],
        session="aborted",
    )
    transcript(
        tmp_path,
        [
            prompt("23:00:00Z", "start"),
            request("23:00:10Z", 0, 10_000),
            prompt("23:49:00Z", "go on"),
            request("23:50:00Z", 10_000, 170_000),
            dated(request("00:00:10Z", 180_000, 1_000), "2026-11-03"),
            dated(prompt("12:00:00Z", "back"), "2026-11-03"),
        ],
        session="notified",
    )
    assert loaded(tmp_path, "fit.idle_returns(S, 3600, 150_000)") == {
        "turn_ends": 1,
        "within": 0.0,
        "after": 1.0,
        "never": 0.0,
    }


def test_idle_returns_leave_out_questions_sparkjoy_could_not_ask(tmp_path):
    """Of four sessions whose users all returned hours after a turn end from the idle start, only
    the one whose last reply in the window ran past the window's end counts: the rest of that reply
    is no return. sparkjoy logged the end of the first session a minute after each of its turn ends,
    which stopped its timer, though the user returned to the first and never to the second. The second's turn began before the window, which leaves its cache writes
    unknown. In the third, the body of a skill the turn loaded, logged as a user line, is part of
    the turn, which wrote at both lifetimes."""
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "start"),
            request("10:00:10Z", 0, 10_000),
            prompt("10:01:00Z", "go on"),
            request("10:01:10Z", 10_000, 161_000),
            prompt("13:00:00Z", "back"),
            request("13:00:10Z", 171_000, 1_000),
        ],
        session="a-exited",
    )
    log(
        tmp_path,
        [
            logged("10:02:10", event="session.end", reason="stop"),
            logged("13:01:10", event="session.end", reason="stop"),
        ],
        "a-exited",
    )
    tool_use = request("23:59:50Z", 0, 150_000)
    tool_use["message"]["stop_reason"] = "tool_use"
    transcript(
        tmp_path,
        [
            dated(prompt("23:59:00Z", "start"), "2026-10-31"),
            dated(tool_use, "2026-10-31"),
            dated(five_minutes(request("00:00:10Z", 150_000, 16_000)), "2026-11-01"),
            dated(prompt("03:00:00Z", "back"), "2026-11-01"),
            dated(request("03:00:10Z", 10_000, 1_000), "2026-11-01"),
        ],
        session="b-before",
    )
    skill = request("10:00:10Z", 0, 150_000)
    skill["message"]["stop_reason"] = "tool_use"
    body = prompt("10:00:20Z", "Base directory for this skill: ...")
    body["turnCompanion"] = True
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "start"),
            skill,
            body,
            five_minutes(request("10:00:30Z", 150_000, 16_000)),
            prompt("13:00:00Z", "back"),
            request("13:00:10Z", 10_000, 1_000),
        ],
        session="c-skill",
    )
    last = request("23:59:59Z", 10_000, 170_000)
    transcript(
        tmp_path,
        [
            prompt("23:00:00Z", "start"),
            request("23:00:10Z", 0, 10_000),
            prompt("23:59:00Z", "go on"),
            last,
            dated({**last, "timestamp": DAY + "00:00:01Z"}, "2026-11-03"),
            dated(prompt("02:00:00Z", "back"), "2026-11-03"),
            dated(request("02:00:10Z", 180_000, 1_000), "2026-11-03"),
        ],
        session="d-straddled",
    )
    assert loaded(tmp_path, "fit.idle_returns(S, 3600, 150_000)") == {
        "turn_ends": 1,
        "within": 0.0,
        "after": 1.0,
        "never": 0.0,
    }


def test_the_report_finds_an_idle_question_at_its_own_turns_wait(tmp_path):
    """sparkjoy would have asked in the first two sessions, none of which reach where it asks at turn
    ends. In the first, which caches for an hour, a turn that wrote at five minutes sat idle ten
    minutes, past that lifetime's wait. In the second, the user came back to its last turn in the
    window two hours later. In the third, the user came back as late, but to a turn ten minutes
    before the window's end, so the question would have come after it. The fourth's last reply,
    from where sparkjoy asks at turn ends, finished after the window's end."""
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "start"),
            request("10:00:10Z", 0, 200_000),
            prompt("10:01:00Z", "go on"),
            five_minutes(request("10:01:10Z", 200_000, 5_000)),
            prompt("10:11:00Z", "and on"),
            request("10:11:10Z", 10_000, 1_000),
        ],
        session="a",
    )
    transcript(
        tmp_path,
        [
            prompt("22:00:00Z", "start"),
            request("22:00:10Z", 0, 10_000),
            prompt("23:00:00Z", "go on"),
            request("23:00:10Z", 10_000, 170_000),
            dated(prompt("01:00:00Z", "back"), "2026-11-03"),
            dated(request("01:00:10Z", 180_000, 1_000), "2026-11-03"),
        ],
        session="b",
    )
    transcript(
        tmp_path,
        [
            prompt("22:00:00Z", "start"),
            request("22:00:10Z", 0, 10_000),
            prompt("23:49:00Z", "go on"),
            request("23:50:00Z", 10_000, 170_000),
            dated(prompt("01:50:00Z", "back"), "2026-11-03"),
            dated(request("01:50:10Z", 180_000, 1_000), "2026-11-03"),
        ],
        session="c",
    )
    streamed = request("23:59:50Z", 10_000, 290_000)
    transcript(
        tmp_path,
        [
            prompt("22:00:00Z", "start"),
            request("22:00:10Z", 0, 10_000),
            prompt("23:59:00Z", "go on"),
            streamed,
            dated({**streamed, "timestamp": DAY + "00:00:05Z"}, "2026-11-03"),
        ],
        session="d",
    )
    assert loaded(tmp_path, "[report.reached(s) for s in S]") == [
        True,
        True,
        False,
        False,
    ]


def test_a_reply_past_the_window_s_end_keeps_only_its_finish_time_from_there(tmp_path):
    """The last reply in the window streamed 10 tokens before the window's end, and 800 with the
    end of its turn 15 seconds after it, which the next window counts. This one counts the 10
    tokens and no turn end, and takes the reply to have finished after the window's end."""
    early = request("23:59:50Z", 10_000, 170_000, output=10)
    early["message"]["stop_reason"] = None
    late = dated(request("00:00:05Z", 10_000, 170_000, output=800), "2026-11-03")
    late["message"]["id"] = early["message"]["id"]
    transcript(
        tmp_path,
        [
            prompt("20:00:00Z", "start"),
            request("20:00:10Z", 0, 10_000),
            prompt("23:59:00Z", "go on"),
            early,
            late,
        ],
    )
    assert loaded(
        tmp_path, "[(s.out[-1], s.end[-1], s.done[-1] - s.t[-1]) for s in S]"
    ) == [[10, False, 15]]


def test_the_replay_charges_no_compaction_due_after_the_window(tmp_path):
    """Each session ends on a turn of 180k, and its user never returns. A replay that compacts at
    turn ends from 170k, or in idle sessions from 150k, charges what compacting after that turn
    costs where it would come in the window. It would come in the first, whose turn ended two hours
    before the window's end. In the second, whose turn ended ten minutes before it, only a turn end's
    would. In the third, whose last reply finished after the window's end, neither would."""
    for session, start in (("early", "21:59"), ("late", "23:49")):
        transcript(
            tmp_path,
            [
                prompt("20:00:00Z", "start"),
                request("20:00:10Z", 0, 10_000),
                prompt(f"{start}:00Z", "go on"),
                request(f"{start}:50Z", 10_000, 170_000),
            ],
            session=session,
        )
    streamed = request("23:59:50Z", 10_000, 170_000)
    transcript(
        tmp_path,
        [
            prompt("20:00:00Z", "start"),
            request("20:00:10Z", 0, 10_000),
            prompt("23:59:00Z", "go on"),
            streamed,
            dated({**streamed, "timestamp": DAY + "00:00:05Z"}, "2026-11-03"),
        ],
        session="streamed",
    )
    costs = """(lambda p, c, never: [
        [
            fit.replay(s, p, c, never, 3600, idle=150_000)[0] > fit.replay(s, p, c, never, 3600)[0],
            fit.replay(s, p, c, 170_000, 3600)[0] > fit.replay(s, p, c, never, 3600)[0],
        ]
        for s in S
    ])(*fit.defaults(), float("inf"))"""
    assert loaded(tmp_path, costs) == [[True, True], [False, True], [False, False]]


def test_the_replay_writes_the_context_again_for_a_compaction_after_a_lapse(tmp_path):
    """In each session a tool call runs before the turn's next request, whose context reaches the
    end of the window. In the first the call runs for two hours, so the 1-hour cache lapses and the
    compaction writes the context past the prefix to the cache again, as the analytical model prices
    it. In the second it runs for ten minutes, and the compaction reads the context from the warm
    cache. The first compaction costs (w - 1)(x - P) more."""
    for session, time, read, write in (
        ("cold", "22:00:10Z", 0, 200_000),
        ("warm", "20:10:10Z", 100_000, 100_000),
    ):
        transcript(
            tmp_path,
            [
                prompt("20:00:00Z", "start"),
                request("20:00:10Z", 0, 100_000, stop="tool_use"),
                request(time, read, write),
            ],
            session=session,
        )
    costs = """(lambda p, c: [
        [fit.replay(s, p, c, float("inf"), 3600, auto=150_000)[0] for s in S],
        (c.write - 1) * (S[0].size[0] + S[0].grew[1] - p.P),
    ])(*fit.defaults())"""
    [[cold, warm], expected] = loaded(tmp_path, costs)
    assert cold - warm == pytest.approx(expected)


def test_mix_of_work_shows_streams_and_turn_ends_to_check(tmp_path):
    """Mix of work plots turn-end, idle and mid-turn β streams separately, handles negative β,
    leaves dropped turn-end verdicts out and says how many, and ranks up to three turn-end
    compactions and three decisions to keep by distance to their β threshold."""

    def turn_verdict(time, kind, beta, threshold, reason, tokens=400_000):
        return logged(
            time,
            event="verdict",
            kind=kind,
            reason=reason,
            tokens=tokens,
            figures=AUTHOR,
            beta_threshold=threshold,
            window=1_000_000,
            compact_bias=0,
            answer={
                "beta": beta,
                "compact": kind in ("Compacting", "Would compact"),
                "reason": reason,
            },
        )

    usage = {
        "input_tokens": 100,
        "cache_read_input_tokens": 300_000,
        "cache_creation_input_tokens": 0,
    }
    log(
        tmp_path,
        [
            turn_verdict("10:00:59", "Compacting", -0.2, 0.53, "stale unrelated task"),
            turn_verdict(
                "10:10:59", "Compacting", 0.50, 0.65, "compact gap 0.15", 520_000
            ),
            turn_verdict(
                "10:20:59", "Compacting", 0.35, 0.36, "compact gap 0.01", 360_000
            ),
            turn_verdict(
                "10:30:59", "Would compact", 0.45, 0.50, "compact gap 0.05", 450_000
            ),
            turn_verdict(
                "10:35:59", "Compacting", 0.40, 0.40, "compact at threshold", 400_000
            ),
            turn_verdict("10:40:59", "Kept", 0.25, 0.05, "keep far above", 270_000),
            turn_verdict("10:50:59", "Kept", 0.70, 0.64, "keep gap 0.06", 510_000),
            turn_verdict("11:00:59", "Kept", 0.45, 0.35, "keep gap 0.10"),
            turn_verdict("11:10:59", "Kept", 0.55, 0.53, "keep gap 0.02"),
            turn_verdict(
                "11:20:59", "Dropped the verdict", 0.52, 0.53, "user replied first"
            ),
            logged(
                "12:00:59",
                event="verdict",
                kind="Compacting",
                reason="idle done",
                tokens=260_000,
                idle_minutes=55,
                answer={"beta": 0.2, "compact": True, "reason": "idle done"},
            ),
            logged(
                "12:30:59",
                event="verdict",
                kind="Compacting",
                reason="idle done two",
                tokens=260_000,
                idle_minutes=55,
                answer={"beta": 0.4, "compact": True, "reason": "idle done two"},
            ),
            logged(
                "13:00:59",
                event="sample",
                kind="Would compact",
                reason="mid-turn investigation",
                tokens=320_000,
                usage=usage,
                answer={
                    "beta": 1.2,
                    "compact": True,
                    "reason": "mid-turn investigation",
                },
            ),
            logged(
                "13:10:59",
                event="sample",
                kind="Kept",
                reason="mid-turn design",
                tokens=340_000,
                usage=usage,
                answer={"beta": 1.8, "compact": False, "reason": "mid-turn design"},
            ),
        ],
    )
    _, page = full(
        tmp_path,
        [
            prompt("10:00:00Z", "fix the parser"),
            request("10:00:10Z", 30_000, 370_000),
            prompt("11:00:00Z", "continue"),
            request("11:00:10Z", 30_000, 370_000),
        ],
    )
    mix = page.split('<section id="mix-of-work">')[1].split("</section>")[0]
    assert "Turn ends" in mix and "Idle" in mix and "Mid-turn" in mix
    assert "9 verdicts" in mix and "2 verdicts" in mix and "2 samples" in mix
    assert (
        "At 9 turn ends in 1 session, leaving out 1 where the conversation moved on before "
        "the verdict came," in mix
    )
    assert ">−0.5<" in mix
    # Each bar counts its answers, classify mode's among those to compact.
    assert "<title>β 0.45: 1 to compact, 1 to keep</title>" in mix
    # The compaction at its threshold went against the check, which keeps at equality, so it
    # comes first; then the 2 closest (gap 0.01, 0.05). The 3 keeps closest (gap 0.02, 0.06, 0.10).
    boundary = page.split('<section id="review">')[1].split("</section>")[0]
    assert "compact at threshold" in boundary
    assert "compact gap 0.01" in boundary
    assert "compact gap 0.05" in boundary
    assert "classify mode" in boundary
    assert "compact gap 0.15" not in boundary
    assert "stale unrelated task" not in boundary
    assert "keep gap 0.02" in boundary
    assert "keep gap 0.06" in boundary
    assert "keep gap 0.10" in boundary
    assert "keep far above" not in boundary
    assert "user replied first" not in boundary
    assert 'href="#s-session"' in boundary
    assert (
        boundary.index("compact at threshold")
        < boundary.index("compact gap 0.01")
        < boundary.index("compact gap 0.05")
    )
    assert (
        boundary.index("keep gap 0.02")
        < boundary.index("keep gap 0.06")
        < boundary.index("keep gap 0.10")
    )


def test_turn_ends_to_review_spread_across_sessions(tmp_path):
    """One session's near cases don't fill Closest calls: another session's nearest case
    comes before the first session's second, and a compaction at its threshold, which went
    against the check, stays in whichever session it came from."""

    def compacted(time, beta, reason, session):
        return logged(
            time,
            session=session,
            event="verdict",
            kind="Compacting",
            reason=reason,
            tokens=400_000,
            figures=AUTHOR,
            beta_threshold=0.50,
            window=1_000_000,
            compact_bias=0,
            answer={"beta": beta, "compact": True, "reason": reason},
        )

    log(
        tmp_path,
        [
            compacted("10:00:59", 0.50, "at threshold", "session"),
            compacted("10:10:59", 0.49, "near one", "session"),
            compacted("10:20:59", 0.48, "near two", "session"),
        ],
    )
    log(
        tmp_path,
        [compacted("10:30:59", 0.40, "other session", "other-0")],
        session="other-0",
    )
    entries = [
        prompt("10:00:00Z", "fix the parser"),
        request("10:00:10Z", 30_000, 370_000),
        prompt("10:10:00Z", "continue"),
        request("10:10:10Z", 30_000, 370_000),
        prompt("10:20:00Z", "continue"),
        request("10:20:10Z", 30_000, 370_000),
    ]
    other = [
        prompt("10:30:00Z", "review"),
        request("10:30:10Z", 30_000, 370_000),
        prompt("10:40:00Z", "continue"),
        request("10:40:10Z", 30_000, 370_000),
    ]
    _, page = full(tmp_path, entries, others=[other])
    boundary = page.split('<section id="review">')[1].split("</table>")[0]
    assert "near two" not in boundary
    assert (
        boundary.index("at threshold")
        < boundary.index("near one")
        < boundary.index("other session")
    )
    # A thin window's default page keeps the model's reasons without the rest of the mix of work.
    _, default_page = report(tmp_path, entries, others=[other])
    assert 'id="review"' in default_page and 'id="mix-of-work"' not in default_page
    # Each group says what its verdicts said, which a refused compaction or classify mode can part
    # from what happened.
    assert "Said to compact: any with β at or above the threshold" in boundary


def test_mix_of_work_renders_with_mid_turn_samples_only(tmp_path):
    """When only mid-turn samples recorded β, Mix of work renders that stream alone and omits the
    turn-end summary and check tables."""
    usage = {
        "input_tokens": 100,
        "cache_read_input_tokens": 300_000,
        "cache_creation_input_tokens": 0,
    }
    log(
        tmp_path,
        [
            logged(
                "10:05:00",
                event="sample",
                kind="Kept",
                reason="mid-turn work",
                tokens=310_000,
                usage=usage,
                answer={"beta": 1.6, "compact": False, "reason": "mid-turn work"},
            ),
        ],
    )
    _, page = full(
        tmp_path,
        [
            prompt("10:00:00Z", "explore codebase"),
            request("10:00:10Z", 30_000, 300_000),
            prompt("10:10:00Z", "go on"),
            request("10:10:10Z", 30_000, 310_000),
        ],
    )
    mix = page.split('<section id="mix-of-work">')[1].split("</section>")[0]
    assert "Mid-turn" in mix
    # A screen reader hears only the rows the chart draws.
    assert 'β estimates (mid-turn), split by verdict"' in mix
    assert "Turn ends" not in mix
    assert "Idle" not in mix
    assert "β averaged" not in mix
    assert 'id="review"' not in page


def test_saved_figures_summary_says_durable_waits_for_them(tmp_path):
    """Saved figures take effect at once on Claude Code, so the fitted-figures section's summary
    says sparkjoy now checks from their sizes. On Pi Durable they take effect only once passed to
    its extension, so the summary says it would."""
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "hello"),
            request("10:00:10Z", 290_000, 10_000),
        ],
    )
    expr = """[
        report.figures_section(
            S,
            *fit.defaults(),
            {
                "model": "claude-opus-5-5",
                "ttl": 3600,
                "figures": report.figures(*fit.defaults()),
                "taken": set(),
                "starts": (259_000, 164_000),
                "cost": {"never": 10.0, "fitted": 10.0, "author": 10.0},
                "saved": 0.0,
                "saved_author": 0.0,
                "compactions": 1,
            },
            True,
            None,
            report.harnesses.HARNESSES[name],
        )
        for name in ("claude", "durable")
    ]"""
    claude, durable = loaded(tmp_path, expr)
    assert "sparkjoy now checks from 259k at turn ends" in claude
    assert "sparkjoy would check from 259k at turn ends" in durable
    assert "createSparkjoyDurableExtension" in durable


def test_pairs_equal_and_unequal_comparisons_with_as_and_than(tmp_path):
    """Equal ratios read 'the same as' / 'as much ... as' rather than '0% less than' or 'as much
    ... than', near-equal costs read 'about the same as', and each arm keeps its own conjunction in
    both the headline and the fitted-figures replay."""
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "hello"),
            request("10:00:10Z", 290_000, 10_000),
            prompt("10:01:00Z", "and again"),
            request("10:01:10Z", 300_000, 10_000),
        ],
    )
    expr = """(lambda: (
        arm := lambda usd, work: report.Arm(usd, work, 10, 0, 0),
        comparison := lambda a: SimpleNamespace(arms=a, priced=S, efficiency=report.efficiency(a)),
        headline := lambda ran, full, default: report.lead(
            S,
            S,
            [],
            comparison({"ran": arm(*ran), "full": arm(*full), "default": arm(*default)}),
            {},
            "p",
            cov=report.coverage(S, S),
        ),
        p_c := fit.defaults(),
        replay := lambda saved, saved_author: report.figures_section(
            S,
            p_c[0],
            p_c[1],
            {
                "model": "claude-opus-5-5",
                "ttl": 3600,
                "figures": report.figures(*p_c),
                "taken": set(),
                "starts": (259_000, 164_000),
                "cost": {"never": 10.0, "fitted": 10.0, "author": 10.0},
                "saved": saved,
                "saved_author": saved_author,
                "compactions": 1,
            },
            None,
            "the report ran without --figures",
        ),
        [
            headline((10.0, 1.0), (10.0, 1.0), (10.0, 1.0)),
            headline((10.04, 1.008), (10.0, 1.0), (10.0, 1.0)),
            headline((8.0, 0.8), (10.0, 1.0), (8.0, 0.64)),
            headline((10.0, 1.25), (10.0, 1.0), (8.0, 1.0)),
            replay(0.0, -0.2),
            replay(0.05, 0.0001),
        ],
    )[-1])()"""
    eq, near, full_eq, def_eq, fig_first_eq, fig_second_near = loaded(tmp_path, expr)
    same = "**just as** efficient as"
    by = "by the cost model's estimate of work done per dollar"
    assert eq == (
        f"With sparkjoy, your main conversation was {same} at Claude Code's 400k default and "
        f"{same} at the full 1M window, {by}. It cost **$10.00**: **the same** as at the 400k "
        "default, for **as much** work done, and **the same** as at the full window."
    )
    assert near == (
        f"With sparkjoy, your main conversation was {same} at Claude Code's 400k default and "
        f"{same} at the full 1M window, {by}. It cost **$10.04**: **about the same** as at the "
        "400k default, for **1% more** work done, and **about the same** as at the full window."
    )
    assert full_eq == (
        "With sparkjoy, your main conversation was **25% more** efficient than at Claude Code's "
        f"400k default and {same} at the full 1M window, {by}. It cost **$8.00**: **the same** as "
        "at the 400k default, for **25% more** work done, and **20% less** than at the full window."
    )
    assert def_eq == (
        f"With sparkjoy, your main conversation was {same} at Claude Code's 400k default and "
        f"**25% more** efficient than at the full 1M window, {by}. It cost **$10.00**: **25% more** "
        "than at the 400k default, for **25% more** work done, and **the same** as at the full "
        "window."
    )
    assert (
        "Checking from the sizes your figures set, this replay is just as efficient (work done per dollar) as compacting "
        "only at the end of the full window; checking from the default sizes, it is 16.7% less efficient than at "
        "the full window." in fig_first_eq
    )
    assert (
        "Checking from the sizes your figures set, this replay is 5.3% more efficient (work done per dollar) than "
        "compacting only at the end of the full window; checking from the default sizes, it is just as efficient as at "
        "the full window." in fig_second_near
    )


# Pi and Pi Durable report tests.


def run_harness_report(tmp_path, harness, source_dir, *args, data_dir=None, check=True):
    """Run model/report.py's draft for `harness` on `source_dir` in the standard test window, and
    return its summary and every section it drafted, with the sessions' chart data, as one page:
    a thin window's default page leaves some sections out."""
    cmd = [
        "uv",
        "run",
        "--script",
        "--locked",
        ROOT / "model/report.py",
        "--harness",
        harness,
        "--projects",
        source_dir,
        "--since",
        "2026-11-01T00:00Z",
        "--until",
        "2026-11-03T00:00Z",
        "--draft",
        *(["--data", data_dir] if data_dir is not None else []),
        *args,
    ]
    run = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        env=isolated(tmp_path),
    )
    if check:
        assert run.returncode == 0, run.stderr
        assert "Warning" not in run.stderr, run.stderr
        *printed, out = run.stdout.splitlines()
        summary, _, _ = split_draft(printed)
        bundle = json.loads((Path(out) / "bundle.json").read_text())
        return summary, "".join(bundle["sections"].values()) + json.dumps(
            bundle["data"], separators=(",", ":")
        )
    return run


def pi_usage(
    inp,
    read,
    write,
    out=500,
    write1h=None,
    rates=(4.0, 20.0, 0.2, 8.0),
):
    """Build a pi-ai Usage dict with cost computed from `rates` (in $/M: in, out, read, write)."""
    r_in, r_out, r_read, r_write = rates
    ci = inp * r_in * 1e-6
    co = out * r_out * 1e-6
    cr = read * r_read * 1e-6
    cw = write * r_write * 1e-6
    u = {
        "input": inp,
        "output": out,
        "cacheRead": read,
        "cacheWrite": write,
        "totalTokens": inp + out + read + write,
        "cost": {
            "input": ci,
            "output": co,
            "cacheRead": cr,
            "cacheWrite": cw,
            "total": ci + co + cr + cw,
        },
    }
    if write1h is not None:
        u["cacheWrite1h"] = write1h
    return u


def pi_session_file(
    root,
    session_id,
    entries,
    subdir="proj-a",
    filename=None,
    header_time="10:00:00.000Z",
):
    """Write a Pi JSONL session file under `root/subdir/` and return its Path."""
    folder = root / subdir if subdir else root
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (filename or f"2026-11-01T10-00-00_{session_id}.jsonl")
    header = {
        "type": "session",
        "version": 3,
        "id": session_id,
        "timestamp": f"{DAY}{header_time}",
        "cwd": "/tmp/proj",
    }
    path.write_text(
        "".join(json.dumps(e) + "\n" for e in (header, *entries)),
    )
    return path


def pi_user(time, text, entry_id="u1"):
    return {
        "type": "message",
        "id": entry_id,
        "timestamp": f"{DAY}{time}",
        "message": {
            "role": "user",
            "content": [{"type": "text", "text": text}],
            "timestamp": 1,
        },
    }


def pi_assistant(
    time,
    usage,
    *,
    model="claude-opus-5-5",
    provider="anthropic",
    api="anthropic-messages",
    stop="stop",
    entry_id="a1",
    duration_ms=1000,
    error_message=None,
):
    msg = {
        "role": "assistant",
        "content": [{"type": "text", "text": "ok"}],
        "api": api,
        "provider": provider,
        "model": model,
        "usage": usage,
        "stopReason": stop,
        "durationMs": duration_ms,
        "timestamp": 1,
    }
    if error_message is not None:
        msg["errorMessage"] = error_message
    return {
        "type": "message",
        "id": entry_id,
        "timestamp": f"{DAY}{time}",
        "message": msg,
    }


def pi_compaction(
    time, tokens_before, *, summary="Summary text.", out_tokens=4200, entry_id="c1"
):
    return {
        "type": "compaction",
        "id": entry_id,
        "timestamp": f"{DAY}{time}",
        "summary": summary,
        "firstKeptEntryId": "a1",
        "tokensBefore": tokens_before,
        "usage": {"output": out_tokens},
    }


def test_pi_idle_wait_runs_from_the_last_cache_refresh(tmp_path):
    """Where Pi keeps an idle session's five-minute cache warm, sparkjoy asks four minutes after the
    last refresh. The first pause ends ten minutes in, before that and with the cache warm; the
    second outlasts both the check and the cache it refreshed."""
    warm = lambda time: {
        "type": "usage",
        "id": f"w{time}",
        "timestamp": f"{DAY}{time}",
        "kind": "cache_warm",
        "usage": pi_usage(0, 101_000, 0, out=1),
    }
    turn = lambda time, read: pi_assistant(
        time, pi_usage(5, read, 1_000, write1h=0), entry_id=f"a{time}"
    )
    path = pi_session_file(
        tmp_path,
        "warmed",
        [
            pi_user("10:00:00Z", "go"),
            turn("10:00:10Z", 100_000),
            warm("10:04:40Z"),
            warm("10:09:10Z"),
            pi_user("10:10:00Z", "on"),
            turn("10:10:10Z", 101_000),
            warm("10:14:40Z"),
            pi_user("10:30:00Z", "back"),
            turn("10:30:10Z", 4_000),
        ],
    )
    code = f"""
import json, sys
from datetime import datetime
from pathlib import Path
sys.path.insert(0, "model")
import fit, harnesses
s = harnesses.pi_transcript(Path({str(path)!r}), None, datetime.fromisoformat("2026-11-01T00:00+00:00"))
print(json.dumps([
    [bool(fit.idle_asked(s, j, 300)) for j in (0, 1)],
    fit.lapsed(s, 300).tolist(),
]))
"""
    run = subprocess.run(
        ["uv", "run", "-q", "--with", "numpy", "python", "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == [[False, True], [False, False, True]]


def test_pi_report_two_arms_misses_bias_and_figures(tmp_path):
    """`--harness pi` renders a 2-arm report (With sparkjoy vs Without sparkjoy), attributes
    sparkjoy/Pi/manual compactions, counts concurrent cache misses, rolls up subagent usage,
    recounts turn-end bias, and saves fitted figures to `<data>/figures.json`."""
    sessions = tmp_path / "pi-sessions"
    data = tmp_path / "pi-data"
    figs = {
        "K": 30_428,
        "P": 4_000,
        "SUMMARY": 6_428,
        "G": 1_627,
        "OUT": 713,
        "IN": 2,
        "READ": 1.1,
        "INPUT": 20,
        "WRITE": 40,
        "OUTPUT": 100,
        "PRICE": 0.2e-6,
        "LAPSED": 0.57,
        "ENDED": 0.07,
    }

    # Main Pi session: kept (with cache miss), then compacted by sparkjoy, then Pi auto-compacted.
    pi_session_file(
        sessions,
        "pi-main",
        [
            {
                "type": "session_info",
                "name": "Build Pi report",
                "timestamp": f"{DAY}10:00:00.000Z",
            },
            pi_user("10:00:00.000Z", "implement pi report", "u1"),
            pi_assistant(
                "10:00:10.000Z",
                pi_usage(50, 290_000, 10_000, write1h=10_000),
                entry_id="a1",
            ),
            {
                "type": "custom",
                "id": "x1",
                "customType": "sparkjoy",
                "timestamp": f"{DAY}10:00:20.000Z",
                "data": {
                    "text": "Kept at 300k tokens · still editing · value of context 1.20 > 0.45 threshold"
                },
            },
            pi_user("10:01:00.000Z", "finish it", "u2"),
            pi_assistant(
                "10:01:10.000Z",
                pi_usage(50, 440_000, 10_000, write1h=10_000),
                entry_id="a2",
            ),
            {
                "type": "custom",
                "id": "x2",
                "customType": "sparkjoy",
                "timestamp": f"{DAY}10:01:20.000Z",
                "data": {
                    "text": "Compacting at 450k tokens · done · value of context 0.10 < 0.55 threshold"
                },
            },
            pi_compaction("10:01:25.000Z", 450_000, out_tokens=4200, entry_id="c-sj"),
            pi_user("10:02:00.000Z", "next task", "u3"),
            pi_assistant(
                "10:02:10.000Z",
                pi_usage(50, 4_000, 26_000, write1h=26_000),
                entry_id="a3",
            ),
            pi_assistant(
                "10:02:20.000Z",
                pi_usage(50, 30_000, 15_000, write1h=15_000),
                entry_id="a4",
            ),
            pi_compaction("10:02:25.000Z", 980_000, out_tokens=4200, entry_id="c-auto"),
            pi_assistant(
                "10:02:35.000Z",
                pi_usage(50, 4_000, 26_000, write1h=26_000),
                entry_id="a5",
            ),
            {
                "type": "usage",
                "id": "u-sub",
                "timestamp": f"{DAY}10:02:30.000Z",
                "kind": "subagent",
                "provider": "anthropic",
                "model": "claude-opus-5-5",
                "usage": pi_usage(10_000, 100_000, 50_000, out=5_000, write1h=50_000),
            },
        ],
    )
    # Concurrent Pi session losing its cache at 10:00:15 (during pi-main's missed check).
    pi_session_file(
        sessions,
        "pi-other",
        [
            pi_user("09:55:00.000Z", "other work", "ou1"),
            pi_assistant(
                "09:55:10.000Z",
                pi_usage(50, 150_000, 10_000, write1h=10_000),
                entry_id="oa1",
            ),
            pi_assistant(
                "10:00:15.000Z",
                pi_usage(50, 5_000, 160_000, write1h=160_000),
                entry_id="oa2",
            ),
        ],
    )

    log_dir = data / "log" / "pi-main"
    log_dir.mkdir(parents=True)
    (log_dir / "2026-11-01.jsonl").write_text(
        "".join(
            json.dumps(r) + "\n"
            for r in (
                {
                    "t": f"{DAY}10:00:20.000Z",
                    "session": "pi-main",
                    "harness": "pi",
                    "event": "verdict",
                    "kind": "Kept",
                    "reason": "still editing",
                    "tokens": 300_000,
                    "compacts_at": 983_616,
                    "window": 1_000_000,
                    "figures": figs,
                    "beta_threshold": 0.45,
                    "compact_bias": 0,
                    "usage": {
                        "input": 100,
                        "cacheRead": 10_000,
                        "cacheWrite": 290_000,
                        "output": 80,
                    },
                    "missed": True,
                    "answer": {
                        "compact": False,
                        "beta": 1.2,
                        "reason": "still editing",
                    },
                },
                {
                    "t": f"{DAY}10:01:20.000Z",
                    "session": "pi-main",
                    "harness": "pi",
                    "event": "verdict",
                    "kind": "Compacting",
                    "reason": "done",
                    "tokens": 450_000,
                    "compacts_at": 983_616,
                    "window": 1_000_000,
                    "figures": figs,
                    "beta_threshold": 0.55,
                    "compact_bias": 0,
                    "usage": {
                        "input": 100,
                        "cacheRead": 449_000,
                        "cacheWrite": 900,
                        "output": 80,
                    },
                    "missed": False,
                    "answer": {"compact": True, "beta": 0.1, "reason": "done"},
                },
                {
                    "t": f"{DAY}10:01:21.000Z",
                    "session": "pi-main",
                    "harness": "pi",
                    "event": "compaction",
                    "phase": "start",
                    "tokens": 450_000,
                },
                {
                    "t": f"{DAY}10:01:26.000Z",
                    "session": "pi-main",
                    "harness": "pi",
                    "event": "compaction",
                    "phase": "end",
                },
                {
                    "t": f"{DAY}10:02:25.000Z",
                    "session": "pi-main",
                    "harness": "pi",
                    "event": "session.compact",
                    "entry_id": "c-auto",
                    "reason": "threshold",
                    "from_extension": False,
                },
            )
        )
    )

    summary, page = run_harness_report(
        tmp_path, "pi", sessions, "--figures", data_dir=data
    )
    text = "\n".join(summary)
    assert "Without sparkjoy" in page
    assert "400k default" not in page
    assert "Against the 400k default" not in page
    assert "Build Pi report" in page
    assert "Pi, at its own threshold" in page
    assert (
        "1 of 2 missed the prompt cache, all while other sessions lost their cache too"
        in text
    )
    assert 'id="compact-bias"' in page
    assert "/sparkjoy compact_bias" in page
    assert 'id="mix-of-work"' in page
    assert "Its subagents cost" in page
    assert "Saved: from the next turn end" in page

    saved_figs = json.loads((data / "figures.json").read_text())
    default_n = json.loads((ROOT / "docs/figures.json").read_text())["fit"][
        "parameters"
    ]["N"]["value"]
    assert '4.2k<span class="hint">2 summaries</span>' in page
    assert saved_figs["SUMMARY"] == pytest.approx((2 * 4200.0 + 5 * default_n) / 7)
    assert saved_figs["K"] > 0 and saved_figs["P"] >= 0
    # Prices are omitted on Pi so each model keeps live per-model and per-tier pricing.
    assert not ({"INPUT", "WRITE", "OUTPUT", "PRICE"} & saved_figs.keys())
    assert "Prices are left out of the saved file" in page


def test_pi_report_200k_implicit_cache_and_fork_dedup(tmp_path):
    """Pi sessions with a 200k window and implicit caching (`cacheWrite: 0`) are included,
    priced from `usage.cost` / verdict figures, and scaled to 200k. Forked Pi sessions that copy
    parent entry IDs are deduplicated across the sessions directory."""
    sessions = tmp_path / "pi-200k"
    data = tmp_path / "pi-200k-data"
    # OpenAI-style model: $2.5/M input, $15/M output, $0.25/M cacheRead, $0 cacheWrite.
    rates = (2.5, 15.0, 0.25, 0.0)
    pi_session_file(
        sessions,
        "pi-gpt",
        [
            {
                "type": "session_info",
                "name": "GPT 200k session",
                "timestamp": f"{DAY}10:00:00.000Z",
            },
            pi_user("10:00:00.000Z", "refactor module", "u1"),
            pi_assistant(
                "10:00:05.000Z",
                pi_usage(10_000, 112_000, 0, out=500, rates=rates),
                model="gpt-5.4",
                api="openai-responses",
                entry_id="a0",
            ),
            pi_assistant(
                "10:00:10.000Z",
                pi_usage(10_000, 122_000, 0, out=600, rates=rates),
                model="gpt-5.4",
                api="openai-responses",
                entry_id="a1",
            ),
            pi_compaction("10:00:25.000Z", 132_000, out_tokens=2000, entry_id="c1"),
            pi_user("10:01:00.000Z", "next step", "u2"),
            pi_assistant(
                "10:01:10.000Z",
                pi_usage(20_000, 4_000, 0, out=500, rates=rates),
                model="gpt-5.4",
                api="openai-responses",
                entry_id="a2",
            ),
            pi_assistant(
                "10:01:20.000Z",
                pi_usage(5_000, 24_000, 0, out=500, rates=rates),
                model="gpt-5.4",
                api="openai-responses",
                entry_id="a3",
            ),
        ],
        subdir="",
    )
    log_dir = data / "log" / "pi-gpt"
    log_dir.mkdir(parents=True)
    (log_dir / "2026-11-01.jsonl").write_text(
        "".join(
            json.dumps(r) + "\n"
            for r in (
                {
                    "t": f"{DAY}10:00:20.000Z",
                    "session": "pi-gpt",
                    "event": "verdict",
                    "kind": "Compacting",
                    "reason": "finished",
                    "tokens": 132_000,
                    "compacts_at": 183_616,
                    "window": 200_000,
                    "compact_bias": 0,
                    "beta_threshold": 0.5,
                    "figures": {
                        "K": 26_000,
                        "P": 4_000,
                        "SUMMARY": 2_000,
                        "G": 5_000,
                        "OUT": 500,
                        "IN": 0,
                        "READ": 1.0,
                        "INPUT": 10,
                        "WRITE": 10,
                        "OUTPUT": 60,
                        "PRICE": 0.25e-6,
                        "LAPSED": 0.57,
                        "ENDED": 0.07,
                    },
                    "usage": {
                        "input": 500,
                        "cacheRead": 131_500,
                        "cacheWrite": 0,
                        "output": 80,
                    },
                    "missed": False,
                    "answer": {"compact": True, "beta": 0.1, "reason": "finished"},
                },
                {
                    "t": f"{DAY}10:00:21.000Z",
                    "session": "pi-gpt",
                    "event": "compaction",
                    "phase": "start",
                    "tokens": 132_000,
                },
                {
                    "t": f"{DAY}10:00:26.000Z",
                    "session": "pi-gpt",
                    "event": "compaction",
                    "phase": "end",
                },
            )
        )
    )

    summary, page = run_harness_report(
        tmp_path, "pi", sessions, "--figures", data_dir=data
    )
    assert "GPT 200k session" in page
    assert "gpt-5.4" in page
    assert (
        "The report compares costs once sparkjoy has compacted at least 5 times across 2 or more sessions."
        in summary[0]
    )
    assert '"ymax":200' in page
    assert "at 60k" in page and "at 140k" in page  # 200k scaled BETA_AT
    assert "$0.25 a million" in page and "cache write 10" in page
    saved = json.loads((data / "figures.json").read_text())
    defaults = json.loads((ROOT / "docs/figures.json").read_text())["fit"]["parameters"]
    assert '0.0<span class="hint">1 session</span>' in page
    assert '2.0k<span class="hint">1 summary</span>' in page
    assert saved["IN"] == pytest.approx((1 * 0.0 + 5 * defaults["inp"]["value"]) / 6)
    assert saved["SUMMARY"] == pytest.approx(
        (1 * 2000.0 + 5 * defaults["N"]["value"]) / 6
    )
    assert not ({"INPUT", "WRITE", "OUTPUT", "PRICE"} & saved.keys())

    # Pi `/fork` copies parent entries with the same entry IDs into a newer session file;
    # report must count those shared requests and compactions only once.
    fork_dir = tmp_path / "pi-fork"
    fork_data = tmp_path / "pi-fork-data"
    shared_entries = [
        pi_user("10:00:00.000Z", "shared parent work", "su1"),
        pi_assistant(
            "10:00:10.000Z",
            pi_usage(50, 290_000, 10_000, write1h=10_000),
            entry_id="sa1",
        ),
        pi_assistant(
            "10:00:20.000Z",
            pi_usage(50, 300_000, 10_000, write1h=10_000),
            entry_id="sa2",
        ),
        pi_compaction("10:00:35.000Z", 310_000, out_tokens=3000, entry_id="sc1"),
        pi_assistant(
            "10:01:00.000Z",
            pi_usage(50, 4_000, 26_000, write1h=26_000),
            entry_id="sa3",
        ),
    ]
    pi_session_file(
        fork_dir,
        "parent-sess",
        shared_entries,
        header_time="10:00:00.000Z",
        filename="2026-11-01T10-00-00_parent-sess.jsonl",
    )
    pi_session_file(
        fork_dir,
        "child-sess",
        [
            *shared_entries,
            pi_user("10:02:00.000Z", "forked branch work", "fu1"),
            pi_assistant(
                "10:02:10.000Z",
                pi_usage(50, 35_000, 10_000, write1h=10_000),
                entry_id="fa1",
            ),
            pi_assistant(
                "10:02:20.000Z",
                pi_usage(50, 45_000, 10_000, write1h=10_000),
                entry_id="fa2",
            ),
        ],
        header_time="10:01:30.000Z",
        filename="2026-11-01T10-01-30_child-sess.jsonl",
    )
    parent_log = fork_data / "log" / "parent-sess"
    parent_log.mkdir(parents=True)
    (parent_log / "2026-11-01.jsonl").write_text(
        "".join(
            json.dumps(r) + "\n"
            for r in (
                {
                    "t": f"{DAY}10:00:30.000Z",
                    "session": "parent-sess",
                    "event": "verdict",
                    "kind": "Compacting",
                    "reason": "done",
                    "tokens": 310_000,
                    "window": 1_000_000,
                    "usage": {
                        "input": 50,
                        "cacheRead": 309_000,
                        "cacheWrite": 950,
                        "output": 80,
                    },
                    "missed": False,
                },
                {
                    "t": f"{DAY}10:00:31.000Z",
                    "session": "parent-sess",
                    "event": "compaction",
                    "phase": "start",
                },
                {
                    "t": f"{DAY}10:00:36.000Z",
                    "session": "parent-sess",
                    "event": "compaction",
                    "phase": "end",
                },
            )
        )
    )
    fork_summary, fork_page = run_harness_report(
        tmp_path, "pi", fork_dir, data_dir=fork_data
    )
    # 3 parent requests + 2 child requests = 5 total (NOT 8!), and 1 compaction (NOT 2!).
    assert "5 requests" in fork_page
    assert "1 check: 1 to compact; 1 compaction by sparkjoy" in "\n".join(fork_summary)

    # Unpriced local model (all usage costs 0, not in PRICES) stays unpriced rather than
    # falling back to Claude list prices.
    unpriced_dir = tmp_path / "pi-unpriced"
    unpriced_data = tmp_path / "pi-unpriced-data"
    zero_rates = (0.0, 0.0, 0.0, 0.0)
    pi_session_file(
        unpriced_dir,
        "pi-local",
        [
            pi_user("10:00:00.000Z", "local model work", "lu1"),
            pi_assistant(
                "10:00:10.000Z",
                pi_usage(10_000, 120_000, 0, out=500, rates=zero_rates),
                model="local-llama",
                api="openai-responses",
                entry_id="la1",
            ),
            pi_compaction("10:00:25.000Z", 130_000, out_tokens=1500, entry_id="lc1"),
            pi_assistant(
                "10:01:10.000Z",
                pi_usage(15_000, 4_000, 0, out=500, rates=zero_rates),
                model="local-llama",
                api="openai-responses",
                entry_id="la2",
            ),
        ],
        subdir="",
    )
    local_log = unpriced_data / "log" / "pi-local"
    local_log.mkdir(parents=True)
    (local_log / "2026-11-01.jsonl").write_text(
        "".join(
            json.dumps(r) + "\n"
            for r in (
                {
                    "t": f"{DAY}10:00:20.000Z",
                    "session": "pi-local",
                    "event": "verdict",
                    "kind": "Compacting",
                    "reason": "done",
                    "tokens": 130_000,
                },
                {
                    "t": f"{DAY}10:00:21.000Z",
                    "session": "pi-local",
                    "event": "compaction",
                    "phase": "start",
                },
                {
                    "t": f"{DAY}10:00:26.000Z",
                    "session": "pi-local",
                    "event": "compaction",
                    "phase": "end",
                },
            )
        )
    )
    unpriced_summary, _ = run_harness_report(
        tmp_path, "pi", unpriced_dir, data_dir=unpriced_data
    )
    assert (
        "sparkjoy compacted only in sessions on local-llama, which this report has no price for."
        in unpriced_summary[0]
    )

    # Empty Pi sessions directory produces Pi-specific empty headline.
    empty = tmp_path / "empty-pi"
    empty.mkdir()
    empty_summary, _ = run_harness_report(tmp_path, "pi", empty, data_dir=data)
    assert "No Pi session of more than one request" in empty_summary[0]


def test_empty_durable_report_names_no_temporary_folder(tmp_path):
    """Pi Durable's storage reaches report.py as a temporary export that generateReport deletes,
    so an empty report doesn't name that folder."""
    exported = tmp_path / "sparkjoy-durable-report-x" / "sessions"
    exported.mkdir(parents=True)
    summary, _ = run_harness_report(tmp_path, "durable", exported)
    assert summary[0] == (
        "No sessions to report. No Pi Durable conversation of more than one request "
        "ran in this window."
    )


def _turn(minute, start, step, count=20, *, first_read=None):
    """A `count`-request turn starting at `start` tokens and growing by `step` each request."""
    entries = [prompt(f"10:{minute:02d}:00Z", "work")]
    size = start
    for i in range(count):
        stop = "end_turn" if i == count - 1 else "tool_use"
        read = first_read if i == 0 and first_read is not None else size - step
        entries.append(
            request(f"10:{minute:02d}:{i + 1:02d}Z", read, size - read, stop=stop)
        )
        size += step
    return entries


def test_shrinkage_stabilizes_small_samples(tmp_path):
    """A single session whose idle pauses never lapsed (raw LAPSED = 0) stays near sparkjoy's
    default idle threshold rather than disabling idle checks, and displays sample size and weight."""
    summary, page = full(
        tmp_path,
        [
            prompt("10:00:00Z", "work"),
            request("10:00:10Z", 100_000, 10_000),
            request("10:00:20Z", 110_000, 1_500),
            boundary("10:00:59Z", "manual", 300_000),
            compact_summary("10:00:59Z"),
            request("10:02:10Z", 30_000, 100_000),
        ],
        "--figures",
    )
    # 1 settled idle pause (ended, LAPSED = 0) would set idle_start = inf without shrinkage;
    # blending with prior weight 5 keeps LAPSED near default and idle checks active.
    saved = json.loads((tmp_path / "plugin-data" / "figures.json").read_text())
    assert saved["LAPSED"] > 0.4
    assert "in idle sessions (default " in summary[-1]
    assert '0%<span class="hint">1 idle pause</span>' in page
    assert '47%<span class="hint">17% yours</span>' in page


def test_invalid_raw_k_falls_back_to_default_without_saving_or_replaying_it(tmp_path):
    """Negative raw K from noisy post-compaction excess growth E is neither saved nor replayed:
    the replay takes sparkjoy's default K, P and N, so the session still has a cost."""
    _, summary_json, md, bundle = draft(
        tmp_path,
        [
            prompt("10:00:00Z", "start"),
            request("10:00:05Z", 100_000, 10_000),
            *_turn(1, 120_000, 10_000),
            line("10:02:00Z", "sparkjoy: Compacting at 320k tokens: done"),
            boundary("10:02:10Z"),
            compact_summary("10:02:10Z"),
            *_turn(3, 80_000, 1_000),
        ],
        "--figures",
    )
    saved = json.loads((tmp_path / "plugin-data" / "figures.json").read_text())
    assert "K" not in saved and "P" not in saved
    assert summary_json["thin_data"] is True and "{{cost}}" not in md
    sessions = bundle["sections"]["sessions"]
    assert re.search(r'<span class="num strong">\$\d+</span>', sessions)
    assert "with a price" not in sessions
    assert "default used" in bundle["sections"]["figures"]


def _rich_session(prefix_hour):
    """A session with 3 sparkjoy compactions so two of them clear the thin-data threshold."""
    h1, h2, h3 = prefix_hour, prefix_hour + 1, prefix_hour + 2
    return [
        prompt(f"{h1:02d}:00:00Z", f"task {prefix_hour}"),
        request(f"{h1:02d}:00:10Z", 290_000, 10_000),
        line(f"{h1:02d}:00:20Z", "sparkjoy: Compacting at 300k tokens: done 1"),
        boundary(f"{h1:02d}:00:59Z"),
        compact_summary(f"{h1:02d}:00:59Z"),
        prompt(f"{h2:02d}:00:00Z", "part 2"),
        request(f"{h2:02d}:00:10Z", 30_000, 270_000),
        line(f"{h2:02d}:00:20Z", "sparkjoy: Compacting at 300k tokens: done 2"),
        boundary(f"{h2:02d}:00:59Z"),
        compact_summary(f"{h2:02d}:00:59Z"),
        prompt(f"{h3:02d}:00:00Z", "part 3"),
        request(f"{h3:02d}:00:10Z", 30_000, 270_000),
        line(f"{h3:02d}:00:20Z", "sparkjoy: Compacting at 300k tokens: done 3"),
        boundary(f"{h3:02d}:00:59Z"),
        compact_summary(f"{h3:02d}:00:59Z"),
        prompt(f"{h3:02d}:02:00Z", "wrap up"),
        request(f"{h3:02d}:02:10Z", 30_000, 90_000),
    ]


def test_a_busy_session_on_a_smaller_window_leaves_the_comparison(tmp_path):
    """Two 1M sessions, each going on after three compactions of sparkjoy's, and a busier session
    its log records on a 200k window: the comparison holds, as the replay takes the 1M window
    sparkjoy acts in to judge the figures measured, whatever window most requests ran in."""
    log(
        tmp_path,
        [logged("10:00:15", event="turn.complete", window=200_000, skipped="window")],
        session="other-1",
    )
    busy = [
        e
        for i in range(30)
        for e in (
            prompt(f"18:{i:02d}:00Z", "next"),
            request(f"18:{i:02d}:10Z", 50_000 + 1_000 * i, 1_000),
        )
    ]
    summary, _, _, bundle = draft(
        tmp_path, _rich_session(10), others=[_rich_session(14), busy]
    )
    assert summary[0].startswith("With sparkjoy, your main conversations were ")
    assert "cost" in bundle["sections"]


def test_prefers_the_prices_its_harness_recorded_for_the_logged_cost(tmp_path):
    """A session whose harness recorded what its requests cost (as Pi does) is priced at those
    prices as logged, not at its model's list prices."""
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "start"),
            request("10:00:10Z", 0, 500_000),
            prompt("10:01:00Z", "go on"),
            request("10:01:10Z", 500_000, 1_000),
        ],
    )
    listed, recorded = loaded(
        tmp_path,
        "[report.logged_usd(s) for s in "
        "(S[0], fit.replace(S[0], prices=fit.prices('claude-opus-5', 3600)))]",
    )
    # The 500k write at the recorded $10 a million rather than Opus 5.5's $8.
    assert round(listed, 2) == 4.13 and round(recorded, 2) == 5.29


def test_draft_and_render_round_trip_and_agent_edits(tmp_path):
    """Unedited `--draft` + `--render` reproduces the one-shot HTML identically on a rich window;
    editing the Markdown renders custom Markdown, escapes raw HTML, updates nav/notes/data for
    dropped sections, and rejects unknown placeholders."""
    s1, s2 = _rich_session(10), _rich_session(14)
    one_shot_dir = tmp_path / "oneshot"
    one_shot_dir.mkdir()
    _, one_shot_html = report(one_shot_dir, s1, others=[s2])

    draft_root = tmp_path / "drafted"
    draft_root.mkdir()
    printed, draft_dir = _run_report(draft_root, s1, "--draft", others=[s2])
    _, summary_json, md_text = split_draft(printed)
    assert summary_json["thin_data"] is False
    assert summary_json["coverage"]["sparkjoy_compactions"] == 6
    assert summary_json["coverage"]["compacted_sessions"] == 2
    assert 0 < summary_json["arms"]["ran"]["work_pct"] <= 100
    # The tiles, the table and its chart lead, and what they rest on comes last.
    placed = re.findall(r"\{\{(\w+)\}\}", md_text)
    assert placed[:3] == ["glance", "cost", "work_against_cost"]
    assert placed[-1] == "method"
    assert not md_text.startswith("---") and "<!--" not in md_text

    # --draft writes to a new private temp directory and prints its path. On Windows its folder in
    # the user's profile keeps it private, and it has no such mode.
    if os.name != "nt":
        assert (draft_dir.stat().st_mode & 0o777) == 0o700

    # Unedited --render matches one-shot HTML verbatim.
    render_run = render(draft_dir, md_text)
    assert render_run.returncode == 0, render_run.stderr
    rendered_html = Path(render_run.stdout.strip()).read_text()
    assert rendered_html == one_shot_html
    assert 'id="cost"' in rendered_html and 'class="tiles"' in rendered_html
    # The chart plots the shares the table gives, and only the ways the sessions were replayed.
    shown = re.findall(
        r"<title>[^<:]+: cost ([\d.]+)%, work done ([\d.]+)%, efficiency ([\d.]+)%</title>",
        rendered_html,
    )
    arms = summary_json["arms"]
    assert [(work, per) for _, work, per in shown] == [
        (f"{arms[k]['work_pct']:.1f}", f"{arms[k]['efficiency_pct']:.1f}")
        for k in ("ran", "default", "full")
    ]
    assert shown[-1] == ("100.0", "100.0", "100.0")

    # Agent edits: Markdown commentary (including fenced code with placeholder text, parens in
    # links, nested emphasis, safe HTML/link filtering) and dropped sections.
    edited = (
        "<!-- comment stripped -->\n"
        "Custom **lead** with ***both***, `inline`, [wiki](https://en.wikipedia.org/wiki/Foo_(bar)), "
        "[bad](javascript:alert(1)), ![img](https://example.com/x.png), and <script>x</script>.\n\n"
        "## Agent note\n\n"
        "- First bullet\n"
        "  continued\n"
        "- Second bullet\n\n"
        "```\n{{cost}}\n```\n\n"
        "> Quoted takeaway\n\n"
        "{{compactions}}\n"
    )
    edited_run = render(draft_dir, edited)
    assert edited_run.returncode == 0, edited_run.stderr
    edited_html = Path(edited_run.stdout.strip()).read_text()
    assert "comment stripped" not in edited_html
    assert (
        '<p class="lead">Custom <strong>lead</strong> with <em><strong>both</strong></em>, '
        '<code>inline</code>, <a href="https://en.wikipedia.org/wiki/Foo_(bar)">wiki</a>, '
        '[bad](javascript:alert(1)), !<a href="https://example.com/x.png">img</a>, and '
        "&lt;script&gt;x&lt;/script&gt;.</p>" in edited_html
    )
    assert "<img " not in edited_html
    assert "<h2>Agent note</h2>" in edited_html
    assert "<li>First bullet\ncontinued</li>\n<li>Second bullet</li>" in edited_html
    assert "<pre><code>{{cost}}\n</code></pre>" in edited_html
    assert "<blockquote>\n<p>Quoted takeaway</p>\n</blockquote>" in edited_html
    assert '<a href="#cost">' not in edited_html
    assert '<a href="#sessions">Sessions</a>' not in edited_html
    assert '<a href="#compactions">Compactions</a>' in edited_html
    assert "Costs replay each session's logged requests" not in edited_html
    assert '<script type="application/json" id="data">' not in edited_html

    # Unknown and duplicate placeholders, and no Markdown at all, fail clearly.
    for bad_md, expected in (
        ("Lead.\n\n{{bogus}}\n", "Unknown section placeholder '{{bogus}}'"),
        (
            "Lead.\n\n{{compactions}}\n\n{{compactions}}\n",
            "Duplicate section placeholder '{{compactions}}'",
        ),
        ("", "--render reads the page's Markdown from stdin, and got none"),
    ):
        bad = render(draft_dir, bad_md)
        assert bad.returncode != 0
        assert expected in bad.stderr


def test_per_session_coverage_fresh_install_toggled_off_and_classify(tmp_path):
    """Per-session coverage from `session.start` / `turn.complete` separates active, classify,
    off, and unlogged sessions without a global install-time clock."""
    idle_session = [
        prompt("10:00:00Z", "work"),
        request("10:00:10Z", 290_000, 10_000),
        prompt("12:30:00Z", "back"),
        request("12:30:10Z", 30_000, 270_000),
    ]

    # 1. Fresh install with 1 active compaction + 2 pre-install unlogged sessions -> thin-data
    #    lead without cost/cost-more claims, and pre-install idle returns are not shortfalls.
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    log(
        fresh,
        [logged("10:00:00", event="session.start", settings={"mode": "on"})],
        session="session",
    )
    _, fresh_json, fresh_md, fresh_bundle = draft(
        fresh,
        compacted_then(
            prompt("10:02:00Z", "next"), request("10:02:10Z", 30_000, 90_000)
        ),
        others=[idle_session, idle_session],
    )
    assert fresh_json["coverage"]["on"] == 1
    assert fresh_json["coverage"]["unlogged"] == 2
    assert fresh_json["thin_data"] is True
    assert "**1 of these 3 sessions**" in fresh_md
    assert "compacted at least 5 times across 2 or more sessions" in fresh_md
    assert "· sparkjoy not running" in fresh_bundle["sections"]["sessions"]
    assert "{{cost}}" not in fresh_md and "cost" in fresh_bundle["sections"]
    assert "Sessions that cost more with sparkjoy" not in fresh_bundle["sections"].get(
        "problems", ""
    )
    assert fresh_json["shortfalls"]["unasked_idle_returns"]["count"] == 0
    assert "with no idle check between" not in fresh_bundle["sections"].get(
        "problems", ""
    )

    # 1b. Brand-new Claude Code install (only session.start on the current session, 0 verdicts,
    #     prior manual compaction) keeps the fresh-install projection headline consistently with Pi.
    brand_new = tmp_path / "brand-new"
    brand_new.mkdir()
    log(
        brand_new,
        [logged("10:00:00", event="session.start", settings={"mode": "on"})],
        session="session",
    )
    prior_comp = [
        e
        for e in session_with_compactions()
        if not str(e.get("content", "")).startswith(
            ("sparkjoy: ", "compact-when-done: ")
        )
    ]
    bn_summary, _ = report(brand_new, idle_session, others=[prior_comp])
    assert bn_summary[0] == (
        "sparkjoy was on in 1 of these 2 sessions and hasn't checked yet. It checks from 259k at a "
        "turn end, or 164k in a session that sits idle. It reached that default start with "
        "sparkjoy on. If it should have checked, `/sparkjoy bug` drafts a report of it. The other "
        "session reached that while sparkjoy wasn't running. Simulated in the session it didn't "
        "run in, sparkjoy would have been 1% less efficient than at the full 1M window and 1% "
        "less efficient than at Claude Code's 400k default, by the cost model's estimate of work "
        "done per dollar."
    )

    # 2. Unloaded install: 0 lifecycle logs -> idle return surfaces and lead notes plugin check.
    unloaded = tmp_path / "unloaded"
    unloaded.mkdir()
    unloaded_summary, unloaded_page = report(unloaded, idle_session)
    assert "with no idle check between" in unloaded_page
    assert "Check that the plugin is enabled." in unloaded_summary[0]

    # 3. Toggled off on more than half of sessions (2 on with 6 compactions, 3 off):
    #    cost comparison stays rich and compares ONLY the 2 `on` sessions.
    toggled = tmp_path / "toggled"
    toggled.mkdir()
    for name in ("session", "other-0"):
        log(
            toggled,
            [logged("10:00:00", event="session.start", settings={"mode": "on"})],
            session=name,
        )
    for name in ("other-1", "other-2", "other-3"):
        log(
            toggled,
            [
                logged("10:00:00", event="session.start", settings={"mode": "off"}),
                logged("10:00:15", event="turn.complete", mode="off", skipped="off"),
            ],
            session=name,
        )
    _, tog_json, tog_md, tog_bundle = draft(
        toggled,
        _rich_session(10),
        others=[_rich_session(14), idle_session, idle_session, idle_session],
    )
    assert tog_json["coverage"]["on"] == 2
    assert tog_json["coverage"]["off"] == 3
    assert tog_json["thin_data"] is False
    assert tog_json["arms"]["priced_sessions"] == 2
    assert tog_md.startswith(
        "With sparkjoy, the main conversations of 2 of your 5 sessions were "
    )
    assert tog_json["shortfalls"]["unasked_idle_returns"]["count"] == 0
    # They have a simulation of sparkjoy of their own instead.
    assert (
        "requests across the 2 sessions where sparkjoy was on as they ran"
        in tog_bundle["sections"]["cost"]
    )
    assert (
        '3 sessions it didn\'t run in are <a href="#simulation">simulated with it</a> instead.'
        in tog_bundle["sections"]["cost"]
    )
    assert (
        "sparkjoy didn't run in these 3 sessions"
        in tog_bundle["sections"]["simulation"]
    )
    assert tog_json["simulation"]["sessions"] == 3
    assert "All 2 sessions with sparkjoy on" in tog_bundle["sections"]["sessions"]
    assert "· sparkjoy off" in tog_bundle["sections"]["sessions"]
    # The list's own column is as the sessions ran, as in the cost table, and the list says what
    # the 400k default it compares with is.
    # The breakdown against the default states the mean contexts without saying which way they
    # move the cost.
    assert "which is why they cost" not in tog_bundle["sections"]["method"]
    tog_list = tog_bundle["sections"]["sessions"]
    assert (
        'data-sort="ran">As run</button>' in tog_list and "context as run" in tog_list
    )
    assert "Claude Code's 400k default, its default auto-compact window" in tog_list

    # 4. Classify mode: plural phrasing ("2 of those checks"), turn.complete mode="classify"
    #    without session.start still classifies as classify, and no cost-more shortfall.
    cls_dir = tmp_path / "classify"
    cls_dir.mkdir()
    log(
        cls_dir,
        [logged("10:00:15", event="turn.complete", mode="classify", skipped=None)],
        session="session",
    )
    cls_summary, cls_page = report(
        cls_dir,
        [
            prompt("10:00:00Z", "work"),
            request("10:00:10Z", 290_000, 10_000),
            line(
                "10:00:20Z",
                "sparkjoy: Would compact at 300k tokens · done · value of context 0.10 < 0.30 threshold",
            ),
            prompt("10:01:00Z", "next"),
            request("10:01:10Z", 300_000, 80_000),
            line(
                "10:01:20Z",
                "sparkjoy: Would compact at 380k tokens · done · value of context 0.10 < 0.30 threshold",
            ),
            line(
                "10:01:30Z",
                "sparkjoy: Kept at 380k tokens · still going · value of context 0.80 > 0.30 threshold",
            ),
            boundary("10:02:00Z", "auto", 380_000),
            compact_summary("10:02:00Z"),
            request("10:02:10Z", 30_000, 90_000),
        ],
    )
    assert cls_summary[0] == (
        "In classify mode, sparkjoy checked 3 times in 1 session and would have compacted "
        "after 2 of those checks. Classify mode logs each verdict without compacting."
    )
    assert "Sessions that cost more with sparkjoy" not in cls_page

    # 4b. A classify run whose one check failed doesn't say it kept the context each time.
    cls_failed = tmp_path / "classify-failed"
    cls_failed.mkdir()
    log(
        cls_failed,
        [logged("10:00:15", event="turn.complete", mode="classify", skipped=None)],
        session="session",
    )
    cf_summary, _ = report(
        cls_failed,
        [
            prompt("10:00:00Z", "work"),
            request("10:00:10Z", 290_000, 10_000),
            line("10:00:20Z", "sparkjoy: Failed: Error: the fork failed"),
            prompt("10:01:00Z", "next"),
            request("10:01:10Z", 300_000, 10_000),
        ],
    )
    assert "kept the context each time" not in cf_summary[0]
    assert "would have compacted after none of them" in cf_summary[0]

    # 5. Classify session with only Kept verdicts and turn.complete mode="classify" (no
    #    session.start in window) stays in classify mode rather than being misread as `on`.
    cls_keep = tmp_path / "classify-keep"
    cls_keep.mkdir()
    log(
        cls_keep,
        [logged("10:00:15", event="turn.complete", mode="classify", skipped=None)],
        session="session",
    )
    _, ck_json, _, _ = draft(
        cls_keep,
        [
            prompt("10:00:00Z", "work"),
            request("10:00:10Z", 290_000, 10_000),
            line("10:00:20Z", "sparkjoy: Kept at 300k tokens · mid-task"),
            prompt("10:01:00Z", "next"),
            request("10:01:10Z", 300_000, 10_000),
        ],
    )
    assert ck_json["coverage"]["classify"] == 1
    assert ck_json["coverage"]["on"] == 0
    assert ck_json["thin_data"] is True
    assert ck_json["thin_reasons"]

    # 6. Thin-lead edge cases: 1 session with 6 compactions asks only for >=2 sessions, and
    #    checks from a classify session are not counted toward `on` sessions' check count.
    single_many = tmp_path / "single-many"
    single_many.mkdir()
    log(
        single_many,
        [logged("10:00:00", event="session.start", settings={"mode": "on"})],
        session="session",
    )
    log(
        single_many,
        [logged("10:00:00", event="session.start", settings={"mode": "classify"})],
        session="other-0",
    )
    six_comp = _rich_session(10) + _rich_session(14)[1:]
    classify_s = [
        prompt("10:00:00Z", "work"),
        request("10:00:10Z", 290_000, 10_000),
        line("10:00:20Z", "sparkjoy: Would compact at 300k tokens · done"),
        line("10:00:30Z", "sparkjoy: Kept at 300k tokens · continuing"),
        prompt("10:01:00Z", "next"),
        request("10:01:10Z", 300_000, 10_000),
    ]
    sm_summary, _, sm_md, _ = draft(single_many, six_comp, others=[classify_s])
    assert "where it checked **6 times** and compacted **6 times**" in sm_md
    # The page's tables count the classify session's checks too, so the opening accounts for them.
    assert (
        "In classify mode, in 1 session, it checked **2 times** without compacting."
        in sm_md
    )
    assert (
        "The report compares costs once sparkjoy has compacted in at least 2 sessions."
        in sm_summary[0]
    )


def test_simulates_sparkjoys_verdicts_where_it_never_ran(tmp_path):
    """In a session sparkjoy didn't run in, the simulation compacts at a turn end where sparkjoy
    would ask and the β drawn for the next turn is below the threshold, drops the verdict where the
    next request came within VERDICT_SECONDS, and prices the turn a verdict judged at its β."""
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "start"),
            request("10:00:10Z", 290_000, 10_000),
            # 5 s after the turn end: its verdict comes too late and is dropped.
            prompt("10:00:12Z", "more"),
            request("10:00:15Z", 300_000, 10_000),
            prompt("10:02:00Z", "next"),
            request("10:02:10Z", 310_000, 10_000),
            prompt("10:04:00Z", "last"),
            request("10:04:10Z", 320_000, 10_000),
        ],
    )
    runs = loaded(
        tmp_path,
        """(lambda p, c, np: (lambda k: {
            str(b): (lambda run: [run[0].compacted.tolist(), run[1].tolist()])(
                fit.simulated(
                    S[0], p, c, {"turn": fit.Line(0.5)}, fit.Pool((b,), (1.0,)),
                    np.random.default_rng(0), k, (k[0][0], k[1][0]),
                )
            )
            for b in (0.0, 3.0)
        } | {
            "pool": (lambda q: [q.beta, q.weight])(
                fit.fit_pool([0.1, 0.2, 0.2], fit.Pool((0.5, 1.0), (3.0, 1.0)), 4)
            ),
        })(fit.compacts_from(p, c)))(*fit.defaults(), __import__("numpy"))""",
    )
    # The checks' β each count once, and the defaults' as 4 more, shared by their weights.
    assert runs["pool"] == [[0.1, 0.2, 0.5, 1.0], [1.0, 2.0, 3.0, 1.0]]
    # β 0 compacts at the first turn end whose verdict stands, at 310k; the context after it is
    # below where sparkjoy asks, so nothing judges the last turn.
    compacted, beta = runs["0.0"]
    assert [x > 0 for x in compacted] == [False, False, True, False]
    assert round(compacted[2], -3) == 310_000
    assert beta == [0.5, 0.5, 0.0, 0.5]
    # β 3 keeps at every turn end, each of which, its verdict standing, judges the turn after it.
    compacted, beta = runs["3.0"]
    assert compacted == [0, 0, 0, 0]
    assert beta == [0.5, 0.5, 3.0, 3.0]


def test_simulates_no_session_where_sparkjoy_may_have_run_unlogged(tmp_path):
    """With no session's lifecycle logged, as on Pi, a session sparkjoy ran in logs nothing until it
    checks, so beside one it checked in, a session with no sparkjoy line may still be one it ran
    in: the report simulates neither."""
    lines = ("sparkjoy: ", "compact-when-done: ")
    unlogged = [
        e
        for e in session_with_compactions()
        if not str(e.get("content", "")).startswith(lines)
    ]
    _, page = full(tmp_path, session_with_compactions(), others=[unlogged])
    assert 'id="cost"' in page and 'id="simulation"' not in page


def test_measure_and_estimate_from_beta_distribution(tmp_path):
    """fit.measure records turn_cv and session_requests, fit.replay accepts a per-request idle
    threshold array, and fit.estimate reproduces the core efficiency relationships across policy
    arms from fitted parameters and a per-request β distribution."""
    # Session 1: turns of 1 and 5 requests (6 total) with an idle pause after turn 2, plus a
    # compaction so fit.measure runs.
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "first"),
            request("10:00:05Z", 100_000, 100_000),
            line("10:00:20Z", "sparkjoy: Compacting at 200k tokens: done"),
            boundary("10:00:30Z"),
            compact_summary("10:00:30Z"),
            *_turn(1, 200_000, 2_000, count=5),
        ],
        session="s1",
    )
    # Session 2: two turns separated by a 2-hour idle pause (4 requests total).
    transcript(
        tmp_path,
        [
            prompt("10:00:00Z", "t1"),
            request("10:00:05Z", 180_000, 20_000),
            prompt("12:05:00Z", "t2"),
            request("12:05:05Z", 200_000, 20_000, stop="tool_use"),
            request("12:05:10Z", 220_000, 20_000, stop="tool_use"),
            request("12:05:15Z", 240_000, 20_000),
        ],
        session="s2",
    )
    measured, idle_comp = loaded(
        tmp_path,
        """(lambda p, c: [
            (lambda m: [m.turn, m.turn_cv, m.session_requests])(fit.measure(S, 3600, c)),
            [
                fit.replay(S[1], p, c, float("inf"), 3600, idle=[500_000, 500_000, 500_000, 150_000])[3:],
                fit.replay(S[1], p, c, float("inf"), 3600, idle=[150_000, 500_000, 500_000, 500_000])[3:],
            ],
        ])(*fit.defaults())""",
    )
    # Turn lengths across s1 [1, 5] and s2 [1, 3]: mean = 2.5, std = sqrt(2.75), cv = sqrt(2.75)/2.5.
    assert measured[0] == pytest.approx(2.5)
    assert measured[1] == pytest.approx((2.75**0.5) / 2.5)
    assert measured[2] == pytest.approx(5.0)
    # Per-request idle threshold compacts only at the turn end where ctx >= idle[j].
    assert idle_comp[0][0] == [0.0, 0.0, 0.0, 0.0] and idle_comp[0][1] > 0
    assert idle_comp[1][0][1] > 0 and idle_comp[1][1] == 0.0

    checks = loaded(
        tmp_path,
        """(lambda p, c: {
            "seed_a": fit.estimate(p, c, [0.0, 1.5], requests=60_000, seed=7),
            "seed_b": fit.estimate(p, c, [0.0, 1.5], requests=60_000, seed=7),
            "no_mid": fit.estimate(p, c, [0.0, 1.5], mid=None, requests=60_000, seed=7),
            "opened": fit.estimate(p, c, [0.0, 1.5], opened=True, requests=60_000, seed=7),
            "flat_beta": fit.estimate(p, c, [0.5], requests=60_000, seed=7),
            "lean_k": fit.estimate(
                fit.replace(p, K=65_000.0), c, [0.0, 1.5], requests=60_000, seed=7
            ),
        })(*fit.defaults())""",
    )
    assert checks["seed_a"] == checks["seed_b"]
    # Mid-turn penalty lowers default's efficiency and widens sparkjoy's edge over default.
    assert (
        checks["seed_a"]["default"]["efficiency"]
        < checks["no_mid"]["default"]["efficiency"]
    )
    assert (
        checks["seed_a"]["sparkjoy"]["efficiency"]
        / checks["seed_a"]["default"]["efficiency"]
        > checks["no_mid"]["sparkjoy"]["efficiency"]
        / checks["no_mid"]["default"]["efficiency"]
    )
    # Built-in idle compaction on full narrows sparkjoy's efficiency advantage over full.
    assert (
        checks["opened"]["sparkjoy"]["efficiency"]
        < checks["seed_a"]["sparkjoy"]["efficiency"]
    )
    # Bimodal β lets adaptive thresholds beat fixed turn-end; flat β=0.5 sits below fixed turn-end
    # by the cost of checks; a leaner K widens the adaptive gain.
    assert (
        checks["seed_a"]["sparkjoy"]["efficiency"]
        > checks["seed_a"]["fixed_turn_end"]["efficiency"]
    )
    assert (
        checks["flat_beta"]["sparkjoy"]["efficiency"]
        < checks["flat_beta"]["fixed_turn_end"]["efficiency"]
    )
    assert (
        checks["lean_k"]["sparkjoy"]["efficiency"]
        / checks["lean_k"]["fixed_turn_end"]["efficiency"]
        > checks["seed_a"]["sparkjoy"]["efficiency"]
        / checks["seed_a"]["fixed_turn_end"]["efficiency"]
    )
