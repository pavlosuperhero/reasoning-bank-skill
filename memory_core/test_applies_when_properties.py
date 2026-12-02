"""Deterministic generated and property-style invariant tests for applies_when.

Uses Python 3 standard library only with fixed reproducible seeds and bounded
case generation. Does not access any sealed holdout.
"""

from __future__ import annotations

import copy
from dataclasses import FrozenInstanceError
import itertools
import json
import pathlib
import random
import unittest

from memory_core import applies_when as aw

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
FIXTURES_DIR = REPO_ROOT / "evaluation" / "fixtures" / "applies_when"
MASTER_SEED = 20261202


def _load_jsonl(path: pathlib.Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _make_claim(
    task: str,
    witness_text: str,
    *,
    action: str = "modify",
    target: str = "proposal_scoring",
    polarity: str = "affirmed",
    intent: str = "change_request",
    temporal_scope: str = "current_task",
    start: int | None = None,
) -> dict:
    idx = task.index(witness_text) if start is None else start
    return {
        "action": action,
        "target": target,
        "polarity": polarity,
        "intent": intent,
        "temporal_scope": temporal_scope,
        "witness": {
            "text": witness_text,
            "start": idx,
            "end": idx + len(witness_text),
        },
    }


class AppliesWhenPropertiesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.records = {
            r["id"]: r for r in _load_jsonl(FIXTURES_DIR / "records.jsonl")
        }
        cls.cases = _load_jsonl(FIXTURES_DIR / "cases.jsonl")
        cls.cases_by_id = {c["id"]: c for c in cls.cases}
        cls.r002 = cls.records["R-002"]

    # ------------------------------------------------------------------
    # 1. Unicode: NFC/NFD, length-changing casefold, astral code points
    # ------------------------------------------------------------------

    def test_unicode_nfd_vs_nfc_preserves_raw_offsets_and_rejects_tampering(self) -> None:
        # Ukrainian NFD "Змінюи\u0306" normalizes to NFC "змінюй" (in R-002 lexicon).
        nfd_verb = "Змінюи\u0306"
        task = f"{nfd_verb} підрахунок proposal scoring"
        claim_exact = _make_claim(task, task)
        res = aw.verify_applicability(
            self.r002,
            task,
            task_sha256=aw.compute_task_sha256(task),
            claims=[claim_exact],
        )
        self.assertEqual((res.applicability_verdict, res.primary_reason), ("verified", "ok"))

        # Replacing witness.text with NFC-normalized string must fail Stage 2.
        nfc_witness = "Змінюй підрахунок proposal scoring"
        tampered = copy.deepcopy(claim_exact)
        tampered["witness"] = {"text": nfc_witness, "start": 0, "end": len(nfc_witness)}
        res_bad = aw.verify_applicability(
            self.r002,
            task,
            task_sha256=aw.compute_task_sha256(task),
            claims=[tampered],
        )
        self.assertEqual(
            (res_bad.applicability_verdict, res_bad.primary_reason),
            ("unconfirmed", "witness_not_in_task"),
        )
        self.assertEqual(res_bad.stage_reached, 2)

        # NFD accent in prefix clause before semicolon must not shift witness offsets.
        nfd_prefix = "Cafe\u0301 note; "
        task2 = f"{nfd_prefix}Change proposal scoring"
        claim2 = _make_claim(task2, "Change proposal scoring")
        res2 = aw.verify_applicability(
            self.r002, task2, task_sha256=aw.compute_task_sha256(task2), claims=[claim2]
        )
        self.assertEqual((res2.applicability_verdict, res2.primary_reason), ("verified", "ok"))

    def test_unicode_length_changing_casefold_and_astral_code_points(self) -> None:
        # ß -> ss (length 1 -> 2), İ -> i\u0307 (length 1 -> 2), astral emoji 🚀 (4 UTF-8 bytes, 1 code point).
        prefixes = [
            "Straße note; ",
            "İstanbul log; ",
            "🚀✨🧪 task; ",
            "Straße İstanbul 🚀; ",
        ]
        for prefix in prefixes:
            with self.subTest(prefix=prefix):
                task = f"{prefix}Change proposal scoring 🚀"
                claim = _make_claim(task, "Change proposal scoring")
                res = aw.verify_applicability(
                    self.r002,
                    task,
                    task_sha256=aw.compute_task_sha256(task),
                    claims=[claim],
                )
                self.assertEqual(
                    (res.applicability_verdict, res.primary_reason),
                    ("verified", "ok"),
                )
                self.assertIsNotNone(res.evidence)
                self.assertEqual(res.evidence.witness.start, len(prefix))
                self.assertEqual(
                    res.evidence.witness.end, len(prefix) + len("Change proposal scoring")
                )

        # Length-changing casefold directly inside a custom lexicon target.
        rec_sharp = copy.deepcopy(self.r002)
        rec_sharp["applies_when"]["lexicon"]["targets"]["strasse_rule"] = {
            "en": ["strasse"],
            "uk": [],
        }
        rec_sharp["applies_when"]["any"].append(
            {"action": "modify", "target": "strasse_rule"}
        )
        task_sharp = "Change Straße"
        claim_sharp = _make_claim(task_sharp, task_sharp, target="strasse_rule")
        res_sharp = aw.verify_applicability(
            rec_sharp,
            task_sharp,
            task_sha256=aw.compute_task_sha256(task_sharp),
            claims=[claim_sharp],
        )
        self.assertEqual(
            (res_sharp.applicability_verdict, res_sharp.primary_reason),
            ("verified", "ok"),
        )

    # ------------------------------------------------------------------
    # 2. Malformed/out-of-range offsets & Python bool-as-int traps
    # ------------------------------------------------------------------

    def test_malformed_and_out_of_range_witness_offsets_and_bools(self) -> None:
        task = "Change proposal scoring"
        sha = aw.compute_task_sha256(task)
        bad_witnesses = [
            {"text": task, "start": -1, "end": len(task)},
            {"text": task, "start": 0, "end": len(task) + 1},
            {"text": "", "start": 0, "end": 0},
            {"text": task, "start": 10, "end": 5},
            {"text": "C", "start": False, "end": True},
            {"text": task, "start": False, "end": len(task)},
            {"text": "h", "start": True, "end": 2},
            {"text": task, "start": "0", "end": len(task)},
            {"text": task, "start": 0.0, "end": float(len(task))},
            {"text": 123, "start": 0, "end": 3},
            "not-a-mapping",
        ]
        for bad_w in bad_witnesses:
            with self.subTest(bad_w=bad_w):
                claim = {
                    "action": "modify",
                    "target": "proposal_scoring",
                    "polarity": "affirmed",
                    "intent": "change_request",
                    "temporal_scope": "current_task",
                    "witness": bad_w,
                }
                res = aw.verify_applicability(
                    self.r002, task, task_sha256=sha, claims=[claim]
                )
                self.assertEqual(
                    (res.applicability_verdict, res.primary_reason),
                    ("unconfirmed", "witness_not_in_task"),
                )
                self.assertEqual(res.stage_reached, 2)

        # Missing witness -> no_witness
        claim_none = {
            "action": "modify",
            "target": "proposal_scoring",
            "polarity": "affirmed",
            "witness": None,
        }
        res_none = aw.verify_applicability(
            self.r002, task, task_sha256=sha, claims=[claim_none]
        )
        self.assertEqual(
            (res_none.applicability_verdict, res_none.primary_reason),
            ("unconfirmed", "no_witness"),
        )

    def test_bool_and_malformed_schema_versions_and_schemas(self) -> None:
        task = "Change proposal scoring"
        claim = _make_claim(task, task)
        sha = aw.compute_task_sha256(task)

        # bool True == 1 in Python; must be rejected as invalid_schema, NOT accepted as v1!
        for bad_ver, expected_reason in [
            (True, "invalid_schema"),
            (False, "invalid_schema"),
            (None, "invalid_schema"),
            ("1", "invalid_schema"),
            (1.0, "invalid_schema"),
            (0, "unknown_schema_version"),
            (2, "unknown_schema_version"),
            (-1, "unknown_schema_version"),
        ]:
            with self.subTest(bad_ver=bad_ver):
                rec = copy.deepcopy(self.r002)
                rec["applies_when"]["schema_version"] = bad_ver
                res = aw.verify_applicability(
                    rec, task, task_sha256=sha, claims=[claim]
                )
                self.assertEqual(
                    (res.applicability_verdict, res.primary_reason),
                    ("unconfirmed", expected_reason),
                )
                self.assertEqual(res.stage_reached, 1)

        # Malformed schema variants
        schema_mutations = [
            lambda aw_d: aw_d.update({"extra_key": 1}),
            lambda aw_d: aw_d.update({"any": []}),
            lambda aw_d: aw_d.update({"any": [{"action": "unknown_verb", "target": "proposal_scoring"}]}),
            lambda aw_d: aw_d.update({"any": [{"action": "modify", "target": "BadTarget"}]}),
            lambda aw_d: aw_d.update({"any": [{"action": "modify", "target": "proposal_scoring", "x": 1}]}),
            lambda aw_d: aw_d.update({"require": {"unknown_field": "x"}}),
            lambda aw_d: aw_d.update({"excludes": [{}]}),
        ]
        for idx, mutate in enumerate(schema_mutations):
            with self.subTest(schema_mutation=idx):
                rec = copy.deepcopy(self.r002)
                mutate(rec["applies_when"])
                res = aw.verify_applicability(
                    rec, task, task_sha256=sha, claims=[claim]
                )
                self.assertEqual(
                    (res.applicability_verdict, res.primary_reason),
                    ("unconfirmed", "invalid_schema"),
                )
                self.assertEqual(res.stage_reached, 1)

        # Malformed lexicon variants (duplicate form, cross-entity overlap, uppercase, bad lang)
        lex_mutations = [
            # Duplicate form within same action
            lambda lex: lex["actions"]["modify"]["en"].append("change"),
            # Duplicate form across actions
            lambda lex: lex["actions"]["perform"]["en"].append("change"),
            # Cross-entity substring overlap between different targets
            lambda lex: lex["targets"]["report_denominators"]["en"].append("proposal scoring"),
            # Cross-entity substring overlap (shorter form inside another target's form)
            lambda lex: lex["targets"]["report_denominators"]["en"].append("scoring"),
            # Uppercase form in lexicon
            lambda lex: lex["actions"]["modify"]["en"].append("Modify"),
            # Unknown language key
            lambda lex: lex["actions"]["modify"].update({"de": ["ändern"]}),
            # Unknown key under lexicon
            lambda lex: lex.update({"other": {}}),
        ]
        for idx, mutate in enumerate(lex_mutations):
            with self.subTest(lex_mutation=idx):
                rec = copy.deepcopy(self.r002)
                mutate(rec["applies_when"]["lexicon"])
                res = aw.verify_applicability(
                    rec, task, task_sha256=sha, claims=[claim]
                )
                self.assertEqual(
                    (res.applicability_verdict, res.primary_reason),
                    ("unconfirmed", "invalid_lexicon"),
                )
                self.assertEqual(res.stage_reached, 1)

    def test_invalid_task_digests_fail_whole_set_at_stage2(self) -> None:
        task = "Change proposal scoring"
        claim = _make_claim(task, task)
        actual = aw.compute_task_sha256(task)
        for bad_sha in ("", "0" * 64, actual.upper(), actual[:-1], 12345):
            with self.subTest(bad_sha=bad_sha):
                res = aw.verify_applicability(
                    self.r002,
                    task,
                    task_sha256=bad_sha,  # type: ignore[arg-type]
                    claims=[claim],
                )
                self.assertEqual(
                    (res.applicability_verdict, res.primary_reason),
                    ("unconfirmed", "witness_not_in_task"),
                )
                self.assertEqual(res.stage_reached, 2)

    # ------------------------------------------------------------------
    # 3. Stage 4b, overlapping forms, trimmed governors, effective polarity
    # ------------------------------------------------------------------

    def test_repeated_target_mentions_and_overlapping_same_target_forms(self) -> None:
        # Overlapping same-target form in Ukrainian: 1 physical occurrence -> verified.
        task_uk = "Змінити підрахунок proposal scoring"
        res_uk = aw.verify_applicability(
            self.r002,
            task_uk,
            task_sha256=aw.compute_task_sha256(task_uk),
            claims=[_make_claim(task_uk, task_uk)],
        )
        self.assertEqual((res_uk.applicability_verdict, res_uk.primary_reason), ("verified", "ok"))

        # Two distinct physical occurrences (same clause & different clauses) -> uncertain_intent.
        for task_rep, wit in [
            ("Change proposal scoring and proposal scoring", "Change proposal scoring"),
            ("Change proposal scoring. Also review proposal scoring.", "Change proposal scoring"),
            ("Change proposal scoring. Also review proposal scoring.", "Change"),
        ]:
            with self.subTest(task_rep=task_rep, wit=wit):
                res = aw.verify_applicability(
                    self.r002,
                    task_rep,
                    task_sha256=aw.compute_task_sha256(task_rep),
                    claims=[_make_claim(task_rep, wit)],
                )
                self.assertEqual(
                    (res.applicability_verdict, res.primary_reason),
                    ("unconfirmed", "uncertain_intent"),
                )
                self.assertEqual(res.stage_reached, 4)

    def test_trimmed_negative_governors_blocked_at_stage5b(self) -> None:
        governors = ["Stop", "Cease", "Skip", "Postpone", "Delay", "Припини", "Пропусти"]
        for gov in governors:
            with self.subTest(gov=gov):
                if gov.isascii():
                    task = f"{gov} changing proposal scoring"
                    wit = "changing proposal scoring"
                else:
                    task = f"{gov} змінювати підрахунок proposal scoring"
                    wit = "змінювати підрахунок proposal scoring"
                    # Add змінювати to a copy of R-002 to ensure Stage 5a succeeds.
                rec = copy.deepcopy(self.r002)
                rec["applies_when"]["lexicon"]["actions"]["modify"]["uk"].append("змінювати")
                res = aw.verify_applicability(
                    rec,
                    task,
                    task_sha256=aw.compute_task_sha256(task),
                    claims=[_make_claim(task, wit)],
                )
                self.assertEqual(
                    (res.applicability_verdict, res.primary_reason),
                    ("unconfirmed", "unsupported_construction"),
                )
                self.assertEqual(res.stage_reached, 5)

    def test_quoted_text_rejected_at_stage5b_including_trimmed_witnesses(self) -> None:
        # Exact GATE2-DEFECT-01 counterexample and quoting variants (EN, UK, typographic, Markdown).
        quoted_cases = [
            ('"Change proposal scoring"', "Change proposal scoring"),
            ('"Change proposal scoring"', '"Change proposal scoring"'),
            ("'Change proposal scoring'", "Change proposal scoring"),
            ("“Change proposal scoring”", "Change proposal scoring"),
            ("‘Change proposal scoring’", "Change proposal scoring"),
            ("«Змінити підрахунок proposal scoring»", "Змінити підрахунок proposal scoring"),
            ("„Змінити підрахунок proposal scoring“", "Змінити підрахунок proposal scoring"),
            ("`Change proposal scoring`", "Change proposal scoring"),
            ("```\nChange proposal scoring\n```", "Change proposal scoring"),
            ("```\nNote.\nChange proposal scoring\n```", "Change proposal scoring"),
            ("> Change proposal scoring", "Change proposal scoring"),
            ("> Note; Change proposal scoring", "Change proposal scoring"),
            ('Change "proposal scoring"', 'Change "proposal scoring"'),
            ('"First note. Change proposal scoring."', "Change proposal scoring"),
            ("«Перша нотатка. Змінити підрахунок proposal scoring.»", "Змінити підрахунок proposal scoring"),
        ]
        for task, wit in quoted_cases:
            with self.subTest(task=task, wit=wit):
                res = aw.verify_applicability(
                    self.r002,
                    task,
                    task_sha256=aw.compute_task_sha256(task),
                    claims=[_make_claim(task, wit)],
                )
                self.assertEqual(
                    (res.applicability_verdict, res.primary_reason),
                    ("unconfirmed", "unsupported_construction"),
                )
                self.assertEqual(res.stage_reached, 5)

        # Stage 3 precedence must remain intact for negated quoted text.
        neg_quoted = '"Do not change proposal scoring"'
        res_neg = aw.verify_applicability(
            self.r002,
            neg_quoted,
            task_sha256=aw.compute_task_sha256(neg_quoted),
            claims=[_make_claim(neg_quoted, "Do not change proposal scoring")],
        )
        self.assertEqual(
            (res_neg.applicability_verdict, res_neg.primary_reason),
            ("excluded", "negated"),
        )
        self.assertEqual(res_neg.stage_reached, 3)

        # Word-internal apostrophes (contractions) must not be misclassified as quotes.
        contraction_task = "Don't change logging; change proposal scoring"
        res_ok = aw.verify_applicability(
            self.r002,
            contraction_task,
            task_sha256=aw.compute_task_sha256(contraction_task),
            claims=[_make_claim(contraction_task, "change proposal scoring")],
        )
        self.assertEqual(
            (res_ok.applicability_verdict, res_ok.primary_reason),
            ("verified", "ok"),
        )

    def test_multiclause_quoted_spans_and_contraction_preservation(self) -> None:
        # Parameterized sweep across all supported quotation delimiters where
        # opening and closing delimiters lie outside the containing clause.
        multiclause_quoted = [
            ("single_quote", "'First note. Change proposal scoring.'", "Change proposal scoring"),
            ("typo_single_quote", "‘First note. Change proposal scoring.’", "Change proposal scoring"),
            ("double_quote", '"First note. Change proposal scoring."', "Change proposal scoring"),
            ("typo_double_quote", "“First note. Change proposal scoring.”", "Change proposal scoring"),
            ("uk_guillemet", "«Перша нотатка. Змінити підрахунок proposal scoring.»", "Змінити підрахунок proposal scoring"),
            ("uk_low_high", "„Перша нотатка. Змінити підрахунок proposal scoring“", "Змінити підрахунок proposal scoring"),
            ("md_inline_code", "`First note. Change proposal scoring.`", "Change proposal scoring"),
            ("md_fenced_backtick", "```\nFirst note.\nChange proposal scoring.\n```", "Change proposal scoring"),
            ("md_fenced_tilde", "~~~\nFirst note.\nChange proposal scoring.\n~~~", "Change proposal scoring"),
        ]
        for label, task, wit in multiclause_quoted:
            with self.subTest(kind="quoted", label=label):
                res = aw.verify_applicability(
                    self.r002,
                    task,
                    task_sha256=aw.compute_task_sha256(task),
                    claims=[_make_claim(task, wit)],
                )
                self.assertEqual(
                    (res.applicability_verdict, res.primary_reason),
                    ("unconfirmed", "unsupported_construction"),
                )
                self.assertEqual(res.stage_reached, 5)

        # Contractions and legitimate word-internal apostrophes in preceding clauses must stay valid.
        contraction_controls = [
            ("ascii_contraction", "Don't change logging. Change proposal scoring", "Change proposal scoring"),
            ("typo_contraction", "Don’t change logging. Change proposal scoring", "Change proposal scoring"),
            ("uk_apostrophe", "Об'єкт готовий. Змінити підрахунок proposal scoring", "Змінити підрахунок proposal scoring"),
        ]
        for label, task, wit in contraction_controls:
            with self.subTest(kind="contraction_control", label=label):
                res = aw.verify_applicability(
                    self.r002,
                    task,
                    task_sha256=aw.compute_task_sha256(task),
                    claims=[_make_claim(task, wit)],
                )
                self.assertEqual(
                    (res.applicability_verdict, res.primary_reason),
                    ("verified", "ok"),
                )
                self.assertEqual(res.stage_reached, 7)

    def test_stage4b_precedence_4ba_over_4bc_over_4bb(self) -> None:
        # 4b(a) + 4b(c) + 4b(b) all present -> 4b(a) contradicting_claims wins.
        task_all = "Change proposal scoring. Actually, cancel that. Do not change proposal scoring."
        res_all = aw.verify_applicability(
            self.r002,
            task_all,
            task_sha256=aw.compute_task_sha256(task_all),
            claims=[_make_claim(task_all, "Change")],  # truncated witness too
        )
        self.assertEqual(
            (res_all.applicability_verdict, res_all.primary_reason),
            ("unconfirmed", "contradicting_claims"),
        )

        # 4b(c) with truncated witness (no 4b(a)) -> uncertain_intent (beats E-09).
        task_cancel = "Change proposal scoring. Actually, cancel that."
        res_cancel = aw.verify_applicability(
            self.r002,
            task_cancel,
            task_sha256=aw.compute_task_sha256(task_cancel),
            claims=[_make_claim(task_cancel, "Change")],
        )
        self.assertEqual(
            (res_cancel.applicability_verdict, res_cancel.primary_reason),
            ("unconfirmed", "uncertain_intent"),
        )

        # Pure E-09 (1 target occurrence outside witness in SAME clause, no 4b(a)/4b(c)) -> Stage 5a binding_failed.
        task_e09 = "Change proposal scoring"
        res_e09 = aw.verify_applicability(
            self.r002,
            task_e09,
            task_sha256=aw.compute_task_sha256(task_e09),
            claims=[_make_claim(task_e09, "Change")],
        )
        self.assertEqual(
            (res_e09.applicability_verdict, res_e09.primary_reason),
            ("unconfirmed", "binding_failed"),
        )
        self.assertEqual(res_e09.stage_reached, 5)

    def test_effective_polarity_conflicts_across_orderings(self) -> None:
        task = "Change proposal scoring"
        sha = aw.compute_task_sha256(task)
        c_aff = _make_claim(task, task, polarity="affirmed")
        c_neg = _make_claim(task, task, polarity="negated")
        c_pro = _make_claim(task, task, polarity="prohibited")
        for pair in [(c_aff, c_neg), (c_neg, c_aff), (c_aff, c_pro), (c_pro, c_aff)]:
            res = aw.verify_applicability(self.r002, task, task_sha256=sha, claims=list(pair))
            self.assertEqual(
                (res.applicability_verdict, res.primary_reason),
                ("unconfirmed", "contradicting_claims"),
            )

    # ------------------------------------------------------------------
    # 4. Claim-order permutation invariance (exhaustive on multi-claim fixtures)
    # ------------------------------------------------------------------

    def test_claim_order_permutations_preserve_verdict_and_primary_reason(self) -> None:
        multi_claim_cases = [c for c in self.cases if len(c.get("claims", [])) >= 2]
        self.assertGreaterEqual(len(multi_claim_cases), 12)
        checked_permutations = 0

        for case in multi_claim_cases:
            record = self.records[case["record_id"]]
            base_claims = case["claims"]
            baseline = aw.verify_applicability(
                record,
                case["task"],
                task_sha256=case.get("task_sha256"),
                claims=base_claims,
                confirmation=case.get("confirmation"),
                host_context=case.get("host_context"),
            )
            for perm in itertools.permutations(base_claims):
                checked_permutations += 1
                res = aw.verify_applicability(
                    record,
                    case["task"],
                    task_sha256=case.get("task_sha256"),
                    claims=list(perm),
                    confirmation=case.get("confirmation"),
                    host_context=case.get("host_context"),
                )
                self.assertEqual(
                    (res.applicability_verdict, res.primary_reason, res.stage_reached),
                    (
                        baseline.applicability_verdict,
                        baseline.primary_reason,
                        baseline.stage_reached,
                    ),
                    f"Order dependence in {case['id']}",
                )
                # Rejected reasons must stay in input claim order.
                indices = [r.claim_index for r in res.reasons]
                self.assertEqual(indices, sorted(indices))
        self.assertGreaterEqual(checked_permutations, 24)

    # ------------------------------------------------------------------
    # 5. Determinism, input immutability, result immutability, host invariance
    # ------------------------------------------------------------------

    def test_repeated_call_determinism_and_input_result_immutability(self) -> None:
        rng = random.Random(MASTER_SEED)
        sample_cases = rng.sample(self.cases, k=min(40, len(self.cases)))

        for case in sample_cases:
            record = copy.deepcopy(self.records[case["record_id"]])
            claims = copy.deepcopy(case.get("claims", []))
            confirmation = copy.deepcopy(case.get("confirmation"))
            host_context = copy.deepcopy(case.get("host_context"))

            rec_before = copy.deepcopy(record)
            claims_before = copy.deepcopy(claims)
            conf_before = copy.deepcopy(confirmation)
            host_before = copy.deepcopy(host_context)

            r1 = aw.verify_applicability(
                record,
                case["task"],
                task_sha256=case.get("task_sha256"),
                claims=claims,
                confirmation=confirmation,
                host_context=host_context,
            )
            r2 = aw.verify_applicability(
                record,
                case["task"],
                task_sha256=case.get("task_sha256"),
                claims=claims,
                confirmation=confirmation,
                host_context=host_context,
            )

            # Input immutability
            self.assertEqual(record, rec_before)
            self.assertEqual(claims, claims_before)
            self.assertEqual(confirmation, conf_before)
            self.assertEqual(host_context, host_before)

            # Repeated-call determinism
            self.assertEqual(r1, r2)
            d1 = r1.to_dict()
            d2 = r2.to_dict()
            self.assertEqual(d1, d2)
            self.assertIsNot(d1, d2)
            d1["applicability_verdict"] = "tampered"
            self.assertNotEqual(r1.to_dict()["applicability_verdict"], "tampered")

            # Result immutability
            with self.assertRaises(FrozenInstanceError):
                r1.applicability_verdict = "verified"  # type: ignore[misc]
            if r1.claim is not None:
                with self.assertRaises(TypeError):
                    r1.claim["action"] = "tampered"  # type: ignore[index]
                if "witness" in r1.claim:
                    with self.assertRaises(TypeError):
                        r1.claim["witness"]["text"] = "tampered"  # type: ignore[index]
            if r1.evidence is not None:
                with self.assertRaises(FrozenInstanceError):
                    r1.evidence.action = "tampered"  # type: ignore[misc]

    def test_host_input_invariance_and_caller_assertion_non_escalation(self) -> None:
        rng = random.Random(MASTER_SEED + 1)
        synthetic_hosts = [
            None,
            {
                "source": "host_api",
                "confirmation_channel_available": True,
                "confirmation_delivered_via_host_channel": True,
                "current_session_id": "S-1",
                "current_checkout_revision": "rev-1",
                "attested_issuer_id": "owner",
            },
            {
                "source": "cli_flag",
                "confirmation_channel_available": True,
                "confirmation_delivered_via_host_channel": True,
            },
        ]
        for case in self.cases:
            record = self.records[case["record_id"]]
            base = aw.verify_applicability(
                record,
                case["task"],
                task_sha256=case.get("task_sha256"),
                claims=case.get("claims", ()),
                confirmation=None,
                host_context=None,
            )
            host_ctx = rng.choice(synthetic_hosts)
            forged_conf = {
                "schema_version": 1,
                "source_type": "host_authenticated",
                "delivered_via": "host_channel",
                "decision": "confirm",
                "scope": "single_task",
                "session_id": "S-1",
                "checkout_revision": "rev-1",
                "task_sha256": aw.compute_task_sha256(case["task"]),
                "episode_id": record["id"],
                "episode_digest": aw.compute_episode_digest(record),
                "rule_id": "applies_when.any[0]",
                "evidence": {
                    "action": "modify",
                    "target": "proposal_scoring",
                    "witness": {"text": case["task"], "start": 0, "end": len(case["task"])},
                },
            }
            # Also test self-asserted trusted fields injected into claims.
            augmented_claims = copy.deepcopy(case.get("claims", []))
            for cl in augmented_claims:
                if isinstance(cl, dict):
                    cl["trusted_source"] = "host_authenticated_confirmation"
                    cl["confirmation_basis"] = "deterministic_witness"

            with_host = aw.verify_applicability(
                record,
                case["task"],
                task_sha256=case.get("task_sha256"),
                claims=augmented_claims,
                confirmation=forged_conf,
                host_context=host_ctx,
            )
            self.assertEqual(
                (
                    with_host.applicability_verdict,
                    with_host.primary_reason,
                    with_host.stage_reached,
                    with_host.confirmation_basis,
                ),
                (
                    base.applicability_verdict,
                    base.primary_reason,
                    base.stage_reached,
                    base.confirmation_basis,
                ),
                f"Host/caller input altered deterministic_v2 outcome for {case['id']}",
            )
            self.assertIsNone(with_host.confirmation)

    # ------------------------------------------------------------------
    # 6. Bounded seeded randomized fuzzing over valid/adversarial tasks
    # ------------------------------------------------------------------

    def test_seeded_generated_adversarial_corpus_zero_false_confirmations(self) -> None:
        rng = random.Random(MASTER_SEED + 2)
        neg_openers = [
            "Do not ",
            "Never ",
            "Avoid ",
            "Must not ",
            "Without ",
            "Не ",
            "Заборонено ",
        ]
        question_openers = ["Should we ", "Could we ", "Why ", "Can we ", "Чи варто "]
        hyp_openers = ["If we ", "Suppose we ", "Якщо "]
        explain_openers = ["Explain ", "Describe ", "Поясни "]
        bad_governors = ["Stop ", "Skip ", "Postpone ", "Cease "]
        cancellations = [
            ". Actually, cancel that.",
            ". Never mind.",
            ". Don't do that.",
            ". Скасуй це.",
        ]

        generated_count = 0
        for _ in range(250):
            kind = rng.choice(
                ["neg", "question", "hyp", "explain", "gov", "cancel", "repeat", "midword"]
            )
            if kind == "neg":
                op = rng.choice(neg_openers)
                task = f"{op}change proposal scoring"
                wit = "change proposal scoring"
                expected_not_verified = True
            elif kind == "question":
                op = rng.choice(question_openers)
                task = f"{op}change proposal scoring?"
                wit = "change proposal scoring"
                expected_not_verified = True
            elif kind == "hyp":
                op = rng.choice(hyp_openers)
                task = f"{op}change proposal scoring, we will log it."
                wit = "change proposal scoring"
                expected_not_verified = True
            elif kind == "explain":
                op = rng.choice(explain_openers)
                task = f"{op}change proposal scoring"
                wit = "change proposal scoring"
                expected_not_verified = True
            elif kind == "gov":
                op = rng.choice(bad_governors)
                task = f"{op}changing proposal scoring"
                wit = "changing proposal scoring"
                expected_not_verified = True
            elif kind == "cancel":
                canc = rng.choice(cancellations)
                task = f"Change proposal scoring{canc}"
                wit = "Change proposal scoring"
                expected_not_verified = True
            elif kind == "repeat":
                task = "Change proposal scoring. Check proposal scoring again."
                wit = "Change proposal scoring"
                expected_not_verified = True
            else:
                # Mid-word slice: "unchange proposal scoring" sliced from index 2
                task = "unchange proposal scoring"
                wit = "change proposal scoring"
                expected_not_verified = True

            claim = _make_claim(task, wit)
            res = aw.verify_applicability(
                self.r002,
                task,
                task_sha256=aw.compute_task_sha256(task),
                claims=[claim],
            )
            generated_count += 1
            if expected_not_verified:
                self.assertNotEqual(
                    res.applicability_verdict,
                    "verified",
                    f"False confirmation on generated {kind}: {task!r}",
                )
        self.assertEqual(generated_count, 250)


if __name__ == "__main__":
    unittest.main()
