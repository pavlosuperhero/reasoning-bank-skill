"""Permanent governance invariant tests for memory_core (P1-P5)."""
import unittest

from memory_core import (
    MemoryIndex,
    Proposal,
    RenameEvent,
    WorktreeState,
    reconcile_proposals,
)


class PermanentInvariantsTest(unittest.TestCase):
    def test_historical_veracity_independent_of_current_applicability(self):
        """Permanent invariant: historical_before_state digests never invalidate an episode."""
        records = [
            {
                "id": "R-002",
                "type": "episode",
                "status": "verified_offline",
                "scope": "Proposal scoring",
                "trigger": "Changing proposal scoring or final-diff fallback.",
                "observation": "Final diff inflated Accepted@1.",
                "action": "Record proposal ordinals separately.",
                "verification_and_limits": "Verified offline.",
                "provenance": {
                    "before_artifact_path": "scripts/run.py",
                    "before_artifact_sha256": "old_pre_fix_hash_000",
                },
                "sources": [{"path": "scripts/run.py"}],
            }
        ]
        idx = MemoryIndex(records)
        # File hash changed after repair -> before_artifact_sha256 mismatches, yet episode remains valid!
        state = WorktreeState(file_hashes={"scripts/run.py": "new_post_fix_hash_999"})
        res = idx.query("Changing proposal scoring", paths=["scripts/run.py"], state=state)
        self.assertEqual([r["id"] for r in res.selected], ["R-002"])
        self.assertEqual(res.withheld, [])

        # When trigger is absent, episode becomes historical_only + trigger_absent (never `invalid`)
        state_absent = WorktreeState(
            file_hashes={"scripts/run.py": "new_post_fix_hash_999"},
            trigger_absent_ids={"R-002"},
        )
        res_abs = idx.query("Changing proposal scoring", paths=["scripts/run.py"], state=state_absent)
        self.assertEqual(res_abs.selected, [])
        self.assertEqual(len(res_abs.withheld), 1)
        self.assertEqual(res_abs.withheld[0].eligibility_result, "historical_only")
        self.assertEqual(res_abs.withheld[0].applicability_result, "trigger_absent")

    def test_anchor_dominance_does_not_pad_weak_lexical_noise(self):
        """Top-3 is a ceiling, not a fill quota."""
        records = [
            {
                "id": "F-1",
                "type": "fact",
                "status": "active",
                "scope": "CLI flags",
                "claim": "--facts enables project facts store.",
                "symbols": ["--facts"],
                "sources": [{"path": "aider/args.py"}],
            },
            {
                "id": "F-2",
                "type": "fact",
                "status": "active",
                "scope": "Other module",
                "claim": "Project facts overview note for documentation.",
                "sources": [{"path": "docs/other.md"}],
            },
            {
                "id": "F-3",
                "type": "fact",
                "status": "active",
                "scope": "Another module",
                "claim": "Facts store layout note for tests.",
                "sources": [{"path": "docs/another.md"}],
            },
        ]
        idx = MemoryIndex(records)
        # Without anchor dominance, weak lexical matches pad slots 2 and 3
        unpruned = idx.query(
            "How does --facts enable project facts store?",
            paths=["aider/args.py"],
            symbols=["--facts"],
            anchor_dominance=False,
        )
        self.assertEqual(len(unpruned.selected), 3)

        # With anchor dominance, ONLY exact-anchored F-1 is returned (0 wasted slots!)
        pruned = idx.query(
            "How does --facts enable project facts store?",
            paths=["aider/args.py"],
            symbols=["--facts"],
            anchor_dominance=True,
        )
        self.assertEqual([r["id"] for r in pruned.selected], ["F-1"])

    def test_three_tier_rename_and_non_cascading_related_episodes(self):
        records = [
            {
                "id": "F-BASE",
                "type": "fact",
                "status": "active",
                "scope": "Money unit",
                "claim": "Amounts are integer cents.",
                "symbols": ["Money"],
                "sources": [{"path": "ledger/money.py", "sha256": "abc123"}],
            },
            {
                "id": "F-DERIVED",
                "type": "fact",
                "status": "active",
                "scope": "Invoice rounding",
                "claim": "Invoice uses Money integer cents.",
                "depends_on": ["F-BASE"],
                "symbols": ["Invoice"],
                "sources": [{"path": "billing/invoice.py", "sha256": "def456"}],
            },
            {
                "id": "R-REL",
                "type": "episode",
                "status": "verified_on_fixtures",
                "scope": "Related note",
                "trigger": "Inspecting Money formatting.",
                "observation": "Logged formatting nuance.",
                "action": "Check decimals.",
                "verification_and_limits": "Fixture only.",
                "related_episodes": ["F-BASE"],
                "sources": [{"path": "billing/other.py"}],
            },
        ]
        idx = MemoryIndex(records)

        # Tier 1: confirmed unambiguous rename + same hash + same scope -> update provenance, NO cascade!
        tier1 = WorktreeState(
            file_hashes={"ledger/currency.py": "abc123", "billing/invoice.py": "def456"},
            renames={
                "ledger/money.py": RenameEvent(
                    old_path="ledger/money.py",
                    new_path="ledger/currency.py",
                    confirmed_unambiguous=True,
                    same_content_hash=True,
                    same_semantic_scope=True,
                )
            },
        )
        res1 = idx.query("Invoice uses Money", paths=["billing/invoice.py"], state=tier1)
        self.assertEqual([r["id"] for r in res1.selected], ["F-DERIVED"])
        prop1 = idx.propagate_source_changes(tier1)
        self.assertEqual(prop1["F-BASE"].eligibility_result, "current")
        self.assertNotIn("F-DERIVED", prop1)

        # Tier 2: ambiguous rename / scope change -> needs_verification + cascades to F-DERIVED, NOT R-REL!
        tier2 = WorktreeState(
            renames={
                "ledger/money.py": RenameEvent(
                    old_path="ledger/money.py",
                    new_path="ledger/currency.py",
                    confirmed_unambiguous=False,
                    same_content_hash=True,
                    same_semantic_scope=False,
                )
            }
        )
        prop2 = idx.propagate_source_changes(tier2)
        self.assertEqual(prop2["F-BASE"].eligibility_result, "needs_verification")
        self.assertEqual(prop2["F-DERIVED"].eligibility_result, "needs_verification")
        self.assertNotIn("R-REL", prop2)

        # Tier 3: deleted source -> F-BASE blocked, F-DERIVED needs_verification
        tier3 = WorktreeState(missing_paths={"ledger/money.py"})
        prop3 = idx.propagate_source_changes(tier3)
        self.assertEqual(prop3["F-BASE"].eligibility_result, "blocked")
        self.assertEqual(prop3["F-DERIVED"].eligibility_result, "needs_verification")

    def test_store_wide_conflict_and_cannot_link_outside_top_k(self):
        records = [
            {
                "id": "F-001",
                "type": "fact",
                "status": "active",
                "scope": "Retry",
                "claim": "Retry uses exponential backoff.",
                "symbols": ["retry_policy"],
                "conflict_key": "net.retry",
                "conflict_value": "exponential",
                "sources": [{"path": "net/retry.py"}],
            },
            {
                "id": "F-99999",
                "type": "fact",
                "status": "active",
                "scope": "Ops",
                "claim": "Fixed schedule applies.",
                "conflict_key": "net.retry",
                "conflict_value": "fixed",
                "sources": [{"path": "ops/policy.md"}],
            },
        ]
        idx = MemoryIndex(records)
        res = idx.query("retry_policy exponential backoff", paths=["net/retry.py"], symbols=["retry_policy"])
        self.assertEqual([r["id"] for r in res.candidates], ["F-001"])
        self.assertEqual(res.selected, [])
        self.assertEqual(len(res.withheld), 1)
        self.assertIn("store_wide_conflict_key:net.retry(partner=F-99999)", res.withheld[0].reason)

    def test_p5_sequential_supersession_and_concurrent_writers(self):
        base = [
            {
                "id": "F-1",
                "type": "fact",
                "status": "active",
                "scope": "Cache",
                "claim": "Cache uses LRU.",
                "custom_meta": "keep-me",
                "conflict_key": "cache.mode",
                "conflict_value": "lru",
                "sources": [{"path": "cache.py"}],
            }
        ]
        proposals = [
            # Worker tries to silently overwrite F-1 -> rejected!
            Proposal("worker-a", "worker", "add", record={"id": "F-1", "status": "active", "claim": "Hijack"}),
            # Worker proposes a new active fact -> downgraded to candidate
            Proposal(
                "worker-b",
                "worker",
                "add",
                record={"id": "F-2", "type": "fact", "status": "active", "scope": "Cache", "claim": "TTL is 60s.", "sources": [{"path": "cache.py"}]},
            ),
            # Worker tries to supersede -> rejected (requires owner/coordinator)
            Proposal("worker-c", "worker", "supersede", target_id="F-1", record={"id": "F-3", "status": "active", "claim": "Unauthorized"}),
            # Owner supersedes F-1 -> F-3 (preserving custom_meta on F-1!)
            Proposal(
                "owner",
                "owner",
                "supersede",
                target_id="F-1",
                record={
                    "id": "F-3",
                    "type": "fact",
                    "status": "active",
                    "scope": "Cache",
                    "claim": "Cache uses LFU.",
                    "conflict_key": "cache.mode",
                    "conflict_value": "lfu",
                    "sources": [{"path": "cache.py"}],
                },
            ),
            # Concurrent coordinator adds competing active conflict_key F-4 -> BOTH preserved so governance abstains!
            Proposal(
                "coord-2",
                "coordinator",
                "add",
                record={
                    "id": "F-4",
                    "type": "fact",
                    "status": "active",
                    "scope": "Cache",
                    "claim": "Cache uses FIFO.",
                    "conflict_key": "cache.mode",
                    "conflict_value": "fifo",
                    "sources": [{"path": "docs/cache.md"}],
                },
            ),
        ]
        merged, log = reconcile_proposals(base, proposals)
        by_id = {r["id"]: r for r in merged}
        self.assertEqual(by_id["F-1"]["status"], "superseded")
        self.assertEqual(by_id["F-1"]["superseded_by"], "F-3")
        self.assertEqual(by_id["F-1"]["custom_meta"], "keep-me")
        self.assertEqual(by_id["F-2"]["status"], "candidate")
        self.assertIn("F-3", by_id)
        self.assertIn("F-4", by_id)

        # Now verify MemoryIndex withholds F-3 due to store-wide conflict with F-4!
        idx = MemoryIndex(merged)
        res = idx.query("Cache LFU", paths=["cache.py"])
        self.assertEqual(res.selected, [])
        self.assertTrue(any("store_wide_conflict_key:cache.mode" in w.reason for w in res.withheld))


if __name__ == "__main__":
    unittest.main()
