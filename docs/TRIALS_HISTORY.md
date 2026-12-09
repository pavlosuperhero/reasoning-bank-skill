# History of Trials & Empirical Evidence

This document records the chronological research evolution of `reasoning-bank` — from two competing research proposals through synthetic trials, real-repository audits, local LLM ablations, fail-closed trigger confirmation (Amendment A1), `100k`-record scale & POSIX durability tests, and the `deterministic_v2` `applies_when` verifier + sealed holdout evaluation.

Every metric below is pinned to its exact denominator, read mode, and commit/protocol provenance (see [`trials/PREREGISTRATION.md`](../trials/PREREGISTRATION.md), [`DECISION.md`](../DECISION.md), and [`evaluation/fixtures/applies_when/holdout_run_v1/`](../evaluation/fixtures/applies_when/holdout_run_v1/)). Historical Aider corpus and scale benchmarks remain pinned to `da3f067`; the complete Gate 3 regression matrix is verified on merged `main` (`b5e7cf0`).

---

## Evolution Timeline

```mermaid
flowchart LR
    R0["Phase 0<br>Research Audit<br>Report A vs Report B<br>and Oracle Grounding"] --> R1
    R1["Phase 1<br>Synthetic Replay and<br>Track 1 Live Sweep<br>agy 1.5.21, 48 runs"] --> R2
    R2["Phase 2<br>Real Aider P1/P2 Audit<br>7/7 drifted hashes<br>64.1% wasted context"] --> R3
    R3["Phase 3<br>Real Aider + Qwen 3.6 35B<br>P3/P4 Pilot 24 runs<br>Frozen Ablation 20 runs"] --> R4
    R4["Phase 4<br>Precision Pruning and<br>Amendment A1 Fail-Closed<br>P@3: 62.7% def / 84.2% exp"] --> R5
    R5["Phase 5<br>100k Scale and<br>POSIX + JSONL Store<br>0.010ms p50, 0 leaks"] --> R6
    R6["Phase 6-7<br>CLI Schema v2 and<br>deterministic_v2 Verifier<br>120/120 Adjudicated Holdout"]
```

---

## Phase 0 — Research Comparison & Oracle Grounding

We audited two research proposals against `pavlosuperhero/aider` (`feat/issue-5-b1-d1`, 24 real Facts, 11 real Episodes, 25 KB YAML) and grounded the design in live Oracle literature (`ir-textbook`, `rag-survey`, `claude-code-skills`, `copilot-agent-skills`, `cosmic-python-di`, `cosmic-python-service`) plus primary papers (MemGov, PACMI, ReasoningBank, TierMem, W3C PROV-DM):

- **Adopted from Report B**: four-stage governance (`retrieval → per-record eligibility → hard depends_on closure → store-wide compatibility`) and compact-first selective escalation.
- **Adopted from Report A**: strict context budget (`≤ 3` records, `~1,800` chars) and explicit hypothesis framing for unresolved episodes.
- **Rejected**: BM25F as default ranker (higher latency and more false positives on `no_match` controls) and dual editable sources of truth (canonical YAML/JSONL only; any derived cache is strictly read-only `derived_from`).
- **Offline 14-case replay (`evaluation/compare.py`, re-verified on `da3f067`)**: Report B (`extended`) achieved **`0/5` incorrect attachments** (`5/5` P, `5/7` R, `0.016 ms` warm), whereas Report A (`bm25`) leaked **`2/8` incorrect attachments** (`6/8` P, `6/7` R, `0.083 ms` warm).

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
- **Audit boundary**: Track 1 proves controlled governance mechanics on synthetic fixtures, not production lift on real Aider + local Qwen.

---

## Phase 2 — Real Aider Corpus Audit (P1 Retrieval + P2 Provenance Drift)

Moving from synthetic fixtures to the real Aider corpus (`35` YAML records, `60` source paths, `54` real queries including English and Ukrainian paraphrases plus no-match controls) uncovered **two real-world problems**:

1. **P2 Provenance Drift — `7/7` recorded SHA-256 hashes had drifted** (`0/60` paths missing):
   - Separating hash roles prevented false invalidation: **`6` worktree-artifact hashes** (`R-001`, `R-009` ×2, `R-010` ×2, `R-011`) were flagged `needs_verification`, while **`1` historical before-repair hash** (`R-002` `before_artifact_sha256`) was preserved as `historical_only` rather than marked `invalid`.
2. **P1 Context Waste — `64.1%` wasted context despite `93.9%` retrieval recall**:
   - `structural_p0_aliases` led on retrieval recall (`46/49` = `93.9%`), `5/7` Ukrainian paraphrases (`0` FP), `0/6` no-match false positives (vs `3/6` for BM25F), and `5×` lower latency than BM25F (`0.043 ms` vs `0.220 ms`).
   - **Bottleneck discovered**: `Precision@3` was only **`41.4%` (`46/111`)**, injecting `65` irrelevant records (`19,583` wasted chars = `64.1%`) because weak lexical matches filled slots 2 and 3 behind an exact anchor.

---

## Phase 3 — Real Aider + Local Qwen 3.6 35B Pilot & Frozen 20-Run Ablation

We ran real coding tasks on Aider backed by local `lm_studio/qwen/qwen3.6-35b-a3b` (`Q4_K_M`, 262k context):

1. **Initial 4-arm × 6-task pilot (`24` runs, `trials/aider_p3_qwen_trial.py`)**:
   - `aider-current` (`6/6`, `21,706` tok) beat `governance-skill` (`5/6`, `28,675` tok) and `governance-skill+core` (`5/6`, `21,208` tok), while `memory-off` got `4/6` (`1` timeout, `89.9s`/edit).
2. **Frozen 4-mode × 5-repeat causal ablation (`20` runs, `trials/ablation_episode_retry.py`, zero mid-run edits)**:

![Local Qwen 3.6 35B Causal Ablation](assets/qwen-ablation.svg)

| Mode (`n = 5`) | `Accepted@1` | `both_copied_pass` | `retry_only_copied_bug` | Timeouts | Mean Tokens | Mean Seconds |
|---|---:|---:|---:|---:|---:|---:|
| **`core-plus-episode`** (P0 compact pre-filtered `R-301`) | **`4/5` (80%)** | **`4`** | `1` | `0` | **`3,488`** | **`17.9s`** |
| `aider-current` (minimal `AGENTS.md` + `R-301`) | `4/5` (80%) | `4` | `1` | `0` | `3,690` (+5.8%) | `19.8s` (+10.6%) |
| `only-episode` (only `R-301`, no rules) | `3/5` (60%) | `3` | `2` | `0` | `3,661` | `19.5s` |
| `governance-no-episode` (full `SKILL.md` via `--read`, no `R-301`) | `2/5` (40%) | `2` | `2` | `1` (`180s`) | `4,860` (+39.3%) | `63.6s` (+255%) |

- **Causal interpretation & limitations (`R-006`, `DECISION.md` §B)**:
  - *Negative transfer from `R-301` — not supported*: `retry_only_copied_bug` occurred in every mode, including `governance-no-episode` (`2/5` with zero episodes), while the two highest-performing modes both included `R-301` (`core-plus-episode` `4/5`, `aider-current` `4/5`).
  - *Full `SKILL.md` overhead in Aider `--read` — confounded two-factor directional signal (not isolated causal proof)*: `governance-no-episode` (`2/5`, one `180s` timeout, `+39.3%` tokens, `3.6×` latency) and `core-plus-episode` (`4/5`, `3,488` tok, `17.9s`) vary **both** governance instruction format **and** episode presence (`R-301`) simultaneously over a small sample (`n = 5` repeats/mode). This provides an operational directional signal favoring deterministic pre-filtering outside single-shot editor turns, not isolated single-factor proof of attention interference; multi-round real-repo coding lift (`Accepted@1`, cost per independently accepted edit) remains unmeasured (`F-012`).

---

## Phase 4 — Anchor Dominance, Fail-Closed Defaults & Amendment A1 (`da3f067`)

Treating `top-3` as a **maximum budget ceiling rather than a fill quota**, we added anchor dominance + relative cutoff in `memory_core/engine.py`. Commit `0d46b81` subsequently made **episode trigger confirmation mandatory by default** (fail-closed) and **Amendment A1** (`trials/PREREGISTRATION.md`, PR #1 `32dd384`) corrected an earlier metric mislabelling by separating every recall quantity explicitly:

- `retrieval_recall`: expected IDs among candidates (`46/49` = `93.9%`).
- `injected_recall` (`current_evidence` `res.selected`): `32/49` (`65.3%`) under the shipped fail-closed `unconfirmed_triggers` default, or `35/49` (`71.4%`) under the experimental `evidence_confirmed_triggers` predicate (`trials/trigger_arms.py`).
- `selected ∪ historical` (`historical_research` mode): `42/49` (`85.7%`) in both arms (`res.historical` list-only is `10/49` unconfirmed and `7/49` evidence-confirmed).
- *Historical provenance*: the earlier pre-`0d46b81` run (which implicitly treated all episode triggers as confirmed) reported `42/49` injected recall and `42/50` (`84.0%`) `Precision@3`; the **20-query unseen Aider holdout** (`18/18` = `100%` precision pre-A1) has **not** been rerun after Amendment A1 and remains closed until final policy freeze.

![Retrieval Precision vs Wasted Context Evolution](assets/retrieval-precision-waste.svg)

| Policy (`da3f067`, fail-closed `unconfirmed_triggers`) | `retrieval_recall` | `injected_recall` (`current_evidence`) | `selected ∪ historical` (`historical_research`) | `Precision@3` (micro / macro) | False Attachments | Wasted Context | `no_match` FP |
|---|---:|---:|---:|---:|---:|---:|---:|
| `no_pruning` | `46/49` (93.9%) | `32/49` (65.3%) | `42/49` (85.7%) | `32/82` (`39.0%` / `46.2%`) | `50` | `8,878` (`61.5%`) | `0` |
| **`anchor_dom_rel_0.60` (runtime default)** | **`46/49` (93.9%)** | **`32/49` (65.3%)** | **`42/49` (85.7%)** | **`32/51` (`62.7%` / `75.0%`)** | **`19`** | **`3,281` (`37.2%`)** | **`0`** |
| `anchor_dom_rel_0.75` *(experimental)* | `46/49` (93.9%) | `32/49` (65.3%) | `42/49` (85.7%) | `32/38` (`84.2%` / `92.5%`) | `6` (-88%) | `956` (`14.7%`, -89%) | `0` |

*Configuration distinction (`F-005`)*: `MemoryIndex.query()` and `memory_core/cli.py` ship with **`relative_cutoff=0.60`** (and `anchor_dominance=True`, `max_records=3`, `max_chars=1800`) as the runtime default; `anchor_dom_rel_0.75` is an **experimental** benchmark configuration, not the shipped default.

- **A1 Candidate Predicate Ablation (`trials/eval_candidates.py`, 16-case frozen control set: 8 positive, 8 negative)**:
  - `C0` baseline (`path AND >= 2 tokens`): `2` false confirmations (negated-change queries `N-01`, `N-02`), `7` false abstentions, `2` current leakage, `3` missed current.
  - `C1` (scope + aliases + negation gate) & `C3` (lexical coverage + intent gates): `0` false confirmations, `0` current leakage, but still `7` false abstentions and `3` missed current.
  - **Outcome**: Neither lexical heuristic met the admission criterion (`0` new false confirmations AND fewer false abstentions), motivating the structured `applies_when` v2 verifier (Phase 7).

---

## Phase 5 — `1k / 10k / 100k` Scale Stress, Canonical JSONL & POSIX Durability (`da3f067`)

Re-verified live on `da3f067` via `trials/scale_benchmark.py` and `memory_core/` persistence tests:

![Memory Core Scale Stress 1k / 10k / 100k](assets/scale-benchmark.svg)

| Scale Tier | Traced Cold Build | `tracemalloc` Index | Warm p50 / p95 | 101-File Mass Mutation | Probe P / R (fail-closed) | Unsafe Leaks / Distant Conflicts |
|---:|---:|---:|---:|---:|---:|---:|
| **`1,000`** | `21.25 ms` | `3.03 MB` | `0.009 / 0.020 ms` | `0.08 ms` (`48` flagged) | `3/3` / `3/4`* | `0` / `2/2` |
| **`10,000`** | `218.17 ms` | `29.03 MB` | `0.009 / 0.120 ms` | `0.32 ms` (`219` flagged) | `3/3` / `3/4`* | `0` / `2/2` |
| **`100,000`** | `2,628.27 ms` | `258.47 MB` | `0.010 / 1.156 ms` | `2.94 ms` (`2,148` flagged) | `3/3` / `3/4`* | `0` / `2/2` |

*\*Note: `3/4` probe recall reflects fail-closed episode withholding (`R-HIST-BEFORE` requires trigger confirmation and is no longer injected unconfirmed); `5-hop cascade`, `related_episodes non-cascade`, and `Tier-1 confirmed rename` all **PASS** at every scale tier.*

### Hardening & Persistence Landed on `main` (PRs #4–#7, `0d46b81..29a8f63`)
- **Fail-closed verification**: missing source hashes, missing `required_versions`, and unconfirmed triggers resolve to `not_checked` / withheld — never `current`.
- **Atomic transitive `must_link` & hard `max_chars` budget**: symmetric transitive `must_link` closure included atomically or withheld completely; oversized records never bypass `max_chars`.
- **Canonical JSONL store & derived-cache freshness** (PR #4 `b7bef1f`): streaming 100k SHA-256 hashing, `StaleDerivedCacheError` on canonical drift, `PermissionError` on direct derived-cache writes, lock-synchronized `recover_orphan_temps()`, and strict `VALID_ROLES` + `trusted_role` boundary.
- **CLI Response Schema v2** (PRs #5–#7 `29a8f63`): `--response-schema 2` passes `20/20` Phase A executable fixtures, forbids `--allow-unconfirmed-triggers`, and preserves byte-for-byte v1 parity when omitted or `--response-schema 1`.

---

## Phase 6–7 — Deterministic v2 `applies_when` Verifier & Sealed Holdout v1 (PRs #3, #8, #9)

To replace brittle lexical trigger heuristics without introducing runtime LLMs, PR #3 (`bc993ed`), PR #8 (`c7b9f8c`), and PR #9 (`da3f067`) specified, independently audited, implemented, holdout-tested, and integrated a pure stdlib `deterministic_v2` applicability verifier (`memory_core/applies_when.py`, `verify_applicability`, SHA-256 `213bc629...`) into schema v2 queries (`F-011`).

![Deterministic v2 applies_when Verifier & Sealed Holdout v1](assets/applies-when-v2-holdout.svg)

| Verification Gate | Artifact / Scope | Measured Result | Verdict |
|---|---|---|---|
| **Development corpus** | `evaluation/fixtures/applies_when/cases.jsonl` | **142 frozen cases** (`131` `deterministic_v2` + `11` `deferred_host_confirmation`), 100% pass | **PASS** |
| **Phase B read-only spec audit** | `evaluation/fixtures/applies_when/final_contract_review/` | Caught 3 P0/P1 spec defects on Pass 1 → fixed & refrozen → **5/5 audit gates PASS** on Pass 2 | **`GO`** |
| **Cross-family stateless control review** | Local `qwen/qwen3.6-35b-a3b` (33 controls + 3 post-fix delta) | **`33/33`** decoded, **`0/30`** false verified, **`32/33`** verdict match, **`3/3`** delta exact match (`$0.00` paid) | **PASS** |
| **Sealed Holdout v1 (automated run)** | `holdout_run_v1/holdout_summary.json` (120 unseen cases, permanently spent) | `116/120` (`116/116` direct, `0/4` deferred due to harness dict-key bug on `H-114..H-117`) | `BLOCKED` *(harness bug)* |
| **Sealed Holdout v1 (offline adjudication)** | `HOLDOUT_OFFLINE_ADJUDICATION_V1.json` (zero verifier reruns, preserved raw outputs) | **`120/120`** (`116/116` direct + `4/4` deferred), **`0/93` false confirmations**, **`0/27` missed confirmations**, **`0/120`** determinism/host-invariance/mutation/Stage-6 violations, **`p50 = 146.6 µs` / `p95 = 188.83 µs`** | **`PASS_BY_ADJUDICATION`** |
| **Partial test matrix (pre-PR #10)** | Historical run on `da3f067` (`examples/capture` 2, `evaluation` 88, `memory_core` 101 [1 skipped], `trials` 18) | **`209` tests** (`208` passed, `1` skipped: `test_cv2_21`); excluded `blind_review_round3/test_blind_packet.py` (7) and pre-dated PR #10 | **PASS** *(partial)* |
| **Complete Gate 3 regression matrix (post-PR #10)** | Verified on merged `main` (`b5e7cf0` + PR #11 merge): all 5 unittest directories + standalone validators | **`217` tests (`216` passed, `1` skipped)** — `examples/capture` (`2`), `evaluation` (`88`), `evaluation/fixtures/applies_when/blind_review_round3` (`7`), `memory_core` (`102`, incl. `27` in `test_repo_memory.py`; `1` skipped: `test_cv2_21` — deferred Stage 6 authenticated host delivery), `trials` (`18`); plus `validate_skill.py`, `memory/make_evidence.py --check`, and `memory_core.cli verify-cache` | **PASS** |

*Provenance notes*:
- `sealed_holdout_v1` is **permanently spent** and never rerun; the original `BLOCKED` summary is preserved untouched alongside `HOLDOUT_OFFLINE_ADJUDICATION_V1.json`.
- `independent_qwen_audit_status` on the implementation review remains explicitly recorded as `INCOMPLETE`.
- Running `python3 -B -m unittest discover -s .` discovers only package-rooted suites (`memory_core` 102 + `trials` 18 = `120` tests, `1` skipped) because `evaluation/` and `examples/capture/` have no `__init__.py`; executing all 5 suites above covers the full 217-test Gate 3 regression matrix.

---

## Historical Gate 3 Readiness (`b5e7cf0` merged; benchmarks pinned to `da3f067`)

- **Memory Core (`memory_core/`, v1 + JSONL canonical store + CLI schema v2 + `deterministic_v2` `memory_core/applies_when.py`)**: complete Gate 3 regression matrix **`217` tests (`216` passed, `1` skipped: `test_cv2_21`)** verified on merged `b5e7cf0`; fail-closed governance, `100k` scale (`da3f067`), POSIX crash safety, and `120/120` adjudicated `deterministic_v2` sealed holdout (`0/93` false confirmations) verified.
- **Portable `reasoning-bank` Skill (`reasoning-bank/SKILL.md` + `install.py`)**: **`GO — integration prototype`** (`F-012`, not publicly released) — Agent Skills spec valid, `claude plugin validate` passed, `16/16` Track 1 + `8/8` lifecycle pass on `agy 1.5.21`, bundled stdlib CLI launcher tested.
- **Still open before claiming full multi-client production lift**:
  1. Multi-round (`≥ 3` seeds) paired `Accepted@1` & cost sweep on **20–30 unseen real-repo tasks** against a **clean pinned Aider commit** (`trials/PREREGISTRATION.md` §2.2–§2.3).
  2. Live authenticated multi-client runtime verification beyond `agy 1.5.21` (Claude Code after `/login`, Codex, Copilot CLI / VS Code, Gemini CLI, Cursor, OpenCode, Windsurf, Cline).
  3. Stage 6 host-authenticated confirmation adapter (`CV2-21` / `host_attested`, explicitly deferred beyond `deterministic_v2`, `F-013`).

---

## Phase 8 — December 2026 Aider / DAEDAL Gemini Research Series (`pavlosuperhero/aider`)

Four controlled studies executed on `pavlosuperhero/aider` under authorized Google AI Pro `agy` (`Gemini 4 Neon Medium` orchestrator, `Gemini 4 Hydrogen Medium` workers, `Gemini 4 Carbon Medium` independent reviewer, `$0` direct API charges) evaluated experience applicability, representation, and decision-time delivery on real engineering tasks. Full synthesis, exact `OFF` vs memory-arm breakdowns, and raw provenance live in [`docs/research/aider-research-lessons-2026-12-09.md`](research/aider-research-lessons-2026-12-09.md).

| Study / Branch (`pavlosuperhero/aider`) | Pinned Commit / Run ID | Headline Outcome (`OFF` separated) | Key Empirical Takeaway |
|---|---|---|---|
| Applicability Diagnostic (`research/gemini-experience-applicability-diagnostic`) | `fc86c167` (`6827a659..fc86c167`) | **`OFF` `2/2` PASS** (`6/6` across all arms — `CEILING`, `0` homonym FP, `0` harm) | Single-file/two-read refutable tasks saturate Hydrogen Medium; added immutable offline structural audit v2 + 5 false-PASS regression vectors (`AUDIT_V2.md`). |
| Real Engineering V3 (`research/gold-real-engineering-v3`) | `57f324f8` (`run-2026-12-08-v3-01`) | Stage A `OFF`: `T1` `1/2` (`CAL-T1-02` reproduced `R-019`), `T2` `2/2` ceiling; Stage B: `A_OFF` `2/2`, `B_GOLD_EPISODES` `2/2`, `C_GOLD_EVIDENCE` `1/2` frozen (`2/2` dual-interface rescore) | No incremental utility of extended evidence (`Arm C`) over compact episodes (`Arm B`) or `OFF` on Hydrogen Medium; exposed `_FakeFinder` dual-protocol evaluator requirement (`STGB-03`). |
| Decision-Time Memory Pilot (`research/decision-time-memory-pilot`) | `7475706e` (`run-2026-12-08-dtmp-01`) | **`OFF` `4/4` PASS** (`12/12` across all arms — `CEILING`, `0` recurrence, `0` gate errors) | Mandatory Turn 1 inspection of post-fix `aider/local_callers.py` (`880ccc8f`) is a supported hypothesis (not isolated proven cause) for the ceiling. |
| Decision-Time Memory V2.1 + `R-017` Audit (`research/decision-time-memory-v2`) | `ebe1f0b5` (`run-2026-12-09-dtm-v2-01` + `r017-audit-2026-12-09`) | **Not ceiling:** Phase B `OFF` (`8` pre-fix runs) scored `8/8` hidden-pass but **`4/8` (`50%`) final acceptance** (`8/8` zero Turn 1 diagnosis); `T-C2` (`REDISCOVERY=13,10`) & `T-C4` (`8,4`) qualified. Phase F **incomplete** (`11/12` in `TIMING_RESULTS.jsonl`; `TIM-06` `IN_PROGRESS` after 120s eval timeout → `INCONCLUSIVE_PROTOCOL` on `T-C2` blk 1; Block 2 `TIM-11`/`TIM-12` HTTP 429). On `T-C4`: Block 1 observed acceptance `RESCUE` (`EARLY`/`EVENT` `PASS` vs `OFF` `FAIL` premature stop), while cross-block (non-paired) `TIM-09` `OFF` (blk 2: `152k` tok, `32` tools, `189s`, `0` repairs) used fewer resources than blk 1 `EVENT` (`173k`, `35`, `222s`, `1` repair) and `EARLY` (`233k`, `38`, `213s`). | **`HOLD`** on further Gemini 4 Hydrogen Medium activation trials. Contrasts with positive local `Qwen 3.6 35B-A3B` seeded-Facts lift (**`6/15 → 12/15`**, `d8bedb1`, `0/6` stale attachments). **Owner decision (2026-12-09):** all subsequent experimental workers use local Qwen (after DAEDAL #18), with no automatic return to Gemini. |

---

## Phase 8 — Workflow friction and candidate delivery (December 2026)

- [Trial 01 (#12)](https://github.com/pavlosuperhero/reasoning-bank-skill/issues/12): both arms passed 23/23 blind functional checks; memory incurred 25 CLI calls, 45 vs 22 turns, +70.5% reported total tokens and +44.4% elapsed time. The qualitative rubric difference was confounded by a host permission timeout. Actual billed cost was unavailable. These are owner-reported results, not independently reproduced from the original raw artifacts.
- [PR #18](https://github.com/pavlosuperhero/reasoning-bank-skill/pull/18) and [PR #19](https://github.com/pavlosuperhero/reasoning-bank-skill/pull/19) merged by [c7140a2](https://github.com/pavlosuperhero/reasoning-bank-skill/commit/c7140a2580c5c3422b73681f4479e76ef583ac4d): schema 3 candidate previews and reviewed retrieval paths separate candidate navigation from evidence authority. Existing schema and governance boundaries remain in force.

### DAEDAL diagnostics — December 8

External evidence, kept in the downstream repository rather than copied here:

- [Applicability diagnostic, immutable artifacts](https://github.com/pavlosuperhero/aider/tree/215f18b74d3ce8de34141d1a7cfc488a1edd12c1/trial-results/gemini-experience-applicability-diagnostic): six Hydrogen decision-only sessions passed the frozen scope oracle. All three arms passed both scenarios. The task specification overlapped with the applicability lesson, limiting sensitivity. No coding outcome was measured. Offline retrieval replay used a different memory snapshot and schema-2 installed runtime; R-022 exclusion, path-anchor effects and budget competition were observed, but exact cutoff versus cap attribution requires pinned engine reproduction. R-015's compact record omitted reported negative same-name precision/wrong-target findings. The Haiku GOLD tool-call difference was attributed to batching and a no-op edit, not verified avoided rediscovery.
- [Offline audit v2](https://github.com/pavlosuperhero/aider/commit/fc86c1677f2ccea3e9d4ea524ce0f86b758cb826): owner-executed 8/8 regression tests, 32/32 manifest entries verified, 6/6 structural rescores pass. Structural evaluation does not certify semantic evidence; historical isolation was not enforced and rediscovery was not measured.

### DAEDAL real engineering trial V3 — December 8

[Commit-pinned report](https://github.com/pavlosuperhero/aider/blob/57f324f8527f8a36dd2fbefbfac62301a0947dfc/trial-results/gold-real-engineering-v3/run-2026-12-08-v3-01/REPORT.md) · [separate post-hoc rescore](https://github.com/pavlosuperhero/aider/blob/57f324f8527f8a36dd2fbefbfac62301a0947dfc/trial-results/gold-real-engineering-v3/run-2026-12-08-v3-01/POSTHOC_RESCORE.json)

Ten Hydrogen Medium coding sessions on pinned DAEDAL base `880ccc8f`; GRACE runtime disabled in all arms. Four OFF calibration sessions and six Stage B implementation sessions. Reported Seatbelt isolation preflight: 13/13. T1 (EditScopeResolver slice) qualified after one of two OFF runs repeated the R-019 zero-excerpt INCOMPLETE/NO_EVIDENCE failure. T2 (session working memory) passed 2/2 OFF and was not selected.

| Stage B metric (2 runs per arm) | OFF | Compact Episodes | Episodes + evidence |
|---|---:|---:|---:|
| Frozen acceptance | 2/2 | 2/2 | 1/2 |
| Separate post-hoc acceptance | 2/2 | 2/2 | 2/2 |
| R-019 recurrence | 0/2 | 0/2 | 0/2 |
| Reported input + output tokens (sum) | 366,678 | 287,601 | 337,312 |
| Tool calls (sum) | 69 | 68 | 71 |
| Worker wall seconds (sum) | 392.70 | 410.82 | 414.20 |

The expanded-evidence frozen failure involved an evaluator fake implementing `discover_callers` rather than the specified `CallerFinder.find_callers` interface. The separate dual-interface rescore is not a replacement for frozen verdicts. The OFF calibration recurrence establishes a concrete failure opportunity, not a demonstrated memory rescue. No statistically defensible coding-correctness lift or net cost saving follows. Rediscovery and complete orchestrator usage were unavailable. All figures are from the published research artifacts; this documentation change does not rerun their evaluators.

## Current release direction

See [Release Status & Roadmap](RELEASE_STATUS.md) and [completion gate #20](https://github.com/pavlosuperhero/reasoning-bank-skill/issues/20). Preserve the historical integration-prototype verdict; focus on reproducible reliability fixes, safe delivery, low overhead and #14 bootstrap. Further DAEDAL coding trials and Release 2/3 expansion are deferred from this release.


## Phase 9 — Release 1 stabilization (December 8, 2026)

[PR #21](https://github.com/pavlosuperhero/reasoning-bank-skill/pull/21) merged at [bdb70ae](https://github.com/pavlosuperhero/reasoning-bank-skill/commit/bdb70ae655dde5d7d5ee43d561685d6ecbf0a0f3). See the [stabilization report](release_1/RELEASE_1_STABILIZATION_REPORT.md), [frozen calibration](../evaluation/release_1_calibration/manifest.json) and [v0.2.0 release notes](../CHANGELOG.md). Candidate recall 21/21 and admission precision/recall 9/9 were reported on the small oracle-supplied controlled partition before final bootstrap fixes; this is not downstream coding lift. Final PR regression component counts sum to 280 passing checks including the seven blind-packet checks, with one intentional skip. No new independent holdout or inference was run. Bootstrap remains experimental. Release 2 research #22 examines decision-time activation independently of this release.
