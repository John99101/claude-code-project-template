#!/usr/bin/env python3
"""One instructions file for every AI tool in the team: AGENTS.md.

Teams that mix Claude Code, Cursor, Copilot, Codex or Gemini end up with an instructions file per tool, and they
drift: a build command changes in one and nobody updates the others. Here AGENTS.md is the single source:
- CLAUDE.md imports it with a line `@AGENTS.md`. Claude Code reads AGENTS.md by itself only while no CLAUDE.md,
  .claude/CLAUDE.md or CLAUDE.local.md exists; once one does, it reads that file instead, and AGENTS.md only through
  the import (and some sessions can't read AGENTS.md directly at all);
- the files for the tools in cct.json "agent_files" are generated from it, with a header saying so.

    python3 agent_files.py --check   # exit 1 and list what's out of date (for CI)
    python3 agent_files.py --write   # regenerate the copies

session_start.py tells the user when they're out of date. No credits: nothing here goes to Claude.
"""
import html
import os
import re
import sys
from pathlib import Path, PureWindowsPath

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cct_config import load_config, project_dir  # noqa: E402

SOURCE = "AGENTS.md"
TARGETS = {
    "copilot": os.path.join(".github", "copilot-instructions.md"),
    "cursor": os.path.join(".cursor", "rules", "agents.mdc"),
    "gemini": "GEMINI.md",
}
NAMES = {"copilot": "Copilot", "cursor": "Cursor", "gemini": "Gemini"}
NOTE = "<!-- Generated from AGENTS.md by the Claude Code kit. Edit AGENTS.md, then run agent_files.py --write. -->"
IMPORT = re.compile(r"^\s*@\.?/?AGENTS\.md\s*$", re.M)
SNAPSHOT = "<!-- cct-codex: snapshot of shared Claude guidance -->"
IMPORT_HOPS = 4  # https://code.claude.com/docs/en/memory#import-additional-files
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
SNAPSHOT_TOKEN = re.compile(
    r"(?P<code>(?P<ticks>`+).*?(?P=ticks)(?!`))|"
    r"(?<!\S)@(?P<path>(?:\\ |[^\s`\"'<>])+)"
)


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def _snapshot_path(root, candidate):
    """Resolve first and refuse to read project-external or private files."""
    try:
        target = candidate.resolve(strict=True)
        relative = target.relative_to(root)
    except (OSError, RuntimeError, ValueError):
        return None
    names = {candidate.name.casefold(), target.name.casefold()}
    if ("claude.local.md" in names or ".git" in {p.casefold() for p in relative.parts}
            or target == root / SOURCE or not target.is_file()):
        return None
    return target


def _snapshot_contents(path):
    if path is not None:
        try:
            text = path.read_text(encoding="utf-8-sig")
            return text if "\x00" not in text else None
        except (OSError, UnicodeDecodeError):
            pass
    return None


def _expand_snapshot(text, root, source, chain):
    def expand(match):
        token = match.group("path")
        if token is None:
            return match.group()
        name = token.replace(r"\ ", " ")

        def skipped(reason):
            return f"<!-- skipped import: {html.escape(token)} ({reason}) -->"

        if name.startswith("~") or (os.name != "nt" and PureWindowsPath(name).drive):
            return skipped("outside project")
        # Backslashes other than escaped spaces are not Claude import separators.
        if "\\" in name:
            return match.group()
        if len(chain) > IMPORT_HOPS:
            return skipped("depth limit")
        target = _snapshot_path(root, source.parent / name)
        if target is None:
            return skipped("outside project, missing, or private")
        if target in chain:
            return skipped("cycle")
        contents = _snapshot_contents(target)
        if contents is None:
            return skipped("not readable text")
        label = html.escape(target.relative_to(root).as_posix())
        body = _expand_snapshot(contents, root, target, chain + (target,))
        return f"\n\n<!-- Source: {label} -->\n\n{body}\n\n"

    rendered = []
    fence = None
    for line in text.splitlines(keepends=True):
        match = FENCE.match(line)
        if fence is not None:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = None
            rendered.append(line)
        elif match:
            fence = match[1]
            rendered.append(line)
        else:
            rendered.append(SNAPSHOT_TOKEN.sub(expand, line))
    return "".join(rendered).strip()


def codex_snapshot(proj):
    """Snapshot shared Claude instructions and safe in-project imports for Codex."""
    root = Path(proj).resolve()
    sources = []
    for name in ("CLAUDE.md", ".claude/CLAUDE.md"):
        target = _snapshot_path(root, root / name)
        contents = _snapshot_contents(target)
        if contents is not None:
            sources.append((name, _expand_snapshot(contents, root, target, (target,))))
    if not sources:
        return None
    sections = [SNAPSHOT]
    for name, contents in sources:
        sections.extend((f"<!-- Source: {name} -->", contents))
    return "\n\n".join(sections) + "\n"


def targets(cfg):
    wanted = cfg.get("agent_files") or []
    return [t for t in wanted if isinstance(t, str) and t in TARGETS] if isinstance(wanted, list) else []


def generated(target, source):
    body = NOTE + "\n\n" + source.strip() + "\n"
    if target == "cursor":
        return "---\ndescription: Project instructions shared by all AI tools (generated from AGENTS.md)\n" \
               "alwaysApply: true\n---\n\n" + body
    return body


def problems(proj, cfg):
    """[(what, how to fix)] for a missing import or out-of-date copies."""
    source = read(os.path.join(proj, SOURCE))
    if source is None:
        return []
    found = []
    if source.startswith(SNAPSHOT + "\n"):
        if source != codex_snapshot(proj):
            found.append(("AGENTS.md is an outdated Codex copy of CLAUDE.md",
                          "run `python3 install.py --tool codex --update` with the original project scope"))
    else:
        # Any of these makes Claude Code read it instead of AGENTS.md.
        present = {name: text for name, text in (
            ("CLAUDE.md", read(os.path.join(proj, "CLAUDE.md"))),
            (".claude/CLAUDE.md", read(os.path.join(proj, ".claude", "CLAUDE.md"))),
            ("CLAUDE.local.md", read(os.path.join(proj, "CLAUDE.local.md"))),
        ) if text is not None}
        if present and not any(IMPORT.search(text) for text in present.values()):
            names = " and ".join(present)
            found.append((f"{names} exists, so Claude Code reads it instead of AGENTS.md, and nothing imports AGENTS.md",
                          "add a line `@AGENTS.md` to CLAUDE.md (create it if needed)"))
    stale = [NAMES[t] for t in targets(cfg) if read(os.path.join(proj, TARGETS[t])) != generated(t, source)]
    if stale:
        found.append((f"the {' and '.join(stale)} instructions are out of date with AGENTS.md",
                      "regenerate them with agent_files.py --write"))
    return found


def write(proj, cfg):
    source = read(os.path.join(proj, SOURCE))
    if source is None:
        return []
    written = []
    for t in targets(cfg):
        path = os.path.join(proj, TARGETS[t])
        text = generated(t, source)
        if read(path) != text:
            os.makedirs(os.path.dirname(path) or proj, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            written.append(TARGETS[t].replace(os.sep, "/"))
    return written


def message(found, script):
    lines = [f"- {what}: {how}" for what, how in found]
    return ("[cct] Your AI tools' instructions disagree:\n" + "\n".join(lines).replace("agent_files.py", script)
            + "\nAGENTS.md is the shared source for every tool.")


def main(argv):
    proj, cfg = project_dir(), load_config()
    if "--write" in argv:
        written = write(proj, cfg)
        print("Updated " + ", ".join(written) if written else "Everything is up to date.")
        return 0
    found = problems(proj, cfg)
    for what, how in found:
        print(f"{what}: {how}")
    if not found:
        print("AGENTS.md and the generated instructions agree.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
