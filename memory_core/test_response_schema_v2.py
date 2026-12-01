"""Dynamic runtime tests for CLI `--response-schema 2` (Phase A: 20 executable fixtures + governance + R-5)."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from memory_core import MemoryIndex, WorktreeState

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "evaluation" / "fixtures" / "cli_response_v2"
PHASE_B_DEFERRED = {"CV2-20", "CV2-21"}


def _jl(name: str) -> list[dict]:
    return [json.loads(line) for line in (FIX / name).read_text(encoding="utf-8").splitlines() if line.strip()]


def _run_cli_query(store_path: Path, query: dict, mode: str, response_schema: int | None) -> subprocess.CompletedProcess:
    argv = [
        sys.executable, "-B", "-m", "memory_core.cli", "query",
        "--store", str(store_path),
        "--task", query["task"],
        "--mode", mode,
        "--max-records", str(query["max_records"]),
        "--max-chars", str(query["max_chars"]),
    ]
    if response_schema is not None:
        argv.extend(["--response-schema", str(response_schema)])
    for sym in query.get("symbols", ()):
        argv.extend(["--symbol", sym])
    for cid in query.get("confirm_triggers", ()):
        argv.extend(["--confirm-trigger", cid])
    for tid in query.get("trigger_absent", ()):
        argv.extend(["--trigger-absent", tid])
    return subprocess.run(argv, cwd=ROOT, capture_output=True, text=True)


class ResponseSchemaV2RuntimeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory(prefix="rb-schema-v2-")
        cls.records = _jl("records.jsonl")
        cls.records_by_id = {r["id"]: r for r in cls.records}
        cls.cases = _jl("cases.jsonl")
        cls.store_path = Path(cls.td.name) / "bank.json"
        cls.store_path.write_text(
            json.dumps({"schema_version": 1, "applied_proposal_ids": [], "records": cls.records}),
            encoding="utf-8",
        )

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_phase_a_all_20_executable_fixtures_pass_dynamically(self):
        executed = []
        for c in self.cases:
            cid = c["id"]
            if cid in PHASE_B_DEFERRED:
                continue
            executed.append(cid)
            exp = c["expected"]
            schema = c["response_schema"]
            res = _run_cli_query(self.store_path, c["query"], c["mode"], schema)

            if exp.get("exit_code_nonzero"):
                self.assertNotEqual(res.returncode, 0, f"{cid}: expected non-zero exit code")
                continue

            self.assertEqual(res.returncode, exp["exit_code"], f"{cid}: stderr={res.stderr} stdout={res.stdout}")
            out = json.loads(res.stdout)

            if schema == 1:
                self.assertNotIn("response_schema_version", out, cid)
                self.assertNotIn("applicable_advice", out, cid)
                self.assertEqual(sorted(r["id"] for r in out["selected"]), sorted(exp["v1_selected_ids"]), cid)
                self.assertEqual(out["historical"], [], cid)
                self.assertEqual(out["withheld"], [], cid)
                continue

            # Schema v2 assertions (R-1..R-4)
            self.assertEqual(out["status"], "ok", cid)
            self.assertEqual(out["response_schema_version"], 2, cid)
            self.assertEqual(out["mode"], c["mode"], cid)

            # R-1: Fact-only selected
            self.assertEqual(sorted(r["id"] for r in out["selected"]), sorted(exp["selected_ids"]), cid)
            for item in out["selected"]:
                self.assertEqual(
                    set(item.keys()),
                    {"id", "type", "lifecycle_status", "eligibility_result", "scope", "claim"},
                    f"{cid}: bad Fact projection keys on {item['id']}",
                )
                self.assertEqual(item["type"], "fact", cid)
                self.assertEqual(item["lifecycle_status"], "active", cid)
                self.assertEqual(item["eligibility_result"], "current", cid)

            # R-2: applicable_advice with preserved historical_only and caller_asserted basis
            self.assertEqual(
                sorted(r["id"] for r in out["applicable_advice"]),
                sorted(exp["applicable_advice_ids"]),
                cid,
            )
            advice_meta = exp.get("applicable_advice_meta", {})
            for item in out["applicable_advice"]:
                self.assertEqual(
                    set(item.keys()),
                    {
                        "id", "type", "lifecycle_status", "eligibility_result",
                        "applicability_result", "confirmation_basis", "epistemic_role",
                        "scope", "observation", "action", "verification_and_limits",
                    },
                    f"{cid}: bad Episode projection keys on {item['id']}",
                )
                self.assertEqual(item["type"], "episode", cid)
                self.assertEqual(item["confirmation_basis"], "caller_asserted", cid)
                expected_m = advice_meta[item["id"]]
                for field, val in expected_m.items():
                    self.assertEqual(item[field], val, f"{cid}.{item['id']}.{field}")

            # R-3: historical bucket
            self.assertEqual(
                sorted(h["record"]["id"] for h in out["historical"]),
                sorted(exp["historical_ids"]),
                cid,
            )
            if c["mode"] == "current_evidence":
                self.assertEqual(out["historical"], [], cid)
            hist_verdicts = exp.get("historical_verdicts", {})
            for entry in out["historical"]:
                rec = entry["record"]
                verdict = entry["verdict"]
                self.assertNotIn("text", rec, f"{cid}: v2 historical record must not use flattened v1 text")
                if rec["id"] in hist_verdicts:
                    for field, val in hist_verdicts[rec["id"]].items():
                        self.assertEqual(verdict[field], val, f"{cid}.hist.{rec['id']}.{field}")

            # Withheld verdicts
            self.assertEqual(
                sorted(w["record_id"] for w in out["withheld"]),
                sorted(exp["withheld_ids"]),
                cid,
            )
            w_by_id = {w["record_id"]: w for w in out["withheld"]}
            for rid, expected_w in exp.get("withheld_verdicts", {}).items():
                for field, val in expected_w.items():
                    self.assertEqual(w_by_id[rid][field], val, f"{cid}.withheld.{rid}.{field}")

            # R-4: single global budget across selected + applicable_advice + historical
            budget = out["budget"]
            total_records = len(out["selected"]) + len(out["applicable_advice"]) + len(out["historical"])
            total_chars = (
                sum(len(json.dumps(x, ensure_ascii=False)) for x in out["selected"])
                + sum(len(json.dumps(x, ensure_ascii=False)) for x in out["applicable_advice"])
                + sum(len(json.dumps(x, ensure_ascii=False)) for x in out["historical"])
            )
            self.assertEqual(budget["used_records"], total_records, cid)
            self.assertEqual(budget["used_chars"], total_chars, cid)
            self.assertLessEqual(budget["used_records"], c["query"]["max_records"], cid)
            self.assertLessEqual(budget["used_chars"], c["query"]["max_chars"], cid)

        self.assertEqual(len(executed), 20, f"Expected 20 Phase A fixtures, ran {len(executed)}")

    def test_phase_b_deferred_trusted_applicability_fixtures(self):
        self.skipTest(
            "Phase B deferred (not yet implemented): CV2-20 (deterministic_witness) requires applies_when v2 verifier "
            "and CV2-21 (host_attested) requires authenticated host channel; never faked via --confirm-trigger."
        )

    def test_r5_byte_for_byte_v1_parity_omitted_and_explicit_schema_1(self):
        golden = json.loads((FIX / "v1_baseline_golden.json").read_text(encoding="utf-8"))
        for g in golden["cases"]:
            for schema in (None, 1):
                res = _run_cli_query(self.store_path, g, g["mode"], schema)
                label = f"{g['id']} schema={schema}"
                self.assertEqual(res.returncode, g["exit_code"], label)
                self.assertEqual(res.stdout, g["stdout"], label)

    def test_mixed_must_link_withholds_fact_when_episode_trigger_unconfirmed(self):
        """CV2-13 companion: if R-ML trigger is NOT confirmed, Fact F-ML must NOT leak alone into selected."""
        res = _run_cli_query(
            self.store_path,
            {"task": "Changing score_mix canonical builder", "symbols": ["score_mix"], "confirm_triggers": [],
             "max_records": 3, "max_chars": 1800},
            "current_evidence",
            2,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["selected"], [])
        self.assertEqual(out["applicable_advice"], [])
        w_by_id = {w["record_id"]: w for w in out["withheld"]}
        self.assertIn("F-ML", w_by_id)
        self.assertIn("incomplete_must_link:R-ML", w_by_id["F-ML"]["reason"])

    def test_store_wide_conflict_key_and_cannot_link_across_fact_and_episode(self):
        records = [
            {
                "id": "F-C1", "type": "fact", "status": "active", "scope": "Retry",
                "claim": "Use exponential backoff.", "symbols": ["retry_fn"],
                "conflict_key": "retry.policy", "conflict_value": "exp", "sources": [],
            },
            {
                "id": "R-C2", "type": "episode", "status": "historical_observation", "scope": "Retry",
                "trigger": "Changing retry_fn policy.", "symbols": ["retry_fn"],
                "conflict_key": "retry.policy", "conflict_value": "linear",
                "observation": "Backoff stalled queue.", "action": "Use linear backoff.",
                "verification_and_limits": "Historical incident only.", "sources": [],
            },
            {
                "id": "F-CL1", "type": "fact", "status": "active", "scope": "Cache",
                "claim": "Cache enabled.", "symbols": ["cache_fn"],
                "cannot_link": ["R-CL2"], "sources": [],
            },
            {
                "id": "R-CL2", "type": "episode", "status": "historical_failure", "scope": "Cache",
                "trigger": "Changing cache_fn.", "symbols": ["cache_fn"],
                "observation": "Cache caused stale reads.", "action": "Disable cache.",
                "verification_and_limits": "Historical failure.", "sources": [],
            },
        ]
        idx = MemoryIndex(records)

        # Store-wide conflict_key between Fact F-C1 and confirmed Episode R-C2 blocks BOTH
        res_ck = idx.query(
            "Changing retry_fn policy", symbols=["retry_fn"],
            state=WorktreeState(confirmed_trigger_ids={"R-C2"}),
            response_schema=2,
        )
        self.assertEqual(res_ck.selected, [])
        self.assertEqual(res_ck.applicable_advice, [])
        self.assertTrue(any("store_wide_conflict_key:retry.policy" in w.reason for w in res_ck.withheld))

        # Store-wide cannot_link between Fact F-CL1 and confirmed Episode R-CL2 blocks BOTH
        res_cl = idx.query(
            "Changing cache_fn", symbols=["cache_fn"],
            state=WorktreeState(confirmed_trigger_ids={"R-CL2"}),
            response_schema=2,
        )
        self.assertEqual(res_cl.selected, [])
        self.assertEqual(res_cl.applicable_advice, [])
        self.assertTrue(any("store_wide_cannot_link:" in w.reason for w in res_cl.withheld))

    def test_v2_error_responses_include_response_schema_version_2(self):
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "corrupt.jsonl"
            bad.write_text("{not valid json", encoding="utf-8")
            res = subprocess.run(
                [sys.executable, "-B", "-m", "memory_core.cli", "query",
                 "--store", str(bad), "--task", "test", "--response-schema", "2"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 4)
            out = json.loads(res.stdout)
            self.assertEqual(out["status"], "corrupt_store")
            self.assertEqual(out["response_schema_version"], 2)

            missing = Path(td) / "missing_derived.jsonl"
            res2 = subprocess.run(
                [sys.executable, "-B", "-m", "memory_core.cli", "query",
                 "--store", str(missing), "--storage-mode", "derived",
                 "--task", "test", "--response-schema", "2"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(res2.returncode, 2)
            out2 = json.loads(res2.stdout)
            self.assertEqual(out2["status"], "stale_derived_cache")
            self.assertEqual(out2["response_schema_version"], 2)

    def test_p1_cli_rejects_allow_unconfirmed_triggers_with_response_schema_2(self):
        """Schema v2 CLI must fail closed when --allow-unconfirmed-triggers is passed (no forged caller_asserted)."""
        res = subprocess.run(
            [
                sys.executable, "-B", "-m", "memory_core.cli", "query",
                "--store", str(self.store_path),
                "--task", "Changing score_run logic",
                "--symbol", "score_run",
                "--response-schema", "2",
                "--allow-unconfirmed-triggers",
            ],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertNotEqual(res.returncode, 0, f"expected fail-closed non-zero exit, got stdout={res.stdout}")
        out = json.loads(res.stdout)
        self.assertEqual(out["status"], "invalid_arguments")
        self.assertEqual(out["response_schema_version"], 2)
        self.assertNotIn("applicable_advice", out)

    def test_p1_engine_schema_2_enforces_trigger_confirmation_even_when_flag_false(self):
        """MemoryIndex.query(response_schema=2) must require trigger confirmation even if require_trigger_confirmation=False."""
        idx = MemoryIndex(self.records)
        for state in (WorktreeState(confirmed_trigger_ids=None), WorktreeState(confirmed_trigger_ids=set())):
            res = idx.query(
                "Changing score_run logic",
                symbols=["score_run"],
                state=state,
                response_schema=2,
                require_trigger_confirmation=False,
            )
            self.assertEqual([r["id"] for r in res.selected], ["F-CUR-1"])
            self.assertEqual(res.applicable_advice, [], "unconfirmed Episode must never enter applicable_advice")
            w_by_id = {w.record_id: w for w in res.withheld}
            self.assertIn("R-OBS", w_by_id)
            self.assertEqual(w_by_id["R-OBS"].eligibility_result, "historical_only")
            self.assertEqual(w_by_id["R-OBS"].applicability_result, "hypothesis_only")
            self.assertEqual(w_by_id["R-OBS"].reason, "trigger_not_confirmed")

    def test_p1_v1_allow_unconfirmed_triggers_preserved_unchanged(self):
        """Schema v1 (omitted and explicit --response-schema 1) preserves --allow-unconfirmed-triggers behavior."""
        outputs = []
        for extra in ([], ["--response-schema", "1"]):
            res = subprocess.run(
                [
                    sys.executable, "-B", "-m", "memory_core.cli", "query",
                    "--store", str(self.store_path),
                    "--task", "Changing score_run logic",
                    "--symbol", "score_run",
                    "--allow-unconfirmed-triggers",
                    *extra,
                ],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            out = json.loads(res.stdout)
            self.assertEqual(sorted(r["id"] for r in out["selected"]), ["F-CUR-1", "R-OBS"])
            self.assertNotIn("applicable_advice", out)
            self.assertNotIn("response_schema_version", out)
            outputs.append(res.stdout)
        self.assertEqual(outputs[0], outputs[1], "omitted and --response-schema 1 must match byte-for-byte")


if __name__ == "__main__":
    unittest.main()
