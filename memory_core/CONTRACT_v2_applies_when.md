# Memory Core v2 — Structured Applicability Contract (`applies_when`)

**Status:** `DRAFT_V2` — specification, fixtures and invariants only. **No matcher is implemented, nothing is wired into the CLI or runtime, and the holdout stays closed.** v1 (`CONTRACT_v1.md`) remains the frozen baseline; v2 only adds an optional record field and a verification procedure in front of the existing eligibility checks.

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

A classifier may return zero or more claims:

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
| `witness` | The text span that grounds the claim | `text` plus character offsets into the *original, unmodified* task string |

### 2.2 Step B — verification (deterministic)

A claim is **verified** only if *every* check passes; any failure or inability to decide yields `unconfirmed`:

1. **Witness integrity.** `task[start:end] == witness.text` byte-for-byte on the original task string; offsets in range; the task string hash recorded in the trace equals the hash of the task being answered.
2. **Binding.** `action` and `target` are bound to one construction: the witness must contain both, and no other claim's witness may overlap it with a different action or target (alternatives must not be mixed; see I-1).
3. **Polarity.** `polarity == affirmed`. `negated`, `prohibited` and `uncertain` never verify. Negation attaches to the action it governs, not to the whole task (I-2).
4. **Scope.** `intent` and `temporal_scope` are permitted by the rule (§3). `explain_only` and `hypothetical_only` never satisfy a `modify`/`perform` rule.
5. **Rule match.** Some `applies_when.any[i]` has `(action, target)` equal to the claim's pair, and no `excludes` entry matches.
6. **Consistency.** Two verified claims that contradict each other (same action/target, opposite polarity) cancel to `unconfirmed`.

Where verification of a semantic relation cannot be made deterministically (for example whether a witness phrase really governs the stated target), the result is `unconfirmed` unless a **trusted source** supplies confirmation. A trusted source is a human, a host-authenticated channel, or an explicitly configured policy, never the proposing classifier.

---

## 3. Record schema

`applies_when` is an **optional** field on episodes. Absent means "unstructured legacy record" (§9).

```yaml
id: R-002
trigger: >
  Changing proposal scoring, report denominators, or historical rescoring.
applies_when:
  schema_version: 1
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
| `reason` | `ok`, `no_witness`, `witness_not_in_task`, `binding_failed`, `negated`, `prohibited`, `uncertain_polarity`, `explain_only`, `hypothetical_only`, `scope_mismatch`, `rule_not_matched`, `contradicting_claims`, `needs_trusted_confirmation`, `unknown_schema_version` |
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
