"""Dogfooding: this repository's own memory (memory/*.jsonl) must load, stay fresh, be found, and abstain."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "memory"))

import load_store  # noqa: E402

FACT_IDS = {"F-001", "F-002", "F-003"}
EPISODE_IDS = {"R-001", "R-002", "R-003", "R-004"}


def _cli(root: Path, *args: str) -> dict:
    res = subprocess.run([sys.executable, "-B", "-m", "memory_core.cli", "query", "--store", str(root / "memory" / "store.jsonl"),
                          "--repo", str(root), *args], cwd=root, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


class RepoMemoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        for part in ("memory_core", "memory"):
            shutil.copytree(ROOT / part, cls.tmp / part, ignore=shutil.ignore_patterns("store.jsonl*", "__pycache__"))
        for f in ("trials", "evaluation"):  # facts cite files only under memory_core, but keep layout identical
            pass
        cls.records = load_store.read_canonical(cls.tmp)
        load_store.build(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_ids_are_unique_and_complete(self):
        self.assertEqual({r["id"] for r in self.records}, FACT_IDS | EPISODE_IDS)

    def test_every_source_is_a_real_repo_path_with_a_matching_hash(self):
        for r in self.records:
            self.assertTrue(r["sources"], r["id"])
            for s in r["sources"]:
                p = ROOT / s["path"]
                self.assertTrue(p.is_file(), f"{r['id']}: {s['path']} is not a file in this checkout")
                self.assertFalse(s["path"].startswith(("git:", "/")), r["id"])
                self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), s["sha256"], f"{r['id']}: {s['path']} drifted")

    def test_evidence_snapshots_are_reproducible_from_git(self):
        res = subprocess.run([sys.executable, "-B", str(ROOT / "memory" / "make_evidence.py"), "--check"], cwd=ROOT, capture_output=True, text=True)
        if "fatal: invalid object name" in res.stderr or "bad object" in res.stderr or "unknown revision" in res.stderr:
            self.skipTest("evidence commits are not available in this clone (unmerged branches not fetched)")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_episodes_have_the_required_fields_and_state_their_limits(self):
        for r in (r for r in self.records if r["id"] in EPISODE_IDS):
            for k in ("trigger", "observation", "cause", "action", "verification_and_limits", "scope"):
                self.assertTrue(r.get(k), f"{r['id']} missing {k}")
            self.assertIn(r["cause"]["confidence"], {"high", "medium", "low"})
            self.assertEqual(r["status"], "historical_observation")

    def test_no_fact_claims_the_environment_variable_authenticates(self):
        f2 = next(r for r in self.records if r["id"] == "F-002")
        self.assertIn("not authentication", f2["claim"])

    def test_the_facts_are_found_with_a_compact_answer(self):
        out = _cli(self.tmp, "--task", "trusted role for propose", "--path", "memory_core/cli.py", "--symbol", "MEMORY_CORE_TRUSTED_ROLE")
        self.assertEqual([r["id"] for r in out["selected"]], ["F-002"])
        self.assertLess(len(json.dumps(out["selected"], ensure_ascii=False)), 1800)

    def test_an_episode_is_found_only_when_its_trigger_is_confirmed(self):
        task = "Adding a CLI flag, JSON field, repository file or model-produced value that is meant to establish who the caller is"
        self.assertEqual(_cli(self.tmp, "--task", task)["selected"], [])
        out = _cli(self.tmp, "--task", task, "--confirm-trigger", "R-003")
        self.assertEqual([r["id"] for r in out["selected"]], ["R-003"])

    def test_an_unrelated_task_abstains(self):
        out = _cli(self.tmp, "--task", "Rename a css color variable in the documentation website")
        self.assertEqual((out["selected"], out["withheld"]), ([], []))

    def test_a_changed_source_invalidates_the_fact(self):
        root = Path(tempfile.mkdtemp())
        try:
            for part in ("memory_core", "memory"):
                shutil.copytree(ROOT / part, root / part, ignore=shutil.ignore_patterns("store.jsonl*", "__pycache__"))
            with (root / "memory_core" / "engine.py").open("a", encoding="utf-8") as fh:
                fh.write("# drift\n")
            load_store.build(root)
            out = _cli(root, "--task", "default trigger confirmation in MemoryIndex query", "--path", "memory_core/engine.py",
                       "--symbol", "require_trigger_confirmation")
            self.assertEqual(out["selected"], [])
            self.assertEqual(out["withheld"][0]["eligibility_result"], "needs_verification")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_a_missing_evidence_snapshot_blocks_the_episode(self):
        root = Path(tempfile.mkdtemp())
        try:
            for part in ("memory_core", "memory"):
                shutil.copytree(ROOT / part, root / part, ignore=shutil.ignore_patterns("store.jsonl*", "__pycache__"))
            (root / "memory" / "evidence" / "R-003-role-resolution.txt").unlink()
            load_store.build(root)
            out = _cli(root, "--task", "Adding a CLI flag, JSON field, repository file or model-produced value that is meant to establish who the caller is",
                       "--confirm-trigger", "R-003")
            self.assertEqual(out["selected"], [])
            self.assertEqual(out["withheld"][0]["eligibility_result"], "blocked")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_the_derived_store_is_not_committed(self):
        res = subprocess.run(["git", "ls-files", "memory/store.jsonl"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(res.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
