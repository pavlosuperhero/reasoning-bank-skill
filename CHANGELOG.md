# EIN-GRACE v0.2.0 — Release 1 stabilization

Prepared 2026-12-08. Release 1 is a product milestone, not a SemVer major version. This maintenance release follows v0.1.0; publication requires a Git tag and GitHub Release. The notes alone do not establish publication.

## What's new

- Schema 3 bounded candidate previews and reviewed retrieval paths (PRs #18/#19).
- Retrieval reliability: up to six shortlisted candidates per record kind; resolved-successor deduplication and opt-in exclusion diagnostics (`--include-retrieval-diagnostics`). Shared admission budget remains three records and 1,800 characters.
- Batch inspection using repeatable `get --id`; inspect two candidates with one store load.
- Optional negative-experience fields and `audit` command for evidence-preservation findings.
- Experimental resumable bootstrap (`bootstrap init|plan|record-slice|reconcile|status`), with pinned repository identity, evidence digests, journal, locking and transaction recovery.
- No required third-party Python dependencies, embeddings, model judge or background service.

## Verification

Implementation: [PR #21](https://github.com/pavlosuperhero/reasoning-bank-skill/pull/21), final head [9b2f4d2](https://github.com/pavlosuperhero/reasoning-bank-skill/commit/9b2f4d2f19c345da0e342ac7105c9c40b69ec6e2), merged into main at [bdb70ae](https://github.com/pavlosuperhero/reasoning-bank-skill/commit/bdb70ae655dde5d7d5ee43d561685d6ecbf0a0f3).

The PR reports 2 examples/capture, 90 evaluation, 163 memory_core, 18 trials and 7 separate blind-packet passing checks (280 total by these component counts), one deferred CV2-21 skip, plus skill, cache, canonical memory, evidence and clean-install validation. These are implementation-reported results, not a new execution on the merge commit. The repository-memory subset is not counted twice.

Frozen pre-final-fix calibration: 10/10 gates, candidate recall 21/21, admission precision and recall 9/9; oracle-supplied applicability claims, not independent live-agent reasoning. The original and post-fix calibration artifacts are preserved. No additional holdout or coding-agent inference was run for final bootstrap fixes.

See [stabilization report](docs/release_1/RELEASE_1_STABILIZATION_REPORT.md) and [compatibility and bootstrap guide](docs/release_1/COMPATIBILITY_AND_BOOTSTRAP.md).

## Known limitations

- Bootstrap is experimental, not a mandatory part of ordinary memory consultation. A recovered canonical transaction can leave a stale derived cache if replay changes no records; rebuild and verify cache after interruption. Replanning can strand completed unchanged slice IDs across plan IDs; preserve the journal, and do not treat missing progress as completed coverage. Tracked under #14.
- No demonstrated general coding-correctness or cost advantage. Legacy caller assertions are not authentication. Unsupported applicability constructions must abstain; CV2-21 remains deferred.
- No DAEDAL integration or downstream modifications in this release.

## Next

Release 2: #13, #15, #22 (Decision-Time Memory Activation). Historical backfill follow-up remains in #14. Release 3 (#17) remains deferred.
