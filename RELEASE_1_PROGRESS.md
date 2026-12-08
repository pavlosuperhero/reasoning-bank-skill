# Release 1 Stabilization Progress Tracker

**Next concrete action:** Author and freeze the WP7 fresh independent calibration partition (`evaluation/release_1_calibration/`), run independent pre-evaluation review of ground truth, metric definitions, and release gates via read-only reviewer subagent, then execute frozen WP8 acceptance once on the pinned candidate revision.

## Run Metadata

- **Repository:** `/Users/Pavlo_Fabuliak/Documents/Personal/reasoning-bank-skill`
- **Resolved `main` / Implementation base:** `c7140a2580c5c3422b73681f4479e76ef583ac4d`
- **Branch:** `release/1-stabilization`
- **Python runtime:** `Python 3.14.5` (stdlib-only)
- **Orchestrator:** Gemini 4 Neon (Medium)
- **Subagent model note:** `invoke_subagent` exposes `inherit` / `flash_lite` / `flash` / `pro` (not explicit Hydrogen/Carbon identifiers); independent review uses read-only `research` subagent with model transparency recorded.
- **Unrelated local worktree state preserved untouched:** `M .gitignore` (unstaged), `?? trials/ein_grace_01/` (untracked).

## Active Workers / Evaluations

None currently running (about to author WP7 partition and dispatch independent pre-eval review).

## WP0–WP8 Deliverable Status

| WP | Deliverable | Status | Owner | Commit / Worktree & Files | Evidence / Still Needs Checking |
|---|---|---|---|---|---|
| WP0 | Baseline & regression inventory | DONE | Neon | `c7140a25` | `validate_skill.py` PASS; `memory_core` 130 OK (1 skip); `evaluation` 88 OK; `trials` 18 OK; `examples/capture` 2 OK; `compare_workflows` baseline recorded. |
| WP1 | Retrieval reliability | DONE | Neon | `a0ab2f5` (`engine.py`, `cli.py`, `test_retrieval_reliability.py`) | Red-green reproduced and fixed WP1-A (relative cutoff), WP1-B (per-kind candidate cap + superseded-chain dedup), WP1-C (`retrieval_exclusions` + `--include-retrieval-diagnostics`). 55/55 core + 88/88 evaluation tests PASS. |
| WP2 | Applicability & harm prevention | DONE | Neon | `116bcd3` (`test_wp2_applicability_harm_prevention.py`) | 12/12 end-to-end harm-prevention tests covering all 11 WP2 categories PASS; frozen `applies_when.py` and 142 dev fixtures + Stage 6 deferral untouched. |
| WP3 | Low-overhead operational workflow | DONE | Neon | `a127ff9` (`cli.py`, `SKILL.md`, `test_wp3_workflow_overhead.py`) | Added backward-compatible batch `get --id ...` (cuts multi-candidate inspection from 2 CLI calls/store reads to 1), updated `SKILL.md` (`validate_skill.py` PASS), verified isolated clean install (`python3 -I -B`). |
| WP4 | Experience quality & evidence preservation | DONE | Neon | `da448d5` (`writer.py`, `engine.py`, `cli.py`, `test_wp4_evidence_preservation.py`) | Added compact `counterexamples` / `failed_alternatives` schema-2/3 projection (opt-in by record presence), `audit_episode_evidence_preservation()`, reconciliation audit warnings, and CLI `audit` subcommand. 24/24 tests PASS. |
| WP5 | Complete Release 1 Bootstrap (#14) | DONE | Neon | `5dc9e26` (`bootstrap.py`, `cli.py`, `install.py`, `test_wp5_bootstrap.py`) | Implemented stdlib resumable `bootstrap` (`init`, `plan`, `record-slice`, `reconcile`, `status`) with pinned Git identity, bounded slices, append-only journal, live SHA-256 verification, idempotent reconciliation, and clean-install bundling. 10/10 tests PASS. |
| WP6 | Compatibility, portability & release boundaries | DONE | Neon | Committed (`docs/release_1/COMPATIBILITY_AND_BOOTSTRAP.md`) | Verified 10/10 runtime modules stdlib-only (`STDLIB_ONLY_OK`); 108/108 persistence, JSONL store, v1 golden parity, applies_when fixture, and invariant tests PASS. Release 1 vs Release 2 boundaries documented. |
| WP7 | Independent calibration | ACTIVE | Neon + Independent Reviewer | `evaluation/release_1_calibration/` (authoring) | Needs fresh blinded acceptance cases, frozen manifest + SHA-256 digests, and independent pre-evaluation review before WP8 execution. |
| WP8 | Release engineering & PR | TODO | Neon + Independent Reviewer | — | Needs full regression suite, one-shot frozen WP7 run on pinned SHA, canonical memory reconciliation, final independent review, deliverables report, and PR creation. |
