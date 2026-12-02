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

SEED_FACT_IDS = {"F-001", "F-002", "F-003"}
SEED_EPISODE_IDS = {"R-001", "R-002", "R-003", "R-004"}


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
        ids = [r["id"] for r in self.records]
        self.assertEqual(len(ids), len(set(ids)), "duplicate record IDs")
        self.assertTrue((SEED_FACT_IDS | SEED_EPISODE_IDS).issubset(set(ids)))
        for r in self.records:
            if r.get("type") == "fact":
                self.assertTrue(r["id"].startswith("F-"), r["id"])
            elif r.get("type") == "episode":
                self.assertTrue(r["id"].startswith("R-"), r["id"])
            else:
                self.fail(f"Unexpected record type on {r['id']}: {r.get('type')!r}")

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
        """Works without git history: the checked-in excerpts under memory/evidence/ carry provenance headers."""
        for r in (r for r in self.records if r.get("type") == "episode"):
            for s in r["sources"]:
                if not s["path"].startswith("memory/evidence/"):
                    continue
                head = (ROOT / s["path"]).read_text(encoding="utf-8").splitlines()[:6]
                self.assertTrue(any(l.startswith("# source_commit:") for l in head), s["path"])
                self.assertTrue(any(l.startswith("# source_file_sha256:") for l in head), s["path"])

    def test_episodes_have_the_required_fields_and_state_their_limits(self):
        for r in (r for r in self.records if r.get("type") == "episode"):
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

    def test_applies_when_rules_positive_negated_unrelated_and_unsupported_controls(self):
        """Episodes carrying applies_when (R-005, R-007) pass positive checks and reject negative/unsupported controls."""
        from memory_core import MemoryIndex, WorktreeState

        idx = MemoryIndex(self.records)
        state = WorktreeState.from_worktree(ROOT, self.records, confirmed_trigger_ids={"R-005", "R-007"})

        def _claim(action: str, target: str, task: str, phrase: str) -> dict:
            start = task.index(phrase)
            return {
                "action": action,
                "target": target,
                "polarity": "affirmed",
                "intent": "change_request",
                "temporal_scope": "current_task",
                "witness": {"text": phrase, "start": start, "end": start + len(phrase)},
            }

        # R-005: positive, negated, unrelated, unsupported construction, and no-claim bypass resistance
        pos_r5 = "Run the sealed holdout evaluation harness"
        res = idx.query(pos_r5, state=state, response_schema=2,
                        applicability_claims={"R-005": [_claim("perform", "sealed_holdout", pos_r5, "Run the sealed holdout")]})
        self.assertEqual([r["id"] for r, _ in res.applicable_advice], ["R-005"])
        self.assertEqual(res.confirmation_basis_by_id["R-005"], "deterministic_witness")
        self.assertEqual(res.applicable_advice[0][1].eligibility_result, "historical_only")

        neg_r5 = "Do not run the sealed holdout"
        res_neg = idx.query(neg_r5, state=state, response_schema=2,
                            applicability_claims={"R-005": [_claim("perform", "sealed_holdout", neg_r5, "run the sealed holdout")]})
        self.assertEqual(res_neg.applicable_advice, [])
        self.assertEqual(res_neg.applicability_traces["R-005"].applicability_verdict, "excluded")

        unrel_r5 = "Run the logging benchmark for docs"
        res_unrel = idx.query(unrel_r5, state=state, response_schema=2,
                              applicability_claims={"R-005": [_claim("perform", "sealed_holdout", unrel_r5, "Run the logging")]})
        self.assertEqual(res_unrel.applicable_advice, [])

        unsup_r5 = '"Run the sealed holdout" is an example command'
        res_unsup = idx.query(unsup_r5, state=state, response_schema=2,
                              applicability_claims={"R-005": [_claim("perform", "sealed_holdout", unsup_r5, "Run the sealed holdout")]})
        self.assertEqual(res_unsup.applicable_advice, [])
        self.assertEqual(res_unsup.applicability_traces["R-005"].primary_reason, "unsupported_construction")

        res_noclaim = idx.query(pos_r5, state=state, response_schema=2)
        self.assertEqual(res_noclaim.applicable_advice, [])
        self.assertEqual(res_noclaim.applicability_traces["R-005"].primary_reason, "no_witness")

        # R-007: positive, negated, unrelated, unsupported construction, and no-claim bypass resistance
        pos_r7 = "Verify the derived cache body integrity hashing"
        res7 = idx.query(pos_r7, state=state, response_schema=2,
                         applicability_claims={"R-007": [_claim("perform", "derived_cache", pos_r7, "Verify the derived cache")]})
        self.assertEqual([r["id"] for r, _ in res7.applicable_advice], ["R-007"])
        self.assertEqual(res7.confirmation_basis_by_id["R-007"], "deterministic_witness")
        self.assertEqual(res7.applicable_advice[0][1].eligibility_result, "historical_only")

        neg_r7 = "Do not rebuild the derived cache"
        res7_neg = idx.query(neg_r7, state=state, response_schema=2,
                             applicability_claims={"R-007": [_claim("perform", "derived_cache", neg_r7, "rebuild the derived cache")]})
        self.assertEqual(res7_neg.applicable_advice, [])
        self.assertEqual(res7_neg.applicability_traces["R-007"].applicability_verdict, "excluded")

        unrel_r7 = "Rebuild the CSS bundle for docs"
        res7_unrel = idx.query(unrel_r7, state=state, response_schema=2,
                               applicability_claims={"R-007": [_claim("perform", "derived_cache", unrel_r7, "Rebuild the CSS")]})
        self.assertEqual(res7_unrel.applicable_advice, [])

        unsup_r7 = "Stop rebuilding the derived cache"
        res7_unsup = idx.query(unsup_r7, state=state, response_schema=2,
                               applicability_claims={"R-007": [_claim("perform", "derived_cache", unsup_r7, "rebuilding the derived cache")]})
        self.assertEqual(res7_unsup.applicable_advice, [])
        self.assertEqual(res7_unsup.applicability_traces["R-007"].primary_reason, "unsupported_construction")

        res7_noclaim = idx.query(pos_r7, state=state, response_schema=2)
        self.assertEqual(res7_noclaim.applicable_advice, [])
        self.assertEqual(res7_noclaim.applicability_traces["R-007"].primary_reason, "no_witness")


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
        expected_count = len(load_store.read_canonical(self.root))
        code = ("import sys, json; from pathlib import Path; sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[1] + '/memory');"
                "import load_store; from memory_core import TransactionalMemoryStore\n"
                "role, root, expected = sys.argv[2], Path(sys.argv[1]), int(sys.argv[3])\n"
                "for _ in range(25):\n"
                "    if role == 'build': load_store.build(root)\n"
                "    else:\n"
                "        recs, _a = TransactionalMemoryStore(root / 'memory' / 'store.jsonl').load(source_root=root)\n"
                "        assert len(recs) == expected, len(recs)\n"
                "print('done')\n")
        procs = [subprocess.Popen([sys.executable, "-B", "-c", code, str(self.root), role, str(expected_count)], cwd=self.root,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) for role in ("build", "build", "read", "read", "read")]
        for p in procs:
            out, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err.decode())
        self.assertEqual(len(__import__("memory_core").TransactionalMemoryStore(self.store).load(source_root=self.root)[0]), expected_count)

    def test_p1c_canonical_mutation_after_single_read_fails_closed(self):
        from memory_core import StaleDerivedCacheError, TransactionalMemoryStore

        facts_path = (self.root / "memory" / "facts.jsonl").resolve()
        bytes_a = facts_path.read_bytes()
        rec_b = json.dumps({"id": "F-999", "type": "fact", "status": "active", "scope": "B", "claim": "from B"}) + "\n"
        bytes_b = rec_b.encode("utf-8")

        orig_read_bytes = Path.read_bytes

        def read_b_then_revert_to_a(p: Path) -> bytes:
            if p.resolve() == facts_path:
                # Simulate A->B->A window where the single read observes B while disk returns to A immediately after
                facts_path.write_bytes(bytes_a)
                return bytes_b
            return orig_read_bytes(p)

        Path.read_bytes = read_b_then_revert_to_a
        try:
            load_store.build(self.root)
        finally:
            Path.read_bytes = orig_read_bytes

        # Cache contains (records_B, sha256(B)), while disk has A -> MUST fail closed, never return B for A
        with self.assertRaises(StaleDerivedCacheError):
            TransactionalMemoryStore(self.store).verify_derived_cache(source_root=self.root)
        with self.assertRaises(StaleDerivedCacheError):
            TransactionalMemoryStore(self.store).load(source_root=self.root)

    def test_p1a_missing_derived_cache_rejects_propose_verify_get_and_query(self):
        from memory_core import StaleDerivedCacheError, TransactionalMemoryStore

        self.store.unlink()
        self.assertFalse(self.store.exists())

        # verify-cache on missing cache must fail closed (stale_derived_cache), not ok
        vc = subprocess.run(
            [sys.executable, "-B", "-m", "memory_core.cli", "verify-cache",
             "--store", str(self.store), "--source-root", str(self.root)],
            cwd=self.root, capture_output=True, text=True,
        )
        self.assertEqual(vc.returncode, 2, vc.stdout + vc.stderr)
        self.assertEqual(json.loads(vc.stdout)["status"], "stale_derived_cache")

        # propose against missing derived-store target must be refused before first build
        prop = json.dumps({
            "writer_id": "w", "role": "owner", "action": "add", "proposal_id": "p900",
            "record": {"id": "F-900", "type": "fact", "status": "active", "scope": "S", "claim": "rogue"},
        })
        pr = subprocess.run(
            [sys.executable, "-B", "-m", "memory_core.cli", "propose",
             "--store", str(self.store), "--proposal-json", prop],
            cwd=self.root, env={**os.environ, "MEMORY_CORE_TRUSTED_ROLE": "owner"}, capture_output=True, text=True,
        )
        self.assertEqual(pr.returncode, 3, pr.stdout + pr.stderr)
        self.assertEqual(json.loads(pr.stdout)["status"], "permission_denied")
        self.assertFalse(self.store.exists(), "propose must not create memory/store.jsonl")

        # query and get on missing derived cache must also require rebuild
        qr = self._query()
        self.assertEqual(qr.returncode, 2, qr.stdout + qr.stderr)
        self.assertEqual(json.loads(qr.stdout)["status"], "stale_derived_cache")

        gr = subprocess.run(
            [sys.executable, "-B", "-m", "memory_core.cli", "get",
             "--store", str(self.store), "--source-root", str(self.root), "--id", "F-001"],
            cwd=self.root, capture_output=True, text=True,
        )
        self.assertEqual(gr.returncode, 2, gr.stdout + gr.stderr)
        self.assertEqual(json.loads(gr.stdout)["status"], "stale_derived_cache")

        with self.assertRaises(StaleDerivedCacheError):
            TransactionalMemoryStore(self.store).load(source_root=self.root)

    def test_p1a_propose_directly_into_missing_canonical_jsonl_is_refused(self):
        from memory_core import CorruptStoreError, Proposal, TransactionalMemoryStore

        facts_path = self.root / "memory" / "facts.jsonl"
        episodes_path = self.root / "memory" / "episodes.jsonl"
        prop_dict = {
            "writer_id": "w", "role": "owner", "action": "add", "proposal_id": "p901",
            "record": {"id": "F-901", "type": "fact", "status": "active", "scope": "S", "claim": "rogue"},
        }
        prop_obj = Proposal(**prop_dict)

        for target in (facts_path, episodes_path):
            saved = target.read_bytes()
            try:
                target.unlink()
                self.assertFalse(target.exists())

                res = subprocess.run(
                    [sys.executable, "-B", "-m", "memory_core.cli", "propose",
                     "--store", str(target), "--proposal-json", json.dumps(prop_dict)],
                    cwd=self.root, env={**os.environ, "MEMORY_CORE_TRUSTED_ROLE": "owner"},
                    capture_output=True, text=True,
                )
                self.assertEqual(res.returncode, 3, f"{target.name}: {res.stdout}{res.stderr}")
                self.assertEqual(json.loads(res.stdout)["status"], "permission_denied")
                self.assertFalse(target.exists(), f"propose must not create {target.name}")
                self.assertFalse(target.with_suffix(".jsonl.lock").exists(), f"propose must not create lock for {target.name}")

                with self.assertRaises(PermissionError):
                    TransactionalMemoryStore(target).apply_proposals([prop_obj], trusted_role="owner")
                with self.assertRaises(PermissionError):
                    TransactionalMemoryStore(target, storage_mode="standalone").apply_proposals(
                        [prop_obj], trusted_role="owner"
                    )
                with self.assertRaises(CorruptStoreError):
                    TransactionalMemoryStore(target).load()
                self.assertFalse(target.exists())
            finally:
                target.write_bytes(saved)

    def test_p1a_derived_cache_missing_required_canonical_sources_fails_closed(self):
        from memory_core import StaleDerivedCacheError, TransactionalMemoryStore, compute_file_sha256

        # Cache recording only memory/facts.jsonl while memory/episodes.jsonl exists must fail closed
        facts_sha = compute_file_sha256(self.root / "memory" / "facts.jsonl")
        TransactionalMemoryStore(self.store).write_derived_cache(
            [{"id": "F-001", "type": "fact", "status": "active", "scope": "S", "claim": "c"}],
            {"memory/facts.jsonl": facts_sha},
            source_root=None,
        )
        with self.assertRaises(StaleDerivedCacheError):
            TransactionalMemoryStore(self.store).verify_derived_cache(source_root=self.root)
        with self.assertRaises(StaleDerivedCacheError):
            TransactionalMemoryStore(self.store).load(source_root=self.root)

        # Standalone-shaped file dropped at memory/store.jsonl must fail closed on verify-cache and load
        StandaloneStore = TransactionalMemoryStore(self.root / "tmp_standalone.jsonl", storage_mode="standalone")
        from memory_core import Proposal
        StandaloneStore.apply_proposals([Proposal(
            writer_id="w", role="owner", action="add", proposal_id="p1",
            record={"id": "F-900", "type": "fact", "status": "active", "scope": "S", "claim": "rogue"},
        )], trusted_role="owner")
        self.store.write_bytes((self.root / "tmp_standalone.jsonl").read_bytes())
        with self.assertRaises(StaleDerivedCacheError):
            TransactionalMemoryStore(self.store).verify_derived_cache(source_root=self.root)
        with self.assertRaises(StaleDerivedCacheError):
            TransactionalMemoryStore(self.store).load(source_root=self.root)

    def test_p1b_deleting_or_replacing_record_in_derived_cache_fails_verification(self):
        from memory_core import CorruptStoreError, TransactionalMemoryStore

        expected_count = len(load_store.read_canonical(self.root))
        orig_lines = self.store.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(orig_lines), expected_count + 1)  # 1 header + canonical records

        # 1. Remove the last complete record line (valid JSONL, canonical files untouched)
        self.store.write_text("\n".join(orig_lines[:-1]) + "\n", encoding="utf-8")
        with self.assertRaises(CorruptStoreError):
            TransactionalMemoryStore(self.store).verify_derived_cache(source_root=self.root)
        with self.assertRaises(CorruptStoreError):
            TransactionalMemoryStore(self.store).load(source_root=self.root)
        vc = subprocess.run(
            [sys.executable, "-B", "-m", "memory_core.cli", "verify-cache",
             "--store", str(self.store), "--source-root", str(self.root)],
            cwd=self.root, capture_output=True, text=True,
        )
        self.assertEqual(vc.returncode, 4, vc.stdout + vc.stderr)
        self.assertEqual(json.loads(vc.stdout)["status"], "corrupt_store")

        # 2. Replace one valid record with another valid record (unchanged record count)
        tampered = json.loads(orig_lines[-1])
        tampered["action"] = "tampered action"
        self.store.write_text("\n".join([*orig_lines[:-1], json.dumps(tampered)]) + "\n", encoding="utf-8")
        with self.assertRaises(CorruptStoreError):
            TransactionalMemoryStore(self.store).verify_derived_cache(source_root=self.root)
        with self.assertRaises(CorruptStoreError):
            TransactionalMemoryStore(self.store).load(source_root=self.root)

    def test_p1c_builder_reads_once_and_prevents_aba_hash_record_mismatch(self):
        from memory_core import StaleDerivedCacheError, TransactionalMemoryStore

        facts_path = (self.root / "memory" / "facts.jsonl").resolve()
        bytes_a = facts_path.read_bytes()
        rec_b = json.dumps({"id": "F-999", "type": "fact", "status": "active", "scope": "B", "claim": "from B"}) + "\n"
        bytes_b = rec_b.encode("utf-8")

        orig_read_bytes = Path.read_bytes
        orig_read_text = Path.read_text
        facts_reads = 0

        def aba_read_bytes(p: Path) -> bytes:
            nonlocal facts_reads
            if p.resolve() == facts_path:
                facts_reads += 1
                if facts_reads == 1:
                    facts_path.write_bytes(bytes_b)
                    return bytes_a
                if facts_reads == 2:
                    facts_path.write_bytes(bytes_a)
                    return bytes_b
                return bytes_a
            return orig_read_bytes(p)

        def aba_read_text(p: Path, *args, **kwargs) -> str:
            nonlocal facts_reads
            if p.resolve() == facts_path:
                facts_reads += 1
                data = orig_read_text(p, *args, **kwargs)
                facts_path.write_bytes(bytes_a)
                return data
            return orig_read_text(p, *args, **kwargs)

        Path.read_bytes = aba_read_bytes
        Path.read_text = aba_read_text
        try:
            load_store.build(self.root)
        finally:
            Path.read_bytes = orig_read_bytes
            Path.read_text = orig_read_text
            facts_path.write_bytes(bytes_a)

        # Single-read invariant: facts.jsonl must be read exactly once during build()
        self.assertEqual(facts_reads, 1, f"expected 1 read of facts.jsonl, observed {facts_reads}")
        # Cache must NEVER pass verification while returning records from B when disk has A
        TransactionalMemoryStore(self.store).verify_derived_cache(source_root=self.root)
        recs, _ = TransactionalMemoryStore(self.store).load(source_root=self.root)
        self.assertNotIn("F-999", {r["id"] for r in recs})
        self.assertTrue({"F-001", "F-002", "F-003"}.issubset({r["id"] for r in recs}))

        # And if a subsequent change mutates facts.jsonl after build, reads & verify fail closed
        facts_path.write_bytes(bytes_b)
        with self.assertRaises(StaleDerivedCacheError):
            TransactionalMemoryStore(self.store).verify_derived_cache(source_root=self.root)
        with self.assertRaises(StaleDerivedCacheError):
            TransactionalMemoryStore(self.store).load(source_root=self.root)


if __name__ == "__main__":
    unittest.main()
