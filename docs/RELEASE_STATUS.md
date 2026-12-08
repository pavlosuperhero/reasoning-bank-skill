# Release status and roadmap

**Updated: 2026-12-08.** Runtime baseline: [c7140a2](https://github.com/pavlosuperhero/reasoning-bank-skill/commit/c7140a2580c5c3422b73681f4479e76ef583ac4d). This page records the release plan, not a new runtime acceptance result.

## Current state

GRACE is a standalone, portable engineering memory skill with deterministic Memory Core, not a model-training system. It exists because relevant-looking historical advice can be incorrectly applied and damage an engineering task. Its purpose is to make expensive engineering experience reusable without treating similarity, history or model assertions as authority.

**Status: integration prototype; Release 1 stabilization in progress.** Historical governance results apply to their pinned fixtures and versions. No systematic real-repository coding advantage, net cost saving or universal safety guarantee has been demonstrated.

| Milestone | Status | Scope |
|---|---|---|
| Release 1 | In progress | [Reliability and calibration gate #20](https://github.com/pavlosuperhero/reasoning-bank-skill/issues/20), [bootstrap #14](https://github.com/pavlosuperhero/reasoning-bank-skill/issues/14); retrieval, safe applicability, efficient consultation, evidence preservation, installed operation |
| Release 2 | Planned | [Knowledge lifecycle #13](https://github.com/pavlosuperhero/reasoning-bank-skill/issues/13), [external principles #15](https://github.com/pavlosuperhero/reasoning-bank-skill/issues/15); exhaustive maintenance, evidence-aware research routing and portable knowledge lifecycle |
| Release 3 | Deferred | [Semantic organization and training-ready datasets #17](https://github.com/pavlosuperhero/reasoning-bank-skill/issues/17); no mandatory model or hosted service |

Milestones are product stages, not promises of SemVer major bumps. The owner chooses version and release approval after acceptance. Release 1 does not depend on live local Qwen trials. DAEDAL integration remains a separate downstream decision; keep its open development work and research branches intact.

## Stabilization priorities

1. Reproduce candidate exclusions, anchor dominance and shared-budget pressure on the current pinned engine. Isolate causes before changing ranking or packing. Do not force admission or impose fill quotas.
2. Preserve fail-closed applicability, freshness, dependency closure and compatibility. Calibrate on supported positive, negative, ambiguous and stale cases.
3. Reduce consultation overhead without making a preview or caller assertion authoritative.
4. Preserve decision-relevant counterexamples, failures and verification limitations; link detailed evidence rather than injecting full reports.
5. Finish resumable bootstrap (#14) and test clean installations.
6. Run existing immutable regressions and a fresh independently reviewed acceptance partition. Record all denominators and unsupported cases.

The proposed controlled acceptance targets in #20 are candidate recall >=95%, admission precision >=95%, admission recall >=85% on eligible jointly feasible positives, and zero critical false admissions or governance violations in the controlled set. These are targets to freeze before evaluation, not measured current capabilities. Hard context ceilings remain mandatory. Do not tune on spent holdouts or label a finite-sample result a production guarantee.

## Evidence and limitations

Read the [trial history](TRIALS_HISTORY.md) for historical measurements and the [runtime contracts](README.md) for current interface references.

- Schema 3 candidate previews and reviewed retrieval paths were merged in PRs #18/#19. Preview metadata is not evidence or confirmation authority. Retrieval paths do not create new provenance dependencies.
- The December 8 DAEDAL retrieval diagnosis used a different bank and schema-2 runtime: observed exclusions are evidence for reproductions, not exact root-cause proof on main.
- December 8 V3 used ten Hydrogen coding sessions and recorded one recurrence of R-019 during OFF calibration; the independent Stage B comparison did not demonstrate coding-correctness lift. A test-fake defect caused a frozen failure; a separate post-hoc rescore is preserved. No new live coding trials are part of Release 1.
- Cross-repository historical evidence and broader source-impact maintenance belong to Release 2 except minimal necessary verified Release 1 fixes.
- Existing archived experiments, frozen fixtures and canonical memory must not be rewritten to improve past metrics.

## Working branches and maintenance

Implementation: `release/1-stabilization` (create from the resolved main revision; final PR required). Documentation maintenance is separate and does not change runtime behavior. Do not auto-merge or declare the release shipped.

At the baseline, eleven branch tips were ancestors of main (zero unique commits): `applies-when-contract`, `benchmark-trigger-arms`, `cli-response-schema-v2-impl`, `cli-response-schema-v2`, `codex/grace-candidate-preview`, `docs/north-star`, `docs/repository-memory-backfill`, `docs/trials-metrics-refresh`, `feature/deterministic-v2-integration`, `feature/deterministic-v2-verifier`, `feature/retrieval-paths-anchor`. These are cleanup candidates only after rechecking remote tips and open PRs. `trigger-confirmation-adapter` was diverged (three unique commits); retain it as historical evidence. Do not delete research data, rewrite history or remove unmerged work. Pin historical references by commit rather than branch names.
