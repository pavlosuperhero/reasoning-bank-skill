# Memory Core v1 Contract (Frozen Baseline)

**Status:** `FROZEN_V1` — Stable experimental contract for portable, LLM-independent, deterministic repository memory. Subsequent changes to ranking, aliases, morphology, or storage adapters must be regression-tested against this frozen contract.

---

## 1. Guarantee Boundary

**Memory Core v1 guarantees** the deterministic enforcement of explicitly declared **lifecycle**, **provenance**, **dependency**, and **compatibility** rules over the available store and current verification context.

**Memory Core v1 explicitly does NOT guarantee:**
- Semantic truth of any stored claim.
- Automatic discovery of undeclared dependencies from prose.
- Automatic comprehension of arbitrary cross-language paraphrases or morphological inflections.
- Complete retrieval recall for arbitrary queries.

---

## 2. Architecture & Component Ownership

| Component | Module | Responsibility |
| --- | --- | --- |
| Retrieval & Governance Engine | `memory_core/engine.py` | Inverted-indexed structural retrieval (`by_path`, `by_symbol`, `by_token`), anchor dominance + relative cutoff (top-3 as ceiling, never a quota), fail-closed verification (`verified` / `mismatch` / `not_checked` for missing hashes, versions, and trigger evidence), dual read modes (`current_evidence` / `historical_research`), acyclic hard `depends_on` closure, O(1) store-wide compatibility (`conflict_key`, `cannot_link`), atomic symmetric transitive `must_link` group inclusion, and hard `max_records` / `max_chars` budget enforcement |
| Logical Reconciler | `memory_core/writer.py` | Deterministic `reconcile_proposals()`: strict `VALID_ROLES` validation (unknown roles rejected fail-closed), host-authenticated `trusted_role` boundary (prevents role spoofing/escalation), blocks silent overwrites, downgrades unprivileged active Facts to `candidate` and unprivileged verified Episodes to `unresolved`, requires `owner`/`coordinator` for supersession while preserving unknown fields verbatim, retains competing active `conflict_key` proposals, and deduplicates replays by `proposal_id` |
| Transactional Persistence | `memory_core/store.py` | `TransactionalMemoryStore`: single-transaction atomic commits of `records` + `applied_proposal_ids` via temp file + `flush()` + `os.fsync(tmp)` + `os.replace()` + `os.fsync(parent_dir)`, serialized across OS processes with `fcntl.flock` for both writes AND `recover_orphan_temps()`, plus mandatory derived-cache freshness verification (`StaleDerivedCacheError`) on `load()` and `build_index()` |
| Skill → Core CLI Bridge | `memory_core/cli.py` | Zero-dependency JSON CLI (`query`, `propose`, `verify-cache`, `recover`) bundled by `install.py` into `<skill-dir>/scripts/memory_core_cli.py` so installed skills execute Memory Core v1 deterministically with live worktree hashing |
| Agent Interaction Contract | `reasoning-bank/SKILL.md` | Portable Agent Skills specification invoking bundled `scripts/memory_core_cli.py` when a store exists and enforcing identical fail-closed rules on YAML-only repositories |

---

## 3. Canonical Storage Contract (Single Source of Truth)

A repository **must never maintain two editable sources of truth**. Exactly one of two storage modes applies:

1. **Mode 1 — YAML-Canonical (default for Git-tracked human-reviewable repos & portable skill)**:
   - Root `FACTS.yaml` and `REASONING_BANK.yaml` are the sole canonical source of truth.
   - Any JSON index/snapshot built for `MemoryIndex` is a **read-only derived cache** written via `TransactionalMemoryStore.write_derived_cache(records, source_digests, source_root=...)` with `"derived_from": {...}` hashes. Direct `apply_proposals()` mutations against a `derived_from` cache raise `PermissionError`, and `load()` / `build_index()` verify canonical source digests before returning data, failing closed with `StaleDerivedCacheError` if any source file is missing or modified.
2. **Mode 2 — JSON-Canonical (standalone zero-dependency `memory_core` runtime)**:
   - One canonical JSON store file managed exclusively by `TransactionalMemoryStore`, committing `records` and `applied_proposal_ids` together in a single atomic transaction with zero third-party dependencies.

### Optional record field: `retrieval_paths`

A Fact or Episode may carry `retrieval_paths`: a list of exact repository-relative POSIX paths that declare the scope the record applies to when that scope is not (or not only) cited evidence. Example: `"retrieval_paths": ["aider/coders/editblock_coder.py"]`.

- Structural retrieval (`paths_by_id`, `by_path`, path-anchor hits and anchor dominance) uses the deduplicated union of `sources[].path` and valid `retrieval_paths`.
- It is a retrieval anchor only, never evidence. Retrieval-only paths never enter `by_source_path`, source hashing, freshness, dependency invalidation or provenance checks. Cite evidence in `sources`.
- Matching is exact. No prefix, directory or glob expansion.
- Ignored silently: a non-list container, non-string or empty entries, absolute paths, `..`/`.`/empty segments, NUL characters, backslashes and Windows-drive paths.
- The field is reviewed authoring input. It is never extracted automatically from natural-language scope. Records without it behave exactly as before.

### Platform Scope (POSIX)
`TransactionalMemoryStore` targets **POSIX filesystems (macOS / Linux)**: cross-process serialization relies on `fcntl.flock` and crash durability relies on `os.fsync` of both the temp file and parent directory after `os.replace`. Windows or network filesystems without POSIX `flock`/`fsync` semantics require a dedicated storage adapter.

---

## 4. Separated Status Taxonomy & Dual Read Modes

- **Stored lifecycle status (`lifecycle_status` / `status`)**:
  - Facts: `active`, `candidate`, `superseded`, `invalid`.
  - Episodes: `unresolved`, `verified_offline`, `verified_on_fixtures`, `historical_observation`, `historical_failure`, `historical_verified_repair`.
- **Per-checkout eligibility verdict (`eligibility_result`, computed at read time)**:
  - `current`, `needs_verification`, `historical_only`, `blocked`, `unconfirmed`.
- **Episode task applicability (`applicability_result`)**:
  - `applicable_advice`, `hypothesis_only`, `trigger_absent`.
- **Permanent Reasoning Bank invariant**: *Historical veracity and current applicability are independent properties.* A `before_*_sha256` provenance digest records historical pre-repair state (`historical_only`) and never marks an episode `invalid`.
- **Dual read modes**:
  - `mode="current_evidence"` (default): `selected` contains strictly `current` records; all historical/hypothesis/superseded/stale/conflicting items go to `withheld`.
  - `mode="historical_research"`: keeps `selected` strictly for `current` records while surfacing `historical_only` / `hypothesis_only` / `superseded` records in `historical` with explicit verdicts.
- **3-tier rename policy**:
  1. Confirmed unambiguous rename + identical content hash + unchanged semantic scope → update provenance path with zero downstream invalidation.
  2. Ambiguous rename, changed bytes, or changed scope → `needs_verification` + cascade across hard `depends_on` (never `related_episodes`).
  3. Deleted source with no confirmed successor → `blocked` + cascade `needs_verification`.

---

## 5. Frozen Verification Commands

```sh
python3 -B evaluation/validate_skill.py
python3 -B -m unittest discover -s memory_core -v
python3 -B -m unittest discover -s evaluation -v
python3 -B -m unittest discover -s examples/capture -v
python3 -B -m unittest discover -s trials -v
```
