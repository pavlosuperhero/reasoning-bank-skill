# Implementation Plan — Deterministic `applies_when` Verifier (Profile `deterministic_v2`)

**Status:** `DESIGN_PLAN_ONLY` — engineering implementation plan for a **future** Python 3 stdlib-only pure-function verifier under the bounded initial profile `deterministic_v2`. **No runtime verifier code, engine wiring, CLI changes, host adapter, or holdout evaluation are included in this document or in PR #3.**

**Normative & Baseline References:**
- `memory_core/CONTRACT_v2_applies_when.md` (`DRAFT_V2`, post-Blind Review Round 4 adjudication)
- `evaluation/fixtures/applies_when/adjudication_blind_round4.json` (`BR4-1`, `BR4-2`, `BR4-3`, `BR4-4`)
- `memory_core/CONTRACT_cli_response_v2.md` (`origin/main` `29a8f6339ff420330332a703fdd701dc2288e6ab`)
- `memory_core/engine.py`, `memory_core/cli.py`, and `memory_core/test_response_schema_v2.py` (`origin/main` `29a8f6339ff420330332a703fdd701dc2288e6ab`)
- `memory_core/CONTRACT_v1.md` (`FROZEN_V1` baseline)

---

## 1. Scope, Governance & Preconditions

### 1.1 Preconditions & Authorization Gate

Implementation of the runtime verifier is **explicitly gated on owner approval** of the frozen `DRAFT_V2` specification and PR #3 Round 4 adjudication (`CONTRACT_v2_applies_when.md`, `adjudication_blind_round4.json`, frozen development fixtures, and this plan). No runtime Python code is authored under PR #3, and no existing v1 or CLI response schema v2 Phase A runtime behavior is altered here.

### 1.2 Architectural Independence & Design Principles

The future verifier MUST operate completely independently of any LLM, Aider runtime, network service, filesystem state, environment variable, or authenticated host adapter:

1. **Clean Architecture Dependency Rule (Inner Pure Policy Module):** The verifier resides in an inner pure-policy domain module with **zero** imports from outer-circle layers (`memory_core/cli.py`, `memory_core/store.py`, `memory_core/writer.py`, `memory_core/engine.py`) and zero side-effecting system dependencies (`os`, `pathlib`, `subprocess`, networking, clocks, randomness, locale). Dependencies point strictly inward:
   ```text
   cli.py (interface adapter) ──► engine.py (retrieval & governance) ──► applies_when.py (pure verifier policy)
   ```
2. **Pure-Function Semantics (Think Python §16.3):** The verifier entrypoint is a strict pure function over its inputs (`(record, task, task_sha256, claims, confirmation, host_context, profile) -> ApplicabilityResult`). It performs zero I/O, reads no mutable module globals, never mutates any caller-supplied dictionary, list, or set, and returns freshly allocated immutable/serializable structures so identical inputs always yield identical verdicts and traces (`CONTRACT_v2_applies_when.md` Invariant `I-12`).
3. **Python 3 Stdlib-Only Runtime:** Permitted imports are strictly bounded to the Python 3 standard library: `dataclasses`, `hashlib`, `json`, `re`, `types`, `typing`, and `unicodedata`. Zero third-party packages are allowed.

### 1.3 Explicit Out-of-Scope Boundaries

The following items are **strictly out of scope** for `deterministic_v2` and must not be implemented, simulated, or bypassed in the initial implementation PR:

| Excluded Item | Reason & Governance Boundary |
| --- | --- |
| **Stage 6 host adapter (`host_attested` / `host_authenticated_confirmation`)** | Explicitly deferred beyond `deterministic_v2` (`BR4-1`, `CONTRACT_v2_applies_when.md` §2.4–§2.5). Deferring Stage 6 does **not** resolve future host authority; any host adapter or Stage 6 enablement requires a separate owner-approved contract, trust-boundary specification, and independent review. |
| **`R-007` scope amendment activation** | `trials/audit/r007_scope_amendment.json` remains inactive until its source check is closed (`CONTRACT_v2_applies_when.md` §6, §11). |
| **Automatic `applies_when` authoring** | Rules are authored deliberately and reviewed like code; v2 never synthesizes rules from legacy `trigger` prose (`CONTRACT_v2_applies_when.md` §9). |
| **Step A classifier prompt or runtime LLM calls** | Step A proposals remain untrusted external inputs; the verifier never invokes a model. |
| **Opening the holdout set prior to implementation freeze** | Holdout remains strictly closed until the `deterministic_v2` implementation is frozen, passes 100% of the development suite with zero false confirmations, and receives owner sign-off (`CONTRACT_v2_applies_when.md` §7). |
| **Default-on CLI response schema promotion** | Omitted `--response-schema` and `--response-schema 1` remain the frozen v1 default (PEP 387, `CONTRACT_cli_response_v2.md` §7). Promotion to default schema `2` is a separate Phase 3 owner decision. |

---

## 2. Module Architecture & Pure-Function Interface

### 2.1 Proposed Module Layout

| Module (Future PR) | Role | Allowed Dependencies |
| --- | --- | --- |
| `memory_core/applies_when.py` *(canonical proposed path; alternative name `memory_core/applicability.py` obeys the same boundary)* | Pure inner policy module implementing `deterministic_v2` (Stages 1–5, Stage 6 fail-closed stub, Stage 7 rule match & aggregation, Unicode/clause/lexicon primitives, frozen DTOs) | Python 3 stdlib only (`dataclasses`, `hashlib`, `json`, `re`, `types`, `typing`, `unicodedata`). Zero imports from `cli.py`, `store.py`, `writer.py`, or `engine.py`. |
| `memory_core/engine.py` *(Phase B wiring step, after Gate 3)* | Optional caller of `verify_applicability(...)` during candidate episode evaluation; propagates `deterministic_witness` basis without mutating `EligibilityVerdict` v1 serialization | Imports `memory_core.applies_when` inward. |
| `memory_core/cli.py` *(Phase B wiring step, after Gate 3)* | Emits `confirmation_basis` derived from governance output in `--response-schema 2` without altering v1 output | Imports `memory_core.engine` only; never imports `applies_when.py` directly. |
| `memory_core/test_applies_when.py` *(future unit/fixture/property tests)* | Exercises 142/142 development fixtures, Unicode offset integrity, claim-order permutation invariance, and input immutability | Imports `memory_core.applies_when`. |

### 2.2 Public Pure-Function Interface Signatures

> **Note:** The signatures and dataclass layouts below define the design contract only; no runtime implementation is created in PR #3.

```python
from dataclasses import dataclass
from typing import Any, Literal, Mapping, Sequence

PROFILE_DETERMINISTIC_V2 = "deterministic_v2"
VALID_VERIFIER_PROFILES = (PROFILE_DETERMINISTIC_V2,)

Verdict = Literal["verified", "excluded", "unconfirmed", "no_rule"]
ConfirmationBasis = Literal["deterministic_witness"]


def compute_task_sha256(task: str) -> str:
    """Return lowercase hex SHA-256 of task.encode('utf-8') without normalization."""
    ...


def compute_episode_digest(record: Mapping[str, Any]) -> str:
    """Return lowercase hex SHA-256 of canonical JSON per CONTRACT_v2_applies_when §2.4.2:
    json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8').
    """
    ...


def verify_applicability(
    record: Mapping[str, Any],
    task: str,
    *,
    task_sha256: str | None = None,
    claims: Sequence[Mapping[str, Any]] = (),
    confirmation: Mapping[str, Any] | None = None,
    host_context: Mapping[str, Any] | None = None,
    profile: str = PROFILE_DETERMINISTIC_V2,
) -> "ApplicabilityResult":
    """Pure deterministic Step B verifier for a single (record, task, claims) tuple."""
    ...
```

### 2.3 Input DTOs & Parameter Semantics

| Parameter | Type | Contract & Fail-Closed Handling |
| --- | --- | --- |
| `record` | `Mapping[str, Any]` | Stored episode record. Inspected read-only for `"applies_when"`. Absence of key `"applies_when"` terminates at Stage 1 with `("no_rule", "no_applies_when")`. |
| `task` | `str` | Raw, unmodified task text. Code-point offsets (`len(task)`, `task[start:end]`) and UTF-8 SHA-256 are always computed over this exact string before any normalization. Non-`str` raises `TypeError`. |
| `task_sha256` | `str \| None` | Expected hex SHA-256 of `task.encode("utf-8")`. When supplied (including empty string or malformed hex), Stage 2 verifies exact equality with `compute_task_sha256(task)` and fails closed (`unconfirmed / witness_not_in_task` for the whole set) on mismatch. Callers in CLI/engine/fixture harnesses MUST pass `task_sha256` explicitly when present in the input envelope; if `None` (caller did not detach a hash), the verifier records `compute_task_sha256(task)` in the trace and proceeds to per-claim witness checks. |
| `claims` | `Sequence[Mapping[str, Any]]` | Zero or more untrusted Step A claim proposals (`action`, `target`, `polarity`, `intent`, `temporal_scope`, `witness: {text, start, end}`). Treated strictly as hints that can only restrict, never confirm. |
| `confirmation` | `Mapping[str, Any] \| None` | Optional untrusted confirmation payload. **Ignored fail-closed in `deterministic_v2`** (never validates, never elevates to `verified`, never emits `confirmation_invalid`). |
| `host_context` | `Mapping[str, Any] \| None` | Optional host channel metadata. **Ignored fail-closed in `deterministic_v2`** (never elevates to `verified` or `needs_trusted_confirmation`). |
| `profile` | `str` | Active verifier profile. Must belong to `VALID_VERIFIER_PROFILES` (`("deterministic_v2",)`). Any unsupported value fails closed by raising `ValueError` (mirroring `MemoryIndex.query` validation of `mode` and `response_schema`). |

### 2.4 Frozen / Immutable Output DTOs (`ApplicabilityResult` / `ApplicabilityTrace`)

```python
@dataclass(frozen=True)
class WitnessSpan:
    text: str
    start: int  # inclusive Unicode code-point offset into raw `task`
    end: int    # exclusive Unicode code-point offset into raw `task`


@dataclass(frozen=True)
class ClaimReason:
    claim_index: int
    stage: int
    verdict: Literal["excluded", "unconfirmed"]
    claim_reason: str
    action: str | None = None
    target: str | None = None


@dataclass(frozen=True)
class TaskIntentEvidence:
    source: Literal["deterministic_construction"]
    action: str
    target: str
    polarity: Literal["affirmed"]
    witness: WitnessSpan
    action_form: str
    target_form: str
    lexicon_entry: str
    task_sha256: str


@dataclass(frozen=True)
class ApplicabilityResult:  # Alias: ApplicabilityTrace
    applicability_verdict: Verdict
    primary_reason: str
    reasons: tuple[ClaimReason, ...]
    stage_reached: int
    matched_rule: int | None
    claim: Mapping[str, Any] | None           # types.MappingProxyType deep-frozen snapshot when verified, else None
    evidence: TaskIntentEvidence | None       # non-None iff applicability_verdict == "verified"
    task_sha256: str
    confirmation: None                        # permanently None under deterministic_v2
    confirmation_basis: ConfirmationBasis | None  # "deterministic_witness" iff verified, else None
    profile: str                              # "deterministic_v2"

    def to_dict(self) -> dict[str, Any]:
        """Return a fresh, deep-copied, JSON-serializable trace dictionary."""
        ...
```

**Closed `primary_reason` Vocabulary (`CONTRACT_v2_applies_when.md` §4):**
`ok`, `no_witness`, `witness_not_in_task`, `binding_failed`, `unsupported_construction`, `negated`, `prohibited`, `explain_only`, `hypothetical_only`, `uncertain_intent`, `scope_mismatch`, `rule_not_matched`, `contradicting_claims`, `unknown_schema_version`, `invalid_schema`, `invalid_lexicon`, `confirmation_invalid` *(unused/never emitted in `deterministic_v2`)*, `needs_trusted_confirmation` *(unused/never emitted in `deterministic_v2`)*, `no_applies_when`.

### 2.5 Input Immutability Contract

1. The verifier MUST NEVER mutate `record`, `claims`, individual claim dicts, `witness` dicts, `confirmation`, or `host_context` (no `.pop()`, `.sort()`, `.clear()`, `.setdefault()`, or in-place Unicode normalization).
2. Any snapshot stored on `ApplicabilityResult.claim` is deep-copied and wrapped in `types.MappingProxyType` (with nested lists converted to tuples) so downstream callers cannot mutate the trace or alias the input claim.
3. `ApplicabilityResult.to_dict()` allocates fresh `dict`/`list` containers on every invocation.

---

## 3. Stage-by-Stage Deterministic Pipeline Specification

The pipeline order is **mandatory** (`CONTRACT_v2_applies_when.md` §2.2, closing G2). A claim rejected at stage `S` is never evaluated by any stage `> S` (except Stage 4 inter-claim polarity pairing, which inspects Stage 3 derived polarities across valid-witness claims on the same `(action, target)` pair). A later stage can only reduce confidence and never undoes an earlier terminal result.

### 3.0 Shared Lexical, Unicode, Tokenization & Clause Primitives

Before running Stages 3–5, the verifier derives read-only structural views over raw `task` while preserving original Unicode code-point offsets:

1. **Raw Code-Point Integrity vs. Normalized Comparison:**
   - Stage 2 operates strictly on raw `task` (`len(task)`, `task[start:end] == witness["text"]`) with **zero** Unicode normalization or case folding.
   - Stages 1, 3, 4b, and 5 normalize surface strings with:
     ```python
     def normalize_form(text: str) -> str:
         return unicodedata.normalize("NFC", text).casefold()
     ```
   - **Offset-Preserving Tokenization:** Because `NFC` and `casefold()` can change string length (e.g., NFD `e\u0301` → `é`, `ß` → `ss`, `İ` → `i\u0307`), the tokenizer scans raw `task` directly to emit `Token(raw: str, norm: str, start: int, end: int)` where `[start, end)` are exact raw Unicode code-point offsets into `task` and `norm = normalize_form(raw)`. Token regex matches whole word tokens including internal apostrophe contractions (e.g. `don't`) at whole-token boundaries (`[^\W_]+(?:'[^\W_]+)*` or explicit contraction preservation so `don't` is a single token while surrounding punctuation is excluded).
2. **Whole-Token Multi-Word Phrase Matching & Leftmost-Longest Resolution:**
   - Every lexicon form and every global §2.3.3 list entry is pre-tokenized into a tuple of normalized tokens `tuple[str, ...]`.
   - A phrase matches at token index `i` iff `tokens[i : i + L]` matches the phrase token tuple exactly (whole-token boundaries guaranteed: `change` never matches `changed` or `unchanged`).
   - **Leftmost-Longest Non-Overlapping Scan:** Given a set of candidate token phrases over a token slice:
     1. Scan token index `i` left-to-right from `0`.
     2. Among all phrases matching starting at `i`, select the match with maximum token length `L` (longest span).
     3. Emit one physical match `(start_tok=i, end_tok=i+L, raw_start=tokens[i].start, raw_end=tokens[i+L-1].end, form=...)` and advance `i = i + L`.
     4. If no phrase matches at `i`, advance `i += 1`.
   - This algorithm guarantees that nested same-target forms such as `proposal scoring` inside `підрахунок proposal scoring` resolve leftmost-longest to **one** physical occurrence and are never double-counted (`BR4-2`).
3. **Clause Segmentation (Span-Indexed):**
   - Split raw `task` into contiguous non-overlapping `Clause(index, start, end, tokens, ends_with_question_mark)` spans at:
     - Punctuation clause separators: `;`, `.`, `!`, `?` (retaining `?` metadata on the terminating clause for Stage 3 question detection);
     - Whole-token contrast words from §2.3.3 (`but`, `however`, `though`, `але`, `однак`), which start a new clause boundary.
   - **Containing Clause Lookup:** A claim's containing clause is determined **strictly by raw code-point span position** (`clause.start <= witness.start and witness.end <= clause.end`), never by substring search. If a witness spans across a clause separator (covering multiple clauses), Stage 3 inspects all covered clauses conservatively (any question or conflicting reading yields `uncertain_intent`; any negation yields `negated`/`prohibited`), and if it reaches Stage 5b, the embedded separator deterministically fails Stage 5b (`unsupported_construction`).

### 3.1 Stage 1 — Record & Lexicon Validation

Evaluated once per `(record, ...)`. Per-stage priority: `unknown_schema_version > invalid_schema > invalid_lexicon`.

1. **Presence gate:** If `"applies_when"` is not a key in `record` → terminal `ApplicabilityResult("no_rule", "no_applies_when", reasons=(), stage_reached=1, ...)`.
2. **Container & `schema_version` gate:**
   - If `record["applies_when"]` is not a `Mapping` → terminal `("unconfirmed", "invalid_schema", stage=1)`.
   - Extract `ver = applies_when.get("schema_version")`. Reject `isinstance(ver, bool)` explicitly (since `bool` subclasses `int` in Python).
   - If `ver` is missing or not an `int` → terminal `("unconfirmed", "invalid_schema", stage=1)`.
   - If `ver != 1` → terminal `("unconfirmed", "unknown_schema_version", stage=1)`. Never best-effort parse and never fall back to legacy v1 behavior (`CONTRACT_v2_applies_when.md` §3, §8).
3. **Structural schema validation (`invalid_schema`):**
   - Allowed top-level keys of `applies_when`: `{"schema_version", "lexicon", "any", "require", "excludes"}`. Any unknown top-level key → `invalid_schema`.
   - `any` must be a non-empty `list`/`tuple` of mappings; each entry must have exact keys `{"action", "target"}`, with `action` in the closed v2.0 11-verb set (`modify`, `perform`, `design`, `plan`, `measure`, `interpret`, `diagnose`, `pin`, `resume`, `compare`, `expand`) and `target` matching `^[a-z][a-z0-9_]*$`.
   - If `require` is present: must be a `Mapping` over allowed derived fields (`polarity`, `intent`, `temporal_scope`) with valid enum values.
   - If `excludes` is present: must be a `list`/`tuple` of non-empty `Mapping`s over allowed derived fields with valid enum values.
4. **Lexicon validation (`invalid_lexicon`):**
   - If `"lexicon"` is absent from `applies_when`: valid at Stage 1 per §2.3.1 rule 3 ("Records without a `lexicon` have no supported construction"), represented as empty action/target maps so any claim deterministically fails Stage 5a (`binding_failed`) in `deterministic_v2`.
   - If `"lexicon"` is present: must be a `Mapping` with optional `"actions"` and `"targets"` mappings (unknown keys under `lexicon` → `invalid_lexicon`). Each category maps identifier → `{lang: [non-empty lowercase str forms...]}` where `lang` is in `{"en", "uk"}`, every action ID is valid, every target ID matches `^[a-z][a-z0-9_]*$`, and every declared form is already lowercase after NFC (`CONTRACT_v2_applies_when.md` §2.3.1 rule 1).
   - Normalize every form into a non-empty token tuple via `normalize_form`. Reject with `("unconfirmed", "invalid_lexicon", stage=1)` if any of the following hold:
     - **Duplicate form:** identical normalized token tuple appears twice within the same action/target, across two different actions, across two different targets, or across an action and a target.
     - **Cross-entity overlap ambiguity (§2.3.1 rule 5):** after NFC + casefold, a form belonging to action `A1` is a substring (or contiguous token subsequence) of a longer form belonging to a **different** action `A2` — or target `T1` vs different target `T2` (matching `test_lexicon_has_no_substring_conflicts_between_different_targets`), or action vs target. By contrast, a form nested inside a longer form of the **same** action or **same** target (e.g., `proposal scoring` inside `підрахунок proposal scoring` for `proposal_scoring`) is **valid** and resolves leftmost-longest.

### 3.2 Stage 2 — Exact Witness Integrity

Evaluated at two levels. Per-stage priority: `witness_not_in_task > no_witness`.

1. **Task hash computation & set-level hash check:**
   - Compute `actual_sha = compute_task_sha256(task)`.
   - If caller supplied `task_sha256 is not None` and `task_sha256 != actual_sha` → whole-set terminal `("unconfirmed", "witness_not_in_task", stage=2)`.
2. **Empty claim set check:**
   - If `len(claims) == 0` → whole-set terminal `("unconfirmed", "no_witness", stage=2)`.
3. **Per-claim witness integrity (isolated — never poisons valid sibling claims, fixture `A-04`):**
   - For each claim `i` in `enumerate(claims)`:
     - Verify claim is a `Mapping` with string `action` and `target`.
     - Extract `w = claim.get("witness")`. If `w is None` → reject claim `i` as `(stage=2, verdict="unconfirmed", claim_reason="no_witness")`.
     - Verify `w` is a `Mapping` with `text: str`, `start: int` (and `not isinstance(start, bool)`), `end: int` (and `not isinstance(end, bool)`).
     - Verify code-point bounds `0 <= start < end <= len(task)` and **exact unmodified slice equality** `task[start:end] == w["text"]` **before** any NFC normalization or case folding (catches `W-01` and NFC/NFD tampering).
     - On any failure → reject claim `i` as `(stage=2, verdict="unconfirmed", claim_reason="witness_not_in_task")`. Sibling claims continue unaffected.

### 3.3 Stage 3 — Ordered Derived Safety Gates (Per Claim)

Runs independently on each claim surviving Stage 2, using the **whole containing clause** identified by raw span position, **whether or not the construction is supported** (ensuring `T-01`, `T-02`, and `C-13` terminate at Stage 3 and never reach Stage 5). Classifier hints are **not** consulted at Stage 3.

Global closed lists (§2.3.3, EN + UK, matched at whole-token boundaries after NFC + casefold):
- **Negation:** EN `not`, `don't`, `do not`, `must not`, `never`, `no`, `without`, `avoid`, `refrain`, `prohibit`, `prohibited`, `forbid`, `forbidden`; UK `не`, `без`, `ніколи`, `заборонено`, `уникай`, `ні за яких умов`.
- **Prohibition strengthening (§2.2 Stage 3 reading rules & §2.3.3):** EN `under any circumstances`, `never`, `must not`, `forbidden`, `prohibited`; UK `ні за яких умов`, `заборонено`.
- **Interrogative / modal (question openers):** EN `what`, `why`, `how`, `does`, `should`, `could`, `would`, `can`, `may`; UK `що`, `чому`, `як`, `чи`, `можна`, `варто`.
- **Explain / describe openers:** EN `explain`, `describe`; UK `поясни`, `опиши`.
- **Conditional:** EN `if`, `suppose`, `what if`; UK `якщо`, `припустимо`.
- **Historical:** EN `historically`, `previously`, `was`, `were`, `changed`; UK `історично`, `раніше`, `було`.

**Stage 3 Decision Rules & Priority (`prohibited > negated > hypothetical_only > explain_only > uncertain_intent`, with questions and conflicts resolved first per §2.2):**

1. **Question detection (wins over conditional and blocks exclusion):**
   - `is_question = clause.ends_with_question_mark or starts_with_any(clause, INTERROGATIVE_OR_MODAL)`.
   - If `is_question` → reject `(stage=3, verdict="unconfirmed", claim_reason="uncertain_intent")`. (Thus `What if we changed proposal scoring?` is `unconfirmed / uncertain_intent`, never `excluded / hypothetical_only`, and a negation inside a question is `unconfirmed / uncertain_intent`, never `excluded / negated`.)
2. **Detect non-question clause signals:**
   - `has_negation`: any §2.3.3 negation form anywhere in the clause (including `forbidden`, `must not`, and `ні за яких умов`, all present in §2.3.3 Negation).
   - `has_prohibition`: `has_negation` AND any §2.3.3 prohibition strengthening form (`under any circumstances`, `never`, `must not`, `forbidden`, `prohibited`, `ні за яких умов`, `заборонено`).
   - `has_conditional`: any conditional form (`if`, `suppose`, `what if`, `якщо`, `припустимо`) in the clause.
   - `starts_explain`: clause begins with an explain/describe form (`explain`, `describe`, `поясни`, `опиши`).
   - `has_historical`: any historical form (`historically`, `previously`, `was`, `were`, `changed`, `історично`, `раніше`, `було`) in the clause.
3. **Explanatory + historical rule:**
   - If `starts_explain and has_historical` → historical inquiry, **not** `explain_only` → reject `(stage=3, verdict="unconfirmed", claim_reason="uncertain_intent")` (routes to `historical_research` per `I-6`).
4. **Conflicting readings in one clause:**
   - If multiple mutually conflicting readings co-occur in the same clause (e.g., `has_negation` combined with `starts_explain` or `has_conditional`, or `starts_explain` combined with `has_conditional`, or witness crossing clauses with incompatible readings) → reject `(stage=3, verdict="unconfirmed", claim_reason="uncertain_intent")`; Stage 3 never guesses between conflicting readings.
5. **Proved exclusions (strict priority):**
   - If `has_prohibition` → reject `(stage=3, verdict="excluded", claim_reason="prohibited")`; record `derived_polarity = "prohibited"`.
   - Else if `has_negation` → reject `(stage=3, verdict="excluded", claim_reason="negated")`; record `derived_polarity = "negated"`.
   - Else if `has_conditional` → reject `(stage=3, verdict="excluded", claim_reason="hypothetical_only")`.
   - Else if `starts_explain` (without historical) → reject `(stage=3, verdict="excluded", claim_reason="explain_only")`.
6. **Surviving affirmative claim derivations:**
   - `derived_polarity = "affirmed"`.
   - `derived_temporal_scope = "historical"` if `has_historical` else `"current_task"`.
   - `derived_intent = "historical_inquiry"` if `has_historical` else `"change_request"`.

### 3.4 Stage 4 — Claim Consistency (Intra-Claim & Inter-Claim)

Stage 4 evaluates two levels; classifier hints can only restrict, never confirm or rescue:

1. **Level 1 — Intra-claim hint vs. derived value (on each claim surviving Stage 3):**
   - Note: derived `negated`/`prohibited` claims already terminated at Stage 3 as `excluded` regardless of classifier hint (`CONTRACT_v2_applies_when.md` §2.2 Stage 4), retaining their earliest Stage 3 `claim_reason` in the trace.
   - For each surviving `affirmed` claim:
     - If hinted `polarity` is in `{"uncertain", "negated", "prohibited"}` → reject `(stage=4, verdict="unconfirmed", claim_reason="contradicting_claims")` (e.g. `E-07`).
     - If hinted `intent` is explicitly present and disagrees with `derived_intent` (e.g., `"explain_only"`, `"hypothetical_only"`, `"historical_inquiry"`, `"diagnosis_of_observed_outcome"`, `"unknown"` against derived `"change_request"`) or hinted `temporal_scope` disagrees with `derived_temporal_scope` (e.g., `"historical"` or `"unknown"` against `"current_task"`) → reject `(stage=4, verdict="unconfirmed", claim_reason="contradicting_claims")`. *(Note: Stage 3 derives only `change_request`, `historical_inquiry`, `explain_only`, `hypothetical_only`, or `unknown` in v2.0, so a hinted `diagnosis_of_observed_outcome` on an affirmative clause fails closed here as restrictive disagreement.)*
2. **Level 2 — Inter-claim pairing on identical `(action, target)` (G6, effective polarity):**
   - Compute each Stage-2-valid claim's **effective polarity** (`CONTRACT_v2_applies_when.md` §2.2 Stage 4):
     - If Stage 3 derived `negated` or `prohibited`, `effective_polarity = derived_polarity` (`"negated"` or `"prohibited"`).
     - Else if Stage 3 derived `affirmed`, `effective_polarity = claim.polarity` (hinted polarity: `"affirmed"`, `"negated"`, `"prohibited"`, or `"uncertain"`).
   - Group all Stage-2-valid claims having a defined `effective_polarity` by exact `(claim.action, claim.target)`.
   - If a group contains both at least one claim with `effective_polarity == "affirmed"` AND at least one claim with `effective_polarity in {"negated", "prohibited"}` (wherever their witnesses lie in the task — including `W-06`, where two claims share an affirmed witness with opposite hinted polarities, as well as `A-02` and `X-02`):
     - Reject every **surviving** (not yet rejected at Stage 3) claim in that `(action, target)` group with `(stage=4, verdict="unconfirmed", claim_reason="contradicting_claims")`.
     - Preserve the earliest Stage 3 `claim_reason` (`negated`/`prohibited`) on any sibling claim that already terminated at Stage 3 (`CONTRACT_v2_applies_when.md` §2.2 trace rules; because the surviving affirmative claim is now `unconfirmed / contradicting_claims`, Stage 7 verdict-matching aggregation deterministically returns `unconfirmed / contradicting_claims` for `A-02`, `X-02`, and `W-06`).
   - Claims targeting a **different** `(action, target)` pair are strictly isolated (`Do not change logging; change proposal scoring`, fixtures `E-12`, `V-03`).
   - Rejected claims supply zero evidence to any sibling claim (fixture `A-07`).

### 3.5 Stage 4b — Task-Text Contradiction Scan (`BR4-2`)

Runs for every claim still alive after Stage 4, scanning the **entire task text clause by clause** independently of which claims were submitted (`I-13`). Stage 4b **never supplies positive applicability evidence**; it can only block or pass through.

**Matching Rules:**
- Scan every clause using the record's lexicon forms for the claimed `target` (and `action` for 4b(a)) at whole-token boundaries after NFC + casefold, preserving original raw Unicode code-point offsets.
- Apply **leftmost-longest non-double-counting** (§3.0): overlapping forms of the same target referring to one physical span (e.g., `proposal scoring` inside `підрахунок proposal scoring`) count as **exactly 1 physical occurrence**.
- Identify the witness clause(s) strictly by raw span overlap: `covered_clauses = [c for c in clauses if c.start < witness.end and witness.start < c.end]`. For a normal single-clause witness, `len(covered_clauses) == 1` (`clause.start <= witness.start and witness.end <= clause.end`). If a witness spans a clause separator (`len(covered_clauses) > 1`), treat every clause outside `covered_clauses` as an external clause for 4b(a), scan all clauses for 4b(c) and 4b(b) occurrence multiplicity (`K >= 2` or external occurrence → `uncertain_intent`), and otherwise let Stage 5b reject the multi-clause witness deterministically as `unsupported_construction`.

**Strict Evaluation Precedence (independent of witness completeness):**

| Precedence | Sub-Check | Condition | Outcome |
| :---: | --- | --- | --- |
| **1** | **4b(a) Recognized contradiction** | Any **other** clause (not in `covered_clauses` by span position) contains a lexicon form of the claimed `action` followed by a lexicon form of the claimed `target` (in §2.3.2 order) **and** a §2.3.3 negation form | Reject `(stage=4, verdict="unconfirmed", claim_reason="contradicting_claims")` regardless of witness completeness (`X-01`, `X-03`, `X-06`, `X-25`, `X-26`). |
| **2** | **4b(c) Unresolved cancellation / targetless anaphoric negation** | **Any** clause contains a §2.3.3 cancellation/retraction marker (`cancel`, `scratch`, `ignore`, `disregard`, `never mind`, `nevermind`, `forget`, `abort`, `undo`, `actually`, `on second thought`, `скасуй`, `скасувати`, `відміни`, `відмінити`, `забудь`, `ігноруй`, `не треба`, `не потрібно`, `насправді`, `передумав`, `передумала`), **OR** a §2.3.3 negation form whose clause contains **no explicit non-pronoun content object** (i.e., after removing §2.3.3 negation tokens, allowed function words, anaphoric pronouns `it`/`that`/`this`/`those`/`them`/`so`/`це`/`те`/`його`/`її`/`їх`, and light auxiliary/pro-verbs `do`/`does`/`did`/`be`/`have`/`робити`/`роби`, zero explicit content object tokens remain — catching `Don't do that.` `X-17` while passing `Do not touch the report.` `X-07` and `Do not change logging.` `E-12`) | Reject `(stage=4, verdict="unconfirmed", claim_reason="uncertain_intent")` regardless of witness completeness (`X-16`–`X-18`, `X-28`, `C-24`–`C-26`). |
| **3** | **4b(b) Target-occurrence multiplicity & narrow `E-09` exception** | Count distinct physical occurrences `K` of claimed `target` across the entire task (after leftmost-longest non-double-counting):<br>• **`K == 0`**: pass to Stage 5a (`binding_failed`).<br>• **`K == 1` inside witness** (`witness.start <= occ.start and occ.end <= witness.end`): pass to Stage 5.<br>• **`K == 1` outside witness, in the same single clause** *(exact narrow `E-09` / `E-28` exception)*: do not preempt; pass to Stage 5a → `binding_failed`.<br>• **`K == 1` outside witness, in a different clause** (`X-19`, `X-20`): reject `(stage=4, verdict="unconfirmed", claim_reason="uncertain_intent")`.<br>• **`K >= 2` anywhere in the task** (same clause or different clauses, `X-13`, `X-21`–`X-24`, `X-27`): reject `(stage=4, verdict="unconfirmed", claim_reason="uncertain_intent")` regardless of witness completeness. | Pass to Stage 5 or reject `unconfirmed / uncertain_intent`. |
| **4** | **4b(d) Unrelated clauses** | Clauses without the claimed target, without a cancellation/retraction marker, and without a targetless/anaphoric negation (e.g., `Do not change logging.`) | No effect (`E-12`, `V-03`). |

### 3.6 Stage 5 — Whole-Clause Construction Binding (`5a` before `5b`)

Evaluated per claim surviving Stage 4b in two **mutually exclusive** sub-steps in fixed priority order (`binding_failed > unsupported_construction`). Under `deterministic_v2`, **both** Stage 5a and Stage 5b are terminal.

1. **Sub-step 5a — Lexicon Binding Inside Witness (`binding_failed`, checked first):**
   - Filter `task`'s **pre-computed whole-task `Token` sequence** (`§3.0`) to tokens lying completely inside the witness span (`witness.start <= tok.start and tok.end <= witness.end`) — **never re-tokenize `witness.text` in isolation**, so mid-word slices such as `"change proposal scoring"` inside `"unchange proposal scoring"` (`[2:25]`) cannot forge a whole-token boundary.
   - Using leftmost-longest whole-token matching (NFC + casefold) against `record.applies_when.lexicon`:
     - Bind an `ACTION_FORM` for `claim.action` inside the witness.
     - Bind a `TARGET_FORM` for `claim.target` inside the witness.
   - If `lexicon` is absent, or no `ACTION_FORM` binds, or no `TARGET_FORM` binds inside the witness (e.g., unlisted verb `alter`/`changed`/`перепиши`, partial target `scoring`, pronoun `it`, or target outside truncated witness `E-09`/`E-28`) → terminal reject `(stage=5, verdict="unconfirmed", claim_reason="binding_failed")`.
   - When both 5a and 5b fail (e.g., passive `Proposal scoring should be changed`, fixture `E-05`), 5a runs first and yields `binding_failed`.
2. **Sub-step 5b — Whole-Clause Syntactic Construction Check (`unsupported_construction`, checked only if 5a succeeded):**
   - Evaluated over the **entire containing clause** (`clause_prefix` is checked over all tokens in the witness clause before `ACTION_FORM`, even if trimmed out of `witness.text`):
     1. **Single-clause witness:** no clause separator (`;`, `.`, `!`, `?`, or §2.3.3 contrast word) appears inside `[witness.start, witness.end)`.
     2. **Order:** `ACTION_FORM` strictly precedes `TARGET_FORM` (`action_match.end_tok <= target_match.start_tok`).
     3. **Closed `clause_prefix`:** tokens in the witness clause strictly before `ACTION_FORM.start_tok` are either empty OR match exactly one entry of the closed Allowed command lead-in list (`please`, `будь ласка`). Any unlisted pre-action token — including trimmed governors such as `Stop`, `Cease`, `Skip`, `Postpone`, `Припини` (`E-25`–`E-27`) — fails 5b.
     4. **Bounded `gap`:** tokens strictly between `ACTION_FORM.end_tok` and `TARGET_FORM.start_tok` satisfy `0 <= len(gap) <= 2` and every gap token belongs to the §2.3.3 allowed function-word list (`the`, `a`, `an`, `of`, `for`, `to`, `in`, `в`, `у`, `для`, `до`) (`E-04`).
     5. **No intervening other lexicon form:** no lexicon form belonging to any *other* action or target of the same record occurs between `ACTION_FORM` and `TARGET_FORM`.
     6. **Trailing text:** tokens after `TARGET_FORM` do not invalidate the construction (clause-wide negation was already checked in Stage 3 and contradictions/cancellations in Stage 4b).
   - Failure of any condition 1–5 → terminal reject `(stage=5, verdict="unconfirmed", claim_reason="unsupported_construction")`.
   - Success of both 5a and 5b constructs a `TaskIntentEvidence(source="deterministic_construction", ...)` record and advances the claim to Stage 7.

### 3.7 Stage 6 — Explicit Deferred Host Confirmation (`BR4-1`)

Under `deterministic_v2` (`CONTRACT_v2_applies_when.md` §2.5):
- **Stage 6 does not execute.**
- Stages 1–4b retain full terminal authority regardless of whether `host_context` or `confirmation` is passed (so `C-13`–`C-15`, `T-02`, `E-24`, `H-06`, `C-01`–`C-04`, `C-17`–`C-18`, `H-01`, `H-03`–`H-05` remain unchanged).
- For any claim failing Stage 5a (`binding_failed`) or Stage 5b (`unsupported_construction`), `host_context` and `confirmation` are **ignored fail-closed**:
  - **Never** returns `verified`;
  - **Never** returns `needs_trusted_confirmation`;
  - **Never** returns `confirmation_invalid`;
  - Preserves the terminal Stage 5 outcome (`unconfirmed / binding_failed` for Stage 5a; `unconfirmed / unsupported_construction` for Stage 5b).
- **Permanent Stage 5b Non-Overridability Note:** Even in any future owner-approved full-protocol profile implementing Stage 6, **Stage 5b (`unsupported_construction`) remains non-overridable by Stage 6** (`CONTRACT_v2_applies_when.md` §2.2 Stage 6, §2.4.4, §2.5 item 3) unless a separate owner-approved contract revision defines an explicit, auditable contrary-instruction override policy.

### 3.8 Stage 7 — Rule Match, Per-Claim Trace & Deterministic Aggregation

1. **Per-claim rule matching** (for each claim surviving Stage 5 with `TaskIntentEvidence`; priority `rule_not_matched > scope_mismatch > excludes reason`):
   - **`any` pair match:** find the lowest index `rule_idx` in `applies_when["any"]` where `(rule["action"], rule["target"]) == (claim.action, claim.target)` (atomic pair equality; never mixes alternatives across rules — Invariant `I-1`). If none → reject `(stage=7, verdict="unconfirmed", claim_reason="rule_not_matched")`.
   - **`require` check:** if `applies_when.get("require")` is present, every `(field, expected)` must match the verifier's **derived** value (`derived_polarity`, `derived_intent`, `derived_temporal_scope`); `unknown` never satisfies `require`. If any fails → reject `(stage=7, verdict="unconfirmed", claim_reason="scope_mismatch")`.
   - **`excludes` check:** if any conjunction dict in `applies_when.get("excludes", ())` matches the verifier's derived values → reject `(stage=7, verdict="excluded", claim_reason=<mapped exclude reason>)`, where the deterministic mapping is: `polarity == "prohibited" -> "prohibited"`, `polarity == "negated" -> "negated"`, `intent == "hypothetical_only" -> "hypothetical_only"`, `intent == "explain_only" -> "explain_only"`, and any non-Stage-3 field exclusion (e.g., `temporal_scope == "historical"`) maps deterministically to `"scope_mismatch"` (in order of Stage 3 priority if multiple fields appear in one conjunction).
   - Otherwise → claim succeeds as `(stage=7, verdict="verified", claim_reason="ok", matched_rule=rule_idx)`.
2. **Deterministic set-level verdict & deciding claim aggregation (G7, order-invariant):**
   - **If >= 1 claim succeeded (`verified / ok`):**
     - Return `applicability_verdict = "verified"`, `primary_reason = "ok"`, `stage_reached = 7`, `confirmation = None`, `confirmation_basis = "deterministic_witness"`.
     - Select winning claim deterministically (lowest `matched_rule`, tie-break lowest original `claim_index`), populate `matched_rule`, `claim`, and `evidence`.
     - Populate `reasons` with all rejected sibling claims (if any, e.g., `A-04`) in original claim order.
   - **Else (all claims rejected):**
     - **Set verdict:** `"excluded"` iff **every** rejected claim has `verdict == "excluded"`; otherwise `"unconfirmed"` (if **any** rejected claim is `"unconfirmed"`, inapplicability is not proved — G3).
     - **Verdict-matching pool:** restrict candidate deciding claims strictly to `[r for r in rejected if r.verdict == set_verdict]`.
     - **Deciding claim selection:** select the single claim from the verdict-matching pool minimizing the deterministic sort key:
       ```python
       (-r.stage, STAGE_REASON_PRIORITY[r.stage][r.claim_reason], r.claim_index)
       ```
       where `STAGE_REASON_PRIORITY` assigns lower rank (higher priority) according to:
       - Stage 1: `unknown_schema_version` (0) < `invalid_schema` (1) < `invalid_lexicon` (2)
       - Stage 2: `witness_not_in_task` (0) < `no_witness` (1)
       - Stage 3: `prohibited` (0) < `negated` (1) < `hypothetical_only` (2) < `explain_only` (3) < `uncertain_intent` (4)
       - Stage 4: `contradicting_claims` (0) < `uncertain_intent` (1)
       - Stage 5: `binding_failed` (0) < `unsupported_construction` (1)
       - Stage 7: `rule_not_matched` (0) < `scope_mismatch` (1) < excludes reasons (2+)
     - Set `primary_reason = deciding.claim_reason`, `stage_reached = deciding.stage`, `matched_rule = None`, `claim = None`, `evidence = None`, `confirmation_basis = None`, and `reasons = tuple(rejected_in_claim_order)`.
   - **Order-Invariance Guarantee:** Because selection operates solely on the verdict-matching pool by `(highest stage → stage reason priority → lowest index)`, `A-06` (`[negated, question]`) and its reversed counterpart `A-12` (`[question, negated]`) both restrict to the `unconfirmed` pool and deterministically return `("unconfirmed", "uncertain_intent")`, and an `unconfirmed` verdict can never pair with an exclusion reason.

---

## 4. Explicit Verification Basis & Integration with CLI Response Schema v2 (`origin/main` `29a8f63`)

### 4.1 Reconciled `origin/main` (`29a8f63`) Integration Surface

Inspection of `origin/main` (`29a8f6339ff420330332a703fdd701dc2288e6ab`, post-PR #7 `cli-response-schema-v2`) identifies the exact runtime symbols that a future integration PR will interface with:

| File (`origin/main` `29a8f63`) | Verified Symbol & Location | Current Phase A Behavior |
| --- | --- | --- |
| `memory_core/engine.py` | `VALID_RESPONSE_SCHEMAS` (L26), `HISTORICAL_EPISODE_STATUSES` (L27–31), `VERIFIED_EPISODE_STATUSES` (L32–35), `EPISODE_EPISTEMIC_ROLES` (L36–42) | Closed schema versions `(1, 2)` and closed `epistemic_role` mapping (`observation_advice`, `failure_guardrail`, `verified_repair_pattern`, `verified_episode_advice`). |
| `memory_core/engine.py` | `WorktreeState` (L79–154) | Carries `confirmed_trigger_ids: set[str] \| None` (L97) and `trigger_absent_ids: set[str]` (L96) for caller-supplied v1/Phase A trigger flags. |
| `memory_core/engine.py` | `EligibilityVerdict` (L158–165), `GovernanceResult` (L169–178) | `GovernanceResult` returns `applicable_advice: list[tuple[dict, EligibilityVerdict]]` (L176), `used_records` (L177), `used_chars` (L178). |
| `memory_core/engine.py` | `MemoryIndex.project_record_v2(rec, verdict, *, confirmation_basis=None)` (L314–345) | Emits `confirmation_basis` and `epistemic_role` when `confirmation_basis is not None`. |
| `memory_core/engine.py` | `MemoryIndex._is_admissible` (L352–361) & `MemoryIndex._evaluate_record_direct` (L368–619) | Enforces freshness/versions/renames (L400–533), then episode trigger gating (L534–615), keeping `eligibility_result = "historical_only"` for `HISTORICAL_EPISODE_STATUSES` (L578–587). |
| `memory_core/engine.py` | `MemoryIndex.query` (L871–1146) | Schema-v2 Pass 1 (L1002–1053) currently hardcodes `basis = "caller_asserted"` for budget estimation at L1024. |
| `memory_core/cli.py` | `_cmd_query` (L44–162), `main` (L275–338) | Rejects `--allow-unconfirmed-triggers` under `--response-schema 2` (L46–59), wires `--confirm-trigger` into `WorktreeState.confirmed_trigger_ids`, and currently hardcodes `confirmation_basis="caller_asserted"` when projecting `applicable_advice` at L138. |
| `memory_core/CONTRACT_cli_response_v2.md` | §2 Invariants `R-1`–`R-5` (L19–28), §4.1 `confirmation_basis` table (L121–125), §8 Phased Acceptance (L222–237) | Defines 20 Phase A executable fixtures (`CV2-01`–`CV2-19`, `CV2-22`) and 2 Phase B deferred fixtures: `CV2-20` (`deterministic_witness`) and `CV2-21` (`host_attested`). |
| `memory_core/test_response_schema_v2.py` | `PHASE_B_DEFERRED = {"CV2-20", "CV2-21"}` (L13), `test_phase_a_all_20_executable_fixtures_pass_dynamically` (L57), `test_p1_*` (L272–329) | Verifies all 20 Phase A fixtures, v1 golden byte-for-byte parity, and fail-closed trigger gating. |

### 4.2 Verdict-to-Response Mapping Contract

When `deterministic_v2` is integrated into `MemoryIndex` in a future PR (after Gate 3 approval), each candidate episode is evaluated through v1 freshness/lifecycle gates (`_evaluate_record_direct` L380–533) **and** (when `applies_when` is present) `verify_applicability(...)`:

| `deterministic_v2` Verdict | v1/v2 `applicability_result` | `confirmation_basis` | `eligibility_result` (`historical_*` / `verified_*`) | Schema v2 Delivery Bucket (`current_evidence` / `historical_research`) |
| --- | --- | --- | --- | --- |
| `verified` (`primary_reason="ok"`) | `applicable_advice` | `"deterministic_witness"` | **`"historical_only"`** (permanently for `historical_observation`, `historical_failure`, `historical_verified_repair`) / `"current"` (`verified_offline`, `verified_on_fixtures`) | `applicable_advice` (iff freshness, `depends_on`, `conflict_key`, `cannot_link`, `must_link`, and global budget all pass; **never** `selected`) |
| `unconfirmed` (any reason) | `hypothesis_only` | `None` (never admitted) | `"historical_only"` *(or `"needs_verification"`/`"blocked"` if freshness failed)* | `withheld` / `historical` + `withheld` (never `selected` or `applicable_advice`) |
| `excluded` (`negated`, `prohibited`, `explain_only`, `hypothetical_only`, `excludes`) | `trigger_absent` | `None` (never admitted) | `"historical_only"` | `withheld` / `historical` + `withheld` |
| `no_rule` (`no_applies_when`) | Unchanged v1 / Phase A behavior | `"caller_asserted"` only when in `WorktreeState.confirmed_trigger_ids` | Unchanged Phase A behavior | Unchanged v1 / Phase A routing |

### 4.3 Trust-Boundary & Compatibility Invariants for Future Integration

1. **Closing the Hardcoded `"caller_asserted"` Sites Safely Without Breaking v1 `asdict()`:**
   - Notice that `memory_core/cli.py` (L41, L154–158) serializes v1 `withheld` and `historical` verdicts using `dataclasses.asdict(EligibilityVerdict)`. Adding a new field directly onto `EligibilityVerdict` would alter v1 JSON output and break byte-for-byte parity with `v1_baseline_golden.json`.
   - **Design rule:** Keep `EligibilityVerdict` fields **completely unchanged**. Instead, carry per-episode confirmation provenance on `GovernanceResult` (e.g., `confirmation_basis_by_id: dict[str, str] = field(default_factory=dict)` and optional `applicability_traces: dict[str, ApplicabilityResult] = field(default_factory=dict)`), which schema v1 CLI ignores and schema v2 (`MemoryIndex.query` L1024 and `cli._cmd_query` L138) reads directly when calling `MemoryIndex.project_record_v2(rec, verdict, confirmation_basis=basis)`.
   - Pass Step A untrusted claims into `MemoryIndex.query` via an explicit optional keyword parameter (e.g., `applicability_claims: Mapping[str, Sequence[Mapping[str, Any]]] | None = None`, `task_sha256: str | None = None`) kept **strictly separate** from `WorktreeState.confirmed_trigger_ids`.
2. **Non-Escalation Guarantee (`caller_asserted` Never Promotes):**
   - CLI `--confirm-trigger` and `WorktreeState.confirmed_trigger_ids` MUST continue to emit **only** `confirmation_basis = "caller_asserted"` and can **never** emit `"deterministic_witness"` or `"host_attested"`.
   - For episodes carrying `applies_when`, `deterministic_v2` is the sole authority for `"deterministic_witness"`; a caller `--confirm-trigger` flag can never override a verifier `unconfirmed` or `excluded` result into `deterministic_witness` (upholding `CONTRACT_v2_applies_when.md` §1 Guarantee Boundary).
3. **Preserved `eligibility_result` (`R-2` & `CONTRACT_v2_applies_when.md` §6):**
   - `historical_observation`, `historical_failure`, and `historical_verified_repair` permanently keep `eligibility_result = "historical_only"` even when `applicability_verdict = "verified"` and `confirmation_basis = "deterministic_witness"`.
   - Consequently, a `historical_*` episode still cannot satisfy a Fact's hard `depends_on` prerequisite, and no episode ever enters `selected` (`R-1`).
4. **Phase B Fixture Activation Boundary (`CV2-20` Active, `CV2-21` Deferred):**
   - Integrating `deterministic_v2` activates CLI v2 Phase B fixture **`CV2-20`** (`R-OBS` → `applicable_advice` with `confirmation_basis: "deterministic_witness"`, `eligibility_result: "historical_only"`, `epistemic_role: "observation_advice"`).
   - Phase B fixture **`CV2-21`** (`confirmation_basis: "host_attested"`) remains **explicitly deferred** in `PHASE_B_DEFERRED` until a separate owner-approved Stage 6 host adapter exists; it must never be faked, deleted, or reported as passed.
5. **Strict Schema v1 Backwards Compatibility (PEP 387, `R-5`):**
   - Omitted `--response-schema` and explicit `--response-schema 1` remain **byte-for-byte identical** to `evaluation/fixtures/cli_response_v2/v1_baseline_golden.json` (identical stdout, key sets, ordering, and exit codes).
   - All existing frozen v1 tests (`CONTRACT_v1.md` §5) and all 20 CLI v2 Phase A fixtures (`test_response_schema_v2.py`) must pass unchanged.
6. **Git Merge / Rebase Prerequisite:**
   - Branch `applies-when-contract` (`d6a28c2`) diverged from `main` prior to PR #4–#7 (`origin/main` `29a8f63`, which merged `CONTRACT_cli_response_v2.md` and Phase A `--response-schema 2` runtime).
   - Therefore, PR #3 remains strictly spec/fixtures/plan-only; the future `deterministic_v2` implementation PR **MUST branch from merged `main`** (containing both `origin/main` `29a8f63` CLI response schema v2 Phase A and merged PR #3's approved `applies_when` contract).

---

## 5. Verification Plan, Acceptance Gates & Risk Controls

### 5.1 Required Automated Test Matrix (Future Implementation PR)

| Test Category | Target Scope | Mandatory Pass Criterion |
| --- | --- | --- |
| **Development Corpus — Active Profile (`deterministic_v2`)** | **131 directly executable `deterministic_v2` fixtures** (107 frozen original `deterministic_v2` cases from `cases.jsonl` + 24 Round 4 adversarial `deterministic_v2` fixtures covering Stage 5b non-overridability, Stage 4b truncated-witness precedence/multiplicity/non-double-counting, and Phase B §2.3.3 prohibition controls `N-05`/`N-06`) | **131/131 exact `(applicability_verdict, primary_reason)` matches** and **0 false confirmations**. A single false confirmation fails acceptance regardless of recall. |
| **Development Corpus — Deferred Host Fail-Closed Projection** | **11 `deferred_host_confirmation` fixtures** (10 frozen original cases `C-05`, `C-06`, `C-07`, `C-08`, `C-09`, `C-10`, `C-11`, `C-12`, `C-16`, `H-02` + 1 Round 4 deferred case `C-27`; full-protocol expectations preserved intact in fixture files) | **11/11 fail closed as `("unconfirmed", "binding_failed")`** under `deterministic_v2`, never returning `verified`, `needs_trusted_confirmation`, or `confirmation_invalid`. Combined corpus: **142/142**. |
| **Unicode & Code-Point Offset Property Tests** | NFD vs NFC (`e\u0301` vs `\u00e9`, Cyrillic `и\u0306` vs `й`), length-changing casefold (`ß` → `ss`, `İ` → `i\u0307`), astral 4-byte UTF-8 code points preceding witness, exact slice vs NFC-normalized mismatch | Stage 2 checks raw code points pre-normalization; Stages 3/4b/5 normalize token comparisons without shifting raw offsets or double-counting overlapping forms. |
| **Claim-Order Permutation Invariance** | Exhaustive permutations of multi-claim fixtures (`A-06` ↔ `A-12`, `A-04` malformed sibling, mixed `verified`/`excluded`/`unconfirmed`) | Identical `(applicability_verdict, primary_reason, stage_reached)` across every permutation; `reasons` preserved in input claim order. |
| **Pure-Function & Input Immutability Tests** | Deep-copy snapshots of `(record, claims, confirmation, host_context)` before/after `verify_applicability`; repeated-call determinism; mutation attempts on `ApplicabilityResult` | Zero input mutation; `FrozenInstanceError` / `TypeError` on result mutation; bit-identical `to_dict()` across repeated calls. |
| **Non-Escalation & CLI v2 Integration Tests** | Phase A 20 fixtures (`CV2-01`–`CV2-19`, `CV2-22`), newly activated `CV2-20` (`deterministic_witness`), explicit skip/deferral check for `CV2-21` (`host_attested`), `--confirm-trigger` non-escalation, `historical_only` preservation, and `v1_baseline_golden.json` byte-for-byte parity | **100% pass** across all 20 Phase A + `CV2-20` + frozen v1 suites (`evaluation/validate_skill.py`, `unittest discover -s memory_core`, `evaluation`, `examples/capture`, `trials`). |

### 5.2 Independent One-Shot Holdout Gate

Per `CONTRACT_v2_applies_when.md` §7 item 5:
- The unseen holdout set **remains strictly closed** throughout implementation, debugging, and unit testing.
- It may be opened **exactly once** only after (a) the `deterministic_v2` implementation is frozen, (b) all 142/142 development fixtures + property tests pass with zero false confirmations, and (c) the owner explicitly authorizes opening the holdout.
- Acceptance thresholds and holdout labels MUST NOT be modified after opening. Any failure on holdout is recorded honestly without silent post-hoc tuning.

### 5.3 Sequential Owner Approval Gates

| Gate | Trigger & Required Artifact | What It Unlocks |
| :---: | --- | --- |
| **Gate 1 — Contract & Plan Freeze** | Owner approves `DRAFT_V2` (`CONTRACT_v2_applies_when.md`, `adjudication_blind_round4.json`, frozen 142-case dev suite, and this plan) and merges PR #3 into `main`. | Cutting the future implementation branch from merged `main` to implement pure `memory_core/applies_when.py` + unit tests. |
| **Gate 2 — Implementation Freeze & Holdout Opening** | `memory_core/applies_when.py` passes 142/142 dev fixtures + Unicode/immutability/permutation tests with zero false confirmations. | Single one-shot evaluation against the previously unseen holdout corpus. |
| **Gate 3 — CLI / Engine Wiring Enablement** | Holdout passes with zero false confirmations; owner approves integrating `deterministic_v2` into `MemoryIndex.query` and `cli._cmd_query`. | Wiring `deterministic_witness` in `--response-schema 2` (activating `CV2-20`, keeping `--response-schema 1` default and `CV2-21` deferred). |
| **Gate 4 — Future Stage 6 Host Adapter *(Out of Scope)*** | Separate owner-approved host trust-boundary contract, authentication specification, and independent authority review. | Any future design or implementation of `host_attested` / Stage 6 / `CV2-21` (never unblocked by Gates 1–3). |

### 5.4 Engineering Risk Register & Controls

| Risk | Failure Mode | Concrete Control in Plan |
| --- | --- | --- |
| **Unicode offset drift** | Normalizing `task` with NFC/casefold before slicing shifts offsets on NFD accents, `ß`, or `İ`, corrupting Stage 2 or Stage 4b/5 span checks. | Stage 2 slices raw `task` directly; tokenizer emits `(raw, norm, raw_start, raw_end)` tokens preserving raw code-point offsets (§3.0). |
| **Python `bool` subclassing `int`** | `isinstance(True, int)` passes naive `schema_version` or witness offset validation. | Explicit `not isinstance(x, bool)` guards in Stage 1 (`schema_version`) and Stage 2 (`start`, `end`). |
| **Stage 4b target double-counting** | Counting both `підрахунок proposal scoring` and nested `proposal scoring` yields `K = 2` and falsely rejects valid Ukrainian tasks. | Leftmost-longest non-overlapping token scan resolves nested same-target forms to 1 physical occurrence (§3.0, §3.5). |
| **Trimmed pre-action governor bypass (`E-25`–`E-27`)** | Checking `clause_prefix` only on `witness.text` lets a classifier trim `Stop` / `Skip` / `Припини`. | Stage 5b validates `clause_prefix` across **all** tokens from `clause.start` to `ACTION_FORM.start` in the witness clause (§3.6). |
| **v1 `asdict(EligibilityVerdict)` breakage** | Adding `confirmation_basis` to `EligibilityVerdict` alters v1 JSON output and breaks `v1_baseline_golden.json`. | Keep `EligibilityVerdict` fields untouched; carry `confirmation_basis_by_id` on `GovernanceResult` for schema v2 projection only (§4.3). |
| **Caller-assertion privilege escalation** | Allowing `--confirm-trigger` to emit `deterministic_witness` or override `applies_when` `excluded`/`unconfirmed` verdicts. | Separate input channel for Step A claims; `--confirm-trigger` emits strictly `caller_asserted`; `deterministic_witness` produced exclusively by `verify_applicability` (§4.3). |
| **Branch divergence (`applies-when-contract` vs `origin/main`)** | Implementing against pre-PR-#7 branch misses `--response-schema 2` engine/CLI code. | Implementation PR must branch from merged `main` after PR #3 lands (§4.3 item 6). |
