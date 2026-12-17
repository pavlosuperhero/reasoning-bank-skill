# Repository Facts and Reasoning Bank (`reasoning-bank` Skill)

A portable [Agent Skill](https://agentskills.io/specification) and stdlib-only deterministic [Memory Core v1](memory_core/CONTRACT_v1.md) for coding agents — with **zero LLM judge, zero embeddings, zero vector database, and zero background service**.

- **Fact (`FACTS.yaml`)** answers *"what can I verify here right now?"*
- **Reasoning Bank Episode (`REASONING_BANK.yaml`)** answers *"when this happened before, what did we observe, why, and does the lesson still apply?"*

> **Deep dive**: [Why This Skill Exists & Architecture](docs/WHY_THIS_SKILL_EXISTS.md) · [History of Trials & Graphs](docs/TRIALS_HISTORY.md) · [Memory Core v1 Contract](memory_core/CONTRACT_v1.md) · [Decision Record](DECISION.md)

---

## Our North Star

Make engineering experience a durable, transferable asset rather than something lost between people, projects, and AI sessions.

No team should have to repeatedly rediscover knowledge it has already earned.

Provide an open, accessible practice for accumulating, verifying, maintaining, and reusing experience, independent of any particular AI model, vendor, or tool.

## Current release status

**Release 1 stabilization merged — integration prototype, not production-proven.** [v0.2.0 release notes](CHANGELOG.md) · [release status and roadmap](docs/RELEASE_STATUS.md) · [implementation PR #21](https://github.com/pavlosuperhero/reasoning-bank-skill/pull/21). Bootstrap is experimental; DAEDAL integration remains a separate decision.

## How It Works

```mermaid
flowchart LR
    T["Coding Task and Worktree<br>paths, symbols, versions"] --> S1["Step 1: Structural Retrieval<br>Exact Path, Symbol, Lexical<br>Anchor Dominance, bounded shortlist"]
    S1 --> S2["Step 2: Freshness and Eligibility<br>Live bytes and SHA-256<br>3-tier rename policy<br>History vs current"]
    S2 --> S3["Step 3: Store-Wide Governance<br>Hard depends_on cascade<br>Full-store conflict_key,<br>cannot_link, must_link"]
    S3 --> S4{"Step 4: Dual Read Modes"}
    S4 -->|current_evidence| OUT1["Governed Context<br>max 3 records, 1,800 chars<br>Escalate to code/tests before edits"]
    S4 -->|historical_research| OUT2["Historical Postmortems and<br>Hypotheses with Explicit Verdicts"]
    OUT1 --> H["Step 5: Handoff Reconciliation<br>No silent overwrites, Atomic POSIX commit"]
```

- **Historical benchmark results (not current release acceptance)** ([full graphs & trial history](docs/TRIALS_HISTORY.md)): on Aider's 54-query corpus (benchmark pinned to `da3f067`, fail-closed `unconfirmed_triggers`), anchor dominance at the **shipped runtime default `relative_cutoff=0.60`** raised `Precision@3` from `39.0% → 62.7%` (`75.0%` macro) and cut wasted context from `61.5% → 37.2%`; the **experimental `0.75` cutoff** reached `84.2%` (`92.5%` macro) and `14.7%` wasted context (`93.9%` retrieval recall, `85.7%` `selected ∪ historical`, `65.3%` fail-closed `current_evidence`). At `100,000` aged-bank records (`da3f067`), warm lookup stays at `0.010 ms` median (`1.16 ms` p95) with `0` unsafe leaks; the pure stdlib `deterministic_v2` `applies_when` verifier (`memory_core/applies_when.py`) scored `120/120` on the adjudicated sealed holdout (`0/93` false confirmations, `146.6 µs` p50), and the complete Gate 3 regression matrix passes `217` tests (`216` passed, `1` skipped: deferred `CV2-21`) on merged `b5e7cf0`.

---

## Quick Install (User Scope or Project Scope)

### Option 1 — Zero-dependency interactive installer (recommended)

Run `install.py` from this checkout. It prompts for **User scope** (personal/global across all repositories) vs. **Project scope** (shared inside a specific Git repository) and your target CLI(s):

```sh
python3 install.py
```

Or run non-interactively with explicit flags:

```sh
# Universal shared path (.agents/skills/) — avoids duplicates across Codex, Antigravity, Gemini CLI, Copilot, Cursor, OpenCode, Windsurf, Cline
python3 install.py --scope project --client universal --target /path/to/your-repo

# Specific CLIs in User scope (global across all repos on this machine)
python3 install.py --scope user --client claude,gemini,cursor

# Specific CLIs in Project scope (tracked in Git for your team)
python3 install.py --scope project --client claude,agy,copilot --target /path/to/your-repo

# Preview planned install paths without writing any files
python3 install.py --scope user --client all --dry-run
```

### Option 2 — Universal `skills` CLI (`npx skills add`)

Install directly from GitHub into any supported Agent Skills CLI:

```sh
# Project scope (current repository)
npx skills add pavlosuperhero/reasoning-bank-skill

# User / global scope across all repositories
npx skills add pavlosuperhero/reasoning-bank-skill -g

# Target specific agents (e.g., claude-code, codex, gemini-cli, cursor, opencode, windsurf, cline)
npx skills add pavlosuperhero/reasoning-bank-skill -a cursor -a gemini-cli
```

---

## Install in Popular CLIs & Editors

| CLI / Editor | User Scope (personal / global) | Project Scope (under Git root) | CLI Shortcut / Invocation |
|---|---|---|---|
| **Claude Code** | `~/.claude/skills/reasoning-bank/` | `.claude/skills/reasoning-bank/` | `python3 install.py --scope user --client claude` · `/skills`, then `/reasoning-bank <task>` ([docs](https://code.claude.com/docs/en/skills)) |
| **OpenAI Codex (CLI & IDE)** | `~/.agents/skills/reasoning-bank/` | `.agents/skills/reasoning-bank/` | `python3 install.py --scope user --client codex` · `$` picker or `/skills`, `$reasoning-bank <task>` ([docs](https://developers.openai.com/codex/skills)) |
| **Google Antigravity (`agy`)** | `~/.gemini/config/skills/reasoning-bank/` | `.agents/skills/reasoning-bank/` | `python3 install.py --scope user --client agy` · `/skills reload`, `/reasoning-bank <task>` or `agy -p '/reasoning-bank ...'` ([docs](https://antigravity.google/docs/skills)) |
| **Google Gemini CLI (`gemini`)** | `~/.gemini/skills/reasoning-bank/` *(also `~/.agents/skills/`)* | `.gemini/skills/reasoning-bank/` *(also `.agents/skills/`)* | `python3 install.py --scope user --client gemini` or `gemini skills install` · `/skills` ([docs](https://geminicli.com/docs/cli/skills/)) |
| **GitHub Copilot CLI** | `~/.copilot/skills/reasoning-bank/` | `.github/skills/reasoning-bank/` *(also `.agents/`, `.claude/`)* | `copilot skill add https://github.com/pavlosuperhero/reasoning-bank-skill` · `/skills list`, `/reasoning-bank <task>` ([docs](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills)) |
| **GitHub Copilot (VS Code ≥ 1.109)** | `~/.copilot/skills/reasoning-bank/` | `.github/skills/reasoning-bank/` *(also `.agents/`, `.claude/`)* | `python3 install.py --scope project --client copilot` · type `/reasoning-bank` in Agent Chat ([docs](https://code.visualstudio.com/docs/agent-customization/agent-skills)) |
| **Cursor (Agent & CLI)** | `~/.cursor/skills/reasoning-bank/` *(also `~/.agents/skills/`)* | `.cursor/skills/reasoning-bank/` *(also `.agents/`, `.claude/`)* | `python3 install.py --scope user --client cursor` · auto-discovered or `/` slash picker ([docs](https://docs.cursor.com/context/rules)) |
| **OpenCode** | `~/.config/opencode/skills/reasoning-bank/` *(also `~/.agents/skills/`)* | `.opencode/skills/reasoning-bank/` *(also `.agents/`, `.claude/`)* | `python3 install.py --scope user --client opencode` · auto-discovered via native skill tool ([docs](https://opencode.ai/docs/skills/)) |
| **Windsurf (Cascade)** | `~/.codeium/windsurf/skills/reasoning-bank/` | `.windsurf/skills/reasoning-bank/` *(also `.agents/skills/`)* | `python3 install.py --scope user --client windsurf` · progressive disclosure in Cascade ([docs](https://docs.windsurf.com/windsurf/cascade/skills)) |
| **Cline / Roo Code** | `~/.cline/skills/reasoning-bank/` *(also `~/.agents/skills/`)* | `.cline/skills/reasoning-bank/` *(also `.agents/skills/`)* | `python3 install.py --scope user --client cline` · auto-discovered from skills folder ([docs](https://docs.cline.bot/)) |
| **Aider** *(conventions mode)* | `~/.aider.conf.yml` (`read: [AGENTS.md]`) | Root `AGENTS.md` + `FACTS.yaml` / `REASONING_BANK.yaml` | `aider --read AGENTS.md` — **tip**: for single-shot local-LLM turns, pre-filter compact evidence via `memory_core` instead of passing full `SKILL.md` via `--read` (see [Qwen ablation](docs/TRIALS_HISTORY.md#phase-3--real-aider--local-qwen-36-35b-pilot--frozen-20-run-ablation)) |

- **Avoid duplicate copies**: in Project scope, installing once to `.agents/skills/reasoning-bank/SKILL.md` (`--client universal`) is already discovered by Codex, Antigravity, Gemini CLI, GitHub Copilot, Cursor, OpenCode, Windsurf, and Cline; add `.claude/skills/` if you also use Claude Code. `install.py` automatically deduplicates overlapping paths and blocks overwriting modified files unless `--force` is passed.
- **Manual copy fallback**: copy [reasoning-bank/SKILL.md](reasoning-bank/SKILL.md) to `<discovery-dir>/reasoning-bank/SKILL.md` and verify byte equality with `cmp`.

---

## Enable Repository Memory (Opt-In) & 30-Second Verification

Installing the skill grants **no** permission to create memory files automatically.

1. **Opt a repository in**: invoke `/reasoning-bank set up repository memory` (or `$reasoning-bank ...`), or merge [adoption/AGENTS.md](adoption/AGENTS.md) into the target repo's root `AGENTS.md`. Choose either:
   - **Tracked in Git** (shared team memory), or
   - **Local only** (exact root `.gitignore` entries `/FACTS.yaml` and `/REASONING_BANK.yaml`).
2. **Verify installation (30-second diagnostic)**:
   - Open a fresh session in your CLI, check `/skills` (or `/skills list`), and run a quick non-trigger control: `"What is seven times eight?"` → should answer directly without activating memory.
   - Then run an explicit invocation: `"/reasoning-bank Check repository memory before editing"` → should report either opted-in memory verdicts with record IDs or confirm that the repo has not opted in yet.

---

Use `query --response-schema 3` for bounded candidate inspection alongside schema 2 governed evidence. The preview is untrusted metadata for choosing what to inspect. [CLI response contracts](memory_core/CONTRACT_cli_response_v3.md)


### Stabilization additions

The CLI supports repeatable `get --id` for batch inspection, `query --include-retrieval-diagnostics` for opt-in exclusion reasons, and `audit` for evidence-preservation findings. Experimental resumable `bootstrap` is optional; read the [compatibility and bootstrap guide](docs/release_1/COMPATIBILITY_AND_BOOTSTRAP.md) and [known limitations](CHANGELOG.md) before use. Candidate shortlist capacity is up to six per record kind; the shared admission ceiling remains three records and 1,800 characters.

## Repository Layout & Verification

- [reasoning-bank/SKILL.md](reasoning-bank/SKILL.md) — canonical portable Agent Skill.
- [install.py](install.py) — stdlib interactive + CLI installer for User scope, Project scope, and 9+ popular CLIs.
- [docs/](docs/README.md) — [Why This Skill Exists & Architecture](docs/WHY_THIS_SKILL_EXISTS.md), [History of Trials & SVG Graphs](docs/TRIALS_HISTORY.md), and deterministic chart generator ([docs/generate_charts.py](docs/generate_charts.py)).
- [adoption/AGENTS.md](adoption/AGENTS.md) — copy-ready 7-line repository opt-in snippet.
- [memory_core/](memory_core/) — frozen [Memory Core v1](memory_core/CONTRACT_v1.md) stdlib engine (`engine.py`, `writer.py`, POSIX `store.py`, permanent invariant & multi-process crash-recovery tests).
- [examples/](examples/) — synthetic capture project with `FACTS.yaml`, `REASONING_BANK.yaml`, and runnable regression test.
- [Git experience mining](docs/EXPERIENCE_MINING.md) — research workflow for extracting, tracking, and qualifying causal engineering lessons before GRACE admission.
- [evaluation/](evaluation/) — Agent Skills spec validator, installer tests, P0 governance invariants, and 14-case replay comparison.
- [trials/](trials/) — [preregistered trial protocol](trials/PREREGISTRATION.md), frozen 16-case Track 1 suite (`runner.py`), lifecycle regression test (`lifecycle_trial.py`), Aider P1/P2/P3 evaluators, and `1k/10k/100k` scale stress benchmark (`scale_benchmark.py`).
- [DECISION.md](DECISION.md) — research audit, Oracle citations, real Aider + local Qwen trial results, and verification record.

```sh
python3 -B evaluation/validate_skill.py
python3 -B -m unittest discover -s examples/capture -v
python3 -B -m unittest discover -s evaluation -v
python3 -B -m unittest discover -s memory_core -v
python3 -B -m unittest discover -s trials -v
python3 -B evaluation/compare.py --details
python3 -B trials/runner.py --preflight
```

---

## License

Licensed under the [Apache License 2.0](LICENSE) — permissive open-source use with an explicit patent grant and contributor attribution, compatible with voluntary donations (see [.github/FUNDING.yml](.github/FUNDING.yml) to enable a Ko-fi Sponsor link).

