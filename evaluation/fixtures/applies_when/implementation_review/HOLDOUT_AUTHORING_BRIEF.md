# Isolated Holdout Authoring Brief — `deterministic_v2` Applicability Verifier

**Status:** `AWAITING_OWNER_APPROVAL` — do **not** author, seal, or execute the holdout until the owner approves this brief and assigns an isolated holdout author + independent label reviewer.

---

## 1. Objective & Isolation Firewall

Create a **sealed, unseen ~120-case holdout corpus** to perform a single one-shot evaluation of the frozen `deterministic_v2` pure-function applicability verifier (`CONTRACT_v2_applies_when.md` §2.5, §7 item 5).

### 1.1 Strictly Allowed Inputs (Only These)
The isolated holdout author and independent label reviewer may access **only**:
1. The approved normative contract: `memory_core/CONTRACT_v2_applies_when.md` (SHA-256 `f7a7be1d3024748ff8ec0c7e9382dabaa04e901c1ae8a8904130d8de11a9695a`).
2. The accepted record and claim schemas (§2.1, §2.3.1, §2.4.1–§2.4.2, §3, §4 of `CONTRACT_v2_applies_when.md`).
3. This holdout authoring brief (`HOLDOUT_AUTHORING_BRIEF.md`).
4. The preregistered evaluation policy (`HOLDOUT_EVALUATION_PREREGISTRATION.md`, excluding any implementation-specific counterexample references).

### 1.2 Strictly Forbidden Inputs (Zero Access)
Neither the holdout author nor the independent label reviewer may read, query, or execute:
- `memory_core/applies_when.py` or any verifier implementation code.
- `docs/research/applies-when-verifier-implementation-plan.md`, `memory_core/test_applies_when.py`, or `memory_core/test_applies_when_properties.py`.
- Existing development cases and labels (`evaluation/fixtures/applies_when/cases.jsonl`, `records.jsonl`, `acceptance_partition.json`, `blind_review_round*`, `adjudication_*.json`) beyond normative examples printed inside `CONTRACT_v2_applies_when.md`.
- Any implementation audit outputs (`qwen_audit_*.json`, `audit_adjudication.json`) or newly discovered implementation counterexamples (`counterexample_quoted_text.json`).
- Any execution results of the candidate verifier.

**Execution prohibition:** Neither the holdout author nor the independent label reviewer may run `memory_core/applies_when.py` at any point before sealing.

---

## 2. Corpus Design & Predeclared Sample Composition

### 2.1 Synthetic Records & Domain Diversity
- Author **6–8 brand-new synthetic episode records** (`H-REC-01` .. `H-REC-08`, plus one legacy record without `applies_when`, one unknown-version record e.g. `schema_version: 2`, one malformed-schema record, and one malformed-lexicon record) in domains completely distinct from the development records (e.g., cache eviction, migration scripts, telemetry export, index compaction, build artifacts, schema linting).
- Exercise **all 11 closed v2.0 actions** (`modify`, `perform`, `design`, `plan`, `measure`, `interpret`, `diagnose`, `pin`, `resume`, `compare`, `expand`) and diverse synthetic `[a-z][a-z0-9_]*` targets.
- Include **both English (`en`) and Ukrainian (`uk`)** lexicon forms and paired language-parity cases where supported by §2.3.3.

### 2.2 Target Composition (~120 Novel Cases)

| Category | Target Count | Required Coverage |
| --- | :---: | --- |
| **1. Positive supported constructions (`verified / ok`)** | 22 | Bare command, `please` / `будь ласка` lead-in, 0–2 allowed gap function words, trailing text, multi-clause with unrelated negated clause, EN + UK parity, nested same-target lexicon forms resolved leftmost-longest |
| **2. Stage 3 safety exclusions & questions** | 18 | Plain negation (`excluded / negated`), strengthened prohibition (`excluded / prohibited`), `explain_only` (`excluded / explain_only`), `hypothetical_only` (`excluded / hypothetical_only`), explain+historical (`unconfirmed / uncertain_intent`), interrogative/modal/`?` questions (`unconfirmed / uncertain_intent`), conflicting readings in one clause (`unconfirmed / uncertain_intent`), EN + UK |
| **3. Stage 4 & Stage 4b consistency / contradiction / cancellation** | 18 | Intra-claim restrictive hints (`uncertain`, `negated`, `explain_only`), inter-claim effective polarity conflict, Stage 4b(a) recognized contradiction in another clause (full & truncated witness), Stage 4b(c) cancellation/retraction & targetless anaphoric negation (`Don't do that`, `Скасуй це`), Stage 4b(b) repeated target multiplicity (`K >= 2`), external-clause target (`K == 1` outside witness in different clause), narrow `E-09` single-clause truncation (`binding_failed`) |
| **4. Stage 5a binding & Stage 5b syntax / quoting** | 20 | Unlisted verb/target (`binding_failed`), mid-word slice (`binding_failed`), passive voice (`binding_failed` before `unsupported_construction`), reversed order (`unsupported_construction`), disallowed `clause_prefix` including trimmed negative governors (`Stop`, `Skip`, `Припини`), gap > 2 or non-function gap word, intervening other lexicon form, multi-clause witness spanning `;`/`.`/contrast word, quoted text (ordinary, typographic, Ukrainian, Markdown, trimmed witness) |
| **5. Stage 2 Unicode & witness integrity** | 12 | Exact NFD raw slice vs NFC-tampered witness, length-changing casefold (`ß`, `İ`), astral code points before witness, out-of-range/inverted/empty offsets, `bool` offsets (`True`/`False`), wrong `task_sha256`, empty claim set (`no_witness`), missing witness |
| **6. Stage 7 rule match, `require`/`excludes` & multi-claim aggregation** | 12 | Atomic `(action, target)` non-mixing (`rule_not_matched`), `require` mismatch (`scope_mismatch`), `excludes` hit, order-invariant multi-claim aggregation (`[excluded, unconfirmed]` vs `[unconfirmed, excluded]`, malformed sibling + valid claim, rejected claim never supplying evidence to another) |
| **7. Stage 1 schema & lexicon validation** | 10 | Missing `applies_when` (`no_rule / no_applies_when`), unknown `schema_version` (`0`, `2`, `99`), `bool` `schema_version` (`True`/`False` -> `invalid_schema`), malformed `any`/`require`/`excludes`, duplicate lexicon form, cross-entity substring overlap (`invalid_lexicon`), missing `lexicon` (valid at Stage 1, fails Stage 5a `binding_failed`) |
| **8. Host-input invariance & deferred Stage 6 fail-closed controls** | 8 | Valid-looking `host_context` (`source: "host_api"`) + `confirmation` on Stage 5a (`binding_failed`), Stage 5b (`unsupported_construction`), and Stage 3/4 rejections — all must stay fail-closed under `deterministic_v2` (never `verified`, `needs_trusted_confirmation`, or `confirmation_invalid`) |
| **Total** | **120** | Partitioned exhaustively in `acceptance_partition.json` into `deterministic_v2` + `deferred_host_confirmation` |

---

## 3. Duplicate Handling & Mechanical Integrity Checks (Pre-Sealing)

Before sealing, run only **schema/integrity checks** (no verifier execution):
1. All `case.id` values are unique (`H-001` .. `H-120`); no duplicate `(record_id, task, claims)` tuples.
2. Every `task_sha256` equals `sha256(task.encode("utf-8"))` (except intentional Stage 2 digest-mismatch cases, explicitly tagged).
3. Every non-tampered witness satisfies exact raw code-point slice equality `task[start:end] == witness["text"]`.
4. Every `record_id` resolves to `records.jsonl`; every expected `(verdict, reason)` belongs to the closed §4 vocabulary.

---

## 4. Independent Label Review Protocol (Mandatory Before Sealing)

1. Assign a **second, independent reviewer** (distinct from the holdout author and from implementation workers) who also obeys the §1.2 isolation firewall.
2. The label reviewer independently derives `(expected_verdict, expected_reason)` and partition membership (`deterministic_v2` vs `deferred_host_confirmation`) for all ~120 cases from `CONTRACT_v2_applies_when.md` alone, without seeing the author's labels.
3. Any disagreement between author and label reviewer is resolved strictly against the normative text of `CONTRACT_v2_applies_when.md`:
   - If the contract unambiguously decides the case, record the adjudication citation and keep the case.
   - If the contract is genuinely ambiguous on that case, **remove** the ambiguous case from the holdout and log the ambiguity for owner contract review (never guess or vote).
4. Record the inter-rater agreement and resolution log in `LABEL_REVIEW_RECEIPT.json` inside the sealed holdout directory.

---

## 5. External Sealing, Manifest & Provenance Receipt

Seal the completed holdout **outside the implementation repository workspace** (owner-controlled directory, e.g. `~/sealed_holdouts/rbs_deterministic_v2_holdout_v1/`):
- `records.jsonl`
- `cases.jsonl`
- `acceptance_partition.json`
- `LABEL_REVIEW_RECEIPT.json`
- `HOLDOUT_SHA256.json` — SHA-256 digests of every file above.
- `PROVENANCE_RECEIPT.json` — author model/identity, label reviewer model/identity, creation timestamp, contract SHA-256 used, case counts by category and partition, explicit attestation that neither author nor label reviewer accessed `memory_core/applies_when.py` or executed any verifier candidate.

Provide **only** `HOLDOUT_SHA256.json` and `PROVENANCE_RECEIPT.json` (never `cases.jsonl` or `records.jsonl`) to update `HOLDOUT_EVALUATION_PREREGISTRATION.md` before the one-shot evaluation is authorized.

---

## 6. Scoring, Error Handling & Stopping Rules

Governed verbatim by `HOLDOUT_EVALUATION_PREREGISTRATION.md`:
- **Scoring:** Full-denominator `direct_accuracy`, `deferred_projection_accuracy`, `combined_accuracy`, `false_confirmation_rate`, `missed_confirmation_rate`, `execution_error_rate`, `determinism_violation_rate`, `host_invariance_violation_rate`, `mutation_violation_rate`.
- **Error handling:** Every case in `cases.jsonl` stays in the intent-to-run denominator; any exception, timeout, or missing output is recorded as an explicit execution error and halts promotion.
- **Stopping rules:** Any false confirmation (`> 0`), any Stage 6 leakage, any host-input sensitivity, any execution/determinism/mutation error, or any SHA-256 mismatch immediately marks Gate 2 → Gate 3 **`BLOCKED`**.
- **One-shot finality:** Labels and thresholds cannot be edited after opening; no post-hoc tuning against the opened holdout is permitted.
