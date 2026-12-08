"""WP4 experience quality and evidence preservation tests."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from memory_core.engine import MemoryIndex, WorktreeState
from memory_core.store import TransactionalMemoryStore
from memory_core.writer import Proposal, audit_episode_evidence_preservation, reconcile_proposals


class WP4EvidencePreservationTest(unittest.TestCase):
    def _rich_episode(self, rid="R-015", **extra) -> dict:
        rec = {
            "id": rid,
            "type": "episode",
            "status": "historical_observation",
            "scope": "Same-name symbol resolution across modules",
            "trigger": "Resolving a symbol shared across two modules.",
            "observation": "Unscoped lookup matched the wrong module.",
            "failed_alternatives": [
                "Lexical-only fallback without path anchor matched audit/ledger.py instead of billing/ledger.py."
            ],
            "counterexamples": [
                "Same-name symbol Ledger in audit/ledger.py was wrongly treated as billing/ledger.py."
            ],
            "tradeoffs": ["Exact path anchor reduces recall on unanchored paraphrases but eliminates wrong-target FPs."],
            "applicability_boundaries": ["Applies only when multiple modules define the same symbol name."],
            "cause": {"confidence": "high", "explanation": "Symbol name alone is not unique across modules."},
            "action": "Check path scope before attaching a same-name symbol record.",
            "verification_and_limits": "Observed on fixture corpus; does not cover dynamic imports.",
            "sources": [{"label": "fixture", "path": "src/ledger.py"}],
            "evidence_refs": [{"label": "full_report", "path": "docs/reports/r015_full.md"}],
            "custom_unknown_field": {"preserved": True},
        }
        rec.update(extra)
        return rec

    def test_compact_projection_preserves_counterexamples_without_injecting_evidence_refs(self):
        ep = self._rich_episode()
        idx = MemoryIndex([ep])
        state = WorktreeState(confirmed_trigger_ids={"R-015"})
        res = idx.query(
            "Resolve symbol Ledger across modules",
            paths=["src/ledger.py"],
            state=state,
            response_schema=2,
        )
        self.assertEqual(len(res.applicable_advice), 1)
        rec, verdict = res.applicable_advice[0]
        proj = MemoryIndex.project_record_v2(rec, verdict, confirmation_basis="caller_asserted")
        self.assertEqual(proj["counterexamples"], ep["counterexamples"])
        self.assertEqual(proj["failed_alternatives"], ep["failed_alternatives"])
        # Detailed evidence refs stay behind `get` (not auto-injected)
        self.assertNotIn("evidence_refs", proj)
        self.assertLessEqual(res.used_chars, 1800)

    def test_legacy_episode_without_negative_fields_has_identical_projection_keys(self):
        legacy = {
            "id": "R-001", "type": "episode", "status": "historical_observation",
            "scope": "Legacy", "trigger": "Legacy trigger.", "observation": "Obs.",
            "action": "Act.", "verification_and_limits": "Lim.",
            "sources": [{"path": "src/a.py"}],
        }
        idx = MemoryIndex([legacy])
        res = idx.query("Legacy trigger", paths=["src/a.py"],
                        state=WorktreeState(confirmed_trigger_ids={"R-001"}), response_schema=2)
        rec, verdict = res.applicable_advice[0]
        proj = MemoryIndex.project_record_v2(rec, verdict, confirmation_basis="caller_asserted")
        self.assertNotIn("counterexamples", proj)
        self.assertNotIn("failed_alternatives", proj)

    def test_supersession_audit_flags_dropped_negative_experience_and_preserves_unknown_fields(self):
        pred = self._rich_episode("R-015")
        stripped = {
            "id": "R-015B", "type": "episode", "status": "historical_observation",
            "scope": pred["scope"], "trigger": pred["trigger"],
            "observation": "Compact summary only.", "action": pred["action"],
            "verification_and_limits": pred["verification_and_limits"],
            "sources": pred["sources"],
        }
        merged, audit_log = reconcile_proposals(
            [pred],
            [Proposal(writer_id="coord", role="coordinator", action="supersede",
                      target_id="R-015", record=stripped, proposal_id="p-sup-1")],
            trusted_role="coordinator",
        )
        by_id = {r["id"]: r for r in merged}
        # Predecessor keeps unknown fields and negative findings intact
        self.assertEqual(by_id["R-015"]["status"], "superseded")
        self.assertEqual(by_id["R-015"]["custom_unknown_field"], {"preserved": True})
        self.assertEqual(by_id["R-015"]["counterexamples"], pred["counterexamples"])
        # Audit log flags dropped negative-experience fields
        warnings = [line for line in audit_log if line.startswith("AUDIT_WARNING:")]
        self.assertTrue(any("dropped_negative_experience_from_R-015:counterexamples" in w for w in warnings))
        self.assertTrue(any("dropped_negative_experience_from_R-015:failed_alternatives" in w for w in warnings))

    def test_store_round_trip_and_cli_audit_command(self):
        with tempfile.TemporaryDirectory() as td:
            store_path = Path(td) / "store.jsonl"
            store = TransactionalMemoryStore(store_path, storage_mode="standalone")
            good = self._rich_episode("R-015")
            incomplete = {
                "id": "R-016", "type": "episode", "status": "historical_observation",
                "scope": "Incomplete", "trigger": "Incomplete trigger",
                "observation": "Obs", "action": "Act", "verification_and_limits": "",
                "sources": [],
            }
            store.apply_proposals(
                [
                    Proposal(writer_id="coord", role="coordinator", action="add", record=good, proposal_id="p1"),
                    Proposal(writer_id="coord", role="coordinator", action="add", record=incomplete, proposal_id="p2"),
                ],
                trusted_role="coordinator",
            )
            loaded, _ = store.load()
            by_id = {r["id"]: r for r in loaded}
            self.assertEqual(by_id["R-015"]["custom_unknown_field"], {"preserved": True})
            self.assertEqual(by_id["R-015"]["evidence_refs"], good["evidence_refs"])
            self.assertEqual(audit_episode_evidence_preservation(by_id["R-015"]), [])

            out = json.loads(subprocess.check_output(
                [sys.executable, "-B", "-m", "memory_core.cli", "audit", "--store", str(store_path)],
                text=True,
            ))
            self.assertEqual(out["status"], "ok")
            self.assertEqual(out["episodes_checked"], 2)
            self.assertIn("R-016: missing_or_empty:verification_and_limits", out["findings"])
            self.assertIn("R-016: missing_sources", out["findings"])


if __name__ == "__main__":
    unittest.main()
