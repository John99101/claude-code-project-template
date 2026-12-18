"""Codex guard compatibility against the unchanged Claude entry point."""
import json
import os
import subprocess
import sys
import time
import unittest

from test_codex_lifecycle import CodexLifecycleFixture, KIT


def add_patch(*paths):
    return "\n".join(["*** Begin Patch"] + [line for path in paths
                        for line in (f"*** Add File: {path}", "+review fixture")]
                     + ["*** End Patch"])


class ReviewGuards(CodexLifecycleFixture, unittest.TestCase):
    def config_project(self, **settings):
        path = self.project / ".claude/cct.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(settings), encoding="utf-8")

    def test_all_ask_modes_for_bash_and_patch(self):
        for mode, keys in (("warn", {"systemMessage"}), ("allow", set()), ("deny", {"hookSpecificOutput"})):
            with self.subTest(mode=mode):
                self.config_project(codex_ask=mode)
                for tool, command in (("Bash", "git push --force"),
                                      ("apply_patch", add_patch(".github/workflows/ci.yml"))):
                    reply = self.hook("PreToolUse", tool, command)
                    self.assertEqual(set(reply or {}), keys)
                    if mode == "deny":
                        self.assertEqual(reply["hookSpecificOutput"]["permissionDecision"], "deny")
                    if mode == "warn":
                        self.assertNotIn("additionalContext", reply)

    def test_hard_denials_survive_ask_allow_and_other_warnings(self):
        for mode in ("allow", "warn", "deny"):
            with self.subTest(mode=mode):
                self.config_project(codex_ask=mode)
                self.assert_denied(self.hook("PreToolUse", "Bash", "rm -rf /"), "cct guard")
                self.assert_denied(self.hook("PreToolUse", "apply_patch", add_patch(".env")), "holds secrets")
                self.assert_denied(self.hook("PreToolUse", "apply_patch", add_patch("secrets/test.txt")), "secret file")
                self.assert_denied(self.hook("PreToolUse", "apply_patch", add_patch(".git/config")), "git internals")
        self.config_project(codex_ask="warn")
        self.assert_denied(self.hook("PreToolUse", "apply_patch",
                                     add_patch(".github/workflows/ci.yml", ".env")), "holds secrets")

    def test_project_configure_off_custom_paths_and_test_opt_out(self):
        self.config_project(guard_level="off")
        self.assertIsNone(self.hook("PreToolUse", "Bash", "git push --force"))
        self.assertIsNone(self.hook("PreToolUse", "apply_patch", add_patch(".github/workflows/ci.yml")))
        self.config_project(protected_paths=["generated/"], test_guard=False,
                            protect_lockfiles=False, dependency_check=False)
        self.assert_denied(self.hook("PreToolUse", "apply_patch", add_patch("generated/data.txt")), "protected path")
        self.assertIsNone(self.hook("PreToolUse", "apply_patch",
                                    "*** Begin Patch\n*** Delete File: tests/test_sample.py\n*** End Patch"))
        self.assertIsNone(self.hook("PreToolUse", "apply_patch", add_patch("package-lock.json")))
        self.assertIsNone(self.hook("PostToolUse", "Bash", "python -m pip install examplepkg"))

    def test_global_policy_warning_once_per_session(self):
        self.config_project(guard_level="off", test_guard=False)
        for sid in ("fixture-one", "fixture-two"):
            reply = self.hook("PreToolUse", "Bash", "echo hello", script=self.global_kit, session_id=sid)
            self.assertEqual(set(reply), {"systemMessage"})
            self.assertIn("guard_level, test_guard", reply["systemMessage"])
            self.assertIsNone(self.hook("PreToolUse", "Bash", "echo hello", script=self.global_kit, session_id=sid))

    def test_old_session_markers_are_pruned(self):
        self.config_project(guard_level="off")
        notices = self.global_kit.parent / "notices"
        notices.mkdir()
        old, recent, other = notices / ("c" * 64), notices / ("d" * 64), notices / "keep.txt"
        for marker in (old, recent, other):
            marker.write_text("")
        week_ago = time.time() - 8 * 86400
        os.utime(old, (week_ago, week_ago))
        os.utime(other, (week_ago, week_ago))
        self.assertIsNotNone(self.hook("PreToolUse", "Bash", "echo hello", script=self.global_kit,
                                       session_id="fixture-new"))
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists())
        self.assertTrue(other.exists())

    def test_claude_and_codex_file_policy_agree(self):
        self.config_project(protected_paths=["generated/"])
        env = dict(self.env, CLAUDE_PROJECT_DIR=str(self.project),
                   CLAUDE_CONFIG_DIR=str(self.root / "isolated-home"))
        for path in (".env", ".env.example", ".git/config", "secrets/note.txt",
                     "generated/output.txt", ".github/workflows/ci.yml", "Cargo.lock", "README.md"):
            with self.subTest(path=path):
                res = subprocess.run([sys.executable, str(KIT / "hooks/protect_files.py")],
                                     input=json.dumps({"tool_input": {"file_path": str(self.project / path),
                                                                       "content": "review fixture"}}),
                                     cwd=self.project, env=env, text=True, capture_output=True, timeout=15)
                self.assertEqual(res.returncode, 0, res.stderr)
                claude = json.loads(res.stdout)["hookSpecificOutput"] if res.stdout else None
                codex = self.hook("PreToolUse", "apply_patch", add_patch(path))
                if claude is None:
                    self.assertIsNone(codex)
                elif claude["permissionDecision"] == "deny":
                    self.assertEqual(codex, {"hookSpecificOutput": claude})
                else:
                    self.assertEqual(codex, {"systemMessage": claude["permissionDecisionReason"].replace(
                        " Confirm to continue.", "")})
