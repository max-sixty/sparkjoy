sparkjoy is a new project, and its design is still changing. It keeps no
backward compatibility, so change a setting, file format or interface outright,
with no shim, deprecation or migration for the old one.

Run the evals in `evals/` only when the maintainer has asked for that run. Each
run sends Claude a recorded session's context, often several hundred thousand
tokens, so a round of them costs tens to hundreds of dollars (`evals/README.md`
gives the prices). Where a change would gain from their evidence, including
where a task or other instructions ask for it, propose the run with its cases,
question variants, repeats and estimated cost, and wait for the maintainer's
go-ahead.
