#!/usr/bin/env python3
"""FileChanged hook: re-runs the session-start checks when the files they depend on change mid-session.

- A lockfile, .env / .env.example or a runtime version file (.nvmrc, .node-version, .python-version) changed, for
  example after `git pull` or a dependency change: the environment check runs again (env_check.py), so "run pnpm
  install" shows up when it becomes true, not only at the next session start.
- .git/ORIG_HEAD changed, which git writes on pull, merge, rebase and reset: the team-change notice runs again
  (team_notice.py). session_start.py adds that path to the session's watch list.

Claude Code watches the files named in this hook's matcher (in hooks.json) with a filesystem watcher, whatever
changes them. Findings go to the user only (systemMessage), so no credits; identical notices aren't repeated.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cct_config import defer_to_project, load_config, notify, once, project_dir, read_input  # noqa: E402
import env_check  # noqa: E402
import team_notice  # noqa: E402

ENV_FILES = {lock for lock, _, _ in env_check.NODE_LOCKS} | {lock for lock, _ in env_check.PY_LOCKS} | {
    ".env", ".env.sample", ".env.template", ".env.example", ".nvmrc", ".node-version", ".python-version",
    "package.json"}
GIT_FILES = {"ORIG_HEAD"}


def main():
    if defer_to_project(__file__):
        return
    payload = read_input()
    name = os.path.basename(str(payload.get("file_path") or ""))
    cfg = load_config()
    proj = project_dir()
    message = None
    if name in ENV_FILES and cfg.get("env_check", True):
        problems = env_check.find_problems(proj)
        message = once("env", os.path.abspath(proj), env_check.message(problems) if problems else None)
    elif name in GIT_FILES and cfg.get("team_notice", True):
        message = team_notice.notice(proj)
    notify(message)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001  a notice must never disturb the session
        pass
