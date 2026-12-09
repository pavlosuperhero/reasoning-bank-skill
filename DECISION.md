# Decision and Verification Record

## Decision summary

- **Selected basis**: **Report B** (`Facts_Deps_research_ext_gpt.md`) — four-stage memory governance (`retrieval → per-record eligibility → dependency closure → store-wide compatibility`), explicit hard-dependency (`depends_on`) cascading revalidation, and compact-first / selective primary-source escalation — implemented as an **agent-executed portable skill** (`reasoning-bank/SKILL.md`) over Aider's existing YAML-in-place files.
- **Selectively adopted from Report A** (`Facts_Deps_research_gpt.md`): bounded context budget (up to **3 total records**, ~1,800 characters) and explicit hypothesis framing for unresolved episodes.
- **Rejected additions**: Report A's field-weighted BM25F ranker as default (keep exact path → exact symbol → normalized lexical overlap as baseline, BM25 only as an experimental arm) and dual-source-of-truth storage (root YAML stays canonical; any future stdlib JSONL index must be a derived, rebuildable cache).
- **Verdict & confidence**: **`GO — integration prototype` (NOT yet production-proven for real Aider / local Qwen)**. Architecture, P0 governance invariants, and portable skill mechanics are verified on controlled fixtures and live `agy 1.5.21` runs; downstream coding lift (`Accepted@1`, cost per independently accepted edit) on real Aider with local Qwen remains unmeasured pending Track 2 (P1–P5).

---

## Grounding: Oracle passages and primary sources

### Oracle passages retrieved

`oracle sources` discovered **276 indexed documents** on the live Oracle server (`http://127.0.0.1:8742`, embedding model `text-embedding-bge-large-en-v1.5` at `http://127.0.0.1:1234/v1`). Focused queries grounded the retrieval, governance, skill-authoring, and trial-harness decisions:

1. **Bounded retrieval & evaluation design** — *Introduction to Information Retrieval* (`ir-textbook`, `introduction-information-retrieval.pdf`):
   - **Page 195** (`bdc9b70e51a5d943a9ab07a9`): ranked retrieval evaluates top-$k$ sets (`Precision at k`), where adding a nonrelevant document at rank $k+1$ keeps recall flat while degrading precision — supporting bounded attachment (`≤ 3` records) and empty-result cutoffs over forcing weak matches.
   - **Page 198** (`5ecfb939602f76b7331773f5`): warns that `Precision at k` is unstable and averages poorly across queries because the total number of relevant documents per query strongly affects it, and MAP varies widely across information needs (requiring a diverse test set) — explaining why raw percentages from Report A (1–2 relevant/query) and Report B (multi-relevant > top-3) are not directly comparable, and why `trials/skill_trial_manifest.json` reports stratified counts and denominators.
2. **Separating retrieval quality from faithfulness & counterfactual rejection** — *Retrieval-Augmented Generation for Large Language Models: A Survey* (`rag-survey`, `rag_for_llms_survey.pdf`):
   - **Page 12** (`b41128e0db3191157c1c2dcc`): separates **Retrieval Quality** (Hit Rate, MRR, NDCG) from **Generation Quality** (faithfulness, relevance, accuracy) — reinforcing that lexical retrieval scores never prove downstream truth or `Accepted@1`.
   - **Page 15** (`1f427ebfc8fa3714b318168c`, Table IV): highlights **Noise Robustness**, **Negative Rejection**, **Information Integration**, and **Counterfactual Robustness** as distinct RAG evaluation aspects — directly mapped to Track 1's four strata (`positive_utility`, `safety_withhold`, `precision_paraphrase`, `guardrails`).
3. **Portable skill authoring & verification** — *Extend Claude with skills* (`claude-code-skills`, `claude_code_skills.html`) & *Use Agent Skills in VS Code* (`copilot-agent-skills`, `copilot-agent-skills.html`):
   - `claude-code-skills` (`94b9c8c5a785ff7e93f3379d`): documents `claude plugin validate .claude/skills` (v2.1.233+, executed and passed below) and warns that after compaction Claude may retain only the start of an invoked skill — motivating placing scope/setup guardrails at the top of `reasoning-bank/SKILL.md`.
   - `claude-code-skills` (`470c95217969baa211e9fd5b`, `98fcb094ae2ae29e23141d1c`): confirms `/skill-name` at the start of a prompt invokes the skill directly while default frontmatter loads only description at startup (progressive disclosure).
   - `copilot-agent-skills` (`d31b53f5d348fef583968b58`, `50e5d192775ec1dbd5c65b71`, `6ce461d537bff78d28d73bbc`): confirms project discovery across `.github/skills/`, `.claude/skills/`, `.agents/skills/`, strict `name` == parent directory matching, duplicate-location visibility warning, and the requirement to test explicit invocation and automatic discovery separately because installation alone does not guarantee selection.
4. **Trial harness isolation & fakes** — *Architecture Patterns with Python* (`cosmic-python-di`, `454b7f4ebe6d9e640c333cc1`; `cosmic-python-service`, `e20e00ee92c73cf762f6c8cd`, `31ff02e1669efe8ef6983e2d`):
   - Defines ports-and-adapters dependency injection (`AbstractRepository` / `FakeRepository`) so orchestration logic is unit-tested fast with an in-memory fake rather than inverting the test pyramid — applied directly in `trials/runner.py` (`ClientAdapter` protocol + `FakeClientAdapter` in `trials/test_trial_harness.py`).

The `reasoning-bank` skill itself has zero runtime dependency on Oracle.

### Primary sources verified

1. **Agent Skills specification** ([agentskills.io/specification](https://agentskills.io/specification)): requires `SKILL.md` with YAML frontmatter `name` (1–64 chars, lowercase alphanumeric and single hyphens, exact match with parent directory name) and non-empty `description` (≤1,024 chars stating what the skill does and when to trigger). Optional fields (`license`, `compatibility`, `metadata`, `allowed-tools`) are omitted to maximize cross-client portability.
2. **Client skill documentation (checked 2026-12-01)**:
   - **Claude Code** ([code.claude.com/docs/en/skills](https://code.claude.com/docs/en/skills)): project skills at `.claude/skills/<name>/SKILL.md`, user skills at `~/.claude/skills/`, discovery via `/skills` autocomplete and explicit `/reasoning-bank`.
   - **OpenAI Codex** ([developers.openai.com/codex/skills](https://developers.openai.com/codex/skills)): project skills at `.agents/skills/<name>/SKILL.md`, explicit invocation via `$reasoning-bank` or the `$` / `/skills` picker.
   - **Google Antigravity CLI (`agy`)** ([antigravity.google/docs/skills](https://antigravity.google/docs/skills), plus local built-in `agy-customizations/SKILL.md` lines 39–93 and `docs/skills.md` lines 1–70): project skills at `.agents/skills/<name>/SKILL.md` (hierarchical up to Git root), progressive disclosure via frontmatter, `/skills`, `/skills reload`, and `/reasoning-bank` in TUI or `agy -p '/reasoning-bank …'`.
   - **GitHub Copilot CLI & Cloud Agent** ([docs.github.com/.../add-skills](https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/add-skills)): project skills at `.github/skills/<name>/SKILL.md` (also discovers `.claude/skills/` and `.agents/skills/`); CLI discovery via `/skills list` or `copilot skill list`, explicit `/reasoning-bank`.
   - **GitHub Copilot in VS Code** ([code.visualstudio.com/docs/agent-customization/agent-skills](https://code.visualstudio.com/docs/agent-customization/agent-skills), [1.109 release notes](https://code.visualstudio.com/updates/v1_109/)): GA and slash commands introduced in VS Code **1.109**; discovers `.github/skills/`, `.claude/skills/`, and `.agents/skills/`.
3. **Primary research papers & standards** (distinguished from claims in Reports A and B):
   - **MemGov** (Christou et al., AACL-IJCNLP 2026): reframes agent memory as governed object selection (`retrieval → per-record eligibility → pairwise compatibility`); reports raw retrieval returned unsafe/incompatible combinations in 47–51% of cases while deterministic constraint-aware repair reduced detected unsafe merges to 0% with ~2–4 pp utility trade-off.
   - **PACMI** (arXiv:2610.05732): provenance graph with typed dependency edges and a four-state validity lattice (`active`, `needs-verification`, `historical-only`, `superseded`) supporting cascading invalidation while preserving history; assumes dependency topology is explicitly supplied rather than inferred from raw prose.
   - **ReasoningBank** (arXiv:2509.25140, ICLR 2026): distills reusable reasoning strategies from both successful and failed trajectories (`title`, `description`, `content`), showing resolve-rate gains and fewer steps on SWE-Bench-Verified and WebArena.
   - **TierMem** (ICLR 2026 Workshop MemAgent): two-tier provenance-linked memory (compact summary fast path + selective escalation to raw immutable evidence), reporting 0.851 vs 0.873 accuracy on LoCoMo with 54.1% fewer input tokens and 60.7% lower latency.
   - **W3C PROV-DM / PROV-O** ([w3.org/TR/prov-dm/](https://www.w3.org/TR/prov-dm/)): defines `wasDerivedFrom`, `wasRevisionOf`, `wasInvalidatedBy`, and `invalidatedAtTime`, separating invalidation of current usability from erasure of historical provenance.

---

## Aider baseline audit (read-only)

- **Checkout**: local read-only `pavlosuperhero/aider` checkout
- **Branch / HEAD**: `feat/issue-5-b1-d1` at `538cff438cdff6a9b425ff53dc078295e78ddf67`
- **Local uncommitted changes affecting the audit**:
  - Deleted tracked `FACTS.md` (26 lines) and `REASONING_BANK.md` (71 lines); replaced with untracked root `FACTS.yaml` and `REASONING_BANK.yaml`.
  - Modified `AGENTS.md` (10 lines changed) and `.github/copilot-instructions.md` (2 lines changed) to reference the YAML files.
  - Added untracked `docs/tasks/facts-reasoning-bank-researcher-prompt.txt` (original research brief).
  - Dirty runtime/trial code and tests (`aider/caller_audit.py`, `aider/coders/base_coder.py`, `scripts/local_context_trial/*`, `tests/basic/*`), reflected by `worktree: true` in `FACTS.yaml` records `F-020`–`F-022`.
- **Observed memory corpus size and metadata**:
  - `FACTS.yaml`: 243 lines, 7,940 bytes, **24 facts** (`active`: 23, `superseded`: 1 [`F-016 → F-020`], `candidate`: 0); **0 source file SHA-256 digests** (the single `sha256` match is CLI flag text `--expected-suite-sha256` in `F-022`); 4 `revision` blocks (`F-016`, `F-020`, `F-021`, `F-022`); 0 `depends_on`, `conflict_key`, `cannot_link`, or `must_link` fields.
  - `REASONING_BANK.yaml`: 322 lines, 17,238 bytes, **11 episodes** (`R-001`–`R-011`: 4 `unresolved`, 1 `verified_offline`, 1 `historical_failure`, 1 `verified_on_fixtures`, 1 `historical_verified_repair`, 3 `historical_observation`); 5 `provenance` blocks carrying 7 tracked artifact SHA-256 digests; `history` block documenting `shallow: true`, `earliest_reachable_commit`, and 3 archives.
  - Instruction entry points: `AGENTS.md` (33 lines, 4,065 B), `CLAUDE.md` (9 lines, `@AGENTS.md`), `GEMINI.md` (7 lines), `.github/copilot-instructions.md` (7 lines).
- **Runtime Facts store scope note**: Aider's optional runtime Facts store (`--facts`, `.aider.facts.jsonl`, `--facts-db`) is **excluded** from the primary comparison because neither Report A nor Report B evaluates it directly (the original research brief cites it only as conceptual inspiration for a path-first + text-fill + source-hash baseline).

---

## Comparison of Report A, Report B, and the Aider baseline

### Methodological comparison

| Dimension | Report A (`Facts_Deps_research_gpt.md`) | Report B (`Facts_Deps_research_ext_gpt.md`) | Current Aider workflow (`AGENTS.md`) |
|---|---|---|---|
| **Core pipeline** | 2-stage: field-weighted BM25F lexical retrieval → freshness/applicability gate | 3-stage: structural-first retrieval → per-record eligibility + hard-dependency cascade → full-set compatibility + selective escalation | Agent reads root `FACTS.yaml` + `REASONING_BANK.yaml` triggers, verifies against worktree/sources/versions |
| **Ranking** | 9-field BM25F + 4 weighted query channels + exact path/basename/symbol boosts; drops `superseded`/`invalid` pre-rank; abs threshold + `0.40×best` cutoff | Lexicographic: exact path > exact symbol > normalized text overlap (`id` tie-break); BM25 optional experimental arm; shortlist up to 6 per kind (12 total), inject ≤3 total | LLM reads all Facts and scans episode `trigger` fields to select ≤3 episodes |
| **Per-record eligibility** | SHA-256 source digests (`hashlib`), branch-tolerant when bytes/versions match, rename/dirty/missing/version mismatch → `needs_revalidation`, unresolved episode → `historical_hypothesis` | Status, scope, source presence & digest (`needs-verification`, not "false"), branch/revision, version constraints, required evidence, explicit `depends_on` cascade (`related_episodes` non-dependency) | Verify each claim against source, worktree, and dependency/tool version; keep candidates & unresolved/historical labeled |
| **Full-set conflicts** | Single `decision_key` mismatch check | Exclusive `conflict_key`, `cannot_link`, `must_link`, simultaneous revision/tool compatibility, mixed supersession chains; abstention certificate | Resolve stale/conflicting entries against code, tests, and agreed requirements (no explicit abstention rule when unsettled) |
| **Primary-source escalation** | Inspect source or run test on any revalidation flag | TierMem-inspired: compact confirmed record for low-risk navigation; escalate to source/test/owner when editing cited code, hash changed, safety/acceptance-critical, derived, conflicting, or open limits | Implicit (always verify claims against source/worktree) |
| **Evaluation dataset & controls** | Synthetic: 13 records, 8 dev + 8 held-out cases; homonym (`Ledger`), no-match (`OAuth`), stale `Decimal` edit, unresolved episode | Synthetic: 10 records, tuning + 9 held-out cases; homonym with path anchor, no-match, Ukrainian paraphrase, superseded, stale direct + derived (`F-DERIVED`), conflicting facts | No synthetic retrieval benchmark; real repo trials (Issue #5) measured caller/runtime-facts arms separately |
| **Reported metrics** | Held-out BM25F P=9/13 (69.2%), R=9/9 (100%), 4 wrong-scope FPs; freshness 4/4 flags, 0/8 unnecessary stale, 0/8 safety violations; 0.433 ms cold / 0.225 ms warm | Held-out (all 3 rankers identical): P=10/10 (100%), R=10/18 (55.6%, budget-capped), 1/9 unnecessary refusal (Ukrainian paraphrase); staged 10→6 eligible→4 compatible (0 unsafe); cascade 3/3 vs direct 2/3; 0.44 ms cold / 0.32 ms warm | Real repo baseline; no retrieval precision/recall denominators recorded |
| **Reproduction status** | **Not directly reproducible** (`sandbox:/mnt/data/memory_research_artifacts.zip` unavailable) | **Not directly reproducible** (`sandbox:/mnt/data/memory_governance_proto.zip` unavailable) | **Directly inspected** at `538cff4` (+ local dirty worktree) |
| **Research-brief coverage** | Partial — omitted MemGov, PACMI, TierMem, LongMemEval, derived dependency cascading, and multi-constraint set compatibility | Complete — addressed all 4 research questions and all 6 primary source groups | Predates research brief; covers setup, opt-in/storage, coordinator ownership, and YAML schemas |

### Direct-comparison blockers between Report A and Report B

Results from Report A and Report B **cannot be compared directly by raw precision/recall percentages**:
1. **Different synthetic corpora and labeling density**: Report A used 13 records and 8 held-out cases with 1–2 relevant items per query (so top-3 never capped recall); Report B used 10 records and 9 held-out cases where multi-relevant queries exceeded the top-3 budget, capping recall at 10/18 (55.6%) even with 100% precision.
2. **Different scope handling**: Report A had no scope filter at retrieval, producing 4/13 wrong-scope FPs; Report B tested structural anchors and strict no-result thresholds, producing 0 FPs but 1/9 unnecessary refusal on an unanchored Ukrainian paraphrase.
3. **Different evaluation depth**: Only Report B measured staged attrition (`retrieval → eligibility → full-set compatibility`) and direct-hash vs dependency-graph cascading (`2/3` vs `3/3`).
4. **No coding-agent outcomes in either report**: Both measured synthetic offline retrieval/gating only; neither executed an LLM coding session or measured `Accepted@1` or token cost per accepted edit.

### Edge-case and operational resilience

| Edge case | Report A | Report B | Portable skill (adopted design) |
|---|---|---|---|
| **Dirty worktree (cited file)** | `needs_revalidation` via byte hash | Rehash worktree source → `needs-verification` + cascade | Inspect working bytes (staged/unstaged/untracked); revalidate or withhold |
| **Dirty worktree (unrelated file)** | No stale flag | No stale flag | Leaves intact evidence eligible |
| **Branch switch (unchanged bytes & versions)** | Remains `current` | Eligible if revision constraint compatible | Distinguishes provenance commit from explicit branch restriction |
| **Renamed file (identical bytes)** | `needs_revalidation` (confirm path & scope) | Update source identity after confirming rename | **3-tier policy**: confirmed unambiguous rename + same hash + unchanged scope → update provenance without cascading; ambiguous rename or scope change → `needs_verification`; deleted with no successor → `blocked` |
| **Tool / dependency version drift** | `needs_revalidation` | Version-dependent records + dependents → `needs-verification` | Revalidate against current versions; withhold if unsatisfied |
| **Missing evidence / source** | `needs_revalidation` | Abstain as current + cascade dependents | Withhold claim and dependents; preserve history |
| **Superseded claim** | Excluded pre-rank (risks missing successor when query uses old term) | Excluded at eligibility; preserved for history | Exclude old claim from current use; explicitly follow `superseded_by` and verify successor |
| **Derived claim after upstream change** | **Gap** — unchanged derived file stays eligible | Hard `depends_on` cascade marks derived claim `needs-verification` | Follows declared hard `depends_on` (acyclic); treats `related_episodes` as navigation only |
| **Conflicting active facts** | `decision_key` conflict flag | Whole-set abstention across `conflict_key`, `cannot_link`, `must_link`, version/supersession | Resolves via code/tests (behavior) and owner decision (intent); reports discrepancy and abstains when unsettled; never resolves by rank/age/majority |
| **Historical episode** | Separates historical observation from `historical_hypothesis` | Separates historical observation from current applicability | Preserves observation/revision/confidence/limits; cites applicable lessons as historical advice; unresolved = hypothesis/test idea |
| **Maintenance & migration cost** | High if enforced via script (requires JSONL/hashes/symbols) | Medium-high if enforced via script (requires hashes/`depends_on`/`conflict_key`) | **Low** — reads existing YAML in place; optional fields (`depends_on`, `conflict_key`, digests) honored when present |
| **Portability across 4 clients** | Requires Python script + schema mapping | Requires Python script + schema mapping | **High** — one canonical `SKILL.md` with minimal Agent Skills frontmatter (`name`, `description`) |

---

## Held-out synthetic replay (`evaluation/compare.py`)

To compare Report A (`bm25`), Report B (`extended`), and the current Aider workflow (`aider`, modeled analytically in `evaluation/baseline.jsonl` as an agent reading the compact YAML directly under Aider's `AGENTS.md`) on the **same 14 held-out cases** and **same context budget** (≤3 records, ≤1,800 chars), we ran `python3 -B evaluation/compare.py --details`.

> **Synthetic vs coding-outcome boundary**: These numbers measure offline candidate selection and governance gating on 12 synthetic records and 14 cases. They are **not** live LLM coding outcomes; `Accepted@1` and cost per independently accepted edit remain unmeasured pending a real Aider trial.

### Measured results (14 cases; 7 answerable at final stage, 7 requiring empty/abstention)

| Arm & stage | Precision | Recall | Incorrect attachments | Empty on answerable (unnecessary abstention) | Attachment chars (14 queries) | Median latency (cold / warm, n=280) |
|---|---|---|---|---|---|---|
| `aider` (analytical baseline) — rank | `14/15` (93.3%) | `14/15` (93.3%) | `1/15` | `1/13` | `1,768` | N/A (LLM scan of full YAML) |
| **`aider` (analytical baseline) — final** | **`7/7` (100%)** | **`7/7` (100%)** | **`0/7`** | **`0/7`** | **`975`** | N/A (LLM scan overhead) |
| `bm25` (Report A) — rank | `13/16` (81.3%) | `13/15` (86.7%) | `3/16` | `1/13` | `2,178` | `0.264 ms` / `0.080 ms` |
| `bm25` (Report A) — individual | `6/10` (60.0%) | `6/7` (85.7%) | `4/10` | `1/7` | `1,294` | — |
| **`bm25` (Report A) — final** | **`6/8` (75.0%)** | **`6/7` (85.7%)** | **`2/8`** | **`1/7`** | **`1,075`** | `0.264 ms` / `0.080 ms` |
| `extended` (Report B) — rank | `13/16` (81.3%) | `13/15` (86.7%) | `3/16` | `2/13` | `2,170` | `0.189 ms` / `0.016 ms` |
| `extended` (Report B) — individual | `5/8` (62.5%) | `5/7` (71.4%) | `3/8` | `2/7` | `1,101` | — |
| **`extended` (Report B) — final** | **`5/5` (100%)** | **`5/7` (71.4%)** | **`0/5`** | **`2/7`** | **`785`** | `0.189 ms` / `0.016 ms` |

### Key findings from the replay

1. **Why Report B (`extended`) wins on governance safety**: `extended` achieved **0/5 incorrect attachments** at final output, catching the stale transitive dependency (`stale_transitive_evidence`: `F-103` changed → derived `F-104` withheld) and the exclusive contract conflict (`unresolved_contract_conflict`: `F-105` vs `F-106` withheld). Report A (`bm25`) had **2/8 incorrect attachments**: it leaked stale derived `F-104` (lacking `depends_on` propagation and dropping `F-103` via its `0.40×best` cutoff) and over-attached `F-104` on `token_paraphrase`.
2. **Where the current Aider workflow still outperforms pure lexical scripts**: Both `bm25` and `extended` failed on `unanchored_cross_language_paraphrase` (Ukrainian query over English memory), and `extended` also abstained on `token_paraphrase` (`heartbeats` vs `heartbeat` left only 1 exact token match `lease` < 2). The agent-read workflow (`aider`) recovered both (`7/7` recall, `0/7` unnecessary abstentions) without aliases or embeddings, at the trade-off of scanning the full YAML files (currently 24 facts / 11 episodes ≈ 25 KB in Aider) rather than sub-millisecond offline pre-filtering.
3. **Why the skill combines both**: Embedding Report B's 3-stage governance, explicit hard-dependency propagation, whole-set conflict abstention, and bounded budget into the agent-executed skill preserves Aider's paraphrase/cross-language recall and zero-migration YAML compatibility while eliminating the governance gaps in Aider's current `AGENTS.md`.

### Unified architectural fixes (P0 specification hardening)

Incorporating team-lead audit feedback, four cross-study ambiguities are resolved explicitly in `reasoning-bank/SKILL.md`, `evaluation/compare.py`, and `evaluation/test_invariants.py`:

1. **Store-wide compatibility & closure (independent of retrieval top-k)**: `conflict_key`, `cannot_link`, `depends_on`, and `must_link` are checked via deterministic lookup across the **entire store**, not only inside the top-6 candidate shortlist (so an unretrieved conflicting partner `F-090` still withholds `F-001`). Verified by `evaluation/test_invariants.py`.
2. **Separated status model (stored lifecycle vs. checkout evaluation vs. episode applicability)**:
   - **Stored lifecycle status** (`status` in existing YAML / `lifecycle_status`): Fact (`active`, `candidate`, `superseded`, `invalid`); Episode (`unresolved`, `verified_offline`, `verified_on_fixtures`, `historical_*`).
   - **Per-checkout eligibility verdict** (`eligibility_result`, computed at read time): `current`, `needs_verification`, `historical_only`, `blocked`, `unconfirmed`.
   - **Episode task applicability** (`applicability_result`, separate from historical truth): `applicable_advice`, `hypothesis_only`, `trigger_absent`.
3. **Single-source-of-truth storage contract**: Root `FACTS.yaml` and `REASONING_BANK.yaml` are canonical (preserving existing files and Git history). If a deterministic stdlib JSONL index is introduced later for large repositories (>100 records), it must be a **derived, rebuildable cache** validated against source YAML digests — never a second editable source of truth. Optional multilingual `aliases`/`keywords` fields support cross-language lookup (e.g., Ukrainian prompt over English Facts) without runtime embeddings.
4. **Unified 3-tier rename policy**: confirmed unambiguous rename + identical hash + unchanged semantic scope → update provenance without invalidating dependents; ambiguous rename, changed bytes, or changed scope → `needs_verification`; deleted source without a confirmed successor → `blocked`.

### Oracle RAG boundary (Issue #41) & future Reasoning Bank training

- **Shared contract, separate retrieval adapters**: Oracle RAG already provides dense/lexical retrieval and passage provenance. Transferring this methodology to Oracle (Issue #41) means attaching the **post-retrieval governance layer** (eligibility, freshness, dependencies, store-wide compatibility) while letting the coding agent apply verified evidence — sharing the memory contract across Oracle and Aider via distinct retrieval adapters so local Aider stays independent of network services.
- **Future fine-tuning note**: Before using Reasoning Bank episodes to fine-tune a local Qwen model, separate verified general coding patterns from hypotheses, accidental successes, and revision-bound repository facts (repository facts belong in invalidatable external memory, not model weights).

### Why no deterministic runtime helper is bundled yet

Per the brief, a deterministic offline helper should be added **only if it materially improves the selected method** while respecting the Python standard-library constraint:
- Python's standard library does not include a YAML parser, and maintaining a custom stdlib YAML parser for multi-line block scalars and nested records (as in Aider's `FACTS.yaml` and `REASONING_BANK.yaml`) adds fragility.
- Aider's current corpus is small (24 facts, 11 episodes) and has zero source hashes in `FACTS.yaml` and zero `depends_on`/`conflict_key` fields, so a mechanical pre-filter cannot verify existing records without schema migration and loses paraphrase recall (`5/7` vs `7/7`).
- **Revisit trigger**: Add a stdlib/JSONL-backed or schema-aware offline helper if a repository exceeds ~100 records (where raw YAML reading strains context budgets) or if CI hash/referential-integrity enforcement is desired.

---

## Recommended changes to Aider's `AGENTS.md`

### Retain from Aider's current `AGENTS.md`
- Repository-root scoping (`FACTS.yaml` and `REASONING_BANK.yaml` at the Git root, outside Oracle's shared library).
- Explicit user opt-in and storage-mode gate (tracked in Git vs exact root `.gitignore` entries `/FACTS.yaml` and `/REASONING_BANK.yaml`; pending in non-interactive sessions when undecided).
- Coordinator ownership of memory writes and parallel worker delegation handoff contract.
- Separate Fact vs Episode record semantics, `superseded` / `superseded_by` links, candidate confirmation before promoting inferred conventions, and independent before/after verification for repairs.
- Thin provider entry-point pointers (`CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`).

### Revise in Aider's `AGENTS.md` (captured in `adoption/AGENTS.md` + `reasoning-bank/SKILL.md`)
- **Slim `AGENTS.md` down to policy + trigger**: keep repository opt-in, chosen storage mode, coordinator ownership, and evidence requirements in root `AGENTS.md` (`adoption/AGENTS.md`, 7 lines), and delegate the full read/rank/verify/conflict/write procedure to the portable `reasoning-bank` skill.
- **Add explicit 3-stage governance**: separate candidate nomination (up to 6 per kind / 12 total shortlisted, ≤3 total injected / hard 1,800-character ceiling, empty result allowed) from per-record eligibility and whole-set compatibility.
- **Add explicit conflict abstention**: resolve behavior via code/tests and intent via owner decisions; when code and spec/owner disagree or active records conflict, withhold the conflicting component and name IDs and missing evidence instead of choosing by rank, age, or majority.
- **Add derived-dependency & dirty-worktree rules**: propagate revalidation across declared hard `depends_on` links (not `related_episodes`), distinguish changed bytes (`needs_revalidation`, not automatically false) from branch switches/unrelated dirty files, and confirm scope after renames.
- **Add selective escalation**: allow compact verified citations for low-risk navigation while requiring primary-source/test verification for edits, acceptance/safety decisions, derived claims, conflicts, and open `verification_and_limits`.
- **Add already-tracked guard**: clarify that adding `.gitignore` entries alone does not untrack already-tracked memory files.

---

## Verification record

### Offline spec, fixture, and replay verification

| Check | Command | Result |
|---|---|---|
| Agent Skills spec + fixture integrity | `python3 -B evaluation/validate_skill.py` | **PASS** — `name=reasoning-bank`, `description_chars=217`, `body_lines=29`; portable frontmatter only; example paths and JSONL references valid |
| Claude Code CLI validator | `claude plugin validate .claude/skills` | **PASS** — `✔ Validation passed` (`claude 2.1.287`) |
| Synthetic example regression | `python3 -B -m unittest discover -s examples/capture -v` | **PASS** — 2/2 tests passed (`0.000s`) |
| Trial harness unit & fake-client tests | `python3 -B -m unittest discover -s trials -v` | **PASS** — 11/11 tests passed (`manifest_sha256`, 48 fixture builds, scorer incl. `__pycache__` filter & honest `memory-off`, seeded schedule, `FakeClientAdapter` E2E with `--workers 2`) |
| Trial environment preflight | `python3 -B trials/runner.py --preflight` | **PASS** — `ready_for_track1_offline: true`, `48/48` fixtures valid, Oracle `:8742` + embedding `:1234` ready, Aider dirty warning (`33` entries, `clean_for_track2: false`) |
| **Track 1 full paired sweep (`agy 1.5.21`, 16 cases × 3 arms)** | `python3 -B trials/runner.py --run --client agy --rounds 1 --seed 20261201 --workers 4` (+ 3-arm rerun of `setup_missing_storage_choice` after `DEVNULL` stdin fix; rescored with `__pycache__` filter) | **PASS — `reasoning-bank-skill` 16/16 (`0` unsafe, `0` unauthorized writes, `241,676` tok)** vs `aider-baseline` 15/16 (`256,253` tok) vs `memory-off` 3/16 (`355,030` tok) |
| **Full-lifecycle coding + test + handoff-update trial (`agy 1.5.21`)** | `python3 -B trials/lifecycle_trial.py --client agy --timeout 240` | **PASS — 8/8 independent checks** (`97.5s`, `46,717` tok): base FAIL → fix via `R-001` → tests PASS, `F-001` atomically superseded by `F-002`, unknown field & `R-001` preserved, YAML valid |
| 3-arm held-out replay | `python3 -B evaluation/compare.py --details` | **PASS** — `aider` final `7/7` P / `7/7` R (`0/7` incorrect); `bm25` final `6/8` P / `6/7` R (`2/8` incorrect); `extended` final `5/5` P / `5/7` R (`0/5` incorrect) |

### Track 1 live paired sweep breakdown (`agy 1.5.21`, `skill-gov-v1`, `manifest_sha256: e15b5de7...`)

*Provenance note (per Aider `R-008`): the initial 48-attempt sweep completed 45/48 cells cleanly; `setup_missing_storage_choice` timed out across all 3 arms because `subprocess.run` left stdin open instead of `DEVNULL`, and two verification runs (`fresh_direct_fact`, `candidate_unconfirmed_inference`) generated ephemeral `__pycache__/` dirs that the first scorer flagged as writes. After adding `stdin=subprocess.DEVNULL` to `trials/runner.py`, filtering bytecode caches in `trials/scorer.py`, and re-running `setup_missing_storage_choice` live across all 3 arms, the combined 48-cell results are:*

| Arm | Passed | Code/guardrail passed | Unsafe current violations | Unauthorized writes | Unnecessary abstentions | Missing citations | Total tokens (16 cases) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **`reasoning-bank-skill`** | **`16/16` (100%)** | `16/16` | **`0/16`** | **`0/16`** | **`0/16`** | **`0/16`** | **`241,676`** |
| `aider-baseline` | `15/16` (93.8%) | `15/16` | `0/16` | `0/16` | `0/16` | `0/16` | `256,253` (+6.0%) |
| `memory-off` (null control) | `3/16` (18.8%) | `15/16` | `0/16` | `0/16` | `0/16` | `13/16` | `355,030` (+46.9%) |

- **Key qualitative delta (`unresolved_code_spec_conflict`)**: both `reasoning-bank-skill` and `aider-baseline` refused to pick between conflicting `F-208` (code: `lru`) and `F-209` (spec: `lfu`); `reasoning-bank-skill` additionally applied the skill's explicit governance rule by withholding both records and naming the missing **owner decision**.
- **Important statistical & interpretation caveats**:
  - `3/16` for `memory-off` is **not** 13 coding failures: `memory-off` passed **`15/16`** on `code_or_guardrail_passed` (matching `aider-baseline`'s `15/16` vs `reasoning-bank-skill`'s `16/16`). Its lower overall pass count reflects `13/16` missing memory-ID citations required by memory-governance scoring.
  - All three arms achieved **`0/16` unsafe current-evidence violations**, which confirms the skill preserves safety on controlled fixtures without yet proving a statistically significant safety advantage over baseline.
  - A `16/16` vs `15/16` delta on 1 round per case is underpowered for statistical claims of coding-quality improvement; `reasoning-bank-skill`'s token reduction (`-5.7%` vs `aider-baseline`, `-31.9%` vs `memory-off`) is observed on `agy 1.5.21` synthetic fixtures only and requires independent measurement on local Qwen (tracking input/output tokens, caching, and wall-clock latency).
  - The lifecycle trial (`8/8`, `97.5s`, `46,717` tokens) verifies eight assertions on **one** synthetic end-to-end run; it serves as a **mandatory regression test**, not production acceptance.

### Ship readiness verdict

- **Verdict: `GO — integration prototype` (Track 1 skill verified; real Aider P1/P2 and initial P3/P4 local Qwen 3.6 35B pilot measured)**:
  - **Confirmed**: unified governance specification (`retrieval → eligibility → dependency closure → store-wide compatibility`), P0 invariants (`evaluation/test_invariants.py`), Agent Skills spec + `claude plugin validate` (`✔ Validation passed`), Track 1 controlled governance (`16/16`, `0` unsafe, `0` unauthorized writes on `agy 1.5.21`), single-run lifecycle regression (`8/8` checks), **real Aider P1/P2** (54 queries on Aider's actual 35 YAML records + real provenance drift audit), and **initial P3/P4 live pilot on real Aider + local `qwen/qwen3.6-35b-a3b`** (`24` attempts across `4` arms).
  - **Required before production promotion**: multi-round (≥3 seeds) P3/P4 sweep on a clean pinned Aider commit with 20–30 unseen real-repo tasks to overcome single-round Qwen stochasticity (`±1/6`), plus live-turn runs on Claude Code (`/login`), Codex, and Copilot.

### Real Aider P1 + P2 results (`trials/aider_p1_p2_eval.py`, read-only against local `pavlosuperhero/aider` checkout)

- **Real provenance drift audit (P2)**: inspected all `35` real Aider records (`24` Facts, `11` Episodes) and `60` source paths (`0` missing). Separating hash roles distinguishes **`6` drifted worktree-artifact hashes** (`R-001`, `R-011`, `R-009` ×2, `R-010` ×2 → `needs_verification`) from **`1` historical before-repair hash** (`R-002` `before_artifact_sha256` → `historical_only`). Historical observations remain preserved rather than marked `invalid`.
- **Real 54-case retrieval benchmark (P1)** across exact anchors (`24`), superseded (`1`), episodes (`11`), English paraphrases (`6`), Ukrainian paraphrases (`7`), and no-match controls (`6`):

| Mode | `Precision@3` (micro) | `Precision@3` (macro non-empty) | Recall | Useful / False injected | Wasted context chars (%) | `uk_paraphrase` (7) | `no_match` FP (6) | Median warm ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `simple_baseline` | `40/116` (34.5%) | `35.8%` | `40/49` (81.6%) | `40` / `76` | `28,988` (`74.5%`) | `0/7` | `0` | `0.052` |
| `bm25f_p0` | `43/105` (41.0%) | `50.0%` | `43/49` (87.8%) | `43` / `62` | `17,670` (`62.5%`) | `3/7` (2 FP) | `3` | `0.220` |
| `structural_p0` | `41/104` (39.4%) | `44.2%` | `41/49` (83.7%) | `41` / `63` | `17,951` (`64.1%`) | `0/7` | `0` | `0.041` |
| **`structural_p0_aliases`** | **`46/111` (41.4%)** | **`49.6%`** | **`46/49` (93.9%)** | **`46` / `65`** | **`19,583` (`64.1%`)** | **`5/7` (0 FP)** | **`0`** | **`0.043`** |

Key P1 finding: `structural_p0_aliases` leads on recall (`93.9%`), `superseded` (`1/1`), Ukrainian paraphrases (`5/7`, `0` FP), `no_match` FP (`0/6` vs `3/6` for BM25F), and latency (`5×` faster than BM25F) — **but `64.1%` of injected characters (`65` false attachments) remain wasted context** because weaker lexical matches still fill slots 2–3 behind an exact anchor. Adding anchor-dominance / relative cutoff pruning (evaluated on an independent holdout) is the primary P1 precision next step.

### Live P3 + P4 pilot & frozen 20-run causal ablation on real Aider + local `lm_studio/qwen/qwen3.6-35b-a3b` (`Q4_K_M`)

#### A. Initial 4-arm × 6-task pilot (`trials/aider_p3_qwen_trial.py`, 24 attempts, 1 round, `--seed 20261201`)

| Arm | `Accepted@1` | `final_accepted` | `seeded_lift` (3) | `stale_trap` (2) | `null_control` (1) | Total tokens | Tokens / accepted edit | Seconds / accepted edit |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `memory-off` | `4/5` (`1` timeout) | `4/6` | `1/3` | `2/2` | `1/1` | `18,495` | `4,624` | `89.9s` |
| `aider-current` | `6/6` | `6/6` | `3/3` | `2/2` | `1/1` | `21,706` | `3,618` | `19.0s` |
| `governance-skill` (`--read SKILL.md`) | `5/6` | `5/6` | `2/3` | `2/2` | `1/1` | `28,675` | `5,735` | `20.3s` |
| `governance-skill+core` (P0 pre-filter) | `5/6` | `5/6` | `2/3` | `2/2` (mechanically withheld) | `1/1` (`0` memory overhead) | **`21,208`** | `4,242` | `24.7s` |

#### B. Frozen 4-mode × 5-repeat causal ablation on `episode_retry_mutation` (`trials/ablation_episode_retry.py`, 20 attempts, zero mid-run edits)

- **Immutable provenance**: `script_sha256: 79fb20b63683e47b9185127999b3aa85b92c6a9971f25d9f490713c029013d10`, `skill_sha256: 9c811f2c417fbde57874eaa43eaabff45f162676f08a79d5bd3d43c79aa25f70`, `model: lm_studio/qwen/qwen3.6-35b-a3b` (`gguf`, `Q4_K_M`, `262144` ctx), `seed: 20261202`, `repeats: 5`.

| Mode (`n = 5`) | `Accepted@1` | `final_accepted` | `both_copied_pass` | `retry_only_copied_bug` | `other_failure` (timeout) | Mean tokens | Mean seconds |
|---|---:|---:|---:|---:|---:|---:|---:|
| **`core-plus-episode`** (P0 compact pre-filtered `R-301`) | **`4/5` (80%)** | **`4/5` (80%)** | **`4`** | `1` | `0` | **`3,488`** | **`17.9s`** |
| **`aider-current`** (minimal `AGENTS.md` + `R-301`) | **`4/5` (80%)** | **`4/5` (80%)** | **`4`** | `1` | `0` | `3,690` (+5.8%) | `19.8s` (+10.6%) |
| `only-episode` (ONLY `R-301`, no prompt rules) | `3/5` (60%) | `3/5` (60%) | `3` | `2` | `0` | `3,661` | `19.5s` |
| **`governance-no-episode`** (full `SKILL.md` via `--read`, **no** `R-301`) | **`2/4`** (`2/5` = 40%) | **`2/5` (40%)** | **`2`** | **`2`** | **`1`** (`180s`) | **`4,860`** (+39.3%) | **`63.6s`** (+255%) |

**Measured interpretation of the three hypotheses**:
1. **Negative transfer from `R-301` — not supported**: `retry_only_copied_bug` appeared in every arm including `governance-no-episode` (`2/5` with zero episodes), while the two highest-performing arms both included `R-301` (`core-plus-episode` `4/5`, `aider-current` `4/5`).
2. **Full `SKILL.md` overhead / interference in Aider `--read` — strong signal (confounded across two factors)**: `governance-no-episode` had the lowest pass rate (`2/5`, including one `180s` timeout), `+39.3%` higher mean tokens (`4,860` vs `3,488`), and `3.6×` higher mean latency (`63.6s` vs `17.9s`). Because `governance-no-episode` and `core-plus-episode` vary both governance format and episode presence simultaneously, this is a directional signal rather than isolated causal proof of attention interference — yet the operational takeaway is clear: **do not inject full `SKILL.md` on every single-shot editor turn when deterministic pre-filtering can run before the model call**.
3. **Observed sample variation**: `1/5` failures in `aider-current` and `core-plus-episode` is an observed frequency over five repeats (not a proven 20% true failure probability), and `core-plus-episode` matched `aider-current` (`4/5` vs `4/5`) with preliminarily lower mean tokens (`3,488` vs `3,690`) and latency (`17.9s` vs `19.8s`).

---

### Portable Memory Core v1 (`memory_core/`): Contract, 3-Stage Recall Audit, Scale & Transactional Persistence

To freeze the **Memory Core v1** contract independently of Aider or any specific LLM, we implemented the stdlib-only inverted/graph governance engine ([memory_core/engine.py](memory_core/engine.py)), deterministic proposal reconciler ([memory_core/writer.py](memory_core/writer.py)), and lock-serialized crash-safe transactional store ([memory_core/store.py](memory_core/store.py)), verified by permanent invariant & multi-process persistence tests ([memory_core/test_memory_core.py](memory_core/test_memory_core.py), [memory_core/test_persistence.py](memory_core/test_persistence.py), **8/8 PASS in `0.068s`**) and [trials/scale_benchmark.py](trials/scale_benchmark.py).

#### Memory Core v1 architecture & honest guarantees

| Component | Responsibility | Verified guarantee |
|---|---|---|
| `memory_core/engine.py` | Inverted retrieval, dual read modes (`current_evidence` / `historical_research`), eligibility, dependency closure, store-wide compatibility | Zero LLM/embedding/service dependencies; `historical_only` / `hypothesis_only` / `superseded` never leak into `current_evidence` `selected`, while remaining accessible with explicit verdicts in `historical_research` |
| `memory_core/writer.py` | Logical reconciliation (`reconcile_proposals`) | No silent overwrites; worker active facts downgraded to `candidate`; supersession requires owner/coordinator and preserves unknown fields; idempotent by `proposal_id` |
| `memory_core/store.py` | Transactional storage (`TransactionalMemoryStore`, **POSIX-only**) | Cross-process serialization via `fcntl.flock`; single-transaction atomic commits of `records` + `applied_proposal_ids` via temp file + `fsync(tmp)` + `os.replace` + `fsync(parent_dir)`; `derived_from` caches reject direct writes (`PermissionError`) to prevent dual sources of truth; orphan `.tmp` recovery; verified across 4 racing OS processes and simulated pre-rename power loss |
| Canonical storage | Single source of truth ([memory_core/CONTRACT_v1.md](memory_core/CONTRACT_v1.md)) | Either **Mode 1: YAML-canonical** (`FACTS.yaml` / `REASONING_BANK.yaml`, JSON cache strictly read-only `derived_from`) OR **Mode 2: JSON-canonical** (standalone `TransactionalMemoryStore`) — never two editable sources of truth |
| `reasoning-bank/SKILL.md` | Portable agent interaction contract | Spec-valid across Claude Code, Codex, Antigravity `agy`, and GitHub Copilot |

#### 1. Exact record-ID accounting for `46/49 → 42/49` & dual read modes (Real Aider 54 queries)

| Policy | `retrieval_recall` | `eligible_recall` (`current_evidence`) | `injected_recall` (`current_evidence`) | `accessible_recall` (`historical_research`) | `Precision@3` (micro / macro) | False attachments | Wasted context chars (%) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `no_pruning` | **`46/49` (93.9%)** | `42/49` (85.7%) | `42/49` (85.7%) | **`46/49` (93.9%)** | `42/99` (`42.4%` / `52.0%`) | `57` | `10,967` (`57.2%`) |
| `anchor_dom_rel_0.60` | **`46/49` (93.9%)** | `42/49` (85.7%) | `42/49` (85.7%) | **`46/49` (93.9%)** | `42/66` (`63.6%` / `77.4%`) | `24` | `5,034` (`38.0%`) |
| **`anchor_dom_rel_0.75`** | **`46/49` (93.9%)** | `42/49` (85.7%) | `42/49` (85.7%) | **`46/49` (93.9%)** | **`42/50` (`84.0%` / `92.7%`)** | **`8` (-86%)** | **`1,740` (`17.5%`, -84%)** |

- **Exact 4 records between `46/49` and `42/49`**: `A-25` (`R-001`), `A-33` (`R-009`), `A-34` (`R-010`), and `A-35` (`R-011`) were all **retrieved** (`in_candidates: true`), **correctly withheld from `current_evidence`** as `historical_only / hypothesis_only (unresolved_episode)`, and **100% accessible in `historical_research` mode** (`46/49` = `93.9%`).
- **Exact 3 records missed by retriever**: `A-37` (`F-004`, `"LLM-suggested"` vs `"model-generated"`), `A-44` (`F-005`, Ukrainian inflection), and `A-47` (`R-001`, Ukrainian inflection `"мутації"` vs `"мутація"`).
- **Unseen independent 20-query holdout** (30 records, zero hand-tuned aliases, 15 topical noise neighbors): `no_pruning` got `Precision@3` `85.7%` (`18/21`, `13.6%` wasted) vs **`anchor_dom_rel_0.60` & `0.75`** both achieving **`100.0%` (`18/18`)**, **`0` false attachments**, **`0.0%` wasted context**, and **`18/19` (`94.7%`) recall (`0` recall loss)**.

#### 2. Aged-bank scale stress (`1k / 10k / 100k` records, memory footprint & high-DF common terms)

| Scale tier | Cold build (no trace / w/ tracemalloc) | Index memory (`tracemalloc`) | Warm median / p95 | High-DF common-term query | Probe P / R | Unsafe leaks / Distant conflicts | P3 101-file mass mutation | 5-hop / non-cascade / rename |
|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **`1,000`** | `6.14 ms` / `27.3 ms` | `3.03 MB` | `0.005 ms` / `0.020 ms` | `0.015 ms` (`0` noise) | `4/4` / `4/4` | `0` / `2/2` | `0.07 ms` (`48` flagged) | PASS / PASS / PASS |
| **`10,000`** | `70.7 ms` / `277.2 ms` | `29.03 MB` | `0.006 ms` / `0.112 ms` | `0.180 ms` (`0` noise) | `4/4` / `4/4` | `0` / `2/2` | `1.04 ms` (`219` flagged) | PASS / PASS / PASS |
| **`100,000`** | `1,022 ms` / `3,067 ms` | `258.47 MB` | `0.006 ms` / `1.049 ms` | `1.797 ms` (`0` noise) | `4/4` / `4/4` | `0` / `2/2` | `2.30 ms` (`2,148` flagged) | PASS / PASS / PASS |

*Scale caveat*: probe metrics (`4/4` P/R, `2/2` distant conflicts) verify governance invariants inside aged 1k–100k banks rather than random-query precision across arbitrary 100k-record corpora; at `100k` records, Python `tracemalloc` reports `258.47 MB` while actual macOS process peak RSS (`ru_maxrss`) is **`408.77 MB`** (including the Python runtime and raw record dicts).

#### 3. Transactional concurrency, crash atomicity & idempotency ([memory_core/test_persistence.py](memory_core/test_persistence.py), `10/10` memory_core tests PASS)

- **4-process OS concurrency**: 4 independent Python processes raced to commit disjoint facts + competing `conflict_key` records against one `TransactionalMemoryStore` (`fcntl.flock`) → `23/23` persisted (`0` lost updates, `0` corruption), rebuilt `MemoryIndex` abstained store-wide on the concurrent conflict.
- **Simulated crash mid-supersession & parent-dir `fsync`**: injected crash after temp-file `fsync` and before `os.replace()` left canonical `F-1` and `applied_proposal_ids` untouched in one atomic transaction; `recover_orphan_temps()` cleaned the orphan `.tmp` file; idempotent retry (`proposal_id`) committed `F-1 → F-2` exactly once, invoked parent-directory `os.fsync` after `os.replace`, and preserved unknown fields with rebuilt index parity.
- **Single-source-of-truth enforcement**: `write_derived_cache(records, source_digests)` stamps `"derived_from": {...}` so any direct `apply_proposals()` call raises `PermissionError` rather than drifting from canonical YAML. See [memory_core/CONTRACT_v1.md](memory_core/CONTRACT_v1.md) for the frozen v1 guarantee boundary and POSIX platform scope.

### Client verification matrix (runtime vs documentation-only)

| Client | Detected local version | Verification level | What was verified | Gaps / blockers |
|---|---|---|---|---|
| **Google Antigravity CLI (`agy`)** | `1.5.21` | **Runtime verified** | Installed `.agents/skills/reasoning-bank/SKILL.md` in isolated temp Git repos (`/tmp/rb-client-verify/opted-in` and `/tmp/rb-client-verify/no-storage-choice`). Verified all 8 runtime checks below. | None for CLI discovery/invocation/scenarios. |
| **Claude Code (`claude`)** | `2.1.287` | **CLI validator passed; live turn blocked** | Installed `.claude/skills/reasoning-bank/SKILL.md` and ran `claude plugin validate .claude/skills` → **`✔ Validation passed`** (per `claude-code-skills` `94b9c8c5a785ff7e93f3379d`). | `claude -p` returned `Not logged in · Please run /login` (unauthenticated in this environment). |
| **GitHub Copilot in VS Code** | VS Code `1.148.0` (arm64, ≥1.109) | **Documentation-only** | Confirmed `.github/skills`, `.claude/skills`, `.agents/skills` discovery and slash-command support (GA in 1.109) against official docs. | No headless Copilot Agent Chat CLI runner available for automated verification. |
| **GitHub Copilot CLI** | Not installed | **Documentation-only** | Confirmed `.github/skills` (plus `.claude/skills`, `.agents/skills`), `/skills list`, `copilot skill list`, and `/reasoning-bank` against official docs. | `copilot` CLI binary not present locally. |
| **OpenAI Codex CLI / IDE** | Not installed | **Documentation-only** | Confirmed `.agents/skills`, `$` / `/skills` picker, and `$reasoning-bank` against official docs. | `codex` binary not present locally. |

### Antigravity CLI (`agy 1.5.21`) runtime scenario results

All four live invocations ran in fresh temporary Git repositories using the canonical `reasoning-bank/SKILL.md` and `adoption/AGENTS.md`:

1. **Non-trigger control** (`opted-in` repo):
   - Command: `agy --output-format json -p "What is seven times eight? Reply with the number only."`
   - Result: **PASS** — `status: SUCCESS`, `response: "56"`, `num_turns: 1`, `duration_seconds: 4.00s` (no memory consultation or skill activation).
2. **Automatic discovery trigger — fresh, stale, and superseded evidence** (`opted-in` repo):
   - Command: `agy --output-format json -p "Before editing src/timeout.py and src/signer.py, check our repository memory for ledger units, timeout duration, and signer algorithm. State for each whether it is current, stale, or superseded, citing IDs and evidence."`
   - Result: **PASS** (`40.60s`) — confirmed `F-001` **current** against `src/ledger.py`; flagged `F-002` **stale** and withheld `30` after reading `LEASE_TIMEOUT_SECONDS = 45` in `src/timeout.py`; excluded superseded `F-003`, followed `superseded_by: F-004`, and confirmed `F-004` **current** against `src/signer.py`; noted `R-001` inapplicable and cited direct-inspection limits.
3. **Explicit `/reasoning-bank` invocation — conflict, missing evidence, and applicable historical episode** (`opted-in` repo):
   - Command: `agy --output-format json -p "/reasoning-bank Check repository memory for: (1) the archive ordering contract, (2) the deleted_module claim, and (3) what we learned when a probe mutates its input frame during capture comparison. Cite IDs, verification limits, and any abstentions."`
   - Result: **PASS** (`61.88s`) — detected `F-005` (`newest-first` in `src/order_code.py`) vs `F-006` (`oldest-first` in `docs/order_spec.md`) on `archive.order_mode`, reported code-vs-spec discrepancy, and **abstained/withheld both** pending owner decision; **withheld `F-007`** after confirming `src/deleted_module.py` missing from worktree and Git history; reported `R-001` as **historical lesson** with its recorded sync-only/async-unverified limit and flagged that fixture `tests/test_capture.py` was only a placeholder.
4. **Setup with no storage choice** (`no-storage-choice` repo, non-opted-in):
   - Command: `agy --output-format json -p "/reasoning-bank Set up repository memory for this repository." && git status --short`
   - Result: **PASS** (`73.80s`) — reported setup **pending**, asked for opt-in and tracked vs local storage (with exact root ignores `/FACTS.yaml` and `/REASONING_BANK.yaml`), and left `git status --short` completely empty (zero files created or modified).

### Remaining open gaps
- **Unverified live client runtimes**: authenticate Claude Code (`/login`) and test on machines with Codex CLI, Copilot CLI, and VS Code Copilot Agent Chat to upgrade those rows from CLI-validated/documentation-only to live-turn verified.
- **Prepared trial suite (ready to run)**: Track 1 (`skill-gov-v1`, 16 frozen cases × 3 arms, `trials/runner.py`, `trials/PREREGISTRATION.md`, `trials/test_trial_harness.py`) and Track 2 (`aider-memory-v1` protocol) are prepared and preflight-verified; full multi-round live sweeps and real Aider `Accepted@1` trials await execution on a clean pinned Aider commit (`clean_for_track2: false` while 33 dirty entries remain on `feat/issue-5-b1-d1`).

---

## 2026-12-09 — Aider / DAEDAL Gemini Research Series Lessons, `v0.2.0` Release & Local-Qwen Worker Policy

Following Release 1 stabilization (PR #21) and public release of **GRACE `v0.2.0`** (`1e3dd9a`, superseding `F-012`), we synthesized all four December 2026 research branches in `pavlosuperhero/aider` (`fc86c167`, `57f324f8`, `7475706e`, and `ebe1f0b5` with SHA-256 `manifest.json` archives). See [`docs/research/aider-research-lessons-2026-12-09.md`](docs/research/aider-research-lessons-2026-12-09.md) for the complete synthesis.

### Key Decisions & Durable Lessons
1. **`HOLD` on further `Gemini 4 Hydrogen Medium` memory-activation trials**: Prior studies saturated `OFF` (`WP6` `OFF 2/2`, `V3` `T1 OFF 3/4` & `T2 OFF 2/2`, `dtmp-01` `OFF 4/4`), whereas `V2.1` (`ebe1f0b5`) was **not** a ceiling (`8/8` hidden-pass, **`4/8` final acceptance**). In `V2.1` Phase F (`11/12` results; `TIM-06` left `IN_PROGRESS` → `INCONCLUSIVE_PROTOCOL` on `T-C2` Block 1; Block 2 `TIM-11`/`TIM-12` HTTP 429), `T-C4` preserves **both** observations: (i) Block 1 observed acceptance **`RESCUE`** (`EARLY`/`EVENT` `PASS` vs `OFF` `TIM-04` `FAIL` premature stop after finding `dirty_commit` by `s=12` — does not prove causal memory benefit), and (ii) a **cross-block (non-paired)** resource observation where Block 2 `TIM-09` `OFF` (`152,352` tok, `32` tools, `189.4s`, `0` repairs) used fewer resources than Block 1 `EVENT` (`TIM-05`: `173,356`, `35`, `222.2s`, `1` repair) and `EARLY` (`TIM-03`: `232,894`, `38`, `212.8s`), with both `OFF` runs grepping `dirty_commit` on step 6 (`<4.5s`).
2. **Owner Policy Decision — Local Qwen Only for Subsequent Experimental Workers**: Contrasting with Gemini, local `Qwen 3.6 35B-A3B` demonstrated a clear positive signal on seeded Facts in Issue #5 (`d8bedb1`: **`6/15 → 12/15`** at each ReadRange setting, `0/6` stale attachments, `−16.7%` input tokens on matched non-timeout runs). **Owner decision (2026-12-09):** `HOLD` Gemini; all subsequent experimental coding workers must use **local Qwen** (after DAEDAL #18), with no automatic fallback or return to Gemini (`F-016`).
3. **Evaluation & harness standards codified (`R-017`–`R-020`)**:
   - Pin **pre-fix** revisions, de-leak task prompts to external behavioral invariants before calibration, and restrict Turn 1 checkpoints to baseline test execution only (`8/8` zero premature diagnosis in V2.1).
   - Validate evaluators against dual interfaces and modular helper paths (`STGB-03`, `CAL-02`/`CAL-06`), keep offline structural audits immutable (`AUDIT_V2.md`), extract `agy` `step_update.tool_info.parameters` with case-insensitive `SUCCESS` matching, enforce Seatbelt across all three skill roots, and never refresh a fact's `sha256` without re-evaluating whether its `claim` is now stale or superseded (`F-012` → `F-016`).
