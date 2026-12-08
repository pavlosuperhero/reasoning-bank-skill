"""WP1 retrieval reliability regression tests (red-green reproduction of DAEDAL failure modes).

Isolates:
- Relative-score cutoff dropping an anchored Episode behind a multi-anchor Fact or sibling Episode.
- Candidate cap (6) starving Episodes behind Facts on a shared path (and superseded-chain cap starvation).
- Anchor dominance preserving precision on unrelated/anchorless controls while honoring retrieval_paths.
- Actionable retrieval exclusion diagnostics without breaking v1/v2/v3 compatibility.
- Budget pressure, homonyms, paraphrases, conflicts, and atomic must_link groups.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from memory_core.engine import MemoryIndex, WorktreeState


def _fact(rid: str, path: str, claim: str, **extra) -> dict:
    rec = {
        "id": rid,
        "type": "fact",
        "status": "active",
        "scope": f"Fact {rid} on {path}",
        "claim": claim,
        "sources": [{"path": path}],
    }
    rec.update(extra)
    return rec


def _episode(rid: str, *, sources=None, retrieval_paths=None, scope="", trigger="", action="Follow guard.", **extra) -> dict:
    rec = {
        "id": rid,
        "type": "episode",
        "status": "historical_observation",
        "scope": scope or f"Episode {rid}",
        "trigger": trigger or f"Trigger for {rid}",
        "observation": f"Historical observation for {rid}.",
        "action": action,
        "verification_and_limits": "Verified on historical fixture.",
        "sources": sources if sources is not None else [{"label": "commit", "url": "https://example.invalid/c/1"}],
    }
    if retrieval_paths is not None:
        rec["retrieval_paths"] = retrieval_paths
    rec.update(extra)
    return rec


class WP1RetrievalReliabilityTest(unittest.TestCase):
    def test_wp1a_relative_cutoff_does_not_drop_anchored_episode_behind_multi_anchor_fact(self):
        """A Fact with 2 path anchors + 1 symbol must not cut off an anchored Episode on one of those paths."""
        records = [
            _fact(
                "F-001",
                "aider/coders/base_coder.py",
                "BaseCoder edit_format retry_limit handling across coder and runner.",
                symbols=["apply_edits"],
                sources=[
                    {"path": "aider/coders/base_coder.py"},
                    {"path": "aider/coders/editblock_coder.py"},
                ],
            ),
            _episode(
                "R-022",
                retrieval_paths=["aider/coders/editblock_coder.py"],
                scope="EditBlockCoder empty replacement handling",
                trigger="Changing SEARCH/REPLACE empty replacement handling in editblock_coder.",
            ),
            _fact(
                "F-NOISE",
                "docs/unrelated.md",
                "Unrelated documentation about edit formatting.",
            ),
        ]
        idx = MemoryIndex(records)
        state = WorktreeState(confirmed_trigger_ids={"R-022"})
        res = idx.query(
            "Fix apply_edits empty replacement handling in editblock_coder and base_coder",
            paths=["aider/coders/base_coder.py", "aider/coders/editblock_coder.py"],
            symbols=["apply_edits"],
            state=state,
            response_schema=2,
        )
        cand_ids = [r["id"] for r in res.candidates]
        self.assertIn("F-001", cand_ids)
        self.assertIn("R-022", cand_ids)
        self.assertNotIn("F-NOISE", cand_ids)
        self.assertEqual([r["id"] for r, _ in res.applicable_advice], ["R-022"])

    def test_wp1a_relative_cutoff_does_not_drop_second_anchored_episode_behind_multi_anchor_episode(self):
        """R-019 (2 path anchors + symbol) must not cut off R-022 (1 path anchor + overlap)."""
        records = [
            _episode(
                "R-019",
                retrieval_paths=["aider/coders/base_coder.py", "aider/coders/editblock_coder.py"],
                scope="BaseCoder apply_edits retry loop",
                trigger="Changing apply_edits retry loop in base_coder and editblock_coder.",
                symbols=["apply_edits"],
            ),
            _episode(
                "R-022",
                retrieval_paths=["aider/coders/editblock_coder.py"],
                scope="EditBlockCoder empty file creation",
                trigger="Changing empty replacement handling in editblock_coder.",
            ),
        ]
        idx = MemoryIndex(records)
        state = WorktreeState(confirmed_trigger_ids={"R-019", "R-022"})
        res = idx.query(
            "Fix apply_edits retry loop and empty replacement handling",
            paths=["aider/coders/base_coder.py", "aider/coders/editblock_coder.py"],
            symbols=["apply_edits"],
            state=state,
            response_schema=2,
        )
        cand_ids = [r["id"] for r in res.candidates]
        self.assertIn("R-019", cand_ids)
        self.assertIn("R-022", cand_ids)
        self.assertEqual([r["id"] for r, _ in res.applicable_advice], ["R-019", "R-022"])

    def test_wp1b_candidate_cap_does_not_starve_episodes_behind_six_facts_on_same_path(self):
        """When 7 Facts share a path anchor, relevant Episodes on that path must still reach candidates."""
        path = "aider/coders/base_coder.py"
        records = [
            _fact(f"F-{i:03d}", path, f"BaseCoder edit_format rule number {i} for apply_edits.")
            for i in range(1, 8)
        ]
        records.extend([
            _episode(
                "R-019",
                retrieval_paths=[path],
                scope="BaseCoder retry guard",
                trigger="Changing BaseCoder edit_format retry behavior.",
            ),
            _episode(
                "R-022",
                retrieval_paths=[path],
                scope="BaseCoder empty result handling",
                trigger="Changing BaseCoder apply_edits empty result behavior.",
            ),
        ])
        idx = MemoryIndex(records)
        res = idx.query(
            "Update BaseCoder edit_format and apply_edits retry behavior",
            paths=[path],
            state=WorktreeState(),
            response_schema=2,
        )
        cand_ids = [r["id"] for r in res.candidates]
        self.assertIn("R-019", cand_ids)
        self.assertIn("R-022", cand_ids)
        # No forced admission: unconfirmed episodes remain withheld, Facts obey max_records=3 ceiling.
        self.assertLessEqual(res.used_records, 3)
        self.assertEqual(res.applicable_advice, [])
        withheld_ids = {v.record_id for v in res.withheld}
        self.assertTrue({"R-019", "R-022"}.issubset(withheld_ids))

    def test_wp1b_superseded_chain_does_not_starve_live_candidates_in_current_evidence(self):
        """Multiple superseded Facts collapsing to one successor must not exhaust the candidate cap."""
        path = "src/cache.py"
        records = [
            _fact(f"F-{i:03d}", path, f"Cache key policy revision {i}.", status="superseded", superseded_by="F-999")
            for i in range(1, 8)
        ]
        records.append(_fact("F-999", path, "Current cache key policy revision."))
        records.append(_fact("F-LIVE", path, "Cache eviction timeout constraint."))
        idx = MemoryIndex(records)
        res = idx.query("Update cache key policy and eviction timeout", paths=[path], response_schema=2)
        cand_ids = [r["id"] for r in res.candidates]
        self.assertIn("F-999", cand_ids)
        self.assertIn("F-LIVE", cand_ids)

    def test_wp1c_retrieval_exclusions_report_actionable_reasons(self):
        """Dropped candidates record stage='retrieval' and exact reason (anchor_dominance/relative_cutoff/candidate_cap)."""
        path = "src/parser.py"
        records = [
            _fact(f"F-{i:03d}", path, f"Parser token rule {i} for cache.")
            for i in range(1, 9)
        ]
        records.append(_fact("F-UNANCHORED", "docs/notes.md", "Parser token rule cache documentation."))
        idx = MemoryIndex(records)
        res = idx.query("Fix parser token rule cache", paths=[path], response_schema=2)
        by_id = {e["record_id"]: e for e in res.retrieval_exclusions}
        self.assertIn("F-UNANCHORED", by_id)
        self.assertEqual(by_id["F-UNANCHORED"]["reason"], "anchor_dominance")
        self.assertIn("F-007", by_id)
        self.assertEqual(by_id["F-007"]["reason"], "candidate_cap")

    def test_wp1_unrelated_and_homonym_controls_remain_rejected(self):
        """Unrelated anchorless records and wrong-path homonyms must stay excluded."""
        records = [
            _fact("F-1", "billing/ledger.py", "Ledger balance stored in integer cents.", symbols=["Ledger"]),
            _fact("F-2", "audit/ledger.py", "Ledger audit log rotation policy.", symbols=["Ledger"]),
            _episode(
                "R-UNREL",
                retrieval_paths=["ui/theme.py"],
                scope="Theme color tokens",
                trigger="Changing CSS theme color tokens.",
            ),
        ]
        idx = MemoryIndex(records)
        res = idx.query(
            "Update Ledger balance rounding",
            paths=["billing/ledger.py"],
            symbols=["Ledger"],
            response_schema=2,
        )
        cand_ids = [r["id"] for r in res.candidates]
        self.assertIn("F-1", cand_ids)
        self.assertNotIn("R-UNREL", cand_ids)
        # F-2 has symbol hit (Ledger) but lower score than F-1 (path+symbol+overlap):
        # F-1 = 10 + 8 + 3 = 21, F-2 = 0 + 8 + 1.5 = 9.5 < 0.60 * 21 = 12.6 -> cut off!
        self.assertNotIn("F-2", cand_ids)

    def test_wp1_cli_diagnostics_flag_is_opt_in_and_preserves_default_schema(self):
        """Default schema 2/3 output omits retrieval_exclusions; --include-retrieval-diagnostics emits it."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "src").mkdir()
            (root / "src/a.py").write_text("x = 1\n", encoding="utf-8")
            (root / "docs").mkdir()
            (root / "docs/b.md").write_text("note\n", encoding="utf-8")
            store = root / "store.json"
            records = [
                _fact("F-1", "src/a.py", "Parser cache policy."),
                _fact("F-2", "docs/b.md", "Parser cache note."),
            ]
            store.write_text(json.dumps({"schema_version": 1, "records": records}), encoding="utf-8")
            base_cmd = [
                sys.executable, "-B", "-m", "memory_core.cli", "query",
                "--store", str(store), "--repo", str(root),
                "--response-schema", "2",
                "--task", "Update parser cache policy",
                "--path", "src/a.py",
            ]
            plain = json.loads(subprocess.check_output(base_cmd, text=True))
            self.assertNotIn("retrieval_exclusions", plain)
            diag = json.loads(subprocess.check_output([*base_cmd, "--include-retrieval-diagnostics"], text=True))
            self.assertIn("retrieval_exclusions", diag)
            self.assertEqual([e["record_id"] for e in diag["retrieval_exclusions"]], ["F-2"])
            self.assertEqual(diag["retrieval_exclusions"][0]["reason"], "anchor_dominance")


if __name__ == "__main__":
    unittest.main()
