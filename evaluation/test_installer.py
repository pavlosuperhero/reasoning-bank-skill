"""Unit tests for the interactive/CLI skill installer (user scope and project scope)."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from install import CANONICAL_SKILL, compute_destinations, install_skill


class InstallerTest(unittest.TestCase):
    def test_project_scope_deduplicates_codex_and_agy(self):
        with tempfile.TemporaryDirectory(prefix="rb-inst-proj-") as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)

            dests = compute_destinations("project", ["all"], project_root=repo)
            paths = [p for p, _ in dests]
            # .claude/skills, .agents/skills (codex+agy), .github/skills -> 3 deduplicated files
            self.assertEqual(len(paths), 3)
            agents_entry = next(clients for p, clients in dests if ".agents/skills" in str(p))
            self.assertEqual(agents_entry, ["codex", "agy"])

            res = install_skill("project", ["all"], project_root=repo)
            self.assertEqual(len(res), 3)
            canonical = CANONICAL_SKILL.read_bytes()
            for item in res:
                self.assertEqual(item["status"], "installed")
                self.assertEqual(Path(item["path"]).read_bytes(), canonical)

            # Second identical install is idempotent (`up_to_date`)
            res2 = install_skill("project", ["all"], project_root=repo)
            self.assertTrue(all(i["status"] == "up_to_date" for i in res2))

    def test_user_scope_and_overwrite_guard(self):
        with tempfile.TemporaryDirectory(prefix="rb-inst-user-") as tmp:
            fake_home = Path(tmp) / "home"
            fake_home.mkdir()

            res = install_skill("user", ["claude", "agy"], home_dir=fake_home)
            self.assertEqual(len(res), 2)
            claude_dst = fake_home / ".claude" / "skills" / "reasoning-bank" / "SKILL.md"
            agy_dst = fake_home / ".gemini" / "config" / "skills" / "reasoning-bank" / "SKILL.md"
            self.assertTrue(claude_dst.is_file())
            self.assertTrue(agy_dst.is_file())

            # Mutating installed copy blocks silent overwrite without --force
            claude_dst.write_text("# local edit\n", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                install_skill("user", ["claude"], home_dir=fake_home, force=False)

            # With force=True, refreshes cleanly and matches canonical bytes
            updated = install_skill("user", ["claude"], home_dir=fake_home, force=True)
            self.assertEqual(updated[0]["status"], "updated")
            self.assertEqual(claude_dst.read_bytes(), CANONICAL_SKILL.read_bytes())

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory(prefix="rb-inst-dry-") as tmp:
            fake_home = Path(tmp) / "home"
            fake_home.mkdir()
            res = install_skill("user", ["all"], home_dir=fake_home, dry_run=True)
            self.assertEqual(len(res), 4)
            self.assertTrue(all(r["status"] == "dry_run:installed" for r in res))
            self.assertEqual(list(fake_home.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
