---
name: cct-setup
description: Detect the project stack and plan a minimal Codex setup. Use after installing the kit or when you want to revise project guidance, local checks, or user-wide defaults.
---

# Set up the Codex Project Kit

1. **Choose the scope.** Project changes belong in the repository. User-wide guidance belongs in `$CODEX_HOME/AGENTS.md` (`~/.codex/AGENTS.md` by default); keep project-specific commands out of it. If the scope is unclear, ask before writing.
2. **Read before changing.** Read the applicable `AGENTS.md`, the installed `cct/AGENTS.template.md` under `.codex/` or `$CODEX_HOME`, and team guidance in README, CONTRIBUTING or CLAUDE.md when present. Keep existing instructions and ask about any contradiction. Do not edit Claude's files.
3. **Detect, don't guess.** Read manifests, lockfiles, task files and CI workflows for the actual test, lint, type and build commands. For a monorepo, map commands to the package folder where they run. Record unevidenced tooling as unknown. Do not install anything as part of detection.
4. **Show a plan.** Propose only confirmed commands and conventions, the files to edit, and any decisions needed. Ask before changing user-wide settings, approval rules, or executable hooks. Keep secrets out of instructions and configs; do not introduce MCP servers or change permissions as part of this skill.
5. **Apply and verify.** Merge agreed guidance into a brief Commands and Working agreements section. When important details differ by package, use a nested `AGENTS.md` instead of duplicating the root. Validate changed config files and, if authorized, run the shortest relevant command. Do not change production code to make setup verification pass.
6. **Finish.** List what changed, verified commands and anything untested. If hook definitions changed, ask the user to review them in `/hooks` after restarting Codex; do not trust them yourself. Optional project Stop checks are opt-in, local, and should contain only one reviewed argument array; see the kit's Codex guide. Never commit or push during setup.
