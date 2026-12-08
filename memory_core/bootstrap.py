"""Resumable, stdlib-only Release 1 repository memory bootstrap (Issue #14).

Design invariants:
- Single-agent operation is the default; parallel slice discovery is optional.
- Canonical memory (memory/facts.jsonl + memory/episodes.jsonl, or root YAML)
  remains the sole source of truth.
- Journal entries and worker findings are proposals / operational evidence, never
  automatically verified knowledge.
- Reconciliation verifies cited source paths and SHA-256 digests against the live
  worktree and applies proposals through `reconcile_proposals()` with the existing
  trusted-role boundary.
- Deterministic Git inventory only (HEAD, shallow flag, earliest commit, file list);
  no mandatory complete commit-history analysis.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Any

from memory_core.engine import MemoryIndex
from memory_core.store import (
    CorruptStoreError,
    TransactionalMemoryStore,
    compute_file_sha256,
)
from memory_core.writer import Proposal, reconcile_proposals

DEFAULT_JOURNAL_REL = ".grace_bootstrap_journal.jsonl"
IGNORED_DIRS = frozenset({".git", "__pycache__", ".venv", "venv", "node_modules", ".mypy_cache", ".pytest_cache"})
CANONICAL_JSONL = ("memory/facts.jsonl", "memory/episodes.jsonl")


class BootstrapJournalError(RuntimeError):
    """Raised when a bootstrap journal is corrupt or partially truncated."""


def _git_output(repo: Path, *args: str) -> str | None:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout.strip()


def inspect_git_identity(repo: Path) -> dict[str, Any]:
    """Deterministic Git/worktree identity snapshot (no semantic history scan)."""
    root = repo.resolve()
    toplevel = _git_output(root, "rev-parse", "--show-toplevel")
    head = _git_output(root, "rev-parse", "HEAD")
    shallow_raw = _git_output(root, "rev-parse", "--is-shallow-repository")
    roots_raw = _git_output(root, "rev-list", "--max-parents=0", "HEAD")
    status_raw = _git_output(root, "status", "--porcelain")
    return {
        "repo_root": str(root),
        "git_toplevel": toplevel,
        "head_commit": head,
        "is_shallow": shallow_raw == "true",
        "earliest_reachable_commits": roots_raw.splitlines() if roots_raw else [],
        "dirty_entries_count": len(status_raw.splitlines()) if status_raw else 0,
    }


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _append_journal_event(journal_path: Path, event: dict[str, Any]) -> None:
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n"
    with journal_path.open("a", encoding="utf-8") as fh:
        fh.write(line)
        fh.flush()
        os.fsync(fh.fileno())


def read_journal(journal_path: Path) -> list[dict[str, Any]]:
    """Read an append-only JSONL bootstrap journal fail-closed on truncation/corruption."""
    if not journal_path.exists():
        return []
    events: list[dict[str, Any]] = []
    raw = journal_path.read_text(encoding="utf-8")
    for lineno, line in enumerate(raw.splitlines(), start=1):
        if not line.strip():
            raise BootstrapJournalError(f"Blank line in bootstrap journal {journal_path}:{lineno}")
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise BootstrapJournalError(
                f"Corrupt or truncated JSONL in bootstrap journal {journal_path}:{lineno}: {exc}"
            ) from exc
        if not isinstance(obj, dict) or "event" not in obj:
            raise BootstrapJournalError(
                f"Malformed event object in bootstrap journal {journal_path}:{lineno}"
            )
        events.append(obj)
    return events


def inventory_repository_files(repo: Path) -> list[dict[str, Any]]:
    """Cheap deterministic repository file inventory sorted by POSIX relative path."""
    root = repo.resolve()
    items: list[dict[str, Any]] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS)
        cur_dir = Path(dirpath)
        for fname in sorted(filenames):
            if fname.endswith(".lock") or fname.endswith(".tmp") or fname == DEFAULT_JOURNAL_REL:
                continue
            fpath = cur_dir / fname
            if fpath.is_symlink() or not fpath.is_file():
                continue
            rel = fpath.relative_to(root).as_posix()
            if rel in {"memory/store.jsonl", "memory/store.jsonl.lock"}:
                continue
            data = fpath.read_bytes()
            items.append({
                "path": rel,
                "size_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            })
    items.sort(key=lambda x: x["path"])
    return items


def bootstrap_init(
    repo: Path,
    *,
    storage: str,
    tracking: str,
    journal_path: Path | None = None,
) -> dict[str, Any]:
    """Initialize explicit opt-in storage and pinned repo identity in the journal."""
    if storage not in {"jsonl", "yaml"}:
        raise ValueError(f"Unsupported storage format: {storage!r}")
    if tracking not in {"tracked", "local"}:
        raise ValueError(f"Unsupported tracking mode: {tracking!r}")

    root = repo.resolve()
    jpath = journal_path or (root / DEFAULT_JOURNAL_REL)
    identity = inspect_git_identity(root)
    created: list[str] = []
    preserved: list[str] = []
    warnings: list[str] = []

    if storage == "jsonl":
        for rel in CANONICAL_JSONL:
            p = root / rel
            if p.exists():
                preserved.append(rel)
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("", encoding="utf-8")
                created.append(rel)
        # Rebuild derived cache from canonical files
        records, digests = _read_canonical_jsonl(root)
        store_path = root / "memory" / "store.jsonl"
        TransactionalMemoryStore(
            store_path, storage_mode="derived", expected_sources=CANONICAL_JSONL
        ).write_derived_cache(records, digests, source_root=None)
    else:
        repo_name = root.name
        for rel, key in (("FACTS.yaml", "facts"), ("REASONING_BANK.yaml", "episodes")):
            p = root / rel
            if p.exists():
                preserved.append(rel)
            else:
                p.write_text(
                    f"schema_version: 1\nrepository: {repo_name}\n{key}: []\n",
                    encoding="utf-8",
                )
                created.append(rel)

    if tracking == "local":
        ignore_targets = (
            ["/memory/facts.jsonl", "/memory/episodes.jsonl", "/memory/store.jsonl", "/memory/store.jsonl.lock"]
            if storage == "jsonl"
            else ["/FACTS.yaml", "/REASONING_BANK.yaml"]
        )
        # Check if any target is already tracked in Git
        for rel in (CANONICAL_JSONL if storage == "jsonl" else ("FACTS.yaml", "REASONING_BANK.yaml")):
            tracked = _git_output(root, "ls-files", rel)
            if tracked:
                warnings.append(
                    f"{rel} is already tracked in Git; adding .gitignore entries alone will not untrack it."
                )
        gitignore = root / ".gitignore"
        existing_lines = gitignore.read_text(encoding="utf-8").splitlines() if gitignore.exists() else []
        to_add = [entry for entry in ignore_targets if entry not in existing_lines]
        if to_add:
            new_text = ("\n".join(existing_lines + to_add) + "\n") if existing_lines else ("\n".join(to_add) + "\n")
            _atomic_write_text(gitignore, new_text)

    event = {
        "event": "init",
        "storage": storage,
        "tracking": tracking,
        "identity": identity,
        "created": created,
        "preserved": preserved,
        "warnings": warnings,
    }
    _append_journal_event(jpath, event)
    return {"status": "ok", "journal": str(jpath), **event}


def bootstrap_plan(
    repo: Path,
    *,
    journal_path: Path | None = None,
    slice_size: int = 20,
    max_slices: int = 50,
) -> dict[str, Any]:
    """Build deterministic bounded discovery slices and checkpoint them to the journal."""
    if slice_size <= 0 or max_slices <= 0:
        raise ValueError("slice_size and max_slices must be positive integers")
    root = repo.resolve()
    jpath = journal_path or (root / DEFAULT_JOURNAL_REL)
    files = inventory_repository_files(root)
    slices: list[dict[str, Any]] = []
    for idx in range(0, len(files), slice_size):
        if len(slices) >= max_slices:
            break
        chunk = files[idx:idx + slice_size]
        slices.append({
            "slice_id": f"S-{len(slices) + 1:03d}",
            "paths": [f["path"] for f in chunk],
            "file_count": len(chunk),
            "total_bytes": sum(f["size_bytes"] for f in chunk),
        })
    truncated_files = max(0, len(files) - sum(s["file_count"] for s in slices))
    event = {
        "event": "plan",
        "total_files": len(files),
        "slice_size": slice_size,
        "max_slices": max_slices,
        "truncated_files": truncated_files,
        "slices": slices,
    }
    _append_journal_event(jpath, event)
    return {"status": "ok", "journal": str(jpath), **event}


def bootstrap_record_slice(
    *,
    journal_path: Path,
    slice_id: str,
    findings: dict[str, Any],
    worker_id: str = "single-agent",
) -> dict[str, Any]:
    """Append structured worker findings for one discovery slice to the journal."""
    proposals = findings.get("proposals", [])
    unresolved = findings.get("unresolved_evidence", [])
    if not isinstance(proposals, list) or not isinstance(unresolved, list):
        raise ValueError("findings must contain list fields 'proposals' and 'unresolved_evidence'")
    event = {
        "event": "slice_findings",
        "slice_id": slice_id,
        "worker_id": worker_id,
        "proposals": proposals,
        "unresolved_evidence": unresolved,
    }
    _append_journal_event(journal_path, event)
    return {
        "status": "ok",
        "journal": str(journal_path),
        "slice_id": slice_id,
        "proposals_recorded": len(proposals),
        "unresolved_recorded": len(unresolved),
    }


def _read_canonical_jsonl(repo: Path) -> tuple[list[dict], dict[str, str]]:
    records: list[dict] = []
    digests: dict[str, str] = {}
    for rel in CANONICAL_JSONL:
        path = repo / rel
        if not path.is_file():
            raise CorruptStoreError(f"Missing canonical JSONL file: {path}")
        raw = path.read_bytes()
        digests[rel] = hashlib.sha256(raw).hexdigest()
        for lineno, line in enumerate(raw.decode("utf-8").splitlines(), start=1):
            if not line.strip():
                raise CorruptStoreError(f"{path}:{lineno}: blank line")
            rec = json.loads(line)
            if not isinstance(rec, dict) or not isinstance(rec.get("id"), str) or not rec["id"]:
                raise CorruptStoreError(f"{path}:{lineno}: missing string id")
            records.append(rec)
    return records, digests


def _verify_proposal_evidence(repo: Path, prop_dict: dict[str, Any]) -> str | None:
    """Verify cited source paths and SHA-256 digests against live worktree bytes."""
    rec = prop_dict.get("record")
    if not isinstance(rec, dict):
        return None
    sources = rec.get("sources")
    if not isinstance(sources, list) or not sources:
        return "missing_sources"
    root_resolved = repo.resolve()
    for src in sources:
        if not isinstance(src, dict):
            return "malformed_source"
        rel = src.get("path")
        if not rel:
            continue
        target = root_resolved / rel
        try:
            target.resolve().relative_to(root_resolved)
        except ValueError:
            return f"source_escapes_repo:{rel}"
        if not target.is_file():
            return f"evidence_missing:{rel}"
        expected_sha = src.get("sha256")
        if expected_sha:
            actual_sha = compute_file_sha256(target)
            if actual_sha != expected_sha:
                return f"evidence_changed:{rel}"
    return None


def bootstrap_reconcile(
    repo: Path,
    *,
    journal_path: Path | None = None,
    trusted_role: str = "worker",
) -> dict[str, Any]:
    """Verify live evidence and reconcile journal proposals into canonical JSONL memory."""
    root = repo.resolve()
    jpath = journal_path or (root / DEFAULT_JOURNAL_REL)
    events = read_journal(jpath)
    storage = "jsonl"
    applied_ids: set[str] = set()
    raw_proposals: list[dict[str, Any]] = []
    unresolved_evidence: list[dict[str, Any]] = []

    for ev in events:
        etype = ev.get("event")
        if etype == "init" and ev.get("storage"):
            storage = ev["storage"]
        elif etype == "reconcile":
            applied_ids.update(ev.get("applied_proposal_ids", ()))
        elif etype == "slice_findings":
            for u in ev.get("unresolved_evidence", ()):
                unresolved_evidence.append({"slice_id": ev.get("slice_id"), "detail": u})
            for p in ev.get("proposals", ()):
                raw_proposals.append(p)

    verified_proposals: list[Proposal] = []
    for item in raw_proposals:
        pid = item.get("proposal_id")
        if pid and pid in applied_ids:
            continue
        ev_err = _verify_proposal_evidence(root, item)
        if ev_err is not None:
            unresolved_evidence.append({
                "proposal_id": pid,
                "record_id": (item.get("record") or {}).get("id"),
                "reason": ev_err,
            })
            continue
        verified_proposals.append(
            Proposal(
                writer_id=item.get("writer_id", "bootstrap-worker"),
                role=item.get("role", "worker"),
                action=item.get("action", "add"),
                record=item.get("record"),
                target_id=item.get("target_id"),
                reason=item.get("reason", ""),
                proposal_id=pid,
            )
        )

    if storage != "jsonl":
        return {
            "status": "ok",
            "storage": storage,
            "verified_proposals_ready": len(verified_proposals),
            "unresolved_evidence": unresolved_evidence,
            "note": "YAML canonical reconciliation requires manual/agent YAML edit; proposals verified only.",
        }

    base_records, _ = _read_canonical_jsonl(root)
    before_applied = set(applied_ids)
    merged, audit_log = reconcile_proposals(
        base_records,
        verified_proposals,
        applied_proposal_ids=applied_ids,
        trusted_role=trusted_role,
    )
    newly_applied = sorted(applied_ids - before_applied)

    if merged != base_records:
        facts = [r for r in merged if not MemoryIndex._is_episode_record(r)]
        episodes = [r for r in merged if MemoryIndex._is_episode_record(r)]
        facts_text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in facts)
        episodes_text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in episodes)
        _atomic_write_text(root / "memory" / "facts.jsonl", facts_text)
        _atomic_write_text(root / "memory" / "episodes.jsonl", episodes_text)
        fresh_records, fresh_digests = _read_canonical_jsonl(root)
        TransactionalMemoryStore(
            root / "memory" / "store.jsonl",
            storage_mode="derived",
            expected_sources=CANONICAL_JSONL,
        ).write_derived_cache(fresh_records, fresh_digests, source_root=None)

    reconcile_event = {
        "event": "reconcile",
        "trusted_role": trusted_role,
        "applied_proposal_ids": newly_applied,
        "records_total": len(merged),
        "unresolved_count": len(unresolved_evidence),
        "audit_log": audit_log,
    }
    _append_journal_event(jpath, reconcile_event)
    return {
        "status": "ok",
        "journal": str(jpath),
        "storage": storage,
        "records_total": len(merged),
        "newly_applied_proposal_ids": newly_applied,
        "unresolved_evidence": unresolved_evidence,
        "audit_log": audit_log,
    }


def bootstrap_status(*, journal_path: Path) -> dict[str, Any]:
    """Report resumable progress, slice coverage, and unresolved evidence from the journal."""
    events = read_journal(journal_path)
    identity: dict[str, Any] | None = None
    storage: str | None = None
    tracking: str | None = None
    planned_slices: list[str] = []
    completed_slices: list[str] = []
    applied_proposal_ids: set[str] = set()
    unresolved_count = 0
    total_files = 0
    truncated_files = 0

    for ev in events:
        etype = ev.get("event")
        if etype == "init":
            identity = ev.get("identity")
            storage = ev.get("storage")
            tracking = ev.get("tracking")
        elif etype == "plan":
            planned_slices = [s["slice_id"] for s in ev.get("slices", ())]
            total_files = ev.get("total_files", 0)
            truncated_files = ev.get("truncated_files", 0)
        elif etype == "slice_findings":
            sid = ev.get("slice_id")
            if sid and sid not in completed_slices:
                completed_slices.append(sid)
            unresolved_count += len(ev.get("unresolved_evidence", ()))
        elif etype == "reconcile":
            applied_proposal_ids.update(ev.get("applied_proposal_ids", ()))
            unresolved_count = ev.get("unresolved_count", unresolved_count)

    completed_set = set(completed_slices)
    pending_slices = [sid for sid in planned_slices if sid not in completed_set]
    return {
        "status": "ok",
        "journal": str(journal_path),
        "initialized": identity is not None,
        "storage": storage,
        "tracking": tracking,
        "identity": identity,
        "total_files": total_files,
        "truncated_files": truncated_files,
        "planned_slices": planned_slices,
        "completed_slices": completed_slices,
        "pending_slices": pending_slices,
        "applied_proposal_ids": sorted(applied_proposal_ids),
        "unresolved_count": unresolved_count,
    }
