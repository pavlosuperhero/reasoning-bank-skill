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
import re
import subprocess
import tempfile
from typing import Any

import fcntl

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
CANONICAL_YAML = ("FACTS.yaml", "REASONING_BANK.yaml")
TRANSACTION_MANIFEST = ".grace_canonical_transaction.json"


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


def _validated_journal_events(journal_path: Path, root: Path, *, required: bool) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Require an initialized journal pinned to this exact repository/worktree."""
    if not journal_path.is_file():
        if required:
            raise BootstrapJournalError(f"Bootstrap journal is not initialized: {journal_path}")
        return [], {}
    events = read_journal(journal_path)
    init_events = [event for event in events if event.get("event") == "init"]
    if not init_events:
        raise BootstrapJournalError(f"Bootstrap journal has no initialization event: {journal_path}")
    identity = init_events[-1].get("identity")
    if not isinstance(identity, dict):
        raise BootstrapJournalError(f"Bootstrap journal has no repository identity: {journal_path}")
    current = inspect_git_identity(root)
    pinned_root = identity.get("repo_root")
    pinned_toplevel = identity.get("git_toplevel")
    if pinned_root != str(root) or pinned_toplevel != current.get("git_toplevel") or not current.get("git_toplevel"):
        raise BootstrapJournalError("Bootstrap journal belongs to a different or uninitialized repository/worktree")
    if identity.get("head_commit") != current.get("head_commit"):
        raise BootstrapJournalError("Bootstrap journal repository HEAD changed; reinitialize before continuing")
    return events, init_events[-1]


def _canonical_transaction_path(root: Path) -> Path:
    return root / "memory" / TRANSACTION_MANIFEST


def _recover_canonical_transaction(root: Path) -> None:
    """Roll forward an interrupted two-file canonical JSONL update."""
    manifest_path = _canonical_transaction_path(root)
    if not manifest_path.exists():
        return
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = manifest["files"]
        if not isinstance(entries, dict) or set(entries) != set(CANONICAL_JSONL):
            raise ValueError("invalid file set")
        for rel, entry in entries.items():
            data = entry["content"].encode("utf-8")
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise ValueError(f"invalid digest for {rel}")
        for rel, entry in entries.items():
            _atomic_write_text(root / rel, entry["content"])
        manifest_path.unlink()
        fd = os.open(str(manifest_path.parent), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except Exception as exc:
        raise CorruptStoreError(f"Cannot recover interrupted canonical reconciliation: {exc}") from exc


def _write_canonical_transaction(root: Path, facts_text: str, episodes_text: str) -> None:
    files = {"memory/facts.jsonl": facts_text, "memory/episodes.jsonl": episodes_text}
    manifest = {"version": 1, "files": {
        rel: {"content": content, "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest()}
        for rel, content in files.items()
    }}
    _atomic_write_text(_canonical_transaction_path(root), json.dumps(manifest, ensure_ascii=False, sort_keys=True) + "\n")
    _recover_canonical_transaction(root)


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
    events, _ = _validated_journal_events(jpath, root, required=False)
    if events:
        raise BootstrapJournalError(f"Bootstrap is already initialized: {jpath}")
    if storage == "jsonl" and any((root / rel).exists() for rel in CANONICAL_YAML):
        raise BootstrapJournalError("YAML canonical memory already exists; refusing to create a second storage format")
    if storage == "yaml" and any((root / rel).exists() for rel in CANONICAL_JSONL):
        raise BootstrapJournalError("JSONL canonical memory already exists; refusing to create a second storage format")
    identity = inspect_git_identity(root)
    if not identity.get("git_toplevel") or not identity.get("head_commit"):
        raise BootstrapJournalError("Bootstrap init requires an initialized Git repository with a commit")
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
    _validated_journal_events(jpath, root, required=True)
    files = inventory_repository_files(root)
    slices: list[dict[str, Any]] = []
    previous_plans = [event for event in _validated_journal_events(jpath, root, required=True)[0] if event.get("event") == "plan"]
    previous_signatures = {
        item.get("slice_id"): hashlib.sha256(json.dumps(item.get("files", item.get("paths", [])), sort_keys=True).encode("utf-8")).hexdigest()
        for plan_event in previous_plans for item in plan_event.get("slices", ())
    }
    for idx in range(0, len(files), slice_size):
        if len(slices) >= max_slices:
            break
        chunk = files[idx:idx + slice_size]
        base_id = f"S-{len(slices) + 1:03d}"
        signature = hashlib.sha256(json.dumps(chunk, sort_keys=True).encode("utf-8")).hexdigest()
        slice_id = base_id if previous_signatures.get(base_id) in {None, signature} else f"{base_id}-R{len(previous_plans) + 1}"
        slices.append({
            "slice_id": slice_id,
            "paths": [f["path"] for f in chunk],
            "files": chunk,
            "file_count": len(chunk),
            "total_bytes": sum(f["size_bytes"] for f in chunk),
        })
    truncated_files = max(0, len(files) - sum(s["file_count"] for s in slices))
    event = {
        "event": "plan",
        "plan_id": hashlib.sha256(json.dumps({"files": files, "slice_size": slice_size, "max_slices": max_slices}, sort_keys=True).encode("utf-8")).hexdigest(),
        "slice_size": slice_size,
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
    repo: Path,
    journal_path: Path,
    slice_id: str,
    findings: dict[str, Any],
    worker_id: str = "single-agent",
) -> dict[str, Any]:
    """Append structured worker findings for one discovery slice to the journal."""
    root = repo.resolve()
    events, _ = _validated_journal_events(journal_path, root, required=True)
    plans = [event for event in events if event.get("event") == "plan"]
    if not plans:
        raise BootstrapJournalError("Cannot record slice before planning")
    current_plan = plans[-1]
    plan_id = current_plan.get("plan_id")
    completed = {
        event.get("slice_id") for event in events
        if event.get("event") == "slice_findings" and event.get("plan_id") == plan_id
    }
    current_slices = {item.get("slice_id"): item for item in current_plan.get("slices", ())}
    current_ids = set(current_slices)
    if slice_id not in current_ids:
        raise BootstrapJournalError(f"Slice {slice_id!r} is not part of the current plan")
    if slice_id in completed:
        raise BootstrapJournalError(f"Slice {slice_id!r} is already complete")
    all_findings = [event for event in events if event.get("event") == "slice_findings" and event.get("slice_id") == slice_id]
    if any(event.get("plan_id") != plan_id for event in all_findings):
        raise BootstrapJournalError(f"Slice {slice_id!r} was completed under an older plan")
    proposals = findings.get("proposals", [])
    unresolved = findings.get("unresolved_evidence", [])
    if not isinstance(proposals, list) or not isinstance(unresolved, list):
        raise ValueError("findings must contain list fields 'proposals' and 'unresolved_evidence'")
    event = {
        "event": "slice_findings",
        "slice_id": slice_id,
        "plan_id": plan_id,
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
        if not isinstance(rel, str) or not rel or Path(rel).is_absolute() or ".." in Path(rel).parts:
            return "invalid_source_path"
        expected_sha = src.get("sha256")
        if not isinstance(expected_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha):
            return f"missing_or_invalid_sha256:{rel}"
        target = root_resolved / rel
        try:
            target.resolve().relative_to(root_resolved)
        except ValueError:
            return f"source_escapes_repo:{rel}"
        if not target.is_file():
            return f"evidence_missing:{rel}"
        actual_sha = compute_file_sha256(target)
        if actual_sha != expected_sha.lower():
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
    events, init_event = _validated_journal_events(jpath, root, required=True)
    storage = init_event.get("storage")
    plans = [event for event in events if event.get("event") == "plan"]
    active_plan_id = plans[-1].get("plan_id") if plans else None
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
            if ev.get("plan_id") != active_plan_id:
                unresolved_evidence.append({
                    "slice_id": ev.get("slice_id"),
                    "reason": "stale_plan_findings",
                })
                continue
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

    store = TransactionalMemoryStore(
        root / "memory" / "store.jsonl", storage_mode="derived", expected_sources=CANONICAL_JSONL
    )
    store.lock_path.parent.mkdir(parents=True, exist_ok=True)
    with store.lock_path.open("a+", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        try:
            _recover_canonical_transaction(root)
            base_records, _ = _read_canonical_jsonl(root)
            current_applied = set(applied_ids)
            before_applied = set(current_applied)
            merged, audit_log = reconcile_proposals(
                base_records,
                verified_proposals,
                applied_proposal_ids=current_applied,
                trusted_role=trusted_role,
            )
            newly_applied = sorted(current_applied - before_applied)

            if merged != base_records:
                facts = [r for r in merged if not MemoryIndex._is_episode_record(r)]
                episodes = [r for r in merged if MemoryIndex._is_episode_record(r)]
                facts_text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in facts)
                episodes_text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in episodes)
                _write_canonical_transaction(root, facts_text, episodes_text)
                fresh_records, fresh_digests = _read_canonical_jsonl(root)
                # Existing store lock is held; write cache through its established atomic writer.
                store._write_atomic_unlocked(fresh_records, set(), derived_from=fresh_digests)
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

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
    if not journal_path.is_file():
        raise BootstrapJournalError(f"Bootstrap journal is not initialized: {journal_path}")
    events = read_journal(journal_path)
    identity: dict[str, Any] | None = None
    storage: str | None = None
    tracking: str | None = None
    planned_slices: list[str] = []
    plan_fingerprints: dict[str, str] = {}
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
            active_plan_id = ev.get("plan_id")
            planned_slices = [s["slice_id"] for s in ev.get("slices", ())]
            plan_fingerprints = {
                s["slice_id"]: hashlib.sha256(json.dumps(s.get("files", s.get("paths", [])), sort_keys=True).encode("utf-8")).hexdigest()
                for s in ev.get("slices", ())
            }
            total_files = ev.get("total_files", 0)
            truncated_files = ev.get("truncated_files", 0)
        elif etype == "slice_findings":
            sid = ev.get("slice_id")
            if sid and ev.get("plan_id") == locals().get("active_plan_id") and sid not in completed_slices:
                completed_slices.append(sid)
            unresolved_count += len(ev.get("unresolved_evidence", ()))
        elif etype == "reconcile":
            applied_proposal_ids.update(ev.get("applied_proposal_ids", ()))
            unresolved_count = ev.get("unresolved_count", unresolved_count)

    if identity is None:
        raise BootstrapJournalError(f"Bootstrap journal has no initialization event: {journal_path}")
    if planned_slices:
        completed_slices = [sid for sid in completed_slices if sid in set(planned_slices)]
        latest_plan_id = [event for event in events if event.get("event") == "plan"][-1].get("plan_id")
        completed_slices = [
            sid for sid in completed_slices
            if any(e.get("event") == "slice_findings" and e.get("slice_id") == sid and e.get("plan_id") == latest_plan_id for e in events)
        ]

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
