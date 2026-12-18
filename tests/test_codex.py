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
        self.assertEqual(set(hooks), {"SessionStart", "Stop"})
        self.assertNotIn(str(self.project), hooks["Stop"][0]["hooks"][0]["command"])
        self.assertFalse((self.project / ".claude").exists())

    def test_global_custom_home_does_not_touch_claude_or_enable_project_checks(self):
        self.install(scope=["--global"])
        self.assertTrue((self.codex / "AGENTS.md").exists())
        self.assertTrue((self.codex / "agents/cct-reviewer.toml").exists())
        self.assertTrue((self.home / ".agents/skills/cct-setup/SKILL.md").exists())
        self.assertEqual(set(json.loads((self.codex / "hooks.json").read_text())["hooks"]), {"SessionStart"})
        self.assertFalse((self.root / "claude").exists())
        self.install("--uninstall", scope=["--global"])
        self.assertFalse((self.codex / "hooks.json").exists())
        self.assertFalse((self.home / ".agents/skills/cct-setup/SKILL.md").exists())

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
        cmd = hooks["hooks"]["SessionStart"][0]["hooks"][0]["command"]
        event = {"hook_event_name": "SessionStart", "cwd": str(nested)}
        result = subprocess.run(cmd, shell=True, cwd=nested, input=json.dumps(event), text=True,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["hookSpecificOutput"]["hookEventName"], "SessionStart")

    def test_opt_in_gate_pass_failure_no_repeat_and_no_shell(self):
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


if __name__ == "__main__":
    unittest.main()
