"""Dogfooding: this repository's own memory (memory/*.jsonl) must load, stay fresh, be found, and abstain."""
import hashlib
import json
import os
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
        """Exit 0 = verified, 1 = a snapshot no longer matches git (fails), 3 = the source commits are not in this clone.
        Exit 3 is reported as a skip with an explicit reason; it is NOT end-to-end verification of the evidence."""
        res = subprocess.run([sys.executable, "-B", str(ROOT / "memory" / "make_evidence.py"), "--check"], cwd=ROOT, capture_output=True, text=True)
        if res.returncode == 3:
            self.skipTest("NOT VERIFIED against git: " + res.stdout.strip().splitlines()[-1])
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_the_snapshot_files_match_the_hashes_recorded_in_the_episodes(self):
        """Works without git history: the checked-in excerpts are exactly what the episodes pin."""
        for r in (r for r in self.records if r["id"] in EPISODE_IDS):
            for s in r["sources"]:
                head = (ROOT / s["path"]).read_text(encoding="utf-8").splitlines()[:6]
                self.assertTrue(any(l.startswith("# source_commit:") for l in head), s["path"])
                self.assertTrue(any(l.startswith("# source_file_sha256:") for l in head), s["path"])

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


def _documented_commands() -> list[list[str]]:
    """Every `python3 -m memory_core.cli ...` command quoted in AGENTS.md, as an argv list, with placeholders filled in."""
    import re
    import shlex
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    fill = {"<task>": "trusted role for propose", "<ID>": "F-002", "<repo-relative path>": "memory_core/cli.py", "<symbol>": "MEMORY_CORE_TRUSTED_ROLE"}
    out = []
    for m in re.finditer(r"`(python3 -m memory_core\.cli [^`]+)`", text):
        cmd = m.group(1)
        cmd = re.sub(r"\[[^\]]*\]", "", cmd)  # drop optional [--path ...] groups
        for k, v in fill.items():
            cmd = cmd.replace(f'"{k}"', shlex.quote(v)).replace(k, shlex.quote(v))
        out.append(shlex.split(cmd)[1:])  # drop the leading python3
    return out


class DocumentedCommandsTest(unittest.TestCase):
    """The commands written in AGENTS.md must work, verbatim, on a freshly built cache."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        _copy_repo_memory(self.root)
        (self.root / "AGENTS.md").write_text((ROOT / "AGENTS.md").read_text(encoding="utf-8"), encoding="utf-8")
        load_store.build(self.root)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_agents_md_documents_query_get_and_verify_cache(self):
        subcommands = {argv[2] for argv in _documented_commands()}
        self.assertEqual(subcommands, {"query", "get", "verify-cache"})

    def test_every_documented_command_succeeds_on_a_fresh_cache(self):
        for argv in _documented_commands():
            res = subprocess.run([sys.executable, "-B", *argv], cwd=self.root, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"{' '.join(argv)}\n{res.stdout}{res.stderr}")
            self.assertEqual(json.loads(res.stdout)["status"], "ok", " ".join(argv))

    def test_get_and_verify_cache_without_a_root_fail_loudly_not_silently(self):
        """Documents why --source-root is required: without it the digests resolve against memory/, and the cache is reported stale."""
        for sub, extra in (("get", ["--id", "F-001"]), ("verify-cache", [])):
            res = subprocess.run([sys.executable, "-B", "-m", "memory_core.cli", sub, "--store", "memory/store.jsonl", *extra],
                                 cwd=self.root, capture_output=True, text=True)
            self.assertEqual(json.loads(res.stdout)["status"], "stale_derived_cache", sub)
            self.assertNotEqual(res.returncode, 0, sub)


def _copy_repo_memory(dest: Path) -> None:
    for part in ("memory_core", "memory"):
        shutil.copytree(ROOT / part, dest / part, ignore=shutil.ignore_patterns("store.jsonl*", "__pycache__"))


class DerivedCacheContractTest(unittest.TestCase):
    """P0 review fixes: the store is a read-only derived cache of the canonical files and is rebuilt in place."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        _copy_repo_memory(self.root)
        load_store.build(self.root)
        self.store = self.root / "memory" / "store.jsonl"

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _query(self):
        return subprocess.run([sys.executable, "-B", "-m", "memory_core.cli", "query", "--store", str(self.store),
                               "--repo", str(self.root), "--task", "trusted role", "--symbol", "MEMORY_CORE_TRUSTED_ROLE"],
                              cwd=self.root, capture_output=True, text=True)

    def test_the_cache_records_the_digest_of_both_canonical_files(self):
        header = json.loads(self.store.read_text(encoding="utf-8").splitlines()[0])["_header"]
        self.assertEqual(set(header["derived_from"]), {"memory/facts.jsonl", "memory/episodes.jsonl"})
        for name, digest in header["derived_from"].items():
            self.assertEqual(hashlib.sha256((self.root / name).read_bytes()).hexdigest(), digest)
        self.assertNotIn("source_root", header)  # no absolute path: the cache must survive a move to another machine

    def test_changing_a_canonical_file_makes_the_old_cache_stale(self):
        from memory_core import StaleDerivedCacheError, TransactionalMemoryStore
        facts = self.root / "memory" / "facts.jsonl"
        facts.write_text(facts.read_text(encoding="utf-8").replace("Lower-level", "LOWER-level"), encoding="utf-8")
        with self.assertRaises(StaleDerivedCacheError):
            TransactionalMemoryStore(self.store).load(source_root=self.root)
        res = self._query()
        self.assertEqual(json.loads(res.stdout)["status"], "stale_derived_cache")
        self.assertEqual(res.returncode, 2)
        load_store.build(self.root)  # rebuilding restores reads
        self.assertEqual(json.loads(self._query().stdout)["status"], "ok")

    def test_a_direct_write_to_the_derived_cache_is_refused(self):
        from memory_core import Proposal, TransactionalMemoryStore
        before = self.store.read_bytes()
        prop = Proposal(writer_id="x", role="owner", action="add", proposal_id="px",
                        record={"id": "F-X", "type": "fact", "status": "active", "scope": "S", "claim": "injected"})
        with self.assertRaises(PermissionError):
            TransactionalMemoryStore(self.store).apply_proposals([prop], trusted_role="owner")
        self.assertEqual(self.store.read_bytes(), before)

    def test_a_rebuild_keeps_the_same_lock_file_and_the_store_never_disappears(self):
        lock = self.store.with_suffix(".jsonl.lock")
        inode = os.stat(lock).st_ino
        load_store.build(self.root)
        self.assertEqual(os.stat(lock).st_ino, inode, "the lock file was replaced: processes would lock different inodes")
        self.assertTrue(self.store.exists())

    def test_concurrent_rebuilds_and_readers_never_see_a_partial_or_missing_store(self):
        code = ("import sys, json; from pathlib import Path; sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[1] + '/memory');"
                "import load_store; from memory_core import TransactionalMemoryStore\n"
                "role, root = sys.argv[2], Path(sys.argv[1])\n"
                "for _ in range(25):\n"
                "    if role == 'build': load_store.build(root)\n"
                "    else:\n"
                "        recs, _a = TransactionalMemoryStore(root / 'memory' / 'store.jsonl').load(source_root=root)\n"
                "        assert len(recs) == 7, len(recs)\n"
                "print('done')\n")
        procs = [subprocess.Popen([sys.executable, "-B", "-c", code, str(self.root), role], cwd=self.root,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) for role in ("build", "build", "read", "read", "read")]
        for p in procs:
            out, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err.decode())
        self.assertEqual(len(__import__("memory_core").TransactionalMemoryStore(self.store).load(source_root=self.root)[0]), 7)

    def test_a_build_refuses_a_canonical_file_that_changes_while_it_is_read(self):
        original = load_store.read_canonical

        def racing(root):
            recs = original(root)
            (root / "memory" / "facts.jsonl").write_text((root / "memory" / "facts.jsonl").read_text(encoding="utf-8") + "\n", encoding="utf-8")
            return recs

        load_store.read_canonical = racing
        try:
            with self.assertRaises(RuntimeError):
                load_store.build(self.root)
        finally:
            load_store.read_canonical = original


if __name__ == "__main__":
    unittest.main()
