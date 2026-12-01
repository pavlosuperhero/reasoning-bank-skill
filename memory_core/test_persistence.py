"""Transactional persistence, multi-process concurrency, crash-recovery, and dual-read-mode tests."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from memory_core import MemoryIndex, Proposal, TransactionalMemoryStore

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

    def test_derived_cache_rejects_direct_mutations(self):
        """Prevent dual sources of truth: derived YAML caches cannot be mutated directly."""
        with tempfile.TemporaryDirectory(prefix="rb-cache-") as tmp:
            cache_path = Path(tmp) / "derived_cache.json"
            store = TransactionalMemoryStore(cache_path)
            store.write_derived_cache(
                records=[
                    {
                        "id": "F-1", "type": "fact", "status": "active",
                        "scope": "Auth", "claim": "Uses Ed25519.",
                        "sources": [{"path": "auth.py"}],
                    }
                ],
                source_digests={"FACTS.yaml": "sha256_facts", "REASONING_BANK.yaml": "sha256_rb"},
            )
            # Reading and building index works normally
            idx = store.build_index()
            self.assertEqual([r["id"] for r in idx.query("Auth Ed25519", paths=["auth.py"]).selected], ["F-1"])

            # Direct write against derived cache MUST fail closed
            with self.assertRaisesRegex(PermissionError, "Refusing to mutate derived cache"):
                store.apply_proposals([
                    Proposal(
                        "owner", "owner", "add",
                        record={"id": "F-2", "type": "fact", "status": "active", "scope": "X", "claim": "Y", "sources": []},
                        proposal_id="bad-write",
                    )
                ])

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


if __name__ == "__main__":
    unittest.main()
