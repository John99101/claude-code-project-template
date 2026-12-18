"""Codex hook payload/reply contracts; no model, registry network, or repo changes."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
HELPERS = ("cct_config", "drift", "test_guard", "trifecta", "pins",
           "guard_bash", "protect_files", "deps_guard")


class CodexLifecycleFixture:
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.local = self.copy_kit(self.project / ".codex/cct")
        self.global_kit = self.copy_kit(self.root / "user-codex/cct")
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("CCT_", "GIT_", "CLAUDE_"))}

    def copy_kit(self, target):
        target.mkdir(parents=True)
        for helper in HELPERS:
            shutil.copyfile(KIT / "hooks" / (helper + ".py"), target / (helper + ".py"))
        script = target / "lifecycle.py"
        shutil.copyfile(KIT / "templates/codex/lifecycle.py", script)
        return script

    def hook(self, event, tool=None, command=None, script=None, env=None, **extra):
        payload = {"hook_event_name": event, "cwd": str(self.project),
                   "tool_name": tool, "tool_input": {"command": command}, **extra}
        res = subprocess.run([sys.executable, str(script or self.local)],
                             input=json.dumps(payload), cwd=self.project, env=env or self.env,
                             capture_output=True, text=True, timeout=15)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout) if res.stdout else None

    def assert_denied(self, value, reason_part):
        self.assertIsNotNone(value)
        decision = value["hookSpecificOutput"]
        self.assertEqual(decision["hookEventName"], "PreToolUse")
        self.assertEqual(decision["permissionDecision"], "deny")
        self.assertIn(reason_part, decision["permissionDecisionReason"])
        self.assertNotIn("additionalContext", decision)

    def config(self, script=None):
        target = (script or self.local).with_name("checks.local.json")
        target.write_text(json.dumps([sys.executable, "-c",
                                      "open('test-marker', 'w').close(); raise SystemExit(4)"]),
                          encoding="utf-8")
        return target


class CodexLifecycleTests(CodexLifecycleFixture, unittest.TestCase):
    def test_shell_guard_allows_benign_and_warns_review_required(self):
        self.assertIsNone(self.hook("PreToolUse", "Bash", "echo hello"))
        choice = "Remove-Item -Recurse sample-folder" if os.name == "nt" else "rm -r sample-folder"
        self.assertIn("recursive delete", self.hook("PreToolUse", "Bash", choice)["systemMessage"])
        self.assertFalse((self.project / "sample-folder").exists())

    def test_patch_checks_every_path_including_move_destination(self):
        def patch(*lines):
            return "\n".join(("*** Begin Patch", *lines, "*** End Patch"))

        self.assertIsNone(self.hook("PreToolUse", "apply_patch",
                                   patch("*** Add File: .env.example", "+NO_VALUE=")))
        self.assert_denied(self.hook("PreToolUse", "apply_patch",
                                    patch("*** Add File: harmless.txt", "+hello",
                                          "*** Update File: settings-example",
                                          "*** Move to: .env.local", "@@", "-old", "+new")), "holds secrets")
        self.assertIn("deletes a test", self.hook("PreToolUse", "apply_patch",
                                                 patch("*** Delete File: tests/test_sample.py"))["systemMessage"])
        self.assert_denied(self.hook("PreToolUse", "apply_patch", "not a patch"), "verify the paths")

    def test_post_dependency_feedback_is_only_user_visible(self):
        self.assertIsNone(self.hook("PostToolUse", "Bash", "echo hello", tool_response="hello"))
        out = self.hook("PostToolUse", "Bash", "python -m pip install examplepkg",
                        tool_response="exit status 1")
        self.assertEqual(set(out), {"systemMessage"})
        self.assertIn("verify", out["systemMessage"])

    def test_dependency_lookup_opt_in_uses_existing_policy(self):
        cmd = "python -m pip install examplepkg"
        self.assertIsNone(self.hook("PreToolUse", "Bash", cmd))
        env = dict(self.env, CCT_CODEX_DEPENDENCY_LOOKUP="1",
                   CCT_REGISTRY_BASE=(self.root / "no-fixture").as_uri())
        self.assert_denied(self.hook("PreToolUse", "Bash", cmd, env=env), "doesn't exist on PyPI")

    def test_global_scope_never_runs_optional_check(self):
        self.config(self.global_kit)
        self.config()
        self.assertIsNone(self.hook("Stop", script=self.global_kit))
        self.assertFalse((self.project / "test-marker").exists())

    @unittest.skipUnless(shutil.which("git"), "requires Git")
    def test_untracked_check_runs_once_tracked_check_is_skipped(self):
        subprocess.run(["git", "init", "-q", str(self.project)], env=self.env, check=True)
        config = self.config()
        marker = self.project / "test-marker"
        self.assertEqual(self.hook("Stop")["decision"], "block")
        self.assertTrue(marker.exists())
        marker.unlink()
        self.assertIsNone(self.hook("Stop", stop_hook_active=True))
        self.assertFalse(marker.exists())
        subprocess.run(["git", "-C", str(self.project), "add", "-f", "--", str(config)], env=self.env, check=True)
        self.assertIn("tracked by Git", self.hook("Stop")["systemMessage"])
        self.assertFalse(marker.exists())

    def test_non_repo_declines_checks_without_executing(self):
        self.config()
        self.assertIn("systemMessage", self.hook("Stop"))
        self.assertFalse((self.project / "test-marker").exists())

    def test_linked_check_is_never_used(self):
        outsider = self.root / "other.json"
        outsider.write_text("[]", encoding="utf-8")
        link = self.local.with_name("checks.local.json")
        try:
            link.symlink_to(outsider)
        except OSError:
            self.skipTest("symlinks unavailable")
        self.assertIn("non-linked", self.hook("Stop")["systemMessage"])
        self.assertFalse((self.project / "test-marker").exists())
