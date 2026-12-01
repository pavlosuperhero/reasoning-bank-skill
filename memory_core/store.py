"""Crash-safe, lock-serialized, idempotent JSON persistence for MemoryCore (stdlib-only, POSIX).

Platform scope:
- POSIX-oriented (macOS/Linux): uses `fcntl.flock` for cross-process serialization and
  `os.fsync` on both the temp file and parent directory after `os.replace`. Non-POSIX
  platforms (e.g., Windows) require a separate locking/durability adapter.

Single-source-of-truth contract:
- Use this store either as the sole canonical JSON store (Mode 2: zero-dependency runtime)
  OR as a read-only derived cache built from canonical `FACTS.yaml` / `REASONING_BANK.yaml`
  (Mode 1: marked with `"derived_from": {...}` digests). Direct mutations against a
  `derived_from` cache are mechanically rejected with `PermissionError` to prevent dual
  sources of truth.

Guarantees:
- Exclusive POSIX advisory locking (`fcntl.flock`) serializes concurrent OS processes.
- All-or-nothing atomic commits via temp file + `flush()` + `os.fsync(tmp)` + `os.replace()`
  + `os.fsync(parent_dir)` commit `records` and `applied_proposal_ids` in ONE transaction.
- Persisted `applied_proposal_ids` ledger guarantees idempotent replay of `Proposal`s.
- Recovery ignores/cleans orphan `.tmp` files and rebuilds `MemoryIndex` identically
  from canonical storage.
"""
import fcntl
import json
import os
from pathlib import Path
import tempfile
from typing import Callable

from memory_core.engine import MemoryIndex
from memory_core.writer import Proposal, reconcile_proposals


def _fsync_directory(directory: Path) -> None:
    """Persist directory entry rename durability on POSIX filesystems."""
    dir_fd = os.open(str(directory), os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


class TransactionalMemoryStore:
    """File-backed atomic store with exclusive cross-process locking and idempotency."""

    def __init__(self, store_path: Path):
        self.store_path = Path(store_path)
        self.lock_path = self.store_path.with_suffix(self.store_path.suffix + ".lock")

    def _read_payload_unlocked(self) -> dict:
        if not self.store_path.exists():
            return {"schema_version": 1, "applied_proposal_ids": [], "records": []}
        raw = self.store_path.read_text(encoding="utf-8")
        if not raw.strip():
            return {"schema_version": 1, "applied_proposal_ids": [], "records": []}
        return json.loads(raw)

    def _read_unlocked(self) -> tuple[list[dict], set[str]]:
        payload = self._read_payload_unlocked()
        return list(payload.get("records", [])), set(payload.get("applied_proposal_ids", []))

    def _write_atomic_unlocked(
        self,
        records: list[dict],
        applied_ids: set[str],
        *,
        derived_from: dict[str, str] | None = None,
        crash_hook: Callable[[Path], None] | None = None,
    ) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict = {
            "schema_version": 1,
            "applied_proposal_ids": sorted(applied_ids),
            "records": records,
        }
        if derived_from is not None:
            payload["derived_from"] = dict(derived_from)
        serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            dir=self.store_path.parent,
            prefix=f".{self.store_path.name}.",
            suffix=".tmp",
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(serialized)
                fh.flush()
                os.fsync(fh.fileno())
            if crash_hook is not None:
                crash_hook(tmp_path)
            os.replace(tmp_path, self.store_path)
            _fsync_directory(self.store_path.parent)
        except BaseException:
            # Keep store_path untouched; callers may also inspect or clean orphan .tmp on recovery
            raise

    def write_derived_cache(self, records: list[dict], source_digests: dict[str, str]) -> None:
        """Atomically rebuild a read-only derived cache from canonical YAML source digests."""
        if not source_digests:
            raise ValueError("source_digests must record canonical source file hashes")
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            try:
                self._write_atomic_unlocked(records, set(), derived_from=source_digests)
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

    def recover_orphan_temps(self) -> int:
        """Remove any leftover `.tmp` files from an interrupted commit."""
        if not self.store_path.parent.exists():
            return 0
        removed = 0
        prefix = f".{self.store_path.name}."
        for entry in self.store_path.parent.iterdir():
            if entry.name.startswith(prefix) and entry.name.endswith(".tmp"):
                entry.unlink(missing_ok=True)
                removed += 1
        return removed

    def load(self) -> tuple[list[dict], set[str]]:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_SH)
            try:
                return self._read_unlocked()
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

    def build_index(self) -> MemoryIndex:
        records, _ = self.load()
        return MemoryIndex(records)

    def apply_proposals(
        self,
        proposals: list[Proposal],
        *,
        crash_hook: Callable[[Path], None] | None = None,
    ) -> tuple[list[dict], list[str]]:
        """Atomically lock, read latest state, reconcile proposals, and commit."""
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            try:
                payload = self._read_payload_unlocked()
                if payload.get("derived_from"):
                    raise PermissionError(
                        "Refusing to mutate derived cache; update canonical YAML and rebuild cache."
                    )
                base_records = list(payload.get("records", []))
                applied_ids = set(payload.get("applied_proposal_ids", []))
                before_ids = set(applied_ids)
                merged, audit_log = reconcile_proposals(
                    base_records, proposals, applied_proposal_ids=applied_ids
                )
                if merged != base_records or applied_ids != before_ids or not self.store_path.exists():
                    self._write_atomic_unlocked(merged, applied_ids, crash_hook=crash_hook)
                return merged, audit_log
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
