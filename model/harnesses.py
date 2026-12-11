"""Harness adapters for sparkjoy's report: Claude Code, Pi, and Pi Durable.

Claude Code sessions come from `fit.load`; Pi sessions and Pi Durable sessions
(exported to Pi's session/log JSONL format by `pi/report.ts` through
`@earendil-works/pi-durable`'s read-only `Storage` API) both read through
`load_pi`, producing the same `fit.Session` objects for `fit.py` and `report.py`.
"""

import json
import os
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import fit

# Pi's default `reserveTokens` (`DEFAULT_COMPACTION_SETTINGS` in `@earendil-works/pi-coding-agent`).
PI_RESERVE = 16_384


def _pi_agent_dir():
    return Path(os.environ.get("PI_CODING_AGENT_DIR") or Path.home() / ".pi" / "agent")


@dataclass(frozen=True)
class Harness:
    """What differs between Claude Code, Pi, and Pi Durable in the report."""

    name: str
    label: str
    arms: dict  # {arm_key: display_label}, in column order
    user_compact: str  # "/compact" or "manual compaction"
    config_bias_hint: str
    boundary_hint: str
    miss_hint: str
    unasked_hint: str
    refusal_hint: str

    @property
    def has_default(self):
        return "default" in self.arms

    @property
    def subject(self):
        return "Claude" if self.has_default else "the model"

    @property
    def possessive(self):
        return f"{self.subject}'s"

    def made_by(self, origin):
        if origin == "sparkjoy":
            return "sparkjoy"
        if origin in ("auto", "idle"):
            return self.label
        if origin == "user":
            return self.user_compact
        return "another tool" if self.has_default else "another extension"

    def who_label(self, origin):
        if origin == "auto":
            return f"{self.label}, at its own threshold"
        if origin == "idle":
            return f"{self.label}, in an idle session"
        name = self.made_by(origin)
        return name if name.startswith("/") else name.capitalize()

    def event_what(self, origin):
        name = self.made_by(origin)
        return f"{name} ran" if origin == "user" else f"{name} compacted"

    def default_projects(self):
        if self.name == "claude":
            return fit.PROJECTS
        if self.name == "pi":
            return _pi_agent_dir() / "sessions"
        return None

    def default_data(self):
        if self.name == "claude":
            return fit.DATA
        env = os.environ.get("SPARKJOY_DATA")
        if env:
            return Path(env)
        if self.name == "pi":
            return _pi_agent_dir() / "sparkjoy"
        return None


HARNESSES = {
    "claude": Harness(
        name="claude",
        label="Claude Code",
        arms={
            "ran": "With sparkjoy",
            "default": "400k default",
            "full": "Full 1M window",
        },
        user_compact="/compact",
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
        arms={"ran": "With sparkjoy", "full": "Without sparkjoy"},
        user_compact="/compact",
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
        arms={"ran": "With sparkjoy", "full": "Without sparkjoy"},
        user_compact="manual compaction",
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


def _infer_window_and_auto(records, comps):
    """Resolve `(window, auto)` from logged sparkjoy records (`verdict`, `session.compact`,
    `session.end`), else observed auto-compactions, else defaults."""
    window = compacts_at = None
    for r in reversed(records):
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
    if window is not None:
        return window, compacts_at if compacts_at is not None else window
    if compacts_at is not None:
        return compacts_at + PI_RESERVE, compacts_at
    auto_before = [before for _, _, by, before in comps if by == "auto" and before]
    if auto_before:
        auto = int(min(auto_before))
        return auto + PI_RESERVE, auto
    return fit.WINDOW, fit.AUTO


def _has_usage(msg):
    if not isinstance(msg, dict) or msg.get("stopReason") in ("error", "aborted"):
        return False
    u = msg.get("usage") or {}
    return any(
        (u.get(k) or 0) > 0 for k in ("input", "cacheRead", "cacheWrite", "output")
    )


def _pi_session_files(root):
    if not root or not root.exists():
        return []
    # Pi names session files `<ISO creation time>_<id>.jsonl`, so sorting by name places parents
    # before forks without opening every file.
    return sorted(
        (p for p in (*root.glob("*.jsonl"), *root.glob("*/*.jsonl")) if p.is_file()),
        key=lambda p: (p.name, str(p)),
    )


def pi_transcript(path, log_dir, since, until=None, seen_ids=None, harness="pi"):
    """Read one Pi-format session JSONL file in `[since, until)` into a `fit.Session`, or None.
    `seen_ids`, when passed across a sessions folder, drops entries copied into forked sessions."""
    lo_t = since.timestamp() if since else float("-inf")
    hi_t = until.timestamp() if until else float("inf")
    session_id = version = title = first = fallback_first = None
    reqs, usages, prompts, said, failed = [], [], [], [], {}
    models, apis = Counter(), Counter()
    bounds = []  # (t, entry_id, from_hook, before)
    summaries, summary_tokens = [], []
    subagent_usd, subagent_unpriced = 0.0, False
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
            if msg.get("role") == "user":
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
            role = msg.get("role") if isinstance(msg, dict) else None
            if role == "user":
                prompts.append(entry_t)
                if txt := fit.text_of(msg.get("content")).strip():
                    said.append((entry_t, txt, False))
            elif role == "toolResult":
                if msg.get("isError") and msg.get("toolCallId"):
                    failed[msg["toolCallId"]] = fit.text_of(msg.get("content"))[:200]
            elif role == "assistant" and _has_usage(msg):
                dur = (msg.get("durationMs") or 0) / 1000.0
                req_t = entry_t - dur if dur > 0 else entry_t
                u = msg.get("usage") or {}
                inp = int(u.get("input") or 0)
                read = int(u.get("cacheRead") or 0)
                write = int(u.get("cacheWrite") or 0)
                out = int(u.get("output") or 0)
                w1h = int(u.get("cacheWrite1h") or 0)
                w5m = max(0, write - w1h)
                models[msg.get("model") or ""] += 1
                apis[msg.get("api") or ""] += 1
                usages.append(u)
                reads, calls = set(), {}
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
                reqs.append(
                    [
                        req_t,
                        (inp, read, write, w5m, out, w1h),
                        msg.get("stopReason") == "stop",
                        reads,
                        entry_t,
                        calls,
                    ]
                )
        elif etype == "compaction":
            summary = e.get("summary") or ""
            summaries.append(len(summary))
            out_tok = (e.get("usage") or {}).get("output") or 0
            if out_tok > 0:
                summary_tokens.append(float(out_tok))
            elif summary:
                summary_tokens.append(max(len(summary) / 4.0, 1.0))
            bounds.append(
                (entry_t, eid, bool(e.get("fromHook")), e.get("tokensBefore"))
            )
        elif etype == "usage" and e.get("kind") == "subagent":
            usd = _subagent_cost(e.get("usage") or {})
            if usd is None:
                subagent_unpriced = True
            else:
                subagent_usd += usd

    if len(reqs) < 2:
        return None

    session_id = session_id or path.stem
    all_records = fit.logged(session_id, "0", log_dir=log_dir) if log_dir else []
    records = [r for r in all_records if r.get("t") and fit.epoch(r["t"]) >= lo_t]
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

    comps = []
    for ct, entry_id, from_hook, before in bounds:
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
            by = "auto"
        comps.append((ct, took, by, before))

    model = models.most_common(1)[0][0]
    primary_api = apis.most_common(1)[0][0]
    explicit_ttl = _infer_ttl(usages, raw_verdicts)
    if explicit_ttl is None:
        w5 = sum(q[1][3] for q in reqs)
        wt = sum(q[1][2] for q in reqs)
        price_ttl = 300 if 2 * w5 >= wt else 3600
    else:
        price_ttl = explicit_ttl
    derived = derive_prices(usages, model, price_ttl)
    _normalize_implicit_cache(reqs, derived, primary_api)
    window, auto = _infer_window_and_auto(records or all_records, comps)

    default_title = (
        f"conversation {session_id[:8]}" if harness == "durable" else "untitled"
    )
    mode, lifecycle_logged = fit.session_mode(records, verdicts, comps)
    return fit.session(
        reqs,
        comps,
        sorted(prompts),
        failed,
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
        subagent_usd=None if subagent_unpriced else subagent_usd,
        title=" ".join((title or first or fallback_first or default_title).split()),
        model=model,
        version=version,
        background=False,
        verdicts=verdicts,
        samples=[],
        lines=[],
        said=sorted(said),
        summaries=summaries,
        resumed=resumed,
        until=until.timestamp() if until else float("inf"),
        mode=mode,
        lifecycle_logged=lifecycle_logged,
    )


def load_pi(root, data_dir, since, until=None, harness="pi"):
    """Load Pi-format sessions modified since `since` from `root`, deduplicating /fork entries."""
    files = [
        p for p in _pi_session_files(root) if p.stat().st_mtime >= since.timestamp()
    ]
    if not files:
        return []
    log_dir = data_dir / "log" if data_dir is not None else None
    seen_ids = set()
    found = [
        pi_transcript(p, log_dir, since, until, seen_ids=seen_ids, harness=harness)
        for p in files
    ]
    return [s for s in found if s is not None]


def load(harness, source_dir, data_dir, since, until=None):
    """Load sessions for `harness` in `[since, until)`."""
    if harness == "claude":
        return fit.load(source_dir, since, until)
    return load_pi(source_dir, data_dir, since, until, harness=harness)
