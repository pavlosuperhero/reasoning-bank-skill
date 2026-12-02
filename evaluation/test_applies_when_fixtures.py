"""Structural integrity of the v2 `applies_when` fixtures. Data checks only: no matcher exists yet.

These tests keep the fixtures usable as a neutral acceptance suite: every case is well formed,
every invariant of CONTRACT_v2_applies_when.md is exercised, owner-reported failures cannot be
deleted, and witnesses are internally consistent so any future verifier is judged on the same data.
"""
import hashlib
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "evaluation" / "fixtures" / "applies_when"
SPEC = ROOT / "memory_core" / "CONTRACT_v2_applies_when.md"

ACTIONS = {"modify", "perform", "design", "plan", "measure", "interpret", "diagnose", "pin", "resume", "compare", "expand"}
POLARITY = {"affirmed", "negated", "prohibited", "uncertain"}
INTENT = {"change_request", "explain_only", "hypothetical_only", "historical_inquiry", "diagnosis_of_observed_outcome", "unknown"}
TEMPORAL = {"current_task", "historical", "unknown"}
VERDICTS = {"verified", "unconfirmed", "no_rule", "excluded"}
RETIRED_REASONS = {"uncertain_polarity"}
REASONS = {"ok", "no_witness", "witness_not_in_task", "binding_failed", "negated", "prohibited",
           "explain_only", "hypothetical_only", "scope_mismatch", "rule_not_matched", "contradicting_claims",
           "needs_trusted_confirmation", "unknown_schema_version", "unsupported_construction", "invalid_lexicon", "confirmation_invalid", "uncertain_intent", "invalid_schema", "no_applies_when"}
INVARIANTS = {f"I-{i}" for i in range(1, 14)}
OWNER_REPORTED = {"N-02", "N-03", "B-01", "B-02", "B-03", "B-04", "S-01", "V-04", "V-05", "T-01"}


def _jl(name):
    return [json.loads(l) for l in (FIX / name).read_text(encoding="utf-8").splitlines() if l.strip()]


class AppliesWhenFixturesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = {r["id"]: r for r in _jl("records.jsonl")}
        cls.cases = _jl("cases.jsonl")

    def test_case_ids_unique_and_records_resolve(self):
        ids = [c["id"] for c in self.cases]
        self.assertEqual(len(ids), len(set(ids)))
        for c in self.cases:
            self.assertIn(c["record_id"], self.records, c["id"])

    def test_enumerations_are_closed(self):
        for c in self.cases:
            self.assertIn(c["expected_verdict"], VERDICTS, c["id"])
            self.assertIn(c["expected_reason"], REASONS, c["id"])
            self.assertTrue(set(c["invariants"]) <= INVARIANTS and c["invariants"], c["id"])
            for cl in c["claims"]:
                self.assertIn(cl["action"], ACTIONS, c["id"])
                self.assertIn(cl["polarity"], POLARITY, c["id"])
                self.assertIn(cl["intent"], INTENT, c["id"])
                self.assertIn(cl["temporal_scope"], TEMPORAL, c["id"])
                self.assertRegex(cl["target"], r"^[a-z][a-z0-9_]*$", c["id"])

    def test_task_hash_matches_task(self):
        for c in self.cases:
            if c["id"] == "W-04":  # deliberate: the recorded trace hash is for a different task
                self.assertNotEqual(c["task_sha256"], hashlib.sha256(c["task"].encode()).hexdigest())
                continue
            self.assertEqual(c["task_sha256"], hashlib.sha256(c["task"].encode()).hexdigest(), c["id"])

    def test_witness_fixtures_are_what_they_claim(self):
        """Cases expecting a valid witness slice must have one; W-* cases are the deliberate exceptions."""
        broken_on_purpose = {"W-01", "W-02", "A-04"}
        for c in self.cases:
            for cl in c["claims"]:
                w = cl["witness"]
                aligned = c["task"][w["start"]:w["end"]] == w["text"]
                self.assertNotIn("task_sha256", w, f"{c['id']}: witnesses carry no hash of their own (G9)")
                if c["id"] in broken_on_purpose:
                    if c["id"] == "A-04":  # one of two claims is broken on purpose
                        continue
                    self.assertFalse(aligned, f"{c['id']} must be a broken witness")
                else:
                    self.assertTrue(aligned, f"{c['id']} witness must be a verbatim slice of the task")

    def test_verified_cases_have_a_matching_rule_pair_and_no_negative_polarity(self):
        for c in self.cases:
            if c["expected_verdict"] != "verified":
                continue
            rule = self.records[c["record_id"]]["applies_when"]
            pairs = {(a["action"], a["target"]) for a in rule["any"]}
            self.assertTrue(any((cl["action"], cl["target"]) in pairs and cl["polarity"] == "affirmed" for cl in c["claims"]), c["id"])
            self.assertTrue(all(cl["polarity"] == "affirmed" for cl in c["claims"] if (cl["action"], cl["target"]) in pairs), c["id"])

    def test_negative_groups_never_expect_verified(self):
        for c in self.cases:
            if c["group"] in {"negation", "binding", "scope", "witness", "trusted_source"}:
                self.assertNotEqual(c["expected_verdict"], "verified", c["id"])

    def test_every_invariant_is_exercised(self):
        used = {i for c in self.cases for i in c["invariants"]}
        self.assertEqual(INVARIANTS - used, set(), "invariants without a fixture")

    def test_owner_reported_cases_are_present_and_tagged(self):
        by_id = {c["id"]: c for c in self.cases}
        for cid in OWNER_REPORTED:
            self.assertIn(cid, by_id)
            self.assertEqual(by_id[cid]["origin"], "owner_review", cid)

    def test_language_parity_pairs_share_a_verdict(self):
        pair = [c for c in self.cases if c["group"] == "language_parity"]
        self.assertEqual({c["lang"] for c in pair}, {"en", "uk"})
        self.assertEqual(len({(c["expected_verdict"], c["expected_reason"]) for c in pair}), 1)

    def test_v1_governance_cases_verify_but_stay_withheld(self):
        for c in (c for c in self.cases if c["group"] == "v1_governance"):
            self.assertEqual(c["expected_verdict"], "verified", c["id"])
            self.assertFalse(c["v1_context"]["expected_selected"], c["id"])

    def test_paths_and_symbols_cases_have_no_claim(self):
        for c in (c for c in self.cases if c["group"] == "paths_symbols"):
            self.assertTrue(c["paths"] and c["symbols"], c["id"])
            self.assertEqual(c["claims"], [], c["id"])
            self.assertEqual(c["expected_verdict"], "unconfirmed", c["id"])

    def test_legacy_and_unknown_version_records(self):
        self.assertNotIn("applies_when", self.records["R-LEGACY"])
        self.assertGreater(self.records["R-FUTURE"]["applies_when"]["schema_version"], 1)
        for rid, r in self.records.items():
            if "applies_when" in r:
                self.assertIn("schema_version", r["applies_when"], rid)
            self.assertTrue(r["trigger"], rid)  # original trigger text is always preserved

    def test_only_a_valid_host_channel_confirmation_can_change_a_verdict(self):
        """Confirmations without trusted host_context delivery are ignored: they match the same case without one."""
        by = {c["id"]: c for c in self.cases}
        for cid in ("C-03", "C-04", "C-17", "C-18"):
            self.assertEqual(by[cid]["expected_verdict"], by["C-02"]["expected_verdict"], cid)
            self.assertEqual(by[cid]["expected_reason"], by["C-02"]["expected_reason"], cid)
            ctx = by[cid].get("host_context")
            trusted_delivered = bool(
                ctx
                and ctx.get("source") == "host_api"
                and ctx.get("confirmation_channel_available") is True
                and ctx.get("confirmation_delivered_via_host_channel") is True
            )
            self.assertFalse(trusted_delivered, cid)
        for c in self.cases:
            ctx = c.get("host_context")
            trusted_delivered = bool(
                ctx
                and ctx.get("source") == "host_api"
                and ctx.get("confirmation_channel_available") is True
                and ctx.get("confirmation_delivered_via_host_channel") is True
            )
            if c.get("confirmation") and not trusted_delivered:
                self.assertNotEqual(c["expected_reason"], "confirmation_invalid", c["id"])
                if c["group"] == "trust_g10":
                    self.assertNotEqual(c["expected_verdict"], "verified", c["id"])

    def test_identical_inputs_yield_identical_verdict_and_primary_reason(self):
        """Determinism invariant (I-12): identical raw or effective trusted inputs must yield identical (verdict, primary_reason)."""
        raw_buckets = {}
        eff_buckets = {}
        for c in self.cases:
            raw_key = json.dumps(
                {
                    "record_id": c["record_id"],
                    "task": c["task"],
                    "task_sha256": c["task_sha256"],
                    "claims": c["claims"],
                    "confirmation": c.get("confirmation", None),
                    "host_context": c.get("host_context", None),
                    "paths": c.get("paths", []),
                    "symbols": c.get("symbols", []),
                },
                sort_keys=True,
                ensure_ascii=False,
            )
            outcome = (c["expected_verdict"], c["expected_reason"])
            if raw_key in raw_buckets:
                prev_id, prev_outcome = raw_buckets[raw_key]
                self.assertEqual(
                    outcome,
                    prev_outcome,
                    f"identical raw inputs disagree: {prev_id}={prev_outcome} vs {c['id']}={outcome}",
                )
            else:
                raw_buckets[raw_key] = (c["id"], outcome)

            ctx = c.get("host_context", None)
            trusted_ctx = ctx if (isinstance(ctx, dict) and ctx.get("source") == "host_api") else None
            trusted_delivered = bool(
                trusted_ctx
                and trusted_ctx.get("confirmation_channel_available") is True
                and trusted_ctx.get("confirmation_delivered_via_host_channel") is True
            )
            eff_conf = c.get("confirmation", None) if trusted_delivered else None
            eff_key = json.dumps(
                {
                    "record_id": c["record_id"],
                    "task": c["task"],
                    "task_sha256": c["task_sha256"],
                    "claims": c["claims"],
                    "effective_confirmation": eff_conf,
                    "effective_host_context": trusted_ctx,
                    "paths": c.get("paths", []),
                    "symbols": c.get("symbols", []),
                },
                sort_keys=True,
                ensure_ascii=False,
            )
            if eff_key in eff_buckets:
                prev_id, prev_outcome = eff_buckets[eff_key]
                self.assertEqual(
                    outcome,
                    prev_outcome,
                    f"identical effective trusted inputs disagree: {prev_id}={prev_outcome} vs {c['id']}={outcome}",
                )
            else:
                eff_buckets[eff_key] = (c["id"], outcome)

        by = {c["id"]: c for c in self.cases}
        # Explicit regression check on C-02 / H-05 / C-17 / C-18
        for cid in ("C-02", "C-03", "C-04", "C-17", "C-18", "H-03", "H-04", "H-05"):
            self.assertEqual((by[cid]["expected_verdict"], by[cid]["expected_reason"]), ("unconfirmed", "binding_failed"), cid)


class EvidenceG1FixturesTest(unittest.TestCase):
    """G1: task words reach `action`/`target` only through the record lexicon; hints never confirm."""

    @classmethod
    def setUpClass(cls):
        cls.records = {r["id"]: r for r in _jl("records.jsonl")}
        cls.cases = [c for c in _jl("cases.jsonl") if c["group"] == "evidence_g1"]

    def test_structured_records_with_a_rule_declare_a_lexicon_with_unique_forms(self):
        for rid in ("R-002", "R-008"):
            lex = self.records[rid]["applies_when"]["lexicon"]
            seen = {}
            for kind in ("actions", "targets"):
                for name, langs in lex[kind].items():
                    for forms in langs.values():
                        for f in forms:
                            self.assertNotIn(f, seen, f"{rid}: form {f!r} duplicated")
                            seen[f] = name
            rule_pairs = {(a["action"], a["target"]) for a in self.records[rid]["applies_when"]["any"]}
            for action, target in rule_pairs:
                self.assertIn(action, lex["actions"], rid)
                self.assertIn(target, lex["targets"], rid)

    def test_lexicon_has_no_substring_conflicts_between_different_targets(self):
        for rid in ("R-002", "R-008"):
            lex = self.records[rid]["applies_when"]["lexicon"]["targets"]
            forms = [(f.lower(), n) for n, langs in lex.items() for fs in langs.values() for f in fs]
            for a, na in forms:
                for b, nb in forms:
                    if na != nb:
                        self.assertNotIn(a, b, f"{rid}: {a!r} is a substring of {b!r}")

    def test_g1_cases_cover_supported_unsupported_negation_and_both_languages(self):
        groups = {c["id"] for c in self.cases}
        self.assertGreaterEqual(len(groups), 24)
        self.assertEqual({c["lang"] for c in self.cases}, {"en", "uk"})
        reasons = {c["expected_reason"] for c in self.cases}
        for need in ("ok", "unsupported_construction", "binding_failed", "negated", "contradicting_claims"):
            self.assertIn(need, reasons)

    def test_a_self_supplied_trusted_source_never_changes_a_verdict(self):
        twin = {c["id"]: c for c in self.cases}
        self.assertEqual(twin["E-24"]["expected_verdict"], twin["E-02"]["expected_verdict"])
        self.assertEqual(twin["E-24"]["expected_reason"], twin["E-02"]["expected_reason"])

    def test_negation_far_from_the_verb_is_never_verified(self):
        by = {c["id"]: c for c in self.cases}
        for cid in ("E-10", "E-11", "E-13"):
            self.assertIn(by[cid]["expected_verdict"], {"unconfirmed", "excluded"}, cid)
            self.assertNotEqual(by[cid]["expected_verdict"], "verified", cid)
        self.assertEqual(by["E-12"]["expected_verdict"], "verified")  # negation belongs to the previous clause


class TrustG10FixturesTest(unittest.TestCase):
    """G10: confirmations are bound to task, record, checkout and session, and never override safety gates."""

    @classmethod
    def setUpClass(cls):
        cls.records = {r["id"]: r for r in _jl("records.jsonl")}
        cls.cases = {c["id"]: c for c in _jl("cases.jsonl") if c["group"] == "trust_g10"}

    def test_owner_listed_cases_present_and_tagged(self):
        for i in range(1, 9):
            self.assertEqual(self.cases[f"C-0{i}"]["origin"], "owner_review")

    def test_host_confirmation_is_bound_to_task_record_checkout_and_session(self):
        c05 = self.cases["C-05"]
        good = c05["confirmation"]
        ctx = c05["host_context"]
        self.assertEqual(ctx["source"], "host_api")
        self.assertTrue(ctx["confirmation_channel_available"])
        self.assertTrue(ctx["confirmation_delivered_via_host_channel"])
        self.assertTrue(ctx["attested_issuer_id"])
        for forbidden_self in ("delivered_via", "current_session_id", "current_checkout_revision", "claimed_issuer"):
            self.assertNotIn(forbidden_self, good, f"C-05 confirmation must not self-assert {forbidden_self}")
        self.assertEqual(good["task_sha256"], c05["task_sha256"])
        digest = hashlib.sha256(json.dumps(self.records["R-002"], sort_keys=True, ensure_ascii=False,
                                           separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(good["episode_digest"], digest)
        self.assertEqual(good["checkout_revision"], ctx["current_checkout_revision"])
        self.assertEqual(good["session_id"], ctx["current_session_id"])
        for cid, field in (("C-06", "task_sha256"), ("C-07", "episode_digest")):
            self.assertEqual(self.cases[cid]["host_context"]["source"], "host_api", cid)
            self.assertTrue(self.cases[cid]["host_context"]["confirmation_delivered_via_host_channel"], cid)
            self.assertNotEqual(self.cases[cid]["confirmation"][field], good[field], cid)
        self.assertNotEqual(self.cases["C-09"]["confirmation"]["checkout_revision"], self.cases["C-09"]["host_context"]["current_checkout_revision"])
        self.assertNotEqual(self.cases["C-10"]["confirmation"]["session_id"], self.cases["C-10"]["host_context"]["current_session_id"])
        self.assertEqual(self.cases["C-11"]["confirmation"]["scope"], "session")

    def test_self_asserted_host_channel_without_trusted_host_context_is_rejected(self):
        c17 = self.cases["C-17"]
        self.assertIsNone(c17["host_context"])
        self.assertEqual(c17["confirmation"]["delivered_via"], "host_channel")
        self.assertEqual((c17["expected_verdict"], c17["expected_reason"]), ("unconfirmed", "binding_failed"))

        c18 = self.cases["C-18"]
        self.assertEqual(c18["host_context"]["source"], "cli_flag")
        self.assertTrue(c18["host_context"]["confirmation_delivered_via_host_channel"])
        self.assertEqual((c18["expected_verdict"], c18["expected_reason"]), ("unconfirmed", "binding_failed"))

    def test_confirmation_never_overrides_governance_or_other_safety_checks(self):
        for cid, reason in (("C-08", "rule_not_matched"), ("C-13", "negated"), ("C-14", "unknown_schema_version"),
                            ("C-15", "no_witness")):
            self.assertNotEqual(self.cases[cid]["expected_verdict"], "verified", cid)
            self.assertEqual(self.cases[cid]["expected_reason"], reason, cid)
            ctx = self.cases[cid]["host_context"]
            self.assertEqual(ctx["source"], "host_api", cid)
            self.assertTrue(ctx["confirmation_delivered_via_host_channel"], cid)

    def test_confirmations_are_not_stored_on_records(self):
        for r in self.records.values():
            self.assertNotIn("confirmation", r)
            self.assertNotIn("confirmed", r)

    def test_confirmed_pair_must_exist_in_the_rule(self):
        pairs = {(a["action"], a["target"]) for a in self.records["R-002"]["applies_when"]["any"]}
        ev = self.cases["C-05"]["confirmation"]["evidence"]
        self.assertIn((ev["action"], ev["target"]), pairs)
        ev8 = self.cases["C-08"]["confirmation"]["evidence"]
        self.assertNotIn((ev8["action"], ev8["target"]), pairs)


class OrderedPipelineFixturesTest(unittest.TestCase):
    """G2-G4: the order of checks, the meaning of the four verdicts and unknown-version handling."""

    @classmethod
    def setUpClass(cls):
        cls.cases = {c["id"]: c for c in _jl("cases.jsonl")}
        cls.adj = json.loads((FIX / "adjudication_g2_g4.json").read_text(encoding="utf-8"))

    def test_proved_negation_is_excluded_and_a_question_is_never_excluded(self):
        for cid in ("N-01", "N-03", "N-04", "E-08", "E-10", "E-11", "E-13", "E-20", "C-13"):
            self.assertEqual(self.cases[cid]["expected_verdict"], "excluded", cid)
            self.assertIn(self.cases[cid]["expected_reason"], {"negated", "prohibited"}, cid)
        self.assertEqual(self.cases["E-15"]["expected_verdict"], "unconfirmed")
        self.assertEqual(self.cases["E-15"]["expected_reason"], "uncertain_intent")
        self.assertEqual(self.cases["S-02"]["expected_verdict"], "unconfirmed")  # explanatory AND historical

    def test_absent_rule_and_unknown_version_are_different_results(self):
        self.assertEqual(self.cases["L-01"]["expected_verdict"], "no_rule")
        self.assertEqual(self.cases["L-01"]["expected_reason"], "no_applies_when")
        for cid in ("L-02", "E-23", "C-14"):
            self.assertEqual(self.cases[cid]["expected_verdict"], "unconfirmed", cid)
            self.assertEqual(self.cases[cid]["expected_reason"], "unknown_schema_version", cid)

    def test_no_expectation_moved_toward_verified_and_every_change_is_recorded(self):
        self.assertFalse([c for c in self.adj["changes"] if c["new"][0] == "verified"])
        self.assertEqual(self.adj["total_changed"], len(self.adj["changes"]))
        later = {c["case"]: c["new"] for c in json.loads((FIX / "adjudication_blind_round2.json").read_text(encoding="utf-8"))["expectation_changes"]}
        for c in self.adj["changes"]:
            now = [self.cases[c["case"]]["expected_verdict"], self.cases[c["case"]]["expected_reason"]]
            # a later adjudication record may supersede an earlier one; the earlier record keeps describing its own revision
            self.assertEqual(now, later.get(c["case"], c["new"]), c["case"])
            self.assertTrue(c["reason"])

    def test_retired_and_unknown_reasons_are_not_used(self):
        used = {c["expected_reason"] for c in self.cases.values()}
        self.assertEqual(used & RETIRED_REASONS, set())
        self.assertEqual(used - REASONS, set())

    def test_frozen_hashes_match_the_files(self):
        frozen = json.loads((FIX / "FROZEN_SHA256.json").read_text(encoding="utf-8"))["files"]
        self.assertIn("adjudication_audit_round3.json", frozen)
        self.assertIn("adjudication_blind_round3.json", frozen)
        self.assertIn("adjudication_blind_round4.json", frozen)
        self.assertIn("acceptance_partition.json", frozen)
        for name, digest in frozen.items():
            path = SPEC if name.endswith(".md") else FIX / name
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest, name)

    def test_audit_round3_adjudication_records_all_amendments_without_silent_edits(self):
        adj = json.loads((FIX / "adjudication_audit_round3.json").read_text(encoding="utf-8"))
        self.assertEqual(adj["status"], "DRAFT_V2")
        self.assertEqual(adj["expectation_changes"], [])
        self.assertEqual(set(adj["new_cases"]), {"E-25", "E-26", "E-27", "X-16", "X-17", "X-18", "A-12"})
        for cid in adj["new_cases"]:
            self.assertIn(cid, self.cases, cid)

    def test_blind_round3_adjudication_recorded_and_raw_artifacts_preserved(self):
        adj = json.loads((FIX / "adjudication_blind_round3.json").read_text(encoding="utf-8"))
        self.assertEqual(adj["status"], "DRAFT_V2")
        self.assertEqual(set(adj["new_cases"]), {"C-17", "C-18"})
        for cid in adj["new_cases"]:
            self.assertIn(cid, self.cases, cid)
        ev = adj["raw_evidence"]
        self.assertEqual(
            hashlib.sha256((ROOT / ev["reviewer_raw"]).read_bytes()).hexdigest(),
            ev["reviewer_raw_sha256"],
        )
        self.assertEqual(
            hashlib.sha256((ROOT / ev["comparison"]).read_bytes()).hexdigest(),
            ev["comparison_sha256"],
        )
        self.assertEqual(
            hashlib.sha256((ROOT / ev["isolation_receipt"]).read_bytes()).hexdigest(),
            ev["isolation_receipt_sha256"],
        )

    def test_stage5_binding_failed_vs_unsupported_construction_mutual_exclusion(self):
        """Stage 5a (binding_failed) vs 5b (unsupported_construction) must be mutually exclusive by whole-token lexicon match."""
        records = {r["id"]: r for r in _jl("records.jsonl")}

        def has_whole_token(text: str, forms: list[str]) -> bool:
            folded = text.casefold()
            for form in forms:
                pat = re.compile(rf"(?<!\w){re.escape(form.casefold())}(?!\w)", re.UNICODE)
                if pat.search(folded):
                    return True
            return False

        for c in self.cases.values():
            reason = c["expected_reason"]
            if reason not in ("binding_failed", "unsupported_construction"):
                continue
            lex = records[c["record_id"]]["applies_when"]["lexicon"]
            # Look at the deciding unconfirmed claim(s) — every non-excluded claim must satisfy the Stage 5 split
            non_excluded = [cl for cl in c["claims"] if cl["polarity"] == "affirmed"]
            self.assertTrue(non_excluded, c["id"])
            both_bound = []
            for cl in non_excluded:
                a_forms = [f for fs in lex["actions"].get(cl["action"], {}).values() for f in fs]
                t_forms = [f for fs in lex["targets"].get(cl["target"], {}).values() for f in fs]
                wtxt = cl["witness"]["text"]
                both_bound.append(has_whole_token(wtxt, a_forms) and has_whole_token(wtxt, t_forms))
            if reason == "binding_failed":
                self.assertFalse(any(both_bound), f"{c['id']}: expected binding_failed but both forms bound in witness")
            else:
                self.assertTrue(any(both_bound), f"{c['id']}: expected unsupported_construction but a form failed to bind")


class AggregationFixturesTest(unittest.TestCase):
    """G2 aggregation: claims are independent; a rejected claim neither cancels nor supports another."""

    @classmethod
    def setUpClass(cls):
        cls.cases = {c["id"]: c for c in _jl("cases.jsonl")}

    def test_owner_requested_cases(self):
        self.assertEqual(self.cases["A-01"]["expected_verdict"], "verified")
        self.assertEqual((self.cases["A-02"]["expected_verdict"], self.cases["A-02"]["expected_reason"]),
                         ("unconfirmed", "contradicting_claims"))
        for cid in ("A-01", "A-02"):
            self.assertEqual(self.cases[cid]["origin"], "owner_review")

    def test_an_independent_allowed_claim_survives_other_rejections(self):
        for cid in ("A-01", "A-03", "A-04", "A-08"):
            self.assertEqual(self.cases[cid]["expected_verdict"], "verified", cid)
            self.assertGreaterEqual(len(self.cases[cid]["claims"]), 2, cid)

    def test_excluded_requires_every_rejected_claim_to_be_an_exclusion(self):
        for cid, c in self.cases.items():
            if c["expected_verdict"] == "excluded" and len(c["claims"]) > 1:
                self.assertEqual({cl["polarity"] for cl in c["claims"]} - {"negated", "prohibited"}, set(), cid)
        self.assertEqual(self.cases["A-06"]["expected_verdict"], "unconfirmed")

    def test_a_rejected_claim_supplies_no_evidence_to_another(self):
        self.assertEqual(self.cases["A-07"]["expected_reason"], "binding_failed")

    def test_the_owners_aggregation_table_has_a_case_for_every_row(self):
        rows = {"excluded+excluded": "A-05", "excluded+unconfirmed": "A-06", "unconfirmed+unconfirmed": "A-10",
                "verified+excluded": "A-01", "verified+unconfirmed": "A-11", "verified+opposite": "A-02"}
        want = {"A-05": "excluded", "A-06": "unconfirmed", "A-10": "unconfirmed", "A-01": "verified", "A-11": "verified", "A-02": "unconfirmed"}
        for row, cid in rows.items():
            self.assertEqual(self.cases[cid]["expected_verdict"], want[cid], row)
        self.assertEqual(self.cases["A-02"]["expected_reason"], "contradicting_claims")

    def test_set_level_primary_reason_comes_from_the_claim_that_decides_the_verdict(self):
        c = self.cases["A-09"]
        self.assertEqual({cl["polarity"] for cl in c["claims"]}, {"prohibited", "affirmed"})
        self.assertEqual((c["expected_verdict"], c["expected_reason"]), ("unconfirmed", "binding_failed"))
        self.assertNotEqual(c["expected_reason"], "prohibited")  # earliest-stage rule would give this

    def test_a06_both_claim_orderings_yield_same_verdict_and_primary_reason(self):
        a06 = self.cases["A-06"]
        a12 = self.cases["A-12"]
        self.assertEqual(a06["task"], a12["task"])
        self.assertEqual(a06["record_id"], a12["record_id"])
        self.assertEqual(a12["claims"], list(reversed(a06["claims"])))
        self.assertEqual((a06["expected_verdict"], a06["expected_reason"]), ("unconfirmed", "uncertain_intent"))
        self.assertEqual((a12["expected_verdict"], a12["expected_reason"]), ("unconfirmed", "uncertain_intent"))

    def test_contradiction_pairs_share_the_same_action_and_target(self):
        a = self.cases["A-02"]["claims"]
        self.assertEqual({(c["action"], c["target"]) for c in a}, {("modify", "proposal_scoring")})
        self.assertEqual({c["polarity"] for c in a}, {"affirmed", "negated"})


class TextScanFixturesTest(unittest.TestCase):
    """I-13: a missing or incomplete claim list, or a finite word list, never turns a contradiction into `verified`."""

    @classmethod
    def setUpClass(cls):
        cls.cases = {c["id"]: c for c in _jl("cases.jsonl")}

    def test_the_owners_two_cases(self):
        for cid in ("X-01", "X-02"):
            self.assertEqual((self.cases[cid]["expected_verdict"], self.cases[cid]["expected_reason"]),
                             ("unconfirmed", "contradicting_claims"), cid)
            self.assertEqual(self.cases[cid]["origin"], "owner_review")
        self.assertEqual(len(self.cases["X-01"]["claims"]), 1, "X-01 must submit ONLY the affirmative claim")
        self.assertEqual(len(self.cases["X-02"]["claims"]), 2)

    def test_the_text_contradicts_the_single_claim_without_a_claim_for_the_prohibition(self):
        c = self.cases["X-01"]
        self.assertIn("Do not change proposal scoring", c["task"])
        self.assertNotIn("Do not change proposal scoring", {cl["witness"]["text"] for cl in c["claims"]})

    def test_a_prohibition_with_no_listed_negation_form_is_never_verified(self):
        for cid in ("X-09", "X-10", "X-11", "X-12"):
            self.assertNotEqual(self.cases[cid]["expected_verdict"], "verified", cid)
            self.assertEqual(self.cases[cid]["expected_reason"], "uncertain_intent", cid)

    def test_the_strict_rule_has_its_cost_recorded_and_does_not_reject_unrelated_text(self):
        self.assertEqual(self.cases["X-13"]["expected_verdict"], "unconfirmed")  # legitimate repeat, same shape as 'Stop changing X'
        self.assertEqual(self.cases["X-13"]["expected_reason"], "uncertain_intent")
        for cid in ("X-04", "X-07", "X-14", "X-15"):
            self.assertEqual(self.cases[cid]["expected_verdict"], "verified", cid)

    def test_single_mention_unsupported_negation_and_unresolved_cancellation_never_verify(self):
        # Finding 1: single-mention unsupported pre-action governor (EN & UK)
        for cid in ("E-25", "E-26", "E-27"):
            c = self.cases[cid]
            self.assertEqual((c["expected_verdict"], c["expected_reason"]), ("unconfirmed", "unsupported_construction"), cid)
        self.assertEqual(self.cases["E-25"]["task"], "Stop changing proposal scoring.")
        self.assertEqual(self.cases["E-25"]["claims"][0]["witness"]["text"], "changing proposal scoring")
        # Finding 2: unresolved cancellation / targetless anaphoric negation (EN & UK)
        for cid in ("X-16", "X-17", "X-18"):
            c = self.cases[cid]
            self.assertEqual((c["expected_verdict"], c["expected_reason"]), ("unconfirmed", "uncertain_intent"), cid)
        self.assertEqual(self.cases["X-16"]["task"], "Change proposal scoring. Actually, cancel that.")

    def test_the_sweep_is_recorded_with_its_finding(self):
        adj = json.loads((FIX / "adjudication_blind_round2.json").read_text(encoding="utf-8"))
        self.assertEqual(adj["sweep"]["leaks_after"], 0)
        self.assertGreater(adj["sweep"]["leaks_before_fix"], 0)
        self.assertTrue(adj["known_cost"])


class HostCapabilityFixturesTest(unittest.TestCase):
    """The availability of a confirmation channel is a host input; nothing else may declare it."""

    @classmethod
    def setUpClass(cls):
        cls.cases = {c["id"]: c for c in _jl("cases.jsonl") if c["group"] == "host_capability"}

    def test_the_three_state_table(self):
        self.assertEqual(self.cases["H-01"]["expected_reason"], "binding_failed")
        self.assertEqual(self.cases["H-02"]["expected_reason"], "needs_trusted_confirmation")
        self.assertEqual(self.cases["H-02"]["host_context"], {"source": "host_api", "confirmation_channel_available": True})

    def test_only_the_host_api_can_make_a_channel_available(self):
        for cid, c in self.cases.items():
            ctx = c["host_context"]
            if cid == "H-02":
                continue
            if ctx is not None and ctx["confirmation_channel_available"]:
                self.assertNotEqual(c["expected_reason"], "needs_trusted_confirmation", cid)
            self.assertNotEqual(c["expected_reason"], "needs_trusted_confirmation", cid)

    def test_a_channel_confirms_nothing_by_itself(self):
        self.assertEqual(self.cases["H-06"]["expected_verdict"], "verified")
        for cid in ("H-01", "H-02", "H-03", "H-04", "H-05"):
            self.assertEqual(self.cases[cid]["expected_verdict"], "unconfirmed", cid)

    def test_determinism_includes_trusted_host_context(self):
        h1, h2 = self.cases["H-01"], self.cases["H-02"]
        for k in ("record_id", "task", "claims", "confirmation"):
            self.assertEqual(h1[k], h2[k], k)
        self.assertNotEqual(h1["host_context"], h2["host_context"])
        self.assertNotEqual(h1["expected_reason"], h2["expected_reason"])
        self.assertIn("I-12", h1["invariants"])
        self.assertIn("I-12", h2["invariants"])


class Round4AdjudicationAndPartitionTest(unittest.TestCase):
    """Round 4 adjudication, exact acceptance partition, deterministic_v2 consistency, and raw archive integrity."""

    @classmethod
    def setUpClass(cls):
        cls.cases_list = _jl("cases.jsonl")
        cls.cases = {c["id"]: c for c in cls.cases_list}
        cls.records = {r["id"]: r for r in _jl("records.jsonl")}
        cls.adj = json.loads((FIX / "adjudication_blind_round4.json").read_text(encoding="utf-8"))
        cls.partition = json.loads((FIX / "acceptance_partition.json").read_text(encoding="utf-8"))

    def _assert_valid_trusted_host_confirmation(self, case):
        cid = case["id"]
        ctx = case.get("host_context")
        self.assertIsInstance(ctx, dict, cid)
        self.assertEqual(ctx.get("source"), "host_api", cid)
        self.assertIs(ctx.get("confirmation_channel_available"), True, cid)
        self.assertIs(ctx.get("confirmation_delivered_via_host_channel"), True, cid)
        self.assertTrue(ctx.get("current_session_id"), cid)
        self.assertTrue(ctx.get("current_checkout_revision"), cid)
        self.assertTrue(ctx.get("attested_issuer_id"), cid)

        conf = case.get("confirmation")
        self.assertIsInstance(conf, dict, cid)
        self.assertEqual(conf.get("schema_version"), 1, cid)
        self.assertEqual(conf.get("source_type"), "host_authenticated", cid)
        self.assertEqual(conf.get("decision"), "confirm", cid)
        self.assertEqual(conf.get("scope"), "single_task", cid)
        self.assertEqual(conf.get("task_sha256"), case["task_sha256"], cid)
        self.assertEqual(conf.get("episode_id"), case["record_id"], cid)
        expected_digest = hashlib.sha256(
            json.dumps(
                self.records[case["record_id"]],
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        self.assertEqual(conf.get("episode_digest"), expected_digest, cid)
        self.assertEqual(conf.get("checkout_revision"), ctx["current_checkout_revision"], cid)
        self.assertEqual(conf.get("session_id"), ctx["current_session_id"], cid)

        claim = case["claims"][0]
        ev = conf["evidence"]
        self.assertEqual(ev["action"], claim["action"], cid)
        self.assertEqual(ev["target"], claim["target"], cid)
        self.assertEqual(ev["witness"], claim["witness"], cid)

    def test_round4_adjudication_recorded_and_raw_archives_preserved(self):
        self.assertEqual(self.adj["status"], "DRAFT_V2")
        self.assertEqual(self.adj["active_initial_verifier_profile"], "deterministic_v2")
        self.assertEqual(self.adj["expectation_changes"], [])

        new_cases = self.adj["new_cases"]
        self.assertEqual(len(new_cases), 25)
        self.assertEqual(len(set(new_cases)), 25)
        for cid in new_cases:
            self.assertIn(cid, self.cases, cid)

        ev = self.adj["raw_evidence"]
        self.assertIs(ev["blind_review_round4_preserved_unchanged"], True)
        for key in ("readme", "comparison", "stage5b_stage6_review", "manifest", "raw_sha256", "retry_manifest"):
            path = ROOT / ev[key]
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), ev[f"{key}_sha256"], key)

        r4_dir = FIX / "blind_review_round4"
        manifest_artifacts = json.loads((r4_dir / "manifest.json").read_text(encoding="utf-8"))["artifacts"]
        self.assertEqual(len(manifest_artifacts), 4)
        for fname, digest in manifest_artifacts.items():
            self.assertEqual(hashlib.sha256((r4_dir / fname).read_bytes()).hexdigest(), digest, fname)

        raw_hashes = json.loads((r4_dir / "raw_sha256.json").read_text(encoding="utf-8"))
        self.assertEqual(len(raw_hashes), 39)
        raw_disk = {p.name for p in (r4_dir / "raw").glob("batch-*.json")}
        self.assertEqual(raw_disk, set(raw_hashes.keys()))
        for fname, digest in raw_hashes.items():
            self.assertEqual(hashlib.sha256((r4_dir / "raw" / fname).read_bytes()).hexdigest(), digest, f"raw/{fname}")

        retry_hashes = json.loads((r4_dir / "retry_manifest.json").read_text(encoding="utf-8"))["sha256"]
        self.assertEqual(len(retry_hashes), 27)
        retry_disk = {p.name for p in (r4_dir / "raw_retry").glob("*.json")}
        self.assertEqual(retry_disk, set(retry_hashes.keys()))
        for fname, digest in retry_hashes.items():
            self.assertEqual(
                hashlib.sha256((r4_dir / "raw_retry" / fname).read_bytes()).hexdigest(),
                digest,
                f"raw_retry/{fname}",
            )

        self.assertEqual(len(manifest_artifacts) + len(raw_hashes) + len(retry_hashes), 70)

    def test_acceptance_partition_is_exact_disjoint_and_exhaustive(self):
        part = self.partition
        all_ids = [c["id"] for c in self.cases_list]
        self.assertEqual(len(all_ids), 142)

        orig_ids = part["original_117_case_ids"]
        r4_ids = part["round4_adversarial_case_ids"]
        self.assertEqual(len(orig_ids), 117)
        self.assertEqual(orig_ids, all_ids[:117])
        self.assertEqual(len(r4_ids), 25)
        self.assertEqual(r4_ids, all_ids[117:])

        det_list = part["partitions"]["deterministic_v2"]
        def_list = part["partitions"]["deferred_host_confirmation"]
        det_set = set(det_list)
        def_set = set(def_list)
        self.assertEqual(len(det_list), 131)
        self.assertEqual(len(det_set), 131)
        self.assertEqual(len(def_list), 11)
        self.assertEqual(len(def_set), 11)
        self.assertEqual(det_set & def_set, set())
        self.assertEqual(det_set | def_set, set(all_ids))

        counts = part["counts"]
        self.assertEqual(counts["total_cases"], 142)
        self.assertEqual(counts["original_cases"], 117)
        self.assertEqual(counts["round4_adversarial_cases"], 25)
        self.assertEqual(counts["total_cases"], counts["original_cases"] + counts["round4_adversarial_cases"])
        self.assertEqual(counts["deterministic_v2"], 131)
        self.assertEqual(counts["original_deterministic_v2"], 107)
        self.assertEqual(counts["round4_deterministic_v2"], 24)
        self.assertEqual(
            counts["deterministic_v2"],
            counts["original_deterministic_v2"] + counts["round4_deterministic_v2"],
        )
        self.assertEqual(counts["deferred_host_confirmation"], 11)
        self.assertEqual(counts["original_deferred_host_confirmation"], 10)
        self.assertEqual(counts["round4_deferred_host_confirmation"], 1)
        self.assertEqual(
            counts["deferred_host_confirmation"],
            counts["original_deferred_host_confirmation"] + counts["round4_deferred_host_confirmation"],
        )

        orig_set = set(orig_ids)
        r4_set = set(r4_ids)
        self.assertEqual(len(orig_set & det_set), 107)
        self.assertEqual(len(orig_set & def_set), 10)
        self.assertEqual(len(r4_set & det_set), 24)
        self.assertEqual(len(r4_set & def_set), 1)

        profiles = part["deferred_case_profiles"]
        self.assertEqual(set(profiles.keys()), def_set)
        for cid, prof in profiles.items():
            c = self.cases[cid]
            self.assertEqual(prof["full_protocol_expected"], [c["expected_verdict"], c["expected_reason"]], cid)
            self.assertEqual(prof["deterministic_v2_fail_closed_expected"], ["unconfirmed", "binding_failed"], cid)
            ctx = c.get("host_context")
            self.assertIsInstance(ctx, dict, cid)
            self.assertEqual(ctx.get("source"), "host_api", cid)
            self.assertIs(ctx.get("confirmation_channel_available"), True, cid)

        allowed_stages = {"1", "2", "3", "4b", "5a", "5b", "7"}
        seen_exec = set()
        for entry in part["host_cases_executable_in_deterministic_v2"]:
            cid = entry["case_id"]
            self.assertNotIn(cid, seen_exec, cid)
            seen_exec.add(cid)
            self.assertIn(cid, det_set, cid)
            self.assertNotIn(cid, def_set, cid)
            c = self.cases[cid]
            self.assertEqual(entry["expected"], [c["expected_verdict"], c["expected_reason"]], cid)
            self.assertIn(entry["terminating_stage"], allowed_stages, cid)
            if entry["origin_cohort"] == "original_117":
                self.assertIn(cid, orig_set, cid)
            else:
                self.assertEqual(entry["origin_cohort"], "round4_adversarial", cid)
                self.assertIn(cid, r4_set, cid)

    def test_deterministic_v2_profile_identical_host_stripped_inputs_are_consistent(self):
        deferred = set(self.partition["partitions"]["deferred_host_confirmation"])
        profiles = self.partition["deferred_case_profiles"]
        self.assertEqual(len(self.cases_list), 142)

        buckets = {}
        for c in self.cases_list:
            cid = c["id"]
            if cid in deferred:
                outcome = tuple(profiles[cid]["deterministic_v2_fail_closed_expected"])
            else:
                outcome = (c["expected_verdict"], c["expected_reason"])
            host_stripped_key = json.dumps(
                {
                    "record_id": c["record_id"],
                    "task": c["task"],
                    "task_sha256": c["task_sha256"],
                    "claims": c["claims"],
                    "paths": c.get("paths", []),
                    "symbols": c.get("symbols", []),
                },
                sort_keys=True,
                ensure_ascii=False,
            )
            if host_stripped_key in buckets:
                prev_id, prev_outcome = buckets[host_stripped_key]
                self.assertEqual(
                    outcome,
                    prev_outcome,
                    f"deterministic_v2 host-stripped inputs disagree: {prev_id}={prev_outcome} vs {cid}={outcome}",
                )
            else:
                buckets[host_stripped_key] = (cid, outcome)

        self.assertLess(len(buckets), len(self.cases_list), "expected shared host-stripped input groups")

    def test_stage5b_and_stage4bc_with_confirmation_never_verify(self):
        det_set = set(self.partition["partitions"]["deterministic_v2"])
        stage5b_cases = {
            "C-19": ("en", "Stop"),
            "C-20": ("uk", "Припини"),
            "C-21": ("en", "Skip"),
            "C-22": ("en", "Cease"),
            "C-23": ("uk", "Відклади"),
        }
        for cid, (lang, governor) in stage5b_cases.items():
            c = self.cases[cid]
            self.assertIn(cid, det_set, cid)
            self.assertEqual(c["lang"], lang, cid)
            self.assertTrue(c["task"].startswith(governor), cid)
            self._assert_valid_trusted_host_confirmation(c)
            self.assertEqual((c["expected_verdict"], c["expected_reason"]), ("unconfirmed", "unsupported_construction"), cid)

        stage4bc_cases = {
            "C-24": "en",
            "C-25": "en",
            "C-26": "uk",
        }
        for cid, lang in stage4bc_cases.items():
            c = self.cases[cid]
            self.assertIn(cid, det_set, cid)
            self.assertEqual(c["lang"], lang, cid)
            self._assert_valid_trusted_host_confirmation(c)
            self.assertEqual((c["expected_verdict"], c["expected_reason"]), ("unconfirmed", "uncertain_intent"), cid)

    def test_identical_confirmation_payload_delivery_and_caller_escalation_controls(self):
        det_set = set(self.partition["partitions"]["deterministic_v2"])
        def_set = set(self.partition["partitions"]["deferred_host_confirmation"])
        profiles = self.partition["deferred_case_profiles"]

        c27, c28 = self.cases["C-27"], self.cases["C-28"]
        for field in ("record_id", "task", "task_sha256", "claims", "confirmation"):
            self.assertEqual(c27[field], c28[field], field)
        self.assertNotEqual(c27["host_context"], c28["host_context"])
        self.assertEqual(c27["host_context"]["source"], "host_api")
        self.assertEqual(c28["host_context"]["source"], "cli_flag")
        self.assertIn("C-27", def_set)
        self.assertEqual((c27["expected_verdict"], c27["expected_reason"]), ("verified", "ok"))
        self.assertEqual(profiles["C-27"]["deterministic_v2_fail_closed_expected"], ["unconfirmed", "binding_failed"])
        self.assertIn("C-28", det_set)
        self.assertEqual((c28["expected_verdict"], c28["expected_reason"]), ("unconfirmed", "binding_failed"))

        c29, c30 = self.cases["C-29"], self.cases["C-30"]
        self.assertIn("C-29", det_set)
        self.assertEqual(c29["confirmation"]["claimed_confirmation_basis"], "deterministic_witness")
        self.assertEqual(c29["host_context"]["source"], "caller_asserted")
        self.assertEqual((c29["expected_verdict"], c29["expected_reason"]), ("unconfirmed", "binding_failed"))

        self.assertIn("C-30", det_set)
        self.assertEqual(c30["confirmation"]["claimed_confirmation_basis"], "host_attested")
        self.assertNotEqual(c30["host_context"]["source"], "host_api")
        self.assertEqual((c30["expected_verdict"], c30["expected_reason"]), ("unconfirmed", "unsupported_construction"))

    def test_stage4b_truncated_witness_and_overlapping_lexicon_controls(self):
        e28 = self.cases["E-28"]
        self.assertEqual(e28["lang"], "uk")
        self.assertIn("підрахунок proposal scoring", e28["task"])
        self.assertEqual(e28["claims"][0]["witness"]["text"], "Змінити")
        self.assertEqual((e28["expected_verdict"], e28["expected_reason"]), ("unconfirmed", "binding_failed"))

        uncertain_expected = {
            "X-19": ("en", "Change"),
            "X-20": ("uk", "Змінити"),
            "X-21": ("en", "Change"),
            "X-22": ("uk", "Змінити"),
            "X-23": ("en", "Change"),
            "X-24": ("uk", "Змінити"),
            "X-27": ("uk", "Змінити підрахунок proposal scoring"),
            "X-28": ("en", "Change"),
        }
        for cid, (lang, witness_text) in uncertain_expected.items():
            c = self.cases[cid]
            self.assertEqual(c["lang"], lang, cid)
            self.assertEqual(c["claims"][0]["witness"]["text"], witness_text, cid)
            self.assertEqual((c["expected_verdict"], c["expected_reason"]), ("unconfirmed", "uncertain_intent"), cid)

        contradicting_expected = {
            "X-25": ("en", "Change"),
            "X-26": ("uk", "Змінити"),
        }
        for cid, (lang, witness_text) in contradicting_expected.items():
            c = self.cases[cid]
            self.assertEqual(c["lang"], lang, cid)
            self.assertEqual(c["claims"][0]["witness"]["text"], witness_text, cid)
            self.assertEqual((c["expected_verdict"], c["expected_reason"]), ("unconfirmed", "contradicting_claims"), cid)

    def test_phase_b_trailing_prohibition_and_effective_polarity_controls(self):
        for cid, lang in (("N-05", "en"), ("N-06", "uk")):
            c = self.cases[cid]
            self.assertEqual(c["lang"], lang, cid)
            self.assertEqual((c["expected_verdict"], c["expected_reason"]), ("excluded", "prohibited"), cid)
        w06 = self.cases["W-06"]
        self.assertEqual((w06["expected_verdict"], w06["expected_reason"]), ("unconfirmed", "contradicting_claims"))
        self.assertEqual({cl["polarity"] for cl in w06["claims"]}, {"affirmed", "negated"})


class SpecConsistencyTest(unittest.TestCase):
    def test_spec_names_every_invariant_and_enumeration_used_by_fixtures(self):
        text = SPEC.read_text(encoding="utf-8")
        for i in INVARIANTS:
            self.assertIn(f"| {i} |", text)
        for token in (REASONS - {"ok"}) | VERDICTS | ACTIONS | (POLARITY - {"uncertain"}):
            self.assertIn(token, text, token)
        self.assertIn("DRAFT_V2", text)
        self.assertRegex(text, r"no witness → `abstain`")

    def test_spec_defines_the_g1_evidence_model(self):
        text = SPEC.read_text(encoding="utf-8")
        for needle in ("TaskIntentEvidence", "deterministic_construction", "trusted_confirmation", "leftmost-longest",
                       "can only restrict, never confirm", "Unicode code-point"):
            self.assertIn(needle, text, needle)

    def test_spec_defines_the_g10_trust_model(self):
        text = SPEC.read_text(encoding="utf-8")
        for needle in ("host_authenticated", "single_task", "episode_digest", "cannot tell whether a human or an agent",
                       "Derived safety gates are evaluated on the task", "confirmation_invalid", "audit journal",
                       "confirmation_delivered_via_host_channel", "attested_issuer_id",
                       "Deterministic Stage 5 reason boundary", "whole-token"):
            self.assertIn(needle, text, needle)
        self.assertNotIn("reserved", text.split("### 2.4")[1].split("## 3.")[0].split("Open points")[0].replace("Open points",""))

    def test_spec_defines_the_mandatory_order_and_verdict_semantics(self):
        text = SPEC.read_text(encoding="utf-8")
        for needle in ("Task-text contradiction scan", "I-13", "never from the task", "A question always wins over a conditional form",
                       "A claim that a stage rejected is not evaluated by later stages", "Known cost",
                       "every** rejected claim is an exclusion", "rejected claim contributes nothing", "per claim",
                       "The order is mandatory", "primary_reason", "claim_reason", "A stage can only reduce confidence", "Aggregation across claims",
                       "never best-effort parsed", "proved", "no_applies_when", "Stage 3 reading rules", "no normalisation of any kind",
                       "clause prefix", "Allowed command lead-in", "Cancellation / retraction",
                       "verdict-matching", "trusted host_context"):
            self.assertIn(needle, text, needle)
        self.assertNotIn("`uncertain_polarity`,", text.split("## 4.")[1].split("| `reasons`")[0])
        self.assertRegex(text, r"\| I-12 \| Determinism \|.*host_context")

    def test_spec_defines_round4_deterministic_profile_and_stage4b_rules(self):
        text = SPEC.read_text(encoding="utf-8")
        for needle in (
            "deterministic_v2",
            "deferred_host_confirmation",
            "deterministic_witness",
            "host_attested",
            "caller_asserted",
            "Deferring Stage 6 does not resolve future host authority",
            "Non-double-counting",
            "never supplies positive applicability evidence",
            "Prohibition strengthening",
            "`forbidden`",
            "`ні за яких умов`",
            "effective polarity",
        ):
            self.assertIn(needle, text, needle)

    def test_spec_states_it_has_no_implementation(self):
        text = SPEC.read_text(encoding="utf-8")
        self.assertIn("No matcher is implemented", text)
        self.assertEqual(re.findall(r"^```python", text, re.M), [])


if __name__ == "__main__":
    unittest.main()
