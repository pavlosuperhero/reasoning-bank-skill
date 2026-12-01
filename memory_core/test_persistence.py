"""Transactional persistence, multi-process concurrency, crash-recovery, and dual-read-mode tests."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from memory_core import (
    MemoryIndex,
    WorktreeState,
    Proposal,
    CorruptStoreError,
    StaleDerivedCacheError,
    TransactionalMemoryStore,
    compute_file_sha256,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


class DualReadModeAndPersistenceTest(unittest.TestCase):
    def test_dual_read_modes_current_vs_historical_research(self):
        records = [
            {
                "id": "F-016",
                "type": "fact",
                "status": "superseded",
                "superseded_by": "F-020",
                "scope": "Scoring at 538cff4",
                "claim": "Scored unit was final worktree.",
                "sources": [{"path": "scripts/run.py"}],
            },
            {
                "id": "F-020",
                "type": "fact",
                "status": "active",
                "scope": "Proposal verification",
                "claim": "Runner reapplies traced proposal diffs to clean base snapshot.",
                "sources": [{"path": "scripts/run.py"}],
            },
            {
                "id": "R-001",
                "type": "episode",
                "status": "unresolved",
                "scope": "Proposal capture",
                "trigger": "Working on proposal capture or test mutation isolation.",
                "observation": "Configured test mutated value from 2 to 3.",
                "action": "Capture post-edit pre-check diff.",
                "verification_and_limits": "End-to-end snapshot isolation unverified.",
                "sources": [{"path": "aider/base_coder.py"}],
            },
        ]
        idx = MemoryIndex(records)

        # 1. current_evidence strictly withholds unresolved R-001 and superseded F-016
        cur_ep = idx.query("Working on proposal capture test mutation", paths=["aider/base_coder.py"], mode="current_evidence")
        self.assertEqual(cur_ep.selected, [])
        self.assertEqual(cur_ep.historical, [])
        self.assertEqual(cur_ep.withheld[0].record_id, "R-001")
        self.assertEqual(cur_ep.withheld[0].eligibility_result, "historical_only")
        self.assertEqual(cur_ep.withheld[0].applicability_result, "hypothesis_only")

        # 2. historical_research exposes R-001 in `historical` with explicit hypothesis_only label, keeping `selected` empty
        hist_ep = idx.query("Working on proposal capture test mutation", paths=["aider/base_coder.py"], mode="historical_research")
        self.assertEqual(hist_ep.selected, [])
        self.assertEqual(len(hist_ep.historical), 1)
        rec, verdict = hist_ep.historical[0]
        self.assertEqual(rec["id"], "R-001")
        self.assertEqual(verdict.eligibility_result, "historical_only")
        self.assertEqual(verdict.applicability_result, "hypothesis_only")

        # 3. historical_research on superseded F-016 surfaces BOTH successor F-020 (current) AND F-016 (historical/superseded)
        hist_sup = idx.query("final worktree scored unit", mode="historical_research")
        self.assertEqual([r["id"] for r in hist_sup.selected], ["F-020"])
        self.assertEqual([r["id"] for r, _ in hist_sup.historical], ["F-016"])
        self.assertEqual(hist_sup.historical[0][1].lifecycle_status, "superseded")

    def test_crash_mid_supersession_is_atomic_and_recoverable(self):
        with tempfile.TemporaryDirectory(prefix="rb-crash-") as tmp:
            store_path = Path(tmp) / "memory.json"
            store = TransactionalMemoryStore(store_path)
            store.apply_proposals([
                Proposal(
                    "owner", "owner", "add",
                    record={
                        "id": "F-1", "type": "fact", "status": "active",
                        "scope": "Auth", "claim": "Uses HS256.", "custom": "keep",
                        "sources": [{"path": "auth.py"}],
                    },
                    proposal_id="init-1",
                )
            ])

            def simulate_power_loss(tmp_file: Path):
                # Temp file was fully written & fsynced, now crash BEFORE atomic os.replace()
                self.assertTrue(tmp_file.is_file())
                raise RuntimeError("SIMULATED_CRASH_BEFORE_REPLACE")

            with self.assertRaisesRegex(RuntimeError, "SIMULATED_CRASH_BEFORE_REPLACE"):
                store.apply_proposals(
                    [
                        Proposal(
                            "owner", "owner", "supersede",
                            target_id="F-1",
                            record={
                                "id": "F-2", "type": "fact", "status": "active",
                                "scope": "Auth", "claim": "Uses Ed25519.",
                                "sources": [{"path": "auth.py"}],
                            },
                            proposal_id="sup-1",
                        )
                    ],
                    crash_hook=simulate_power_loss,
                )

            # Canonical store MUST remain 100% intact (never half-superseded!)
            recs, applied = store.load()
            self.assertEqual([r["id"] for r in recs], ["F-1"])
            self.assertEqual(recs[0]["status"], "active")
            self.assertNotIn("superseded_by", recs[0])
            self.assertNotIn("sup-1", applied)

            # Recovery cleans orphan .tmp file
            cleaned = store.recover_orphan_temps()
            self.assertEqual(cleaned, 1)

            # Retry after recovery commits cleanly & idempotently
            for _ in range(2):
                store.apply_proposals([
                    Proposal(
                        "owner", "owner", "supersede",
                        target_id="F-1",
                        record={
                            "id": "F-2", "type": "fact", "status": "active",
                            "scope": "Auth", "claim": "Uses Ed25519.",
                            "sources": [{"path": "auth.py"}],
                        },
                        proposal_id="sup-1",
                    )
                ])
            recs_after, applied_after = store.load()
            self.assertEqual([r["id"] for r in recs_after], ["F-1", "F-2"])
            self.assertEqual(recs_after[0]["status"], "superseded")
            self.assertEqual(recs_after[0]["superseded_by"], "F-2")
            self.assertEqual(recs_after[0]["custom"], "keep")
            self.assertIn("sup-1", applied_after)

            # Rebuilt index matches canonical storage identically
            idx = store.build_index()
            res = idx.query("Auth Ed25519", paths=["auth.py"])
            self.assertEqual([r["id"] for r in res.selected], ["F-2"])

    def test_multi_process_concurrent_writers_and_conflict_preservation(self):
        """Spawn 4 independent OS processes racing to write to the same TransactionalMemoryStore."""
        with tempfile.TemporaryDirectory(prefix="rb-mp-") as tmp:
            store_path = Path(tmp) / "memory.json"
            store = TransactionalMemoryStore(store_path)
            store.apply_proposals([
                Proposal(
                    "seed", "owner", "add",
                    record={
                        "id": "F-BASE", "type": "fact", "status": "active",
                        "scope": "Base", "claim": "Seed record.",
                        "sources": [{"path": "base.py"}],
                    },
                    proposal_id="seed-0",
                )
            ])

            worker_script = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from memory_core import Proposal, TransactionalMemoryStore

store = TransactionalMemoryStore(Path(sys.argv[2]))
wid = int(sys.argv[3])
props = [
    Proposal(
        f"proc-{wid}", "coordinator", "add",
        record={
            "id": f"F-P{wid}-{i}", "type": "fact", "status": "active",
            "scope": f"Worker {wid}", "claim": f"Fact {i} from process {wid}.",
            "sources": [{"path": f"mod_{wid}.py"}],
        },
        proposal_id=f"pid-{wid}-{i}",
    )
    for i in range(5)
]
# Processes 0 and 1 ALSO race to add competing active claims on the SAME conflict_key!
if wid in (0, 1):
    props.append(
        Proposal(
            f"proc-{wid}", "coordinator", "add",
            record={
                "id": f"F-RACE-{wid}", "type": "fact", "status": "active",
                "scope": "Retry policy", "claim": f"Retry mode value_{wid}.",
                "symbols": ["retry_mode"],
                "conflict_key": "shared.retry_mode",
                "conflict_value": f"mode_{wid}",
                "sources": [{"path": f"retry_{wid}.py"}],
            },
            proposal_id=f"race-{wid}",
        )
    )
for p in props:
    store.apply_proposals([p])
"""
            procs = [
                subprocess.Popen(
                    [sys.executable, "-B", "-c", worker_script, str(REPO_ROOT), str(store_path), str(wid)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                for wid in range(4)
            ]
            for p in procs:
                out, err = p.communicate(timeout=30)
                self.assertEqual(p.returncode, 0, msg=f"Worker failed: {err}")

            # Verify zero lost updates: 1 base + 4*5 worker facts + 2 racing conflict facts = 23 records!
            recs, applied = store.load()
            self.assertEqual(len(recs), 23)
            self.assertEqual(len(applied), 23)

            # Verify rebuilt MemoryIndex sees the concurrent conflict_key and abstains store-wide!
            idx = store.build_index()
            res = idx.query("retry_mode", paths=["retry_0.py"], symbols=["retry_mode"])
            self.assertEqual(res.selected, [])
            self.assertTrue(any("store_wide_conflict_key:shared.retry_mode" in w.reason for w in res.withheld))

    def test_derived_cache_rejects_direct_mutations_and_detects_stale_yaml(self):
        """Prevent dual sources of truth AND fail closed when canonical YAML changes."""
        with tempfile.TemporaryDirectory(prefix="rb-cache-") as tmp:
            root = Path(tmp)
            facts_yaml = root / "FACTS.yaml"
            rb_yaml = root / "REASONING_BANK.yaml"
            facts_yaml.write_text("schema_version: 1\nfacts: [F-OLD]\n", encoding="utf-8")
            rb_yaml.write_text("schema_version: 1\nepisodes: []\n", encoding="utf-8")

            cache_path = root / ".cache" / "derived_cache.json"
            store = TransactionalMemoryStore(cache_path)
            store.write_derived_cache(
                records=[
                    {
                        "id": "F-OLD", "type": "fact", "status": "active",
                        "scope": "Auth", "claim": "Uses Ed25519.",
                        "sources": [{"path": "auth.py"}],
                    }
                ],
                source_digests={
                    "FACTS.yaml": compute_file_sha256(facts_yaml),
                    "REASONING_BANK.yaml": compute_file_sha256(rb_yaml),
                },
                source_root=root,
            )
            # Reading and building index succeeds while canonical YAML matches digests
            idx = store.build_index()
            self.assertEqual([r["id"] for r in idx.query("Auth Ed25519", paths=["auth.py"]).selected], ["F-OLD"])

            # Direct write against derived cache MUST fail closed
            with self.assertRaisesRegex(PermissionError, "Refusing to mutate derived cache"):
                store.apply_proposals([
                    Proposal(
                        "owner", "owner", "add",
                        record={"id": "F-2", "type": "fact", "status": "active", "scope": "X", "claim": "Y", "sources": []},
                        proposal_id="bad-write",
                    )
                ])

            # Mutating canonical YAML MUST cause load() and build_index() to fail closed!
            facts_yaml.write_text("schema_version: 1\nfacts: [F-NEW]\n", encoding="utf-8")
            with self.assertRaises(StaleDerivedCacheError):
                store.load()
            with self.assertRaises(StaleDerivedCacheError):
                store.build_index()

            # Rebuilding derived cache with fresh digests restores reading
            store.write_derived_cache(
                records=[
                    {
                        "id": "F-NEW", "type": "fact", "status": "active",
                        "scope": "Auth", "claim": "Uses Ed448.",
                        "sources": [{"path": "auth.py"}],
                    }
                ],
                source_digests={
                    "FACTS.yaml": compute_file_sha256(facts_yaml),
                    "REASONING_BANK.yaml": compute_file_sha256(rb_yaml),
                },
                source_root=root,
            )
            idx_new = store.build_index()
            self.assertEqual([r["id"] for r in idx_new.query("Auth Ed448", paths=["auth.py"]).selected], ["F-NEW"])

    def test_p1_concurrent_recovery_waits_for_active_writer_lock(self):
        """Calling recover_orphan_temps() from another process during an active commit must NOT delete its .tmp."""
        with tempfile.TemporaryDirectory(prefix="rb-rec-lock-") as tmp:
            store_path = Path(tmp) / "memory.json"
            store = TransactionalMemoryStore(store_path)
            store.apply_proposals([
                Proposal(
                    "owner", "owner", "add",
                    record={"id": "F-1", "type": "fact", "status": "active", "scope": "S", "claim": "Initial"},
                    proposal_id="init-1",
                )
            ])

            recovery_proc: list[subprocess.Popen] = []

            def run_recovery_while_in_flight(tmp_file: Path):
                # Spawn a second OS process that invokes recover_orphan_temps() right before os.replace()
                rec_script = (
                    "import sys; from pathlib import Path; "
                    "sys.path.insert(0, sys.argv[1]); "
                    "from memory_core import TransactionalMemoryStore; "
                    "print(TransactionalMemoryStore(Path(sys.argv[2])).recover_orphan_temps())"
                )
                proc = subprocess.Popen(
                    [sys.executable, "-B", "-c", rec_script, str(REPO_ROOT), str(store_path)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                recovery_proc.append(proc)
                # Give recovery process time to hit LOCK_EX while we still hold it
                import time
                time.sleep(0.2)
                self.assertTrue(tmp_file.is_file(), "Concurrent recovery deleted in-flight temp file!")

            # Active writer MUST succeed without FileNotFoundError!
            store.apply_proposals(
                [
                    Proposal(
                        "owner", "owner", "add",
                        record={"id": "F-2", "type": "fact", "status": "active", "scope": "S", "claim": "Committed"},
                        proposal_id="commit-2",
                    )
                ],
                crash_hook=run_recovery_while_in_flight,
            )
            out, err = recovery_proc[0].communicate(timeout=15)
            self.assertEqual(recovery_proc[0].returncode, 0, msg=err)
            self.assertEqual(out.strip(), "0")
            recs, _ = store.load()
            self.assertEqual([r["id"] for r in recs], ["F-1", "F-2"])

    def test_cli_bridge_query_propose_verify_and_fail_closed(self):
        """Verify standard Skill -> Memory Core JSON CLI bridge end-to-end."""
        with tempfile.TemporaryDirectory(prefix="rb-cli-") as tmp:
            root = Path(tmp)
            src_file = root / "src" / "parser.py"
            src_file.parent.mkdir(parents=True)
            src_file.write_text("STRICT = True\n", encoding="utf-8")
            sha = compute_file_sha256(src_file)
            store_path = root / "memory.json"

            # 1. Propose via CLI as trusted owner
            prop_payload = json.dumps({
                "writer_id": "owner-cli",
                "role": "owner",
                "action": "add",
                "proposal_id": "p-1",
                "record": {
                    "id": "F-CLI",
                    "type": "fact",
                    "status": "active",
                    "scope": "Parser",
                    "claim": "Parser runs in strict mode.",
                    "symbols": ["STRICT"],
                    "required_versions": {"python": "3.12"},
                    "sources": [{"path": "src/parser.py", "sha256": sha}],
                },
            })
            p_res = subprocess.run(
                [
                    sys.executable, "-B", "-m", "memory_core.cli",
                    "propose", "--store", str(store_path),
                    "--proposal-json", prop_payload,
                ],
                cwd=REPO_ROOT,
                env={**os.environ, "MEMORY_CORE_TRUSTED_ROLE": "owner"},
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(json.loads(p_res.stdout)["records_count"], 1)

            # 2. Query WITHOUT --version -> fail-closed (withheld as version_not_checked)
            q_miss = subprocess.run(
                [
                    sys.executable, "-B", "-m", "memory_core.cli",
                    "query", "--store", str(store_path), "--repo", str(root),
                    "--task", "Check STRICT mode", "--path", "src/parser.py", "--symbol", "STRICT",
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=True,
            )
            q_miss_data = json.loads(q_miss.stdout)
            self.assertEqual(q_miss_data["selected"], [])
            self.assertEqual(q_miss_data["withheld"][0]["verification_status"], "not_checked")

            # 3. Query WITH --repo (live hash check) AND --version python=3.12 -> verified current!
            q_ok = subprocess.run(
                [
                    sys.executable, "-B", "-m", "memory_core.cli",
                    "query", "--store", str(store_path), "--repo", str(root),
                    "--task", "Check STRICT mode", "--path", "src/parser.py", "--symbol", "STRICT",
                    "--version", "python=3.12",
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=True,
            )
            q_ok_data = json.loads(q_ok.stdout)
            self.assertEqual([r["id"] for r in q_ok_data["selected"]], ["F-CLI"])

    def test_parent_directory_fsync_called_after_replace(self):
        """Verify POSIX durability calls parent-directory fsync after os.replace."""
        import memory_core.store as store_mod

        fsynced_dirs: list[Path] = []
        orig_fsync_dir = store_mod._fsync_directory

        def spy_fsync_dir(directory: Path) -> None:
            fsynced_dirs.append(directory)
            orig_fsync_dir(directory)

        with tempfile.TemporaryDirectory(prefix="rb-fsync-") as tmp:
            store_path = Path(tmp) / "canonical.json"
            store = TransactionalMemoryStore(store_path)
            store_mod._fsync_directory = spy_fsync_dir
            try:
                store.apply_proposals([
                    Proposal(
                        "owner", "owner", "add",
                        record={"id": "F-1", "type": "fact", "status": "active", "scope": "S", "claim": "C", "sources": []},
                        proposal_id="fsync-1",
                    )
                ])
            finally:
                store_mod._fsync_directory = orig_fsync_dir

            self.assertEqual(fsynced_dirs, [store_path.parent])


def _cli(*args, env=None):
    return subprocess.run(
        [sys.executable, "-B", "-m", "memory_core.cli", *args],
        cwd=REPO_ROOT, capture_output=True, text=True,
        env={**os.environ, **(env or {})},
    )


_EPISODE = {
    "id": "R-1", "type": "episode", "status": "verified_offline", "scope": "S",
    "trigger": "Changing scoring.", "observation": "o", "action": "a",
    "verification_and_limits": "v", "sources": [{"path": "a.py"}],
}


class Round3RegressionTest(unittest.TestCase):
    def test_actual_injected_payload_respects_budget(self):
        fact = {"id": "F-1", "type": "fact", "status": "active", "scope": "S",
                "claim": "short claim", "symbols": ["SYM"], "blob": "x" * 9000}
        with tempfile.TemporaryDirectory() as td:
            store = Path(td) / "m.json"
            store.write_text(json.dumps({"schema_version": 1, "applied_proposal_ids": [], "records": [fact]}))
            res = _cli("query", "--store", str(store), "--task", "SYM", "--symbol", "SYM", "--max-chars", "400")
            data = json.loads(res.stdout)
            self.assertNotIn("blob", res.stdout)
            self.assertLessEqual(len(json.dumps(data["selected"], ensure_ascii=False)), 400 + 2 * len(data["selected"]) + 2)

    def test_episode_trigger_unconfirmed_by_default(self):
        res = MemoryIndex([_EPISODE]).query("Changing scoring", paths=["a.py"], state=WorktreeState())
        self.assertEqual(res.selected, [])
        ok = MemoryIndex([_EPISODE]).query(
            "Changing scoring", paths=["a.py"], state=WorktreeState(confirmed_trigger_ids={"R-1"})
        )
        self.assertEqual([r["id"] for r in ok.selected], ["R-1"])

    def test_cli_cannot_self_assert_owner(self):
        with tempfile.TemporaryDirectory() as td:
            store = Path(td) / "m.json"
            prop = json.dumps({"writer_id": "w", "role": "owner", "action": "add", "proposal_id": "p",
                               "record": {"id": "F-9", "type": "fact", "status": "active", "scope": "S", "claim": "c"}})
            res = _cli("propose", "--store", str(store), "--trusted-role", "owner", "--proposal-json", prop)
            self.assertNotEqual(res.returncode, 0)  # argument no longer exists
            res = _cli("propose", "--store", str(store), "--proposal-json", prop)
            self.assertFalse(store.exists() and json.loads(store.read_text())["records"])

    def test_source_paths_confined_to_repo(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            root = base / "repo"
            root.mkdir()
            (base / "outside.txt").write_text("secret")
            (root / "link").symlink_to(base / "outside.txt")
            recs = [{"id": f"F-{i}", "type": "fact", "status": "active", "scope": "S", "claim": "c",
                     "sources": [{"path": p}]}
                    for i, p in enumerate(["../outside.txt", str(base / "outside.txt"), "link"])]
            state = WorktreeState.from_worktree(root, recs)
            self.assertEqual(state.file_hashes, {})
            self.assertEqual(len(state.missing_paths), 3)

    def test_existing_empty_or_truncated_store_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            store_path = Path(td) / "m.json"
            for content in ("", "   \n", '{"records": [', "[]"):
                store_path.write_text(content)
                store = TransactionalMemoryStore(store_path)
                with self.assertRaises(CorruptStoreError):
                    store.load()
                with self.assertRaises(CorruptStoreError):
                    store.apply_proposals([])
                self.assertEqual(store_path.read_text(), content)
            store_path.unlink()
            self.assertEqual(TransactionalMemoryStore(store_path).load(), ([], set()))

    def test_get_returns_full_record_for_escalation(self):
        fact = {"id": "F-1", "type": "fact", "status": "active", "scope": "S", "claim": "c", "blob": "full"}
        with tempfile.TemporaryDirectory() as td:
            store = Path(td) / "m.json"
            store.write_text(json.dumps({"schema_version": 1, "applied_proposal_ids": [], "records": [fact]}))
            hit = _cli("get", "--store", str(store), "--id", "F-1")
            self.assertEqual(json.loads(hit.stdout)["record"]["blob"], "full")
            miss = _cli("get", "--store", str(store), "--id", "nope")
            self.assertEqual(miss.returncode, 5)

    def test_scale_only_without_aider_checkout(self):
        res = subprocess.run(
            [sys.executable, "-B", "trials/scale_benchmark.py", "--scale-only", "--tiers", "200"],
            cwd=REPO_ROOT, capture_output=True, text=True,
            env={**os.environ, "AIDER_REPO": "/nonexistent"},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("200", json.loads(res.stdout)["p2_p3_p4_scale_tiers"])
        help_res = subprocess.run([sys.executable, "-B", "trials/scale_benchmark.py", "--help"],
                                  cwd=REPO_ROOT, capture_output=True, text=True)
        self.assertEqual(help_res.returncode, 0)
        self.assertIn("--scale-only", help_res.stdout)


if __name__ == "__main__":
    unittest.main()
