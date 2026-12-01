"""Crash-safe, lock-serialized, idempotent JSON / JSONL persistence for MemoryCore (stdlib-only, POSIX).

Formats (chosen by file extension, same guarantees):
- `*.json`: one JSON object `{"schema_version", "applied_proposal_ids", "records", ...}`.
- `*.jsonl`: line 1 is `{"_header": {"schema_version", "applied_proposal_ids", ...}}`, every following
  line is exactly one record. The whole file is still replaced atomically, so `records` and
  `applied_proposal_ids` remain ONE snapshot. An existing empty, headerless, truncated or
  duplicate-ID file raises `CorruptStoreError`; only a missing file is a new store.

Platform scope:
- POSIX-oriented (macOS/Linux): uses `fcntl.flock` for cross-process serialization and
  `os.fsync` on both the temp file and parent directory after `os.replace`. Non-POSIX
  platforms (e.g., Windows) require a separate locking/durability adapter.

Single-source-of-truth contract:
- Use this store either as the sole canonical JSON store (Mode 2: zero-dependency runtime)
  OR as a read-only derived cache built from canonical `FACTS.yaml` / `REASONING_BANK.yaml`
  (Mode 1: marked with `"derived_from": {...}` digests). Direct mutations against a
  `derived_from` cache are mechanically rejected with `PermissionError` to prevent dual
  sources of truth, and reads (`load()` / `build_index()`) fail closed with
  `StaleDerivedCacheError` whenever any canonical source digest has drifted or is missing.

Guarantees:
- Exclusive POSIX advisory locking (`fcntl.flock`) serializes concurrent OS processes across
  writes AND orphan-temp recovery (`recover_orphan_temps()`).
- All-or-nothing atomic commits via temp file + `flush()` + `os.fsync(tmp)` + `os.replace()`
  + `os.fsync(parent_dir)` commit `records` and `applied_proposal_ids` in ONE transaction.
- Persisted `applied_proposal_ids` ledger guarantees idempotent replay of `Proposal`s.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Callable

from memory_core.engine import MemoryIndex
from memory_core.writer import Proposal, reconcile_proposals


class CorruptStoreError(RuntimeError):
    """Raised when an existing store file is empty, truncated, or not a valid payload."""


class StaleDerivedCacheError(RuntimeError):
    """Raised when a derived cache's canonical source files are missing or have changed."""


def compute_file_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest of a file on disk."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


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

    @property
    def _is_jsonl(self) -> bool:
        return self.store_path.suffix == ".jsonl"

    def _read_payload_unlocked(self) -> dict:
        if not self.store_path.exists():
            return {"schema_version": 1, "applied_proposal_ids": [], "records": []}
        raw = self.store_path.read_text(encoding="utf-8")
        if not raw.strip():
            raise CorruptStoreError(f"Existing store is empty (truncated?): {self.store_path}")
        if self._is_jsonl:
            return self._parse_jsonl(raw)
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise CorruptStoreError(f"Existing store is not valid JSON: {self.store_path}: {exc}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("records"), list):
            raise CorruptStoreError(f"Existing store has an invalid payload shape: {self.store_path}")
        return payload

    def _parse_jsonl(self, raw: str) -> dict:
        lines = raw.split("\n")
        if lines and lines[-1] == "":
            lines.pop()  # the single trailing newline of the last line
        where = str(self.store_path)
        try:
            first = json.loads(lines[0])
        except json.JSONDecodeError as exc:
            raise CorruptStoreError(f"JSONL store line 1 is not valid JSON: {where}: {exc}") from exc
        header = first.get("_header") if isinstance(first, dict) else None
        if not isinstance(header, dict):
            raise CorruptStoreError(f"JSONL store has no _header on line 1: {where}")
        records: list[dict] = []
        seen: set[str] = set()
        for n, line in enumerate(lines[1:], start=2):
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                raise CorruptStoreError(f"JSONL store line {n} is not valid JSON (truncated?): {where}: {exc}") from exc
            if not isinstance(rec, dict):
                raise CorruptStoreError(f"JSONL store line {n} is not an object: {where}")
            if "_header" in rec:
                raise CorruptStoreError(f"JSONL store has a second _header on line {n}: {where}")
            rid = rec.get("id")
            if not isinstance(rid, str) or not rid:
                raise CorruptStoreError(f"JSONL store line {n} has no string id: {where}")
            if rid in seen:
                raise CorruptStoreError(f"JSONL store has duplicate id {rid!r} on line {n}: {where}")
            seen.add(rid)
            records.append(rec)
        payload = dict(header)
        payload["records"] = records
        payload.setdefault("schema_version", 1)
        payload.setdefault("applied_proposal_ids", [])
        return payload

    def _verify_derived_freshness_unlocked(
        self,
        payload: dict,
        *,
        source_root: Path | None = None,
    ) -> None:
        derived_from = payload.get("derived_from")
        if not derived_from:
            return
        if source_root is not None:
            base_dir = Path(source_root)
        elif payload.get("source_root"):
            base_dir = Path(payload["source_root"])
        else:
            base_dir = self.store_path.parent

        for rel_path, expected_digest in derived_from.items():
            p = Path(rel_path)
            src_path = p if p.is_absolute() else (base_dir / p)
            if not src_path.is_file():
                raise StaleDerivedCacheError(
                    f"Derived cache canonical source missing: {src_path} (expected sha256={expected_digest})"
                )
            actual_digest = compute_file_sha256(src_path)
            if actual_digest != expected_digest:
                raise StaleDerivedCacheError(
                    f"Derived cache stale for {rel_path}: expected {expected_digest}, got {actual_digest}. "
                    "Rebuild derived cache from canonical sources."
                )

    def _write_atomic_unlocked(
        self,
        records: list[dict],
        applied_ids: set[str],
        *,
        derived_from: dict[str, str] | None = None,
        source_root: Path | None = None,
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
            if source_root is not None:
                payload["source_root"] = str(Path(source_root).resolve())
        if self._is_jsonl:
            header = {k: v for k, v in payload.items() if k != "records"}
            serialized = json.dumps({"_header": header}, ensure_ascii=False) + "\n" + "".join(
                json.dumps(r, ensure_ascii=False) + "\n" for r in records)
        else:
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
            # Keep store_path untouched; callers may clean orphan .tmp safely under LOCK_EX
            raise

    def write_derived_cache(
        self,
        records: list[dict],
        source_digests: dict[str, str],
        *,
        source_root: Path | None = None,
    ) -> None:
        """Atomically rebuild a read-only derived cache from canonical YAML source digests."""
        if not source_digests:
            raise ValueError("source_digests must record canonical source file hashes")
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            try:
                self._write_atomic_unlocked(
                    records,
                    set(),
                    derived_from=source_digests,
                    source_root=source_root,
                )
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

    def recover_orphan_temps(self) -> int:
        """Safely remove leftover `.tmp` files while holding the exclusive writer lock."""
        if not self.store_path.parent.exists():
            return 0
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            try:
                removed = 0
                prefix = f".{self.store_path.name}."
                for entry in self.store_path.parent.iterdir():
                    if entry.name.startswith(prefix) and entry.name.endswith(".tmp"):
                        entry.unlink(missing_ok=True)
                        removed += 1
                return removed
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

    def verify_derived_cache(self, *, source_root: Path | None = None) -> dict[str, str]:
        """Verify that a derived cache matches its canonical source files on disk."""
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_SH)
            try:
                payload = self._read_payload_unlocked()
                self._verify_derived_freshness_unlocked(payload, source_root=source_root)
                return dict(payload.get("derived_from", {}))
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

    def load(
        self,
        *,
        source_root: Path | None = None,
        verify_derived: bool = True,
    ) -> tuple[list[dict], set[str]]:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_SH)
            try:
                payload = self._read_payload_unlocked()
                if verify_derived:
                    self._verify_derived_freshness_unlocked(payload, source_root=source_root)
                return list(payload.get("records", [])), set(payload.get("applied_proposal_ids", []))
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

    def build_index(
        self,
        *,
        source_root: Path | None = None,
        verify_derived: bool = True,
    ) -> MemoryIndex:
        records, _ = self.load(source_root=source_root, verify_derived=verify_derived)
        return MemoryIndex(records)

    def apply_proposals(
        self,
        proposals: list[Proposal],
        *,
        trusted_role: str | None = None,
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
                    base_records,
                    proposals,
                    applied_proposal_ids=applied_ids,
                    trusted_role=trusted_role,
                )
                if merged != base_records or applied_ids != before_ids or not self.store_path.exists():
                    self._write_atomic_unlocked(merged, applied_ids, crash_hook=crash_hook)
                return merged, audit_log
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
