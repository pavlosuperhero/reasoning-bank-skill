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
        state.confirmed_trigger_ids = {"R-002"}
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

    def test_p0_fail_closed_unchecked_hash_version_and_trigger(self):
        """Missing verification inputs must produce not_checked -> needs_verification, never current."""
        records = [
            {
                "id": "F-1",
                "type": "fact",
                "status": "active",
                "scope": "Runtime contract",
                "claim": "Parser uses strict UTF-8 mode.",
                "symbols": ["parse_strict"],
                "required_versions": {"python": "3.12"},
                "sources": [{"path": "src/parser.py", "sha256": "expected_sha_123"}],
            },
            {
                "id": "R-1",
                "type": "episode",
                "status": "verified_offline",
                "scope": "Retry loop",
                "trigger": "Retrying mutated payload on timeout.",
                "observation": "Mutated payload broke second attempt.",
                "action": "Copy payload before retry.",
                "verification_and_limits": "Verified on unit tests.",
                "require_trigger_confirmation": True,
                "sources": [{"path": "src/retry.py"}],
            },
        ]
        idx = MemoryIndex(records)

        # 1. Empty WorktreeState (no hashes, no versions) -> FAIL CLOSED!
        empty_res = idx.query("parse_strict", paths=["src/parser.py"], symbols=["parse_strict"])
        self.assertEqual(empty_res.selected, [])
        self.assertEqual(len(empty_res.withheld), 1)
        self.assertEqual(empty_res.withheld[0].eligibility_result, "needs_verification")
        self.assertEqual(empty_res.withheld[0].verification_status, "not_checked")

        # 2. Version supplied, hash missing -> still FAIL CLOSED (digest_not_checked)
        ver_only = WorktreeState(versions={"python": "3.12"})
        res_ver = idx.query("parse_strict", paths=["src/parser.py"], symbols=["parse_strict"], state=ver_only)
        self.assertEqual(res_ver.selected, [])
        self.assertEqual(res_ver.withheld[0].verification_status, "not_checked")
        self.assertIn("digest_not_checked", res_ver.withheld[0].reason)

        # 3. Hash supplied, version missing -> still FAIL CLOSED (version_not_checked)
        hash_only = WorktreeState(file_hashes={"src/parser.py": "expected_sha_123"})
        res_hash = idx.query("parse_strict", paths=["src/parser.py"], symbols=["parse_strict"], state=hash_only)
        self.assertEqual(res_hash.selected, [])
        self.assertEqual(res_hash.withheld[0].verification_status, "not_checked")
        self.assertIn("version_not_checked", res_hash.withheld[0].reason)

        # 4. Both verified -> passes as current
        both_ok = WorktreeState(
            file_hashes={"src/parser.py": "expected_sha_123"},
            versions={"python": "3.12"},
        )
        res_ok = idx.query("parse_strict", paths=["src/parser.py"], symbols=["parse_strict"], state=both_ok)
        self.assertEqual([r["id"] for r in res_ok.selected], ["F-1"])
        self.assertEqual(res_ok.withheld, [])

        # 5. Episode requiring trigger confirmation fails closed until confirmed
        ep_unconfirmed = idx.query("Retrying mutated payload", paths=["src/retry.py"])
        self.assertEqual(ep_unconfirmed.selected, [])
        self.assertEqual(ep_unconfirmed.withheld[0].eligibility_result, "historical_only")
        self.assertEqual(ep_unconfirmed.withheld[0].applicability_result, "hypothesis_only")
        self.assertEqual(ep_unconfirmed.withheld[0].verification_status, "not_checked")
        self.assertEqual(ep_unconfirmed.withheld[0].reason, "trigger_not_confirmed")

        ep_confirmed = idx.query(
            "Retrying mutated payload",
            paths=["src/retry.py"],
            state=WorktreeState(confirmed_trigger_ids={"R-1"}),
        )
        self.assertEqual([r["id"] for r in ep_confirmed.selected], ["R-1"])

    def test_p0_atomic_transitive_must_link_group_and_symmetry(self):
        """must_link must include the full transitive symmetric group atomically or reject it completely."""
        records = [
            {
                "id": "F-1",
                "type": "fact",
                "status": "active",
                "scope": "Auth",
                "claim": "Token uses Ed25519.",
                "symbols": ["sign_token"],
                "must_link": ["F-2"],
                "sources": [{"path": "auth/sign.py"}],
            },
            {
                "id": "F-2",
                "type": "fact",
                "status": "active",
                "scope": "Key rotation",
                "claim": "Rotate keys every 24h.",
                "must_link": ["F-1", "F-3"],  # mutual + transitive!
                "sources": [{"path": "auth/keys.py"}],
            },
            {
                "id": "F-3",
                "type": "fact",
                "status": "active",
                "scope": "Clock skew",
                "claim": "Allow 30s skew.",
                "sources": [{"path": "auth/clock.py"}],
            },
        ]
        idx = MemoryIndex(records)

        # Retriever hits ONLY F-1, yet all 3 members enter selected atomically!
        res = idx.query("sign_token Ed25519", paths=["auth/sign.py"], symbols=["sign_token"])
        self.assertEqual([r["id"] for r in res.selected], ["F-1", "F-2", "F-3"])
        self.assertEqual(res.withheld, [])

        # Symmetry: retriever hits ONLY F-3 (which has no outgoing must_link), yet pulls F-1 & F-2!
        res_rev = idx.query("Allow 30s skew", paths=["auth/clock.py"])
        self.assertEqual([r["id"] for r in res_rev.selected], ["F-3", "F-1", "F-2"])

        # Budget too small for full group (max_records=2) -> ENTIRE group rejected atomically!
        res_tight = idx.query(
            "sign_token Ed25519", paths=["auth/sign.py"], symbols=["sign_token"], max_records=2
        )
        self.assertEqual(res_tight.selected, [])
        self.assertTrue(any("budget_exceeded" in w.reason for w in res_tight.withheld))

        # Companion fails verification -> ENTIRE group blocked!
        res_stale = idx.query(
            "sign_token Ed25519",
            paths=["auth/sign.py"],
            symbols=["sign_token"],
            state=WorktreeState(changed_paths={"auth/keys.py"}),
        )
        self.assertEqual(res_stale.selected, [])
        self.assertTrue(any("incomplete_must_link:F-2" in w.reason for w in res_stale.withheld))

    def test_p1_writer_strict_role_validation_and_episode_downgrade(self):
        """Unknown roles fail closed; workers cannot self-certify verified episodes or escalate trusted_role."""
        proposals = [
            # Invalid role 'anonymous' MUST be rejected (never bypasses worker checks!)
            Proposal(
                "anon-1",
                "anonymous",
                "add",
                record={"id": "F-ANON", "type": "fact", "status": "active", "claim": "Sneak active"},
            ),
            # Worker adding verified_offline episode MUST downgrade to unresolved
            Proposal(
                "w-1",
                "worker",
                "add",
                record={
                    "id": "R-W1",
                    "type": "episode",
                    "status": "verified_offline",
                    "trigger": "T",
                    "observation": "O",
                    "action": "A",
                },
            ),
            # Worker claiming owner under trusted_role='worker' MUST be rejected
            Proposal(
                "w-spoof",
                "owner",
                "add",
                record={"id": "F-SPOOF", "type": "fact", "status": "active", "claim": "Spoofed"},
            ),
        ]
        merged, log = reconcile_proposals([], proposals, trusted_role="worker")
        by_id = {r["id"]: r for r in merged}
        self.assertNotIn("F-ANON", by_id)
        self.assertNotIn("F-SPOOF", by_id)
        self.assertEqual(by_id["R-W1"]["status"], "unresolved")
        self.assertTrue(any("REJECTED invalid role='anonymous'" in line for line in log))
        self.assertTrue(any("REJECTED privilege escalation" in line for line in log))
        self.assertTrue(any("DOWNGRADED worker episode R-W1" in line for line in log))

        # Trusted owner CAN add verified_offline episode and active fact
        merged_owner, _ = reconcile_proposals(
            [],
            [
                Proposal(
                    "owner-1",
                    "owner",
                    "add",
                    record={"id": "R-OWN", "type": "episode", "status": "verified_offline", "trigger": "T"},
                )
            ],
            trusted_role="owner",
        )
        self.assertEqual(merged_owner[0]["status"], "verified_offline")

    def test_p2_hard_context_budget_never_exceeded(self):
        """Hard max_chars limit must never be bypassed, even for the first selected record."""
        records = [
            {
                "id": "F-BIG",
                "type": "fact",
                "status": "active",
                "scope": "Verbose",
                "claim": "x" * 1000,
                "symbols": ["big_symbol"],
                "sources": [{"path": "big.py"}],
            }
        ]
        idx = MemoryIndex(records)
        res = idx.query("big_symbol", paths=["big.py"], symbols=["big_symbol"], max_chars=20)
        self.assertEqual(res.selected, [])
        self.assertEqual(len(res.withheld), 1)
        self.assertEqual(res.withheld[0].eligibility_result, "blocked")
        self.assertIn("budget_exceeded", res.withheld[0].reason)


if __name__ == "__main__":
    unittest.main()
