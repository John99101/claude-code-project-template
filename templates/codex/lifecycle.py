"""Native Codex SessionStart and Stop hooks. No network or Claude Code state."""
import json
import subprocess
import sys
from pathlib import Path


def main():
    event = json.load(sys.stdin)
    if event.get("hook_event_name") == "SessionStart":
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": "Project Kit: use the applicable AGENTS.md and report only checks actually run.",
        }}))
    if event.get("hook_event_name") != "Stop" or event.get("stop_hook_active"):
        return
    kit = Path(__file__).resolve().parent
    # Deliberately never discover or execute a command from a visited repository
    # when running from the user's global installation.
    path = kit / "checks.local.json"
    if not path.is_file():
        return
    try:
        command = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(command, list) or not command or not all(isinstance(s, str) and s for s in command):
            raise ValueError("expected a non-empty JSON array of argument strings")
        # No shell expansion, no untrusted transcript or command interpolation.
        result = subprocess.run(command, cwd=kit.parent.parent, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        if result.returncode:
            print(json.dumps({"decision": "block", "reason":
                              f"Project Kit check exited with {result.returncode}. Investigate and report its result."}))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        # Don't leak arbitrary input or command output into the model context.
        print(json.dumps({"systemMessage": f"Project Kit could not run the optional check ({type(exc).__name__})."}))


if __name__ == "__main__":
    main()
