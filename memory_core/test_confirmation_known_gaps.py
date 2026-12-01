"""Documented, owner-reported failures of the lexical adapter (round 5).

These are `expectedFailure`: they record behaviour the experimental adapter is known NOT to meet.
When the structured `applies_when` contract replaces lexical confirmation they must flip to real
tests. They are not a claim that the adapter is safe.
"""
import json
from pathlib import Path
import unittest

from memory_core.confirmation import confirm_triggers_safe

ARTIFACT = Path(__file__).resolve().parent.parent / "trials" / "audit" / "review_negatives_a1_round5.jsonl"


def _rows():
    return [json.loads(l) for l in ARTIFACT.read_text(encoding="utf-8").splitlines() if l.strip()]


def _confirmed(row) -> bool:
    rec = {"id": row["episode_id"], "type": "episode", "trigger": row["episode_trigger"],
           "sources": [{"path": p} for p in row["paths"]]}
    return row["episode_id"] in confirm_triggers_safe([rec], row["task"], paths=row["paths"]).confirmed


class RoundFiveKnownGapsTest(unittest.TestCase):
    def test_positive_controls_confirm(self):
        for row in (r for r in _rows() if r["trigger_applicable"]):
            self.assertTrue(_confirmed(row), row["id"])

    @unittest.expectedFailure
    def test_negation_outside_window_and_after_action_must_abstain(self):
        for row in (r for r in _rows() if r["group"] in ("negation_outside_window", "negation_after_action")):
            self.assertFalse(_confirmed(row), row["id"])

    @unittest.expectedFailure
    def test_trigger_action_object_mixing_must_abstain(self):
        for row in (r for r in _rows() if r["group"] == "trigger_action_object_mixing"):
            self.assertFalse(_confirmed(row), row["id"])


if __name__ == "__main__":
    unittest.main()
