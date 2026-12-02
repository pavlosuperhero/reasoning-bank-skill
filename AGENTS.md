## Product North Star

Make engineering experience a durable, transferable asset rather than something lost between people, projects, and AI sessions.

No team should have to repeatedly rediscover knowledge it has already earned.

Provide an open, accessible practice for accumulating, verifying, maintaining, and reusing experience, independent of any particular AI model, vendor, or tool.

- Prefer a simple, portable knowledge practice that people and agents can adopt independently of this implementation.
- Capture durable, decision-relevant experience and preserve evidence, history, uncertainty and user ownership; do not turn routine work into research or bureaucracy.
- Reduce repeated investigation and unnecessary interaction without weakening freshness, applicability, compatibility or trust safeguards.
- Evaluate changes by practical accepted outcomes and total cost of reuse; publish limitations and negative results. Do not equate retrieval success with proven engineering benefit.

## Repository memory

This repository opts in to repository memory and uses it on itself. Storage is **tracked in Git** as canonical JSONL under `memory/`:

- `memory/facts.jsonl`: checkable claims about the code, one record per line.
- `memory/episodes.jsonl`: lessons learned, one record per line.
- `memory/evidence/*.txt`: verbatim, hash-pinned excerpts of historical evidence that lives on unmerged branches. Rebuild or check them with `python3 memory/make_evidence.py [--check]`.

Before nontrivial work, load the records into a store and query it with the `reasoning-bank` skill instead of reading the files: `python3 memory/load_store.py` builds the derived store `memory/store.jsonl` (git-ignored), then `python3 -m memory_core.cli query --store memory/store.jsonl --repo . --task "<task>" [--path <repo-relative path>] [--symbol <symbol>]`. Treat the JSON `selected` and `withheld` verdicts as authoritative; an empty result is a valid answer. Use `python3 -m memory_core.cli get --store memory/store.jsonl --source-root . --id <ID>` for the full record, and `python3 -m memory_core.cli verify-cache --store memory/store.jsonl --source-root .` to check that the cache still matches `memory/*.jsonl`. `get` and `verify-cache` need `--source-root .` (the repository root) because the cache records its sources relative to it; `query` takes the same root from `--repo`.

Records are added through reviewed pull requests. Edit the two JSONL files (keep IDs stable and unique, one object per line, sources as repository paths with `sha256` where a file backs the claim), then run `python3 -B -m unittest memory_core.test_repo_memory`. Do not write private transcripts, secrets or credentials. A lesson from a finished research step that survived verification should get a chance to become a Fact or an Episode.

Episodes here are `historical_observation`. A confirmed trigger makes one usable as advice, not as proof; read its `verification_and_limits` first. `MEMORY_CORE_TRUSTED_ROLE` is not authentication.
