---
name: cct-review
description: Review changes without editing them, with prioritized findings, concrete fixes and test gaps. Use when asked to examine a diff, branch or specific files.
---

# Review changes

1. Use the user's diff or range. If no range is given, read `git status --short`, `git diff HEAD --stat`, and `git diff HEAD`; include relevant untracked files from status separately. Read surrounding code and applicable `AGENTS.md` instructions, not just changed lines.
2. Check for broken behaviour, edge cases, regressions, missing tests, and documented conventions. For input handling, authorization, files, shell commands, secrets, or dependency changes, add a read-only defensive security pass. If subagents are available and delegation is allowed, use `cct-reviewer` and `cct-security-auditor` for distinct passes; otherwise do them yourself. Do not send project data to external tools or services without approval.
3. Verify suspected issues against the code or existing local tests within scope. Findings should describe the trigger, observed or likely impact, and a concrete safe fix. Do not create exploit payloads or invasive tests.
4. De-duplicate and rank by severity, with `path:line` for each finding. Report any gaps in verification. If there are no actionable findings, say so plainly. Do not modify files, post a review, or create a pull request.
