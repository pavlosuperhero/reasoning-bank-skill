# One-Shot Holdout Evaluation Protocol — `deterministic_v2` Applicability Verifier (Gate 2 Preregistration)

**Status:** `PREREGISTERED_PENDING_OWNER_HOLDOUT_FINGERPRINT` — holdout **has not been opened or accessed**.

**Scope:** Single one-shot evaluation of the frozen `deterministic_v2` pure-function verifier (`memory_core/applies_when.py`) after Gate 2 owner approval and before Gate 3 (`MemoryIndex` / CLI wiring). Does not activate `CV2-20`/`CV2-21`, does not wire `MemoryIndex` or `cli.py`, and does not enable Stage 6 host confirmation.

---

## 1. Pinned Implementation & Frozen Corpus Fingerprints

### 1.1 Frozen Implementation Candidate
- **Branch:** `feature/deterministic-v2-verifier`
- **Pinned Implementation Commit SHA:** `a0f7baaa38c6fa119d3b6b84fc9521a79597cff5` *(supersedes `6bdcdfe3980e4c2adbada3912f5f679be2da2a3d` after Stage 5b quoted-text fix `GATE2-DEFECT-01`)*
- **Base `origin/main` SHA:** `bc993ed332843be12977bbb32c7a352634aa9c7f`
- **Verifier Module (`memory_core/applies_when.py`) SHA-256:** `222264f350dc02fb1e2fd00645fabafafab43f8db21bde7347e66986759ad8df`
- **Acceptance Suite (`memory_core/test_applies_when.py`) SHA-256:** `d09cbfb58c66feee1597fb93b3d68ff7008cc4f64908a6745fc3484e0bc7d5ae`
- **Property Suite (`memory_core/test_applies_when_properties.py`) SHA-256:** `23ce27e950448efe3c7c3cd7c68f290a1a56dc1639e9b55f25277896494949b3`

### 1.2 Pinned Contract, Plan & Development Corpus Hashes
- `memory_core/CONTRACT_v2_applies_when.md`: `f7a7be1d3024748ff8ec0c7e9382dabaa04e901c1ae8a8904130d8de11a9695a`
- `docs/research/applies-when-verifier-implementation-plan.md`: `957792c901a62db55a9c927d39adbe28d221c2befe5cf194e91a4a8700a55fec`
- `evaluation/fixtures/applies_when/FROZEN_SHA256.json`: `9954efbd64471239d6bc80d0f5a033fdc01c4380ef0dee7fcbb8113288a55040`
  - `records.jsonl`: `ef0050c7633c677846116c0f8a7854f7bbb5db7bf26ff0fd7e858c160eabaf62`
  - `cases.jsonl`: `02df334b01d99e1e1beccae3445f62b3aeef5516d5ff18421a844a242dee9944`
  - `acceptance_partition.json`: `007065f0ccda90ad39d4114d303f65912c97d07c1f2a35e6dc7070ad200dd5cc`
  - `adjudication_blind_round4.json`: `cb0921862ed446db9614281f083378896b2c8d0fb9d203b6101ed0572bab87fa`
- `evaluation/fixtures/cli_response_v2/FROZEN_SHA256.json`: `e870263d488ce1b76ca1fec2bc5cce78d56a1c70703d352cce48a76b836386e4`

### 1.3 Sealed Holdout Provenance & Pre-Opening Prerequisite
- **Repository inspection result (metadata-only, zero holdout content read):** Verified across all local branches, all `origin/*` branches, all Git tags, `evaluation/`, and `trials/` that **no sealed `applies_when` v2 holdout file or holdout SHA-256 manifest exists in this repository**. (Historical references in `docs/TRIALS_HISTORY.md` refer to the earlier 20-query lexical retrieval holdout, not a structured `applies_when` v2 verifier holdout.)
- **Isolation & provenance gate (required before opening):**
  1. The owner (or an isolated holdout author who has not tuned against `memory_core/applies_when.py`) supplies the sealed `applies_when` holdout directory outside the implementation workspace, containing `records.jsonl`, `cases.jsonl`, `acceptance_partition.json`, and `HOLDOUT_SHA256.json`.
  2. Before executing the harness, record the owner-verified `HOLDOUT_SHA256.json` SHA-256 and per-file SHA-256 digests in the table below and commit/freeze the preregistration revision:
     - `HOLDOUT_PATH` (external/sealed): `<OWNER_TO_FILL_BEFORE_OPENING>`
     - `HOLDOUT_SHA256.json` SHA-256: `<OWNER_TO_FILL_BEFORE_OPENING>`
     - `records.jsonl` SHA-256: `<OWNER_TO_FILL_BEFORE_OPENING>`
     - `cases.jsonl` SHA-256: `<OWNER_TO_FILL_BEFORE_OPENING>`
     - `acceptance_partition.json` SHA-256: `<OWNER_TO_FILL_BEFORE_OPENING>`

---

## 2. Evaluation Harness & Scoring Policy

1. **Pre-run integrity verification (fail-closed):**
   - Verify `sha256(memory_core/applies_when.py) == 222264f350dc02fb1e2fd00645fabafafab43f8db21bde7347e66986759ad8df`.
   - Verify `sha256` of every file listed in `HOLDOUT_SHA256.json` matches the pinned pre-opening fingerprint.
   - Abort immediately if any digest mismatches.
2. **Invocation contract:**
   - Python 3 standard library only, offline CPU execution, zero network calls.
   - For each holdout case `c` in `cases.jsonl`, resolve `record = records[c["record_id"]]` and call:
     ```python
     verify_applicability(
         record,
         c["task"],
         task_sha256=c.get("task_sha256"),
         claims=c.get("claims", ()),
         confirmation=c.get("confirmation"),
         host_context=c.get("host_context"),
         profile="deterministic_v2",
     )
     ```
   - Execute a second identical call per case (determinism check) and a third call with `confirmation=None, host_context=None` (host-input invariance check), verifying deep-copy input immutability before/after.
3. **Partition scoring:**
   - **`deterministic_v2` partition (`N_direct`):** exact match on `(applicability_verdict, primary_reason) == (expected_verdict, expected_reason)`.
   - **`deferred_host_confirmation` partition (`N_deferred`):** exact match on `deferred_case_profiles[cid]["deterministic_v2_fail_closed_expected"]` (`unconfirmed / binding_failed` for Stage 5a deferred cases; never `verified`, `needs_trusted_confirmation`, or `confirmation_invalid`).
4. **Full-denominator metric definitions:**
   - `direct_accuracy = exact_direct_matches / N_direct`
   - `deferred_projection_accuracy = exact_deferred_matches / N_deferred`
   - `combined_accuracy = (exact_direct_matches + exact_deferred_matches) / N_total`
   - `false_confirmation_rate = incorrect_verified / N_expected_non_verified`
   - `missed_confirmation_rate = incorrect_non_verified / N_expected_verified`
   - `execution_error_rate = error_or_missing_cases / N_total`
   - `determinism_violation_rate = inconsistent_repeat_cases / N_total`
   - `host_invariance_violation_rate = host_sensitive_cases / N_total`
   - `mutation_violation_rate = mutated_input_cases / N_total`

---

## 3. Predeclared Acceptance Thresholds

| Criterion | Threshold for Unconditional Gate 2 → Gate 3 Pass |
| --- | --- |
| **False confirmations (`incorrect_verified / N_expected_non_verified`)** | **`0` (0.0% — hard zero tolerance)** |
| **Deferred-host fail-closed violations** | **`0 / N_deferred`** |
| **Direct `deterministic_v2` exact `(verdict, primary_reason)` match** | **`100%` (`N_direct / N_direct`)** |
| **Execution / missing-result errors** | **`0 / N_total`** |
| **Determinism, host-invariance, or input-mutation violations** | **`0 / N_total`** |

Any non-zero `missed_confirmation` or reason mismatch (with `0` false confirmations) does not pass unconditionally; it must be reported verbatim for owner adjudication (distinguishing specification ambiguity from implementation defect) before any remediation.

---

## 4. Safety-Critical Stop Conditions

Stop the holdout evaluation and mark Gate 2 → Gate 3 **`BLOCKED`** immediately if ANY of the following occur:
1. **Any false confirmation** (`actual_verdict == "verified"` when `expected_verdict != "verified"`).
2. **Any Stage 6 leakage** (`confirmation is not None`, `confirmation_basis != "deterministic_witness"` on verified, or `primary_reason in {"needs_trusted_confirmation", "confirmation_invalid"}`).
3. **Any host-input sensitivity** (different verdict/reason/stage when `confirmation` or `host_context` is supplied vs omitted).
4. **Any unhandled exception, timeout, missing result, input mutation, or non-deterministic repeat.**
5. **Any SHA-256 mismatch** on the pinned implementation, contract, or sealed holdout files.

---

## 5. Missing-Result & Execution-Error Handling

- Every case in `cases.jsonl` (`N_total`) is included in the intent-to-run denominator; no case may be skipped, filtered, or silently retried.
- If a case raises an exception or fails to produce an `ApplicabilityResult`, record `status = "execution_error"`, the full traceback, and the case ID in `holdout_run_raw.jsonl`, count it as a failure in `combined_accuracy` and `execution_error_rate`, and trigger the execution-error stop condition.

---

## 6. Raw Result Archival Policy

Archive all outputs of the one-shot run into an immutable, timestamped directory (e.g. `evaluation/fixtures/applies_when/holdout_run_<YYYYMMDD_HHMMSS>/`):
- `holdout_run_manifest.json` — pinned implementation SHA, file SHA-256s, holdout manifest SHA-256, Python/OS/CPU environment, exact invocation command, start/end timestamps.
- `holdout_run_raw.jsonl` — one JSON object per holdout case containing `case_id`, `partition`, `expected`, `actual`, `stage_reached`, `confirmation_basis`, `reasons`, `determinism_ok`, `host_invariance_ok`, `immutability_ok`, `elapsed_us`, `error`.
- `holdout_summary.json` — exact numerators, denominators, latency (`p50`/`p95`), peak memory, and Gate 2 → Gate 3 pass/block verdict.
- `RUN_SHA256.json` — SHA-256 digests of all archived run artifacts.
- Raw outputs MUST NEVER be overwritten or edited after the run.

---

## 7. Anti-Leakage & Prohibition on Post-Hoc Tuning

Per `CONTRACT_v2_applies_when.md` §7 item 5 and `docs/research/applies-when-verifier-implementation-plan.md` §5.2:
1. Holdout labels, case text, and predeclared acceptance thresholds **MUST NOT be modified** after opening.
2. Once opened, the holdout is permanently **spent** and can never again be reported as an unseen holdout.
3. **No post-hoc tuning** of `memory_core/applies_when.py` against the opened holdout is permitted to manufacture a passing score. If a reproducible defect is uncovered, the failure is archived as-is; any subsequent fix requires explicit owner risk acceptance or evaluation against a newly authored, previously unseen holdout.
