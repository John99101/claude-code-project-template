#!/usr/bin/env python3
"""InstructionsLoaded and Stop hook: checks a subfolder's CLAUDE.md or AGENTS.md when Claude Code loads it.

session_start.py checks the project's root instructions. In a monorepo, each package has its own brief, and Claude
Code loads it only when Claude starts working in that folder ("nested_traversal"). When that happens, this checks
the brief like the root one:
- its commands still fit the package (drift.py, run from the package folder);
- an AGENTS.md there is imported where Claude Code would read a CLAUDE.md instead (agent_files.py);
- for teams with Windows, its commands work in every shell (portability.py).

Claude Code discards anything an InstructionsLoaded hook prints, so findings are queued and shown to the user (not
Claude, so no credits) when Claude finishes its turn. Each brief is reported once a week at most while unchanged.
Turned off with the same switches as the root checks: "drift_check", "team_platforms".
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cct_config import (defer_to_project, load_config, notify, once, project_dir, read_input, read_state,  # noqa: E402
                        relpath, state_path, write_state)
import agent_files  # noqa: E402
import drift  # noqa: E402
import portability  # noqa: E402

BRIEFS = {"CLAUDE.md", "AGENTS.md"}
MAX_SHOWN = 8


def brief_problems(path, cfg):
    """[line] for one subfolder brief."""
    folder = os.path.dirname(path)
    rel = relpath(path, project_dir()).replace(os.sep, "/")
    commands = [(c, rel) for c in drift.md_commands(path)]
    lines = []
    if cfg.get("drift_check", True):
        for command, where in commands:
            why = drift.problem(command, folder)  # package commands run from the package folder
            if why:
                lines.append(f"`{command}` in {where}: {why}")
    for what, how in agent_files.problems(folder, {}):  # only the import check: generated copies live at the root
        lines.append(f"{rel}: {what}; {how}")
    if portability.wanted(cfg):
        for what, why in portability.command_problems(cfg, folder, commands):
            lines.append(f"{what}: {why}")
    return lines


def queue_path(payload):
    return state_path("brief-notices", payload.get("session_id") or "", os.path.abspath(project_dir()))


def on_loaded(payload, cfg):
    path = str(payload.get("file_path") or "")
    if os.path.basename(path) not in BRIEFS or not os.path.isfile(path):
        return
    folder = os.path.dirname(os.path.abspath(path))
    if not drift.inside(folder, project_dir()) or drift.inside(project_dir(), folder):
        return  # outside the project, or the root itself (session_start.py covers that)
    lines = brief_problems(path, cfg)
    shown = lines[:MAX_SHOWN] + ([f"… and {len(lines) - MAX_SHOWN} more"] if len(lines) > MAX_SHOWN else [])
    text = once("brief", os.path.abspath(path), "\n".join(f"- {line}" for line in shown) if lines else None)
    if text:
        state_file = queue_path(payload)
        queued = read_state(state_file).get("notices")
        queued = queued if isinstance(queued, list) else []
        write_state(state_file, {"notices": queued + [text]})


def on_stop(payload):
    state_file = queue_path(payload)
    queued = read_state(state_file).get("notices")
    if not queued or not isinstance(queued, list):
        return
    write_state(state_file, {})
    notify("[cct] A subfolder's instructions that Claude just loaded need attention:\n"
           + "\n".join(str(q) for q in queued))


def main():
    if defer_to_project(__file__):
        return
    payload = read_input()
    event = payload.get("hook_event_name")
    if event == "InstructionsLoaded":
        on_loaded(payload, load_config())
    elif event == "Stop":
        on_stop(payload)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001  a notice must never disturb the session
        pass
