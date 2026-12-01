# Memory Core CLI Response Contract v2 (`--response-schema 2`, `applicable_advice`)

**Status:** `DRAFT_SPEC` — specification, fixtures, and structural integrity tests only. **No CLI or runtime engine implementation is included in this draft.** `CONTRACT_v1.md` remains the frozen default (`--response-schema 1` / omitted flag). This contract is **independent of `applies_when` v2** (it works with v1's `--confirm-trigger` boundary today and aligns directly with `CONTRACT_v2_applies_when.md` §6 when v2 lands).

---

## 1. Problem Statement & Motivation

In CLI response schema v1, `memory_core.cli query` exposes only one active delivery bucket (`selected`) and projects every selected record into the same flat 5-key object (`id`, `type`, `status`, `scope`, `text`):

1. **Silent epistemic promotion:** When `--confirm-trigger <ID>` is passed for an episode with status `historical_observation`, `historical_failure`, or `historical_verified_repair`, v1 sets `eligibility_result = "current"` and places the episode into `selected` right beside verified `active` Facts (`memory_core/engine.py`). This directly conflicts with the skill's core promise (*relevance is not truth, and a historical lesson is not proof of current state*) and with `CONTRACT_v2_applies_when.md` §6.
2. **Flattened projection:** `MemoryIndex.project_record()` drops `eligibility_result` and `applicability_result` and concatenates `observation`, `action`, and `verification_and_limits` into one `text` field, preventing clients from structurally distinguishing past observations, actionable advice, open limits, and verified current facts.
3. **Split budget accounting:** In `historical_research` mode, v1 tracks `selected` and `historical` against separate `max_records` / `max_chars` counters, allowing combined injected context to exceed the configured ceiling.

Response schema v2 resolves all three issues behind an explicit, opt-in CLI flag (`--response-schema 2`) without altering v1 behavior.

---

## 2. Five Mandatory Invariants

| ID | Invariant | Normative Requirement |
| --- | --- | --- |
| **R-1** | **Fact-only `selected`** | `selected` contains **strictly verified current Facts** (`type == "fact"`, `lifecycle_status == "active"`, `eligibility_result == "current"`). No Episode — of any lifecycle status — ever enters `selected` under `--response-schema 2`. |
| **R-2** | **Separated `applicable_advice` with preserved historical provenance & explicit `confirmation_basis`** | `applicable_advice` contains **Episodes admitted under an explicitly declared `confirmation_basis`** (`applicability_result == "applicable_advice"`) that passed all store-wide governance checks. Admission to `applicable_advice` does **not** by itself imply semantic proof by an independent verifier. All three `historical_*` statuses (`historical_observation`, `historical_failure`, `historical_verified_repair`) **permanently preserve `eligibility_result == "historical_only"`** — a historical observation never becomes a current fact. |
| **R-3** | **Non-promoting `historical` access** | `historical` is always `[]` in `current_evidence` mode. In `historical_research` mode, `historical` surfaces unconfirmed (`hypothesis_only`), `trigger_absent`, `unresolved`, and `superseded` records with explicit verdicts without ever confirming applicability or promoting them to `applicable_advice` or `selected`. |
| **R-4** | **Single global context budget** | All injected categories together (`selected` + `applicable_advice` + `historical`) obey **one** shared hard budget: `len(selected) + len(applicable_advice) + len(historical) <= max_records` and `sum(projected_chars) <= max_chars`. |
| **R-5** | **Strict v1 backwards compatibility (PEP 387)** | Without `--response-schema 2` (omitted flag or `--response-schema 1`), CLI output, exit codes, and engine behavior remain **byte-for-byte identical to frozen v1**. Unknown `--response-schema` values fail closed with a non-zero exit code and never silently fall back to v1. |

---

## 3. CLI Interface & Versioning

### 3.1 Flag Contract (`query` subcommand)

```sh
python3 -m memory_core.cli query --store <path> --repo <root> --task "<task>" [--response-schema {1,2}] ...
```

| Flag Value | Behavior |
| --- | --- |
| omitted or `--response-schema 1` | Frozen v1 response shape (no `response_schema_version` key, no `applicable_advice` key, unchanged v1 `selected` and `project_record` behavior). |
| `--response-schema 2` | Emits the v2 JSON response defined in §4–§6, enforcing invariants `R-1`–`R-5`. |
| any other integer or string (e.g. `0`, `3`, `99`, `v2`) | **Fail closed** (argparse/CLI non-zero exit code; never best-effort parsed and never falls back to v1). |

### 3.2 Error Responses under `--response-schema 2`

Existing exit codes remain unchanged (`2` for `stale_derived_cache`, `4` for `corrupt_store`). When `--response-schema 2` is requested, error JSON payloads carry `"response_schema_version": 2`:

```json
{
  "status": "stale_derived_cache",
  "response_schema_version": 2,
  "error": "..."
}
```

---

## 4. Top-Level Response Schema (`response_schema_version: 2`)

```json
{
  "status": "ok",
  "response_schema_version": 2,
  "mode": "current_evidence",
  "budget": {
    "max_records": 3,
    "max_chars": 1800,
    "used_records": 2,
    "used_chars": 712
  },
  "selected": [],
  "applicable_advice": [],
  "historical": [],
  "withheld": [],
  "provenance_updates": {}
}
```

### 4.1 Bucket Item Projections

Every injected item uses a structured projection tailored to its record type so clients never parse concatenated prose to infer epistemic standing:

1. **Fact item in `selected`** (strictly verified current Facts):
   ```json
   {
     "id": "F-002",
     "type": "fact",
     "lifecycle_status": "active",
     "eligibility_result": "current",
     "scope": "Memory Core CLI propose: writer role",
     "claim": "The CLI reads the trusted writer role from MEMORY_CORE_TRUSTED_ROLE..."
   }
   ```
   - Never contains `applicability_result` or `epistemic_role`.
   - `eligibility_result` is always `"current"`.

2. **Episode item in `applicable_advice`** (strictly Episodes admitted under an explicit `confirmation_basis`):
   ```json
   {
     "id": "R-003",
     "type": "episode",
     "lifecycle_status": "historical_observation",
     "eligibility_result": "historical_only",
     "applicability_result": "applicable_advice",
     "confirmation_basis": "caller_asserted",
     "epistemic_role": "observation_advice",
     "scope": "Trust boundary for caller identity",
     "observation": "...",
     "action": "...",
     "verification_and_limits": "..."
   }
   ```
   - Separates three orthogonal properties:
     1. **What happened historically** (`lifecycle_status`, `eligibility_result`, `observation`, `verification_and_limits`).
     2. **Whether the lesson is actionable for the current task** (`applicability_result`, `epistemic_role`, `action`).
     3. **Who/what attested its applicability** (`confirmation_basis`).
   - `applicable_advice` means **advice admitted under the explicitly declared `confirmation_basis`**, NOT necessarily semantically proved by an independent verifier.
   - Closed `confirmation_basis` vocabulary:

     | `confirmation_basis` | Source / Authority | Trust Boundary |
     | --- | --- | --- |
     | `caller_asserted` | v1 CLI `--confirm-trigger <ID>` or caller-supplied `WorktreeState.confirmed_trigger_ids` | **Not independent proof of applicability.** Any calling agent/process can pass `--confirm-trigger`. Until the v2 verifier is implemented, `--confirm-trigger` may produce **only** `caller_asserted` and must never emit `deterministic_witness` or `host_attested`. |
     | `deterministic_witness` | Future `applies_when` v2 deterministic verifier (task-bound witness passing all v2 stages) | Verifier-produced only; cannot be self-asserted via CLI flags, environment variables, or model JSON. |
     | `host_attested` | Future authenticated host channel out of the model's control (`CONTRACT_v2_applies_when.md` §2.4) | Host-channel only; cannot be self-asserted via CLI flags, repo files, or model JSON. |

   - Closed `epistemic_role` mapping by `lifecycle_status`:

     | Episode `lifecycle_status` | `eligibility_result` | `epistemic_role` | Client Interpretation |
     | --- | --- | --- | --- |
     | `historical_observation` | `historical_only` | `observation_advice` | Past empirical lesson; unverified current state; read `verification_and_limits` first. |
     | `historical_failure` | `historical_only` | `failure_guardrail` | Recorded past failure/postmortem; preventive warning, not proof the bug still exists today. |
     | `historical_verified_repair` | `historical_only` | `verified_repair_pattern` | Past repair verified before/after at a historical revision; strongest reusable advice, still historically scoped. |
     | `verified_offline` | `current` | `verified_episode_advice` | Offline-verified reusable episode; actionable advice, still distinct from a repository Fact. |
     | `verified_on_fixtures` | `current` | `verified_episode_advice` | Verified on a fixture set only (not universal correctness of the recommendation); still distinct from a repository Fact. |

   - **Important distinction for `eligibility_result: "current"` on verified Episodes:** For `verified_offline` and `verified_on_fixtures` Episodes, `eligibility_result: "current"` denotes **admissibility of using the advice in the current task** (freshness and store-wide governance passed) — it is **never** proof that the episode's historical `observation` holds in the current checkout. Specifically, `verified_on_fixtures` means verification succeeded on a fixture suite, not general proof of the recommendation across arbitrary repositories. For `historical_observation`, `historical_failure`, and `historical_verified_repair`, `eligibility_result` remains `"historical_only"` permanently.

3. **Entry in `historical`** (`mode == "historical_research"` only):
   ```json
   {
     "record": { "...structured Fact or Episode projection..." },
     "verdict": { "...EligibilityVerdict..." }
   }
   ```
   - `record` uses the structured Fact projection (with `claim`) or structured Episode projection (with `observation`, `action`, `verification_and_limits`, omitting `epistemic_role` when not `applicable_advice`), never the v1 concatenated `text` field.
   - `verdict` is the full `EligibilityVerdict` object (`record_id`, `lifecycle_status`, `eligibility_result`, `applicability_result`, `reason`, `updated_paths`, `verification_status`).

4. **Entry in `withheld`**: unchanged `EligibilityVerdict` dict (consistent with v1).

---

## 5. Complete Routing Matrix (Lifecycle Status × Confirmation × Read Mode)

Governance checks (source SHA-256 freshness, missing sources, 3-tier renames, `required_versions`, `needs_verification_flag`, acyclic hard `depends_on`, store-wide `conflict_key`, `cannot_link`, and atomic `must_link`) run identically to v1 **before** bucketing. Any record failing freshness or conflict checks goes strictly to `withheld` in both modes.

| Record Type & `lifecycle_status` | Trigger / Freshness State | `eligibility_result` | `applicability_result` | `current_evidence` Bucket | `historical_research` Bucket |
| --- | --- | --- | --- | --- | --- |
| Fact `active` | Fresh & conflict-free | `current` | `null` | `selected` | `selected` |
| Fact `active` | Drifted / unchecked / missing / conflict | `needs_verification` / `blocked` | `null` | `withheld` | `withheld` |
| Fact `candidate` / unknown | Any | `unconfirmed` | `null` | `withheld` | `withheld` |
| Fact `superseded` | Successor exists | `blocked` | `null` | `withheld` (successor evaluated) | `historical` + `withheld` (and successor evaluated) |
| Fact `invalid` | Any | `blocked` | `null` | `withheld` | `withheld` |
| Episode `historical_observation` | Confirmed trigger & fresh evidence | **`historical_only`** | `applicable_advice` | `applicable_advice` | `applicable_advice` |
| Episode `historical_failure` | Confirmed trigger & fresh evidence | **`historical_only`** | `applicable_advice` | `applicable_advice` | `applicable_advice` |
| Episode `historical_verified_repair` | Confirmed trigger & fresh evidence | **`historical_only`** | `applicable_advice` | `applicable_advice` | `applicable_advice` |
| Episode `verified_offline` / `verified_on_fixtures` | Confirmed trigger & fresh evidence | `current` | `applicable_advice` | `applicable_advice` | `applicable_advice` |
| Episode `historical_*` / `verified_*` | Unconfirmed trigger | `historical_only` | `hypothesis_only` | `withheld` | `historical` + `withheld` |
| Episode `historical_*` / `verified_*` | `--trigger-absent` | `historical_only` | `trigger_absent` | `withheld` | `historical` + `withheld` |
| Episode `unresolved` | Confirmed or unconfirmed | `historical_only` | `hypothesis_only` | `withheld` | `historical` + `withheld` |
| Any Episode | Drifted / missing / unchecked evidence or conflict | `needs_verification` / `blocked` | `hypothesis_only` / `trigger_absent` / `null` | `withheld` | `withheld` |

### Governance Interactions
- **Hard `depends_on` from a Fact to a `historical_*` Episode:** Because `historical_*` Episodes retain `eligibility_result == "historical_only"` even when applicable, they **cannot** satisfy a Fact's hard `depends_on` prerequisite (which requires `eligibility_result == "current"`). The dependent Fact is withheld with `dependency_ungrounded:<episode_id>(historical_only)`. Navigation links should use `related_episodes`.
- **Mixed `must_link` group (e.g., Fact `F-1` ↔ Episode `R-1`):** A `must_link` group is admissible iff every member is admissible for its own active bucket (`current` for Facts; `applicable_advice` with passed governance for Episodes). Admission is atomic against the shared global budget: if the full group fits, Facts enter `selected` and Episodes enter `applicable_advice`; if any member is inadmissible or the combined cost exceeds the remaining global budget, **no** member is admitted and the group goes to `withheld`.
- **Store-wide `conflict_key` / `cannot_link`:** Active conflicts between admissible records block both sides identically to v1, regardless of whether they target `selected` or `applicable_advice`.

---

## 6. Global Context Budget Semantics (`R-4`)

Under `--response-schema 2`, `max_records` and `max_chars` bound the **combined** injected payload across all three delivery buckets:

```text
used_records = len(selected) + len(applicable_advice) + len(historical)  <=  max_records
used_chars   = chars(selected) + chars(applicable_advice) + chars(historical)  <=  max_chars
```

where `chars(bucket) = sum(len(json.dumps(item, ensure_ascii=False)) for item in bucket)` is measured on the **actual schema-v2 projected item** emitted into that bucket (for `historical`, the `{"record": ..., "verdict": ...}` entry).

### Deterministic Admission Order (Two-Pass Priority)
1. **Pass 1 — Actionable context (in shortlist rank order):** Evaluate admissible verified Facts (`selected`) and confirmed applicable Episodes (`applicable_advice`), admitting each record (or atomic `must_link` closure) if `used_records + group_size <= max_records` and `used_chars + group_chars <= max_chars`. Records that do not fit are emitted to `withheld` with `reason = "budget_exceeded:..."`.
2. **Pass 2 — Unconfirmed / superseded history (`historical_research` mode only, in shortlist rank order):** Admit eligible `historical` items strictly from the **remaining** budget (`max_records - used_records`, `max_chars - used_chars`). Actionable context from Pass 1 is never displaced by Pass 2. Over-budget historical items remain in `withheld`.

`budget.used_records` and `budget.used_chars` are reported in the JSON response so every client and test can verify compliance directly.

---

## 7. Client Migration & Backwards Compatibility (PEP 387)

Following PEP 387 (*Backwards Compatibility Policy*, Lines 95–147 — soft deprecation keeps the existing API documented and tested without breaking consecutive releases):

| Stage | Default Schema | Client Behavior | Compatibility |
| --- | --- | --- | --- |
| **Phase 1 (this PR)** | `1` (`DRAFT_SPEC` only) | Spec, fixtures, and structural tests frozen for review; runtime untouched. | 100% v1 unchanged. |
| **Phase 2 (implementation PR)** | `1` (opt-in `--response-schema 2`) | Existing v1 callers and `test_repo_memory.py` v1 tests continue unchanged; new/updated clients pass `--response-schema 2` and read `selected` (current Facts) + `applicable_advice` (confirmed Episodes) separately. | Zero breaking change; v1 soft-deprecated in docs once v2 is validated. |
| **Phase 3 (v2 release, after owner approval)** | `2` (explicit `--response-schema 1` legacy opt-in during transition) | `reasoning-bank/SKILL.md` and `AGENTS.md` switch to schema v2; `applies_when` v2 verifier plugs directly into `applicable_advice`. | Explicit major/contract version bump. |

### Client Consumption Checklist for `--response-schema 2`
1. Check `response["response_schema_version"] == 2`.
2. Treat `selected` as verified current repository claims (still inspect primary evidence before editing high-risk behavior).
3. Treat `applicable_advice` as **advice admitted under the declared `confirmation_basis`** — inspect `confirmation_basis`, `epistemic_role`, and `verification_and_limits` before acting, never treat `caller_asserted` as independent verification, and never cite `observation` as verified current code state.
4. Treat `historical` (`historical_research` mode) strictly as unconfirmed background/research context.
5. Respect `withheld` reasons (`needs_verification`, `blocked`, `trigger_not_confirmed`, `budget_exceeded`).

---

## 8. Fixtures & Phased Acceptance Criteria for Implementation

Fixtures live in `evaluation/fixtures/cli_response_v2/` (`records.jsonl`, `cases.jsonl`, `v1_baseline_golden.json`, `FROZEN_SHA256.json`). Acceptance is **explicitly phased** so the runtime schema v2 PR is neither forced to build an unplanned v2 verifier nor tempted to fake trusted confirmation:

| Phase | Fixture Scope | What Must Pass |
| --- | --- | --- |
| **Phase A — Runtime response schema v2 (now)** | **20 executable fixtures:** `CV2-01`–`CV2-19`, `CV2-22` | `caller_asserted` confirmation basis, Fact/Episode routing across all statuses and read modes, structured projections, store-wide governance (`depends_on`, `conflict_key`, `cannot_link`, atomic mixed `must_link`), single global budget, fail-closed unknown schema version, and byte-for-byte v1 compatibility (`v1_baseline_golden.json`). |
| **Phase B — Trusted applicability (deferred)** | **2 contract-only fixtures:** `CV2-20` (`deterministic_witness`), `CV2-21` (`host_attested`) | Deferred until the `applies_when` v2 deterministic verifier and authenticated host channel are implemented. Retained as frozen contract fixtures; **must NOT be deleted, faked, or reported as passed runtime tests** in Phase A. |

A **Phase A** runtime CLI/engine implementation PR is accepted only if it:

1. Dynamically executes and satisfies **all 20 Phase A executable fixtures** (`CV2-01`–`CV2-19`, `CV2-22`), while explicitly reporting `CV2-20` and `CV2-21` as Phase B deferred (never simulating `deterministic_witness` or `host_attested` via CLI flags).
2. Passes **byte-for-byte v1 compatibility** against the pre-change golden snapshot (`v1_baseline_golden.json`): identical full `stdout` (record order, JSON formatting, keys) and `exit_code` for both omitted `--response-schema` and explicit `--response-schema 1`, plus 100% of existing v1 tests unchanged.
3. Never places any Episode into `selected` under `--response-schema 2` (`R-1`).
4. Never reports `eligibility_result == "current"` for `historical_observation`, `historical_failure`, or `historical_verified_repair` under `--response-schema 2`, and always emits `confirmation_basis: "caller_asserted"` (never `deterministic_witness` or `host_attested`) for `--confirm-trigger` (`R-2`).
5. Enforces `used_records <= max_records` and `used_chars <= max_chars` across `selected + applicable_advice + historical` via joint Fact+Episode governance and atomic `must_link` reservation (`R-4`).
6. Fails closed on unknown `--response-schema` values (`R-5`).
7. Preserves Python stdlib-only runtime.

---

## 9. Out of Scope for This Draft

Runtime changes to `memory_core/cli.py`, `memory_core/engine.py`, `reasoning-bank/SKILL.md`, or `AGENTS.md`; `applies_when` v2 matcher/verifier implementation; changes to retrieval ranking thresholds; P2 storage/benchmark backlog items.
