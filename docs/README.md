# Documentation

Welcome to the documentation for **Repository Facts and Reasoning Bank (`reasoning-bank` Skill)** and its deterministic **Memory Core**.

## Guides & References

| Document | What you will find |
|---|---|
| [Release Status & Roadmap](RELEASE_STATUS.md) | Merged Release 1 stabilization, known limitations, and next milestones |
| [v0.2.0 release notes](../CHANGELOG.md) | Changes, verification, and known limitations |
| [Release 1 Stabilization Report](release_1/RELEASE_1_STABILIZATION_REPORT.md) | Implementation and calibration evidence |
| [Compatibility & Experimental Bootstrap](release_1/COMPATIBILITY_AND_BOOTSTRAP.md) | Installed workflow and migration notes; see release notes for outstanding limitations |
| [Why This Skill Exists & Architecture](WHY_THIS_SKILL_EXISTS.md) | The problems with naive agent memory, why zero-service deterministic governance works without LLMs/embeddings/vector DBs, separated status taxonomy, dual read modes, and Mermaid architecture diagrams |
| [History of Trials & Empirical Graphs](TRIALS_HISTORY.md) | Full chronological log from Research Reports A & B through Track 1 (`agy 1.5.21`), real Aider P1/P2 audits, local `Qwen 3.6 35B` P3/P4 causal ablations, Amendment A1 fail-closed trigger arms, `1k/10k/100k` scale stress (`da3f067`), and the `deterministic_v2` `applies_when` verifier + sealed holdout v1 + complete Gate 3 matrix (`b5e7cf0`) |
| [Memory Core v1 Contract](../memory_core/CONTRACT_v1.md) | Frozen v1 guarantee boundary, canonical single-source-of-truth storage rules, POSIX durability scope, and verification commands |
| [CLI Response Schema v2 Contract](../memory_core/CONTRACT_cli_response_v2.md) | Structured `--response-schema 2` JSON contract, `confirmation_basis`, and v1 backward-compatibility guarantees |
| [CLI Response Schema v3 Contract](../memory_core/CONTRACT_cli_response_v3.md) | Bounded candidate previews for selective inspection; previews have no evidence or confirmation authority |
| [Applies-When v2 Contract](../memory_core/CONTRACT_v2_applies_when.md) | Structured deterministic episode applicability specification (`deterministic_v2`) and trust boundaries |
| [Deterministic v2 Implementation Plan](research/applies-when-verifier-implementation-plan.md) | Pure-function architecture, module boundaries, and out-of-scope gates for `deterministic_v2` |
| [Aider / DAEDAL Research Lessons (Dec 2026)](research/aider-research-lessons-2026-12-09.md) | Consolidated outcomes, negative results, Qwen seeded-Facts `6/15 → 12/15` contrast, 6 cross-branch lessons (`fc86c167`, `57f324f8`, `7475706e`, `ebe1f0b5`), and local-Qwen worker policy |
| [Decision & Verification Record](../DECISION.md) | Detailed audit comparing Report A, Report B, and Aider's baseline, Oracle literature citations, and exact raw tables |
| [Preregistered Trial Protocol](../trials/PREREGISTRATION.md) | Frozen manifest hashes, Amendment A1, blind review records, and anti-leakage controls for paired trials |

## Visual Assets (Reproducible SVG Charts)

All charts in [`docs/assets/`](assets/) are generated deterministically from verified trial results using only the Python standard library:

```sh
python3 -B docs/generate_charts.py
```

- [`assets/retrieval-precision-waste.svg`](assets/retrieval-precision-waste.svg) — `Precision@3`, Wasted Context, Retrieval Recall, and `selected ∪ historical` on Aider's 54 queries under fail-closed Amendment A1 defaults (`da3f067`).
- [`assets/qwen-ablation.svg`](assets/qwen-ablation.svg) — 20-run frozen causal ablation on real Aider + local `Qwen 3.6 35B`.
- [`assets/track1-agy-sweep.svg`](assets/track1-agy-sweep.svg) — 48-run paired governance sweep on Google Antigravity (`agy 1.5.21`).
- [`assets/scale-benchmark.svg`](assets/scale-benchmark.svg) — `1k / 10k / 100k` aged-bank latency, mass-mutation invalidation, and memory footprint (`da3f067`).
- [`assets/applies-when-v2-holdout.svg`](assets/applies-when-v2-holdout.svg) — `deterministic_v2` dev suite (`142`), cross-family Qwen controls (`33/33`), and adjudicated Sealed Holdout v1 (`120/120`, `0/93` false confirmations).
