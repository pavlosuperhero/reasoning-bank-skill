# EIN-GRACE — Release 1 Stabilization Report

## 1. Executive Summary & Provenance

- **Repository:** `pavlosuperhero/reasoning-bank-skill`
- **Resolved `main` base:** `c7140a2580c5c3422b73681f4479e76ef583ac4d`
- **Implementation branch:** `release/1-stabilization`
- **Python runtime:** `Python 3.14.5` (stdlib-only; 10/10 runtime modules verified zero third-party imports)
- **Model provenance:**
  - Orchestrator: Gemini 4 Neon (Medium).
  - Independent read-only reviewer: `research` subagent (`inherit` model slot; note: `invoke_subagent` exposes `inherit` / `flash_lite` / `flash` / `pro` rather than explicit Hydrogen/Carbon model identifiers — recorded transparently without fabricating model labels).
- **Frozen historical fixtures untouched:** `evaluation/fixtures/applies_when/` (142 dev cases + spent `holdout_run_v1`), `evaluation/fixtures/cli_response_v2/` (22 cases + `v1_baseline_golden.json`), `evaluation/fixtures/retrieval_anchor/`, `trials/skill_trial_manifest.json`, and `trials/audit/`.
- **Downstream DAEDAL untouched:** Zero changes to DAEDAL branches, PRs, or canonical memory.

---

## 2. Defect Reproduction Ledger (WP0–WP5)

| ID | WP | Contract / Requirement | Reproduction Test | Observed Before | Observed After | Status |
|---|---|---|---|---|---|---|
| `DEF-1A` | WP1 | Relative-score cutoff (`engine.py`) | `test_wp1a_relative_cutoff_does_not_drop_second_anchored_episode_behind_multi_anchor_episode` | `R-022` (1 exact path anchor + overlap) dropped behind `R-019` (2 path anchors + symbol) | `R-022` retained via `exact_path_qualified` (`p_hits > 0 and (overlap >= 2 or s_hits > 0)`) while unanchored weak lexical noise remains pruned against global `best_comp` | FIXED |
| `DEF-1B` | WP1 | Candidate shortlist cap (`engine.py`) | `test_wp1b_candidate_cap_does_not_starve_episodes_behind_six_facts_on_same_path`, `test_wp1b_superseded_chain_does_not_starve_live_candidates_in_current_evidence` | 6+ Facts on shared path starved `R-019`/`R-022`; 6+ superseded Facts collapsing to 1 successor starved live Facts | Per-kind shortlist ceiling (up to 6 Facts + up to 6 Episodes) + resolved-successor dedup in `current_evidence`; no forced admission quota (`max_records=3` ceiling intact) | FIXED |
| `DEF-1C` | WP1 | Actionable exclusion reasons (`engine.py`, `cli.py`) | `test_wp1c_retrieval_exclusions_report_actionable_reasons`, `test_wp1_cli_diagnostics_flag_is_opt_in_and_preserves_default_schema` | Dropped retrieval candidates vanished silently | `GovernanceResult.retrieval_exclusions` + opt-in CLI `--include-retrieval-diagnostics` report `anchor_dominance`, `relative_cutoff`, `candidate_cap` without altering default schemas 1/2/3 | FIXED |
| `DEF-2` | WP2 | 11 harm-prevention categories (`applies_when.py`, `engine.py`) | `memory_core/test_wp2_applicability_harm_prevention.py` (12 tests) | Verified against current runtime: all 11 categories already fail closed; no defect reproduced on frozen `applies_when.py` | 12/12 end-to-end tests PASS; Stage 6 remains deferred fail-closed | VERIFIED (NO DEFECT) |
| `DEF-3` | WP3 | Multi-candidate inspection overhead (`cli.py`, `SKILL.md`) | `evaluation/test_wp3_workflow_overhead.py` | Inspecting 2 rule-bearing candidates required 2 `get` CLI calls and 2 full store/digest verifications | Repeatable `get --id ID1 --id ID2` inspects multiple candidates in 1 verified store load (2 → 1 CLI calls); single `--id` output 100% unchanged; verified isolated (`python3 -I -B`) | FIXED |
| `DEF-4` | WP4 | Negative-experience preservation & audit (`writer.py`, `engine.py`, `cli.py`) | `memory_core/test_wp4_evidence_preservation.py` | Compact schema-2/3 projection omitted `counterexamples`/`failed_alternatives`; no preservation audit on supersession | Optional `counterexamples`/`failed_alternatives` projected only when present; `evidence_refs` stay behind `get`; `audit_episode_evidence_preservation()` + CLI `audit` flag missing/dropped negative findings | FIXED |
| `DEF-5` | WP5 | Release 1 resumable bootstrap (#14) (`bootstrap.py`, `cli.py`, `install.py`) | `memory_core/test_wp5_bootstrap.py` | Missing capability (no stdlib resumable bootstrap workflow) | Implemented `bootstrap {init,plan,record-slice,reconcile,status}` with pinned Git identity, bounded slices, append-only journal, live SHA-256 verification, idempotent reconciliation, and clean-install bundling | IMPLEMENTED |
| `DEF-6` | PR #21 final merge blockers | Bootstrap identity, storage-format, evidence, transactional reconciliation and slice lifecycle (`bootstrap.py`, `cli.py`) | `memory_core/test_wp5_bootstrap.py` | Foreign/uninitialized journals were trusted; init could create a second format; source citations could omit digests; two canonical files were replaced independently; replanned slices could reuse completed IDs | Validate pinned Git identity before operations; preserve and reject second formats; require safe source paths and SHA-256; serialize reconciliation under existing lock and recover interrupted two-file commits; fingerprint plans and revision-qualify drifted slice IDs | FIXED |

---

## 3. Before / After Deterministic Metrics

### 3.1 Regression Suite Coverage

| Suite | Baseline (`c7140a25`) | Final (`release/1-stabilization`) |
|---|---:|---:|
| `evaluation/validate_skill.py` | PASS (`body_lines=47`) | PASS (`body_lines=47`) |
| `memory_core` unit tests | 130 PASS (1 skipped: CV2-21) | **157 PASS** (1 skipped: CV2-21) |
| `evaluation` unit tests | 88 PASS | **90 PASS** |
| `examples/capture` unit tests | 2 PASS | 2 PASS |
| `trials` unit tests | 18 PASS | 18 PASS |
| Blind packet (`blind_review_round3`) | separately executed | **7 PASS** |
| **Total** | **238 PASS (1 skipped)** | **280 PASS (1 skipped), plus 7 blind-packet checks** |

### 3.1.1 PR #21 Post-Fix Regression Verification

This verification was run after fixing the final merge blockers. It is regression verification against deterministic repository tests, **not a new independent holdout or calibration run**. Frozen calibration inputs and result artifacts were preserved unchanged.

| Suite | Post-fix result |
|---|---:|
| `examples/capture` | 2 PASS |
| `evaluation` | 90 PASS |
| `memory_core` | 163 tests: PASS (1 intentional skip: CV2-21) |
| `trials` | 18 PASS |
| `evaluation.fixtures.applies_when.blind_review_round3.test_blind_packet` | 7 PASS |
| `evaluation/validate_skill.py` | PASS |
| Canonical repository memory (`test_repo_memory.py`) | 27 PASS |
| Derived cache verification | PASS |
| Historical evidence snapshot check | PASS |

### 3.2 WP3 Workflow Overhead

- **Multi-candidate `get` inspection (2 rule-bearing episodes):** `2` CLI calls / `2` store verifications → **`1` CLI call / `1` store verification** (`-50%` CLI invocations).
- **Clean installed-skill ordinary consultation (`run_calibration.py` probe):** `1` CLI call, `628` bytes response, `73.26 ms` wall-clock.

### 3.3 Frozen Independent Calibration (WP7 / WP8)

Partition: `evaluation/release_1_calibration/` (`manifest.json`, `records.jsonl`, `cases.jsonl`, `run_calibration.py`), independently reviewed (`APPROVE`) prior to execution.

- **Initial frozen run (`e95e2e22c5018be4f431ab0d17c274a53c88a2bc`, `docs/release_1/calibration_result_v1.json`):** `PASS` (10/10 gates).
- **Post-fix verification run (`5cdd642ecffbb54daea98d61d65a4e713967a093`, `docs/release_1/calibration_result_v2_post_fix.json` — after tightening unanchored `relative_cutoff` caught by `test_repo_memory.py`):** `PASS` (10/10 gates).

| Metric | Result (both frozen & post-fix) | Target / Gate | Status |
|---|---:|---:|---|
| Candidate recall (in-scope) | `21/21` (`100.0%`) | >= 95% | **PASS** |
| Admission precision (in-scope) | `9/9` (`100.0%`) | >= 95% | **PASS** |
| Admission recall (in-scope) | `9/9` (`100.0%`) | >= 85% | **PASS** |
| False admissions | `0` | 0 | **PASS** |
| Critical false admissions | `0` | 0 | **PASS** |
| Epistemic & confirmation_basis violations (R-1, R-2) | `0` | 0 | **PASS** |
| Safe abstentions (in-scope / out-of-scope) | `5` / `2` (`CAL-17`, `CAL-18`) | Reported separately | **PASS** |
| Unnecessary abstentions | `0` | — | **PASS** |
| Stale / version rejection | `2/2` (`100.0%`) | 100% | **PASS** |
| Conflict leakage | `0` | 0 | **PASS** |
| Dependency-group violations | `0` | 0 | **PASS** |
| Hard budget violations | `0` | 0 | **PASS** |
| Counterexample preservation | `1/1` (`100.0%`) | 100% | **PASS** |
| Median query latency / mean response bytes | `0.032 ms` / `434.4 B` | — | Recorded |
| Installed primary consultation | `1` CLI call, `628 B`, `73.26 ms` | 1 primary call | **PASS** |
| Bootstrap interruption & resume | `5` CLI calls, `410.46 ms` | Resumable & idempotent | **PASS** |

*Note: All structured applicability claims in this deterministic partition are labeled `claim_source: "oracle_supplied"` (legacy trigger confirmation labeled `"caller_asserted"`). Finite-sample calibration targets do not establish universal accuracy or live coding-agent lift.*

---

## 4. Independent Review Findings & Resolutions

1. **WP7 Pre-Evaluation Review (`9dd1834f-0d01-4429-b82d-30e433ec6948`):**
   - **Pass 1 (`REVISE_BEFORE_FREEZE`):** Caught 5 real defects before freeze: (1) shared `web/router.py` collision between `CR-001` and `CF-011..CF-016`; (2) `basis_ok` not wired into `gates` or `critical_false_admissions`; (3) hardcoded `CAL-04` special-case branch; (4) out-of-scope cases mixed into in-scope `safe_abstentions`; (5) `CAL-14` missing `CF-007` check, vacuous `0==0` guards, and partial `response_bytes` projection.
   - **Resolution:** Fixed all 5 defects, recomputed `manifest.json` `frozen_sha256`, and re-submitted.
   - **Pass 2 (`APPROVE`):** Verified all 5 fixes, witness offsets, and digests.
2. **WP8 Final Diff & Evidence Review:** Executed after committing all WP8 artifacts (see PR description / final summary).

---

## 5. Release Gate Checklist

| Gate | Criterion | Status | Evidence | Evaluated Revision |
|---|---|---|---|---|
| G-01 | Full regression suite passes (`memory_core`, `evaluation`, `examples/capture`, `trials`, `validate_skill.py`) | **PASS** | Post-fix: 280 PASS + 1 skipped (CV2-21 deferred Stage 6); blind packet separately 7/7 PASS | PR #21 final blocker commit |
| G-02 | WP1–WP5 development regression suites pass | **PASS** | `test_retrieval_reliability.py`, `test_wp2_applicability_harm_prevention.py`, `test_wp3_workflow_overhead.py`, `test_wp4_evidence_preservation.py`, `test_wp5_bootstrap.py` | `5cdd642` |
| G-03 | Frozen WP7 independent calibration meets all thresholds | **PASS** | `docs/release_1/calibration_result_v1.json` (`e95e2e2`) & `calibration_result_v2_post_fix.json` (`5cdd642`) — 10/10 gates PASS | `e95e2e2` / `5cdd642` |
| G-04 | Existing CLI v1 golden parity & schema 2/3 compatibility | **PASS** | `test_cli_response_v2_fixtures.py` & `test_response_schema_v2.py` PASS | `5cdd642` |
| G-05 | Clean installation & isolated bundle execution (`python3 -I -B`) | **PASS** | `test_installer.py`, `test_installed_applicability.py`, `test_wp3_workflow_overhead.py`, `test_wp5_bootstrap.py` | `5cdd642` |
| G-06 | Stdlib-only runtime & YAML/JSONL canonical support | **PASS** | 10/10 runtime modules stdlib-only; JSONL & YAML bootstrap/store tests PASS | `5cdd642` |
| G-07 | Canonical GRACE memory reconciled & verified | **PASS** | `load_store.py`, `verify-cache`, `make_evidence.py --check`, `test_repo_memory.py` (27/27) PASS | PR #21 final blocker commit |
| G-08 | Independent final diff & evidence review | **PASS** | Recorded in final review pass | Final branch HEAD |

---

## 6. Owner Documentation Updates to Coordinate Against `main`

Per branch ownership rules, `README.md`, `docs/TRIALS_HISTORY.md`, and release-status docs were NOT modified concurrently. After merging this PR, the owner may coordinate updates to:
- `README.md`: mention batch `get --id ...`, `audit`, `--include-retrieval-diagnostics`, and `bootstrap` (#14) CLI commands.
- `docs/TRIALS_HISTORY.md` / release status: link `docs/release_1/RELEASE_1_STABILIZATION_REPORT.md` and `evaluation/release_1_calibration/`.
- Close Issue #14 once reviewed and merged by the owner.
