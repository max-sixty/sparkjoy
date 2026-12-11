---
name: bug
description: Drafts a bug report on sparkjoy from its logs and settings, and files it in sparkjoy's repository once the user agrees. Use for "/sparkjoy bug", "report a sparkjoy bug", or "file this with sparkjoy".
allowed-tools: Bash(uv run --script --locked "${CLAUDE_PLUGIN_ROOT}/model/bug.py" *)
---

# sparkjoy bug report

`/sparkjoy bug` and `/sparkjoy:bug` run this skill. Its arguments hold the words
the user typed after the command, their account of the problem, and then
sparkjoy's settings as `/sparkjoy` states them. If you weren't given the
settings, as when the user asked in their own words, ask them to type
`/sparkjoy bug`, which passes them.

Draft the report with the script. Run it with the Bash tool, on its own, with no
`cd` or other command joined to it: this skill lets only it run without asking
the user's permission. It prints the draft, and then where to file it:

```
uv run --script --locked "${CLAUDE_PLUGIN_ROOT}/model/bug.py" --data "${CLAUDE_PLUGIN_DATA}" "${CLAUDE_SESSION_ID}"
```

It needs `uv`, which fetches Python and numpy on first use. If `uv` is missing,
point the user to https://docs.astral.sh/uv/ to install it.

Edit the draft for a public GitHub issue. A reader should learn what sparkjoy
did and how it was set, and nothing about the user or their work: no names of
people, companies, projects, repositories or files, no local paths or
credentials, and no account of what the user was doing. Quote nothing that the
user or you wrote in the conversation. Apply this to all free text in the draft
and settings: the reasons in sparkjoy's lines, which reach you only through the
draft, any unreadable reply or error message, and the user's instructions. Keep
what each says about sparkjoy's decision or failure, and its shape, and cut or
generalize the rest.

Fill in the two sections in italics:

- **What happened**: what went wrong, what the user expected, and the line in
  Evidence it concerns, if any. If the user gave no account, find the latest of
  sparkjoy's lines that looks like the problem: a line followed by "That looks
  like a bug", or a line saying a check missed the prompt cache. Describe it,
  and ask whether that's the one. Where the draft says no transcript evidence
  was available, ask the user what went wrong if they haven't said.
- **Settings**: the settings `/sparkjoy` gave you, with free text redacted as
  above. If custom instructions are set, say so, and state their rule in
  general terms only where it bears on the bug.

Show the user the title you'd give the issue and the whole report as you would
file it. Name the repository the script printed, tell them that filing opens a
public GitHub issue there that anyone can read, and ask them to check it for
anything private before you file it. They can ask for changes, or add excerpts
from the transcript themselves. File it there, or post anything else there such
as a comment, only once they agree, with the report as they last saw it. Close
the heredoc with a word that appears nowhere in the report, such as
`SPARKJOY_REPORT_END`:

```
gh issue create --repo <owner>/<repository> --title "<title>" --body-file - <<'<word>'
<the report>
<word>
```

Where `gh` is missing or not signed in, or the command is refused or denied,
give the user the URL the script printed, to paste the report there. Reply with
the issue's URL once it is filed.
