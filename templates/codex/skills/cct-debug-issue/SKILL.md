---
name: cct-debug-issue
description: Reproduce, isolate and fix an unexpected behaviour or failing test without guessing. Use when the cause of an error or regression is not clear.
---

# Debug an issue

1. Get the exact observed result, expected result, command and minimal input. Read applicable `AGENTS.md` and reproduce locally if the operation is safe. For a potentially destructive command or a live service, use a harmless fixture instead. If you cannot reproduce it, separate evidence from guesses and ask only for what is missing.
2. Read the full error and trace it to the relevant component. Use the diff and relevant history to narrow the cause. Check one hypothesis at a time with the smallest local diagnostic or fixture. Remove any temporary logging.
3. Fix the cause only when asked to change code. Use `$cct-write-tests` to capture a regression that fails before and passes afterwards. If you can only offer a workaround, mark it as one.
4. Summarize the cause, fix and exact verification. Name outstanding issues and paths that were not tested.
