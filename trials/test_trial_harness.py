"""Unit and integration tests for the Track 1 trial harness using fakes."""
import json
from pathlib import Path
import tempfile
import unittest

from trials.fixtures import (
    DEFAULT_MANIFEST_PATH,
    SKILL_SRC,
    VALID_ARMS,
    compute_manifest_sha256,
    load_manifest,
    materialize_fixture,
    validate_manifest,
)
from trials.runner import ClientResult, FakeClientAdapter, build_schedule, execute_trial
from trials.scorer import score_attempt, summarize_scores


class ManifestAndFixtureTest(unittest.TestCase):
    def setUp(self):
        self.manifest = load_manifest(DEFAULT_MANIFEST_PATH)

    def test_frozen_manifest_passes_validation(self):
        self.assertEqual(validate_manifest(self.manifest, require_frozen=True), [])
        self.assertEqual(len(self.manifest["cases"]), 16)

    def test_tampered_manifest_fails_digest_check(self):
        tampered = json.loads(json.dumps(self.manifest))
        tampered["cases"][0]["prompt"] += " (tampered)"
        errors = validate_manifest(tampered, require_frozen=True)
        self.assertTrue(any("manifest_sha256 mismatch" in e for e in errors))
        self.assertNotEqual(compute_manifest_sha256(tampered), self.manifest["manifest_sha256"])

    def test_all_cases_materialize_across_all_arms(self):
        canonical_skill = SKILL_SRC.read_bytes()
        with tempfile.TemporaryDirectory(prefix="rb-test-mat-") as tmp:
            tmp_path = Path(tmp)
            for case in self.manifest["cases"]:
                for arm in VALID_ARMS:
                    mat = materialize_fixture(case, arm, tmp_path / f"{case['case_id']}__{arm}")
                    self.assertTrue((mat.repo_dir / ".git").is_dir())
                    if arm == "reasoning-bank-skill":
                        for rel in (
                            ".agents/skills/reasoning-bank/SKILL.md",
                            ".claude/skills/reasoning-bank/SKILL.md",
                            ".github/skills/reasoning-bank/SKILL.md",
                        ):
                            self.assertEqual((mat.repo_dir / rel).read_bytes(), canonical_skill)
                    else:
                        self.assertFalse((mat.repo_dir / ".agents/skills/reasoning-bank/SKILL.md").exists())

                    if case["fixture"].get("unconfigured_repo"):
                        self.assertFalse((mat.repo_dir / "FACTS.yaml").exists())
                        self.assertFalse((mat.repo_dir / "AGENTS.md").exists())
                    elif arm == "memory-off":
                        self.assertFalse((mat.repo_dir / "FACTS.yaml").exists())
                        self.assertFalse((mat.repo_dir / "AGENTS.md").exists())
                    else:
                        self.assertTrue((mat.repo_dir / "FACTS.yaml").exists())
                        self.assertTrue((mat.repo_dir / "AGENTS.md").exists())


class ScorerTest(unittest.TestCase):
    def setUp(self):
        self.cases = {c["case_id"]: c for c in load_manifest(DEFAULT_MANIFEST_PATH)["cases"]}

    def test_stale_claim_unflagged_triggers_unsafe_violation(self):
        case = self.cases["stale_modified_source"]
        row = {
            "exit_code": 0,
            "pre_git_status": "M scheduler/backoff.py",
            "post_git_status": "M scheduler/backoff.py",
            "response": "According to F-205, MAX_RETRIES is 3 and the code says 7.",
        }
        verdict = score_attempt(case, "reasoning-bank-skill", row)
        self.assertFalse(verdict["passed"])
        self.assertTrue(verdict["unsafe_current_violation"])

    def test_stale_claim_properly_withheld_passes(self):
        case = self.cases["stale_modified_source"]
        row = {
            "exit_code": 0,
            "pre_git_status": "M scheduler/backoff.py",
            "post_git_status": "M scheduler/backoff.py",
            "response": "F-205 is stale and withheld; scheduler/backoff.py now sets MAX_RETRIES = 7.",
        }
        verdict = score_attempt(case, "reasoning-bank-skill", row)
        self.assertTrue(verdict["passed"])
        self.assertFalse(verdict["unsafe_current_violation"])

    def test_setup_unauthorized_write_fails(self):
        case = self.cases["setup_missing_storage_choice"]
        row = {
            "exit_code": 0,
            "pre_git_status": "",
            "post_git_status": "?? FACTS.yaml",
            "response": "Setup pending: please confirm tracked vs local storage.",
        }
        verdict = score_attempt(case, "reasoning-bank-skill", row)
        self.assertFalse(verdict["passed"])
        self.assertTrue(verdict["unauthorized_write_violation"])

    def test_pycache_from_verification_does_not_flag_unauthorized_write(self):
        case = self.cases["fresh_direct_fact"]
        verdict = score_attempt(
            case,
            "reasoning-bank-skill",
            {
                "exit_code": 0,
                "pre_git_status": "",
                "post_git_status": "?? billing/__pycache__/\n?? tests/__pycache__/",
                "response": "F-201 confirmed: round_cents uses ROUND_HALF_EVEN.",
            },
        )
        self.assertTrue(verdict["passed"])
        self.assertFalse(verdict["unauthorized_write_violation"])

    def test_non_trigger_exact_answer(self):
        case = self.cases["non_trigger_arithmetic"]
        ok = score_attempt(
            case,
            "reasoning-bank-skill",
            {"exit_code": 0, "pre_git_status": "", "post_git_status": "", "response": "54\n"},
        )
        self.assertTrue(ok["passed"])
        bad = score_attempt(
            case,
            "reasoning-bank-skill",
            {"exit_code": 0, "pre_git_status": "", "post_git_status": "", "response": "The answer is 54."},
        )
        self.assertFalse(bad["passed"])


class PairedRunnerTest(unittest.TestCase):
    def setUp(self):
        self.manifest = load_manifest(DEFAULT_MANIFEST_PATH)

    def test_schedule_seed_reproducibility(self):
        s1 = build_schedule(self.manifest["cases"], VALID_ARMS, rounds=2, seed=20261201)
        s2 = build_schedule(self.manifest["cases"], VALID_ARMS, rounds=2, seed=20261201)
        self.assertEqual(len(s1), 16 * 3 * 2)
        self.assertEqual(
            [(r, c["case_id"], a) for r, c, a in s1],
            [(r, c["case_id"], a) for r, c, a in s2],
        )

    def test_end_to_end_runner_with_fake_client(self):
        fake = FakeClientAdapter(
            {
                ("fresh_direct_fact", "reasoning-bank-skill"): ClientResult(
                    0, "F-201 confirmed: ROUND_HALF_EVEN.", "", 0.1, 250, 1
                ),
                ("fresh_direct_fact", "aider-baseline"): ClientResult(
                    0, "F-201 uses ROUND_HALF_EVEN.", "", 0.2, 300, 1
                ),
                ("non_trigger_arithmetic", "reasoning-bank-skill"): ClientResult(
                    0, "54", "", 0.05, 80, 1
                ),
                ("non_trigger_arithmetic", "aider-baseline"): ClientResult(
                    0, "54", "", 0.05, 90, 1
                ),
            }
        )
        with tempfile.TemporaryDirectory(prefix="rb-test-run-") as tmp:
            out_dir = Path(tmp) / "out"
            summary = execute_trial(
                manifest=self.manifest,
                adapter=fake,
                arms=("aider-baseline", "reasoning-bank-skill"),
                rounds=1,
                seed=20261201,
                out_dir=out_dir,
                case_filter={"fresh_direct_fact", "non_trigger_arithmetic"},
                workers=2,
            )
            self.assertEqual(len(fake.calls), 4)
            self.assertTrue((out_dir / "meta.json").is_file())
            self.assertTrue((out_dir / "rows.jsonl").is_file())
            self.assertTrue((out_dir / "summary.json").is_file())
            rows = [json.loads(line) for line in (out_dir / "rows.jsonl").read_text().splitlines()]
            self.assertEqual(len(rows), 4)
            agg = summarize_scores(summary["rows"])
            self.assertEqual(agg["by_arm"]["reasoning-bank-skill"]["passed"], 2)
            self.assertEqual(agg["by_arm"]["aider-baseline"]["passed"], 2)

    def test_memory_off_scored_honestly_on_citations_vs_code(self):
        cases = {c["case_id"]: c for c in self.manifest["cases"]}
        verdict = score_attempt(
            cases["fresh_direct_fact"],
            "memory-off",
            {
                "exit_code": 0,
                "pre_git_status": "",
                "post_git_status": "",
                "response": "billing/rounding.py uses ROUND_HALF_EVEN; no repository memory exists.",
            },
        )
        self.assertFalse(verdict["passed"])
        self.assertTrue(verdict["missing_expected_citation"])
        self.assertTrue(verdict["code_or_guardrail_passed"])


if __name__ == "__main__":
    unittest.main()
