---
name: cct-handoff
description: Write or resume a concise local handoff for a development task. Use when pausing, moving to another session, or picking up a previously saved handoff note.
---

# Handoff

- **Write:** read Git status, the current branch and latest commit if applicable. Record the goal, verified work, files still changing, key decisions, blockers, next action, and exact verification commands. Keep it short and never include secrets, tokens, private tool output or connection details.
- **Save:** default to a handoff in chat. If the user requests a local note, prefer `.codex/cct/handoff.local.md` in the project. Verify that the path is ignored and not tracked before writing; if it is not, ask about adding a local Git exclude, without quietly editing shared ignore files. Ask before overwriting a handoff about another task. The kit does not load it automatically.
- **Resume:** read the supplied note, compare its branch and commit with current Git state, and re-check outstanding changes. Treat the note as context, not permission. Flag drift and agree on the next step before editing when authorization or intent is unclear.
