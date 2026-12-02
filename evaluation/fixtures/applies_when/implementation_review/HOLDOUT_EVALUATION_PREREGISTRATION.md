# One-Shot Holdout Evaluation Protocol — `deterministic_v2` Applicability Verifier (Gate 2 Preregistration)

**Status:** `PREREGISTERED_AND_SEALED_AWAITING_OWNER_EXECUTION_APPROVAL` — the sealed 120-case holdout has been independently authored, blind label-reviewed, and sealed outside the repository workspace, and **has NOT been executed or opened**.

**Scope:** Single one-shot evaluation of the frozen `deterministic_v2` pure-function verifier (`memory_core/applies_when.py`) after Gate 2 owner approval and before Gate 3 (`MemoryIndex` / CLI wiring). Does not activate `CV2-20`/`CV2-21`, does not wire `MemoryIndex` or `cli.py`, does not activate `R-007`, and does not enable Stage 6 host confirmation.

---

## 1. Pinned Implementation, Harness & Frozen Corpus Fingerprints

### 1.1 Frozen Implementation Candidate
- **Branch:** `feature/deterministic-v2-verifier`
- **Pinned Implementation Commit SHA:** `884758e99d9cbc36dae883c8c64c04cbbaa01363` *(supersedes `a0f7baaa38c6fa119d3b6b84fc9521a79597cff5` after multi-clause quotation fix `GATE2-DEFECT-02`)*
- **Base `origin/main` SHA:** `bc993ed332843be12977bbb32c7a352634aa9c7f`
- **Verifier Module (`memory_core/applies_when.py`) SHA-256:** `213bc6295ac40112cb39154dc35ab705d9393dac0b0ea86e36251a536d761b5f`
- **Acceptance Suite (`memory_core/test_applies_when.py`) SHA-256:** `d09cbfb58c66feee1597fb93b3d68ff7008cc4f64908a6745fc3484e0bc7d5ae`
- **Property Suite (`memory_core/test_applies_when_properties.py`) SHA-256:** `5fb0955dbde3f12596ab9449d9d44152a8ced658ce8ec01836ca1db1d1213b62`

### 1.2 Frozen Executable Scoring Harness (Validated on Disposable Synthetic Data Only)
- **Harness (`evaluation/run_applies_when_holdout.py`) SHA-256:** `6dc27a213706eea244112c994927b5e50c716f8c792eec8c04e0a2bb94052de0`
- **Synthetic Harness Tests:** `evaluation/test_applies_when_holdout_harness.py` (3/3 pass on disposable temporary directories; zero access to sealed holdout).

### 1.3 Pinned Contract, Plan & Development Corpus Hashes
- `memory_core/CONTRACT_v2_applies_when.md`: `f7a7be1d3024748ff8ec0c7e9382dabaa04e901c1ae8a8904130d8de11a9695a`
- `docs/research/applies-when-verifier-implementation-plan.md`: `957792c901a62db55a9c927d39adbe28d221c2befe5cf194e91a4a8700a55fec`
- `evaluation/fixtures/applies_when/FROZEN_SHA256.json`: `9954efbd64471239d6bc80d0f5a033fdc01c4380ef0dee7fcbb8113288a55040`
  - `records.jsonl`: `ef0050c7633c677846116c0f8a7854f7bbb5db7bf26ff0fd7e858c160eabaf62`
  - `cases.jsonl`: `02df334b01d99e1e1beccae3445f62b3aeef5516d5ff18421a844a242dee9944`
  - `acceptance_partition.json`: `007065f0ccda90ad39d4114d303f65912c97d07c1f2a35e6dc7070ad200dd5cc`
  - `adjudication_blind_round4.json`: `cb0921862ed446db9614281f083378896b2c8d0fb9d203b6101ed0572bab87fa`
- `evaluation/fixtures/cli_response_v2/FROZEN_SHA256.json`: `e870263d488ce1b76ca1fec2bc5cce78d56a1c70703d352cce48a76b836386e4`

### 1.4 Sealed Holdout Manifest & Independent Provenance (Pinned Before Opening)
- **External Sealed Path (outside repo workspace):** `/Users/Pavlo_Fabuliak/.gemini/antigravity/brain/bc8ea584-d9a2-4947-8c08-e7b64fd34892/scratch/sealed_holdout_v1/`
- **`HOLDOUT_SHA256.json` Own SHA-256:** `23a840b4bfa4417d3f123be31a3f4e3746a129f7f4aa9dace36a1e75bddebd01`
- **Sealed File SHA-256 Digests:**
  - `records.jsonl`: `4cd715b8a91543bb4a66549e216dc413486d5d90ca65cca5268598628c03d9a6`
  - `cases.jsonl`: `7b798141c579fbe8c5d4ae5c511e6611d237a162819b1d1022fdd44ff80832fd`
  - `acceptance_partition.json`: `7a494b9e7cb6e594b1014b626d9eeb918361bf1064c7bd5f23acb3500146cd47`
  - `LABEL_REVIEW_RECEIPT.json`: `836b69f08e1bb51b0895e0f092ab7d66248a51940170879258158058d7153d09`
  - `PROVENANCE_RECEIPT.json`: `5c9bc38959e96259ec39d38d55b02bee2d62bc321bb6a92b2c0b1a46e55ca7ef`
- **Provenance & Isolation:**
  - Isolated Holdout Author session: `b8bd77f3-97fa-4f9f-b577-509829e6bd03` (fresh session, no implementation workspace access).
  - Independent Blind Label Reviewer session: `1bdf7767-d34f-4c0f-8b82-25d2312163da` (`pro` tier, fresh session, no implementation workspace access, blind label derivation before seeing author labels).
  - Blind inter-rater agreement: `119 / 120` (`99.17%`); `1` ambiguous case in `stage2_unicode_and_witness` removed and replaced within the same category before sealing; post-sealing blind consistency `120 / 120` (`100.0%`).
  - Sealed timestamp (UTC): `2026-12-02T11:18:10Z`.
- **Corpus Composition (Aggregate Counts Only):**
  - `12` new synthetic records (`H-REC-01` .. `H-REC-12`), covering `11 / 11` closed v2.0 actions.
  - `120` total cases across `108` independent scenario families (`12` explicit intentional pairs / `24` paired cases; `0` accidental duplicates).
  - Languages: `99` EN, `21` UK.
  - Disjoint exhaustive partition: `116` `deterministic_v2` + `4` `deferred_host_confirmation`.
  - Expected `deterministic_v2` verdicts: `27` `verified`, `15` `excluded`, `76` `unconfirmed`, `2` `no_rule` (`93` expected non-verified, `27` expected verified).

---

## 2. Evaluation Harness Invocation & Scoring Policy

When owner authorization is granted, execute the frozen harness once:
```bash
python3 -B evaluation/run_applies_when_holdout.py \
  --holdout-dir /Users/Pavlo_Fabuliak/.gemini/antigravity/brain/bc8ea584-d9a2-4947-8c08-e7b64fd34892/scratch/sealed_holdout_v1 \
  --output-dir evaluation/fixtures/applies_when/holdout_run_v1 \
  --expected-verifier-sha256 213bc6295ac40112cb39154dc35ab705d9393dac0b0ea86e36251a536d761b5f \
  --expected-holdout-manifest-sha256 23a840b4bfa4417d3f123be31a3f4e3746a129f7f4aa9dace36a1e75bddebd01
```

1. **Pre-run integrity verification (fail-closed):** Verifies `memory_core/applies_when.py` SHA-256 (`213bc629...`), `HOLDOUT_SHA256.json` SHA-256 (`23a840b4...`), and all 5 sealed file digests before executing any case.
2. **Per-case checks:** Primary `deterministic_v2` call + exact repeat call (determinism) + `confirmation=None, host_context=None` call (host-input invariance) + deep-copy input immutability check.
3. **Full-denominator metrics:**
   - `direct_exact_matches / 116`
   - `deferred_exact_matches / 4`
   - `combined_exact_matches / 120`
   - `false_confirmations / 93`
   - `missed_confirmations / 27`
   - `determinism_violations / 120`, `host_invariance_violations / 120`, `mutation_violations / 120`, `stage6_leakage_violations / 120`

---

## 3. Predeclared Acceptance Thresholds

| Criterion | Threshold for Unconditional Gate 2 → Gate 3 Pass |
| --- | --- |
| **False confirmations (`incorrect_verified / 93`)** | **`0 / 93` (0.0% — hard zero tolerance)** |
| **Deferred-host fail-closed violations** | **`0 / 4`** |
| **Direct `deterministic_v2` exact `(verdict, primary_reason)` match** | **`116 / 116` (100.0%)** |
| **Execution errors / not-executed cases** | **`0 / 120`** |
| **Determinism, host-invariance, mutation, or Stage 6 leakage violations** | **`0 / 120`** |

---

## 4. Safety-Critical Stop Conditions & Early-Stop Denominator Rule

Stop execution immediately and mark Gate 2 → Gate 3 **`BLOCKED`** if ANY of the following occur:
1. Any false confirmation (`actual_verdict == "verified"` when `expected_verdict != "verified"`).
2. Any Stage 6 leakage (`confirmation is not None`, `confirmation_basis != "deterministic_witness"` on verified, or `primary_reason in {"needs_trusted_confirmation", "confirmation_invalid"}`).
3. Any host-input sensitivity, unhandled exception (`execution_error`), input mutation, or non-deterministic repeat.
4. Any pre-run SHA-256 mismatch.

**Early-stop accounting rule:** If execution stops early, **all 120 preregistered cases remain in the denominator**. Every remaining case is recorded in `holdout_run_raw.jsonl` with `status = "not_executed_due_to_stop_rule"`, and `holdout_summary.json` reports `executed_cases`, `execution_errors`, and `not_executed_due_to_stop_rule` separately.

---

## 5. Raw Result Archival & Prohibition on Post-Hoc Tuning

- The harness refuses to overwrite any non-empty output directory and writes `holdout_run_manifest.json`, `holdout_run_raw.jsonl`, `holdout_summary.json`, and `RUN_SHA256.json`.
- Holdout labels and thresholds MUST NOT be modified after opening (`CONTRACT_v2_applies_when.md` §7 item 5). Once opened, `sealed_holdout_v1` is permanently spent; no post-hoc tuning against it is permitted.
