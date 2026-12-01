"""Build the derived store memory/store.jsonl from the canonical memory/*.jsonl files.

The canonical files are the single source of truth. The store is a read-only derived cache written by
`TransactionalMemoryStore.write_derived_cache()`: it carries the SHA-256 of both canonical files, so
- reading it after a canonical file changed raises `StaleDerivedCacheError`;
- `apply_proposals()` against it raises `PermissionError`;
- `derived_from` keys are paths relative to the repository root (`memory/facts.jsonl`), the same root that `--repo` gives
  the CLI, so no absolute path is stored and the cache survives a move to another machine;
- the rebuild is one atomic replace under the exclusive store lock. Neither the store nor its `.lock` file is
  deleted, so every process keeps locking the same inode.
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from memory_core import TransactionalMemoryStore, compute_file_sha256  # noqa: E402

CANONICAL = ("memory/facts.jsonl", "memory/episodes.jsonl")  # relative to the repository root


def read_canonical(root: Path = ROOT) -> list[dict]:
    records: list[dict] = []
    for name in CANONICAL:
        path = root / name
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                raise ValueError(f"{path}:{n}: blank line")
            rec = json.loads(line)
            if not isinstance(rec, dict) or not isinstance(rec.get("id"), str) or not rec["id"]:
                raise ValueError(f"{path}:{n}: record without a string id")
            records.append(rec)
    ids = [r["id"] for r in records]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate record id across memory/*.jsonl")
    return records


def build(root: Path = ROOT) -> Path:
    """Rebuild the derived cache from the canonical files. Digests are taken from the same bytes that are parsed."""
    digests_before = {name: compute_file_sha256(root / name) for name in CANONICAL}
    records = read_canonical(root)
    digests_after = {name: compute_file_sha256(root / name) for name in CANONICAL}
    if digests_before != digests_after:
        raise RuntimeError("canonical files changed while the cache was being built; run again")
    store = root / "memory" / "store.jsonl"
    TransactionalMemoryStore(store).write_derived_cache(records, digests_after, source_root=None)
    return store


if __name__ == "__main__":
    print(build())
