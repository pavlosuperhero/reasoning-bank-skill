# Release 1 Compatibility, Migration, Bootstrap, and Boundaries

## 1. Compatibility & Migration Notes (WP6)

Release 1 stabilization is strictly backward-compatible with frozen v1, schema v2, schema v3, and `deterministic_v2` contracts:

- **Standard-library-only runtime:** All runtime modules in `memory_core/` (`__init__.py`, `engine.py`, `applies_when.py`, `writer.py`, `store.py`, `cli.py`, `candidate_previews.py`, `bootstrap.py`), `memory/load_store.py`, and `install.py` use only the Python 3 standard library.
- **CLI response schemas 1, 2, and 3:**
  - `--response-schema 1` (default) remains byte-for-byte identical to `evaluation/fixtures/cli_response_v2/v1_baseline_golden.json`.
  - `--response-schema 2` and `--response-schema 3` remain unchanged for existing records.
  - Opt-in `--include-retrieval-diagnostics` adds `retrieval_exclusions` without altering default outputs.
  - Optional Episode negative-experience fields (`counterexamples`, `failed_alternatives`) are projected in schema 2/3 only when present on the record; legacy records without them emit identical JSON and `used_chars`.
- **Batch `get` compatibility:** Single `get --id <ID>` returns `{"status": "ok", "record": ...}` (or exit 5 `not_found`) unchanged. Passing multiple `--id` flags loads and verifies the store once and returns `{"status": "ok", "records": [...], "not_found": [...]}`.
- **Canonical storage & unknown fields:** Both YAML-canonical (`FACTS.yaml` / `REASONING_BANK.yaml`) and JSONL-canonical (`memory/facts.jsonl` / `memory/episodes.jsonl` + read-only derived `memory/store.jsonl`) remain supported. Unknown record fields, stable IDs, and supersession history are preserved verbatim.
- **Fail-closed guarantees:** Stale derived caches (`exit 2`), corrupt stores/journals (`exit 4`), unauthorized derived writes (`exit 3`), and unverified `applies_when` claims (`Stage 6` deferred) remain strictly fail-closed.

## 2. Resumable Release 1 Bootstrap (#14, WP5)

Single-agent operation is the default; parallel slice discovery is optional.

1. **Initialize opt-in storage and pinned repo identity:**
   ```sh
   python3 <skill-dir>/scripts/memory_core_cli.py bootstrap init \
     --repo <git-root> --storage <jsonl|yaml> --tracking <tracked|local>
   ```
   Preserves any existing populated canonical files; warns if `--tracking local` targets files already tracked in Git.
2. **Plan deterministic bounded discovery slices:**
   ```sh
   python3 <skill-dir>/scripts/memory_core_cli.py bootstrap plan \
     --repo <git-root> --slice-size 20 --max-slices 50
   ```
3. **Record structured findings per slice (append-only journal):**
   ```sh
   python3 <skill-dir>/scripts/memory_core_cli.py bootstrap record-slice \
     --journal <git-root>/.grace_bootstrap_journal.jsonl \
     --slice-id S-001 --findings-json @slice_findings.json
   ```
   Journal entries are proposals/operational evidence, never automatically verified knowledge.
4. **Verify live evidence and reconcile idempotently:**
   ```sh
   python3 <skill-dir>/scripts/memory_core_cli.py bootstrap reconcile --repo <git-root>
   ```
   Verifies every cited `sources[].path` and `sha256` against current worktree bytes before applying proposals through `reconcile_proposals()` under `MEMORY_CORE_TRUSTED_ROLE`. Changed or missing evidence is recorded under `unresolved_evidence` and never promoted.
5. **Check progress and resume after interruption:**
   ```sh
   python3 <skill-dir>/scripts/memory_core_cli.py bootstrap status \
     --journal <git-root>/.grace_bootstrap_journal.jsonl
   ```
   Lists `completed_slices`, `pending_slices`, `applied_proposal_ids`, and `unresolved_count`.

## 3. Release 1 vs Release 2 Boundaries

- **Supported in Release 1:** Same-repository source freshness, exact `retrieval_paths` separation from `sources` provenance, `deterministic_v2` whole-clause applicability verification, bounded schema-3 candidate previews, batch `get`, negative-experience preservation and `audit`, and single-repo resumable bootstrap.
- **Explicitly unsupported in Release 1 (deferred to Release 2 / #13 & #15):**
  - **Cross-repository transfer & external evidence roots:** Source paths are strictly resolved relative to the target repository root; paths escaping the repo root fail closed (`missing_source` / `source_escapes_repo`). Porting lessons to another repository must start with the target repository's own evidence.
  - **Stage 6 host-authenticated confirmation:** Remains deferred fail-closed (`CV2-21` skipped).
  - **External principles/research routing (#15) and semantic/embedding retrieval (#17):** Out of scope for Release 1.
