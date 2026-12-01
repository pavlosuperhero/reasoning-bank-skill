# Why This Skill Exists & How It Works

## 1. The Problem: Why Naive Coding-Agent Memory Fails

Coding agents lose repository knowledge across sessions — architectural invariants, subtle build quirks, why a previous fix broke an edge case, or which module owns a contract. Teams typically try one of two fixes, and both fail in predictable ways:

1. **Unstructured Markdown/YAML memory (`NOTES.md`, long `AGENTS.md`)**:
   - **Silent staleness**: code drifts, hashes mismatch, or a prerequisite changes, yet the agent keeps citing outdated rules as current truth.
   - **Wasted context**: dumping whole memory files or top-$k$ lexical fills wastes context tokens (in our real Aider audit, unpruned lexical top-3 wasted **64.1%** of injected characters on false attachments).
   - **History conflated with present**: a postmortem episode recording a pre-repair bug gets marked "invalid" or ignored once the bug is fixed — losing the lesson for future regressions — or worse, gets injected as an active directive when its trigger is absent.
   - **Multi-agent write races**: parallel workers overwrite each other's findings or promote unverified guesses into canonical facts.

2. **Vector DB + embedding + LLM memory services**:
   - Require background daemons, API keys, embedding models, and external state that drifts away from Git branches and worktrees.
   - Semantic similarity alone cannot enforce **hard dependency cascades**, **store-wide contradictions outside top-$k$**, or **exact worktree byte freshness** — research (MemGov, AACL-IJCNLP 2026) showed raw retrieval returns unsafe/incompatible combinations in 47–51% of cases.

## 2. Why `reasoning-bank` Exists

`reasoning-bank` solves this as a **portable, zero-service, deterministic memory governance layer**:

- **Zero runtime dependencies**: works directly over human-reviewable root `FACTS.yaml` and `REASONING_BANK.yaml` (or the stdlib-only POSIX `TransactionalMemoryStore` in `memory_core/`). No LLM judge, no embeddings, no vector database, no daemon.
- **Two distinct memory primitives**:
  - **Fact (`FACTS.yaml`)** — *"What can I verify here right now?"* (one checkable claim, stable ID, scope, status, labeled sources, optional `depends_on`, `conflict_key`, `cannot_link`, `must_link`, and SHA-256 digests).
  - **Reasoning Bank Episode (`REASONING_BANK.yaml`)** — *"When this happened before, what did we observe, why, what worked, and what remained unverified?"* (trigger, observation, cause with confidence, action, `verification_and_limits`).
- **Portable across coding CLIs**: one canonical [`reasoning-bank/SKILL.md`](../reasoning-bank/SKILL.md) following the open [Agent Skills specification](https://agentskills.io/specification) works across Claude Code, OpenAI Codex, Google Antigravity (`agy`), Gemini CLI, GitHub Copilot (CLI & VS Code), Cursor, OpenCode, Windsurf, and Cline — plus pre-filtered context injection for Aider.
- **Strict opt-in**: installing the skill never touches or creates repository files until you explicitly opt a repository in and choose tracked-in-Git vs. local `.gitignore` storage.

---

## 3. Architecture Diagrams

### A. Four-Stage Governed Memory Pipeline

```mermaid
flowchart TD
    Q["Task Prompt + Worktree Context<br/>(paths, qualified symbols, failure symptoms, tool versions)"] --> S1

    subgraph S1["Stage 1: Structural-First Retrieval (No LLM / No Embeddings)"]
        R1["Exact Path Anchor Match"] --> R2["Exact Symbol Match"]
        R2 --> R3["Normalized Lexical Overlap + Optional Aliases"]
        R3 --> R4["Anchor Dominance & Relative Cutoff (0.75x)<br/>Top-3 is a ceiling, never a fill quota"]
    end

    S1 --> S2

    subgraph S2["Stage 2: Per-Record Eligibility & Freshness (Read-Time)"]
        E1["Check Working Tree Bytes & SHA-256<br/>(staged, unstaged, untracked)"]
        E2["3-Tier Rename Check<br/>(unambiguous same-hash / ambiguous / deleted)"]
        E3["Separate Historical Veracity<br/>from Current Task Applicability"]
    end

    S2 --> S3

    subgraph S3["Stage 3: Store-Wide Dependency Closure & Compatibility"]
        G1["Hard depends_on Cascade (Acyclic)<br/>(related_episodes is navigation-only)"]
        G2["Full-Store Lookup Outside Top-k:<br/>conflict_key, cannot_link, must_link, superseded_by"]
        G3["Unsettled Conflict -> Abstain Component<br/>(never resolve by rank, age, or majority)"]
    end

    S3 --> S4

    subgraph S4["Stage 4: Dual Read Modes & Bounded Budget (<= 3 records, ~1,800 chars)"]
        M1["current_evidence (default)<br/>Strict verified current facts & applicable advice"]
        M2["historical_research<br/>Surfaces historical_only, hypothesis_only & superseded<br/>separately with explicit verdicts"]
        M3["Selective Primary-Source Escalation<br/>(read source or run focused test before editing)"]
    end
```

### B. Separated Status Taxonomy (Why History Is Never Erased)

A permanent invariant of Memory Core v1 is that **historical veracity and current applicability are independent properties**: a `before_*_sha256` hash on a repaired episode proves what happened *before* the fix (`historical_only`) — it never marks the episode `invalid`.

```mermaid
flowchart LR
    subgraph Stored["1. Stored Lifecycle Status (Persisted)"]
        F["Facts:<br/>active | candidate | superseded | invalid"]
        E["Episodes:<br/>unresolved | verified_offline | verified_on_fixtures<br/>historical_observation | historical_failure | historical_verified_repair"]
    end

    subgraph Elig["2. Per-Checkout Eligibility (Computed at Read Time)"]
        C1["current"]
        C2["needs_verification"]
        C3["historical_only"]
        C4["blocked"]
        C5["unconfirmed"]
    end

    subgraph App["3. Episode Applicability (Task-Specific)"]
        A1["applicable_advice"]
        A2["hypothesis_only (test idea)"]
        A3["trigger_absent"]
    end

    Stored --> Elig
    Elig --> App
```

### C. 3-Tier Rename & Transitive Dependency State Machine

```mermaid
stateDiagram-v2
    [*] --> Current: Source present & bytes/versions verified
    Current --> Current: Tier 1: Unambiguous rename + identical SHA-256 + same scope\n(update provenance, zero cascade)
    Current --> NeedsVerification: Tier 2: Bytes changed, dirty cited file,\nambiguous rename, scope change, or version drift
    Current --> Blocked: Tier 3: Source deleted with no confirmed successor\nOR status becomes superseded / invalid
    NeedsVerification --> Current: Revalidated against primary code/tests
    NeedsVerification --> NeedsVerification: Cascades to hard depends_on dependents\n(never cascades across related_episodes)
    Blocked --> NeedsVerification: Cascades to hard depends_on dependents
```

### D. Multi-Agent Handoff & Crash-Safe POSIX Persistence

```mermaid
sequenceDiagram
    participant W1 as Worker Agent A
    participant W2 as Worker Agent B
    participant Coord as Coordinator / Writer (writer.py)
    participant Store as TransactionalMemoryStore (store.py)

    W1->>Coord: Proposal(actor="worker", active Fact F-10)
    W2->>Coord: Proposal(actor="worker", competing conflict_key Fact F-11)
    Note over Coord: Never silently overwrite.<br/>Downgrade worker active Facts -> candidate.<br/>Keep competing conflict_key entries for store-wide abstention.

    Coord->>Store: Acquire POSIX fcntl.flock()
    Store->>Store: Deduplicate by proposal_id (idempotent)
    Store->>Store: Write records + applied_proposal_ids to .tmp
    Store->>Store: flush() + os.fsync(tmp_fd)
    Store->>Store: Atomic os.replace(.tmp, store.json)
    Store->>Store: os.fsync(parent_dir)
    Store-->>Coord: CommitResult (0 lost updates, crash-recoverable)
    Note over Store: If JSON is a derived_from YAML cache,<br/>direct mutations raise PermissionError.
```

---

## 4. Guarantee Boundary (Honest Scope)

As frozen in [`memory_core/CONTRACT_v1.md`](../memory_core/CONTRACT_v1.md):

- **Guaranteed**: deterministic enforcement of declared lifecycle, provenance, hard-dependency closure, store-wide compatibility (`conflict_key`, `cannot_link`, `must_link`), dual read modes, and POSIX single-transaction durability.
- **Explicitly NOT guaranteed**: semantic truth of an unverified claim, automatic discovery of undeclared dependencies from prose, arbitrary cross-language morphology without aliases, or complete recall on open-ended queries.
