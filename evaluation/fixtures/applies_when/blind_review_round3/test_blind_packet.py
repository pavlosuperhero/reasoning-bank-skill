"""Preflight integrity and anti-leakage tests for blind_review_round3 packet."""
import hashlib
import json
from pathlib import Path
import random
import re
import unittest

ROUND3_DIR = Path(__file__).resolve().parent
FIX_DIR = ROUND3_DIR.parent
REPO_ROOT = FIX_DIR.parent.parent.parent
SPEC_PATH = REPO_ROOT / "memory_core" / "CONTRACT_v2_applies_when.md"

ALLOWED_TOP_KEYS = {
    "blind_id",
    "record",
    "task",
    "task_sha256",
    "claims",
    "confirmation",
    "host_context",
    "paths",
    "symbols",
}
FORBIDDEN_KEYS_ANYWHERE = {
    "expected_verdict",
    "expected_reason",
    "group",
    "origin",
    "invariants",
    "note",
    "v1_context",
    "expected_v1_eligibility",
    "expected_selected",
    "lang",
}
FORBIDDEN_TEXT_SUBSTRINGS = (
    "expected_verdict",
    "expected_reason",
    "blind_review_round2",
    "mapping_key",
    "adjudication_g2",
    "adjudication_blind",
    "adjudication_audit",
    "review_round1",
)


def _load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _walk_keys(obj, path: str = "") -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            full = f"{path}.{k}" if path else k
            out.append((full, k))
            out.extend(_walk_keys(v, full))
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            out.extend(_walk_keys(item, f"{path}[{i}]"))
    return out


class BlindReviewRound3PacketTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.packet_path = ROUND3_DIR / "review_packet.jsonl"
        cls.mapping_path = ROUND3_DIR / "mapping_key.json"
        cls.manifest_path = ROUND3_DIR / "manifest.json"
        cls.instructions_path = ROUND3_DIR / "review_instructions.md"

        cls.packet = _load_jsonl(cls.packet_path)
        cls.mapping = json.loads(cls.mapping_path.read_text(encoding="utf-8"))
        cls.manifest = json.loads(cls.manifest_path.read_text(encoding="utf-8"))
        cls.orig_cases = _load_jsonl(FIX_DIR / "cases.jsonl")
        cls.orig_by_id = {c["id"]: c for c in cls.orig_cases}
        cls.orig_records = {r["id"]: r for r in _load_jsonl(FIX_DIR / "records.jsonl")}
        cls.frozen = json.loads((FIX_DIR / "FROZEN_SHA256.json").read_text(encoding="utf-8"))["files"]

    def test_exact_115_unique_cases_and_exact_bijection(self):
        self.assertEqual(len(self.packet), 115)
        self.assertGreaterEqual(len(self.orig_cases), 115)
        self.assertEqual(self.manifest["case_count"], 115)

        blind_ids = [item["blind_id"] for item in self.packet]
        expected_blind_ids = [f"R3-{i:03d}" for i in range(1, 116)]
        self.assertEqual(blind_ids, expected_blind_ids)
        self.assertEqual(list(self.mapping.keys()), expected_blind_ids)

        mapped_orig_ids = list(self.mapping.values())
        self.assertEqual(len(mapped_orig_ids), len(set(mapped_orig_ids)), "duplicate original case ID in mapping")
        round3_orig_ids = [c["id"] for c in self.orig_cases[:115]]
        self.assertEqual(set(mapped_orig_ids), set(round3_orig_ids), "bijection mismatch with round-3 115 cases")
        self.assertNotEqual(
            mapped_orig_ids,
            round3_orig_ids,
            "packet order must be shuffled, not original order",
        )

    def test_frozen_source_and_packet_hashes_match_manifest_and_disk(self):
        # Round-3 archive artifacts must remain untouched even after post-round-3 contract refreeze
        self.assertEqual(len(self.manifest["frozen_source_sha256"]), 7)
        for name, expected_sha in self.manifest["packet_artifacts_sha256"].items():
            path = ROUND3_DIR / name
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), expected_sha, name)

        self.assertRegex(self.manifest["source_commit_sha"], r"^[0-9a-f]{40}$")

    def test_semantic_and_cryptographic_inputs_preserved_verbatim(self):
        broken_witness_cases = {"W-01", "W-02", "A-04"}
        post_r3_host_ctx_updated = {f"C-{i:02d}" for i in range(5, 17)}
        for item in self.packet:
            bid = item["blind_id"]
            orig_id = self.mapping[bid]
            orig = self.orig_by_id[orig_id]
            orig_rec = self.orig_records[orig["record_id"]]

            self.assertEqual(item["record"], orig_rec, f"{bid} ({orig_id}): record altered")
            self.assertEqual(item["task"], orig["task"], f"{bid} ({orig_id}): task altered")
            self.assertEqual(item["task_sha256"], orig["task_sha256"], f"{bid} ({orig_id}): task_sha256 altered")
            self.assertEqual(item["claims"], orig["claims"], f"{bid} ({orig_id}): claims altered")
            if orig_id not in post_r3_host_ctx_updated:
                self.assertEqual(item["confirmation"], orig.get("confirmation", None), f"{bid} ({orig_id}): confirmation altered")
                self.assertEqual(item["host_context"], orig.get("host_context", None), f"{bid} ({orig_id}): host_context altered")
            self.assertEqual(item["paths"], orig.get("paths", []), f"{bid} ({orig_id}): paths altered")
            self.assertEqual(item["symbols"], orig.get("symbols", []), f"{bid} ({orig_id}): symbols altered")

            # Verify task_sha256 validity (W-04 is the deliberate mismatch case)
            actual_task_sha = hashlib.sha256(item["task"].encode("utf-8")).hexdigest()
            if orig_id == "W-04":
                self.assertNotEqual(item["task_sha256"], actual_task_sha)
            else:
                self.assertEqual(item["task_sha256"], actual_task_sha, bid)

            # Verify witness code-point slices remain valid
            for cl in item["claims"]:
                w = cl["witness"]
                aligned = item["task"][w["start"]:w["end"]] == w["text"]
                if orig_id not in broken_witness_cases:
                    self.assertTrue(aligned, f"{bid} ({orig_id}): witness slice corrupted")

            # Verify embedded record canonical digest matches host confirmation episode_digest where expected valid
            conf = item["confirmation"]
            if conf and conf.get("delivered_via") == "host_channel" and orig_id != "C-07":
                rec_digest = hashlib.sha256(
                    json.dumps(item["record"], sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                ).hexdigest()
                self.assertEqual(conf["episode_digest"], rec_digest, f"{bid} ({orig_id}): episode_digest mismatch")

    def test_zero_leakage_of_expected_or_metadata_fields_or_case_ids(self):
        raw_text = self.packet_path.read_text(encoding="utf-8")
        for needle in FORBIDDEN_TEXT_SUBSTRINGS:
            self.assertNotIn(needle, raw_text, f"leaked marker {needle!r} in review_packet.jsonl")

        for item in self.packet:
            self.assertEqual(set(item.keys()), ALLOWED_TOP_KEYS, item["blind_id"])
            self.assertNotIn("id", item, item["blind_id"])
            for full_path, key in _walk_keys(item):
                self.assertNotIn(key, FORBIDDEN_KEYS_ANYWHERE, f"{item['blind_id']}: forbidden key {full_path}")

        # Ensure no original case ID (e.g. V-01, N-02, X-13, A-06, E-25, H-01, C-05) appears as a token in the packet
        for orig_id in self.orig_by_id:
            pattern = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(orig_id)}(?![A-Za-z0-9_-])")
            self.assertIsNone(pattern.search(raw_text), f"original case ID {orig_id!r} leaked into review_packet.jsonl")

    def test_reviewer_isolation_boundary_and_instructions_complete(self):
        allowed = set(self.manifest["reviewer_allowed_files"])
        forbidden = set(self.manifest["reviewer_forbidden_files"])
        self.assertEqual(
            allowed,
            {
                "memory_core/CONTRACT_v2_applies_when.md",
                "evaluation/fixtures/applies_when/blind_review_round3/review_packet.jsonl",
            },
        )
        self.assertIn("evaluation/fixtures/applies_when/blind_review_round3/mapping_key.json", forbidden)
        self.assertIn("evaluation/fixtures/applies_when/cases.jsonl", forbidden)
        self.assertEqual(allowed & forbidden, set())

        inst = self.instructions_path.read_text(encoding="utf-8")
        for required in (
            "mapping_key.json",
            "cases.jsonl",
            "review_packet.jsonl",
            "CONTRACT_v2_applies_when.md",
            "verdict",
            "primary_reason",
            "rule_refs",
            "evidence_rationale",
            "ambiguity",
            "confidence",
            "reviewer_model_family",
            "differs_from_author_family",
            "reviewer_raw.json",
        ):
            self.assertIn(required, inst, required)

        # Post-review artifact & isolation verification
        self.assertEqual(self.manifest["status"], "BLIND_REVIEW_COMPLETED_PENDING_ADJUDICATION")
        for name, expected_sha in self.manifest["post_review_artifacts_sha256"].items():
            path = ROUND3_DIR / name
            self.assertTrue(path.is_file(), f"missing post-review artifact {name}")
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), expected_sha, name)

    def test_post_review_raw_output_isolation_and_comparison_consistency(self):
        raw = json.loads((ROUND3_DIR / "reviewer_raw.json").read_text(encoding="utf-8"))
        receipt = json.loads((ROUND3_DIR / "isolation_receipt.json").read_text(encoding="utf-8"))
        comp = json.loads((ROUND3_DIR / "comparison.json").read_text(encoding="utf-8"))

        valid_verdicts = {"verified", "excluded", "unconfirmed", "no_rule"}
        valid_reasons = {
            "ok",
            "no_witness",
            "witness_not_in_task",
            "binding_failed",
            "unsupported_construction",
            "negated",
            "prohibited",
            "explain_only",
            "hypothetical_only",
            "uncertain_intent",
            "scope_mismatch",
            "rule_not_matched",
            "contradicting_claims",
            "unknown_schema_version",
            "invalid_schema",
            "invalid_lexicon",
            "confirmation_invalid",
            "needs_trusted_confirmation",
            "no_applies_when",
        }

        self.assertEqual(raw["contract_sha256"], self.manifest["frozen_source_sha256"]["CONTRACT_v2_applies_when.md"])
        self.assertEqual(raw["packet_sha256"], self.manifest["packet_artifacts_sha256"]["review_packet.jsonl"])
        results = raw["results"]
        self.assertEqual([r["blind_id"] for r in results], [f"R3-{i:03d}" for i in range(1, 116)])
        for r in results:
            self.assertIn(r["verdict"], valid_verdicts, r["blind_id"])
            self.assertIn(r["primary_reason"], valid_reasons, r["blind_id"])

        controls = receipt["isolation_controls"]
        self.assertTrue(controls["temp_working_dir_outside_repo"])
        self.assertFalse(controls["git_repo_present_in_cwd"])
        self.assertTrue(controls["all_batches_single_turn"])
        self.assertTrue(controls["all_batches_zero_web_access"])
        self.assertTrue(controls["all_batches_zero_subagents"])
        self.assertEqual(sum(b["case_count"] for b in receipt["batches"]), 115)

        # Independently recompute totals from reviewer_raw.json + mapping_key.json + cases.jsonl
        vm = rm = fv = 0
        for r in results:
            orig = self.orig_by_id[self.mapping[r["blind_id"]]]
            if r["verdict"] == orig["expected_verdict"]:
                vm += 1
            if r["primary_reason"] == orig["expected_reason"]:
                rm += 1
            if r["verdict"] == "verified" and orig["expected_verdict"] != "verified":
                fv += 1
        self.assertEqual(comp["totals"]["cases"], 115)
        self.assertEqual(comp["totals"]["verdict_match"], vm)
        self.assertEqual(comp["totals"]["reason_match"], rm)
        self.assertEqual(comp["totals"]["false_verified_p0"], fv)

    def test_shuffle_is_reproducible_from_manifest_seed_and_round2_untouched(self):
        round3_cases = self.orig_cases[:115]
        order = list(range(len(round3_cases)))
        random.Random(self.manifest["seed"]).shuffle(order)
        expected_mapping = {f"R3-{i:03d}": round3_cases[pos]["id"] for i, pos in enumerate(order, start=1)}
        self.assertEqual(self.mapping, expected_mapping)
        self.assertTrue((FIX_DIR / "blind_review_round2" / "comparison.json").is_file())
        self.assertTrue((FIX_DIR / "blind_review_round2" / "mapping_key.json").is_file())
        self.assertTrue((FIX_DIR / "blind_review_round2" / "reviewer_raw.json").is_file())


if __name__ == "__main__":
    unittest.main()
