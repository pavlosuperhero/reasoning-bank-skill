# Memory Core v2 — Structured Applicability Contract (`applies_when`)

**Status:** `DRAFT_V2` — specification, fixtures and invariants only. **Gap G1 (evidence that task words map to `action`/`target`) is addressed in §2.3–2.4 as a proposal pending review; G2–G10 are open (`evaluation/fixtures/applies_when/review_round1.json`).** **No matcher is implemented, nothing is wired into the CLI or runtime, and the holdout stays closed.** v1 (`CONTRACT_v1.md`) remains the frozen baseline; v2 only adds an optional record field and a verification procedure in front of the existing eligibility checks.

**Why this exists.** Lexical confirmation of an episode's `trigger` was tried and failed three independent ways under review: negation scope, action/object binding inside the task, and action/object binding inside the trigger itself (`trials/audit/review_negatives_a1*.jsonl`, `memory_core/test_confirmation_known_gaps.py`). High lexical overlap does not prove applicability. v2 replaces *guessing* applicability with a *declared, checkable* condition. Lexical retrieval stays what it is good at: finding candidates.

---

## 1. Guarantee Boundary

**v2 guarantees** that an episode carrying `applies_when` is reported `applicable_advice` only if a **verified applicability claim** exists: a proposed claim whose witness is bound to the unmodified task text and whose action, target, polarity and scope satisfy a declared rule and no declared exclusion.

**v2 explicitly does NOT guarantee:**
- That a classifier (LLM or otherwise) understood the task. A classifier output is an *untrusted proposal*, never evidence.
- That the episode's lesson is *true* or *fresh*. Applicability says "this lesson concerns this situation"; truth and freshness remain v1 checks (§6).
- Recall. Uncertainty resolves to abstention, so some applicable episodes will be withheld.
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

### 2.2 Step B — verification (deterministic)

A claim is **verified** only if *every* check passes; any failure or inability to decide yields `unconfirmed`:

1. **Witness integrity.** `task[start:end] == witness.text` exactly, compared on Unicode code points of the original task string; offsets in range; the task string hash recorded in the trace equals the hash of the task being answered.
2. **Binding.** `action` and `target` are bound to one construction by §2.3.2: the witness must contain a lexicon form of the claimed action and of the claimed target, in that order, with nothing else between them except allowed function words (alternatives must not be mixed; see I-1). A witness that omits either is `binding_failed`.
3. **Polarity.** The verifier-derived polarity (§2.3.2 rule 5) is `affirmed`; the classifier's field is ignored. `negated`, `prohibited` and `uncertain` never verify. Negation attaches to the action it governs, not to the whole task (I-2).
4. **Scope.** `intent` and `temporal_scope` are permitted by the rule (§3). `explain_only` and `hypothetical_only` never satisfy a `modify`/`perform` rule.
5. **Rule match.** Some `applies_when.any[i]` has `(action, target)` equal to the claim's pair, and no `excludes` entry matches.
6. **Consistency (runs over all submitted claims, not only verified ones).** If any two submitted claims have overlapping witnesses and the same `action`/`target` but a different derived or hinted `polarity`, the whole set is `unconfirmed` with reason `contradicting_claims`; no claim in the set verifies. (Closes G6: a negated claim never verifies on its own, so a check over verified claims alone would let the affirmed twin through; found by the G1 cross-check on fixture W-06.)

Where verification of a semantic relation cannot be made by a construction in §2.3.2, the result is `unconfirmed` with reason `unsupported_construction`, unless a **trusted confirmation** (§2.4, reserved) supplies it. A trusted source is a human, a host-authenticated channel, or an explicitly configured policy, never the proposing classifier.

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
| `deterministic_construction` | **Yes**, only for the constructions in §2.3.2. | Produced by the verifier itself from the witness text and the record's `lexicon`. |
| `trusted_confirmation` | **Yes**, within the confirmation's own bounds. | Defined in §2.4 (reserved; not available in v2.0 until G10 is decided). |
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
1. Forms are lowercase strings compared after Unicode NFC normalisation and case folding. No stemming, no fuzzy matching, no edit distance.
2. A form belongs to exactly one `action` or one `target` within a record; a duplicate form is a schema error and the record has no usable rule (`unknown_schema_version`-style fail closed, reason `invalid_lexicon`).
3. The lexicon is authored with the rule and reviewed like code. A classifier cannot add, remove or alter entries. Records without a `lexicon` have no supported construction, so only `trusted_confirmation` can verify them.
4. Negation forms are a fixed, versioned, **global** list in this contract (§2.3.3), not per record.
5. **Overlapping forms resolve leftmost-longest.** When several forms of the same action or target match inside a witness, the verifier takes the one that starts earliest and, among those, the longest. A form that is a substring of a longer form of another action or target in the same record is a schema error (`invalid_lexicon`), because the choice would be ambiguous. (Found by the G1 cross-check: `proposal scoring` is a suffix of `підрахунок proposal scoring`; without this rule the gap word `підрахунок` made a valid Ukrainian construction look unsupported.)

#### 2.3.2 Supported constructions (v2.0)

The verifier recognises exactly one construction. A claim is `deterministic_construction`-verified only if its witness matches all of:

```
witness  :=  [lead-in]  ACTION_FORM  [gap]  TARGET_FORM
gap      :=  zero to two tokens from the function-word list (articles and prepositions, §2.3.3)
lead-in  :=  optional; must contain no negation form (§2.3.3) and no second action or target form
```

and, in addition:
1. `ACTION_FORM` is a lexicon form of the claimed `action`; `TARGET_FORM` is a lexicon form of the claimed `target`; **both occur inside the witness**, action first.
2. The witness lies inside one clause: it contains no clause separator (`;` `.` `!` `?` or a contrast word from §2.3.3).
3. No negation form from §2.3.3 occurs **anywhere in the clause** that contains the witness, before or after the action, at any distance; a negation form in a different clause does not count (so `Do not change logging; change proposal scoring` is evaluated per clause).
4. No form of a *different* action or target of the same record occurs between `ACTION_FORM` and `TARGET_FORM`.
5. `polarity` is derived by the verifier (`affirmed` iff rules 2–3 hold, `negated` if a negation form is present in the clause). The classifier's `polarity` field is ignored for verification.

Anything else (passive voice, relative clauses, coordination or any other word between `ACTION_FORM` and `TARGET_FORM` that is not an allowed function word, pronoun targets, quoted text) is **not supported**. Text *after* `TARGET_FORM` is not part of the construction and is not examined, except for the clause-wide negation check of rule 3 and yields `unconfirmed` with reason `unsupported_construction`.

A clause that ends in `?`, or that begins with an interrogative or modal form (`should`, `could`, `would`, `can`, `may` and their UK counterparts) is a **question**: its `intent` is `unknown`.

`intent` and `temporal_scope` are likewise **derived**, not taken from the classifier: the verifier assigns `explain_only` when the clause or the task begins with an interrogative or an explain/describe form from the global list, `hypothetical_only` when a conditional form occurs, `historical_inquiry` when a historical form occurs, otherwise `change_request`. If it cannot assign one of these with certainty, `intent` is `unknown`, which never satisfies a rule that has `require` or `excludes` on `intent`.

#### 2.3.3 Global closed lists (versioned with the contract)

| List | EN | UK |
| --- | --- | --- |
| Negation | `not`, `don't`, `do not`, `never`, `no`, `without`, `avoid`, `refrain`, `prohibit`, `prohibited`, `forbid` | `не`, `без`, `ніколи`, `заборонено`, `уникай` |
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

### 2.4 Trusted confirmation (reserved)

`trusted_confirmation` is a defined slot, not an implemented mechanism. Who may confirm, how a confirmation is authenticated, where it is stored, and how it is invalidated (when the task text or the record digest changes) are decided in the G10 step. **Until then no case may rely on it**, and a verifier must treat any `trusted_source` as absent. A parameter supplied by the same process that proposed the claim (for example a CLI flag) is never a trusted confirmation.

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
- `schema_version` is mandatory when `applies_when` is present. Unknown versions are **not** best-effort parsed: the record is treated as having no usable `applies_when` and falls back to §9 legacy behavior.
- The original `trigger` text is preserved verbatim. `applies_when` is added beside it, never in place of it (§8).

---

## 4. Verdict and trace

Verification returns, per candidate episode:

| Field | Values |
| --- | --- |
| `applicability_verdict` | `verified`, `unconfirmed`, `no_rule` (legacy), `excluded` |
| `matched_rule` | index into `applies_when.any`, or `null` |
| `claim` | the verified claim, or `null` |
| `reason` | `ok`, `no_witness`, `witness_not_in_task`, `binding_failed`, `negated`, `prohibited`, `uncertain_polarity`, `explain_only`, `hypothetical_only`, `scope_mismatch`, `rule_not_matched`, `contradicting_claims`, `needs_trusted_confirmation`, `unknown_schema_version`, `unsupported_construction`, `invalid_lexicon` |
| `task_sha256` | hash of the task string the witness was checked against |
| `trusted_source` | `null`, or an identifier when a trusted source confirmed |

Mapping onto the v1 taxonomy:

| Applicability verdict | v1 `applicability_result` | Effect |
| --- | --- | --- |
| `verified` | `applicable_advice` (subject to §6) | continues to v1 eligibility |
| `unconfirmed` | `hypothesis_only` | `historical_only` / withheld, never `selected` |
| `excluded` | `trigger_absent` | withheld |
| `no_rule` | v1 behavior (§9) | unchanged |

Every verdict must be reproducible from `(record, task, claims)`; the verifier is a pure function.

---

## 5. Invariants

| ID | Invariant | Requirement |
| --- | --- | --- |
| I-1 | Action–target binding | An action is matched only with the target it is bound to, in both the task and the rule. Alternatives are never mixed. |
| I-2 | Negation scope | A negated or prohibited action never confirms. Negation applies to the action it governs wherever it appears (before, after, or far from the verb); it does not cancel an unrelated affirmed action in the same task. |
| I-3 | Witness integrity | A witness binds to the unmodified task text by span and hash. A witness that is absent, altered, out of range or from a different task is `unconfirmed`. |
| I-4 | Evidence authority | A classifier's output is never evidence. Only the verifier, or a trusted source outside the proposer, can produce `verified`. |
| I-5 | No evidence | No claim, no witness, or an undecidable relation → abstain. |
| I-6 | Historical isolation | Historical applicability (`temporal_scope: historical`, `historical_inquiry`) never yields current evidence. Such tasks route to `historical_research`. |
| I-7 | Freshness independence | `verified` applicability does not waive v1 source hashes, versions, dependencies, conflicts or budget. |
| I-8 | Legacy compatibility | Episodes without a usable `applies_when` remain reachable in `historical_research` and are never promoted by v2. |
| I-9 | Store-wide governance | `conflict_key`, `cannot_link`, `must_link`, `depends_on` and `max_records` / `max_chars` behave exactly as in v1. |
| I-10 | Language independence | The same task meaning in English and Ukrainian yields the same verdict. **This is a target of the contract, not a property any implementation has yet been shown to have.** |
| I-11 | Symbols and paths | Paths and symbols may narrow candidates but are never evidence of intent (I-4 applies to them). |
| I-12 | Determinism | The verifier is a pure function of `(record, task, claims, trusted confirmations)`. |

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

A future implementation is accepted only if it:
1. Produces the expected `applicability_verdict` for **every** fixture, with **zero false confirmations** on negative and adversarial groups. A single false confirmation fails acceptance regardless of recall.
2. Treats `uncertain`/ambiguous groups as `unconfirmed` unless a trusted source is supplied in the fixture.
3. Is a pure function (same inputs, same verdict and trace).
4. Passes the v1 suites unchanged (§ v1 Frozen Verification Commands).
5. Is evaluated on a **holdout it has not seen**, opened once, with thresholds and labels unchanged afterwards. The existing holdout remains closed until a policy is recorded.

The fixture set is a **development set**. It was written by the contract author; owner-reported failures are tagged `origin: owner_review` and must never be removed.

---

## 8. Versioning and migration

Following the compatibility principle in PEP 387 (*Backwards Compatibility Policy*, Lines 95–147: behaviour must not change incompatibly between consecutive releases without a deprecation period; soft deprecation keeps an API documented and tested without scheduling removal):

- `applies_when.schema_version` is an integer. Within a major version, only additive, optional fields are allowed.
- A change that alters the verdict of an existing fixture is a **breaking change** and requires a new `schema_version`, a migration note, and keeping the old version's fixtures runnable.
- A verifier must **fail closed on an unknown version** (`unknown_schema_version`, treated as no usable rule).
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

Matcher or verifier implementation; any LLM prompt for Step A; CLI flags or SKILL.md changes; automatic rule authoring; `R-007` activation; changes to retrieval, freshness or historical mode; opening the holdout.
