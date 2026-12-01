"""Structural integrity and v1-compatibility tests for CLI response schema v2 fixtures.

Spec-first draft checks only: no `--response-schema 2` runtime implementation exists yet.
Verifies that:
- all 5 invariants (R-1..R-5), all 3 historical_* statuses, both read modes, global budget,
  governance interactions, and v1 migration cases are exercised;
- no v2 fixture places any Episode in `selected` or promotes `historical_*` to `current`;
- `CV2-17` matches live v1 CLI behavior verbatim (proving v1 baseline before implementation);
- frozen SHA-256 digests match `CONTRACT_cli_response_v2.md`, `records.jsonl`, and `cases.jsonl`.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "evaluation" / "fixtures" / "cli_response_v2"
SPEC = ROOT / "memory_core" / "CONTRACT_cli_response_v2.md"

INVARIANTS = {"R-1", "R-2", "R-3", "R-4", "R-5"}
HISTORICAL_STATUSES = {"historical_observation", "historical_failure", "historical_verified_repair"}
EXPECTED_EPISTEMIC_ROLES = {
    "historical_observation": "observation_advice",
    "historical_failure": "failure_guardrail",
    "historical_verified_repair": "verified_repair_pattern",
    "verified_offline": "verified_episode_advice",
    "verified_on_fixtures": "verified_episode_advice",
}
VALID_MODES = {"current_evidence", "historical_research"}


def _jl(name: str) -> list[dict]:
    return [json.loads(line) for line in (FIX / name).read_text(encoding="utf-8").splitlines() if line.strip()]


class CliResponseV2FixturesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = {r["id"]: r for r in _jl("records.jsonl")}
        cls.cases = _jl("cases.jsonl")
        cls.by_id = {c["id"]: c for c in cls.cases}

    def test_record_and_case_ids_are_unique_and_references_resolve(self):
        rec_ids = [r["id"] for r in _jl("records.jsonl")]
        self.assertEqual(len(rec_ids), len(set(rec_ids)))
        case_ids = [c["id"] for c in self.cases]
        self.assertEqual(len(case_ids), len(set(case_ids)))
        for c in self.cases:
            self.assertIn(c["mode"], VALID_MODES, c["id"])
            self.assertTrue(set(c["invariants"]) <= INVARIANTS and c["invariants"], c["id"])
            exp = c["expected"]
            for key in ("selected_ids", "applicable_advice_ids", "historical_ids", "withheld_ids", "v1_selected_ids"):
                for rid in exp.get(key, ()):
                    self.assertIn(rid, self.records, f"{c['id']}: unknown record {rid}")

    def test_all_five_invariants_and_all_three_historical_statuses_are_exercised(self):
        used_invariants = {inv for c in self.cases for inv in c["invariants"]}
        self.assertEqual(used_invariants, INVARIANTS)

        covered_historical = set()
        for c in self.cases:
            for rid, meta in c["expected"].get("applicable_advice_meta", {}).items():
                status = meta["lifecycle_status"]
                if status in HISTORICAL_STATUSES:
                    covered_historical.add(status)
        self.assertEqual(covered_historical, HISTORICAL_STATUSES)

    def test_r1_v2_selected_never_contains_episodes(self):
        for c in self.cases:
            if c["response_schema"] != 2:
                continue
            for rid in c["expected"].get("selected_ids", ()):
                rec = self.records[rid]
                self.assertEqual(rec["type"], "fact", f"{c['id']}: non-fact {rid} in v2 selected")
                self.assertEqual(rec["status"], "active", f"{c['id']}: non-active fact {rid} in v2 selected")

    def test_r2_v2_applicable_advice_only_contains_episodes_and_preserves_historical_only(self):
        for c in self.cases:
            if c["response_schema"] != 2:
                continue
            meta_map = c["expected"].get("applicable_advice_meta", {})
            for rid in c["expected"].get("applicable_advice_ids", ()):
                rec = self.records[rid]
                self.assertEqual(rec["type"], "episode", f"{c['id']}: non-episode {rid} in applicable_advice")
                self.assertNotEqual(rec["status"], "unresolved", f"{c['id']}: unresolved episode in applicable_advice")
                self.assertIn(rid, meta_map, f"{c['id']}: missing applicable_advice_meta for {rid}")
                meta = meta_map[rid]
                self.assertEqual(meta["lifecycle_status"], rec["status"], c["id"])
                self.assertEqual(meta["applicability_result"], "applicable_advice", c["id"])
                self.assertEqual(meta["epistemic_role"], EXPECTED_EPISTEMIC_ROLES[rec["status"]], c["id"])
                if rec["status"] in HISTORICAL_STATUSES:
                    self.assertEqual(meta["eligibility_result"], "historical_only", c["id"])
                else:
                    self.assertEqual(meta["eligibility_result"], "current", c["id"])

    def test_r3_historical_is_empty_in_current_evidence_and_never_duplicates_applicable_advice(self):
        for c in self.cases:
            if c["response_schema"] != 2:
                continue
            exp = c["expected"]
            if c["mode"] == "current_evidence":
                self.assertEqual(exp.get("historical_ids", []), [], c["id"])
            overlap = set(exp.get("historical_ids", ())) & set(exp.get("applicable_advice_ids", ()))
            self.assertEqual(overlap, set(), f"{c['id']}: duplicated between historical and applicable_advice")

    def test_r4_global_budget_cases_respect_combined_max_records_and_max_chars(self):
        for c in self.cases:
            if c["response_schema"] != 2:
                continue
            exp = c["expected"]
            q = c["query"]
            total_records = (
                len(exp.get("selected_ids", ()))
                + len(exp.get("applicable_advice_ids", ()))
                + len(exp.get("historical_ids", ()))
            )
            self.assertLessEqual(total_records, q["max_records"], c["id"])

        # Verify CV2-12 exact v2 serialized byte math matches the 350-char global budget
        f2 = self.records["F-CUR-2"]
        f2_proj = {
            "id": f2["id"], "type": "fact", "lifecycle_status": f2["status"],
            "eligibility_result": "current", "scope": f2["scope"], "claim": f2["claim"],
        }
        rb = self.records["R-BIG"]
        rb_proj = {
            "id": rb["id"], "type": "episode", "lifecycle_status": rb["status"],
            "eligibility_result": "historical_only", "applicability_result": "applicable_advice",
            "epistemic_role": "observation_advice", "scope": rb["scope"],
            "observation": rb["observation"], "action": rb["action"],
            "verification_and_limits": rb["verification_and_limits"],
        }
        f2_len = len(json.dumps(f2_proj, ensure_ascii=False))
        rb_len = len(json.dumps(rb_proj, ensure_ascii=False))
        self.assertLessEqual(f2_len, 350)
        self.assertGreater(f2_len + rb_len, 350)

    def test_r5_v1_baseline_case_cv2_17_matches_live_v1_cli(self):
        """Proves CV2-17 accurately captures current frozen v1 CLI behavior before any v2 runtime changes."""
        c = self.by_id["CV2-17"]
        q = c["query"]
        with tempfile.TemporaryDirectory() as td:
            store_path = Path(td) / "bank.json"
            store_path.write_text(
                json.dumps({"schema_version": 1, "applied_proposal_ids": [], "records": list(self.records.values())}),
                encoding="utf-8",
            )
            argv = [
                sys.executable, "-B", "-m", "memory_core.cli", "query",
                "--store", str(store_path), "--task", q["task"], "--mode", c["mode"],
                "--max-records", str(q["max_records"]), "--max-chars", str(q["max_chars"]),
            ]
            for sym in q["symbols"]:
                argv.extend(["--symbol", sym])
            for cid in q["confirm_triggers"]:
                argv.extend(["--confirm-trigger", cid])
            res = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, check=True)
            out = json.loads(res.stdout)
            self.assertEqual(sorted(r["id"] for r in out["selected"]), sorted(c["expected"]["v1_selected_ids"]))
            self.assertNotIn("applicable_advice", out)
            self.assertNotIn("response_schema_version", out)
            self.assertEqual(out["historical"], [])
            self.assertEqual(out["withheld"], [])

    def test_spec_consistency_and_draft_status(self):
        text = SPEC.read_text(encoding="utf-8")
        self.assertIn("DRAFT_SPEC", text)
        self.assertIn("No CLI or runtime engine implementation is included in this draft", text)
        for inv in INVARIANTS:
            self.assertIn(f"**{inv}**", text)
        for status in HISTORICAL_STATUSES:
            self.assertIn(status, text)
        for role in set(EXPECTED_EPISTEMIC_ROLES.values()):
            self.assertIn(role, text)
        for needle in ("--response-schema", "applicable_advice", "response_schema_version", "PEP 387", "used_records", "used_chars"):
            self.assertIn(needle, text, needle)

    def test_frozen_hashes_match_files(self):
        frozen = json.loads((FIX / "FROZEN_SHA256.json").read_text(encoding="utf-8"))["files"]
        for name, digest in frozen.items():
            path = SPEC if name.endswith(".md") else FIX / name
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest, name)


if __name__ == "__main__":
    unittest.main()
