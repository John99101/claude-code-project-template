"""Opt-in Codex installer. Kept separate from Claude's settings and manifest."""
import hashlib
import json
import os
import re
import runpy
import shlex
import sys
from pathlib import Path

import kitlib
from codex_local import backup_path, exclude_plan

HOOK_LOADER = "hook_loader.py"
NOTICE_NAME = re.compile(r"[0-9a-f]{64}")
HOOK_HELPERS = ("cct_config.py", "drift.py", "test_guard.py", "trifecta.py", "pins.py",
                "guard_bash.py", "protect_files.py", "deps_guard.py")


def _powershell(s):
    return "'" + s.replace("'", "''") + "'"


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

    def sources(self, snapshot=False):
        src = kitlib.KIT / "templates" / "codex"
        skills = ".agents/skills/" if self.project else "user-skills/"
        template = (src / "AGENTS.md").read_bytes()
        guidance = None
        if snapshot:
            shared = runpy.run_path(str(kitlib.KIT / "hooks" / "agent_files.py"))
            guidance = shared["codex_snapshot"](self.base)
        yield "AGENTS.md", guidance.encode("utf-8") if guidance is not None else template
        yield self.kit + "AGENTS.template.md", template
        core = {"lifecycle.py": (src / "lifecycle.py").read_bytes()}
        core.update({name: (kitlib.KIT / "hooks" / name).read_bytes() for name in HOOK_HELPERS})
        for name, data in core.items():
            yield self.kit + name, data
        hashes = {name: _digest(data) for name, data in core.items()}
        header = f"PROJECT_SCOPE = {self.project}\nEXPECTED = {hashes!r}\n"
        yield self.kit + HOOK_LOADER, header.encode("ascii") + (src / HOOK_LOADER).read_bytes()
        for p in sorted((src / "agents").glob("*.toml")):
            yield self.config + "agents/" + p.name, p.read_bytes()
        for p in sorted((src / "skills").glob("*/SKILL.md")):
            yield skills + p.parent.name + "/SKILL.md", p.read_bytes()

    def hook_entries(self, sources):
        digest = _digest(sources[self.kit + HOOK_LOADER])
        arg = [] if self.project else [self.path(self.kit).as_posix()]
        # A compact, isolated bootstrap. No installed code is imported to report
        # a failure, and only the bytes checked here are executed.
        folder = (" p=P.cwd();k='.codex/cct'\n"
                  " p=next((x/k for x in (p,*p.parents) if (x/k).exists()),p/k)\n"
                  if self.project else " p=P(sys.argv[1])\n")
        code = ("from pathlib import Path as P\nimport hashlib,json,sys\ntry:\n" + folder
                + " p/='hook_loader.py'\n"
                " b=p.read_bytes() if p.is_file() and p==p.resolve() else b''\n"
                "except (OSError,ValueError,RuntimeError):b=b''\n"
                f"if hashlib.sha256(b).hexdigest()=='{digest}':exec(b)\n"
                "else:print(json.dumps(dict(systemMessage='Kit guards off: hook_loader.py. Update kit; re-review in /hooks.')))")
        posix = " ".join(shlex.quote(x) for x in ["python3", "-I", "-B", "-c", code, *arg])
        win_args = " ".join(["$c", *(_powershell(x) for x in arg)])
        windows = (
            f"$c={_powershell(code)}; "
            "$py=Get-Command py -CommandType Application -ErrorAction SilentlyContinue; "
            "if($py){ & $py.Source -3 -I -c 'import sys;sys.exit(sys.version_info<(3,8))' 2>$null; "
            f"if($LASTEXITCODE -eq 0){{ & $py.Source -3 -I -B -c {win_args}; exit $LASTEXITCODE }} }}; "
            "$p=Get-Command python -CommandType Application -ErrorAction SilentlyContinue; "
            f"if($p){{ & $p.Source -I -B -c {win_args}; exit $LASTEXITCODE }}; "
            "@{systemMessage='Project Kit requires Python 3.8+ (py -3 or python).'} | ConvertTo-Json -Compress"
        )
        events = {"PreToolUse": ("Bash|apply_patch|Edit|Write", 35, "Project Kit safety checks"),
                  "PostToolUse": ("Bash", 15, "Project Kit dependency notice")}
        if self.project:
            events["Stop"] = (None, 70, "Project Kit local check")
        result = {}
        for event, (matcher, timeout, status) in events.items():
            group = {"hooks": [{"type": "command", "command": posix, "commandWindows": windows,
                                "timeout": timeout, "statusMessage": status}]}
            if matcher is not None:
                group["matcher"] = matcher
            result[event] = group
        return result

    def write(self, path, data):
        if not self.dry:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def json_write(self, path, value):
        self.write(path, (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    def remove_notices(self):
        """Delete the hook's once-per-session markers (empty files named by a hash); keep anything else."""
        state = self.path(self.kit + "notices")
        if not state.is_dir():
            return
        for marker in state.iterdir():
            if NOTICE_NAME.fullmatch(marker.name) and marker.is_file() and not marker.is_symlink():
                marker.unlink()
        try:
            state.rmdir()
        except OSError:
            pass  # Something else lives there; leave it.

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
        initial_hooks = self.hooks.read_bytes() if self.hooks.exists() else None
        backup = backup_path(self.base, self.project, self.path(self.kit + "hooks.original.local.json"))
        backup_sha = prior.get("hooks_backup_sha")
        if self.project:
            exclude_edit, exclude_record = exclude_plan(self.base, prior.get("exclude"), action)
        else:
            exclude_edit, exclude_record = None, None
        events = original.get("hooks", {})
        if not isinstance(events, dict) or any(not isinstance(groups, list) for groups in events.values()):
            raise ValueError(f"{self.hooks} has an invalid hooks map; nothing changed")

        agents = self.path("AGENTS.md")
        snapshot = self.project and action != "uninstall" and (
            not agents.exists() or (action == "update" and agents.is_file()
                                    and _digest(agents.read_bytes()) == files.get("AGENTS.md"))
        )
        sources = dict(self.sources(snapshot))
        for rel in sources:
            dest = self.path(rel)
            if dest.exists() and not dest.is_file():
                raise ValueError(f"Expected a file, found a directory: {dest}")
        new_hooks = {}
        desired = {} if action == "uninstall" else self.hook_entries(sources)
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
                if kept_hook and rel in {self.kit + name for name in ("lifecycle.py", HOOK_LOADER, *HOOK_HELPERS)}:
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
            if action != "uninstall" and not prior and initial_hooks is not None and not backup.exists():
                if not self.dry:
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    fd = os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                    with os.fdopen(fd, "wb") as saved:
                        saved.write(initial_hooks)
                backup_sha = _digest(initial_hooks)
            original["hooks"] = events
            backup_raw = backup.read_bytes() if backup_sha and backup.exists() else None
            original_raw = None
            if action == "uninstall" and backup_raw is not None and _digest(backup_raw) == backup_sha:
                baseline = json.loads(backup_raw.decode("utf-8-sig"))
                comparable = dict(baseline)
                comparable.setdefault("hooks", {})
                if comparable == original:
                    original_raw = backup_raw
            if original_raw is not None:
                self.write(self.hooks, original_raw)
            elif action == "uninstall" and created_hooks and not events and set(original) <= {"hooks"}:
                if not self.dry and self.hooks.exists():
                    self.hooks.unlink()
            else:
                self.json_write(self.hooks, original)
        if exclude_edit is not None and not self.dry:
            path, data = exclude_edit
            if data is None:
                path.unlink()
            else:
                self.write(path, data)
        if action == "uninstall":
            if not self.dry:
                if backup_sha and backup.exists() and _digest(backup.read_bytes()) == backup_sha:
                    backup.unlink()
                self.manifest.unlink()
                self.remove_notices()
        else:
            self.json_write(self.manifest, {"files": new_files, "hooks": new_hooks, "created_hooks": created_hooks,
                                            "hooks_backup_sha": backup_sha, "exclude": exclude_record})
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
