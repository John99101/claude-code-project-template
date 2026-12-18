"""Codex snapshots copy team guidance, not private or external imports."""

import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


KIT = Path(__file__).resolve().parents[1]
AGENT_FILES = KIT / "hooks" / "agent_files.py"


class CodexSnapshotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.proj = self.root / "project"
        self.proj.mkdir()
        self.snapshot = runpy.run_path(str(AGENT_FILES))["codex_snapshot"]
        self.env = dict(os.environ, CODEX_HOME=str(self.root / "home"), CLAUDE_PROJECT_DIR=str(self.proj))

    def put(self, rel, text):
        path = self.proj / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def install(self, *args):
        p = subprocess.run(
            [sys.executable, str(KIT / "install.py"), "--tool", "codex", "--project", str(self.proj), *args],
            cwd=self.proj, env=self.env, text=True, capture_output=True, timeout=15,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def check(self, code):
        p = subprocess.run(
            [sys.executable, str(AGENT_FILES), "--check"], cwd=self.proj,
            env=self.env, text=True, capture_output=True, timeout=15,
        )
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p.stdout

    def test_inlines_file_relative_imports_and_escaped_spaces(self):
        self.put("CLAUDE.md", "Project rules\n- Build @docs/start.md\n")
        self.put("docs/start.md", "START HERE\n@More\\ Docs/deep.md\n")
        self.put("docs/More Docs/deep.md", "Run the local tests.\n")
        self.put(".claude/CLAUDE.md", "@shared.md\n")
        self.put(".claude/shared.md", "Keep both shared sources.\n")
        result = self.snapshot(self.proj)
        for fragment in ("Project rules", "START HERE", "Run the local tests.",
                         "Source: docs/More Docs/deep.md", "Keep both shared sources."):
            self.assertIn(fragment, result)
        self.assertNotIn("@docs/start.md", result)

    def test_ignores_imports_in_code_and_quoted_paths(self):
        references = "Literal `@not-snapshot.md`.\n```md\n@not-snapshot.md\n```\n@\"not-snapshot.md\"\n"
        self.put("CLAUDE.md", references + "@include.md\n")
        self.put("not-snapshot.md", "Never expand these examples.")
        self.put("include.md", "Include this.")
        result = self.snapshot(self.proj)
        self.assertIn(references, result)
        self.assertIn("Include this.", result)
        self.assertNotIn("Never expand these examples.", result)

    def test_cycle_is_not_followed(self):
        self.put("CLAUDE.md", "Unique root text\n@recursive.md\n")
        self.put("recursive.md", "Unique nested text\n@CLAUDE.md\n")
        result = self.snapshot(self.proj)
        self.assertEqual(result.count("Unique root text"), 1)
        self.assertEqual(result.count("Unique nested text"), 1)
        self.assertIn("<!-- skipped import: CLAUDE.md (cycle) -->", result)

    def test_import_depth_is_four_hops(self):
        self.put("CLAUDE.md", "@hop1.md\n")
        for hop in range(1, 6):
            self.put(f"hop{hop}.md", f"Actual imported body {hop}\n@hop{hop + 1}.md\n")
        result = self.snapshot(self.proj)
        self.assertIn("Actual imported body 4", result)
        self.assertNotIn("Actual imported body 5", result)
        self.assertIn("<!-- skipped import: hop5.md (depth limit) -->", result)

    def test_outside_home_and_local_imports_never_contribute(self):
        secret = self.root / "outside.md"
        secret.write_text("Outside file contents", encoding="utf-8")
        self.put("CLAUDE.local.md", "Personal instruction")
        self.put("CLAUDE.md", "@../outside.md\n@~/personal.md\n@CLAUDE.local.md\n")
        result = self.snapshot(self.proj)
        for path in ("../outside.md", "~/personal.md", "CLAUDE.local.md"):
            self.assertIn(f"<!-- skipped import: {path} (", result)
        self.assertNotIn("Outside file contents", result)
        self.assertNotIn("Personal instruction", result)

    def test_symlinks_cannot_copy_outside_or_local_files(self):
        (self.root / "outside.md").write_text("Outside data")
        local = self.put("CLAUDE.local.md", "Local data")
        try:
            (self.proj / "alias-outside.md").symlink_to(self.root / "outside.md")
            (self.proj / "alias-local.md").symlink_to(local)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable")
        self.put("CLAUDE.md", "@alias-outside.md\n@alias-local.md\n")
        result = self.snapshot(self.proj)
        self.assertIn("<!-- skipped import: alias-outside.md (", result)
        self.assertIn("<!-- skipped import: alias-local.md (", result)
        self.assertNotIn("Outside data", result)
        self.assertNotIn("Local data", result)

    def test_untouched_snapshot_refresh_and_specific_stale_message(self):
        source = self.put("CLAUDE.md", "# Team\n@rules.md\n")
        self.put("rules.md", "Original guideline.\n")
        self.install()
        agents = self.proj / "AGENTS.md"
        self.assertIn("Original guideline.", agents.read_text(encoding="utf-8"))
        self.check(0)
        self.put("rules.md", "Updated guideline.\n")
        stale = self.check(1)
        self.assertIn("AGENTS.md is an outdated Codex copy of CLAUDE.md", stale)
        self.assertIn("python3 install.py --tool codex --update", stale)
        self.assertNotIn("add a line", stale)
        self.install("--update")
        self.check(0)
        self.assertIn("Updated guideline.", agents.read_text(encoding="utf-8"))
        self.assertEqual(source.read_text(encoding="utf-8"), "# Team\n@rules.md\n")
        agents.write_bytes(b"Kept user edit\r\n")
        self.put("rules.md", "Much later guideline.\n")
        self.install("--update")
        self.assertEqual(agents.read_bytes(), b"Kept user edit\r\n")


if __name__ == "__main__":
    unittest.main()
