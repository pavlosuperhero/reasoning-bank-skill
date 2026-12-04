"""Measure fresh CLI processes, worktree hashing and warm queries independently."""
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
from time import perf_counter

from memory_core import MemoryIndex, WorktreeState


def milliseconds(operation):
    times = []
    for _ in range(7):
        start = perf_counter()
        operation()
        times.append((perf_counter() - start) * 1000)
    return round(median(times), 2)


def scenario(count, distinct, file_bytes):
    payload = b"x" * file_bytes
    digest = hashlib.sha256(payload).hexdigest()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for i in range(distinct):
            (root / f"source-{i}").write_bytes(payload)
        records = [
            {"id": f"F-{i}", "type": "fact", "status": "active",
             "scope": f"Component {i}", "claim": "A fixture claim.",
             "sources": [{"path": f"source-{i % distinct}", "sha256": digest}]}
            for i in range(count)
        ]
        store = root / "store.json"
        store.write_text(json.dumps({"schema_version": 1, "records": records}))
        state = WorktreeState.from_worktree(root, records)
        index = MemoryIndex(records)
        cli = [sys.executable, "-B", "-m", "memory_core.cli", "query",
               "--store", str(store), "--repo", tmp, "--response-schema", "2",
               "--task", "fixture claim", "--path", "source-0"]
        # Exact source anchor stays constant. Shared-path case deliberately increases
        # the number of matching records, so compare hash and warm query phases separately.
        print(json.dumps({
            "records": count, "unique_sources": distinct, "hashed_bytes": distinct * file_bytes,
            "source_snapshot_ms": milliseconds(lambda: WorktreeState.from_worktree(root, records)),
            "warm_query_ms": milliseconds(lambda: index.query(
                "fixture claim", paths=["source-0"], state=state, response_schema=2)),
            "fresh_cli_ms": milliseconds(lambda: subprocess.run(
                cli, stdout=subprocess.DEVNULL, check=True)),
        }))


if __name__ == "__main__":
    for parameters in [(50, 50, 4096), (500, 500, 4096), (500, 500, 65536), (500, 50, 4096)]:
        scenario(*parameters)
