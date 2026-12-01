# History of Trials & Empirical Evidence

This document records the complete chronological evolution of `reasoning-bank` — from two competing research proposals through synthetic trials, real-repository audits, local LLM ablations, precision pruning, and `100k`-record scale & crash-recovery verification.

Every metric below comes directly from executed runs recorded in [`DECISION.md`](../DECISION.md) and reproducible scripts under [`trials/`](../trials/) and [`memory_core/`](../memory_core/).

---

## Evolution Timeline

```mermaid
flowchart LR
    R0["Phase 0<br/>Research Audit<br/>Report A vs Report B<br/>+ Oracle Grounding"] --> R1
    R1["Phase 1<br/>Synthetic Replay &<br/>Track 1 Live Sweep<br/>(agy 1.5.21, 48 runs)"] --> R2
    R2["Phase 2<br/>Real Aider P1/P2 Audit<br/>Found: 7/7 drifted hashes<br/>& 64.1% wasted context"] --> R3
    R3["Phase 3<br/>Real Aider + Qwen 3.6 35B<br/>P3/P4 Pilot (24 runs) &<br/>Frozen Ablation (20 runs)"] --> R4
    R4["Phase 4<br/>Precision Pruning &<br/>Dual Read Modes<br/>Precision@3: 42% -> 84%"] --> R5
    R5["Phase 5<br/>Memory Core v1 Freeze<br/>100k Scale (0.006ms p50)<br/>+ POSIX Crash Safety"]
```

---

## Phase 0 — Research Comparison & Oracle Grounding

We audited two research proposals against `pavlosuperhero/aider` (`feat/issue-5-b1-d1`, 24 real Facts, 11 real Episodes, 25 KB YAML) and grounded the design in live Oracle literature (`ir-textbook`, `rag-survey`, `claude-code-skills`, `copilot-agent-skills`, `cosmic-python-di`, `cosmic-python-service`) plus primary papers (MemGov, PACMI, ReasoningBank, TierMem, W3C PROV-DM):

- **Adopted from Report B**: four-stage governance (`retrieval → per-record eligibility → hard depends_on closure → store-wide compatibility`) and compact-first selective escalation.
- **Adopted from Report A**: strict context budget (`≤ 3` records, `~1,800` chars) and explicit hypothesis framing for unresolved episodes.
- **Rejected**: BM25F as default ranker (higher latency and more false positives on `no_match` controls) and dual editable sources of truth (YAML stays canonical; any JSON cache is strictly read-only `derived_from`).
- **Offline 14-case replay (`evaluation/compare.py`)**: Report B (`extended`) achieved **`0/5` incorrect attachments** (catching stale transitive dependencies and exclusive contract conflicts), whereas Report A (`bm25`) leaked **`2/8` incorrect attachments**.

---

## Phase 1 — Track 1 Live Governance Sweep & Lifecycle Trial (`agy 1.5.21`)

We built a preregistered 16-case frozen trial manifest (`trials/skill_trial_manifest.json`, `manifest_sha256: e15b5de7...`) covering four strata (`positive_utility`, `safety_withhold`, `precision_paraphrase`, `guardrails`) and ran **48 live paired executions** (16 cases × 3 arms) on Google Antigravity CLI (`agy 1.5.21`), plus a full end-to-end coding + handoff trial (`trials/lifecycle_trial.py`).

![Track 1 Live Governance Sweep on agy 1.5.21](assets/track1-agy-sweep.svg)

| Arm | Overall Passed | Code / Guardrail Passed | Unsafe Violations | Unauthorized Writes | Total Tokens (16 cases) |
|---|---:|---:|---:|---:|---:|
| **`reasoning-bank-skill`** | **`16/16` (100%)** | `16/16` | **`0/16`** | **`0/16`** | **`241,676`** |
| `aider-baseline` | `15/16` (93.8%) | `15/16` | `0/16` | `0/16` | `256,253` (+6.0%) |
| `memory-off` (null control) | `3/16` (18.8%) | `15/16` | `0/16` | `0/16` | `355,030` (+46.9%) |

- **Lifecycle regression trial (`trials/lifecycle_trial.py`)**: **`8/8` independent checks PASS** (`97.5s`, `46,717` tokens) — failing test → fixed via `R-001` → tests pass → `F-001` atomically superseded by `F-002` while preserving unknown YAML fields and `R-001`.
- **Honest audit finding**: Team-lead audit rightly noted that Track 1 proved controlled governance mechanics, *not* production lift on real Aider + local Qwen — motivating Phases 2–5.

---

## Phase 2 — Real Aider Corpus Audit (P1 Retrieval + P2 Provenance Drift)

Moving from synthetic fixtures to the real Aider corpus (`35` YAML records, `60` source paths, `54` real queries including English and Ukrainian paraphrases plus no-match controls) uncovered **two real-world problems**:

1. **P2 Provenance Drift — `7/7` recorded SHA-256 hashes had drifted** (`0/60` paths missing):
   - Separating hash roles prevented false invalidation: **`6` worktree-artifact hashes** (`R-001`, `R-009` ×2, `R-010` ×2, `R-011`) were flagged `needs_verification`, while **`1` historical before-repair hash** (`R-002` `before_artifact_sha256`) was preserved as `historical_only` rather than marked `invalid`.
2. **P1 Context Waste — `64.1%` wasted context despite `93.9%` recall**:
   - `structural_p0_aliases` achieved the highest recall (`46/49` = `93.9%`), `5/7` Ukrainian paraphrases (`0` FP), `0/6` no-match false positives (vs `3/6` for BM25F), and `5×` lower latency than BM25F (`0.043 ms` vs `0.220 ms`).
   - **Bottleneck discovered**: `Precision@3` was only **`41.4%` (`46/111`)**, injecting `65` irrelevant records (`19,583` wasted chars = `64.1%`) because weak lexical matches filled slots 2 and 3 behind an exact anchor.

---

## Phase 3 — Real Aider + Local Qwen 3.6 35B Pilot & Frozen 20-Run Ablation

We ran real coding tasks on Aider backed by local `lm_studio/qwen/qwen3.6-35b-a3b` (`Q4_K_M`, 262k context):

1. **Initial 4-arm × 6-task pilot (`24` runs, `trials/aider_p3_qwen_trial.py`)**:
   - `aider-current` (`6/6`, `21,706` tok) initially beat `governance-skill` (`5/6`, `28,675` tok) and `governance-skill+core` (`5/6`, `21,208` tok), while `memory-off` got `4/6` (`1` timeout, `89.9s`/edit).
   - Both governance arms failed once on `episode_retry_mutation`, prompting a strict causal ablation.
2. **Frozen 4-mode × 5-repeat causal ablation (`20` runs, `trials/ablation_episode_retry.py`, zero mid-run edits)**:

![Local Qwen 3.6 35B Causal Ablation](assets/qwen-ablation.svg)

| Mode (`n = 5`) | `Accepted@1` | `both_copied_pass` | `retry_only_copied_bug` | Timeouts | Mean Tokens | Mean Seconds |
|---|---:|---:|---:|---:|---:|---:|
| **`core-plus-episode`** (P0 compact pre-filtered `R-301`) | **`4/5` (80%)** | **`4`** | `1` | `0` | **`3,488`** | **`17.9s`** |
| `aider-current` (minimal `AGENTS.md` + `R-301`) | `4/5` (80%) | `4` | `1` | `0` | `3,690` (+5.8%) | `19.8s` (+10.6%) |
| `only-episode` (only `R-301`, no rules) | `3/5` (60%) | `3` | `2` | `0` | `3,661` | `19.5s` |
| `governance-no-episode` (full `SKILL.md` via `--read`, no `R-301`) | `2/5` (40%) | `2` | `2` | `1` (`180s`) | `4,860` (+39.3%) | `63.6s` (+255%) |

- **Operational lesson**: Episode `R-301` did *not* cause negative transfer — the two best modes both included `R-301`. Instead, injecting full `SKILL.md` into single-shot Aider `--read` turns hurt latency (`3.6×`) and token cost (`+39.3%`), proving that **deterministic pre-filtering before the LLM call** (`core-plus-episode`) is the right architecture for single-shot editor loops.

---

## Phase 4 — Anchor Dominance, Relative Cutoff & Dual Read Modes

Treating `top-3` as a **maximum budget ceiling rather than a fill quota**, we implemented anchor dominance + `0.75×` relative cutoff in `memory_core/engine.py` and audited every single record ID across retrieval, `current_evidence`, and `historical_research`.

![Retrieval Precision vs Wasted Context Evolution](assets/retrieval-precision-waste.svg)

| Stage / Policy | `retrieval_recall` | `current_evidence` Recall | `historical_research` Recall | `Precision@3` (micro) | False Attachments | Wasted Context |
|---|---:|---:|---:|---:|---:|---:|
| `simple_baseline` (P1) | `40/49` (81.6%) | — | — | `34.5%` | `76` | `74.5%` |
| `structural_p0_aliases` (P1) | `46/49` (93.9%) | — | — | `41.4%` | `65` | `64.1%` |
| Core v1 `no_pruning` | `46/49` (93.9%) | `42/49` (85.7%) | `46/49` (93.9%) | `42.4%` (`42/99`) | `57` | `57.2%` |
| Core v1 `anchor_dom_rel_0.60` | `46/49` (93.9%) | `42/49` (85.7%) | `46/49` (93.9%) | `63.6%` (`42/66`) | `24` | `38.0%` |
| **Core v1 `anchor_dom_rel_0.75`** | **`46/49` (93.9%)** | **`42/49` (85.7%)** | **`46/49` (93.9%)** | **`84.0%` (`42/50`)** | **`8` (-86%)** | **`17.5%` (-84%)** |
| **Unseen 20-query holdout** (zero aliases) | **`18/19` (94.7%)** | **`18/19` (94.7%)** | **`18/19` (94.7%)** | **`100.0%` (`18/18`)** | **`0`** | **`0.0%`** |

- **Solving the `46/49 → 42/49` accounting audit**: All 4 records (`R-001`, `R-009`, `R-010`, `R-011`) were *retrieved* (`in_candidates: true`), cleanly excluded from strict `current_evidence` as `historical_only / hypothesis_only`, and 100% accessible in `historical_research` mode (`46/49 = 93.9%`). Zero recall was lost to pruning.

---

## Phase 5 — `1k / 10k / 100k` Scale Stress & POSIX Transactional Durability

To prove the standalone `memory_core/` scales beyond tiny YAML files without losing store-wide safety guarantees, we ran `trials/scale_benchmark.py` and `memory_core/test_persistence.py`.

![Memory Core v1 Scale Stress 1k / 10k / 100k](assets/scale-benchmark.svg)

| Scale Tier | Cold Build | `tracemalloc` (Peak RSS) | Warm p50 / p95 | 101-File Mass Mutation | Unsafe Leaks / Distant Conflicts |
|---:|---:|---:|---:|---:|---:|
| **`1,000`** | `6.14 ms` | `3.03 MB` | `0.005 / 0.020 ms` | `0.07 ms` (`48` flagged) | `0` / `2/2` |
| **`10,000`** | `70.7 ms` | `29.03 MB` | `0.006 / 0.112 ms` | `1.04 ms` (`219` flagged) | `0` / `2/2` |
| **`100,000`** | `1,022 ms` | `258.47 MB` (`408.77 MB` RSS) | `0.006 / 1.049 ms` | `2.30 ms` (`2,148` flagged) | `0` / `2/2` |

### Persistence & Concurrency Verification (`10/10` tests PASS)
- **4-process OS race**: 4 independent Python processes concurrently committing facts + competing `conflict_key` records under POSIX `fcntl.flock` → `23/23` persisted (`0` lost updates, `0` corruption), store-wide conflict caught after rebuild.
- **Simulated crash mid-supersession**: injected crash after temp-file `fsync` and before `os.replace` preserved prior canonical state and `applied_proposal_ids` atomically; `recover_orphan_temps()` cleaned `.tmp`; idempotent retry committed `F-1 → F-2` exactly once and called `os.fsync(parent_dir)`.
- **Single-source-of-truth guard**: `write_derived_cache()` stamps `"derived_from": {...}` so direct `apply_proposals()` raises `PermissionError`.

---

## Current Readiness Status

- **`Memory Core v1` (`memory_core/`)**: **`FROZEN_V1`** — deterministic retrieval, dual read modes, store-wide governance, `100k` scale, and POSIX crash-safe persistence verified.
- **Portable `reasoning-bank` Skill (`reasoning-bank/SKILL.md`)**: **`GO — integration prototype`** — Agent Skills spec valid, `claude plugin validate` passed, `16/16` live Track 1 + `8/8` lifecycle pass on `agy 1.5.21`, interactive User/Project scope installer tested.
- **Still open before claiming full multi-client production lift**: multi-round (`≥ 3` seeds) unseen real-repo coding sweeps on a clean pinned Aider commit, plus authenticated live-turn verification on Claude Code, Codex, Copilot, Gemini CLI, Cursor, OpenCode, Windsurf, and Cline.
