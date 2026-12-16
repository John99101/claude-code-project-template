#!/usr/bin/env python3
"""Status line: model · folder (branch) · session cost · context used · guard level · setup state.

Registered as "statusLine" in settings.json. Claude Code passes session info as JSON on stdin, including the session's
cost as it estimates it (cost.total_cost_usd) and how full the context is (context_window.used_percentage, counted
against the auto-compact window). Models get less reliable as the context fills ("context rot"), so from
CONTEXT_HINT percent on the status line suggests /handoff and a fresh session. Hide the cost with cct.json
"statusline_cost": false and the context with "statusline_context": false.
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cct_config  # noqa: E402

CONTEXT_HINT = 80  # percent of the auto-compact window


def main():
    info = cct_config.read_input()
    workspace = info.get("workspace") or {}
    cwd = workspace.get("current_dir") or info.get("cwd") or os.getcwd()
    proj = workspace.get("project_dir") or os.environ.get("CLAUDE_PROJECT_DIR") or cwd
    os.environ["CLAUDE_PROJECT_DIR"] = proj
    cfg = cct_config.load_config()

    parts = []
    model = (info.get("model") or {}).get("display_name")
    if model:
        parts.append(model)
    folder = os.path.basename(cwd.rstrip(os.sep)) or cwd
    try:
        branch = subprocess.run(["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"],
                                capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        branch = ""
    parts.append(f"{folder} ({branch})" if branch else folder)
    cost = (info.get("cost") or {}).get("total_cost_usd")
    if cfg.get("statusline_cost", True) and isinstance(cost, (int, float)) and not isinstance(cost, bool):
        parts.append(f"${cost:.2f}" if cost < 100 else f"${cost:.0f}")
    window = info.get("context_window")
    used = window.get("used_percentage") if isinstance(window, dict) else None
    if cfg.get("statusline_context", True) and isinstance(used, (int, float)) and not isinstance(used, bool):
        parts.append(f"ctx {used:.0f}%" + (" · /handoff?" if used >= CONTEXT_HINT else ""))
    parts.append(f"guard {cfg.get('guard_level', 'standard')}")

    pending = (os.path.exists(os.path.join(proj, ".claude", "cct-pending"))
               or os.path.exists(os.path.join(cct_config.home_claude(), "cct-pending")))
    parts.append("setup pending: run /setup" if pending else "setup done")
    print(" · ".join(parts))


if __name__ == "__main__":
    main()
