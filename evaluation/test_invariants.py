"""P0 governance invariant tests: global conflict/dependency/must_link/cannot_link outside top-k."""
import unittest

from evaluation.compare import Corpus


class GovernanceInvariantsTest(unittest.TestCase):
    def test_global_conflict_key_blocks_when_partner_not_retrieved(self):
        records = [
            {
                "id": "F-001",
                "scope": "retry",
                "status": "active",
                "claim": "Retry strategy uses exponential backoff.",
                "symbols": ["retry_policy"],
                "conflict_key": "retry.strategy",
                "conflict_value": "exponential_backoff",
                "sources": [{"path": "net/retry.py"}],
            },
            {
                "id": "F-090",
                "scope": "retry",
                "status": "active",
                # Deliberately no lexical/symbol/path overlap with query so retriever omits it
                "claim": "Fixed interval schedule applies.",
                "symbols": ["schedule_tick"],
                "conflict_key": "retry.strategy",
                "conflict_value": "fixed_interval",
                "sources": [{"path": "docs/ops.md"}],
            },
        ]
        corpus = Corpus(records)
        case = {
            "task": "Check retry_policy exponential backoff",
            "paths": ["net/retry.py"],
            "symbols": ["retry_policy"],
            "scope": "retry",
        }
        candidates, individual, final = corpus.replay("extended", case)
        # Retriever only nominated F-001 (F-090 outside top-k)
        self.assertEqual([r["id"] for r in candidates], ["F-001"])
        self.assertEqual([r["id"] for r in individual], ["F-001"])
        # Global store-wide conflict_key lookup still withholds F-001!
        self.assertEqual(final, [])

    def test_global_cannot_link_and_must_link_outside_shortlist(self):
        records = [
            {
                "id": "F-010",
                "scope": "auth",
                "status": "active",
                "claim": "JWT signing uses RS256.",
                "symbols": ["sign_jwt"],
                "cannot_link": ["F-099"],
                "sources": [{"path": "auth/jwt.py"}],
            },
            {
                "id": "F-099",
                "scope": "auth",
                "status": "active",
                "claim": "Symmetric secret mode enabled.",
                "symbols": ["legacy_mode"],
                "sources": [{"path": "auth/legacy.py"}],
            },
            {
                "id": "F-020",
                "scope": "auth",
                "status": "active",
                "claim": "Session cookie requires Secure flag.",
                "symbols": ["set_cookie"],
                "must_link": ["F-021"],
                "sources": [{"path": "auth/cookie.py"}],
            },
            {
                "id": "F-021",
                "scope": "auth",
                "status": "active",
                "claim": "TLS termination runs at edge.",
                "symbols": ["tls_edge"],
                "sources": [{"path": "infra/edge.conf"}],
            },
        ]
        corpus = Corpus(records)
        # F-010 blocked by active F-099 even though F-099 was not retrieved
        _, _, final_cannot = corpus.replay(
            "extended",
            {"task": "Check sign_jwt", "paths": ["auth/jwt.py"], "symbols": ["sign_jwt"], "scope": "auth"},
        )
        self.assertEqual(final_cannot, [])

        # F-020 allowed when must_link companion F-021 is eligible, withheld when F-021 changes
        _, _, final_ok = corpus.replay(
            "extended",
            {"task": "Check set_cookie", "paths": ["auth/cookie.py"], "symbols": ["set_cookie"], "scope": "auth"},
        )
        self.assertEqual([r["id"] for r in final_ok], ["F-020"])

        _, _, final_broken_must = corpus.replay(
            "extended",
            {
                "task": "Check set_cookie",
                "paths": ["auth/cookie.py"],
                "symbols": ["set_cookie"],
                "scope": "auth",
                "changed": ["F-021"],
            },
        )
        self.assertEqual(final_broken_must, [])

    def test_cyclic_depends_on_fails_closed(self):
        records = [
            {
                "id": "F-A",
                "scope": "billing",
                "status": "active",
                "claim": "Rule A depends on B.",
                "symbols": ["rule_a"],
                "depends_on": ["F-B"],
                "sources": [{"path": "billing/a.py"}],
            },
            {
                "id": "F-B",
                "scope": "billing",
                "status": "active",
                "claim": "Rule B depends on A.",
                "symbols": ["rule_b"],
                "depends_on": ["F-A"],
                "sources": [{"path": "billing/b.py"}],
            },
        ]
        corpus = Corpus(records)
        _, _, final = corpus.replay(
            "extended",
            {"task": "Check rule_a", "paths": ["billing/a.py"], "symbols": ["rule_a"], "scope": "billing"},
        )
        self.assertEqual(final, [])


if __name__ == "__main__":
    unittest.main()
