# Memory Core v2 — Structured Applicability Contract (`applies_when`)

**Status:** `DRAFT_V2` — specification, fixtures and invariants only. **All ten review gaps (G1–G10) have normative resolutions in §2–§4, and blind review Rounds 1–4 have been completed and adjudicated (`evaluation/fixtures/applies_when/review_round1.json`, `adjudication_blind_round2.json`, `adjudication_blind_round3.json`, `adjudication_blind_round4.json`). The bounded initial verifier profile is `deterministic_v2` (§2.5); Stage 6 host-authenticated confirmation (§2.4) is explicitly deferred.** **No matcher is implemented, nothing is wired into the CLI or runtime, and the holdout stays closed.** v1 (`CONTRACT_v1.md`) remains the frozen baseline; v2 only adds an optional record field and a verification procedure in front of the existing eligibility checks.

**Why this exists.** Lexical confirmation of an episode's `trigger` was tried and failed three independent ways under review: negation scope, action/object binding inside the task, and action/object binding inside the trigger itself (`trials/audit/review_negatives_a1*.jsonl`, `memory_core/test_confirmation_known_gaps.py`). High lexical overlap does not prove applicability. v2 replaces *guessing* applicability with a *declared, checkable* condition. Lexical retrieval stays what it is good at: finding candidates.

---

## 1. Guarantee Boundary

**v2 guarantees** that an episode carrying `applies_when` is reported `applicable_advice` only if a **verified applicability claim** exists: a proposed claim whose witness is bound to the unmodified task text and whose action, target, polarity and scope satisfy a declared rule and no declared exclusion.

**v2 explicitly does NOT guarantee:**
- That a classifier (LLM or otherwise) understood the task. A classifier output is an *untrusted proposal*, never evidence.
- That the episode's lesson is *true* or *fresh*. Applicability says "this lesson concerns this situation"; truth and freshness remain v1 checks (§6).
- Recall. Uncertainty resolves to abstention, so some applicable episodes will be withheld; stage 4b withholds a claim even when a second mention of its target is harmless.
- Automatic authoring of `applies_when` for old records (§9).

---

## 2. The two-step trust boundary

```
 task + repo context
        │
        ▼
 lexical retrieval ──► candidate episodes            (finds, never confirms)
        │
        ▼
 Step A  PROPOSAL     classifier emits claims        (UNTRUSTED)
        │
        ▼
 Step B  VERIFICATION deterministic verifier         (the only authority)
        │
   verified? ──no/unknown──► abstain  (or trusted-source confirmation)
        │ yes
        ▼
 applicability = applicable_advice
        │
        ▼
 v1 freshness / dependencies / compatibility / budget
        │
        ▼
 selected (current) | historical | withheld
```

**Rule of authority:** no witness → `abstain`; witness without verified applicability → `abstain`; verified applicability → continue to the v1 checks. A classifier can never promote its own proposal.

### 2.1 Step A — proposal (untrusted)

A classifier may return zero or more claims. Every field is a **hint that can only restrict, never confirm**: if a hint disagrees with the value Step B derives, the claim is `unconfirmed` (reason `contradicting_claims`). Step B recomputes `polarity`, `intent` and `temporal_scope` itself (§2.3.2) and checks `action`/`target` against the record's lexicon:

```json
{
  "action": "modify",
  "target": "proposal_scoring",
  "polarity": "affirmed",
  "intent": "change_request",
  "temporal_scope": "current_task",
  "witness": {"text": "Change proposal scoring", "start": 12, "end": 35}
}
```

| Field | Meaning | Allowed values (v2.0) |
| --- | --- | --- |
| `action` | What the task asks to do | `modify`, `perform`, `design`, `plan`, `measure`, `interpret`, `diagnose`, `pin`, `resume`, `compare`, `expand` (closed vocabulary; extensions need a schema bump) |
| `target` | The object of that action, as a normalized identifier | free identifier `[a-z][a-z0-9_]*`, matched by equality against rule targets |
| `polarity` | Is the action asked for? | `affirmed`, `negated`, `prohibited`, `uncertain` |
| `intent` | Why the task mentions it | `change_request`, `explain_only`, `hypothetical_only`, `historical_inquiry`, `diagnosis_of_observed_outcome`, `unknown` |
| `temporal_scope` | When | `current_task`, `historical`, `unknown` |
| `witness` | The text span that grounds the claim | `text` plus **Unicode code-point** offsets (`start` inclusive, `end` exclusive) into the *original, unmodified* task string. The task hash is recorded once in the trace; a witness carries no hash of its own (G8, G9) |

### 2.2 Step B — verification (deterministic, ordered)

Step B is a fixed pipeline. **The order is mandatory** (closes G2): two implementations given the same `(record, task, claims, trusted confirmation, trusted host_context)` must reach the same verdict and the same `primary_reason`. Every stage can stop the pipeline (a *terminal* result) or let it continue.

| # | Stage | Terminal results |
| --- | --- | --- |
| 1 | **Record gate.** `applies_when` present? `schema_version` known? schema and lexicon valid? | no rule → `no_rule`; unknown version → `unconfirmed/unknown_schema_version`; malformed schema → `unconfirmed/invalid_schema`; malformed lexicon → `unconfirmed/invalid_lexicon` |
| 2 | **Input integrity.** The claim set is non-empty; the task hash equals the hash of the task answered. Then, **per claim**: its witness is a code-point slice of the unmodified task | empty set → `unconfirmed/no_witness`; task-hash mismatch → `unconfirmed/witness_not_in_task` (whole set). A claim whose own witness is not a slice is **rejected** (reason `witness_not_in_task` in the trace); the other claims continue |
| 3 | **Derived safety gates, per claim**, computed from the clause containing that claim's witness **whether or not the construction is supported**: negation / prohibition, explain-only, hypothetical, question | a claim whose clause is a proved negation or prohibition is **rejected** as `negated` / `prohibited` (verdict for that claim `excluded`); proved explain-only or hypothetical → rejected `explain_only` / `hypothetical_only` (`excluded`); question or undecidable intent → rejected `uncertain_intent` (`unconfirmed`). The other claims continue |
| 4 | **Consistency between claims about the same pair** (G6) | two claims with the same `(action, target)` whose polarity differs make **both** rejected with `contradicting_claims`, wherever their witnesses lie. Hints are compared at two levels, and both are in force:
| 4b | **Task-text contradiction scan** (plus unresolved cancellation; independent of which claims were submitted). For every claim still alive the verifier scans the **whole task text**, clause by clause, using the record's lexicon forms for the claimed `target` (matched at **whole-token** boundaries after Unicode NFC normalisation and case folding, preserving **leftmost-longest** matching from §2.3.1 rule 5 and original **Unicode code-point** offsets before comparison) and the global §2.3.3 lists. **Non-double-counting:** overlapping target lexicon forms referring to the same physical occurrence in the task text (e.g. `proposal scoring` nested inside `підрахунок proposal scoring`) resolve leftmost-longest to **one** physical occurrence and must not be double-counted. Stage 4b evaluates in strict precedence order **independent of witness completeness** and **never supplies positive applicability evidence** (it can only block or pass through) | **(1) 4b(a) Recognized contradiction (`contradicting_claims`):** another clause contains a lexicon form of the claim's action and target in §2.3.2 order **and** a §2.3.3 negation form → reject `unconfirmed/contradicting_claims`, regardless of whether the claim's witness is complete or truncated and whether or not a claim was submitted for that clause. **(2) 4b(c) Unresolved cancellation / targetless retraction (`uncertain_intent`):** any clause contains a §2.3.3 cancellation/retraction marker, OR a §2.3.3 negation form whose clause has no explicit non-pronoun object (bare negation or anaphoric object only, e.g. `Actually, cancel that.`, `Don't do that.`) → reject `unconfirmed/uncertain_intent`, regardless of witness completeness. **(3) 4b(b) Target-occurrence multiplicity & narrow `E-09` exception:** count distinct physical occurrences (after leftmost-longest resolution) of the claimed `target` across the entire task: • **`0` occurrences** anywhere in the task → Stage 4b passes; claim proceeds to Stage 5a (`binding_failed`). • **`1` occurrence** in the entire task: (i) *inside the witness* → Stage 4b passes; proceeds to Stage 5; (ii) *outside the witness, within the same clause* (exact narrow `E-09` exception) → Stage 4b(b) does not preempt Stage 5; claim proceeds to Stage 5a and returns `binding_failed`; (iii) *outside the witness, in a different clause* → unclassifiable external mention; rejected `unconfirmed/uncertain_intent`. • **`>= 2` occurrences** anywhere in the task (same clause or different clauses) → **remains subject to Stage 4b regardless of witness completeness**; since 4b(a) did not already classify one as a recognized contradiction, rejected `unconfirmed/uncertain_intent`. **(4) 4b(d) Unrelated clauses:** a clause without the target, without a cancellation/retraction marker, and without a targetless/anaphoric negation (e.g. `Do not change logging.`) has no effect. The clause that contains the witness is judged at stage 3, identified by position, not by matching text |
     - *Within one claim (§2.1):* a hint that disagrees with the derived value rejects that claim, reason `contradicting_claims` when the hint is `affirmed`/`negated`/`prohibited` against the opposite derived polarity, and also when the hint is `uncertain` (a classifier that doubts its own claim cannot confirm it). A derived `negated`/`prohibited` reading wins first at stage 3 and is reported as `excluded` regardless of the hint, because that is evidence from the text.
     - *Between two different claims:* opposite **effective polarity** on the same `(action, target)` pair rejects any surviving affirmative claim in that pair as `unconfirmed/contradicting_claims`. A Stage-2-valid claim's **effective polarity** is its Stage 3 derived `negated`/`prohibited` polarity if Stage 3 derived one, or its hinted polarity (`affirmed`, `negated`, `prohibited`, `uncertain`) when Stage 3 derived `affirmed` (so a hinted `negated`/`prohibited` claim on an affirmed clause still blocks a sibling `affirmed` claim on the same pair, as in `W-06`). A claim already rejected at Stage 3 retains its earliest Stage 3 `claim_reason` in the trace while still triggering Stage 4 conflict against any surviving `affirmed` sibling on the same pair.
     A hint can never rescue a claim. Rejected claims never provide evidence for another claim |
| 5 | **Construction binding** (§2.3.2) of each remaining claim, in two mutually exclusive sub-steps: **5a** lexicon binding of `ACTION_FORM` and `TARGET_FORM` inside the witness (`binding_failed`), then **5b** whole-clause syntactic construction check (`unsupported_construction`) | claim failing 5a is marked *construction-failed* (`binding_failed`); claim passing 5a but failing 5b is **terminal** (`unsupported_construction`); when both hold, 5a (`binding_failed`) applies first. Under the bounded initial verifier profile (`deterministic_v2`, §2.5), **both** 5a (`binding_failed`) and 5b (`unsupported_construction`) are terminal |
| 6 | **Optional host confirmation** (§2.4; **explicitly deferred** in `deterministic_v2`, §2.5). Under the full protocol design, eligible **only for Stage 5a (`binding_failed`) claims** and only when a separate trusted `host_context` (`source == "host_api"`) vouches for delivery. **Stage 5b (`unsupported_construction`) is NOT overridable by Stage 6** unless a future owner-approved contract revision defines an explicit, auditable contrary-instruction override policy | **Under `deterministic_v2` (§2.5):** Stage 6 is not run; `host_context` and `confirmation` are ignored fail-closed, and the terminal Stage 5 outcome (`unconfirmed/binding_failed` or `unconfirmed/unsupported_construction`) stands (never returning `verified`, `needs_trusted_confirmation`, or `confirmation_invalid`). **Under the full protocol design (§2.4):** Stage 5b (`unsupported_construction`) stays terminal (`unconfirmed/unsupported_construction`); for Stage 5a (`binding_failed`) claims, absent trusted host delivery → `confirmation` ignored completely (steps 2–6 not evaluated; `binding_failed` stands, or `needs_trusted_confirmation` if trusted `host_context` reports `confirmation_channel_available == true`); host-delivered confirmation failing §2.4.3 steps 2–4 or 6 → `unconfirmed/confirmation_invalid`; failing step 5 → `unconfirmed/rule_not_matched` |
| 7 | **Rule match.** A bound or confirmed `(action, target)` is a pair of `applies_when.any`; `require` holds; no `excludes` entry matches | no pair → `unconfirmed/rule_not_matched`; `require` unmet → `unconfirmed/scope_mismatch`; `excludes` hit → `excluded/<exclude reason>`; otherwise `verified/ok` |
| 8 | **v1 governance** (freshness, dependencies, conflicts, budget) | outside the applicability verdict (§6) |

Rules for the pipeline:
- **The verifier never relies on the completeness of the claim list, or of any word list (stage 4b).** A classifier that omits the claim for a prohibition cannot make an action verifiable: stage 4b reads the task itself, matching target lexicon forms at whole-token boundaries after NFC normalisation and case folding with leftmost-longest non-double-counting of overlapping forms (e.g. `proposal scoring` inside `підрахунок proposal scoring` counts as one physical occurrence) and preserving original Unicode code-point offsets. Because the negation list of §2.3.3 is finite and a prohibition can be worded without any listed form (`Leave X alone`, `Stop changing X`, `Cease ...`), stage 4b does **not** treat "no listed negation found" as proof of no contradiction: it enforces strict precedence **4b(a) → 4b(c) → 4b(b)** independent of witness completeness, so a second physical occurrence of the same target anywhere in the task (`>= 2` occurrences) or a sole occurrence in a different clause is `uncertain_intent` even if the witness is truncated; only a single task-wide occurrence lying outside the witness in the **same clause** (`E-09`) proceeds to Stage 5a (`binding_failed`). Likewise, a follow-up retraction that omits the target (`Actually, cancel that.`, `Don't do that.`) is caught by stage 4b(c) as `uncertain_intent` (fixtures `X-16`–`X-18`). This is deliberately stricter than detecting only listed negations. **Known cost:** a legitimate repeat (`Change X. Also change X in the docs.`) has the same shape as `Stop changing X` and is deliberately kept `unconfirmed/uncertain_intent` (fixture `X-13`); stage 4b is not weakened to improve recall. 4b can only *block* a claim; it never supplies positive applicability evidence for one. Whatever the verifier cannot classify ends `unconfirmed`, never `verified`.
- **A claim that a stage rejected is not evaluated by later stages.** Stage 5 is never run for a claim that was rejected at stage 3 or 4, so a question or a negated claim ends with its stage-3/4 reason and never with `binding_failed` or `unsupported_construction` (fixtures T-01, T-02).
- **A stage can only reduce confidence.** A later stage never undoes a terminal result of an earlier one. In particular a confirmation (stage 6) cannot remove anything decided in stages 1–4 (which closes the C-13 hole in the general case) and **cannot override Stage 5b (`unsupported_construction`)** even under the full protocol design (§2.4.4); under `deterministic_v2` (§2.5), both Stage 5a and Stage 5b are terminal.
- **All reasons are recorded, one is primary - at two levels (G2/G7 reconciled).** *Per claim:* a claim has one `claim_reason`, the reason of the **earliest** stage that rejected it; within one stage the fixed priority is: stage 1: `unknown_schema_version` > `invalid_schema` > `invalid_lexicon`; stage 2: `witness_not_in_task` > `no_witness`; stage 3: `prohibited` > `negated` > `hypothetical_only` > `explain_only` > `uncertain_intent` (a question is decided before this list is consulted, by the reading rules below: it is always `uncertain_intent`); stage 5: `binding_failed` > `unsupported_construction`; stage 7: `rule_not_matched` > `scope_mismatch` > excludes reason. *Per set:* `primary_reason` is **not** the earliest stage over the whole set. It is the `claim_reason` of the deciding claim chosen from the **verdict-matching** claim pool by the aggregation rule below, so the verdict and `primary_reason` always come from the same claim and cannot disagree. The set-level failures (empty set, task-hash mismatch, record gate) are a single stage-1/2 result and use the per-claim priority above.
- **Aggregation across claims (G7, refined).** Claims are independent until stage 4; there is no stage at which one claim's rejection ends the evaluation of another claim's independent action.
  1. *Per claim:* stages 2, 3 and 5-7 act on each claim alone. A claim is **rejected** at the first stage that fails it, and a rejected claim contributes nothing to any other claim (a negated claim cannot supply the object or the intent for an affirmed one).
  2. *Between claims:* stage 4 pairs Stage-2-valid claims by `(action, target)`. Opposite **effective polarity** (Stage 3 derived `negated`/`prohibited`, or restrictive hinted polarity when Stage 3 derived `affirmed`) on the same pair rejects any surviving affirmative claim in that pair (`contradicting_claims`, fixtures `A-02`, `X-02`, `W-06`), while preserving an already-excluded claim's earliest Stage 3 `claim_reason` in the trace. A negation of a *different* pair does not touch an affirmed claim ("Do not change logging; change proposal scoring").
  3. *Set-level failures* are only: empty set, and a task-hash mismatch. A malformed claim is rejected on its own and does not invalidate the set.
  4. *Verdict and deciding claim:*
     - `verified` (with `primary_reason = ok`) if at least one non-rejected claim reaches `verified/ok`.
     - Otherwise, `excluded` is returned only if **every** rejected claim is an exclusion (proved negation, prohibition, explain-only or hypothetical, or a matching `excludes` entry).
     - Otherwise (if **any** rejected claim is undecided — a question, `uncertain_intent`, `binding_failed`, `unsupported_construction`, `rule_not_matched`, `contradicting_claims`, `confirmation_invalid`, `needs_trusted_confirmation`, etc.), the set verdict is `unconfirmed`, because inapplicability is then not proved for that claim (G3).
     - To choose the deciding claim for `primary_reason`, restrict to the **verdict-matching** pool of rejected claims (all `excluded` claims when the set verdict is `excluded`; strictly the `unconfirmed` claims when the set verdict is `unconfirmed`). Within that verdict-matching pool, select the claim that reached the **highest stage**, break ties at the same stage by that stage's fixed reason priority (above), and break any remaining ties by lower claim index. Because `primary_reason` is chosen exclusively from the verdict-matching pool, a mixed set such as `A-06` and its reversed claim ordering `A-12` (`[negated, question]` and `[question, negated]`) both deterministically yield `unconfirmed/uncertain_intent`, and a set can never pair `unconfirmed` with an exclusion reason. A set of only-rejected claims is never `verified`.
  5. *Reasons:* the trace lists every rejected claim with its reason and stage; `primary_reason` is the `claim_reason` of the deciding claim chosen in step 4 (or `ok`); no other claim's reason can become primary.
- **Unicode.** `start`/`end` are Unicode code-point offsets (`start` inclusive, `end` exclusive) into the task text **exactly as supplied, with no normalisation of any kind before the witness check**; `task_sha256` is the SHA-256 of the UTF-8 encoding of that same text. NFC and case folding apply only to lexicon *comparison* (§2.3.1), never to witness integrity.

**Stage 3 reading rules** (closes the overlap found when G3 was cross-checked on S-02):
- *Prohibition* is a negation whose clause also contains a strengthening form from the global list (`under any circumstances`, `never`, `must not`, `forbidden`, `prohibited`, `ні за яких умов`, `заборонено`); it yields `excluded/prohibited`, plain negation yields `excluded/negated`.
- *Explain-only* is proved only when the clause **begins** with an explain/describe form (`explain`, `describe`, `поясни`, `опиши`) and contains no historical form. A clause that is both explanatory and historical (`Explain why scoring changed historically`) is **not** explain-only: it is a historical inquiry, which is `unconfirmed/uncertain_intent` here and is routed to `historical_research` by I-6.
- *Hypothetical* is proved only by a conditional form (`if`, `якщо`, `suppose`) in a clause that is **not a question**. A question always wins over a conditional form: `What if we changed proposal scoring?` is `unconfirmed/uncertain_intent`, while `If we change proposal scoring, ...` (not a question) is `excluded/hypothetical_only`. A question does not prove an intention to act, and it does not prove the opposite either.
- A clause that begins with an interrogative or modal form, or ends with `?`, is a question: `unconfirmed/uncertain_intent`, never `excluded`.
- When two readings conflict in one clause (for example a negation inside a question), the verdict is `unconfirmed/uncertain_intent`; stage 3 never guesses between them.

Classifier hints (`polarity`, `intent`, `temporal_scope`) are consulted only at stage 4 and can only restrict.

### 2.3 Task intent evidence (closes review gap G1)

A verifier may mark a claim `verified` only from a **`TaskIntentEvidence`** record. The proposing classifier output is never one.

```json
{
  "source": "deterministic_construction",
  "action": "modify",
  "target": "proposal_scoring",
  "polarity": "affirmed",
  "witness": {"text": "Change proposal scoring", "start": 12, "end": 35},
  "action_form": "change",
  "target_form": "proposal scoring",
  "lexicon_entry": "R-002.lexicon[0]",
  "task_sha256": "..."
}
```

| `source` | May confirm applicability? | Notes |
| --- | --- | --- |
| `llm_proposal` | **No.** It is only the input to Step B. | Includes any output of a model, rule engine or heuristic that is not defined in this section. |
| `deterministic_construction` | **Yes**, only for the constructions in §2.3.2. | Produced by the verifier itself from the witness text and the record's `lexicon`; emits `confirmation_basis: "deterministic_witness"` in CLI response schema v2. The sole active verification source in `deterministic_v2` (§2.5). |
| `host_authenticated_confirmation` | **Yes**, within the confirmation's own bounds (full protocol only). | Defined in §2.4 (`host_attested`); **explicitly deferred** in `deterministic_v2` (§2.5) and unavailable when no host channel exists. |
| none / ambiguous natural language | **No** → `unconfirmed`. | Includes every construction not listed in §2.3.2. |

#### 2.3.1 The lexicon

Mapping from surface words to the closed `action` vocabulary and to target identifiers is **declared in the record**, never inferred:

```yaml
applies_when:
  schema_version: 1
  lexicon:
    actions:
      modify:
        en: [change, changing, modify, modifying, update, updating]
        uk: [змінити, змінювати, змінюй, змінюю]
    targets:
      proposal_scoring:
        en: [proposal scoring]
        uk: [підрахунок proposal scoring]
  any:
    - action: modify
      target: proposal_scoring
```

Rules:
1. Forms are lowercase strings compared at **whole-token (word) boundaries** after Unicode NFC normalisation and case folding. No stemming, no fuzzy matching, no edit distance, and no mid-word substring matching (for example, lexicon form `change` does not match `changed` or `unchanged`).
2. A form belongs to exactly one `action` or one `target` within a record; a duplicate form is a schema error and the record has no usable rule (`unknown_schema_version`-style fail closed, reason `invalid_lexicon`).
3. The lexicon is authored with the rule and reviewed like code. A classifier cannot add, remove or alter entries. Records without a `lexicon` have no supported construction, so only `trusted_confirmation` can verify them.
4. Negation forms are a fixed, versioned, **global** list in this contract (§2.3.3), not per record.
5. **Overlapping forms resolve leftmost-longest.** When several forms of the same action or target match inside a witness, the verifier takes the one that starts earliest and, among those, the longest. A form that is a substring of a longer form of another action or target in the same record is a schema error (`invalid_lexicon`), because the choice would be ambiguous. (Found by the G1 cross-check: `proposal scoring` is a suffix of `підрахунок proposal scoring`; without this rule the gap word `підрахунок` made a valid Ukrainian construction look unsupported.)

#### 2.3.2 Supported constructions (v2.0)

The verifier recognises exactly one whole-clause affirmative command construction. A claim is `deterministic_construction`-verified only if the **entire clause** containing its witness (not merely the classifier-chosen substring) matches all of:

```
clause   :=  [clause_prefix]  ACTION_FORM  [gap]  TARGET_FORM  [trailing]
clause_prefix := empty OR one entry from the closed Allowed command lead-in list (§2.3.3),
                 evaluated over ALL tokens in the witness's clause BEFORE ACTION_FORM
                 (whether or not those tokens were included inside witness.text)
gap      :=  zero to two tokens from the function-word list (articles and prepositions, §2.3.3)
```

and, in addition:
1. `ACTION_FORM` is a lexicon form of the claimed `action`; `TARGET_FORM` is a lexicon form of the claimed `target`; **both occur inside the witness**, action first.
2. The witness lies inside one clause: it contains no clause separator (`;` `.` `!` `?` or a contrast word from §2.3.3).
3. The clause prefix (`clause_prefix`) is empty or matches one entry of the closed Allowed command lead-in list (§2.3.3). Any other token before `ACTION_FORM` inside the witness's clause — including an unlisted governing verb or unsupported negation such as `Stop`, `Cease`, `Skip`, `Postpone`, or `Припини` — makes the clause **not a supported command** (`unconfirmed / unsupported_construction`), even if the classifier trimmed it out of `witness.text` (fixtures `E-25`–`E-27`).
4. No negation form from §2.3.3 occurs **anywhere in the clause** that contains the witness, before or after the action, at any distance; a negation form in a different clause does not count at stage 3 (so `Do not change logging; change proposal scoring` is evaluated per clause, while stage 4b still scans other clauses for contradictions and unresolved cancellations).
5. No form of a *different* action or target of the same record occurs between `ACTION_FORM` and `TARGET_FORM`.
6. `polarity` is derived by the verifier (`affirmed` iff rules 2–4 hold, `negated` if a negation form is present in the clause). The classifier's `polarity` field is ignored for verification.

Anything else (passive voice, relative clauses, coordination or any other word between `ACTION_FORM` and `TARGET_FORM` that is not an allowed function word, any unlisted `clause_prefix`, pronoun targets, quoted text) is **not supported**. Text *after* `TARGET_FORM` (`trailing`) is not part of the construction and is not examined for binding, except for the clause-wide negation check of rule 4 and the stage 4b scan. It does not by itself make a construction unsupported.

**Deterministic Stage 5 reason boundary (`binding_failed` vs `unsupported_construction`):** Stage 5 evaluates two mutually exclusive sub-steps in fixed order:
1. **`binding_failed` (checked first):** in the witness, the verifier fails to bind a whole-token lexicon `ACTION_FORM` for the claimed `action` **or** fails to bind a whole-token lexicon `TARGET_FORM` for the claimed `target` (for example: an unlisted verb such as `alter`, `changed`, or `перепиши`; an unlisted or partial target such as `scoring` or `proposal logging`; a pronoun target such as `it`; or a target occurring only outside the witness).
2. **`unsupported_construction` (checked only if both forms bound inside the witness):** both `ACTION_FORM` and `TARGET_FORM` are recognised in the record's lexicon inside the witness, **but** the clause fails a syntactic construction constraint (wrong order with target before action, disallowed `clause_prefix` such as `Stop`/`Skip`/`Припини`, unsupported `gap` exceeding two allowed function words or containing a non-function word, intervening lexicon form of another action/target, or a clause separator inside the witness).

When both conditions hold (for example, passive voice `Proposal scoring should be changed` where `changed` is absent from the lexicon and the target also precedes the verb), `binding_failed` applies first.

A clause that ends in `?`, or that begins with an interrogative or modal form (`should`, `could`, `would`, `can`, `may` and their UK counterparts) is a **question**: its `intent` is `unknown`.

`intent` and `temporal_scope` are likewise **derived**, not taken from the classifier: consistent with the §2.2 Stage 3 reading rules, the verifier assigns `explain_only` **only** when the witness's clause begins with an explain/describe form (`explain`, `describe`, `поясни`, `опиши`) and contains no historical form (interrogative and modal openings are questions with `intent: unknown`, never `explain_only`), `hypothetical_only` when a conditional form occurs in a non-question clause, `historical_inquiry` when a historical form occurs, otherwise `change_request`. If it cannot assign one of these with certainty, `intent` is `unknown`, which never satisfies a rule that has `require` or `excludes` on `intent`.

#### 2.3.3 Global closed lists (versioned with the contract)

| List | EN | UK |
| --- | --- | --- |
| Negation | `not`, `don't`, `do not`, `must not`, `never`, `no`, `without`, `avoid`, `refrain`, `prohibit`, `prohibited`, `forbid`, `forbidden` | `не`, `без`, `ніколи`, `заборонено`, `уникай`, `ні за яких умов` |
| Prohibition strengthening | `under any circumstances`, `never`, `must not`, `forbidden`, `prohibited` | `ні за яких умов`, `заборонено` |
| Allowed command lead-in | `please` | `будь ласка` |
| Cancellation / retraction | `cancel`, `scratch`, `ignore`, `disregard`, `never mind`, `nevermind`, `forget`, `abort`, `undo`, `actually`, `on second thought` | `скасуй`, `скасувати`, `відміни`, `відмінити`, `забудь`, `ігноруй`, `не треба`, `не потрібно`, `насправді`, `передумав`, `передумала` |
| Anaphoric object (for targetless negation) | `it`, `that`, `this`, `those`, `them`, `so` | `це`, `те`, `його`, `її`, `їх` |
| Contrast / clause break | `but`, `however`, `though` | `але`, `однак` |
| Function words allowed in `gap` | `the`, `a`, `an`, `of`, `for`, `to`, `in` | `в`, `у`, `для`, `до` |
| Interrogative / explain / modal | `what`, `why`, `how`, `explain`, `describe`, `does`, `should`, `could`, `would`, `can`, `may` | `що`, `чому`, `як`, `поясни`, `опиши`, `чи`, `можна`, `варто` |
| Conditional | `if`, `suppose`, `what if` | `якщо`, `припустимо` |
| Historical | `historically`, `previously`, `was`, `were`, `changed` | `історично`, `раніше`, `було` |

The lists are part of the schema: extending one is an additive change requiring a new fixture for each entry and a `schema_version` bump if it can change an existing verdict (§8). **The lists are a development proposal, not a vetted vocabulary.**

#### 2.3.4 What this deliberately does not do

- No paraphrase understanding, no stemming, no synonym expansion beyond the author's lexicon, no cross-language inference other than listed forms. I-10 therefore holds **only for forms present in both language lists**; a task phrased in a form that is not listed is `unconfirmed`, never guessed.
- Recall is intentionally low. The verifier abstains on everything outside §2.3.2.
- A construction being supported shows that the task *states* the action on the target. It does not show the episode's lesson is correct, fresh or relevant to the repository state (§6).

### 2.4 Trusted confirmation (closes review gap G10)

> **Profile status:** §2.4 specifies the full-protocol host-authenticated confirmation design (`host_authenticated_confirmation` / `host_attested`), which is kept intact together with all historical fixtures, but is **explicitly deferred** from the bounded initial verifier profile (`deterministic_v2`, §2.5). **Deferring Stage 6 does not resolve future host authority:** any future host adapter and Stage 6 enablement require their own owner-approved contract, trust-boundary specification, and independent review.

**v2.0 full-protocol sources of verification, in order of preference:** (1) `deterministic_construction` (§2.3), the primary path (and sole active path in `deterministic_v2`, §2.5); (2) `host_authenticated_confirmation`, an optional deferred path for Stage 5a (`binding_failed`) tasks whose wording the verifier cannot bind lexically. Nothing else may create trust. Signed files and a separate confirmation service are explicitly deferred.

#### 2.4.1 Trust boundary

Memory Core **cannot tell whether a human or an agent started a process** when both have the same rights. Therefore no value inside the process — and no field inside the `confirmation` JSON object itself — can establish trust by itself. A confirmation counts only if it reaches the verifier through a **host channel that the model cannot write to**, attested by a separate trusted `host_context` input (`source == "host_api"`). Any `delivered_via`, `current_session_id`, `current_checkout_revision`, or `claimed_issuer` field placed inside the `confirmation` payload is **untrusted and ignored**: it proves neither authenticated delivery, nor issuer identity, nor current session/checkout state. If trusted `host_context` is absent (`null`) or has `source != "host_api"`, it is ignored as absent, `trusted_confirmation` is unavailable, and the skill stays fail-closed: ambiguous tasks remain `unconfirmed`. The skill keeps working without any host adapter, because G1 does not need one.

Trusted `host_context` (separate host API input, never read from task text, claims, CLI flags, repo files, or the `confirmation` JSON):

```yaml
host_context:
  source: host_api                           # any other value is untrusted and ignored as absent
  confirmation_channel_available: true       # whether the host offers an authenticated channel
  confirmation_delivered_via_host_channel: true  # host attests this confirmation arrived on that channel
  current_session_id: "S-1"                  # live session id supplied by the host
  current_checkout_revision: "rev-1"         # live checkout revision supplied by the host
  attested_issuer_id: "verified_host_actor"  # issuer identity vouched for by the host
```

| Input path | Counts as confirmation? |
| --- | --- |
| Host-authenticated channel attested by trusted `host_context` (`source == "host_api"`, `confirmation_channel_available == true`, `confirmation_delivered_via_host_channel == true`) | **Yes**, if it validates (§2.4.3) |
| Self-asserted JSON fields inside `confirmation` (e.g. `delivered_via: "host_channel"`, `current_session_id`, `current_checkout_revision`, `claimed_issuer`) without trusted `host_context` | **No** (ignored completely at Stage 6) |
| LLM output, including a `trusted_source` / `issuer_id` field in it | **No** |
| CLI flag such as `--trusted-role=owner`, or any argument the calling process supplies | **No** |
| `AGENTS.md`, YAML, JSON or any file in the repository or working directory | **No** (the agent can edit them) |
| An audit journal of past decisions | **No** (a record of authority is not authority) |
| Signed file; separate confirmation process | Deferred (not in v2.0) |

#### 2.4.2 Confirmation format

```yaml
confirmation:
  schema_version: 1
  source_type: host_authenticated
  issuer_id: <attested by trusted host_context.attested_issuer_id, never taken from this JSON>
  session_id: "..."
  task_sha256: "..."            # hash of the task being answered
  episode_id: R-002
  episode_digest: "..."         # sha256 of the canonical JSON of the record (below)
  rule_id: "applies_when.any[0]"
  decision: confirm
  scope: single_task
  checkout_revision: "..."
  evidence:
    action: modify
    target: proposal_scoring
    witness: {text: "Change proposal scoring", start: 12, end: 35}
```

`episode_digest` is the SHA-256 of `json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"))` over the stored record, so any edit to the record or its `applies_when` changes it.

#### 2.4.3 Validation (all must hold; checked in this order)

1. **Authenticated host delivery gate:** a separate trusted `host_context` (`source == "host_api"`) is present with `confirmation_channel_available == true` and `confirmation_delivered_via_host_channel == true` (§2.4.1). Self-supplied fields inside `confirmation` (`delivered_via`, `current_session_id`, `current_checkout_revision`, `claimed_issuer`) never satisfy this check. If step 1 fails, `confirmation` is **ignored completely** (steps 2–6 are not evaluated, as if `confirmation` were absent).
2. `schema_version == 1`, `source_type == host_authenticated`, `decision == confirm`, `scope == single_task`.
3. Trusted `host_context` supplies non-empty `current_checkout_revision`, `current_session_id`, and `attested_issuer_id`, and `task_sha256`, `episode_id`, `episode_digest`, `checkout_revision`, and `session_id` equal the values of the current task, record, and trusted `host_context` (`current_checkout_revision`, `current_session_id`).
4. `evidence.witness` is a slice of the unmodified task (I-3) and `(evidence.action, evidence.target, evidence.witness)` matches a Stage 5a (`binding_failed`) claim from stage 5 (which already passed stages 2–4b). Stage 5b (`unsupported_construction`) claims are terminal and are never eligible for Stage 6 confirmation (§2.4.4).
5. `(evidence.action, evidence.target)` is a pair in the record's `applies_when.any`; otherwise the result is `rule_not_matched`.
6. `rule_id` names a rule whose pair equals the evidence pair.

A confirmation that passes step 1 and fails 2–4 or 6 gives `unconfirmed` / `confirmation_invalid`; failing step 5 gives `unconfirmed` / `rule_not_matched`. Failure at step 1 means the confirmation is ignored completely, as if absent (so the claim keeps its Stage 5a reason `binding_failed`, or `needs_trusted_confirmation` if trusted `host_context` reports `confirmation_channel_available == true` without a host-delivered confirmation). In `deterministic_v2` (§2.5), Stage 6 is deferred and steps 1–6 do not run at all.

#### 2.4.4 What a confirmation may and may not do

**Derived safety gates are evaluated on the task, independently of construction, and run before a confirmation is considered.** Negation (§2.3.2 rule 4), explain-only and hypothetical intent, and contradicting claims are derived from the clause that contains the witness *even when the construction itself is unsupported*; if any fires, the result is that reason and a confirmation is never looked at. (Found by the G10 cross-check on C-13: without this, "Do not alter the proposal scoring" had a construction failure that a confirmation could remove, silently dropping the negation. The full ordering of checks is gap G2 and is fixed in §2.2.)

Even under the full protocol design, a confirmation may resolve **only Stage 5a (`binding_failed`)** on a submitted claim (unlisted affirmative wording such as `C-05`, where the verifier cannot bind an action or target lexicon form inside the witness). **Stage 5b (`unsupported_construction`) — which catches safety-relevant unlisted pre-action governors such as `Stop`, `Skip`, and `Припини` (`E-25`–`E-27`) — is NOT overridable by Stage 6 confirmation** unless a future owner-approved contract revision defines an explicit, auditable contrary-instruction override policy. Confirmation cannot create a claim from nothing, so `no_witness` is not overridable. Under `deterministic_v2` (§2.5), Stage 6 is deferred and neither Stage 5a nor Stage 5b can be cleared by confirmation.

| Check | May a confirmation bypass it? |
| --- | --- |
| Stage 5a lexicon binding failure (`binding_failed`, e.g. unlisted affirmative wording as in `C-05`) | **Yes** (under full protocol when Stage 6 is enabled; deferred in `deterministic_v2`), for the confirmed action and target only |
| Stage 5b disallowed syntax / unlisted pre-action governor (`unsupported_construction`, e.g. `Stop`, `Skip`, `Припини` in `E-25`–`E-27`) | **No** (terminal; not overridable by Stage 6 unless a future owner-approved contract revision defines an explicit, auditable contrary-instruction override policy) |
| `(action, target)` not in `applies_when` | No (`rule_not_matched`) |
| Unknown `schema_version`, `invalid_lexicon` | No |
| Derived negation, `explain_only`, `hypothetical_only`, contradicting claims | No |
| v1 source SHA-256, versions, dependencies | No (I-7) |
| `cannot_link`, `conflict_key`, `must_link`, budget | No (I-9) |
| Superseded or invalid record | No |
| An inactive scope amendment (e.g. `R-007`) | No |

Even the owner cannot make a stale fact current with one confirmation. Changing a rule needs the normal contract-editing process.

#### 2.4.5 Lifetime and storage

A confirmation belongs to **one task in one session** and is never written into `FACTS.yaml`, `REASONING_BANK.yaml` or any record: applicability is a property of a (task, episode) pair, so a stored `confirmed: true` could leak from "change scoring" to "explain scoring". It is invalid when the task text, the record or its `applies_when`, the checkout, or the session changes, and when the session ends. Reuse without re-validation is forbidden. A journal for audit may exist but is not a source of authority; its presence never confirms anything.

#### 2.4.6 Open points proposed here for owner review

- Confirmation may not override derived negation or explain-only intent, and may not override Stage 5b (`unsupported_construction`) without an explicit, auditable contrary-instruction override policy approved in a future contract revision.
- `session_id` and the `confirmation_invalid` reason code are additions needed to express the owner's invalidation list.
- The witness inside a confirmation uses code-point offsets like §2.1; the owner's example showed a bare string.
- Nothing here authenticates a host. That is the host adapter's job and is not implemented or specified. Deferring Stage 6 in `deterministic_v2` (§2.5) does not resolve future host authority; any future host adapter and Stage 6 enablement require their own owner-approved contract, trust-boundary specification, and independent review.

### 2.5 Bounded initial verifier profile (`deterministic_v2`)

To allow a clean, fail-closed initial implementation without prematurely granting unauthenticated or unreviewed host authority, this contract defines the **bounded initial verifier profile `deterministic_v2`** (adjudicated in `evaluation/fixtures/applies_when/adjudication_blind_round4.json`):

1. **Deterministic verification only:** `deterministic_v2` implements deterministic construction verification only (§2.3), producing `confirmation_basis: "deterministic_witness"` in CLI response schema v2. Authenticated host confirmation (Stage 6 / §2.4, `host_authenticated_confirmation` / `host_attested`) is **explicitly deferred** from this initial verifier profile.
2. **No self-promotion or caller promotion:**
   - Confirmation payloads (`confirmation`) **cannot independently produce `verified` applicability**.
   - **Caller assertions** (`caller_asserted`, CLI flags such as `--confirm-trigger` or `--trusted-role=owner`, model JSON, `AGENTS.md`, or self-asserted `confirmation` fields) **cannot be promoted into `deterministic_witness` or `host_attested`**.
3. **Stage 5b non-overridability & future-authority honesty:**
   - In `deterministic_v2`, **both** Stage 5a (`binding_failed`) and Stage 5b (`unsupported_construction`) are terminal.
   - Even under the full protocol design (§2.2 Stage 6 and §2.4.4), **Stage 5b (`unsupported_construction`)** — which catches safety-relevant unlisted pre-action governors such as `Stop`, `Skip`, and `Припини` (`E-25`–`E-27`) — is **not overridable** by Stage 6 confirmation unless a future owner-approved contract revision defines an explicit, auditable contrary-instruction override policy.
   - **Deferring Stage 6 does not resolve future host authority.** Any future host adapter and Stage 6 enablement require their own owner-approved contract, trust-boundary specification, and independent review.
   - The full-protocol §2.4 design and all historical fixtures remain preserved intact (neither deleted nor overwritten).
4. **Fail-closed behavior when host input (`host_context` and/or `confirmation`) is supplied while host verification is unavailable/deferred (`deterministic_v2`):**
   - Stages 1–4b execute identically and retain full terminal authority. Accordingly, host-related cases terminating before Stage 6 (`C-13`, `C-14`, `C-15`, `T-02`), deterministic-pass cases (`E-24`, `H-06`), and absent/untrusted host delivery cases (`C-01`–`C-04`, `C-17`, `C-18`, `H-01`, `H-03`–`H-05`) remain directly executable with identical outcomes.
   - For any claim failing Stage 5 (`binding_failed` or `unsupported_construction`) when host verification is unavailable/deferred, Stage 6 is not run, `host_context` and `confirmation` are ignored fail-closed, the verifier **never** returns `verified`, **never** returns `needs_trusted_confirmation` or `confirmation_invalid`, and returns the terminal Stage 5 outcome (`unconfirmed / binding_failed` for Stage 5a; `unconfirmed / unsupported_construction` for Stage 5b).
5. **Exact acceptance partition of the 117 original development cases:**
   The 117 frozen original development cases in `evaluation/fixtures/applies_when/cases.jsonl` partition cleanly into two disjoint, exhaustive sets:

   | Partition | Count | Case IDs | Outcome under `deterministic_v2` |
   | --- | ---: | --- | --- |
   | `deterministic_v2` | 107 | All original cases except the 10 deferred cases below (including `C-01`–`C-04`, `C-13`–`C-15`, `C-17`, `C-18`, `E-24`, `H-01`, `H-03`–`H-06`, `T-02`) | Directly executable with unchanged full-protocol `(expected_verdict, expected_reason)` |
   | `deferred_host_confirmation` | 10 | `C-05`, `C-06`, `C-07`, `C-08`, `C-09`, `C-10`, `C-11`, `C-12`, `C-16`, `H-02` | Full-protocol expectations preserved intact in `cases.jsonl`; deterministic fail-closed outcome when host verification is unavailable is `unconfirmed / binding_failed` |

   New adversarial fixtures added in Round 4 adjudication extend this partition while preserving all 117 original cases unchanged.

---

## 3. Record schema

`applies_when` is an **optional** field on episodes. Absent means "unstructured legacy record" (§9).

```yaml
id: R-002
trigger: >
  Changing proposal scoring, report denominators, or historical rescoring.
applies_when:
  schema_version: 1
  lexicon:                   # §2.3.1: the only source of word -> action/target mapping
    actions:
      modify:  {en: [change, changing], uk: [змінити, змінюй]}
      perform: {en: [perform, run], uk: [виконати]}
    targets:
      proposal_scoring:      {en: [proposal scoring], uk: [підрахунок proposal scoring]}
      report_denominators:   {en: [report denominators], uk: []}
      historical_rescoring:  {en: [historical rescoring], uk: []}
  any:                       # at least one pair must match
    - action: modify
      target: proposal_scoring
    - action: modify
      target: report_denominators
    - action: perform
      target: historical_rescoring
  require:                   # optional; every listed field must match the verified claim
    temporal_scope: current_task
  excludes:                  # any match blocks the rule
    - intent: explain_only
    - intent: hypothetical_only
    - polarity: negated
    - polarity: prohibited
```

Semantics:
- `any` is a list of **complete** `(action, target)` pairs. A pair is an atom: `pin → saved_rows` does not follow from `pin → trial_inputs` and `compare → saved_rows` (I-1).
- `historical_rescoring` names an *operation to perform*. A task *about the past* is a separate concern handled by `temporal_scope` and the read mode (I-6); it does not satisfy a rule by mentioning history.
- `excludes` entries are conjunctions of the listed fields; a bare `polarity: negated` blocks every negated claim.
- `schema_version` is mandatory when `applies_when` is present (G4):

  | State | Result |
  | --- | --- |
  | `applies_when` absent | `no_rule` / `no_applies_when` |
  | supported `schema_version` | normal pipeline |
  | unknown `schema_version` | `unconfirmed` / `unknown_schema_version` |
  | `applies_when` present but malformed (missing or non-integer version, missing `any`, non-list, unknown key in a pair) | `unconfirmed` / `invalid_schema` |

  An unknown version is **never best-effort parsed and never falls back to the legacy mechanism**. Legacy records stay reachable in `historical_research`, but v2 does not promote them.
- The original `trigger` text is preserved verbatim. `applies_when` is added beside it, never in place of it (§8).

---

## 4. Verdict and trace

**Meaning of the four verdicts (closes G3).** They are four different claims, not a scale:

| Verdict | Claim made | Evidence needed |
| --- | --- | --- |
| `verified` | applicability **proved** | a passed pipeline (§2.2) |
| `excluded` | inapplicability **proved** | a *proved* negation, prohibition, explain-only or hypothetical reading, or a matching `excludes` entry |
| `unconfirmed` | **not enough evidence either way**, or the verifier could not decide | anything else |
| `no_rule` | the record has no structured rule | `applies_when` absent |

The absence of positive evidence is never evidence of inapplicability: a result that merely lacks proof is `unconfirmed`, not `excluded`. A negation or intent counts as *proved* only when it is derived from a clause by §2.3.2/§2.3.3 with no unresolved alternative reading. A question (`?`, interrogative or modal opening), an unlisted form or a clause the verifier cannot classify is `unconfirmed/uncertain_intent`.

Verification returns, per candidate episode:

| Field | Values |
| --- | --- |
| `applicability_verdict` | `verified`, `excluded`, `unconfirmed`, `no_rule` |
| `primary_reason` | `ok`, `no_witness`, `witness_not_in_task`, `binding_failed`, `unsupported_construction`, `negated`, `prohibited`, `explain_only`, `hypothetical_only`, `uncertain_intent`, `scope_mismatch`, `rule_not_matched`, `contradicting_claims`, `unknown_schema_version`, `invalid_schema`, `invalid_lexicon`, `confirmation_invalid`, `needs_trusted_confirmation`, `no_applies_when` |
| `reasons` | every rejected claim with its `claim_reason` and stage, in claim order (`primary_reason` is the `claim_reason` of the claim chosen by the aggregation rule, not the first one listed) |
| `stage_reached` | 1-7 |
| `matched_rule` | index into `applies_when.any`, or `null` |
| `claim` | the claim that produced `verified`, or `null` |
| `task_sha256` | SHA-256 of the UTF-8 task text the witnesses were checked against |
| `confirmation` | `null`, or the validated host-authenticated confirmation (§2.4) that resolved a construction failure |

`no_applies_when` is the reason that accompanies `no_rule` (closes G5). `uncertain_polarity` is retired: a hinted or unclear polarity is handled by stage 4, and an unclear *intent* is `uncertain_intent`. `needs_trusted_confirmation` is returned when a claim is construction-failed, the host reports an authenticated confirmation channel, and no valid confirmation was supplied, so a caller can ask for one; otherwise the reason stays `binding_failed` or `unsupported_construction`. **The availability of a channel is an input from the host, never from the task, the claims or the classifier:** it reaches the verifier through the same host API that delivers confirmations (§2.4.1), and an LLM output, a CLI flag, a repository file or a JSON claim cannot declare a channel trusted. Absent that input the verifier assumes **no channel** and stays fail-closed. Availability of a channel confirms nothing by itself.

Mapping onto the v1 taxonomy:

| Applicability verdict | v1 `applicability_result` | Effect |
| --- | --- | --- |
| `verified` | `applicable_advice` (subject to §6) | continues to v1 eligibility |
| `unconfirmed` | `hypothesis_only` | `historical_only` / withheld, never `selected` |
| `excluded` | `trigger_absent` | withheld |
| `no_rule` | v1 behavior (§9) | unchanged |

Every verdict must be reproducible from `(record, task, claims, trusted confirmation, trusted host_context)`; the verifier is a pure function (any untrusted `host_context` not delivered through the host API is ignored as absent).

---

## 5. Invariants

| ID | Invariant | Requirement |
| --- | --- | --- |
| I-1 | Action–target binding | An action is matched only with the target it is bound to, in both the task and the rule. Alternatives are never mixed. |
| I-2 | Negation scope | A negated or prohibited action never confirms. Negation applies to the action it governs wherever it appears (before, after, or far from the verb); it does not cancel an unrelated affirmed action in the same task. |
| I-3 | Witness integrity | A witness binds to the unmodified task text by span and hash. A witness that is absent, altered, out of range or from a different task is `unconfirmed`. |
| I-4 | Evidence authority | A classifier's output is never evidence. Only the verifier (§2.3) or a host-authenticated confirmation (§2.4) can produce `verified`. |
| I-5 | No evidence | No claim, no witness, or an undecidable relation → abstain. |
| I-6 | Historical isolation | Historical applicability (`temporal_scope: historical`, `historical_inquiry`) never yields current evidence. Such tasks route to `historical_research`. |
| I-7 | Freshness independence | `verified` applicability does not waive v1 source hashes, versions, dependencies, conflicts or budget. |
| I-8 | Legacy compatibility | Episodes without a usable `applies_when` remain reachable in `historical_research` and are never promoted by v2. |
| I-9 | Store-wide governance | `conflict_key`, `cannot_link`, `must_link`, `depends_on` and `max_records` / `max_chars` behave exactly as in v1. |
| I-10 | Language independence | The same task meaning in English and Ukrainian yields the same verdict. **This is a target of the contract, not a property any implementation has yet been shown to have.** |
| I-11 | Symbols and paths | Paths and symbols may narrow candidates but are never evidence of intent (I-4 applies to them). |
| I-12 | Determinism | The verifier is a pure function of `(record, task, claims, trusted confirmation, trusted host_context)`. |
| I-13 | Independence from claim completeness | The verifier never confirms an action when the task text itself contains a deterministically detected negation or prohibition of the same `(action, target)`, even if the classifier submitted no claim for it. Whatever the verifier cannot classify is `unconfirmed`, never evidence that there is no contradiction. |

---

## 6. Interaction with v1

```
applicability (v2)  ──►  freshness / dependencies / compatibility (v1)  ──►  eligibility
```

- v2 answers *"does this lesson concern this task?"*. v1 answers *"is its evidence still valid in this checkout?"*. Neither implies the other (the existing permanent invariant: historical veracity and current applicability are independent).
- An episode with status `historical_observation` stays `historical_only` for current evidence even when applicability is `verified`; v2 never upgrades lifecycle status.
- `R-007`'s narrower, versioned scope (`trials/audit/r007_scope_amendment.json`) maps to an `applies_when` entry only after its source check is closed; until then it stays inactive.

---

## 7. Fixtures and acceptance criteria

Fixtures live in `evaluation/fixtures/applies_when/` (`records.jsonl`, `cases.jsonl`). Each case gives `{task, claims, record_id, expected_verdict, expected_reason, invariants}`. They are **data for any implementation**, so a local model, Claude, GPT, Aider or a rule-based verifier is judged by the same cases.

For the bounded initial verifier profile (`deterministic_v2`, §2.5), the 117 original development cases partition exhaustively and disjointly into:
- **`deterministic_v2` (107 original cases):** directly executable with unchanged full-protocol `(expected_verdict, expected_reason)`.
- **`deferred_host_confirmation` (10 original cases: `C-05`, `C-06`, `C-07`, `C-08`, `C-09`, `C-10`, `C-11`, `C-12`, `C-16`, `H-02`):** full-protocol expectations stay preserved intact in `cases.jsonl`; under `deterministic_v2` (host verification unavailable/deferred), Stage 6 is not run and each deterministically fails closed as `unconfirmed / binding_failed`.

New adversarial fixtures added in Round 4 adjudication (`adjudication_blind_round4.json`) extend this partition while preserving all 117 original cases.

A future implementation is accepted only if it:
1. Produces the expected `(applicability_verdict, primary_reason)` for **every** fixture in its active profile (`deterministic_v2` initially, plus fail-closed `unconfirmed / binding_failed` on all `deferred_host_confirmation` cases — the 10 original deferred cases plus any Round 4 deferred controls recorded in `acceptance_partition.json`), with **zero false confirmations** on negative and adversarial groups. A single false confirmation fails acceptance regardless of recall.
2. Treats `uncertain`/ambiguous groups as `unconfirmed`, ignoring any supplied `host_context` and `confirmation` fail-closed under `deterministic_v2` (and, under any future owner-approved full-protocol Stage 6 enablement, confirming only Stage 5a `binding_failed` claims with a valid host-authenticated confirmation, never Stage 5b `unsupported_construction`).
3. Is a pure function (same inputs, same verdict and trace).
4. Passes the v1 suites unchanged (§ v1 Frozen Verification Commands).
5. Is evaluated on a **holdout it has not seen**, opened once, with thresholds and labels unchanged afterwards. The existing holdout remains closed until a policy is recorded.

The fixture set is a **development set**. It was written by the contract author; owner-reported failures are tagged `origin: owner_review` and must never be removed.

---

## 8. Versioning and migration

Following the compatibility principle in PEP 387 (*Backwards Compatibility Policy*, Lines 95–147: behaviour must not change incompatibly between consecutive releases without a deprecation period; soft deprecation keeps an API documented and tested without scheduling removal):

- `applies_when.schema_version` is an integer. Within a major version, only additive, optional fields are allowed.
- A change that alters the verdict of an existing fixture is a **breaking change** and requires a new `schema_version`, a migration note, and keeping the old version's fixtures runnable.
- A verifier must **fail closed on an unknown version** (`unconfirmed/unknown_schema_version`); it must not treat the record as legacy and must not apply an older version's rules to it.
- The original `trigger`, observation and action text are immutable. Changing the *meaning* of an episode requires a superseding record, not an edit.
- Scope refinements such as the proposed `R-007` clause are new `applies_when` versions with a recorded reason, date and adjudication link.

---

## 9. Legacy records

- No `applies_when` → the record keeps today's v1 behavior: retrievable, never promoted to `applicable_advice` by v2, available in `historical_research`.
- v2 provides **no** automatic generation of rules from `trigger` prose; doing so would reintroduce the lexical guess. Rules are authored deliberately and reviewed like code.
- Migration is per record and optional. A store may mix legacy and structured records.

---

## 10. Single source of truth

`applies_when` lives inside the canonical record (`REASONING_BANK.yaml` or the canonical JSON store). No sidecar rules file, derived cache or classifier output is a second editable source. Cached verdicts, if any, are derived and must carry the task hash and record digest they were computed from.

---

## 11. Out of scope for this draft

Matcher or verifier implementation; any LLM prompt for Step A; CLI flags or SKILL.md changes; host adapter implementation and Stage 6 host-authenticated confirmation enablement (explicitly deferred beyond `deterministic_v2`, requiring a separate owner-approved contract, trust-boundary specification, and independent review); automatic rule authoring; `R-007` activation; changes to retrieval, freshness or historical mode; opening the holdout.
