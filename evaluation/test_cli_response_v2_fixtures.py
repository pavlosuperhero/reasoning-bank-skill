"""Structural integrity and byte-for-byte v1 compatibility tests for CLI response schema v2 fixtures.

Spec-first draft checks only: no `--response-schema 2` runtime implementation exists yet.
Verifies that:
- all 5 invariants (R-1..R-5), all 3 historical_* statuses, both verified_* statuses,
  all 3 confirmation_basis values, both read modes, global budget, governance interactions,
  and v1 migration cases are exercised;
- no v2 fixture places any Episode in `selected`, promotes `historical_*` to `current`,
  or allows `--confirm-trigger` (`cli_flag`) to emit `deterministic_witness` / `host_attested`;
- live CLI output without `--response-schema` (and with `--response-schema 1` once implemented)
  matches the frozen pre-change `v1_baseline_golden.json` `stdout` and `exit_code` byte-for-byte;
- frozen SHA-256 digests match `CONTRACT_cli_response_v2.md`, `records.jsonl`, `cases.jsonl`,
  and `v1_baseline_golden.json`.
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
VERIFIED_EPISODE_STATUSES = {"verified_offline", "verified_on_fixtures"}
CONFIRMATION_BASES = {"caller_asserted", "deterministic_witness", "host_attested"}
SOURCE_TO_BASIS = {
    "cli_flag": "caller_asserted",
    "v2_deterministic_verifier": "deterministic_witness",
    "trusted_host_channel": "host_attested",
}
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

    def test_all_five_invariants_statuses_and_confirmation_bases_are_exercised(self):
        used_invariants = {inv for c in self.cases for inv in c["invariants"]}
        self.assertEqual(used_invariants, INVARIANTS)

        covered_historical = set()
        covered_verified = set()
        covered_bases = set()
        for c in self.cases:
            for meta in c["expected"].get("applicable_advice_meta", {}).values():
                status = meta["lifecycle_status"]
                if status in HISTORICAL_STATUSES:
                    covered_historical.add(status)
                if status in VERIFIED_EPISODE_STATUSES:
                    covered_verified.add(status)
                covered_bases.add(meta["confirmation_basis"])
        self.assertEqual(covered_historical, HISTORICAL_STATUSES)
        self.assertEqual(covered_verified, VERIFIED_EPISODE_STATUSES)
        self.assertEqual(covered_bases, CONFIRMATION_BASES)

    def test_r1_v2_selected_never_contains_episodes(self):
        for c in self.cases:
            if c["response_schema"] != 2:
                continue
            for rid in c["expected"].get("selected_ids", ()):
                rec = self.records[rid]
                self.assertEqual(rec["type"], "fact", f"{c['id']}: non-fact {rid} in v2 selected")
                self.assertEqual(rec["status"], "active", f"{c['id']}: non-active fact {rid} in v2 selected")

    def test_r2_v2_applicable_advice_enforces_provenance_and_confirmation_basis(self):
        for c in self.cases:
            if c["response_schema"] != 2:
                continue
            meta_map = c["expected"].get("applicable_advice_meta", {})
            src = c["query"].get("confirmation_source")
            for rid in c["expected"].get("applicable_advice_ids", ()):
                rec = self.records[rid]
                self.assertEqual(rec["type"], "episode", f"{c['id']}: non-episode {rid} in applicable_advice")
                self.assertNotEqual(rec["status"], "unresolved", f"{c['id']}: unresolved episode in applicable_advice")
                self.assertIn(rid, meta_map, f"{c['id']}: missing applicable_advice_meta for {rid}")
                meta = meta_map[rid]
                self.assertEqual(meta["lifecycle_status"], rec["status"], c["id"])
                self.assertEqual(meta["applicability_result"], "applicable_advice", c["id"])
                self.assertEqual(meta["epistemic_role"], EXPECTED_EPISTEMIC_ROLES[rec["status"]], c["id"])
                self.assertIn(meta["confirmation_basis"], CONFIRMATION_BASES, c["id"])
                self.assertIn(src, SOURCE_TO_BASIS, f"{c['id']}: missing confirmation_source")
                self.assertEqual(meta["confirmation_basis"], SOURCE_TO_BASIS[src], c["id"])
                if src == "cli_flag":
                    self.assertEqual(meta["confirmation_basis"], "caller_asserted", c["id"])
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

        # Verify CV2-12 exact v2 serialized byte math (including confirmation_basis) against 350-char global ceiling
        f2 = self.records["F-CUR-2"]
        f2_proj = {
            "id": f2["id"], "type": "fact", "lifecycle_status": f2["status"],
            "eligibility_result": "current", "scope": f2["scope"], "claim": f2["claim"],
        }
        rb = self.records["R-BIG"]
        rb_proj = {
            "id": rb["id"], "type": "episode", "lifecycle_status": rb["status"],
            "eligibility_result": "historical_only", "applicability_result": "applicable_advice",
            "confirmation_basis": "caller_asserted", "epistemic_role": "observation_advice",
            "scope": rb["scope"], "observation": rb["observation"], "action": rb["action"],
            "verification_and_limits": rb["verification_and_limits"],
        }
        f2_len = len(json.dumps(f2_proj, ensure_ascii=False))
        rb_len = len(json.dumps(rb_proj, ensure_ascii=False))
        self.assertLessEqual(f2_len, 350)
        self.assertGreater(f2_len + rb_len, 350)

    def test_r5_v1_byte_for_byte_stdout_and_exit_code_matches_golden(self):
        """Compares full verbatim stdout and exit_code against the pre-change v1 golden snapshot.

        Always verifies omitted `--response-schema`. Once `--response-schema` is implemented in
        `memory_core.cli`, also verifies explicit `--response-schema 1` matches the exact same
        frozen v1 stdout and exit_code byte-for-byte.
        """
        golden = json.loads((FIX / "v1_baseline_golden.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(golden["cases"]), 4)

        help_res = subprocess.run(
            [sys.executable, "-B", "-m", "memory_core.cli", "query", "--help"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        )
        has_flag = "--response-schema" in help_res.stdout
        extra_variants = [[]] + ([["--response-schema", "1"]] if has_flag else [])

        with tempfile.TemporaryDirectory() as td:
            store_path = Path(td) / "bank.json"
            store_path.write_text(
                json.dumps({"schema_version": 1, "applied_proposal_ids": [], "records": list(self.records.values())}),
                encoding="utf-8",
            )
            for g in golden["cases"]:
                for extra in extra_variants:
                    argv = [
                        sys.executable, "-B", "-m", "memory_core.cli", "query",
                        "--store", str(store_path), "--task", g["task"], "--mode", g["mode"],
                        "--max-records", str(g["max_records"]), "--max-chars", str(g["max_chars"]),
                        *extra,
                    ]
                    for sym in g["symbols"]:
                        argv.extend(["--symbol", sym])
                    for cid in g["confirm_triggers"]:
                        argv.extend(["--confirm-trigger", cid])
                    res = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)
                    label = f"{g['id']} extra={extra}"
                    self.assertEqual(res.returncode, g["exit_code"], label)
                    self.assertEqual(res.stdout, g["stdout"], label)
                    out = json.loads(res.stdout)
                    self.assertNotIn("applicable_advice", out, label)
                    self.assertNotIn("response_schema_version", out, label)

    def test_spec_consistency_and_draft_status(self):
        text = SPEC.read_text(encoding="utf-8")
        self.assertIn("DRAFT_SPEC", text)
        self.assertIn("No CLI or runtime engine implementation is included in this draft", text)
        for inv in INVARIANTS:
            self.assertIn(f"**{inv}**", text)
        for status in HISTORICAL_STATUSES | VERIFIED_EPISODE_STATUSES:
            self.assertIn(status, text)
        for basis in CONFIRMATION_BASES:
            self.assertIn(basis, text)
        for role in set(EXPECTED_EPISTEMIC_ROLES.values()):
            self.assertIn(role, text)
        for needle in (
            "--response-schema", "applicable_advice", "response_schema_version",
            "confirmation_basis", "admissibility of using the advice",
            "v1_baseline_golden.json", "PEP 387", "used_records", "used_chars",
            "Phase A", "Phase B", "20 executable fixtures", "CV2-20", "CV2-21",
        ):
            self.assertIn(needle, text, needle)

    def test_phased_acceptance_partition_is_exact(self):
        phase_b = {c["id"] for c in self.cases if c["query"].get("confirmation_source") in {
            "v2_deterministic_verifier", "trusted_host_channel"
        }}
        phase_a = {c["id"] for c in self.cases} - phase_b
        self.assertEqual(phase_b, {"CV2-20", "CV2-21"})
        self.assertEqual(len(phase_a), 20)
        self.assertEqual(len(self.cases), 22)

    def test_frozen_hashes_match_files(self):
        frozen = json.loads((FIX / "FROZEN_SHA256.json").read_text(encoding="utf-8"))["files"]
        self.assertIn("v1_baseline_golden.json", frozen)
        for name, digest in frozen.items():
            path = SPEC if name.endswith(".md") else FIX / name
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest, name)


if __name__ == "__main__":
    unittest.main()
