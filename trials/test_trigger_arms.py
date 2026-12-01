import unittest

from trials.trigger_arms import DECOY_TASK, confirm_triggers

EP = {"id": "R-1", "type": "episode", "trigger": "Changing proposal scoring or final-diff fallback.",
      "sources": [{"path": "scripts/run.py"}]}


class TriggerArmsTest(unittest.TestCase):
    def test_confirms_when_path_and_trigger_overlap(self):
        self.assertEqual(confirm_triggers([EP], "Changing proposal scoring", ["scripts/run.py"]), {"R-1"})

    def test_decoy_with_same_path_is_not_confirmed(self):
        self.assertEqual(confirm_triggers([EP], DECOY_TASK, ["scripts/run.py"]), set())

    def test_no_path_anchor_is_not_confirmed(self):
        self.assertEqual(confirm_triggers([EP], "Changing proposal scoring", []), set())

    def test_predicate_is_label_blind(self):
        import inspect
        self.assertNotIn("expected", inspect.getsource(confirm_triggers))


if __name__ == "__main__":
    unittest.main()
