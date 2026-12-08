# Release 1 Stabilization Progress Tracker

**Next concrete action:** Fix WP1 retrieval reliability defects in `memory_core/engine.py` and `memory_core/cli.py` (per-kind relative cutoff / exact-anchor preservation, per-kind candidate shortlist ceiling with superseded-chain deduplication, and opt-in `retrieval_exclusions` diagnostics), then verify `memory_core/test_retrieval_reliability.py` turns GREEN with zero regressions across all existing suites.

## Run Metadata

- **Repository:** `/Users/Pavlo_Fabuliak/Documents/Personal/reasoning-bank-skill`
- **Resolved `main` / Implementation base:** `c7140a2580c5c3422b73681f4479e76ef583ac4d`
- **Branch:** `release/1-stabilization` (created from `c7140a2580c5c3422b73681f4479e76ef583ac4d`)
- **Python runtime:** `Python 3.14.5` (stdlib-only)
- **Orchestrator:** Gemini 4 Neon (Medium)
- **Subagent model note:** `invoke_subagent` exposes `inherit` / `flash_lite` / `flash` / `pro` (not explicit Hydrogen/Carbon identifiers); independent review will use read-only `research` subagent with model transparency recorded.
- **Unrelated local worktree state preserved untouched:** `M .gitignore` (unstaged), `?? trials/ein_grace_01/` (untracked).

## Active Workers / Evaluations

None currently running.

## WP0–WP8 Deliverable Status

| WP | Deliverable | Status | Owner | Commit / Worktree & Files | Evidence / Still Needs Checking |
|---|---|---|---|---|---|
| WP0 | Baseline & regression inventory | DONE | Neon | Base `c7140a25` (`release/1-stabilization`) | Verified: `evaluation/validate_skill.py` PASS (`body_lines=47`); `memory_core` 130 tests OK (1 skipped: CV2-21); `evaluation` 88 tests OK; `trials` 18 tests OK; `examples/capture` 2 tests OK; `memory/load_store.py`, `verify-cache`, `make_evidence.py --check` OK; `compare_workflows` baseline recorded (schema 2: 11 calls / 9,032 B; schema 3: 8 calls / 9,884 B). |
| WP1 | Retrieval reliability | ACTIVE | Neon | Worktree: `memory_core/test_retrieval_reliability.py` (RED tests authored) | Red-green reproduction tests written for WP1-A (relative cutoff), WP1-B (candidate cap + superseded-chain starvation), WP1-C (actionable exclusion reasons), and homonym/unrelated controls. Needs engine/CLI fix and full regression check. |
| WP2 | Applicability & harm prevention | TODO | Neon | — | Needs edge-case audit of `memory_core/applies_when.py` + `engine.py` integration tests (negation, quotes, historical vs current, homonyms, ambiguous target, missing evidence, changed API versions, stale bindings, conflicts, unsupported constructions). |
| WP3 | Low-overhead operational workflow | TODO | Neon | — | Needs baseline vs candidate CLI call/byte measurement, minimal workflow refinement (e.g., batch `get` / snapshot reuse / concise `SKILL.md` + `adoption/AGENTS.md`), and isolated installed-bundle verification. |
| WP4 | Experience quality & evidence preservation | TODO | Neon | — | Needs minimal backward-compatible Episode negative-experience fields (`failed_alternatives`, `counterexamples`, `tradeoffs` or compatible structure) + evidence-preservation audit in capture/reconciliation + unknown-field preservation tests. |
| WP5 | Complete Release 1 Bootstrap (#14) | TODO | Neon | — | Needs stdlib resumable bootstrap module (`memory_core/bootstrap.py` + CLI/installer wiring) covering opt-in, storage selection, pinned repo/worktree identity, deterministic inventory, bounded slices, append-only journal, idempotent proposals, reconciliation, resume after interruption, and coverage/unresolved reporting. |
| WP6 | Compatibility, portability & release boundaries | TODO | Neon | — | Needs full compatibility matrix check across YAML/JSONL, CLI schemas 1/2/3, golden parity, fail-closed checks, and Release 1 vs Release 2 boundary documentation. |
| WP7 | Independent calibration | TODO | Neon + Independent Reviewer | — | Needs fresh blinded acceptance partition (separate from spent holdouts), frozen manifest + SHA-256 digests + metric definitions + independent review before WP8 execution. Keep fresh case inputs/labels private from implementation work. |
| WP8 | Release engineering & PR | TODO | Neon + Independent Reviewer | — | Needs full regression suite, frozen WP7 execution (once on pinned revision), clean install/upgrade verification, YAML & JSONL workflow checks, canonical memory reconciliation, final independent review, deliverables report, and PR creation (no auto-merge). |
