---
name: cct-check
description: Run the project's established lint, type and test checks and report exact outcomes. Use before handoff or to investigate a failing check.
---

# Check the project

1. Read the applicable `AGENTS.md`, then CI and task manifests. Pick the narrowest checks that cover the requested files or behaviour. Respect the package working directory in a monorepo.
2. Run the existing lint, type and test commands that apply. Do not invent a command, install missing software without approval, or broaden the scope just to get a result. If a command has to be skipped, say why.
3. Capture the exact command, pass/fail, and a short first actionable error. Separate failures introduced by these changes from those you cannot attribute. If the user asks for a fix, fix only related issues, retain meaningful test assertions, and rerun checks.
4. Report in a short table with **Passed**, **Failed**, or **Not run**. If the user only asked for a check, do not edit files. Never say a test passed unless you observed it.
