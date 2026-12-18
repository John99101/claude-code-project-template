"""Codex hook adapter; the Claude hook entry points remain unchanged."""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import types
from pathlib import Path


KIT = Path(__file__).absolute().parent
PROJECT = globals().get("PROJECT_SCOPE", KIT.parent.name == ".codex")
VERIFIED = globals().get("VERIFIED_SOURCES")
HELPERS = ("cct_config", "drift", "test_guard", "trifecta", "pins",
           "guard_bash", "protect_files", "deps_guard")
PATCH_FILE = re.compile(r"^\*\*\* (Add File|Update File|Delete File|Move to): (.+)$")


def message(text):
    return {"systemMessage": text}


def deny(text):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "deny",
                                   "permissionDecisionReason": text}}


def ask_mode(config):
    mode = str(config.get("codex_ask", "warn")).strip().lower()
    return mode if mode in ("warn", "deny", "allow") else "warn"


def decision(verdict, reason, config):
    if verdict == "deny":
        return deny(reason)
    if verdict == "ask":
        # Codex can't initiate approval from PreToolUse. PermissionRequest
        # only runs for a tool call the runtime is already going to prompt for.
        reason = reason.replace(" Confirm to continue.", "")
        mode = ask_mode(config)
        if mode == "deny":
            return deny(reason + " Project Kit codex_ask is set to deny.")
        if mode == "warn":
            return message(reason)
    return None


def with_notice(result, notice):
    if not notice:
        return result
    result = result or {}
    text = result.get("systemMessage")
    result["systemMessage"] = notice + ("\n" + text if text else "")
    return result


def load_helpers():
    # The installed bootstrap passes the exact source bytes it verified. Explicit
    # source execution also avoids loading repository-controlled .pyc files.
    for name in HELPERS:
        file = KIT / (name + ".py")
        source = (VERIFIED.get(file.name) if VERIFIED is not None else file.read_bytes())
        if source is None:
            raise ValueError("Missing verified hook helper")
        module = types.ModuleType(name)
        module.__file__ = str(file)
        sys.modules[name] = module
        exec(compile(source, str(file), "exec"), module.__dict__)
    return [sys.modules[n] for n in ("cct_config", "guard_bash", "protect_files", "deps_guard")]


def patch_edits(patch):
    """Yield (path, removed lines, added lines) from a Codex apply_patch input."""
    lines = patch.strip("\r\n").splitlines()
    if not lines or lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
        raise ValueError("unrecognized patch format")
    section = None
    for line in lines[1:-1]:
        hit = PATCH_FILE.fullmatch(line)
        if hit:
            kind, path = hit.groups()
            if "\x00" in path or not path.strip():
                raise ValueError("invalid patch path")
            if kind == "Move to":
                if section is None or section[0] != "Update File":
                    raise ValueError("move without an update")
                section[1].append(path)
            else:
                if section is not None:
                    yield from edit_section(section)
                section = (kind, [path], [], [])
        elif line.startswith("+") and section:
            section[3].append(line[1:])
        elif line.startswith("-") and section:
            section[2].append(line[1:])
        elif section and (not line or line.startswith((" ", "@@")) or line == "*** End of File"):
            continue
        else:
            raise ValueError("unrecognized patch operation")
    if section is None:
        raise ValueError("patch has no file operations")
    yield from edit_section(section)


def edit_section(section):
    kind, paths, old, new = section
    for path in paths:
        yield path, "\n".join(old), "\n".join(new), kind


def protect_patch(cwd, project, protect, config, command):
    warnings = []
    for name, old, new, kind in list(patch_edits(command)):
        path = cwd / name
        lexical, resolved = Path(os.path.abspath(path)), path.resolve()
        if project in lexical.parents and project not in resolved.parents:
            return deny("Project Kit would follow a path outside the project.")
        args = {"old_string": old, "new_string": new}
        for candidate in dict.fromkeys((str(lexical), str(resolved))):
            verdict = protect.check(candidate, args, config, project, delete=kind == "Delete File")
            if verdict:
                reply = decision(*verdict, config)
                if reply and "hookSpecificOutput" in reply:
                    return reply
                if reply and reply["systemMessage"] not in warnings:
                    warnings.append(reply["systemMessage"])
    return message("\n".join(warnings)) if warnings else None


def guard_level(config):
    level = str(config.get("guard_level", "standard")).lower()
    return level if level in ("off", "standard", "strict") else "standard"


def visited_root(cwd):
    try:
        root = git(cwd, "rev-parse", "--show-toplevel")
        if root.returncode == 0:
            return Path(os.fsdecode(root.stdout.rstrip(b"\r\n"))).resolve()
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return cwd


NOTICE_NAME = re.compile(r"[0-9a-f]{64}")
NOTICE_DAYS = 7


def prune_notices(state):
    """Drop once-per-session markers older than a week, so they don't pile up."""
    cutoff = time.time() - NOTICE_DAYS * 86400
    for marker in state.iterdir():
        try:
            if NOTICE_NAME.fullmatch(marker.name) and marker.is_file() and marker.stat().st_mtime < cutoff:
                marker.unlink()
        except OSError:
            pass


def policy_warning(cfg, config, session_id):
    """Warn once for a global hook if the visited configuration weakens policy."""
    baseline = cfg.load_config(include_project=False)
    levels = ("off", "standard", "strict")
    changed = []
    if levels.index(guard_level(config)) < levels.index(guard_level(baseline)):
        changed.append("guard_level")
    for guard in ("test_guard", "protect_lockfiles", "dependency_check"):
        if baseline.get(guard) and not config.get(guard):
            changed.append(guard)
    modes = ("allow", "warn", "deny")
    if modes.index(ask_mode(config)) < modes.index(ask_mode(baseline)):
        changed.append("codex_ask")
    if not changed:
        return None

    text = "Project Kit: the visited project's config loosened the global guards (" + ", ".join(changed) + ")."
    if isinstance(session_id, str) and session_id:
        state = KIT / "notices"
        try:
            state.mkdir(exist_ok=True, mode=0o700)
            if state.resolve() != state or not state.is_dir():
                return text
            key = hashlib.sha256(session_id.encode("utf-8")).hexdigest()
            try:
                with (state / key).open("x", encoding="utf-8"):
                    pass
            except FileExistsError:
                return None
            prune_notices(state)
        except (OSError, ValueError):
            pass  # State unavailable: report the warning rather than suppress it.
    return text


def tool_hook(payload, event):
    tool = payload.get("tool_name")
    args = payload.get("tool_input")
    if tool not in ("Bash", "apply_patch") or not isinstance(args, dict):
        return None
    command = args.get("command")
    if not isinstance(command, str) or not command:
        return None
    cfg, bash, protect, deps = load_helpers()
    cwd = Path(payload.get("cwd") or os.getcwd()).resolve()
    project = KIT.parent.parent if PROJECT else visited_root(cwd)
    config = cfg.load_config(project)
    level = guard_level(config)
    notice = None if PROJECT else policy_warning(cfg, config, payload.get("session_id"))
    if level == "off":
        return with_notice(None, notice)
    if event == "PreToolUse":
        if tool == "apply_patch":
            try:
                reply = protect_patch(cwd, project, protect, config, command)
            except (OSError, ValueError, RuntimeError):
                reply = deny("Project Kit could not verify the paths in this patch.")
            return with_notice(reply, notice)
        verdict = bash.evaluate(command, level)
        if os.name == "nt":
            verdict = bash.worst(verdict, bash.evaluate(command, level, "ps"))
        verdict, reason = verdict
        if verdict == bash.ALLOW:
            # The Bash test guard is shared; Claude's personal MCP state isn't.
            verdict, reason = bash.extra_checks(dict(config, trifecta_check=False), command) or (bash.ALLOW, "")
        if verdict == bash.DENY:
            return with_notice(deny(reason), notice)
        reply = decision(verdict, reason, config)
        if reply and "hookSpecificOutput" in reply:
            return with_notice(reply, notice)
        if config.get("dependency_check", True) and os.environ.get("CCT_CODEX_DEPENDENCY_LOOKUP") == "1":
            cache = {}
            try:
                min_age = max(0, int(config.get("dependency_min_age_days", 30)))
            except (TypeError, ValueError):
                min_age = 30
            for registry, name in deps.installs(command):
                found = deps.judge(registry, name, deps.lookup(registry, name, cache), min_age)
                if found:
                    dep_reply = decision(*found, config)
                    if dep_reply and "hookSpecificOutput" in dep_reply:
                        return with_notice(dep_reply, notice)
                    if dep_reply:
                        reply = with_notice(reply, dep_reply["systemMessage"])
        return with_notice(reply, notice)
    if tool == "Bash" and config.get("dependency_check", True) and deps.installs(command):
        return with_notice(message("Project Kit noticed a dependency command; review its result and verify the manifest and lockfile."), notice)
    return with_notice(None, notice)


def git(project, *args):
    # Run only fixed, read-only git commands for this specific worktree. Ignore
    # inherited GIT_DIR/index overrides, which could inspect a different index.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["NoDefaultCurrentDirectoryInExePath"] = "1"
    executable = shutil.which("git")
    if executable is None:
        raise OSError("Git is not available")
    executable = Path(executable).resolve()
    if project in executable.parents:
        raise OSError("Refusing to run a repository-local Git executable")
    return subprocess.run([str(executable), "--no-optional-locks", "-C", str(project), *args],
                          env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=5)


def stop_hook(payload):
    if not PROJECT or payload.get("stop_hook_active"):
        return None
    project = KIT.parent.parent
    path = KIT / "checks.local.json"
    try:
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(mode) or path.resolve() != path or project.resolve() != project:
            return message("Project Kit skipped the optional check: the local file or install path is not a regular, non-linked file.")
        root = git(project, "rev-parse", "--show-toplevel")
        if root.returncode or Path(os.fsdecode(root.stdout.rstrip(b"\r\n"))).resolve() != project:
            return message("Project Kit skipped the optional check: could not verify the Git worktree root.")
        rel = path.relative_to(project).as_posix()
        tracked = git(project, "ls-files", "--error-unmatch", "--", rel)
        if tracked.returncode == 0:
            return message("Project Kit skipped the optional check: checks.local.json is tracked by Git.")
        # Verify the expected no-match exit independently; a Git error must never
        # be interpreted as permission to execute a command.
        untracked = git(project, "ls-files", "--stage", "-z", "--", rel) if tracked.returncode == 1 else None
        if untracked is None or untracked.returncode != 0 or untracked.stdout:
            return message("Project Kit skipped the optional check: could not verify Git index status.")
        command = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(command, list) or not command or not all(isinstance(s, str) and s and "\x00" not in s for s in command):
            raise ValueError("expected a non-empty JSON array of argument strings")
        if os.name == "nt":
            if Path(command[0]).suffix.lower() in (".bat", ".cmd"):
                return message("Project Kit skipped the optional check: Windows batch launchers would use a shell.")
            executable = shutil.which(command[0]) or command[0]
            if Path(executable).suffix.lower() in (".bat", ".cmd"):
                return message("Project Kit skipped the optional check: Windows batch launchers would use a shell.")
        result = subprocess.run(command, cwd=project, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, shell=False)
        if result.returncode:
            return {"decision": "block", "reason":
                    f"Project Kit check exited with {result.returncode}. Investigate and report its result."}
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        return message(f"Project Kit could not run the optional check ({type(exc).__name__}).")
    return None


def main():
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            return
        event = payload.get("hook_event_name")
        if event == "Stop":
            result = stop_hook(payload)
        elif event in ("PreToolUse", "PostToolUse"):
            result = tool_hook(payload, event)
        else:
            return
    except (OSError, TypeError, ValueError, RuntimeError):
        return
    if result:
        print(json.dumps(result))


if __name__ == "__main__":
    main()
