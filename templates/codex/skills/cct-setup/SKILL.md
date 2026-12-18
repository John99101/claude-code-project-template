---
name: cct-setup
description: Detect the repository stack and propose project-specific Codex guidance.
---

Read the manifests, lockfiles, build tasks, CI and existing AGENTS.md. Find the verified setup, test, lint, type-check and build commands. Distinguish observed commands from suggestions. Ask about ambiguous or risky choices instead of guessing. Propose a compact AGENTS.md Commands section; preserve existing rules and only edit them when asked. Run only the checks appropriate to the user's request. Don't enable MCP servers, network access, approvals or hooks on the user's behalf.
