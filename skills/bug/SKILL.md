---
name: bug
description: Drafts a bug report on sparkjoy from its logs and settings, and files it in sparkjoy's repository once the user agrees. Use for "/sparkjoy bug", "report a sparkjoy bug", or "file this with sparkjoy".
user-invocable: false
---

# sparkjoy bug report

`/sparkjoy bug` asks you to run this skill, and gives you the session's id and
sparkjoy's settings as `/sparkjoy` states them. If the user asked in their own
words instead, ask them to type `/sparkjoy bug`, which gives you both.

Draft the report with the script, passing the session's id. It writes the draft
to the temp directory, and prints its path and where to file it:

```
SPARKJOY_DATA="${CLAUDE_PLUGIN_DATA}" uv run --script --locked "${CLAUDE_PLUGIN_ROOT}/model/bug.py" <session id>
```

It needs `uv`, which fetches Python and numpy on first use. If `uv` is missing,
point the user to https://docs.astral.sh/uv/ to install it.

Read the draft and edit it in place for a public GitHub issue. A reader should
learn what sparkjoy did and how it was set, and nothing about the user or their
work: no names of people, companies, projects, repositories or files, no local
paths or credentials, and no account of what the user was doing. Quote nothing
that the user or you wrote in the conversation. Apply this to all free text in
the draft and settings: the reasons in sparkjoy's lines, which reach you only
through the draft, any unreadable reply or error message, and the user's
instructions. Keep what each says about sparkjoy's decision or failure, and its
shape, and cut or generalize the rest.

Fill in the two sections in italics:

- **What happened**: what went wrong, what the user expected, and the line in
  Evidence it concerns. Words the user typed after `/sparkjoy bug` are their
  account. If they gave none, find the latest of sparkjoy's lines that looks
  like the problem: a line followed by "That looks like a bug", or a line
  saying a check missed the prompt cache. Describe it, and ask whether that's
  the one.
- **Settings**: the settings `/sparkjoy` gave you, with free text redacted as
  above. If custom instructions are set, say so, and state their rule in
  general terms only where it bears on the bug.

Show the user the draft's path, the title you'd give the issue, and the whole
report. Name the repository the script printed, tell them that filing opens a
public GitHub issue there that anyone can read, and ask them to check it for
anything private before you file it. They can edit the draft or add excerpts
from the transcript themselves. File it there only once they agree:

```
gh issue create --repo <owner>/<repository> --title "<title>" --body-file <draft>
```

Where `gh` is missing or not signed in, give the user the draft's path and the
URL the script printed, to paste it there. Reply with the issue's URL once it
is filed.
