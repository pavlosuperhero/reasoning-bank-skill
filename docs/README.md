# Documentation

Welcome to the documentation for **Repository Facts and Reasoning Bank (`reasoning-bank` Skill)** and its deterministic **Memory Core v1**.

## Guides & References

| Document | What you will find |
|---|---|
| [Why This Skill Exists & Architecture](WHY_THIS_SKILL_EXISTS.md) | The problems with naive agent memory, why zero-service deterministic governance works without LLMs/embeddings/vector DBs, separated status taxonomy, dual read modes, and Mermaid architecture diagrams |
| [History of Trials & Empirical Graphs](TRIALS_HISTORY.md) | Full chronological log from Research Reports A & B through Track 1 (`agy 1.5.21`), real Aider P1/P2 audits, local `Qwen 3.6 35B` P3/P4 causal ablations, `1k/10k/100k` scale stress tests, and POSIX crash-recovery verification — with reproducible SVG charts |
| [Memory Core v1 Contract](../memory_core/CONTRACT_v1.md) | Frozen v1 guarantee boundary, canonical single-source-of-truth storage rules, POSIX durability scope, and verification commands |
| [Decision & Verification Record](../DECISION.md) | Detailed audit comparing Report A, Report B, and Aider's baseline, Oracle literature citations, and exact raw tables |
| [Preregistered Trial Protocol](../trials/PREREGISTRATION.md) | Frozen manifest hashes, acceptance rules, and anti-leakage controls for paired trials |

## Visual Assets (Reproducible SVG Charts)

All charts in [`docs/assets/`](assets/) are generated deterministically from verified trial results using only the Python standard library:

```sh
python3 -B docs/generate_charts.py
```

- [`assets/retrieval-precision-waste.svg`](assets/retrieval-precision-waste.svg) — `Precision@3`, Recall, and Wasted Context across 6 stages on Aider's 54 queries + 20-query unseen holdout.
- [`assets/qwen-ablation.svg`](assets/qwen-ablation.svg) — 20-run frozen causal ablation on real Aider + local `Qwen 3.6 35B`.
- [`assets/track1-agy-sweep.svg`](assets/track1-agy-sweep.svg) — 48-run paired governance sweep on Google Antigravity (`agy 1.5.21`).
- [`assets/scale-benchmark.svg`](assets/scale-benchmark.svg) — `1k / 10k / 100k` aged-bank latency, mass-mutation invalidation, and memory footprint.
