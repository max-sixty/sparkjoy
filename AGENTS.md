sparkjoy is a new project, and its design is still changing. It keeps no
backward compatibility, so change a setting, file format or interface outright,
with no shim, deprecation or migration for the old one.

Write user-facing text (what `/sparkjoy` prints, the status row, the report,
the README above its cost model) in plain words a user understands on first
reading. Say what sparkjoy does and why in everyday terms rather than the cost
model's vocabulary, and avoid sentences a user has to puzzle over. Matching the
code is not enough: when reviewing a change to such text, judge whether it reads
plainly, and raise wording that doesn't.

Write the project name in all lowercase (`sparkjoy`), including at the start of
a sentence. Call the judge behind sparkjoy checks "the model" rather than bare
"Claude", which readers can mistake for Claude Code's own assistant. In
user-facing text and docs, call the request in which sparkjoy asks the model
whether to compact a **check** (even where the code names it `question`) and the
model's answer a **verdict**. Use plain "check" unless the
text distinguishes a turn-end check from an idle check, and write "cost of
checks", "including checks" or "cached reads for those checks" rather than noun
stacks like "check costs" or "check reads".

In user-facing text, reports, and charts, call work done per dollar
**efficiency** (defined on its first use outside a headline or TL;DR), use **work done** (and
**request effectiveness** for a single request in the model) for the numerator,
**cost per unit of effectiveness** only for the minimized mathematical objective
$J(X)$, and **most efficient threshold** for $X^*(\beta)$. Reserve "savings" for
dollar cost rather than reductions in $J(X)$.

Run the evals in `evals/` only when the maintainer has asked for that run. Each
run sends Claude a recorded session's context, often several hundred thousand
tokens, so a round of them costs tens to hundreds of dollars (`evals/README.md`
gives the prices). Where a change would gain from their evidence, including
where a task or other instructions ask for it, propose the run with its cases,
question variants, repeats and estimated cost, and wait for the maintainer's
go-ahead.

Weave links into prose rather than appending parenthetical tags like
`([methodology](#…))` or `([details](…))`; academic citations in parentheses are
fine.
