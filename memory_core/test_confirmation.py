"""Safety tests for the trigger-confirmation adapter (EN/UK negation scope, intent, integration)."""
import unittest

from memory_core import MemoryIndex, WorktreeState
from memory_core.confirmation import confirm_triggers_safe

R002 = {"id": "R-002", "type": "episode", "status": "verified_offline", "scope": "Proposal scoring",
        "trigger": "Changing proposal scoring, report denominators, or historical rescoring.",
        "observation": "Final diff inflated Accepted@1.", "action": "Record proposal ordinals separately.",
        "verification_and_limits": "Verified offline.", "sources": [{"path": "scripts/run.py"}]}
R008 = {"id": "R-008", "type": "episode", "status": "verified_offline", "scope": "Pinning",
        "trigger": "Pinning trial inputs, resuming a run, or comparing saved rows.",
        "observation": "o", "action": "a", "verification_and_limits": "v", "sources": [{"path": "docs/x.md"}]}
RECS = [R002, R008]


def verdict(task, paths=()):
    r = confirm_triggers_safe(RECS, task, paths=paths)
    return r.confirmed, r.historical_intent


class NegationScopeTest(unittest.TestCase):
    def test_negated_change_is_not_confirmed(self):
        for task in ("Do not change scoring; explain it",
                     "Do not change proposal scoring; just explain what Accepted@1 requires.",
                     "Не змінюй scoring, поясни його",
                     "Не змінюй підрахунок proposal scoring, лише поясни Accepted@1"):
            self.assertEqual(verdict(task, ["scripts/run.py"])[0], set(), task)

    def test_negation_applies_only_to_its_own_action(self):
        self.assertEqual(verdict("Do not change logging; change proposal scoring")[0], {"R-002"})
        self.assertEqual(verdict("Change proposal scoring without changing report format")[0], {"R-002"})
        self.assertEqual(verdict("Змінити підрахунок proposal scoring, але не змінювати формат логів")[0], {"R-002"})


class IntentTest(unittest.TestCase):
    def test_behaviour_question_is_not_a_change(self):
        for task in ("What happens to Accepted@1/2/3 on a final-diff-only run?",
                     "Що відбувається з Accepted@1/2/3 під час запуску лише з фінальним diff?"):
            self.assertEqual(verdict(task, ["scripts/run.py"])[0], set(), task)

    def test_historical_intent_routes_to_history(self):
        confirmed, hist = verdict("Explain why scoring changed historically")
        self.assertEqual(confirmed, set())
        self.assertTrue(hist)
        self.assertTrue(verdict("Задокументуй історично, чому змінювали proposal scoring")[1])

    def test_positive_intent_confirms(self):
        self.assertEqual(verdict("Changing proposal scoring and report denominators for final-diff-only runs.")[0], {"R-002"})
        self.assertEqual(verdict("Змінити підрахунок proposal scoring та знаменники звіту")[0], {"R-002"})

    def test_same_path_unrelated_task_is_not_confirmed(self):
        self.assertEqual(verdict("Fix a typo in a comment", ["scripts/run.py"])[0], set())

    def test_single_weak_overlap_without_path_is_not_enough(self):
        self.assertEqual(verdict("Changing the proposal")[0], set())

    def test_trace_exposes_every_gate(self):
        r = confirm_triggers_safe(RECS, "Do not change scoring; explain it", paths=[])
        gates = r.trace["R-002"]
        for k in ("path_anchor_matched", "trigger_token_coverage", "intent_classification",
                  "negation_scope", "scope_matched", "confirmation_result"):
            self.assertIn(k, gates)
        self.assertEqual(gates["confirmation_result"], "abstain")
        self.assertEqual(gates["negation_scope"], "action_negated")


class IntegrationBoundaryTest(unittest.TestCase):
    def _query(self, task, confirmed):
        return MemoryIndex(RECS).query(task, paths=["scripts/run.py"], state=WorktreeState(confirmed_trigger_ids=confirmed))

    def test_adapter_to_query_injects_only_confirmed(self):
        ok = confirm_triggers_safe(RECS, "Changing proposal scoring and report denominators", paths=["scripts/run.py"])
        self.assertEqual([r["id"] for r in self._query("Changing proposal scoring and report denominators", ok.confirmed).selected], ["R-002"])
        neg = confirm_triggers_safe(RECS, "Do not change scoring; explain it", paths=["scripts/run.py"])
        self.assertEqual(self._query("Do not change scoring; explain it", neg.confirmed).selected, [])

    def test_runtime_stays_fail_closed_without_adapter(self):
        res = MemoryIndex(RECS).query("Changing proposal scoring", paths=["scripts/run.py"], state=WorktreeState())
        self.assertEqual(res.selected, [])


if __name__ == "__main__":
    unittest.main()
