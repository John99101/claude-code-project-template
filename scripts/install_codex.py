"""Opt-in Codex installer. Kept separate from Claude's settings and manifest."""
import hashlib
import json
import os
import shlex
import sys
from pathlib import Path

import kitlib


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _json(path, default):
    if not path.exists():
        return default
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


class CodexInstall:
    def __init__(self, base, project, dry):
        self.base, self.project, self.dry = base.resolve(), project, dry
        self.config = ".codex/" if project else ""
        self.kit = self.config + "cct/"
        self.manifest = self.path(self.kit + "manifest.json")
        self.hooks = self.path(self.config + "hooks.json")

    def path(self, rel):
        # Don't follow links or let an edited manifest address anything outside this install.
        relative = Path(rel)
        if relative.is_absolute() or ".." in relative.parts or relative.drive or not relative.parts:
            raise ValueError(f"Invalid managed path: {rel}")
        if not self.project and relative.parts[0] == "user-skills":
            result = Path.home().resolve()
            parts = (".agents", "skills") + relative.parts[1:]
        else:
            result = self.base
            parts = relative.parts
        for part in parts:
            result = result / part
            if result.is_symlink() or result.resolve() != result:
                raise ValueError(f"Refusing to follow an install link: {result}")
        return result

    def sources(self):
        src = kitlib.KIT / "templates" / "codex"
        skills = ".agents/skills/" if self.project else "user-skills/"
        yield "AGENTS.md", (src / "AGENTS.md").read_bytes()
        yield self.kit + "AGENTS.template.md", (src / "AGENTS.md").read_bytes()
        yield self.kit + "lifecycle.py", (src / "lifecycle.py").read_bytes()
        for p in sorted((src / "agents").glob("*.toml")):
            yield self.config + "agents/" + p.name, p.read_bytes()
        for p in sorted((src / "skills").glob("*/SKILL.md")):
            yield skills + p.parent.name + "/SKILL.md", p.read_bytes()

    def hook_entries(self):
        if self.project:
            # Git-based location is relocatable, including nested session directories.
            code = ("import pathlib,runpy,shutil,subprocess;"
                    "r=subprocess.run(['git','rev-parse','--show-toplevel'],capture_output=True,text=True) if shutil.which('git') else None;"
                    "p=pathlib.Path(r.stdout.rstrip() if r and r.returncode==0 else '.');"
                    "runpy.run_path(str(p/'.codex'/'cct'/'lifecycle.py'),run_name='__main__')")
            command = "python3 -c " + shlex.quote(code)
            # PowerShell leaves the code's single quotes intact in a double-quoted argument.
            windows = 'python3 -c "' + code + '"'
        else:
            script = self.path(self.kit + "lifecycle.py")
            command = "python3 " + shlex.quote(script.as_posix())
            # Use a literal native PowerShell argument, even for spaces and apostrophes.
            windows = " ".join(kitlib.python_command()) + " '" + script.as_posix().replace("'", "''") + "'"
        result = {}
        events = ("SessionStart", "Stop") if self.project else ("SessionStart",)
        for event in events:
            result[event] = {"hooks": [{
                "type": "command",
                "command": command,
                "commandWindows": windows,
                "timeout": 70 if event == "Stop" else 10,
                "statusMessage": "Project Kit validation" if event == "Stop" else "Loading Project Kit guidance",
            }]}
        return result

    def write(self, path, data):
        if not self.dry:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def json_write(self, path, value):
        self.write(path, (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    def run(self, action):
        prior = _json(self.manifest, {})
        if action != "install" and not prior:
            raise ValueError(f"No Codex kit install found in {self.base}")
        files = prior.get("files", {})
        owned_hooks = prior.get("hooks", {})
        if not isinstance(files, dict) or not isinstance(owned_hooks, dict):
            raise ValueError(f"{self.manifest} has invalid ownership records")
        created_hooks = prior.get("created_hooks", not self.hooks.exists())
        original = _json(self.hooks, {})
        events = original.get("hooks", {})
        if not isinstance(events, dict) or any(not isinstance(groups, list) for groups in events.values()):
            raise ValueError(f"{self.hooks} has an invalid hooks map; nothing changed")

        sources = dict(self.sources())
        for rel in sources:
            dest = self.path(rel)
            if dest.exists() and not dest.is_file():
                raise ValueError(f"Expected a file, found a directory: {dest}")
        new_hooks = {}
        desired = {} if action == "uninstall" else self.hook_entries()
        changed_hooks = False
        kept_hook = False
        for event in sorted(set(desired) | set(owned_hooks)):
            groups = events.get(event, [])
            previous = owned_hooks.get(event)
            new = desired.get(event)
            if previous is not None and previous not in groups:
                print(f"  kept edited or removed {event} hook")
                kept_hook = True
                if new is not None:
                    new_hooks[event] = previous
                continue
            if previous is not None and new != previous:
                groups.remove(previous)
                changed_hooks = True
            if new is not None and new not in groups:
                groups.append(new)
                new_hooks[event] = new
                changed_hooks = True
            elif new is not None and new == previous:
                new_hooks[event] = new
            if groups:
                events[event] = groups
            elif previous is not None:
                events.pop(event, None)

        # Only known kit destinations can be used, even if someone edited the manifest.
        new_files = {}
        for rel, data in sources.items():
            dest = self.path(rel)
            exists = dest.is_file()
            digest = _digest(dest.read_bytes()) if exists else None
            previous = files.get(rel)
            if action == "uninstall":
                if kept_hook and rel == self.kit + "lifecycle.py":
                    print(f"  kept {rel} for edited hooks")
                elif exists and previous == digest:
                    if not self.dry:
                        dest.unlink()
                    print(f"  removed {rel}")
                elif exists and previous is not None:
                    print(f"  kept modified {rel}")
                continue
            if (not exists and previous is None) or (action == "update" and exists and previous == digest):
                new_digest = _digest(data)
                if new_digest != digest:
                    self.write(dest, data)
                    print(f"  {'updated' if exists else 'added'} {rel}")
                new_files[rel] = new_digest
            elif previous is not None:
                new_files[rel] = previous
                if digest != previous:
                    print(f"  kept modified or removed {rel}")
            elif exists:
                print(f"  kept existing {rel}")

        if changed_hooks:
            if action == "uninstall" and created_hooks and not events and set(original) <= {"hooks"}:
                if not self.dry and self.hooks.exists():
                    self.hooks.unlink()
            else:
                original["hooks"] = events
                self.json_write(self.hooks, original)
        if action == "uninstall":
            if not self.dry:
                self.manifest.unlink()
        else:
            self.json_write(self.manifest, {"files": new_files, "hooks": new_hooks, "created_hooks": created_hooks})
            print("Next: restart Codex, review the new hooks before trusting them, then use $cct-setup.")


def run(args):
    if args.adopt:
        sys.exit("--adopt is supported only for the Claude target. Use --tool codex --project DIR.")
    home = os.environ.get("CODEX_HOME") or str(Path.home() / ".codex")
    base = Path(home if args.glob else args.project).expanduser().resolve()
    if not args.glob and (not base.is_dir() or base == kitlib.KIT):
        sys.exit("Choose an existing project directory other than the kit checkout.")
    action = "update" if args.update else "uninstall" if args.uninstall else "install"
    print(f"Codex Project Kit: {action} for {'user' if args.glob else 'project'}{' (dry run)' if args.dry_run else ''}")
    try:
        CodexInstall(base, not args.glob, args.dry_run).run(action)
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
