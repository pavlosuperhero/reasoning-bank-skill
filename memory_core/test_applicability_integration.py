"""Query-level checks using the development corpus and store-wide governance."""
import json
from pathlib import Path
import unittest

from memory_core import MemoryIndex, WorktreeState

FIX = Path(__file__).resolve().parents[1] / "evaluation/fixtures/applies_when"


class ApplicabilityIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.episode = json.loads((FIX / "records.jsonl").read_text().splitlines()[0])
        self.episode.update(status="historical_observation", symbols=["anchor"])
        self.case = json.loads((FIX / "cases.jsonl").read_text().splitlines()[0])
        self.rid = self.episode["id"]
        self.fact = dict(id="F", type="fact", status="active", claim="Current fact")

    def query(self, *others, claims=None, **options):
        return MemoryIndex([self.episode, *others]).query(
            self.case["task"], symbols=["anchor"], response_schema=2,
            applicability_claims={self.rid: self.case["claims"] if claims is None else claims},
            state=WorktreeState(file_hashes={"x": "changed"}, confirmed_trigger_ids={self.rid}), **options,
        )

    def test_witness_and_rejections(self):
        result = self.query()
        self.assertEqual(result.confirmation_basis_by_id, {self.rid: "deterministic_witness"})
        self.assertEqual(result.applicable_advice[0][1].eligibility_result, "historical_only")
        claim = self.case["claims"][0]
        for claims, reason in [
            ([], "no_witness"),
            ([dict(claim, witness=dict(claim["witness"], start=2))], "witness_not_in_task"),
            ([claim, dict(claim, polarity="negated")], "contradicting_claims"),
            ([{"confirmation_basis": "deterministic_witness"}], None),
        ]:
            with self.subTest(reason=reason):
                result = self.query(claims=claims)
                self.assertFalse(result.applicable_advice)
                self.assertFalse(result.confirmation_basis_by_id)
                if reason:
                    self.assertEqual(result.applicability_traces[self.rid].primary_reason, reason)
        for rule in [None, {}, {"schema_version": 2}]:
            self.episode["applies_when"] = rule
            self.assertFalse(self.query().applicable_advice)

    def test_governance_with_valid_claim(self):
        for fields, partner, reason in [
            ({"sources": [{"path": "x", "sha256": "abc"}]}, {}, "digest"),
            ({"required_versions": {"python": "9"}}, {}, "version"),
            ({"status": "unresolved"}, {}, "unresolved"),
            ({"depends_on": ["absent"]}, {}, "missing_dependency"),
            ({"conflict_key": "k", "conflict_value": "a"},
             {"conflict_key": "k", "conflict_value": "b"}, "conflict"),
            ({"cannot_link": ["F"]}, {}, "cannot_link"),
        ]:
            with self.subTest(fields=fields):
                original = self.episode
                self.episode = dict(original, **fields)
                result = self.query(dict(self.fact, **partner))
                self.assertFalse(result.applicable_advice)
                self.assertIn(reason, result.withheld[0].reason)
                self.episode = original

    def test_dependency_and_atomic_budgets(self):
        dependent = dict(self.fact, depends_on=[self.rid], symbols=["anchor"])
        self.assertFalse(self.query(dependent).selected)
        self.episode["must_link"] = ["F"]
        result = self.query(self.fact)
        self.assertEqual(result.used_records, 2)
        for limits in [dict(max_records=1), dict(max_chars=result.used_chars - 1)]:
            clipped = self.query(self.fact, **limits)
            self.assertFalse(clipped.selected or clipped.applicable_advice)
        self.assertEqual(self.query(self.fact, max_chars=result.used_chars).used_records, 2)
