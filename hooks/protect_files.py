#!/usr/bin/env python3
"""PreToolUse hook for Edit/Write: blocks writes to secrets, git internals, cct.json "protected_paths" and paths the
user pinned with /pin ("never edit:", "only edit:"), and asks before touching lockfiles and CI, and before edits that
weaken tests (skips, removed test cases or assertions, changed expected values; see test_guard.py)."""
import fnmatch
import re
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cct_config import decide, defer_to_project, load_config, project_dir, read_input  # noqa: E402
import pins  # noqa: E402
import test_guard  # noqa: E402

SECRET_OK = {".env.example", ".env.sample", ".env.template", ".env.dist"}
SECRET_PATTERNS = ["*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*", "*.keystore", "credentials.json"]
LOCKFILES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb", "bun.lock", "poetry.lock",
    "uv.lock", "Pipfile.lock", "Cargo.lock", "Gemfile.lock", "composer.lock", "go.sum",
}


def protected_match(rel, patterns):
    """Return the first cct.json protected_paths glob that matches rel (a /-separated project path), or None.

    A pattern ending in "/" covers everything under that folder. "*" also matches across folders.
    """
    if not isinstance(patterns, list) or rel == ".." or rel.startswith("../"):
        return None
    for pattern in patterns:
        if not isinstance(pattern, str):
            continue
        p = pattern.strip().replace("\\", "/")
        while p.startswith("./"):
            p = p[2:]
        if not p:
            continue
        if p.endswith("/"):
            p += "*"
        if fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(rel, p + "/*"):
            return pattern
    return None


def pins_apply(rel_slash, rel):
    return not (rel_slash in pins.ALWAYS_EDITABLE or rel_slash == ".." or rel_slash.startswith("../")
                or os.path.isabs(rel) or re.match(r"^[A-Za-z]:", rel_slash))


def pin_decision(rel_slash, rel, rules):
    """Path pins from .claude-pins.md, when the caller supplied them."""
    if rules is None or not pins_apply(rel_slash, rel):
        return None
    never, only = rules
    hit = protected_match(rel_slash, never)
    if hit:
        return ("deny", f"Blocked by a pin: the user said never to edit '{hit}' (in .claude-pins.md). Tell the user "
                        "if the task needs it; they can change the pin with /pin.")
    if only and not protected_match(rel_slash, only):
        return ("deny", f"Blocked by a pin: the user said to only edit {', '.join(only)} (in .claude-pins.md), and "
                        f"{rel} is outside that. Tell the user if the task needs it; they can widen it with /pin.")
    return None


def edit_texts(tool_input, path):
    """(old, new) text of this edit. A Write is compared with the file on disk."""
    if "new_string" in tool_input:
        return str(tool_input.get("old_string") or ""), str(tool_input.get("new_string") or "")
    if isinstance(tool_input.get("edits"), list):
        edits = [e for e in tool_input["edits"] if isinstance(e, dict)]
        return ("\n".join(str(e.get("old_string") or "") for e in edits),
                "\n".join(str(e.get("new_string") or "") for e in edits))
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            old = f.read()
    except OSError:
        old = ""
    return old, str(tool_input.get("content") or "")


def check_tests(cfg, tool_input, path, rel_slash, level, delete):
    if not cfg.get("test_guard", True) or not test_guard.is_test_path(rel_slash):
        return None
    if delete:
        return ("deny" if level == "strict" else "ask", "cct test guard: this patch deletes a test file.")
    why = test_guard.problem(rel_slash, *edit_texts(tool_input, path))
    if why:
        return ("deny" if level == "strict" else "ask",
                f"cct test guard: this edit to {rel_slash} {why}. If the test is wrong, say why; if the code is wrong, "
                "fix the code.")
    return None


def relative_path(path, proj):
    try:
        return os.path.relpath(os.path.abspath(path), proj)
    except ValueError:
        return path


def path_decision(name, rel, rel_slash, cfg):
    parts = rel_slash.split("/")
    if (name == ".env" or name.startswith(".env.")) and name not in SECRET_OK:
        return ("deny", f"Blocked by cct guard: {name} holds secrets. Edit it yourself, or use .env.example for templates.")
    if any(fnmatch.fnmatch(name, p) for p in SECRET_PATTERNS) or "secrets" in parts:
        return "deny", f"Blocked by cct guard: {rel} looks like a key or secret file."
    if ".git" in parts:
        return "deny", "Blocked by cct guard: don't edit git internals directly; use git commands."
    pattern = protected_match(rel_slash, cfg.get("protected_paths"))
    if pattern:
        return ("deny", f"Blocked by cct guard: {rel} matches protected path '{pattern}' in cct.json. "
                        "Regenerate it with its tool, or edit it yourself.")
    return None


def check(path, tool_input, cfg, proj, *, pin_rules=None, delete=False):
    """Return a file policy verdict without printing it or altering process state.

    Callers supply pin rules explicitly. For a tool writing the full file, the
    current text is read only if necessary to check whether a test is weakened.
    """
    level = str(cfg.get("guard_level", "standard")).lower()
    if not path or level == "off":
        return None
    name = os.path.basename(path)
    rel = relative_path(path, proj)
    rel_slash = rel.replace("\\", "/")
    parts = rel_slash.split("/")
    result = path_decision(name, rel, rel_slash, cfg)
    if result:
        return result
    result = pin_decision(rel_slash, rel, pin_rules) or check_tests(cfg, tool_input, path, rel_slash, level, delete)
    if result:
        return result

    if cfg.get("protect_lockfiles", True) and name in LOCKFILES:
        return ("ask", f"cct guard: {name} is generated by the package manager. Prefer running it instead of editing by hand. Confirm to continue.")
    if len(parts) >= 3 and parts[0] == ".github" and parts[1] == "workflows":
        return "ask", f"cct guard: {rel} changes CI. Confirm to continue."
    return None


def main():
    if defer_to_project(__file__):
        return
    cfg = load_config()
    if str(cfg.get("guard_level", "standard")).lower() == "off":
        return
    tool_input = read_input().get("tool_input") or {}
    path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    if not path:
        return
    proj = project_dir()
    rel = relative_path(path, proj)
    rules = pins.path_pins(pins.read(proj)) if pins_apply(rel.replace("\\", "/"), rel) else None
    result = check(path, tool_input, cfg, proj, pin_rules=rules)
    if result:
        decide(*result)


if __name__ == "__main__":
    main()
