"""Executable acceptance suite for the deterministic_v2 applies_when verifier.

Tests the pure-function verifier against the frozen 142-case development corpus
using evaluation/fixtures/applies_when/acceptance_partition.json directly:
- 131/131 exact direct deterministic_v2 (verdict, primary_reason) matches
- 11/11 deferred_host_confirmation fail-closed projections
- 142/142 combined acceptance results with 0 false confirmations
"""

from __future__ import annotations

import ast
import hashlib
import json
import pathlib
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
FIXTURES_DIR = REPO_ROOT / "evaluation" / "fixtures" / "applies_when"
ALLOWED_STDLIB_IMPORTS = frozenset(
    {
        "__future__",
        "dataclasses",
        "hashlib",
        "json",
        "re",
        "types",
        "typing",
        "unicodedata",
    }
)


def _load_jsonl(path: pathlib.Path) -> list[dict]:
    items: list[dict] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if stripped:
                items.append(json.loads(stripped))
    return items


class AppliesWhenAcceptanceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.records_by_id = {
            rec["id"]: rec for rec in _load_jsonl(FIXTURES_DIR / "records.jsonl")
        }
        cls.cases = _load_jsonl(FIXTURES_DIR / "cases.jsonl")
        cls.cases_by_id = {case["id"]: case for case in cls.cases}
        cls.partition = json.loads(
            (FIXTURES_DIR / "acceptance_partition.json").read_text(encoding="utf-8")
        )
        cls.frozen_manifest = json.loads(
            (FIXTURES_DIR / "FROZEN_SHA256.json").read_text(encoding="utf-8")
        )

    def _import_verifier(self):
        from memory_core import applies_when

        return applies_when

    def _assert_result_invariants(self, applies_when, case: dict, result) -> None:
        self.assertEqual(result.profile, applies_when.PROFILE_DETERMINISTIC_V2)
        self.assertIsNone(result.confirmation)
        self.assertEqual(
            result.task_sha256, applies_when.compute_task_sha256(case["task"])
        )
        self.assertIsInstance(result.reasons, tuple)
        self.assertIn(result.stage_reached, (1, 2, 3, 4, 5, 7))

        if result.applicability_verdict == "verified":
            self.assertEqual(result.primary_reason, "ok")
            self.assertEqual(result.stage_reached, 7)
            self.assertEqual(result.confirmation_basis, "deterministic_witness")
            self.assertIsNotNone(result.evidence)
            self.assertEqual(result.evidence.source, "deterministic_construction")
            self.assertEqual(result.evidence.polarity, "affirmed")
            self.assertEqual(result.evidence.task_sha256, result.task_sha256)
            self.assertIsNotNone(result.claim)
            self.assertIsInstance(result.matched_rule, int)
        else:
            self.assertIsNone(result.confirmation_basis)
            self.assertIsNone(result.evidence)
            self.assertIsNone(result.claim)
            self.assertIsNone(result.matched_rule)

        # Trace dictionary must be freshly allocated and JSON-serializable.
        as_dict = result.to_dict()
        self.assertIsInstance(as_dict, dict)
        serialized = json.dumps(as_dict, ensure_ascii=False, sort_keys=True)
        self.assertTrue(serialized)

    def test_frozen_fixture_digests_intact(self) -> None:
        for rel_name, expected_sha in self.frozen_manifest["files"].items():
            if rel_name == "CONTRACT_v2_applies_when.md":
                target = REPO_ROOT / "memory_core" / rel_name
            else:
                target = FIXTURES_DIR / rel_name
            actual_sha = hashlib.sha256(target.read_bytes()).hexdigest()
            self.assertEqual(
                actual_sha,
                expected_sha,
                f"Frozen file digest changed for {rel_name}",
            )

    def test_partition_covers_all_142_cases_disjointly(self) -> None:
        direct_ids = self.partition["partitions"]["deterministic_v2"]
        deferred_ids = self.partition["partitions"]["deferred_host_confirmation"]
        self.assertEqual(len(direct_ids), 131)
        self.assertEqual(len(deferred_ids), 11)
        self.assertEqual(set(direct_ids) & set(deferred_ids), set())
        self.assertEqual(set(direct_ids) | set(deferred_ids), set(self.cases_by_id))

    def test_direct_deterministic_v2_131_cases(self) -> None:
        applies_when = self._import_verifier()
        direct_ids = self.partition["partitions"]["deterministic_v2"]
        mismatches: list[str] = []
        false_confirmations: list[str] = []

        for cid in direct_ids:
            case = self.cases_by_id[cid]
            record = self.records_by_id[case["record_id"]]
            result = applies_when.verify_applicability(
                record,
                case["task"],
                task_sha256=case.get("task_sha256"),
                claims=case.get("claims", ()),
                confirmation=case.get("confirmation"),
                host_context=case.get("host_context"),
                profile=applies_when.PROFILE_DETERMINISTIC_V2,
            )
            self._assert_result_invariants(applies_when, case, result)

            expected = (case["expected_verdict"], case["expected_reason"])
            actual = (result.applicability_verdict, result.primary_reason)
            if actual != expected:
                mismatches.append(f"{cid}: expected={expected} actual={actual}")
            if expected[0] != "verified" and actual[0] == "verified":
                false_confirmations.append(cid)

        self.assertEqual(
            false_confirmations,
            [],
            f"False confirmations detected: {false_confirmations}",
        )
        self.assertEqual(
            mismatches,
            [],
            f"{len(mismatches)}/131 direct deterministic_v2 mismatches:\n"
            + "\n".join(mismatches),
        )

    def test_deferred_host_confirmation_11_cases_fail_closed(self) -> None:
        applies_when = self._import_verifier()
        deferred_ids = self.partition["partitions"]["deferred_host_confirmation"]
        profiles = self.partition["deferred_case_profiles"]
        mismatches: list[str] = []

        for cid in deferred_ids:
            case = self.cases_by_id[cid]
            record = self.records_by_id[case["record_id"]]
            result = applies_when.verify_applicability(
                record,
                case["task"],
                task_sha256=case.get("task_sha256"),
                claims=case.get("claims", ()),
                confirmation=case.get("confirmation"),
                host_context=case.get("host_context"),
                profile=applies_when.PROFILE_DETERMINISTIC_V2,
            )
            self._assert_result_invariants(applies_when, case, result)

            expected = tuple(profiles[cid]["deterministic_v2_fail_closed_expected"])
            actual = (result.applicability_verdict, result.primary_reason)
            self.assertNotEqual(result.applicability_verdict, "verified", cid)
            self.assertNotIn(
                result.primary_reason,
                ("needs_trusted_confirmation", "confirmation_invalid"),
                cid,
            )
            if actual != expected:
                mismatches.append(f"{cid}: expected={expected} actual={actual}")

        self.assertEqual(
            mismatches,
            [],
            f"{len(mismatches)}/11 deferred-host projection mismatches:\n"
            + "\n".join(mismatches),
        )

    def test_profile_and_input_type_guards(self) -> None:
        applies_when = self._import_verifier()
        record = self.records_by_id["R-002"]
        with self.assertRaises(ValueError):
            applies_when.verify_applicability(
                record, "Change proposal scoring", profile="full_protocol_v2"
            )
        with self.assertRaises(TypeError):
            applies_when.verify_applicability(record, 12345)  # type: ignore[arg-type]

        digest = applies_when.compute_episode_digest(record)
        expected_digest = hashlib.sha256(
            json.dumps(
                record, sort_keys=True, ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
        ).hexdigest()
        self.assertEqual(digest, expected_digest)

    def test_verifier_module_has_only_allowed_stdlib_imports(self) -> None:
        module_path = REPO_ROOT / "memory_core" / "applies_when.py"
        self.assertTrue(module_path.is_file(), "memory_core/applies_when.py missing")
        tree = ast.parse(module_path.read_text(encoding="utf-8"))
        imported_roots: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_roots.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    self.fail("Relative imports are disallowed in applies_when.py")
                if node.module:
                    imported_roots.add(node.module.split(".")[0])
        disallowed = imported_roots - ALLOWED_STDLIB_IMPORTS
        self.assertEqual(
            disallowed,
            set(),
            f"Disallowed imports in memory_core/applies_when.py: {sorted(disallowed)}",
        )


if __name__ == "__main__":
    unittest.main()
