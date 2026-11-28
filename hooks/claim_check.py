#!/usr/bin/env python3
"""Stop hook: Claude may only say tests pass, or that it verified something, when it ran a check in that turn.

Agents often announce "all tests pass" or "verified" without having run anything. When Claude is about to finish,
this reads the session transcript: if the final reply makes such a claim but no test, lint, build or type-check
command ran since the user's last message, Claude is sent back once to run the check or correct the claim.
A claim is also unbacked when the turn added a skip marker to a test (test_guard.py): a skipped test isn't a passing one.
At most once per turn, so it costs a little only when it catches something. Turn off with cct.json "claim_check": false.
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cct_config import defer_to_project, load_config, project_dir, read_input, relpath  # noqa: E402
import drift  # noqa: E402
import test_guard  # noqa: E402

CLAIM = re.compile(
    r"\b(?:all (?:the )?(?:\d+ )?tests (?:now )?pass(?:ed)?"
    r"|tests? (?:are |is )?(?:now |all )?(?:passing|pass(?:es|ed)?|green|succeed(?:s|ed)?)"
    r"|(?:lint(?:er|ing)?|build|type ?check(?:s|ing)?|ci|checks?) (?:is |are |now )*(?:clean|passing|pass(?:es|ed)?|green|succeed(?:s|ed)?)"
    r"|i(?:'ve| have) (?:also )?(?:verified|tested|confirmed|checked) (?:that|it|the|this|everything)"
    r"|verified (?:that|it works|the fix)|everything (?:works|passes))\b", re.I)
HEDGE = re.compile(r"(?:n't\b|\b(?:not|never|should|make sure|once|after you|if|whether|until|to verify|"
                   r"to check|please|you can|you could|try)\b|run `)", re.I)
CHECK_COMMAND = re.compile(  # fallback for commands the splitter can't judge
    r"\b(?:pytest|jest|vitest|mocha|rspec|phpunit|tox|nox|ctest|go (?:test|vet)|cargo (?:test|build|check|clippy|nextest)"
    r"|tsc|mypy|pyright|ruff|eslint|biome|gradlew?|mvnw?|dotnet (?:test|build)|swift (?:test|build)|done_gate\.py)\b",
    re.I)
RUNNERS = {"pytest", "py.test", "tox", "nox", "jest", "vitest", "mocha", "ava", "tap", "rspec", "phpunit", "ctest",
           "tsc", "mypy", "pyright", "ruff", "eslint", "biome", "flake8", "pylint", "black", "prettier", "gradle",
           "gradlew", "mvn", "mvnw", "make", "just", "task", "nx", "turbo", "bazel", "deno", "rake", "mix", "phpstan"}
SUBCOMMANDS = {"go": {"test", "vet", "build"}, "cargo": {"test", "build", "check", "clippy", "nextest"},
               "dotnet": {"test", "build"}, "swift": {"test", "build"}, "bun": {"test"}, "deno": {"test", "check", "lint"}}
CHECKY = re.compile(r"^(test|tests|lint|check|checks|typecheck|type-check|types|build|verify|ci|validate|e2e|spec)\b",
                    re.I)
RUN_PREFIX = {("uv", "run"), ("poetry", "run"), ("pdm", "run"), ("pipenv", "run"), ("hatch", "run"), ("pnpm", "exec"),
              ("bundle", "exec")}


def is_check(tool, args):
    """True when a simple command runs tests, a linter, a type checker or a build."""
    if tool in RUN_PREFIX_TOOLS and args:
        if (tool, args[0]) in RUN_PREFIX and len(args) > 1:
            return is_check(drift.program(args[1]), args[2:])
    if tool in ("npx", "bunx", "pnpx", "dlx") and args:
        return is_check(drift.program(args[0]), args[1:])
    if re.match(r"^(python[\d.]*|py)$", tool) and args[:1] == ["-m"] and len(args) > 1:
        return args[1] in ("pytest", "unittest", "mypy", "ruff", "pylint", "flake8", "tox", "nox", "black")
    if tool in RUNNERS or tool.endswith("done_gate.py"):
        return True
    if tool in SUBCOMMANDS:
        return bool(args) and args[0] in SUBCOMMANDS[tool]
    if tool in ("npm", "pnpm", "yarn", "bun"):
        script = args[1] if args[:1] in (["run"], ["run-script"]) and len(args) > 1 else (args[0] if args else "")
        return bool(CHECKY.match(script))
    if tool in ("bash", "sh", "pwsh", "powershell") and args:
        tool = drift.program(args[0])
    return bool(re.search(r"(test|check|lint|verify|build)", tool)) and bool(re.search(r"\.(sh|ps1|py|bat|cmd)$|^\.", tool))


RUN_PREFIX_TOOLS = {t for t, _ in RUN_PREFIX}



def content_blocks(entry):
    message = entry.get("message") if isinstance(entry, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return content if isinstance(content, list) else []


def is_user_prompt(entry):
    """A message the user typed, as opposed to a tool result fed back to Claude."""
    if entry.get("type") != "user" or entry.get("isMeta"):
        return False
    blocks = content_blocks(entry)
    return bool(blocks) and not all(b.get("type") == "tool_result" for b in blocks if isinstance(b, dict))


def this_turn(path):
    """The transcript entries since the user's last message."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            entries = [json.loads(line) for line in f if line.strip()]
    except (OSError, ValueError):
        return []
    for i in range(len(entries) - 1, -1, -1):
        if isinstance(entries[i], dict) and is_user_prompt(entries[i]):
            return entries[i + 1:]
    return entries


def final_text(turn):
    for entry in reversed(turn):
        if isinstance(entry, dict) and entry.get("type") == "assistant":
            texts = [b.get("text", "") for b in content_blocks(entry) if isinstance(b, dict) and b.get("type") == "text"]
            if any(t.strip() for t in texts):
                return "\n".join(texts)
    return ""


def ran_a_check(turn):
    for entry in turn:
        if not isinstance(entry, dict) or entry.get("type") != "assistant":
            continue
        for b in content_blocks(entry):
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in ("Bash", "PowerShell"):
                command = str((b.get("input") or {}).get("command", ""))
                commands = drift.simple_commands(command)
                if commands is None:
                    if CHECK_COMMAND.search(command):
                        return True
                elif any(is_check(t, a) for t, a in commands):
                    return True
    return False


def committed(path):
    """The file's text in the last commit, or "" (new or untracked file, or no git)."""
    proj = project_dir()
    rel = relpath(path, proj).replace(os.sep, "/")
    try:
        r = subprocess.run(["git", "--no-optional-locks", "show", f"HEAD:{rel}"], cwd=proj, capture_output=True,
                           timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""


def skipped_tests(turn):
    """Test files this turn added a skip marker to."""
    found = []
    for entry in turn:
        if not isinstance(entry, dict) or entry.get("type") != "assistant":
            continue
        for b in content_blocks(entry):
            if not (isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in ("Edit", "Write", "MultiEdit")):
                continue
            tool_input = b.get("input") or {}
            path = str(tool_input.get("file_path") or "")
            edits = tool_input.get("edits") if isinstance(tool_input.get("edits"), list) else [tool_input]
            old = "\n".join(str(e.get("old_string") or "") for e in edits if isinstance(e, dict))
            new = "\n".join(str(e.get("new_string") or e.get("content") or "") for e in edits if isinstance(e, dict))
            if "content" in tool_input:  # a Write: compare with the committed version, not with nothing
                old = committed(path)
            if test_guard.is_test_path(path) and test_guard.added_skip(old, new):
                found.append(os.path.basename(path))
    return found


def unbacked_claim(text):
    """The first sentence that claims a passing check without hedging, or None."""
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text):
        if CLAIM.search(sentence) and not HEDGE.search(sentence):
            return sentence.strip()[:160]
    return None


def main():
    if defer_to_project(__file__):
        return
    if not load_config().get("claim_check", True):
        return
    payload = read_input()
    if payload.get("stop_hook_active"):
        return  # once per turn: after being sent back, Claude may finish
    turn = this_turn(payload.get("transcript_path") or "")
    claim = unbacked_claim(final_text(turn))
    if not claim:
        return
    skipped = skipped_tests(turn)
    if skipped:
        print(json.dumps({
            "decision": "block",
            "reason": (f"cct claim check: your reply says \"{claim}\", but this turn added a skip to "
                       f"{', '.join(sorted(set(skipped)))}. A skipped test isn't a passing one: say plainly which tests "
                       f"are skipped and why, or fix the code and remove the skip."),
        }))
        return
    if ran_a_check(turn):
        return
    print(json.dumps({
        "decision": "block",
        "reason": (f"cct claim check: your reply says \"{claim}\", but no test, lint, build or type-check command "
                   f"ran in this turn. Run the check now and report the real result, or say plainly that it "
                   f"wasn't verified."),
    }))


if __name__ == "__main__":
    main()
