"""Contract checks for the installed standalone Codex content."""

import re
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from generate_codex_agents import drift, frontmatter, generated  # noqa: E402


class CodexContentTests(unittest.TestCase):
    def test_native_agent_files_are_generated_from_claude_sources(self):
        expected = generated()
        self.assertTrue(expected)
        self.assertEqual(drift(expected), [])
        for output in expected.values():
            self.assertEqual(
                re.findall(r"^([a-z_]+) = ", output, re.M),
                ["name", "description", "developer_instructions"],
            )
            self.assertNotIn("CLAUDE.md", output)
            self.assertNotIn(".claude/rules/", output)

    def test_drift_detects_missing_changed_and_unexpected_files(self):
        expected = {"cct-example.toml": "before", "cct-missing.toml": "expected"}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            (path / "cct-example.toml").write_text("after", encoding="utf-8")
            (path / "unmanaged.toml").write_text("unexpected", encoding="utf-8")
            self.assertEqual(
                drift(expected, path),
                ["cct-example.toml", "cct-missing.toml", "unmanaged.toml"],
            )

    def test_all_installed_skills_have_standalone_codex_frontmatter(self):
        skills = ROOT / "templates" / "codex" / "skills"
        found = set()
        for folder in sorted(skills.iterdir()):
            if not folder.is_dir():
                continue
            with self.subTest(skill=folder.name):
                fields, body = frontmatter((folder / "SKILL.md").read_text(encoding="utf-8"))
                self.assertEqual(set(fields), {"name", "description"})
                self.assertEqual(fields["name"], folder.name)
                self.assertRegex(fields["name"], r"^cct-[a-z0-9]+(?:-[a-z0-9]+)*$")
                self.assertTrue(fields["description"])
                self.assertTrue(body.startswith("# "))
                self.assertNotIn("$ARGUMENTS", body)
                found.add(folder.name)
        self.assertIn("cct-setup", found)
        self.assertIn("cct-review", found)


if __name__ == "__main__":
    unittest.main()
