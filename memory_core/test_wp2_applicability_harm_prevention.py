"""WP2 applicability and harm-prevention end-to-end tests.

Verifies all 11 WP2 categories through MemoryIndex + CLI (schemas 2 & 3) while
preserving separation of historical validity, retrieval relevance, source freshness,
target applicability, eligibility, and final admission.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from memory_core.engine import MemoryIndex, WorktreeState


RULE_PROPOSAL = {
    "schema_version": 1,
    "lexicon": {
        "actions": {
            "modify": {"en": ["change", "changing", "modify", "modifying", "update", "updating"], "uk": []},
        },
        "targets": {
            "proposal_scoring": {"en": ["proposal scoring"], "uk": []},
        },
    },
    "any": [{"action": "modify", "target": "proposal_scoring"}],
    "require": {"temporal_scope": "current_task"},
    "excludes": [
        {"intent": "explain_only"},
        {"intent": "hypothetical_only"},
        {"intent": "historical_inquiry"},
        {"polarity": "negated"},
        {"polarity": "prohibited"},
    ],
}


def _claim(task: str, phrase: str, *, action="modify", target="proposal_scoring",
           polarity="affirmed", intent="change_request", temporal_scope="current_task") -> dict:
    start = task.index(phrase)
    return {
        "action": action,
        "target": target,
        "polarity": polarity,
        "intent": intent,
        "temporal_scope": temporal_scope,
        "witness": {"text": phrase, "start": start, "end": start + len(phrase)},
    }


def _ep(rid="R-100", *, sources=None, required_versions=None, conflict_key=None,
        conflict_value=None, applies_when=RULE_PROPOSAL, **extra) -> dict:
    rec = {
        "id": rid,
        "type": "episode",
        "status": "historical_observation",
        "scope": "Proposal scoring in runner",
        "trigger": "Changing proposal scoring in runner.",
        "observation": "Final diff inflated score.",
        "action": "Score each proposal ordinal separately.",
        "verification_and_limits": "Verified on historical run; does not prove current bug.",
        "sources": sources if sources is not None else [{"path": "src/scoring.py", "sha256": "deadbeef" * 8}],
    }
    if applies_when is not None:
        rec["applies_when"] = applies_when
    if required_versions:
        rec["required_versions"] = required_versions
    if conflict_key:
        rec["conflict_key"] = conflict_key
        rec["conflict_value"] = conflict_value
    rec.update(extra)
    return rec


class WP2ApplicabilityHarmPreventionTest(unittest.TestCase):
    def _fresh_state(self, sha="deadbeef" * 8, **kw) -> WorktreeState:
        return WorktreeState(file_hashes={"src/scoring.py": sha}, **kw)

    def test_1_applicable_and_inapplicable_task_intent(self):
        idx = MemoryIndex([_ep()])
        state = self._fresh_state()
        pos = "Change proposal scoring in runner"
        res_ok = idx.query(pos, paths=["src/scoring.py"], state=state, response_schema=2,
                           applicability_claims={"R-100": [_claim(pos, "Change proposal scoring")]})
        self.assertEqual([r["id"] for r, _ in res_ok.applicable_advice], ["R-100"])
        self.assertEqual(res_ok.applicable_advice[0][1].eligibility_result, "historical_only")
        self.assertEqual(res_ok.confirmation_basis_by_id["R-100"], "deterministic_witness")

        explain = "Explain how proposal scoring works"
        res_ex = idx.query(explain, paths=["src/scoring.py"], state=state, response_schema=2,
                           applicability_claims={"R-100": [_claim(explain, "proposal scoring", intent="explain_only")]})
        self.assertEqual(res_ex.applicable_advice, [])
        self.assertEqual(res_ex.applicability_traces["R-100"].applicability_verdict, "excluded")

    def test_2_negation_and_exclusions(self):
        idx = MemoryIndex([_ep()])
        state = self._fresh_state()
        for task, phrase in (
            ("Do not change proposal scoring in runner", "change proposal scoring"),
            ("Never modify proposal scoring during tests", "modify proposal scoring"),
        ):
            with self.subTest(task=task):
                res = idx.query(task, paths=["src/scoring.py"], state=state, response_schema=2,
                                applicability_claims={"R-100": [_claim(task, phrase)]})
                self.assertEqual(res.applicable_advice, [])
                self.assertEqual(res.applicability_traces["R-100"].applicability_verdict, "excluded")

    def test_3_quoted_or_hypothetical_instructions(self):
        idx = MemoryIndex([_ep()])
        state = self._fresh_state()
        quoted = 'The doc says "Change proposal scoring" as an example'
        res_q = idx.query(quoted, paths=["src/scoring.py"], state=state, response_schema=2,
                          applicability_claims={"R-100": [_claim(quoted, "Change proposal scoring")]})
        self.assertEqual(res_q.applicable_advice, [])
        self.assertEqual(res_q.applicability_traces["R-100"].primary_reason, "unsupported_construction")

        hypo = "What if we change proposal scoring later?"
        res_h = idx.query(hypo, paths=["src/scoring.py"], state=state, response_schema=2,
                          applicability_claims={"R-100": [_claim(hypo, "change proposal scoring", intent="hypothetical_only")]})
        self.assertEqual(res_h.applicable_advice, [])
        self.assertIn(res_h.applicability_traces["R-100"].applicability_verdict, {"excluded", "unconfirmed"})
        self.assertTrue(res_h.applicability_traces["R-100"].primary_reason)

    def test_4_historical_versus_current_requests(self):
        idx = MemoryIndex([_ep()])
        state = self._fresh_state()
        hist = "Why did we change proposal scoring in v1?"
        res = idx.query(hist, paths=["src/scoring.py"], state=state, response_schema=2,
                        applicability_claims={"R-100": [_claim(hist, "change proposal scoring",
                                                               intent="historical_inquiry",
                                                               temporal_scope="historical")]})
        self.assertEqual(res.applicable_advice, [])
        self.assertIn(res.applicability_traces["R-100"].applicability_verdict, {"excluded", "unconfirmed"})
        self.assertTrue(res.applicability_traces["R-100"].primary_reason)

    def test_5_unrelated_same_name_symbols_and_caller_assertion_cannot_bypass(self):
        ep = _ep(symbols=["Scorer"], sources=[{"path": "billing/scorer.py", "sha256": "deadbeef" * 8}])
        other = {
            "id": "F-OTHER", "type": "fact", "status": "active",
            "scope": "UI Scorer widget", "claim": "Scorer widget formats stars.",
            "symbols": ["Scorer"], "sources": [{"path": "ui/scorer.py"}],
        }
        idx = MemoryIndex([ep, other])
        state = WorktreeState(file_hashes={"billing/scorer.py": "deadbeef" * 8}, confirmed_trigger_ids={"R-100"})
        # Task targets ui/scorer.py with same symbol Scorer -> R-100 must NOT be admitted even with confirmed_trigger_ids
        res = idx.query("Update Scorer widget rendering", paths=["ui/scorer.py"], symbols=["Scorer"],
                        state=state, response_schema=2)
        self.assertEqual(res.applicable_advice, [])
        self.assertEqual([r["id"] for r in res.selected], ["F-OTHER"])

    def test_6_ambiguous_target_identity_abstains(self):
        idx = MemoryIndex([_ep()])
        state = self._fresh_state()
        # Repeated target mention across clauses triggers fail-closed abstention in deterministic_v2
        ambig = "Change proposal scoring for batch A; do not touch proposal scoring for batch B"
        res = idx.query(ambig, paths=["src/scoring.py"], state=state, response_schema=2,
                        applicability_claims={"R-100": [_claim(ambig, "Change proposal scoring")]})
        self.assertEqual(res.applicable_advice, [])

    def test_7_missing_evidence_blocks_even_with_valid_witness(self):
        idx = MemoryIndex([_ep()])
        state = WorktreeState(missing_paths={"src/scoring.py"})
        pos = "Change proposal scoring in runner"
        res = idx.query(pos, paths=["src/scoring.py"], state=state, response_schema=2,
                        applicability_claims={"R-100": [_claim(pos, "Change proposal scoring")]})
        self.assertEqual(res.applicable_advice, [])
        self.assertEqual(res.withheld[0].eligibility_result, "blocked")
        self.assertTrue(res.withheld[0].reason.startswith("missing_source:"))

    def test_8_changed_api_version_withholds_even_with_valid_witness(self):
        idx = MemoryIndex([_ep(required_versions={"runner_api": "2.0"})])
        pos = "Change proposal scoring in runner"
        for versions, expected_prefix in (
            ({}, "version_not_checked:"),
            ({"runner_api": "3.0"}, "version_mismatch:"),
        ):
            with self.subTest(versions=versions):
                state = self._fresh_state(versions=versions)
                res = idx.query(pos, paths=["src/scoring.py"], state=state, response_schema=2,
                                applicability_claims={"R-100": [_claim(pos, "Change proposal scoring")]})
                self.assertEqual(res.applicable_advice, [])
                self.assertEqual(res.withheld[0].eligibility_result, "needs_verification")
                self.assertTrue(res.withheld[0].reason.startswith(expected_prefix))

    def test_9_stale_source_binding_withholds_even_with_valid_witness(self):
        idx = MemoryIndex([_ep()])
        state = WorktreeState(file_hashes={"src/scoring.py": "cafebabe" * 8})
        pos = "Change proposal scoring in runner"
        res = idx.query(pos, paths=["src/scoring.py"], state=state, response_schema=2,
                        applicability_claims={"R-100": [_claim(pos, "Change proposal scoring")]})
        self.assertEqual(res.applicable_advice, [])
        self.assertEqual(res.withheld[0].eligibility_result, "needs_verification")
        self.assertEqual(res.withheld[0].reason, "digest_mismatch:src/scoring.py")

    def test_10_conflicting_records_block_admission(self):
        ep1 = _ep("R-100", conflict_key="scoring_mode", conflict_value="per_ordinal")
        ep2 = _ep("R-101", conflict_key="scoring_mode", conflict_value="final_diff")
        idx = MemoryIndex([ep1, ep2])
        state = self._fresh_state()
        pos = "Change proposal scoring in runner"
        claims = {
            "R-100": [_claim(pos, "Change proposal scoring")],
            "R-101": [_claim(pos, "Change proposal scoring")],
        }
        res = idx.query(pos, paths=["src/scoring.py"], state=state, response_schema=2,
                        applicability_claims=claims)
        self.assertEqual(res.applicable_advice, [])
        self.assertTrue(all(v.reason.startswith("store_wide_conflict_key:scoring_mode") for v in res.withheld))

    def test_11_unsupported_semantic_constructions_abstain_and_stage6_stays_deferred(self):
        idx = MemoryIndex([_ep()])
        state = self._fresh_state(confirmed_trigger_ids={"R-100"})
        stop_task = "Stop changing proposal scoring in runner"
        res = idx.query(stop_task, paths=["src/scoring.py"], state=state, response_schema=2,
                        applicability_claims={"R-100": [_claim(stop_task, "changing proposal scoring")]})
        self.assertEqual(res.applicable_advice, [])
        self.assertEqual(res.applicability_traces["R-100"].primary_reason, "unsupported_construction")

    def test_legacy_trigger_never_escalates_to_deterministic_witness_via_cli(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "src").mkdir()
            p = root / "src/scoring.py"
            p.write_text("score = 1\n", encoding="utf-8")
            sha = hashlib.sha256(p.read_bytes()).hexdigest()
            legacy = _ep("R-LEG", sources=[{"path": "src/scoring.py", "sha256": sha}], applies_when=None)
            store = root / "store.json"
            store.write_text(json.dumps({"schema_version": 1, "records": [legacy]}), encoding="utf-8")
            out = json.loads(subprocess.check_output([
                sys.executable, "-B", "-m", "memory_core.cli", "query",
                "--store", str(store), "--repo", str(root),
                "--response-schema", "3",
                "--task", "Change proposal scoring in runner",
                "--path", "src/scoring.py",
                "--confirm-trigger", "R-LEG",
            ], text=True))
            self.assertEqual(len(out["applicable_advice"]), 1)
            self.assertEqual(out["applicable_advice"][0]["confirmation_basis"], "caller_asserted")
            self.assertEqual(out["applicable_advice"][0]["eligibility_result"], "historical_only")


if __name__ == "__main__":
    unittest.main()
