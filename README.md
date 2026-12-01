# Repository Facts and Reasoning Bank (`reasoning-bank` Skill)

A portable [Agent Skill](https://agentskills.io/specification) and stdlib-only deterministic [Memory Core v1](memory_core/CONTRACT_v1.md) for coding agents. A **Fact** answers *"what can I verify here?"*; a **Reasoning Bank episode** answers *"when this happened before, what did we observe, and does the lesson still apply?"*. The skill reads existing root YAML in place and runs without a service, vector database, embeddings, or model-specific plugin.

## Quick install (User scope or Project scope)

Run the zero-dependency interactive installer from this checkout — it prompts you for **User scope** (personal/global across all repositories) vs. **Project scope** (inside a specific Git repository) and target client(s):

```sh
python3 install.py
```

Or install non-interactively with explicit flags:

```sh
# User scope (available across all local projects)
python3 install.py --scope user --client all

# Project scope (shared with your team in a specific Git repository)
python3 install.py --scope project --client claude,agy --target /path/to/your-repo

# Preview paths without writing files
python3 install.py --scope user --client all --dry-run
```

Ecosystem installers that read Agent Skills repositories directly also work against `pavlosuperhero/reasoning-bank-skill` (for example `npx skills add pavlosuperhero/reasoning-bank-skill` or `copilot skill add https://github.com/pavlosuperhero/reasoning-bank-skill`).

## Supported clients, scopes, and invocation

| Client | User scope (personal/global) | Project scope (under Git root) | Discover and invoke explicitly |
|---|---|---|---|
| **Claude Code** | `~/.claude/skills/reasoning-bank/` | `.claude/skills/reasoning-bank/` | `/skills`, then `/reasoning-bank <task>` ([docs](https://code.claude.com/docs/en/skills)) |
| **OpenAI Codex (CLI & IDE)** | `~/.agents/skills/reasoning-bank/` | `.agents/skills/reasoning-bank/` | `$` picker or `/skills`, then `$reasoning-bank <task>` ([docs](https://developers.openai.com/codex/skills)) |
| **Google Antigravity CLI (`agy`)** | `~/.gemini/config/skills/reasoning-bank/` | `.agents/skills/reasoning-bank/` | `/skills` or `/skills reload`, then `/reasoning-bank <task>` or `agy -p '/reasoning-bank ...'` ([docs](https://antigravity.google/docs/skills)) |
| **GitHub Copilot CLI** | `~/.copilot/skills/reasoning-bank/` | `.github/skills/reasoning-bank/` | `/skills list` or `copilot skill list`, then `/reasoning-bank <task>` ([docs](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills)) |
| **GitHub Copilot in VS Code (≥ 1.109)** | `~/.copilot/skills/reasoning-bank/` | `.github/skills/reasoning-bank/` | Open Agent chat, type `/reasoning-bank` in the slash picker ([docs](https://code.visualstudio.com/docs/agent-customization/agent-skills) · [1.109](https://code.visualstudio.com/updates/v1_109/)) |

- **Avoid duplicate copies**: in Project scope, Codex and Antigravity share `.agents/skills/`; GitHub Copilot (CLI, Cloud Agent, and VS Code ≥ 1.109) also discovers `.agents/skills/` and `.claude/skills/` in addition to `.github/skills/`. `install.py` automatically deduplicates shared paths and stops before overwriting modified copies unless `--force` is passed.
- **Manual copy fallback**: copy [reasoning-bank/SKILL.md](reasoning-bank/SKILL.md) to `<discovery-dir>/reasoning-bank/SKILL.md` and verify byte equality with `cmp`.

## Enable repository memory (opt-in)

Installing the skill grants **no** permission to create memory files automatically. To enable memory in a repository:

1. **Assisted setup**: invoke `/reasoning-bank set up repository memory` (or `$reasoning-bank ...`). The agent asks whether to enable memory and whether to **track `FACTS.yaml` and `REASONING_BANK.yaml` in Git** or keep them **local** via exact root `.gitignore` entries (`/FACTS.yaml` and `/REASONING_BANK.yaml`). In non-interactive runs, missing choices leave setup pending with zero file writes.
2. **Manual setup**: merge [adoption/AGENTS.md](adoption/AGENTS.md) into the target repository's root `AGENTS.md` and fill in the bracketed storage choice. For clients using separate entry points, keep a thin pointer to root `AGENTS.md` in `CLAUDE.md` (`@AGENTS.md`), `GEMINI.md`, or `.github/copilot-instructions.md`.

### Usage examples

- **Consult memory before work**: `"Check the recorded reason for isolating capture inputs and see whether it still applies"` (or explicitly `/reasoning-bank ...`).
- **Bypass on unrelated prompts**: `"What is seven times eight?"` leaves memory unused.
- **Direct fallback if picker misses**: `"Read the installed reasoning-bank/SKILL.md and follow it for this task."`

## Repository layout & verification

- [reasoning-bank/SKILL.md](reasoning-bank/SKILL.md) — canonical portable Agent Skill.
- [install.py](install.py) — stdlib interactive + CLI installer for User and Project scopes.
- [adoption/AGENTS.md](adoption/AGENTS.md) — copy-ready repository opt-in snippet.
- [memory_core/](memory_core/) — frozen [Memory Core v1](memory_core/CONTRACT_v1.md) stdlib engine (`engine.py`, `writer.py`, POSIX `store.py`, permanent invariant & multi-process crash-recovery tests).
- [examples/](examples/) — synthetic capture project with `FACTS.yaml`, `REASONING_BANK.yaml`, and runnable regression test.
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
