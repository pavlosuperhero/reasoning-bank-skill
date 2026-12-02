"""Crash-safe, lock-serialized, idempotent JSON / JSONL persistence for MemoryCore (stdlib-only, POSIX).

Formats (chosen by file extension, same guarantees):
- `*.json`: one JSON object `{"schema_version", "storage_mode", "applied_proposal_ids", "record_count", "records_sha256", "records", ...}`.
- `*.jsonl`: line 1 is `{"_header": {"schema_version", "storage_mode", "applied_proposal_ids", "record_count", "records_sha256", ...}}`,
  every following line is exactly one record. The whole file is still replaced atomically, so
  `records`, `applied_proposal_ids`, `record_count`, and `records_sha256` remain ONE snapshot.
  An existing empty, headerless, truncated, record-count/digest-mismatched, or duplicate-ID file
  raises `CorruptStoreError`; a missing file is treated as a new store only in standalone mode.

Platform scope:
- POSIX-oriented (macOS/Linux): uses `fcntl.flock` for cross-process serialization and
  `os.fsync` on both the temp file and parent directory after `os.replace`. Non-POSIX
  platforms (e.g., Windows) require a separate locking/durability adapter.

Single-source-of-truth contract:
- Use this store either as the sole canonical store (`storage_mode="standalone"`, Mode 2:
  zero-dependency runtime) OR as a read-only derived cache built from canonical YAML or JSONL
  sources (`storage_mode="derived"`, marked with `"derived_from": {...}` digests).
- In `"auto"` mode (default), a store path sitting alongside canonical repo-memory JSONL files
  (`facts.jsonl` / `episodes.jsonl`) is automatically enforced as `"derived"` even before its
  first build. Direct `apply_proposals()` mutations against a derived-cache target raise
  `PermissionError` whether or not the cache file exists yet, and reads (`load()` / `build_index()`
  / `verify_derived_cache()`) fail closed with `StaleDerivedCacheError` whenever the cache is
  missing, lacks required canonical sources, or any canonical source digest has drifted.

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


VALID_STORAGE_MODES = ("auto", "standalone", "derived")
CANONICAL_JSONL_FILENAMES = ("facts.jsonl", "episodes.jsonl")


class CorruptStoreError(RuntimeError):
    """Raised when an existing store file is empty, truncated, or not a valid payload."""


class StaleDerivedCacheError(RuntimeError):
    """Raised when a derived cache is missing, incomplete, or its canonical sources changed."""


_CANONICAL_JSON_ENCODE = json.JSONEncoder(
    sort_keys=True, separators=(",", ":"), ensure_ascii=False
).encode


def compute_file_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest of a file on disk using bounded chunked reads."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while chunk := fh.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def compute_records_sha256(records: list[dict]) -> str:
    """Compute a deterministic SHA-256 hex digest over the ordered record list (streaming O(1) extra memory)."""
    digest = hashlib.sha256()
    encode = _CANONICAL_JSON_ENCODE
    for rec in records:
        digest.update(encode(rec).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _fsync_directory(directory: Path) -> None:
    """Persist directory entry rename durability on POSIX filesystems."""
    dir_fd = os.open(str(directory), os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


class TransactionalMemoryStore:
    """File-backed atomic store with exclusive cross-process locking and idempotency."""

    def __init__(
        self,
        store_path: Path,
        *,
        storage_mode: str = "auto",
        expected_sources: tuple[str, ...] | list[str] | None = None,
    ):
        if storage_mode not in VALID_STORAGE_MODES:
            raise ValueError(f"Invalid storage_mode {storage_mode!r}; expected one of {VALID_STORAGE_MODES}")
        self.store_path = Path(store_path)
        self.lock_path = self.store_path.with_suffix(self.store_path.suffix + ".lock")
        self.storage_mode = storage_mode
        self.expected_sources: tuple[str, ...] | None = (
            tuple(expected_sources) if expected_sources is not None else None
        )

    @property
    def _is_jsonl(self) -> bool:
        return self.store_path.suffix == ".jsonl"

    def _is_canonical_jsonl_target(self) -> bool:
        """True if store_path targets a reserved Git-tracked canonical JSONL filename."""
        return self.store_path.name in CANONICAL_JSONL_FILENAMES

    def _canonical_jsonl_siblings(self) -> tuple[Path, ...]:
        """Return canonical repo-memory JSONL files in the same directory as this store, if any."""
        if self._is_canonical_jsonl_target():
            return ()
        parent = self.store_path.parent
        if not parent.is_dir():
            return ()
        return tuple(parent / name for name in CANONICAL_JSONL_FILENAMES if (parent / name).is_file())

    def _effective_storage_mode(self) -> str:
        if self.storage_mode == "derived":
            return "derived"
        if self.storage_mode == "standalone":
            return "standalone"
        if self._canonical_jsonl_siblings():
            return "derived"
        return "standalone"

    def _validate_payload_unlocked(
        self,
        payload: dict,
        *,
        is_jsonl: bool,
        actual_count: int | None = None,
        actual_sha256: str | None = None,
    ) -> None:
        where = str(self.store_path)
        sv = payload.get("schema_version")
        if is_jsonl or "schema_version" in payload:
            if isinstance(sv, bool) or sv != 1:
                raise CorruptStoreError(f"Store has invalid schema_version {sv!r}: {where}")

        applied = payload.get("applied_proposal_ids")
        if applied is not None:
            if not isinstance(applied, list) or not all(isinstance(x, str) for x in applied):
                raise CorruptStoreError(f"Store has invalid applied_proposal_ids: {where}")

        sm = payload.get("storage_mode")
        if sm is not None and sm not in ("standalone", "derived"):
            raise CorruptStoreError(f"Store has invalid storage_mode {sm!r}: {where}")

        if "derived_from" in payload:
            df = payload["derived_from"]
            if (
                not isinstance(df, dict)
                or not df
                or not all(isinstance(k, str) and k and isinstance(v, str) and v for k, v in df.items())
            ):
                raise CorruptStoreError(f"Store has invalid derived_from header: {where}")

        if sm == "derived" and "derived_from" not in payload:
            raise CorruptStoreError(f"Derived store header missing derived_from digests: {where}")

        records = payload.get("records")
        if actual_count is None:
            if not isinstance(records, list):
                raise CorruptStoreError(f"Existing store has an invalid payload shape: {where}")
            count = len(records)
        else:
            count = actual_count

        require_integrity = is_jsonl or ("derived_from" in payload) or (sm == "derived")
        if require_integrity or "record_count" in payload:
            rc = payload.get("record_count")
            if isinstance(rc, bool) or not isinstance(rc, int) or rc != count:
                raise CorruptStoreError(
                    f"Store record_count mismatch (header={rc!r}, actual={count}): {where}"
                )

        if require_integrity or "records_sha256" in payload:
            rsha = payload.get("records_sha256")
            expected = actual_sha256 if actual_sha256 is not None else compute_records_sha256(records)
            if not isinstance(rsha, str) or len(rsha) != 64 or rsha != expected:
                raise CorruptStoreError(
                    f"Store records_sha256 mismatch (snapshot truncated or modified?): {where}"
                )

    def _read_payload_unlocked(self, *, require_derived: bool = False, collect_records: bool = True) -> dict:
        effective_derived = require_derived or (self._effective_storage_mode() == "derived")
        if not self.store_path.exists():
            if effective_derived:
                raise StaleDerivedCacheError(
                    f"Derived cache missing: {self.store_path}. Rebuild derived cache from canonical sources."
                )
            if self._is_canonical_jsonl_target():
                raise CorruptStoreError(
                    f"Canonical JSONL file is not a TransactionalMemoryStore: {self.store_path}"
                )
            return {"schema_version": 1, "storage_mode": "standalone", "applied_proposal_ids": [], "records": []}
        if self._is_jsonl:
            payload, count, digest = self._read_jsonl_streaming_unlocked(collect_records=collect_records)
            self._validate_payload_unlocked(payload, is_jsonl=True, actual_count=count, actual_sha256=digest)
            return payload
        raw = self.store_path.read_text(encoding="utf-8")
        if not raw.strip():
            raise CorruptStoreError(f"Existing store is empty (truncated?): {self.store_path}")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise CorruptStoreError(f"Existing store is not valid JSON: {self.store_path}: {exc}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("records"), list):
            raise CorruptStoreError(f"Existing store has an invalid payload shape: {self.store_path}")
        self._validate_payload_unlocked(payload, is_jsonl=False)
        return payload

    def _read_jsonl_streaming_unlocked(self, *, collect_records: bool = True) -> tuple[dict, int, str]:
        where = str(self.store_path)
        records: list[dict] = []
        seen: set[str] = set()
        digest = hashlib.sha256()
        count = 0
        with self.store_path.open("r", encoding="utf-8") as fh:
            first_raw = fh.readline()
            if not first_raw or not first_raw.strip():
                raise CorruptStoreError(f"Existing store is empty (truncated?): {where}")
            first_line = first_raw[:-1] if first_raw.endswith("\n") else first_raw
            try:
                first = json.loads(first_line)
            except json.JSONDecodeError as exc:
                raise CorruptStoreError(f"JSONL store line 1 is not valid JSON: {where}: {exc}") from exc
            if not isinstance(first, dict) or set(first.keys()) != {"_header"} or not isinstance(first["_header"], dict):
                raise CorruptStoreError(f"JSONL store has invalid _header on line 1: {where}")
            header = first["_header"]
            for n, raw_line in enumerate(fh, start=2):
                line = raw_line[:-1] if raw_line.endswith("\n") else raw_line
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
                digest.update(_CANONICAL_JSON_ENCODE(rec).encode("utf-8"))
                digest.update(b"\n")
                count += 1
                if collect_records:
                    records.append(rec)
        payload = dict(header)
        payload["records"] = records
        payload.setdefault("applied_proposal_ids", [])
        return payload, count, digest.hexdigest()

    def _verify_derived_freshness_unlocked(
        self,
        payload: dict,
        *,
        source_root: Path | None = None,
        require_derived: bool = False,
    ) -> None:
        effective_derived = require_derived or (self._effective_storage_mode() == "derived")
        derived_from = payload.get("derived_from")
        if not derived_from:
            if effective_derived:
                raise StaleDerivedCacheError(
                    f"Store is not a valid derived cache (missing derived_from): {self.store_path}. "
                    "Rebuild derived cache from canonical sources."
                )
            return
        if source_root is not None:
            base_dir = Path(source_root)
        elif payload.get("source_root"):
            base_dir = Path(payload["source_root"])
        else:
            base_dir = self.store_path.parent

        verified_resolved: set[Path] = set()
        verified_keys: set[str] = set()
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
            verified_resolved.add(src_path.resolve())
            verified_keys.add(rel_path)

        if self.expected_sources is not None:
            for req in self.expected_sources:
                req_p = Path(req)
                req_resolved = (req_p if req_p.is_absolute() else (base_dir / req_p)).resolve()
                if req not in verified_keys and req_resolved not in verified_resolved:
                    raise StaleDerivedCacheError(
                        f"Derived cache missing required canonical source {req!r}: {self.store_path}. "
                        "Rebuild derived cache from canonical sources."
                    )
        elif effective_derived:
            for sib in self._canonical_jsonl_siblings():
                if sib.resolve() not in verified_resolved:
                    raise StaleDerivedCacheError(
                        f"Derived cache does not cover canonical source {sib}: {self.store_path}. "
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
            "storage_mode": "derived" if derived_from is not None else "standalone",
            "applied_proposal_ids": sorted(applied_ids),
            "record_count": len(records),
            "records_sha256": compute_records_sha256(records),
            "records": records,
        }
        if derived_from is not None:
            payload["derived_from"] = dict(derived_from)
            if source_root is not None:
                payload["source_root"] = str(Path(source_root).resolve())
        fd, tmp_name = tempfile.mkstemp(
            dir=self.store_path.parent,
            prefix=f".{self.store_path.name}.",
            suffix=".tmp",
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                if self._is_jsonl:
                    header = {k: v for k, v in payload.items() if k != "records"}
                    fh.write(json.dumps({"_header": header}, ensure_ascii=False))
                    fh.write("\n")
                    for r in records:
                        fh.write(json.dumps(r, ensure_ascii=False))
                        fh.write("\n")
                else:
                    fh.write(json.dumps(payload, indent=2, ensure_ascii=False))
                    fh.write("\n")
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
        """Atomically rebuild a read-only derived cache from canonical source digests."""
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
        """Verify that a derived cache exists, is intact, and matches its canonical source files on disk."""
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_SH)
            try:
                payload = self._read_payload_unlocked(require_derived=True, collect_records=False)
                self._verify_derived_freshness_unlocked(payload, source_root=source_root, require_derived=True)
                return dict(payload["derived_from"])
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
        if self._is_canonical_jsonl_target():
            raise PermissionError(
                f"Refusing to mutate canonical JSONL file directly via TransactionalMemoryStore: {self.store_path}. "
                "Edit canonical JSONL sources directly and rebuild the derived cache."
            )
        if self._effective_storage_mode() == "derived" or self._canonical_jsonl_siblings():
            raise PermissionError(
                "Refusing to mutate derived cache target; update canonical sources and rebuild cache."
            )
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            try:
                payload = self._read_payload_unlocked()
                if payload.get("derived_from") or payload.get("storage_mode") == "derived":
                    raise PermissionError(
                        "Refusing to mutate derived cache; update canonical sources and rebuild cache."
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
