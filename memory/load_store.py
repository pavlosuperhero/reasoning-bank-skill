"""Build the derived store memory/store.jsonl from the canonical memory/*.jsonl files.

The canonical files are the single source of truth; the store is a derived, git-ignored index and is rebuilt from
scratch every time, so it can never drift. Records are validated by the same reconciler that guards writes.
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from memory_core import Proposal, TransactionalMemoryStore  # noqa: E402

CANONICAL = ("facts.jsonl", "episodes.jsonl")


def read_canonical(root: Path = ROOT) -> list[dict]:
    records: list[dict] = []
    for name in CANONICAL:
        path = root / "memory" / name
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                raise ValueError(f"{path}:{n}: blank line")
            records.append(json.loads(line))
    ids = [r["id"] for r in records]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate record id across memory/*.jsonl")
    return records


def build(root: Path = ROOT) -> Path:
    store = root / "memory" / "store.jsonl"
    for p in (store, store.with_suffix(".jsonl.lock")):
        p.unlink(missing_ok=True)
    proposals = [Proposal(writer_id="repo-memory", role="owner", action="add", record=r, proposal_id=f"canonical-{r['id']}")
                 for r in read_canonical(root)]
    merged, _ = TransactionalMemoryStore(store).apply_proposals(proposals, trusted_role="owner")
    if len(merged) != len(proposals):
        raise RuntimeError(f"reconciler kept {len(merged)} of {len(proposals)} records")
    return store


if __name__ == "__main__":
    print(build())
