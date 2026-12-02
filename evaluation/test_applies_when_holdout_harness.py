"""Disposable synthetic-data tests for evaluation/run_applies_when_holdout.py.

Validates pre-run digest verification, scoring denominators, early stopping
accounting (distinguishing execution errors from cases not executed due to
stopping rules), and immutable archival WITHOUT accessing any sealed holdout.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import tempfile
import unittest

from evaluation import run_applies_when_holdout as harness
from memory_core import applies_when as aw


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_synthetic_holdout(
    root: pathlib.Path,
    records: list[dict],
    cases: list[dict],
    partition: dict,
) -> pathlib.Path:
    rec_p = root / "records.jsonl"
    cases_p = root / "cases.jsonl"
    part_p = root / "acceptance_partition.json"
    rec_p.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
        encoding="utf-8",
    )
    cases_p.write_text(
        "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases),
        encoding="utf-8",
    )
    part_p.write_text(json.dumps(partition, indent=2) + "\n", encoding="utf-8")
    manifest_p = root / "HOLDOUT_SHA256.json"
    manifest_p.write_text(
        json.dumps(
            {
                "files": {
                    "records.jsonl": _sha256(rec_p),
                    "cases.jsonl": _sha256(cases_p),
                    "acceptance_partition.json": _sha256(part_p),
                }
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return manifest_p


class HoldoutHarnessSyntheticTest(unittest.TestCase):
    def _sample_record(self) -> dict:
        return {
            "id": "SYN-1",
            "type": "episode",
            "status": "verified_offline",
            "applies_when": {
                "schema_version": 1,
                "any": [{"action": "modify", "target": "cache_policy"}],
                "lexicon": {
                    "actions": {"modify": {"en": ["update"], "uk": []}},
                    "targets": {"cache_policy": {"en": ["cache policy"], "uk": []}},
                },
            },
        }

    def test_passing_synthetic_run_and_archive_integrity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = pathlib.Path(tmp)
            hdir = tmp_p / "holdout"
            odir = tmp_p / "out"
            hdir.mkdir()

            t1 = "Update cache policy"
            t2 = "Rewrite cache policy"
            cases = [
                {
                    "id": "S-1",
                    "record_id": "SYN-1",
                    "task": t1,
                    "task_sha256": aw.compute_task_sha256(t1),
                    "claims": [
                        {
                            "action": "modify",
                            "target": "cache_policy",
                            "polarity": "affirmed",
                            "intent": "change_request",
                            "temporal_scope": "current_task",
                            "witness": {"text": t1, "start": 0, "end": len(t1)},
                        }
                    ],
                    "confirmation": None,
                    "host_context": None,
                    "expected_verdict": "verified",
                    "expected_reason": "ok",
                },
                {
                    "id": "S-2",
                    "record_id": "SYN-1",
                    "task": t2,
                    "task_sha256": aw.compute_task_sha256(t2),
                    "claims": [
                        {
                            "action": "modify",
                            "target": "cache_policy",
                            "polarity": "affirmed",
                            "intent": "change_request",
                            "temporal_scope": "current_task",
                            "witness": {"text": t2, "start": 0, "end": len(t2)},
                        }
                    ],
                    "confirmation": {"schema_version": 1, "decision": "confirm"},
                    "host_context": {
                        "source": "host_api",
                        "confirmation_channel_available": True,
                        "confirmation_delivered_via_host_channel": True,
                    },
                    "expected_verdict": "verified",
                    "expected_reason": "ok",
                },
            ]
            partition = {
                "partitions": {
                    "deterministic_v2": ["S-1"],
                    "deferred_host_confirmation": ["S-2"],
                },
                "deferred_case_profiles": {
                    "S-2": {
                        "full_protocol_expected": ["verified", "ok"],
                        "deterministic_v2_fail_closed_expected": [
                            "unconfirmed",
                            "binding_failed",
                        ],
                    }
                },
            }
            manifest_p = _write_synthetic_holdout(
                hdir, [self._sample_record()], cases, partition
            )
            summary = harness.run_holdout_evaluation(
                hdir,
                odir,
                expected_holdout_manifest_sha256=_sha256(manifest_p),
            )
            self.assertEqual(summary["gate_verdict"], "PASS")
            self.assertEqual(summary["metrics"]["direct_exact_matches"], "1/1")
            self.assertEqual(summary["metrics"]["deferred_exact_matches"], "1/1")
            self.assertEqual(summary["metrics"]["combined_exact_matches"], "2/2")
            self.assertEqual(summary["metrics"]["false_confirmations"], "0/1")
            self.assertEqual(summary["metrics"]["missed_confirmations"], "0/1")
            self.assertTrue((odir / "RUN_SHA256.json").is_file())

            # Refuses to overwrite non-empty output dir.
            with self.assertRaises(FileExistsError):
                harness.run_holdout_evaluation(hdir, odir)

    def test_early_stop_retains_full_denominator_and_separates_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = pathlib.Path(tmp)
            hdir = tmp_p / "holdout"
            odir = tmp_p / "out"
            hdir.mkdir()

            t1 = "Update cache policy"
            cases = [
                # Case 1 intentionally expects unconfirmed, so verified triggers false-confirmation stop.
                {
                    "id": "S-1",
                    "record_id": "SYN-1",
                    "task": t1,
                    "task_sha256": aw.compute_task_sha256(t1),
                    "claims": [
                        {
                            "action": "modify",
                            "target": "cache_policy",
                            "polarity": "affirmed",
                            "intent": "change_request",
                            "temporal_scope": "current_task",
                            "witness": {"text": t1, "start": 0, "end": len(t1)},
                        }
                    ],
                    "expected_verdict": "unconfirmed",
                    "expected_reason": "binding_failed",
                },
                # Case 2 and Case 3 should be recorded as not_executed_due_to_stop_rule.
                {
                    "id": "S-2",
                    "record_id": "SYN-1",
                    "task": t1,
                    "task_sha256": aw.compute_task_sha256(t1),
                    "claims": [],
                    "expected_verdict": "unconfirmed",
                    "expected_reason": "no_witness",
                },
                {
                    "id": "S-3",
                    "record_id": "SYN-1",
                    "task": t1,
                    "task_sha256": aw.compute_task_sha256(t1),
                    "claims": [],
                    "expected_verdict": "unconfirmed",
                    "expected_reason": "no_witness",
                },
            ]
            partition = {
                "partitions": {
                    "deterministic_v2": ["S-1", "S-2", "S-3"],
                    "deferred_host_confirmation": [],
                },
                "deferred_case_profiles": {},
            }
            _write_synthetic_holdout(hdir, [self._sample_record()], cases, partition)
            summary = harness.run_holdout_evaluation(hdir, odir)
            self.assertEqual(summary["gate_verdict"], "BLOCKED")
            self.assertTrue(summary["stopped_early"])
            self.assertEqual(summary["stop_reason"], "false_confirmation:S-1")
            self.assertEqual(summary["denominators"]["total_preregistered_cases"], 3)
            self.assertEqual(summary["execution_accounting"]["executed_cases"], 1)
            self.assertEqual(summary["execution_accounting"]["execution_errors"], 0)
            self.assertEqual(
                summary["execution_accounting"]["not_executed_due_to_stop_rule"], 2
            )
            self.assertEqual(summary["metrics"]["false_confirmations"], "1/3")

    def test_tampered_manifest_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = pathlib.Path(tmp)
            hdir = tmp_p / "holdout"
            odir = tmp_p / "out"
            hdir.mkdir()
            _write_synthetic_holdout(
                hdir,
                [self._sample_record()],
                [],
                {"partitions": {"deterministic_v2": [], "deferred_host_confirmation": []}},
            )
            (hdir / "records.jsonl").write_text("{}\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                harness.run_holdout_evaluation(hdir, odir)


if __name__ == "__main__":
    unittest.main()
