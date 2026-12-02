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
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from memory_core import TransactionalMemoryStore  # noqa: E402

CANONICAL = ("memory/facts.jsonl", "memory/episodes.jsonl")  # relative to the repository root


def parse_canonical_bytes(raw: bytes, *, source_label: str | Path = "<bytes>") -> list[dict]:
    """Parse canonical JSONL records from an immutable byte snapshot."""
    records: list[dict] = []
    for n, line in enumerate(raw.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            raise ValueError(f"{source_label}:{n}: blank line")
        rec = json.loads(line)
        if not isinstance(rec, dict) or not isinstance(rec.get("id"), str) or not rec["id"]:
            raise ValueError(f"{source_label}:{n}: record without a string id")
        records.append(rec)
    return records


def read_canonical_snapshot(root: Path = ROOT) -> tuple[list[dict], dict[str, str]]:
    """Read each canonical file once into immutable bytes; hash and parse those exact bytes."""
    records: list[dict] = []
    digests: dict[str, str] = {}
    for name in CANONICAL:
        path = root / name
        raw = path.read_bytes()
        digests[name] = hashlib.sha256(raw).hexdigest()
        records.extend(parse_canonical_bytes(raw, source_label=path))
    ids = [r["id"] for r in records]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate record id across memory/*.jsonl")
    return records, digests


def read_canonical(root: Path = ROOT) -> list[dict]:
    records, _ = read_canonical_snapshot(root)
    return records


def build(root: Path = ROOT) -> Path:
    """Rebuild the derived cache from single-read immutable byte snapshots of the canonical files."""
    records, digests = read_canonical_snapshot(root)
    store = root / "memory" / "store.jsonl"
    TransactionalMemoryStore(store, storage_mode="derived", expected_sources=CANONICAL).write_derived_cache(
        records, digests, source_root=None
    )
    return store


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", type=Path, default=ROOT, help="Repository containing the canonical memory/ directory")
    print(build(parser.parse_args().repo.resolve()))
