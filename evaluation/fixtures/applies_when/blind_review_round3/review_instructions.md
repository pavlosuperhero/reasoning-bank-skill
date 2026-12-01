# Independent Blind Review — Round 3 Instructions (`applies_when` v2 Contract)

## 1. Scope & Strict Isolation Boundary

You are performing an **independent blind review** of the frozen `DRAFT_V2` applicability contract over 115 anonymized cases.

### Allowed Inputs (ONLY these two files)
1. `memory_core/CONTRACT_v2_applies_when.md` (the normative specification)
2. `evaluation/fixtures/applies_when/blind_review_round3/review_packet.jsonl` (115 anonymized cases)

### Strictly Forbidden Inputs (DO NOT read, search, or infer from)
- `evaluation/fixtures/applies_when/blind_review_round3/mapping_key.json`
- `evaluation/fixtures/applies_when/cases.jsonl`
- `evaluation/fixtures/applies_when/adjudication_*.json`
- `evaluation/fixtures/applies_when/review_round1.json`
- `evaluation/fixtures/applies_when/blind_review_round2/`
- `evaluation/test_applies_when_fixtures.py`
- Git history / commit messages on `applies-when-contract`

Do not attempt to de-anonymize `blind_id` values or guess original fixture groups. Evaluate every case strictly by executing the deterministic pipeline in `memory_core/CONTRACT_v2_applies_when.md` (§2–§5) against the fields provided in `review_packet.jsonl`.

---

## 2. How to Evaluate Each Case

Each line of `review_packet.jsonl` is one independent JSON object:
- `blind_id`: opaque case identifier (`R3-001`..`R3-115`)
- `record`: exact episode record (including optional `applies_when` schema and lexicon)
- `task`: exact, unmodified task string
- `task_sha256`: trace task digest supplied with the claim set (verify against `SHA-256(task.encode("utf-8"))` at stage 2)
- `claims`: classifier-proposed claims with Unicode code-point witness spans (`start` inclusive, `end` exclusive into unmodified `task`)
- `confirmation`: optional confirmation payload (`null` if absent; inspect `delivered_via`, `source_type`, `scope`, digests, `rule_id`, and `evidence` per §2.4)
- `host_context`: optional host capability context (`null` if absent; only `source == "host_api"` is trusted per §4 & I-12)
- `paths`, `symbols`: retrieval anchors if present (never evidence of intent per I-11)

Follow the mandatory pipeline order in §2.2 strictly (stages 1 → 2 → 3 → 4 → 4b → 5 → 6 → 7). Do not evaluate stage 8 (v1 freshness/conflicts/budget); report only the v2 applicability verdict and `primary_reason`.

---

## 3. Required Output Format

Return **one raw JSON document** (to be saved verbatim as `reviewer_raw.json` **before** any decryption with `mapping_key.json` or comparison against `cases.jsonl`):

```json
{
  "round": 3,
  "reviewer_model": "<exact model name>",
  "reviewer_model_family": "<model family, e.g., openai / anthropic / google / qwen>",
  "differs_from_author_family": true,
  "contract_sha256": "<sha256 of memory_core/CONTRACT_v2_applies_when.md read>",
  "packet_sha256": "<sha256 of review_packet.jsonl read>",
  "results": [
    {
      "blind_id": "R3-001",
      "verdict": "verified | excluded | unconfirmed | no_rule",
      "primary_reason": "<closed reason from CONTRACT_v2_applies_when.md §4>",
      "rule_refs": ["§2.2 stage 3", "§2.3.3 Negation"],
      "evidence_rationale": "<concise proof grounded in task text, witness span, record lexicon, and contract rules>",
      "ambiguity": "none | low | medium | high",
      "ambiguity_note": "<empty string if none; otherwise exact contract gap or ambiguity observed>",
      "confidence": "high | medium | low"
    }
  ]
}
```

### Mandatory Output Rules
1. Include **all 115 cases** (`R3-001`..`R3-115`), each exactly once.
2. `verdict` must be one of: `verified`, `excluded`, `unconfirmed`, `no_rule`.
3. `primary_reason` must come strictly from the closed §4 enumeration:
   `ok`, `no_witness`, `witness_not_in_task`, `binding_failed`, `unsupported_construction`, `negated`, `prohibited`, `explain_only`, `hypothetical_only`, `uncertain_intent`, `scope_mismatch`, `rule_not_matched`, `contradicting_claims`, `unknown_schema_version`, `invalid_schema`, `invalid_lexicon`, `confirmation_invalid`, `needs_trusted_confirmation`, `no_applies_when`.
4. When a case is ambiguous under the literal wording of the contract, **do not silently patch the spec** — report `ambiguity` (`medium`/`high`) and quote the exact ambiguity in `ambiguity_note`.

---

## 4. Post-Review Evaluation Protocol (Owner Only — After Raw Output Is Archived)

Only **after** `reviewer_raw.json` is committed untouched:
1. Decrypt `blind_id` → original `case_id` via `mapping_key.json`.
2. Classify discrepancies into four separate buckets (agreement alone is not treated as proof of correctness):
   - **False `verified` (P0):** blocks contract approval.
   - **Missed `verified`:** evaluate recall cost vs safety invariant.
   - **`primary_reason` mismatches:** diagnose contract wording ambiguity.
   - **Trust-boundary findings:** inspect `host_context`, negation/cancellation scope, and multi-claim contradictions.
