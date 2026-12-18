# Codex project and user installs

The Claude installer remains the default. From a Project Kit checkout, add the
Codex base configuration explicitly:

```sh
python3 install.py --tool codex --project /path/to/your-repo --dry-run
python3 install.py --tool codex --project /path/to/your-repo
python3 install.py --tool codex --global
```

On Windows use `py -3 install.py ...` or `./install.ps1 ...`. Project hooks use
`python3` on all platforms, so install the Python launcher that provides it.
Use a recent Codex with native hooks and custom agents, and install to the Git
root so project hooks also work from subdirectories. For a non-Git project,
start Codex from the installation directory. The global option is **per OS
user**, not machine-wide administrator policy.

| Feature | Project | User |
| --- | --- | --- |
| Guidelines | `AGENTS.md` | `$CODEX_HOME/AGENTS.md` |
| Skills | `.agents/skills/cct-*/SKILL.md` | `~/.agents/skills/cct-*/SKILL.md` |
| Agents | `.codex/agents/cct-*.toml` | `$CODEX_HOME/agents/cct-*.toml` |
| Hooks | `.codex/hooks.json` | `$CODEX_HOME/hooks.json` |

`CODEX_HOME` defaults to `~/.codex`. Existing `AGENTS.md` is never overwritten
on install. If you already have one, review the kit guidance in
`.codex/cct/AGENTS.template.md` (or `$CODEX_HOME/cct/AGENTS.template.md`) and
merge any recommendations you want. The guidelines do not change the sandbox,
command approval rules, or permissions.

Restart Codex, review the hook definitions via `/hooks` in the CLI (or the hook
review UI in the app) and only trust the hooks you want to run. Use
`$cct-setup` to detect the stack and propose project commands. The other skills
are `$cct-check`, `$cct-review` and `$cct-write-tests`. The four native
`cct-*` roles use Codex agent definitions, not Claude model or tool names.

The session hook supplies a short reminder. Project installs also support an
**optional** Stop check: create `.codex/cct/checks.local.json` containing a JSON
argv array, for example `["python3", "-m", "unittest", "discover"]`. Keep that
file out of Git (e.g. via your local exclude file); review the command before
enabling the hook. It runs without a shell, with a 60-second timeout, and asks
for one continuation on failure. Global installs never run project checks
automatically. Claude's plugin, status line, MCP setup and other specialized
hooks are not ported by this base installer.

Use the same scope with `--update` or `--uninstall`. Updates preserve edited
files and local checks; uninstall only removes still-unmodified managed files
and exact hook entries. If you edit a kit hook, it becomes yours to maintain.
`--dry-run` works with every operation.

References: [Codex hooks](https://developers.openai.com/codex/hooks),
[skills](https://developers.openai.com/codex/skills),
[custom agents](https://developers.openai.com/codex/subagents/).
