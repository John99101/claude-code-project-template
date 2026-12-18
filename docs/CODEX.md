# Codex project and user installs

Claude Code remains the default. Use Python 3.8+ and a recent Codex with native
hooks and custom agents. No extra Python dependencies are required.

```sh
python3 install.py --tool codex --project /path/to/your-repo --dry-run
python3 install.py --tool codex --project /path/to/your-repo
python3 install.py --tool codex --global
```

On Windows use `py -3 install.py ...` or `./install.ps1 ...`. The Windows hook
override selects `py -3` if it works, then `python` on PATH. It assumes
Codex's PowerShell hook shell; the installer does not embed an absolute Python
path in shared project settings. Install at the Git root for the local Stop
check. The global option is **per OS user**, not administrator policy.

| Feature | Project | User |
| --- | --- | --- |
| Guidelines | `AGENTS.md` | `$CODEX_HOME/AGENTS.md` |
| Skills | `.agents/skills/cct-*/SKILL.md` | `~/.agents/skills/cct-*/SKILL.md` |
| Agents | `.codex/agents/cct-*.toml` | `$CODEX_HOME/agents/cct-*.toml` |
| Hooks | `.codex/hooks.json` | `$CODEX_HOME/hooks.json` |

`CODEX_HOME` defaults to `~/.codex`. Existing `AGENTS.md` is never overwritten
on install. If only shared Claude guidance exists, the installer snapshots
`CLAUDE.md` and/or `.claude/CLAUDE.md` into `AGENTS.md`. It expands
in-project `@` imports relative to the importing file, up to four hops, and
marks imports it skips, such as home files, outside paths, cycles and
`CLAUDE.local.md`. The installer never edits either Claude file or adds an
import to it. The shared-instructions check reports a stale snapshot and
points to `--update`, which refreshes only an untouched, installer-owned
copy. If you already have `AGENTS.md`, review the optional kit guidance in
`.codex/cct/AGENTS.template.md` (or `$CODEX_HOME/cct/AGENTS.template.md`).

Use `$cct-setup` to propose project commands. Other skills: `$cct-check`,
`$cct-review`, `$cct-write-tests`, `$cct-debug-issue`, `$cct-spec`,
`$cct-handoff`, and `$cct-release-notes`. The four native `cct-*` roles are
generated from the shared agent sources. To update those generated files, run
`python scripts/generate_codex_agents.py`.

## Hook scope and trust

- PreToolUse reuses the kit shell and file guards for Codex Bash and
  `apply_patch`. An enabled guard's `deny` is a native deny. A guard's
  `ask` follows `codex_ask`: `"warn"` (default) continues the normal Codex
  flow and shows a user-facing `systemMessage`; `"deny"` denies the call;
  `"allow"` is silent. None of these overrides the Codex sandbox or its own
  approvals. The [hooks docs](https://learn.chatgpt.com/docs/hooks) say
  PreToolUse does not support `permissionDecision: "ask"` and
  `PermissionRequest` can only act on an approval Codex is already raising.
- Customize policy through the kit config, not by editing installed scripts.
  The guards read `.claude/cct.json` (or the same fallbacks as the Claude
  hook config loader). `guard_level`, `protected_paths`, `test_guard` and
  `protect_lockfiles` apply alongside `codex_ask`. Personal Claude pins do
  not apply to Codex. A visited repo's config may weaken a user-scoped
  install's guard defaults. The hook warns the user once per session about
  that downgrade. The user install keeps only a hashed session marker under
  `$CODEX_HOME/cct/notices/` (deleted after 7 days); without a session ID or
  writable state the warning may repeat. Project settings are not an administrator policy.
- PostToolUse gives a user-facing dependency reminder. By default the adapter
  does not send registry requests. Set `dependency_check: false` in the kit
  config to disable dependency notices and lookups. Setting
  `CCT_CODEX_DEPENDENCY_LOOKUP=1` in the Codex environment opts into registry
  lookups of recognized package names before dependency installs. No notice is added to model context by
  default. These guards are not a substitute for the sandbox.
- The optional **project-only** Stop check reads
  `.codex/cct/checks.local.json`, a JSON argv array such as
  `["python3", "-m", "unittest", "discover"]`. Create it yourself only after
  reviewing the executable and arguments. The installer locally excludes it
  via Git's `info/exclude`; it never edits `.gitignore`. The hook refuses
  tracked files, linked files, or an unverifiable Git index. It runs without a
  shell, suppresses child input/output, times out after 60 seconds, and asks for
  at most one continuation on failure. Global installs never run this check.
  Do not point it at unreviewed repo code, which can still change after a pull.

Project hooks execute code from the repository. Codex documents trust of the
**hook definition**; the docs do not say it hashes every script the command
might load. A short command checks the SHA-256 of `hook_loader.py`; that
loader verifies the installed lifecycle and bundled helpers. Both execute
the bytes they checked, not a second read or cached bytecode. If any file
changes, the kit checks are skipped and the user sees a warning each time.
The Codex sandbox and approvals still apply, but the kit is not protecting
the call. Use config for policy changes. After an unexpected change, review
the files and restore or resolve modified kit scripts before using
`python3 install.py --tool codex --update` (add `--global` for a user
install). Restart Codex and re-review the new definition in `/hooks`.
The installer does not grant trust on your behalf. This does not sandbox a
reviewed hook or secure a compromised Python/PATH.

### Manual check in a real Codex session

1. In a disposable checkout, install the Codex kit. Open `/hooks`, inspect
   the commands and review/trust the kit hooks.
2. Trigger the guards with harmless attempts in that checkout. Check that
   an ordinary command runs, a workflow edit warns without a kit denial,
   and a sensitive-file edit is denied. Use only a dummy file, not secrets.
3. Pull a commit that changes a kit helper without updating the hook
   definition. Check the user sees the integrity warning, the modified
   helper is not run and Codex's usual sandbox/approval flow still applies.
   Apply the reviewed kit update and re-review the definition.
4. If testing Stop or dependency notices, use a harmless local check and
   leave external package lookups disabled.

The unit suite covers hook replies and the installed command outside Codex.
Check the real client's warning and trust UI separately; no model session
is needed for the automated tests. CI should pass on Ubuntu, macOS and
Windows before merge.

## Updating and removal

Reuse `--project DIR` or `--global` with `--update`, `--uninstall`, or
`--dry-run`. Updates preserve edited files and local checks. Uninstall removes
owned unchanged files, exact owned hook groups, and only the Git exclusion
added by the installer; the check file itself stays. Existing hook formatting
is restored if the remaining configuration matches the pre-install file.
User changes win otherwise. Global uninstall also removes the session
markers under `$CODEX_HOME/cct/notices/`.
Existing hook bytes are backed up in Git metadata where available, or in a
local backup under the kit directory. Never commit the backup, local checks,
or a handoff containing private notes.

## What isn't ported

No Claude plugin, status line, MCP auto-configuration, transcript-based claim
check, shell-based done gate, personal Claude MCP/trifecta state, or automatic
handoff reminder. Codex transcripts do not have the same documented schema as Claude's, and the optional local
Stop check deliberately does not inherit commands from a project's Claude
settings. There is no SessionStart reminder, and the Codex installer does not
automatically commit, publish, or modify other agents' configurations.

References: [Codex hooks](https://learn.chatgpt.com/docs/hooks),
[skills](https://learn.chatgpt.com/docs/build-skills),
[custom agents](https://learn.chatgpt.com/docs/agent-configuration/subagents), and
[Claude imports](https://code.claude.com/docs/en/memory#import-additional-files).
