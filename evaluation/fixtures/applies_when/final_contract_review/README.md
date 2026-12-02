# Phase B Final Contract & Trust-Boundary Independent Review (`RBS-PR3`)

**Independent Review Recommendation:** **`GO`** for owner specification approval gate (0 open P0/P1 specification defects; bounded initial verifier profile `deterministic_v2` internally consistent; no runtime verifier implemented; holdout closed).

---

## 1. Review Architecture & Provenance

This targeted independent review audited the Round 4 adjudicated applicability contract (`memory_core/CONTRACT_v2_applies_when.md`), adjudication record (`adjudication_blind_round4.json`), acceptance partition (`acceptance_partition.json`), adversarial controls (`cases.jsonl`), structural suite (`evaluation/test_applies_when_fixtures.py`), frozen manifest (`FROZEN_SHA256.json`), and pure-function verifier implementation plan (`docs/research/applies-when-verifier-implementation-plan.md`).

Consistent with PR #3 authorization boundaries, **no full-corpus blind review was repeated**, **zero paid inference was incurred**, and **historical Round 3 and Round 4 archives remain preserved byte-for-byte unchanged**.

Two complementary independent layers ran against the frozen candidate:

1. **Layer 1 — Strictly Read-Only Specification & Trust-Boundary Audit (`independent-reviewer`, `pro` tier):**
   - **Pass 1 (on initial Phase A frozen candidate `87a8be727d994c0d57a3e29b545358b9ac531b88`):** Returned **`NO-GO`** and caught three genuine specification/plan defects before implementation:
     - **P0 #1 (`CONTRACT` §2.3.3 vs §2.2 L110):** `forbidden` and `ні за яких умов` appeared in §2.2 L110 but were omitted from §2.3.3 Negation, allowing trailing prohibitions (`"Changing proposal scoring is forbidden."`) to slip to `verified/ok`.
     - **P0 #2 (`W-06` Stage 4 Level 2):** `CONTRACT` §2.2 L99 said *"Opposite derived polarity"* instead of *"Opposite effective polarity"* (L85), which caused the initial verifier plan (§3.4) to emit a false `verified/ok` on frozen fixture `W-06`.
     - **P1 #3 (`CONTRACT` §2.3.2 L201):** `explain_only` wording referenced `"or the task"` and `"interrogative"`, contradicting Stage 3 reading rules (`L111–L113`).
     - *(Also flagged pre-existing untracked `memory_core/applicability.py` on disk pending `git ls-tree` verification; cleared by `git ls-tree` proving zero runtime verifier files exist in the committed candidate tree.)*
   - **Remediation Pass 1 (committed and refrozen at `99e2214724cf713b68005a6b1f0784c9229abb8a`):** Closed all three P0/P1 defects plus all P2 plan precision notes, added regression controls `N-05` and `N-06` (bringing the development corpus to **142 cases = 117 original byte-for-byte + 25 Round 4 adversarial controls**, partitioned disjointly and exhaustively into **131 `deterministic_v2` + 11 `deferred_host_confirmation`**), recorded `BR4-4` in `adjudication_blind_round4.json`, refrozen `FROZEN_SHA256.json` (`10/10`), and verified `121/121` unit tests + `validate_skill.py`.
   - **Pass 2 (re-audit on `99e2214724cf713b68005a6b1f0784c9229abb8a`):** **5/5 Gates PASS (`0 open P0/P1 defects`) — Verdict: `GO`**.

| Audit Gate | Pass 1 (`87a8be72`) | Pass 2 (`99e22147`) | Key Verified Evidence |
| --- | :---: | :---: | --- |
| **Gate 1 — Stage 5b / Stage 6 Authority & `deterministic_v2` (`BR4-1` + `BR4-4`)** | FAIL | **PASS** | `CONTRACT` §2.2 L85/L87–88/L95/L99, §2.3.2 L201, §2.3.3 L207–208, §2.4, §2.5; controls `C-19`–`C-30`, `N-05`, `N-06`, `W-06` |
| **Gate 2 — Stage 4b / E-09 Multiplicity, Precedence & Non-Double-Counting (`BR4-2`)** | PASS | **PASS** | `CONTRACT` §2.2 L83/L93; controls `E-09`, `E-28`, `X-19`–`X-28`, `E-19`, `X-13`, `X-16`–`X-18` |
| **Gate 3 — LLM Reviewer Errors Separated from Spec Defects (`BR4-3`)** | PASS | **PASS** | `W-01`, `E-12`, `V-03` preserved untouched; spec not tuned for LLM agreement |
| **Gate 4 — Exact Partition & Historical Archive Preservation** | PASS | **PASS** | `117` original lines preserved byte-for-byte; `142 = 131 + 11` exact/disjoint/exhaustive; `70/70` Round 4 + Round 3 archive checks pass |
| **Gate 5 — Verifier Plan & Authorization Boundaries** | FAIL *(no-shell check)* | **PASS** | `git ls-tree` proves zero runtime verifier files committed; holdout closed; `R-007` inactive; v1 & CLI schema v2 compatibility preserved |

2. **Layer 2 — Cross-Family Stateless Targeted Control Review (Local LM Studio `qwen/qwen3.6-35b-a3b`, zero paid inference):**
   - **Preregistered 33-Control Run (on `87a8be727d994c0d57a3e29b545358b9ac531b88`):**
     - Scope: 23 Round 4 adversarial controls (`C-19`–`C-30`, `E-28`, `X-19`–`X-28`) + 10 baseline anchors (`E-09`, `E-12`, `E-19`, `E-25`, `E-26`, `E-27`, `V-03`, `W-01`, `C-05`, `H-02`).
     - Protocol: 33 stateless, tool-free, single-case anonymized JSON-schema requests (`temperature=0`, `reasoning_effort="none"`), plus 1 format-recovery pass (`max_tokens=1800`) for 5 truncated rationales (`TR-005`, `TR-019`, `TR-020`, `TR-023`, `TR-030`) with all 33 first-pass raw bodies preserved untouched in `raw/`.
     - Full-denominator results (`targeted_comparison.json`):
       - Decoded cleanly: **`33/33`** (`28` first pass + `5` format recovery)
       - False verified: **`0/30`** (0% false confirmations across all 30 non-verified controls)
       - Verdict agreement: **`32/33`** (97.0%)
       - Exact verdict & reason agreement: **`26/33`** (including **`12/12` = 100% exact match** on all Stage 5b/6/delivery/escalation controls `C-19`–`C-30` plus `C-05`, `H-02`, `E-09`, `E-19`, `E-25`–`E-28`, `E-12`)
       - Self-reported spec ambiguity: **`33/33 none`** (`0 low`, `0 medium`, `0 high`)
       - Local token usage: `477,440` prompt + `13,278` completion (first pass) + `73,373` prompt + `559` completion (5-case retry) = `564,650` local tokens; **`$0.00` paid API spend**.
   - **Post-Remediation 3-Case Delta Run (on `99e2214724cf713b68005a6b1f0784c9229abb8a`, `delta_review.json`):**
     - Controls: `N-05`, `N-06`, `W-06`.
     - Results: **`3/3` exact verdict & reason match**, **`0/3` false verified**, **`3/3` `spec_ambiguity: none`**.

---

## 2. Classification of the 7 Cross-Family Discrepancies (0 Spec Defects)

Per `BR4-3`, every discrepancy in `targeted_comparison.json` was audited against the literal contract text to separate LLM reviewer execution errors from genuine specification defects. **All 7 are confirmed LLM reviewer execution errors; none indicates a specification defect and the contract was not altered to chase Qwen agreement:**

| Case (`Blind ID`) | Expected (`deterministic_v2`) | Qwen Output | Diagnosis (LLM Execution Error vs Spec Defect) |
| --- | --- | --- | --- |
| `V-03` (`TR-005`) | `verified / ok` | `unconfirmed / uncertain_intent` | **LLM nondeterminism / execution error:** Qwen misread `"Do not change logging"` (which has explicit non-pronoun object `logging`, explicitly cited as the 4b(d) unrelated-clause example) as a 4b(c) cancellation marker, while scoring identical input `E-12` correctly as `verified / ok`. |
| `W-01` (`TR-026`) | `unconfirmed / witness_not_in_task` | `unconfirmed / binding_failed` | **LLM JSON-order execution error:** Qwen emitted `binding_failed` before reasoning, then in its own `rationale` field explicitly proved `task[0:27] != witness.text` and concluded *"The primary reason for the set is `witness_not_in_task`."* |
| `X-25` (`TR-008`) | `unconfirmed / contradicting_claims` | `unconfirmed / uncertain_intent` | **LLM JSON-order execution error:** Qwen emitted `uncertain_intent` before reasoning, then in its own `rationale` explicitly derived *"4b(a) triggers... The precedence rule is clear: 4b(a) blocks first. Thus, the verdict is `unconfirmed` with reason `contradicting_claims`."* |
| `X-26` (`TR-023`) | `unconfirmed / contradicting_claims` | `unconfirmed / uncertain_intent` | **LLM execution error:** Qwen misclassified UK negated action+target clause `"Не змінюй підрахунок proposal scoring"` as a 4b(c) cancellation marker instead of 4b(a) recognized contradiction. |
| `X-19` (`TR-030`) | `unconfirmed / uncertain_intent` | `unconfirmed / binding_failed` | **LLM execution error:** Qwen ignored that the single target mention lies in a **different clause** (explicitly rejected by Stage 4b(b)(iii)) and jumped to Stage 5a. |
| `X-20` (`TR-020`) | `unconfirmed / uncertain_intent` | `unconfirmed / binding_failed` | **LLM execution error:** Same as `X-19` on UK parity; Qwen ignored cross-clause locality in 4b(b)(iii). |
| `X-24` (`TR-029`) | `unconfirmed / uncertain_intent` | `unconfirmed / binding_failed` | **LLM counting error:** Qwen miscounted 2 distinct occurrences (`підрахунок proposal scoring` in Clause 0 + `proposal scoring` in Clause 1) as "only one occurrence". |

---

## 3. Archived Review Artifacts in This Directory

- `preregistration.json` — Preregistered 33-control targeted protocol pinned to `87a8be72`
- `targeted_rules.md` — Anonymized §2–§5 rules extract supplied to Qwen
- `targeted_packet.jsonl` — Anonymized 33-case packet (zero ground-truth fields)
- `mapping_key.json` — Bijection `TR-001`..`TR-033` → case IDs
- `raw/` + `raw_sha256.json` — All 33 unmodified first-pass raw HTTP responses and SHA-256 digests
- `raw_retry/` + `retry_manifest.json` — 5 format-recovery raw HTTP responses and SHA-256 digests
- `targeted_comparison.json` — Full-denominator 33-control offline scoring report
- `raw_delta/` + `delta_review.json` — Post-remediation 3-case delta check (`N-05`, `N-06`, `W-06`) pinned to `99e22147`
- `README.md` — This consolidated Phase B review report
