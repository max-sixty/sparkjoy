"""Harness adapters for sparkjoy's report: Claude Code, Pi, and Pi Durable.

Each harness produces the same `fit.Session` objects so fitting, replay, and HTML
rendering in `fit.py` and `report.py` are shared across all three.
"""

import json
import os
import re
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import fit

# Pi's default `reserveTokens` (`DEFAULT_COMPACTION_SETTINGS` in `@earendil-works/pi-coding-agent`).
PI_RESERVE = 16_384
# Standard context windows across Pi's built-in model catalogs, used only as a last resort when an
# unlogged session's model ID isn't recognized by `_pi_model_window`.
PI_WINDOWS = (
    200_000,
    262_144,
    272_000,
    400_000,
    500_000,
    1_000_000,
    1_048_576,
    1_050_000,
)
# Matches provider error strings that Pi's `isContextOverflow` (`@earendil-works/pi-ai`) treats as
# context overflow so transient API errors (e.g. 529) followed by `/compact` aren't misread as overflow.
_OVERFLOW_RE = re.compile(
    r"too long|too large|context.{0,20}(window|length|limit|size)|token limit|"
    r"exceeds.{0,25}(maximum|limit|length|bytes)|\b413\b",
    re.I,
)
# Pi Durable's summary wrapper (`SUMMARY_PREFIX` / `SUMMARY_SUFFIX` in `@earendil-works/pi-durable`).
DURABLE_SUMMARY_PREFIX = (
    "The conversation history before this point was compacted into the following summary:\n\n"
    "<summary>\n"
)
DURABLE_SUMMARY_SUFFIX = "\n</summary>"


def _pi_agent_dir():
    return Path(os.environ.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi" / "agent")


@dataclass(frozen=True)
class Harness:
    """What differs between Claude Code, Pi, and Pi Durable in the report."""

    name: str
    label: str
    subject: str  # "Claude" on Claude Code; "the model" on Pi / Pi Durable
    arms: dict  # {arm_key: display_label}, in column order
    filter_cramped: (
        bool  # whether 200k sessions are excluded as outside sparkjoy's scope
    )
    baseline_short: str  # "the full window" / "without sparkjoy"
    baseline_at: str  # "at the full window" / "without sparkjoy"
    baseline_over: str  # "over the full window" / "over running without sparkjoy"
    made_by: dict  # {origin: short label}
    who_labels: dict  # {origin: compactions table row label}
    event_what: dict  # {origin: session event table verb phrase}
    config_bias_hint: str
    boundary_hint: str
    miss_hint: str
    unasked_hint: str
    refusal_hint: str

    @property
    def has_default(self):
        return "default" in self.arms

    @property
    def possessive(self):
        return f"{self.subject}'s"

    def default_projects(self):
        if self.name == "claude":
            return fit.PROJECTS
        if self.name == "pi":
            return _pi_agent_dir() / "sessions"
        return None

    def default_data(self):
        if self.name == "claude":
            return fit.DATA
        if self.name == "pi":
            return _pi_agent_dir() / "sparkjoy"
        return None

    def default_figures(self, source_dir, data_dir):
        if data_dir is not None:
            return data_dir / "figures.json"
        if source_dir is not None:
            return source_dir / "sparkjoy-figures.json"
        return None


HARNESSES = {
    "claude": Harness(
        name="claude",
        label="Claude Code",
        subject="Claude",
        arms={
            "ran": "With sparkjoy",
            "default": "400K default",
            "full": "Full 1M window",
        },
        filter_cramped=True,
        baseline_short="the full window",
        baseline_at="at the full window",
        baseline_over="over the full window",
        made_by={
            "sparkjoy": "sparkjoy",
            "auto": "Claude Code",
            "idle": "Claude Code",
            "user": "/compact",
            "other": "another tool",
        },
        who_labels={
            "auto": "Claude Code, at its own threshold",
            "idle": "Claude Code, in an idle session",
            "user": "/compact",
            "other": "Another tool",
        },
        event_what={
            "sparkjoy": "sparkjoy compacted",
            "auto": "Claude Code compacted",
            "idle": "Claude Code compacted",
            "user": "/compact ran",
            "other": "another tool compacted",
        },
        config_bias_hint="Set it under sparkjoy in <code>/config</code>.",
        boundary_hint=(
            "If Claude compacted context you still needed at these turn ends, "
            "lower the bias toward compacting or add a rule under Instructions in "
            "<code>/config</code>. If Claude kept finished work, raise the bias or add a rule for "
            "when to compact."
        ),
        miss_hint=(
            "Where other sessions did too, the cause was likely shared, as when Claude Code "
            "signs in to another account. If misses keep coming with no other session losing its "
            "cache, run <code>/sparkjoy bug</code> in one of their sessions."
        ),
        unasked_hint=(
            "It checks only while its session's Claude Code is running and awake, so a session "
            "closed, or a machine asleep, through the wait gets no check."
        ),
        refusal_hint=(
            "Claude Code refuses a compaction once a new turn has started, as when a notification "
            "arrives during the check, and sparkjoy checks again at the next turn end."
        ),
    ),
    "pi": Harness(
        name="pi",
        label="Pi",
        subject="the model",
        arms={"ran": "With sparkjoy", "full": "Without sparkjoy"},
        filter_cramped=False,
        baseline_short="without sparkjoy",
        baseline_at="without sparkjoy",
        baseline_over="over running without sparkjoy",
        made_by={
            "sparkjoy": "sparkjoy",
            "auto": "Pi",
            "idle": "Pi",
            "user": "/compact",
            "other": "another extension",
        },
        who_labels={
            "auto": "Pi, at its own threshold",
            "idle": "Pi, in an idle session",
            "user": "/compact",
            "other": "Another extension",
        },
        event_what={
            "sparkjoy": "sparkjoy compacted",
            "auto": "Pi compacted",
            "idle": "Pi compacted",
            "user": "/compact ran",
            "other": "another extension compacted",
        },
        config_bias_hint="Set it with <code>/sparkjoy compact_bias &lt;number&gt;</code>.",
        boundary_hint=(
            "If the model compacted context you still needed at these turn ends, "
            "lower the bias with <code>/sparkjoy compact_bias &lt;number&gt;</code> or add a rule "
            "with <code>/sparkjoy instructions &lt;text&gt;</code>. If it kept finished work, "
            "raise the bias or add a rule for when to compact."
        ),
        miss_hint=(
            "Where other sessions did too, the cause was likely shared, such as a provider "
            "outage or switching accounts. If misses keep coming with no other session losing "
            "its cache, file an issue at github.com/max-sixty/sparkjoy."
        ),
        unasked_hint=(
            "It checks only while its Pi session is running and awake, so a session closed, or "
            "a machine asleep, through the wait gets no check."
        ),
        refusal_hint=(
            "Pi can fail a compaction, as when it finds nothing to compact or the session closes "
            "while it runs, and sparkjoy checks again at the next turn end."
        ),
    ),
    "durable": Harness(
        name="durable",
        label="Pi Durable",
        subject="the model",
        arms={"ran": "With sparkjoy", "full": "Without sparkjoy"},
        filter_cramped=False,
        baseline_short="without sparkjoy",
        baseline_at="without sparkjoy",
        baseline_over="over running without sparkjoy",
        made_by={
            "sparkjoy": "sparkjoy",
            "auto": "Pi Durable",
            "idle": "Pi Durable",
            "user": "manual compaction",
            "other": "another extension",
        },
        who_labels={
            "auto": "Pi Durable, at its own threshold",
            "idle": "Pi Durable, in an idle session",
            "user": "Manual compaction",
            "other": "Another extension",
        },
        event_what={
            "sparkjoy": "sparkjoy compacted",
            "auto": "Pi Durable compacted",
            "idle": "Pi Durable compacted",
            "user": "manual compaction ran",
            "other": "another extension compacted",
        },
        config_bias_hint=(
            "Set <code>compact_bias</code> on <code>createSparkjoyDurableExtension</code> "
            "or in <code>SparkjoyDoc</code>."
        ),
        boundary_hint=(
            "If the model compacted context you still needed at these turn ends, "
            "lower <code>compact_bias</code> or add a rule in <code>instructions</code>. "
            "If it kept finished work, raise the bias or add a rule for when to compact."
        ),
        miss_hint=(
            "Where other conversations did too, the cause was likely shared, such as a provider "
            "outage or switching accounts. If misses keep coming with no other conversation "
            "losing its cache, file an issue at github.com/max-sixty/sparkjoy."
        ),
        unasked_hint=(
            "sparkjoy checks an idle conversation only while your app is running, so a "
            "conversation whose app was stopped when its cache was about to expire gets no check."
        ),
        refusal_hint=(
            "Pi Durable can fail a compaction or find nothing to compact if the conversation "
            "moved on, and sparkjoy checks again at the next turn end."
        ),
    ),
}


def _model_key(model):
    """Strip an optional provider prefix (`anthropic/claude-opus-4-6`) when matching `fit.PRICES`."""
    if not model:
        return ""
    return model if model in fit.PRICES else model.rsplit("/", 1)[-1]


def _subagent_cost(usage):
    """Dollar total from a pi-ai Usage dict, or None when tokens were used with no cost."""
    total = (usage.get("cost") or {}).get("total")
    if isinstance(total, (int, float)) and total > 0:
        return float(total)
    tokens = sum(
        usage.get(k) or 0 for k in ("input", "output", "cacheRead", "cacheWrite")
    )
    return None if tokens > 0 else 0.0


def _infer_ttl(usages, raw_verdicts=()):
    """Infer TTL when a session has no cache writes (`fit.session` handles sessions with writes)."""
    if any((u.get("cacheWrite") or 0) > 0 for u in usages):
        return None
    for r in raw_verdicts:
        idle = r.get("idle_minutes")
        if isinstance(idle, (int, float)):
            return 3600 if idle >= 30 else 300
    return 300


def derive_prices(usages, model, ttl):
    """Derive `fit.Prices` from pi-ai `usage.cost` totals, falling back to `fit.PRICES[model]`."""
    tot = dict.fromkeys(("input", "output", "cacheRead", "cacheWrite"), 0.0)
    cost = dict(tot)
    total_usd = 0.0
    for u in usages:
        c = u.get("cost") or {}
        total_usd += float(c.get("total") or 0.0)
        for k in tot:
            t_k, c_k = u.get(k) or 0, c.get(k) or 0
            if t_k > 0 and c_k > 0:
                tot[k] += t_k
                cost[k] += c_k

    key = _model_key(model)
    known = fit.prices(key, ttl) if key in fit.PRICES else None
    if total_usd <= 0:
        return known

    rate = lambda k: cost[k] / tot[k] if tot[k] > 0 else None
    r_read = rate("cacheRead") or (known.read if known else rate("input"))
    if not (r_read and r_read > 0):
        return known
    r_in = rate("input") or (
        known.input * known.read if known else rate("cacheWrite") or r_read
    )
    r_write = rate("cacheWrite") or (known.write * known.read if known else r_in)
    r_out = rate("output") or (known.output * known.read if known else r_in)
    return fit.Prices(r_in / r_read, r_out / r_read, r_write / r_read, r_read)


def _normalize_implicit_cache(reqs, derived, primary_api):
    """For providers with implicit prompt caching (OpenAI, Google) where `cacheWrite == 0` and
    `write == input`, move `input` into `write` (`inp = 0`) so `fit.terms` and `fit.replay` charge
    new and cold tokens once instead of double-counting."""
    if sum(q[1][2] for q in reqs) > 0 or primary_api == "anthropic-messages":
        return
    if derived is not None and abs(derived.write - derived.input) > 1e-6:
        return
    for q in reqs:
        inp, read, _, _, out, _ = q[1]
        q[1] = (0, read, inp, 0, out, 0)


def _pi_window_for(tokens):
    """Smallest standard Pi model context window that fits `tokens`."""
    for w in PI_WINDOWS:
        if tokens <= w:
            return w
    return max(int(tokens), fit.WINDOW)


def _pi_model_window(model):
    """Context window for a known Pi model ID when no verdict logged `window`, or None."""
    key = _model_key(model).lower()
    if not key:
        return None
    if key.startswith(
        ("claude-opus-4-5", "claude-haiku-4-5", "claude-sonnet-4-5", "claude-3-")
    ):
        return 200_000
    if key.startswith("claude-"):
        return 1_000_000
    if key.startswith("gpt-4o"):
        return 128_000
    if key.startswith("gpt-4.1"):
        return 1_047_576
    if key.startswith("o3"):
        return 200_000
    if key.startswith(
        ("gpt-5.4-pro", "gpt-5.5-pro", "gpt-6-cyber", "gpt-daybreak-blue")
    ) or key.endswith("-healthcare"):
        return 1_050_000
    if (
        key.startswith(
            (
                "gpt-5.4-mini",
                "gpt-5.4-nano",
                "gpt-5.3-codex",
                "gpt-5.6-cyber",
                "gpt-5-",
                "gpt-5.1",
                "gpt-5.2",
                "gpt-daybreak-red",
            )
        )
        or key == "gpt-5"
    ):
        return 400_000
    if key.startswith(("gpt-5.4", "gpt-5.5", "gpt-5.6-", "gpt-6")):
        return 272_000
    if key.startswith("gemini-robotics"):
        return 131_072
    if key.startswith(("gemini-", "deep-research-")):
        return 1_048_576
    if key.startswith("gemma-4-"):
        return 262_144
    return None


def _logged_window_and_compacts_at(raw_verdicts):
    """Latest logged `(window, compacts_at)` from verdict records, or `(None, None)`."""
    window = compacts_at = None
    for r in reversed(raw_verdicts):
        if (
            window is None
            and isinstance(r.get("window"), (int, float))
            and r["window"] > 0
        ):
            window = int(r["window"])
        if (
            compacts_at is None
            and isinstance(r.get("compacts_at"), (int, float))
            and r["compacts_at"] > 0
        ):
            compacts_at = int(r["compacts_at"])
        if window is not None and compacts_at is not None:
            break
    return window, compacts_at


def _pi_unlogged_origin(
    before, after_overflow, logged_compacts_at, logged_window, model
):
    """Infer `"auto"` vs `"user"` for a Pi compaction with no `session.compact` log record.

    Pi writes `reason` only on its `session_compact` hook event, not on the JSONL compaction entry,
    so sessions recorded before sparkjoy logged `session.compact` (or before sparkjoy was installed)
    lack it. In Pi 1.8.0, every automatic compaction except overflow recovery (`error`/`length`
    stop) is gated on `tokensBefore >= window - reserveTokens`, whereas a `/compact` typed mid-turn
    calls `abort()` and can land after `toolUse`/`toolResult`/`aborted` below that threshold."""
    if after_overflow:
        return "auto"
    if not isinstance(before, (int, float)) or before <= 0:
        return "user"
    if logged_compacts_at is not None:
        return "auto" if before >= logged_compacts_at else "user"
    window = logged_window if logged_window is not None else _pi_model_window(model)
    if window is not None:
        return "auto" if before >= window - PI_RESERVE else "user"
    return "auto" if before >= fit.WINDOW - PI_RESERVE else "user"


def _infer_window_and_auto(raw_verdicts, comps, model=""):
    """Resolve `(window, auto)` from logged verdicts, known model window, auto-compactions, or defaults."""
    window, compacts_at = _logged_window_and_compacts_at(raw_verdicts)
    if window is not None:
        return window, compacts_at if compacts_at is not None else window
    model_w = _pi_model_window(model)
    if compacts_at is not None:
        return model_w or _pi_window_for(compacts_at + PI_RESERVE), compacts_at
    auto_before = [before for _, _, by, before in comps if by == "auto" and before]
    if model_w is not None:
        return model_w, int(min(auto_before)) if auto_before else model_w - PI_RESERVE
    if auto_before:
        auto = int(min(auto_before))
        return _pi_window_for(auto), auto
    return fit.WINDOW, fit.AUTO


def _has_usage(msg):
    if not isinstance(msg, dict) or msg.get("stopReason") in ("error", "aborted"):
        return False
    u = msg.get("usage") or {}
    return any(
        (u.get(k) or 0) > 0 for k in ("input", "cacheRead", "cacheWrite", "output")
    )


def _new_collector():
    return {
        "reqs": [],
        "usages": [],
        "prompts": [],
        "said": [],
        "failed": {},
        "models": Counter(),
        "apis": Counter(),
    }


def _collect_message(msg, req_t, done, state):
    """Extract a pi-ai user, toolResult, or assistant message into `state`."""
    if not isinstance(msg, dict):
        return
    role = msg.get("role")
    if role == "user":
        state["prompts"].append(req_t)
        if txt := fit.text_of(msg.get("content")).strip():
            state["said"].append((req_t, txt, False))
    elif role == "toolResult":
        if msg.get("isError") and msg.get("toolCallId"):
            state["failed"][msg["toolCallId"]] = fit.text_of(msg.get("content"))[:200]
    elif role == "assistant" and _has_usage(msg):
        u = msg.get("usage") or {}
        inp = int(u.get("input") or 0)
        read = int(u.get("cacheRead") or 0)
        write = int(u.get("cacheWrite") or 0)
        out = int(u.get("output") or 0)
        w1h = int(u.get("cacheWrite1h") or 0)
        w5m = max(0, write - w1h)
        state["models"][msg.get("model") or ""] += 1
        state["apis"][msg.get("api") or ""] += 1
        state["usages"].append(u)
        reads = set()
        calls = {}
        for b in msg.get("content") or []:
            if isinstance(b, dict) and b.get("type") == "toolCall":
                args = b.get("arguments") or {}
                fp = args.get("path") or args.get("file_path")
                calls[b.get("id")] = (
                    b.get("name"),
                    hash(json.dumps(args, sort_keys=True)),
                    fp,
                )
                if b.get("name") in ("read", "Read") and fp:
                    reads.add(fp)
        state["reqs"].append(
            [
                req_t,
                (inp, read, write, w5m, out, w1h),
                msg.get("stopReason") == "stop",
                reads,
                done,
                calls,
            ]
        )


def _finalize_session(
    state,
    comps,
    raw_verdicts,
    verdicts,
    *,
    harness,
    path,
    session_id,
    title,
    version,
    summaries,
    summary_tokens,
    subagent_usd,
    resumed,
    prompted,
    exits,
    until,
):
    model = state["models"].most_common(1)[0][0]
    primary_api = state["apis"].most_common(1)[0][0]
    explicit_ttl = _infer_ttl(state["usages"], raw_verdicts)
    if explicit_ttl is None:
        w5 = sum(q[1][3] for q in state["reqs"])
        wt = sum(q[1][2] for q in state["reqs"])
        price_ttl = 300 if 2 * w5 >= wt else 3600
    else:
        price_ttl = explicit_ttl
    derived = derive_prices(state["usages"], model, price_ttl)
    _normalize_implicit_cache(state["reqs"], derived, primary_api)
    window, auto = _infer_window_and_auto(raw_verdicts, comps, model)
    return fit.session(
        state["reqs"],
        comps,
        sorted(state["prompts"]),
        state["failed"],
        prompted=prompted,
        exits=sorted(exits),
        ttl=explicit_ttl,
        path=path,
        session_id=session_id,
        harness=harness,
        prices=derived,
        window=window,
        auto=auto,
        summary_tokens=summary_tokens or None,
        subagent_usd=subagent_usd,
        title=" ".join(title.split()),
        model=model,
        version=version,
        background=False,
        verdicts=verdicts,
        samples=[],
        lines=[],
        said=sorted(state["said"]),
        summaries=summaries,
        resumed=resumed,
        until=until.timestamp() if until else float("inf"),
    )


def _pi_session_order(path):
    """Sort key placing parent Pi sessions before forks: header timestamp, else file mtime."""
    try:
        with path.open(errors="replace") as f:
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                e = json.loads(raw)
                if (
                    isinstance(e, dict)
                    and e.get("type") == "session"
                    and isinstance(e.get("timestamp"), str)
                ):
                    return (fit.epoch(e["timestamp"]), str(path))
                break
    except (OSError, json.JSONDecodeError, ValueError):
        pass
    return (path.stat().st_mtime, str(path))


def _pi_session_files(root):
    if not root or not root.exists():
        return []
    found = {}
    for p in (*root.glob("*.jsonl"), *root.glob("*/*.jsonl")):
        if p.is_file():
            found[p.resolve()] = p
    return sorted(found.values(), key=_pi_session_order)


def pi_transcript(path, log_dir, since, until=None, seen_ids=None):
    """Read one Pi session JSONL file in `[since, until)` into a `fit.Session`, or None.
    `seen_ids`, when passed across a sessions folder, drops entries copied into forked sessions."""
    lo_t = since.timestamp() if since else float("-inf")
    hi_t = until.timestamp() if until else float("inf")
    session_id = version = title = first = fallback_first = None
    state = _new_collector()
    bounds = []  # (t, entry_id, from_hook, before, after_overflow)
    after_overflow = False
    summaries = []
    summary_tokens = []
    subagent_usd = 0.0
    subagent_unpriced = False
    resumed = prompted = None

    for raw in path.open(errors="replace"):
        raw = raw.strip()
        if not raw:
            continue
        try:
            e = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(e, dict):
            continue
        etype = e.get("type")
        if etype == "session":
            session_id = e.get("id") or session_id
            version = str(e.get("version") or "") or version
            continue
        if etype == "session_info":
            if e.get("name"):
                title = e["name"]
            continue

        ts_iso = e.get("timestamp", "")
        if not isinstance(ts_iso, str) or not ts_iso:
            continue
        try:
            entry_t = fit.epoch(ts_iso)
        except ValueError:
            continue

        eid = e.get("id")
        entry_key = (eid, ts_iso) if eid is not None else None
        is_copied = (
            seen_ids is not None and entry_key is not None and entry_key in seen_ids
        )

        if etype == "message":
            msg = e.get("message") or {}
            role = msg.get("role")
            if entry_t < hi_t and role in ("user", "toolResult", "assistant"):
                stop = msg.get("stopReason")
                err = msg.get("errorMessage") or ""
                after_overflow = role == "assistant" and (
                    stop == "length"
                    or (stop == "error" and bool(_OVERFLOW_RE.search(err)))
                )
            if role == "user":
                txt = fit.text_of(msg.get("content")).strip()
                if txt:
                    if not fallback_first:
                        fallback_first = txt[:120]
                    if not is_copied and not first:
                        first = txt[:120]

        if is_copied:
            continue

        if entry_t >= hi_t:
            if etype == "message":
                msg = e.get("message") or {}
                if (
                    msg.get("role") == "assistant"
                    and resumed is None
                    and _has_usage(msg)
                ):
                    resumed = entry_t
                elif msg.get("role") == "user" and prompted is None:
                    prompted = entry_t
            continue
        if entry_t < lo_t:
            continue

        if seen_ids is not None and entry_key is not None:
            seen_ids.add(entry_key)

        if etype == "message":
            msg = e.get("message") or {}
            dur = (
                (msg.get("durationMs") or 0) / 1000.0
                if msg.get("role") == "assistant"
                else 0.0
            )
            _collect_message(msg, entry_t - dur if dur > 0 else entry_t, entry_t, state)
        elif etype == "compaction":
            summary = e.get("summary") or ""
            summaries.append(len(summary))
            out_tok = (e.get("usage") or {}).get("output") or 0
            if out_tok > 0:
                summary_tokens.append(float(out_tok))
            elif summary:
                summary_tokens.append(max(len(summary) / 4.0, 1.0))
            bounds.append(
                (
                    entry_t,
                    eid,
                    bool(e.get("fromHook")),
                    e.get("tokensBefore"),
                    after_overflow,
                )
            )
            after_overflow = False
        elif etype == "usage" and e.get("kind") == "subagent":
            usd = _subagent_cost(e.get("usage") or {})
            if usd is None:
                subagent_unpriced = True
            else:
                subagent_usd += usd

    if len(state["reqs"]) < 2:
        return None

    session_id = session_id or path.stem
    records = fit.logged(session_id, "0", log_dir=log_dir) if log_dir else []
    records = [r for r in records if r.get("t") and fit.epoch(r["t"]) >= lo_t]
    exits = [fit.epoch(r["t"]) for r in records if r.get("event") == "session.end"]
    records = [r for r in records if fit.epoch(r["t"]) < hi_t]
    raw_verdicts = [r for r in records if r.get("event") == "verdict"]
    verdicts = sorted((fit.logged_verdict(r) for r in raw_verdicts), key=lambda v: v.t)

    comp_spans = fit.spans(records)
    compact_reason = {
        r["entry_id"]: r.get("reason")
        for r in records
        if r.get("event") == "session.compact" and r.get("entry_id")
    }

    logged_window, logged_compacts_at = _logged_window_and_compacts_at(raw_verdicts)
    primary_model = state["models"].most_common(1)[0][0]

    comps = []
    for ct, entry_id, from_hook, before, was_overflow in bounds:
        took = 0.0
        span = next((s for s in comp_spans if s[0] - 2 <= ct <= s[1] + 2), None)
        reason = compact_reason.get(entry_id)
        if span is not None:
            by, took = "sparkjoy", max(span[1] - span[0], 0.0)
        elif reason is not None:
            by = "auto" if reason in ("threshold", "overflow") else "user"
        elif from_hook:
            by = "other"
        else:
            by = _pi_unlogged_origin(
                before, was_overflow, logged_compacts_at, logged_window, primary_model
            )
        comps.append((ct, took, by, before))

    return _finalize_session(
        state,
        comps,
        raw_verdicts,
        verdicts,
        harness="pi",
        path=path,
        session_id=session_id,
        title=title or first or fallback_first or "untitled",
        version=version,
        summaries=summaries,
        summary_tokens=summary_tokens,
        subagent_usd=None if subagent_unpriced else subagent_usd,
        resumed=resumed,
        prompted=prompted,
        exits=exits,
        until=until,
    )


def load_pi(root, data_dir, since, until=None):
    """Load Pi sessions modified since `since` from `root`, deduplicating entries copied by /fork."""
    files = [
        p for p in _pi_session_files(root) if p.stat().st_mtime >= since.timestamp()
    ]
    if not files:
        return []
    log_dir = data_dir / "log" if data_dir is not None else None
    seen_ids = set()
    found = [pi_transcript(p, log_dir, since, until, seen_ids=seen_ids) for p in files]
    return [s for s in found if s is not None]


def _unwrap_durable_summary(text):
    return text.removeprefix(DURABLE_SUMMARY_PREFIX).removesuffix(
        DURABLE_SUMMARY_SUFFIX
    )


def _durable_stores(root):
    if not root or not root.exists():
        return []
    if (root / "main.jsonl").is_file():
        return [root]
    return sorted(p.parent for p in root.glob("*/main.jsonl") if p.is_file())


def _read_confirmed_doc(store_dir, doc_id, confirmed):
    path = store_dir / f"doc-{doc_id}.jsonl"
    if not path.is_file():
        return None
    latest = None
    for raw in path.open(errors="replace"):
        raw = raw.strip()
        if not raw:
            continue
        try:
            rec = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if (rec.get("seq"), rec.get("ordinal")) not in confirmed:
            continue
        content = (rec.get("payload") or {}).get("content") or {}
        if content.get("kind") == "base":
            latest = content.get("value")
    return latest


def _normalize_durable_verdict(r):
    """Translate a camelCase Pi Durable `SparkjoyVerdictRecord` into `fit.logged_verdict`'s shape."""
    out = {
        "t": datetime.fromtimestamp(r["t"] / 1000.0, tz=UTC).isoformat(),
        "kind": r["kind"],
        "reason": r["reason"],
        "tokens": r.get("tokens"),
        "idle_minutes": r.get("idleMinutes"),
        "compacts_at": r.get("compactsAt"),
        "window": r.get("window"),
        "figures": r.get("figures"),
        "compact_bias": r.get("compactBias"),
        "beta_threshold": r.get("betaThreshold"),
        "missed": r.get("missed"),
        "answer": r.get("answer"),
    }
    if any(k in r for k in ("cacheRead", "cacheWrite", "input", "output")):
        out["usage"] = {
            "input": r.get("input") or 0,
            "cacheRead": r.get("cacheRead") or 0,
            "cacheWrite": r.get("cacheWrite") or 0,
            "output": r.get("output") or 0,
        }
    return out


def _verdict_dedup_key(r):
    return (
        r.get("t"),
        r.get("kind"),
        r.get("tokens"),
        r.get("reason"),
        r.get("compactionTaskId"),
    )


def durable_store(store_dir, since, until=None):
    """Read one Pi Durable JSONL storage directory in `[since, until)` into `fit.Session`s."""
    main_path = store_dir / "main.jsonl"
    if not main_path.is_file():
        return []

    convs, entries_by_conv, entry_index, submissions, tasks, docs = (
        {},
        {},
        {},
        {},
        {},
        {},
    )
    for raw in main_path.open(errors="replace"):
        raw = raw.strip()
        if not raw:
            continue
        try:
            rec = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if rec.get("type") != "commit":
            continue
        seq = rec.get("seq")
        for w in rec.get("writes") or []:
            wtype = w.get("type")
            if wtype == "conversation":
                c = w.get("value") or {}
                if (cid := c.get("id")) is not None:
                    convs[cid] = c
            elif wtype == "entry":
                e = w.get("value") or {}
                cid, eid = e.get("conversationId"), e.get("id")
                if cid is not None and eid is not None:
                    lst = entries_by_conv.setdefault(cid, [])
                    key = (cid, eid)
                    if key in entry_index:
                        lst[entry_index[key]] = e
                    else:
                        entry_index[key] = len(lst)
                        lst.append(e)
            elif wtype == "submission":
                sub = w.get("value") or {}
                if (sid := sub.get("id")) is not None:
                    submissions[sid] = sub
            elif wtype == "task":
                task = w.get("value") or {}
                if (tid := task.get("id")) is not None:
                    tasks[str(tid)] = task
            elif wtype == "document.create":
                r = w.get("record") or {}
                if (did := r.get("id")) is not None:
                    docs[did] = {
                        "kind": r.get("kind"),
                        "scope": r.get("scope") or {},
                        "retired": False,
                        "versions": [(seq, w.get("ordinal"))],
                    }
            elif wtype == "document.change":
                if (did := w.get("id")) in docs:
                    docs[did]["versions"].append((seq, w.get("ordinal")))
            elif wtype == "document.retire":
                if (did := w.get("id")) in docs:
                    docs[did]["retired"] = True

    raw_verdicts_by_conv = {}
    for did, info in docs.items():
        if info["kind"] != "sparkjoy.state" or info["retired"]:
            continue
        cid = info["scope"].get("conversationId")
        if cid is None:
            continue
        val = _read_confirmed_doc(store_dir, did, set(info["versions"]))
        if isinstance(val, dict) and isinstance(val.get("verdicts"), list):
            raw_verdicts_by_conv[cid] = val["verdicts"]

    lo_ms = since.timestamp() * 1000.0
    hi_ms = until.timestamp() * 1000.0 if until else float("inf")

    def root_owner(cid):
        seen, cur = {cid}, cid
        while owner := (convs.get(cur) or {}).get("owner"):
            parent = owner.get("conversationId")
            if parent is None or parent in seen:
                break
            seen.add(parent)
            cur = parent
        return cur

    subagent_usd = Counter()
    subagent_unpriced = set()
    for cid, conv in convs.items():
        if not conv.get("owner"):
            continue
        root_id = root_owner(cid)
        for e in entries_by_conv.get(cid, ()):
            if e.get("kind") != "pi.assistant":
                continue
            msg = (e.get("model") or [None])[0]
            if not _has_usage(msg):
                continue
            ts = msg.get("timestamp")
            if isinstance(ts, (int, float)) and not (lo_ms <= ts < hi_ms):
                continue
            usd = _subagent_cost(msg.get("usage") or {})
            if usd is None:
                subagent_unpriced.add(root_id)
            else:
                subagent_usd[root_id] += usd

    def ancestor_verdict_keys(cid):
        keys, seen, cur = set(), {cid}, cid
        while parent := (convs.get(cur) or {}).get("parent"):
            pid = parent.get("conversationId")
            if pid is None or pid in seen:
                break
            seen.add(pid)
            keys.update(
                _verdict_dedup_key(v) for v in raw_verdicts_by_conv.get(pid, ())
            )
            cur = pid
        return keys

    sub_entry_to_comp_task = {
        sub["entry"]: sub["requestId"].removeprefix("compaction:")
        for sub in submissions.values()
        if isinstance(sub.get("requestId"), str)
        and sub["requestId"].startswith("compaction:")
        and sub.get("entry") is not None
    }

    sessions = []
    for cid, conv in convs.items():
        if conv.get("owner") is not None:
            continue
        entries = entries_by_conv.get(cid, ())
        if not entries:
            continue

        inherited = ancestor_verdict_keys(cid)
        own_verdicts = [
            v
            for v in raw_verdicts_by_conv.get(cid, ())
            if _verdict_dedup_key(v) not in inherited
        ]
        sparkjoy_comp_tasks = {
            str(v["compactionTaskId"])
            for v in own_verdicts
            if v.get("compactionTaskId") is not None
        }
        verdict_by_comp_task = {
            str(v["compactionTaskId"]): v
            for v in own_verdicts
            if v.get("compactionTaskId") is not None
        }
        for tid, task in tasks.items():
            if task.get("conversationId") != cid or task.get("kind") != "pi.compaction":
                continue
            owner_tid = task.get("owner")
            if owner_tid is not None and (tasks.get(str(owner_tid)) or {}).get(
                "kind"
            ) in (
                "sparkjoy.judge",
                "sparkjoy.idle",
            ):
                sparkjoy_comp_tasks.add(tid)

        first = resumed = prompted = None
        state = _new_collector()
        comps, summaries, summary_tokens = [], [], []
        last_ts_ms = conv.get("createdAt") or 0

        for e in entries:
            ekind = e.get("kind")
            msg = (e.get("model") or [None])[0]
            ts_ms = (
                msg.get("timestamp")
                if isinstance(msg, dict)
                and isinstance(msg.get("timestamp"), (int, float))
                else e.get("createdAt")
            )
            if not isinstance(ts_ms, (int, float)):
                raw_tid = e.get("byTaskId")
                comp_tid = (
                    str(raw_tid)
                    if raw_tid is not None
                    else sub_entry_to_comp_task.get(e.get("id"))
                )
                task_end = (
                    (tasks.get(comp_tid) or {}).get("endedAt") if comp_tid else None
                )
                ts_ms = task_end if isinstance(task_end, (int, float)) else last_ts_ms
            else:
                last_ts_ms = ts_ms

            if ekind == "pi.user" and isinstance(msg, dict) and not first:
                if txt := fit.text_of(msg.get("content")).strip():
                    first = txt[:120]

            if ts_ms >= hi_ms:
                if ekind == "pi.assistant" and resumed is None and _has_usage(msg):
                    resumed = ts_ms / 1000.0
                elif ekind == "pi.user" and prompted is None:
                    prompted = ts_ms / 1000.0
                continue
            if ts_ms < lo_ms:
                continue

            t_s = ts_ms / 1000.0
            if ekind in ("pi.user", "pi.tool-result", "pi.assistant"):
                # In pi-ai, `msg.timestamp` is request start time; `durationMs` gives reply duration.
                dur = (
                    (msg.get("durationMs") or 0) / 1000.0
                    if ekind == "pi.assistant" and isinstance(msg, dict)
                    else 0.0
                )
                _collect_message(msg, t_s, t_s + dur, state)
            elif ekind == "pi.compaction":
                summary = _unwrap_durable_summary(
                    fit.text_of(msg.get("content")) if isinstance(msg, dict) else ""
                )
                summaries.append(len(summary))
                if summary:
                    summary_tokens.append(max(len(summary) / 4.0, 1.0))

                raw_tid = e.get("byTaskId")
                comp_tid = (
                    str(raw_tid)
                    if raw_tid is not None
                    else sub_entry_to_comp_task.get(e.get("id"))
                )
                task = tasks.get(comp_tid) if comp_tid else None
                took = (
                    max((task["endedAt"] - task["startedAt"]) / 1000.0, 0.0)
                    if task
                    and isinstance(task.get("startedAt"), (int, float))
                    and isinstance(task.get("endedAt"), (int, float))
                    else 0.0
                )
                reason = (e.get("data") or {}).get("reason")
                if comp_tid and comp_tid in sparkjoy_comp_tasks:
                    by = "sparkjoy"
                elif reason in ("threshold", "overflow"):
                    by = "auto"
                elif reason == "manual":
                    by = "user"
                else:
                    by = "other"

                matched_v = verdict_by_comp_task.get(comp_tid) if comp_tid else None
                if matched_v and isinstance(matched_v.get("tokens"), (int, float)):
                    before = int(matched_v["tokens"])
                elif state["reqs"]:
                    u_prev = state["reqs"][-1][1]
                    before = int(u_prev[0] + u_prev[1] + u_prev[2] + u_prev[4])
                else:
                    before = None
                comps.append((t_s, took, by, before))

        if len(state["reqs"]) < 2:
            continue

        window_verdicts_raw = [
            _normalize_durable_verdict(v)
            for v in own_verdicts
            if isinstance(v.get("t"), (int, float)) and lo_ms <= v["t"] < hi_ms
        ]
        all_verdicts_norm = (
            window_verdicts_raw
            if window_verdicts_raw
            else [
                _normalize_durable_verdict(v)
                for v in own_verdicts
                if isinstance(v.get("t"), (int, float))
            ]
        )
        verdicts = sorted(
            (fit.logged_verdict(v) for v in window_verdicts_raw), key=lambda v: v.t
        )

        sessions.append(
            _finalize_session(
                state,
                comps,
                all_verdicts_norm,
                verdicts,
                harness="durable",
                path=main_path,
                session_id=str(cid),
                title=first or f"conversation {str(cid)[:8]}",
                version=None,
                summaries=summaries,
                summary_tokens=summary_tokens,
                subagent_usd=None
                if cid in subagent_unpriced
                else float(subagent_usd[cid]),
                resumed=resumed,
                prompted=prompted,
                exits=[],
                until=until,
            )
        )
    return sessions


def load_durable(root, since, until=None):
    """Load Pi Durable conversations in `[since, until)` from one store or a folder of stores."""
    out = []
    for store_dir in _durable_stores(root):
        out.extend(durable_store(store_dir, since, until))
    return out


def load(harness, source_dir, data_dir, since, until=None):
    """Load sessions for `harness` in `[since, until)`."""
    if harness == "claude":
        log_dir = data_dir / "log" if data_dir is not None else None
        return fit.load(source_dir, since, until, log_dir=log_dir)
    if harness == "pi":
        return load_pi(source_dir, data_dir, since, until)
    if harness == "durable":
        return load_durable(source_dir, since, until)
    raise ValueError(f"Unknown harness: {harness}")
