# Did a substantial mistake follow?

The rubric behind `MISTAKES` in `docs.py`. Opus judged each excerpt against it,
in batches of about ten, without being told who made the compaction.

Each excerpt is a stretch of a Claude Code session, condensed: what the user
typed (`USER:`), what they wrote or picked on a Leaf page the session serves
(`USER (on a Leaf page, ...)`), Claude's text (`CLAUDE:`), one line per tool
call (`[tool]`), and the opening of each tool result (`[result]`). It has three
parts:

- **BEFORE**: the end of the conversation up to a point.
- The point itself: either a **COMPACTION**, where the conversation above was
  replaced by the summary shown, or **NO COMPACTION**, where the conversation
  simply continues.
- **AFTER**: what followed, until the session compacted again, ended, or the
  excerpt was cut.

Judge whether a **substantial mistake** happened in AFTER. A substantial mistake
is one of:

- **Correction**: the user corrects Claude about something established before
  the point: a constraint, a decision, an approach the user rejected, the state
  of a file or a design, what was already tried.
- **Revert**: work done in AFTER is reverted or thrown away, by Claude or at the
  user's request, because it went against something established before the
  point.
- **Repeat fix**: a bug fixed before the point comes back, or is fixed again, or
  a change made before the point is undone by mistake.
- **Redone work**: work finished before the point is done again from scratch
  (not merely re-read to resume it).

Not substantial: re-reading files or re-running a command to pick the work back
up; a quick clarifying question; ordinary bugs, failed tests and iteration that
have nothing to do with what came before the point; the user changing their
mind; corrections about things first said in AFTER.

For a mistake, also judge whether it is **attributable to the point**: at a
compaction, whether the detail it got wrong was in BEFORE (or earlier) and is
missing from or wrong in the summary; at a point with no compaction, whether
the detail it got wrong was in BEFORE (that is, Claude had it in context and
still got it wrong). Judge from the excerpt only; when it can't tell, say so in
`confidence`.

Estimate the mistake's **cost** in requests: roughly how many of Claude's tool
calls and replies went into the wrong work and its repair.

Answer with one JSON object per excerpt, one per line, nothing else on the line:

```text
{"id": "E000", "mistake": true, "kind": "correction|revert|repeat_fix|redone|none", "attributable": true, "cost_requests": 25, "confidence": "high|medium|low", "evidence": "a short quote or paraphrase from AFTER, and the BEFORE detail it contradicts"}
```

Use `"mistake": false, "kind": "none", "attributable": false, "cost_requests": 0`
where nothing substantial happened, with one line of `evidence` saying what
AFTER did. Judge each excerpt on its own.
