import json
from pathlib import Path
import unittest

AUDIT = Path(__file__).parent / "audit"
CASES = Path(__file__).parent / "aider_p1_p2_cases.jsonl"


def _jl(name):
    return [json.loads(l) for l in (AUDIT / name).read_text(encoding="utf-8").splitlines() if l.strip()]


class AuditArtifactsTest(unittest.TestCase):
    def test_witnesses_are_verbatim_in_task_text(self):
        tasks = {json.loads(l)["id"]: json.loads(l)["task"] for l in CASES.read_text(encoding="utf-8").splitlines() if l.strip()}
        for w in _jl("trigger_witnesses_a1.jsonl"):
            self.assertIn(w["witness"], tasks[w["task_id"]], w["task_id"])

    def test_adjudication_covers_every_disputed_case_without_majority_vote(self):
        adj = json.loads((AUDIT / "owner_adjudication_a1.json").read_text(encoding="utf-8"))
        self.assertEqual({d["task_id"] for d in adj["decisions"]}, {"A-40", "A-48", "A-21", "A-08"})
        self.assertIn("no majority vote", adj["adjudicated_by"])

    def test_r007_amendment_preserves_original_trigger_and_limits_scope(self):
        a = json.loads((AUDIT / "r007_scope_amendment.json").read_text(encoding="utf-8"))
        self.assertEqual(a["original_trigger"], "Measuring the effect or cost of project Facts.")
        self.assertTrue(a["original_text_preserved"])
        self.assertIn("Do not generalize", a["limit"])
        self.assertEqual(len(a["original_source"]["sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
