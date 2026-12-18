"""Hermetic Codex installer and hook-contract tests (no account or model calls)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]


class CodexInstallerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = self.root / "project with spaces"
        self.project.mkdir()
        self.home = self.root / "user home"
        self.home.mkdir()
        self.codex = self.root / "custom codex home"
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                        CODEX_HOME=str(self.codex), CLAUDE_CONFIG_DIR=str(self.root / "claude"))

    def install(self, *args, scope=None, success=True):
        result = subprocess.run([sys.executable, str(KIT / "install.py"), "--tool", "codex",
                                 *(scope or ["--project", str(self.project)]), *args],
                                env=self.env, text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return result

    def hook(self, event, **extra):
        script = self.project / ".codex/cct/lifecycle.py"
        process = subprocess.run([sys.executable, str(script)],
                                 input=json.dumps({"hook_event_name": event, "cwd": str(self.project), **extra}),
                                 text=True, capture_output=True, timeout=10)
        self.assertEqual(process.returncode, 0, process.stderr)
        return json.loads(process.stdout) if process.stdout else None

    def test_project_dry_run_and_discovery_layout(self):
        self.install("--dry-run")
        self.assertEqual(list(self.project.iterdir()), [])
        self.install()
        for path in ["AGENTS.md", ".codex/agents/cct-reviewer.toml", ".agents/skills/cct-setup/SKILL.md",
                     ".codex/cct/manifest.json"]:
            self.assertTrue((self.project / path).is_file(), path)
        hooks = json.loads((self.project / ".codex/hooks.json").read_text())["hooks"]
        self.assertEqual(set(hooks), {"PreToolUse", "PostToolUse", "Stop"})
        self.assertNotIn(str(self.project), hooks["Stop"][0]["hooks"][0]["command"])
        self.assertFalse((self.project / ".claude").exists())

    def test_global_custom_home_does_not_touch_claude_or_enable_project_checks(self):
        self.install(scope=["--global"])
        self.assertTrue((self.codex / "AGENTS.md").exists())
        self.assertTrue((self.codex / "agents/cct-reviewer.toml").exists())
        self.assertTrue((self.home / ".agents/skills/cct-setup/SKILL.md").exists())
        self.assertEqual(set(json.loads((self.codex / "hooks.json").read_text())["hooks"]), {"PreToolUse", "PostToolUse"})
        self.assertFalse((self.root / "claude").exists())
        notices = self.codex / "cct/notices"
        notices.mkdir()
        (notices / ("a" * 64)).write_text("")
        self.install("--uninstall", scope=["--global"])
        self.assertFalse((self.codex / "hooks.json").exists())
        self.assertFalse((self.home / ".agents/skills/cct-setup/SKILL.md").exists())
        self.assertFalse(notices.exists())

    def test_global_uninstall_keeps_unknown_files_in_notices(self):
        self.install(scope=["--global"])
        notices = self.codex / "cct/notices"
        notices.mkdir()
        (notices / ("b" * 64)).write_text("")
        (notices / "mine.txt").write_text("keep")
        self.install("--uninstall", scope=["--global"])
        self.assertEqual([p.name for p in notices.iterdir()], ["mine.txt"])

    def test_existing_guidance_hooks_and_user_changes_survive_lifecycle(self):
        (self.project / ".codex").mkdir()
        agents = self.project / "AGENTS.md"
        agents.write_text("custom")
        hooks = self.project / ".codex/hooks.json"
        own = {"description": "my hooks", "hooks": {
            "Stop": [{"hooks": [{"type": "command", "command": "echo user hook"}]}]}}
        hooks.write_text(json.dumps(own))
        self.install()
        self.install()  # do not register twice
        self.assertEqual(len(json.loads(hooks.read_text())["hooks"]["Stop"]), 2)
        skill = self.project / ".agents/skills/cct-review/SKILL.md"
        skill.write_text("my edited skill")
        self.install("--update", "--dry-run")
        self.install("--update")
        self.install("--uninstall", "--dry-run")
        self.assertEqual(len(json.loads(hooks.read_text())["hooks"]["Stop"]), 2)
        self.install("--uninstall")
        self.assertEqual(json.loads(hooks.read_text()), own)
        self.assertEqual(agents.read_text(), "custom")
        self.assertEqual(skill.read_text(), "my edited skill")
        self.assertFalse((self.project / ".agents/skills/cct-setup/SKILL.md").exists())

    def test_malformed_hook_configuration_does_not_write_files(self):
        (self.project / ".codex").mkdir()
        hooks = self.project / ".codex/hooks.json"
        hooks.write_text('{"hooks":[]}')
        self.install(success=False)
        self.assertFalse((self.project / "AGENTS.md").exists())
        self.assertEqual(hooks.read_text(), '{"hooks":[]}')

    @unittest.skipUnless(shutil.which("git") and shutil.which("python3") and os.name != "nt",
                         "requires POSIX Codex command launcher and git")
    def test_configured_project_hook_runs_from_nested_git_directory(self):
        self.install()
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        nested = self.project / "nested"
        nested.mkdir()
        hooks = json.loads((self.project / ".codex/hooks.json").read_text())
        cmd = hooks["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        event = {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                 "tool_input": {"command": "rm -rf /"}, "cwd": str(nested)}
        result = subprocess.run(cmd, shell=True, cwd=nested, input=json.dumps(event), text=True,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        # Cover the loader and each transitive dependency independently.
        kit = self.project / ".codex/cct"
        expected = {"hook_loader.py", "lifecycle.py", "cct_config.py", "drift.py", "test_guard.py",
                    "trifecta.py", "pins.py", "guard_bash.py", "protect_files.py", "deps_guard.py"}
        for name in sorted(expected):
            with self.subTest(name=name):
                changed = kit / name
                original = changed.read_bytes()
                changed.write_text("raise RuntimeError('fixture must never execute')\n", encoding="utf-8")
                try:
                    result = subprocess.run(["sh", "-c", cmd], cwd=nested, input=json.dumps(event), text=True,
                                            capture_output=True, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stderr, "")
                    warning = json.loads(result.stdout)
                    self.assertEqual(set(warning), {"systemMessage"})
                    self.assertIn(name, warning["systemMessage"])
                    self.assertIn("/hooks", warning["systemMessage"])
                    if name != "hook_loader.py":  # the loader's own message comes from the short bootstrap
                        self.assertIn(f'--project "{self.project}" --update', warning["systemMessage"])
                finally:
                    changed.write_bytes(original)

    def test_short_launcher_definitions_and_single_root_digest(self):
        import hashlib
        self.install()
        command = json.loads((self.project / ".codex/hooks.json").read_text())["hooks"]
        loader = self.project / ".codex/cct/hook_loader.py"
        for groups in command.values():
            hook = groups[0]["hooks"][0]
            self.assertLess(len(hook["command"]), 580)
            self.assertLess(len(hook["commandWindows"]), 1000)
            for key in ("command", "commandWindows"):
                value = hook[key]
                self.assertIn(hashlib.sha256(loader.read_bytes()).hexdigest(), value)
                self.assertNotIn("EXPECTED", value)
                self.assertNotIn("lifecycle.py", value)

    @unittest.skipUnless(shutil.which("git"), "requires Git for the local-check policy")
    def test_opt_in_gate_pass_failure_no_repeat_and_no_shell(self):
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        self.install()
        self.assertIsNone(self.hook("Stop"))
        check = self.project / ".codex/cct/checks.local.json"
        check.write_text(json.dumps([sys.executable, "-c", "raise SystemExit(4)", "x; not a shell"]))
        self.assertEqual(self.hook("Stop")["decision"], "block")
        self.assertIsNone(self.hook("Stop", stop_hook_active=True))
        check.write_text(json.dumps([sys.executable, "-c", "pass"]))
        self.assertIsNone(self.hook("Stop"))
        check.write_text('{"wrong": true}')
        self.assertIn("systemMessage", self.hook("Stop"))
        self.install("--uninstall")
        self.assertTrue(check.exists())

    def test_claude_guidance_snapshot_does_not_modify_original(self):
        claude = self.project / "CLAUDE.md"
        source = b"# Team rules\r\n\r\nAlways review tests with the fixture.\r\n"
        claude.write_bytes(source)
        (self.project / "CLAUDE.local.md").write_text("Private note", encoding="utf-8")
        self.install()
        agents = self.project / "AGENTS.md"
        self.assertIn("Always review tests", agents.read_text(encoding="utf-8"))
        self.assertNotIn("Private note", agents.read_text(encoding="utf-8"))
        self.assertEqual(claude.read_bytes(), source)
        checked = subprocess.run([sys.executable, str(KIT / "hooks/agent_files.py"), "--check"],
                                 cwd=self.project, env=dict(self.env, CLAUDE_PROJECT_DIR=str(self.project)),
                                 text=True, capture_output=True, timeout=15)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        claude.write_bytes(source + b"Different after install.\n")
        checked = subprocess.run([sys.executable, str(KIT / "hooks/agent_files.py"), "--check"],
                                 cwd=self.project, env=dict(self.env, CLAUDE_PROJECT_DIR=str(self.project)),
                                 text=True, capture_output=True, timeout=15)
        self.assertEqual(checked.returncode, 1, checked.stdout + checked.stderr)

    def test_claude_and_existing_agents_are_left_byte_identical(self):
        claude = self.project / "CLAUDE.md"
        claude.write_bytes(b"# Claude only\n")
        agents = self.project / "AGENTS.md"
        agents.write_bytes(b"# Existing shared rules\r\n")
        self.install()
        self.install("--update")
        self.install("--uninstall")
        self.assertEqual(claude.read_bytes(), b"# Claude only\n")
        self.assertEqual(agents.read_bytes(), b"# Existing shared rules\r\n")

    @unittest.skipUnless(shutil.which("git"), "requires Git")
    def test_byte_identical_lifecycle_and_exclude_without_final_newline(self):
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        exclude = self.project / ".git/info/exclude"
        exclude.write_bytes(b"# owner note\r\nkeep.txt")
        (self.project / ".codex").mkdir()
        hooks = self.project / ".codex/hooks.json"
        hooks.write_bytes(b'\xef\xbb\xbf { "description": "Existing", "hooks": {} }\r\n')
        p = self.project / ".gitignore"
        p.write_bytes(b"old.txt\n")

        def files():
            return {f.relative_to(self.project).as_posix(): f.read_bytes() for f in self.project.rglob("*")
                    if f.is_file() and f.suffix != ".pyc"}
        before = files()
        self.install()
        self.assertTrue(exclude.read_bytes().endswith(b"/.codex/cct/checks.local.json\r\n"))
        self.assertEqual(p.read_bytes(), b"old.txt\n")
        self.install("--update")
        self.install("--uninstall")
        self.assertEqual(files(), before)

    @unittest.skipUnless(shutil.which("git"), "requires Git")
    def test_exclude_already_owned_by_user_is_not_removed(self):
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        exclude = self.project / ".git/info/exclude"
        before = b"/.codex/cct/checks.local.json\n# my line\n"
        exclude.write_bytes(before)
        self.install()
        self.install("--uninstall")
        self.assertEqual(exclude.read_bytes(), before)

    def test_windows_uses_portable_launcher_not_installer_machine(self):
        self.install()
        loaded = json.loads((self.project / ".codex/hooks.json").read_text(encoding="utf-8"))
        for groups in loaded["hooks"].values():
            command = groups[0]["hooks"][0]["commandWindows"]
            self.assertIn("Get-Command py ", command)
            self.assertIn("-3 -I -B -c", command)
            self.assertIn("Get-Command python ", command)
            self.assertNotIn("python3", command)
            self.assertNotIn(str(self.project), command)

    @unittest.skipUnless(os.name == "nt" and (shutil.which("pwsh") or shutil.which("powershell")),
                         "requires a Windows PowerShell runtime")
    def test_windows_hook_executes_from_a_nested_directory(self):
        self.install()
        nested = self.project / "nested with spaces"
        nested.mkdir()
        config = json.loads((self.project / ".codex/hooks.json").read_text(encoding="utf-8"))
        command = config["hooks"]["PreToolUse"][0]["hooks"][0]["commandWindows"]
        powershell = shutil.which("pwsh") or shutil.which("powershell")
        event = {"hook_event_name": "PreToolUse", "tool_name": "apply_patch",
                 "tool_input": {"command": "*** Begin Patch\n*** Add File: ../README.md\n+test\n*** End Patch"},
                 "cwd": str(nested)}
        result = subprocess.run([powershell, "-NoProfile", "-Command", command], cwd=nested,
                                input=json.dumps(event), text=True, capture_output=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "", result.stdout)
        # Detect a launcher that never reached Python: a tampered kit file must warn.
        (self.project / ".codex" / "cct" / "lifecycle.py").write_text("# changed", encoding="utf-8")
        result = subprocess.run([powershell, "-NoProfile", "-Command", command], cwd=nested,
                                input=json.dumps(event), text=True, capture_output=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)
        warning = json.loads(result.stdout)
        self.assertEqual(set(warning), {"systemMessage"})
        self.assertIn("lifecycle.py", warning["systemMessage"])


if __name__ == "__main__":
    unittest.main()
