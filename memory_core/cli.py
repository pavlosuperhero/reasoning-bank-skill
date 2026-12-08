#!/usr/bin/env python3
"""Standard JSON CLI bridge connecting Agent Skills (`SKILL.md`) to Memory Core v1.

Zero external dependencies (Python standard library only). All commands emit
machine-readable JSON to stdout and fail closed on stale derived caches,
unauthorized mutations, or unchecked verification evidence.
"""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys

from memory_core.bootstrap import (
    BootstrapJournalError,
    DEFAULT_JOURNAL_REL,
    bootstrap_init,
    bootstrap_plan,
    bootstrap_reconcile,
    bootstrap_record_slice,
    bootstrap_status,
)
from memory_core.candidate_previews import render_candidate_previews
from memory_core.engine import (
    EligibilityVerdict,
    MemoryIndex,
    VALID_RESPONSE_SCHEMAS,
    WorktreeState,
)
from memory_core.store import (
    CorruptStoreError,
    StaleDerivedCacheError,
    TransactionalMemoryStore,
    VALID_STORAGE_MODES,
)
from memory_core.writer import Proposal, VALID_ROLES, audit_episode_evidence_preservation


def _parse_versions(items: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in items:
        if "=" not in raw:
            raise ValueError(f"Expected tool=version, got: {raw!r}")
        k, v = raw.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _verdict_to_dict(v: EligibilityVerdict) -> dict:
    return asdict(v)


def _cmd_query(args: argparse.Namespace) -> int:
    response_schema = args.response_schema
    engine_schema = 2 if response_schema == 3 else response_schema
    if engine_schema == 2 and args.allow_unconfirmed_triggers:
        print(
            json.dumps(
                {
                    "status": "invalid_arguments",
                    "response_schema_version": response_schema,
                    "error": (
                        f"--allow-unconfirmed-triggers is not permitted with --response-schema {response_schema}; "
                        "schema v2 requires explicit trigger confirmation for applicable_advice."
                    ),
                },
                indent=2,
            )
        )
        return 2
    claims = None
    if args.claims_json is not None:
        try:
            if engine_schema != 2:
                raise ValueError("--claims-json requires --response-schema 2")
            raw = args.claims_json
            if raw.startswith("@"):
                raw = Path(raw[1:]).read_text(encoding="utf-8")
            claims = json.loads(raw)
            if not isinstance(claims, dict) or not all(isinstance(v, list) for v in claims.values()):
                raise ValueError("expected a JSON object mapping episode IDs to claim arrays")
        except (ValueError, OSError, RecursionError) as exc:
            error = {"status": "invalid_arguments", "error": str(exc)}
            if engine_schema == 2:
                error["response_schema_version"] = response_schema
            print(json.dumps(error, indent=2))
            return 2
    storage_mode = args.storage_mode
    if storage_mode == "auto" and args.source_root:
        storage_mode = "derived"
    store = TransactionalMemoryStore(Path(args.store), storage_mode=storage_mode)
    source_root = Path(args.source_root) if args.source_root else (Path(args.repo) if args.repo else None)
    try:
        records, _ = store.load(source_root=source_root, verify_derived=True)
        idx = MemoryIndex(records)
    except StaleDerivedCacheError as exc:
        err_payload: dict = {"status": "stale_derived_cache", "error": str(exc)}
        if engine_schema == 2:
            err_payload = {"status": "stale_derived_cache", "response_schema_version": response_schema, "error": str(exc)}
        print(json.dumps(err_payload, indent=2))
        return 2
    except CorruptStoreError as exc:
        err_payload = {"status": "corrupt_store", "error": str(exc)}
        if engine_schema == 2:
            err_payload = {"status": "corrupt_store", "response_schema_version": response_schema, "error": str(exc)}
        print(json.dumps(err_payload, indent=2))
        return 4

    versions = _parse_versions(args.version or [])
    confirmed_triggers = set(args.confirm_trigger) if args.confirm_trigger else None
    require_confirmation = not args.allow_unconfirmed_triggers
    if require_confirmation and confirmed_triggers is None:
        confirmed_triggers = set()

    if args.repo:
        state = WorktreeState.from_worktree(
            Path(args.repo),
            records,
            versions=versions,
            changed_paths=set(args.changed or ()),
            trigger_absent_ids=set(args.trigger_absent or ()),
            confirmed_trigger_ids=confirmed_triggers,
        )
    else:
        state = WorktreeState(
            changed_paths=set(args.changed or ()),
            versions=versions,
            trigger_absent_ids=set(args.trigger_absent or ()),
            confirmed_trigger_ids=confirmed_triggers,
        )

    res = idx.query(
        args.task,
        paths=args.path or (),
        symbols=args.symbol or (),
        state=state,
        mode=args.mode,
        max_records=args.max_records,
        max_chars=args.max_chars,
        anchor_dominance=not args.no_anchor_dominance,
        relative_cutoff=args.relative_cutoff,
        require_trigger_confirmation=require_confirmation,
        response_schema=engine_schema,
        applicability_claims=claims,
    )

    if engine_schema == 2:
        payload = {
            "status": "ok",
            "response_schema_version": response_schema,
            "mode": res.mode,
            "budget": {
                "max_records": args.max_records,
                "max_chars": args.max_chars,
                "used_records": res.used_records,
                "used_chars": res.used_chars,
            },
            "selected": [
                MemoryIndex.project_record_v2(
                    rec,
                    EligibilityVerdict(rec["id"], rec.get("status", "active"), "current", None, "verified_current"),
                )
                for rec in res.selected
            ],
            "applicable_advice": [
                MemoryIndex.project_record_v2(rec, verdict, confirmation_basis=res.confirmation_basis_by_id[rec["id"]])
                for rec, verdict in res.applicable_advice
            ],
            "historical": [
                {"record": MemoryIndex.project_record_v2(rec, verdict), "verdict": _verdict_to_dict(verdict)}
                for rec, verdict in res.historical
            ],
            "withheld": [_verdict_to_dict(v) for v in res.withheld],
            "provenance_updates": res.provenance_updates,
        }
    else:
        payload = {
            "status": "ok",
            "mode": res.mode,
            "budget": {"max_records": args.max_records, "max_chars": args.max_chars},
            "selected": [MemoryIndex.project_record(r) for r in res.selected],
            "historical": [
                {"record": MemoryIndex.project_record(rec), "verdict": _verdict_to_dict(verdict)}
                for rec, verdict in res.historical
            ],
            "withheld": [_verdict_to_dict(v) for v in res.withheld],
            "provenance_updates": res.provenance_updates,
        }
    if args.include_retrieval_diagnostics:
        payload["retrieval_exclusions"] = res.retrieval_exclusions
    output = json.dumps(payload, indent=2, ensure_ascii=False)
    if response_schema == 3:
        # Keep the array byte-for-byte identical to the compact budgeted form.
        previews, preview_budget = render_candidate_previews(res)
        output = (
            output.removesuffix("\n}") + ',\n  "candidate_previews": ' + previews
            + ',\n  "preview_budget": ' + json.dumps(preview_budget) + "\n}"
        )
        sys.stdout.buffer.write((output + "\n").encode("utf-8"))
    else:
        print(output)
    return 0


def _cmd_get(args: argparse.Namespace) -> int:
    """Escalation path: return full canonical record(s) that `query` only projected."""
    storage_mode = args.storage_mode
    if storage_mode == "auto" and args.source_root:
        storage_mode = "derived"
    store = TransactionalMemoryStore(Path(args.store), storage_mode=storage_mode)
    source_root = Path(args.source_root) if args.source_root else None
    try:
        records, _ = store.load(source_root=source_root, verify_derived=True)
    except StaleDerivedCacheError as exc:
        print(json.dumps({"status": "stale_derived_cache", "error": str(exc)}, indent=2))
        return 2
    except CorruptStoreError as exc:
        print(json.dumps({"status": "corrupt_store", "error": str(exc)}, indent=2))
        return 4
    requested_ids = list(dict.fromkeys(args.id))
    by_id = {rec.get("id"): rec for rec in records if rec.get("id")}
    if len(requested_ids) == 1:
        rid = requested_ids[0]
        if rid in by_id:
            print(json.dumps({"status": "ok", "record": by_id[rid]}, indent=2, ensure_ascii=False))
            return 0
        print(json.dumps({"status": "not_found", "id": rid}, indent=2))
        return 5
    found = [by_id[rid] for rid in requested_ids if rid in by_id]
    missing = [rid for rid in requested_ids if rid not in by_id]
    if not found:
        print(json.dumps({"status": "not_found", "ids": requested_ids}, indent=2))
        return 5
    print(json.dumps({"status": "ok", "records": found, "not_found": missing}, indent=2, ensure_ascii=False))
    return 0


def _load_proposals_arg(raw: str) -> list[Proposal]:
    text = Path(raw[1:]).read_text(encoding="utf-8") if raw.startswith("@") else raw
    data = json.loads(text)
    items = data if isinstance(data, list) else [data]
    proposals: list[Proposal] = []
    for item in items:
        proposals.append(
            Proposal(
                writer_id=item["writer_id"],
                role=item["role"],
                action=item["action"],
                record=item.get("record"),
                target_id=item.get("target_id"),
                reason=item.get("reason", ""),
                proposal_id=item.get("proposal_id"),
            )
        )
    return proposals


TRUSTED_ROLE_ENV = "MEMORY_CORE_TRUSTED_ROLE"


def _resolve_trusted_role() -> str:
    """Role comes from the host environment, never from a CLI argument the agent can type.

    This CLI is a trusted-local-user tool, not a security boundary: a caller with shell
    access can still set the environment. Real isolation needs the host to own the process.
    """
    role = os.environ.get(TRUSTED_ROLE_ENV, "worker")
    if role not in VALID_ROLES:
        raise SystemExit(f"Invalid {TRUSTED_ROLE_ENV}: {role!r}")
    return role


def _cmd_propose(args: argparse.Namespace) -> int:
    store = TransactionalMemoryStore(Path(args.store), storage_mode=args.storage_mode)
    proposals = _load_proposals_arg(args.proposal_json)
    trusted_role = _resolve_trusted_role()
    try:
        merged, audit_log = store.apply_proposals(
            proposals,
            trusted_role=trusted_role,
        )
    except CorruptStoreError as exc:
        print(json.dumps({"status": "corrupt_store", "error": str(exc)}, indent=2))
        return 4
    except PermissionError as exc:
        print(json.dumps({"status": "permission_denied", "error": str(exc)}, indent=2))
        return 3
    print(
        json.dumps(
            {
                "status": "ok",
                "trusted_role": trusted_role,
                "records_count": len(merged),
                "audit_log": audit_log,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


def _cmd_verify_cache(args: argparse.Namespace) -> int:
    store = TransactionalMemoryStore(Path(args.store), storage_mode="derived")
    source_root = Path(args.source_root) if args.source_root else None
    try:
        digests = store.verify_derived_cache(source_root=source_root)
    except StaleDerivedCacheError as exc:
        print(json.dumps({"status": "stale_derived_cache", "error": str(exc)}, indent=2))
        return 2
    except CorruptStoreError as exc:
        print(json.dumps({"status": "corrupt_store", "error": str(exc)}, indent=2))
        return 4
    print(json.dumps({"status": "ok", "derived_from": digests}, indent=2, ensure_ascii=False))
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    """Audit stored Episodes for evidence and negative-experience preservation."""
    storage_mode = args.storage_mode
    if storage_mode == "auto" and args.source_root:
        storage_mode = "derived"
    store = TransactionalMemoryStore(Path(args.store), storage_mode=storage_mode)
    source_root = Path(args.source_root) if args.source_root else None
    try:
        records, _ = store.load(source_root=source_root, verify_derived=True)
    except StaleDerivedCacheError as exc:
        print(json.dumps({"status": "stale_derived_cache", "error": str(exc)}, indent=2))
        return 2
    except CorruptStoreError as exc:
        print(json.dumps({"status": "corrupt_store", "error": str(exc)}, indent=2))
        return 4
    by_id = {r.get("id"): r for r in records if r.get("id")}
    predecessors: dict[str, dict] = {}
    for rec in records:
        succ = rec.get("superseded_by")
        if succ and succ in by_id:
            predecessors[succ] = rec
    findings: list[str] = []
    episodes_checked = 0
    for rec in records:
        if MemoryIndex._is_episode_record(rec):
            episodes_checked += 1
            findings.extend(
                audit_episode_evidence_preservation(rec, predecessor=predecessors.get(rec.get("id")))
            )
    print(json.dumps({
        "status": "ok",
        "episodes_checked": episodes_checked,
        "findings_count": len(findings),
        "findings": findings,
    }, indent=2, ensure_ascii=False))
    return 0


def _cmd_bootstrap(args: argparse.Namespace) -> int:
    """Resumable Release 1 repository memory bootstrap (Issue #14)."""
    action = args.bootstrap_action
    try:
        if action == "init":
            jpath = Path(args.journal) if args.journal else None
            out = bootstrap_init(
                Path(args.repo),
                storage=args.storage,
                tracking=args.tracking,
                journal_path=jpath,
            )
        elif action == "plan":
            jpath = Path(args.journal) if args.journal else None
            out = bootstrap_plan(
                Path(args.repo),
                journal_path=jpath,
                slice_size=args.slice_size,
                max_slices=args.max_slices,
            )
        elif action == "record-slice":
            raw = args.findings_json
            text = Path(raw[1:]).read_text(encoding="utf-8") if raw.startswith("@") else raw
            findings = json.loads(text)
            out = bootstrap_record_slice(
                repo=Path(args.repo) if args.repo else Path(args.journal).resolve().parent,
                journal_path=Path(args.journal),
                slice_id=args.slice_id,
                findings=findings,
                worker_id=args.worker_id,
            )
        elif action == "reconcile":
            jpath = Path(args.journal) if args.journal else None
            trusted_role = _resolve_trusted_role()
            out = bootstrap_reconcile(
                Path(args.repo),
                journal_path=jpath,
                trusted_role=trusted_role,
            )
        elif action == "status":
            out = bootstrap_status(journal_path=Path(args.journal))
        else:
            print(json.dumps({"status": "invalid_arguments", "error": f"Unknown bootstrap action: {action}"}))
            return 2
    except BootstrapJournalError as exc:
        print(json.dumps({"status": "corrupt_journal", "error": str(exc)}, indent=2))
        return 4
    except CorruptStoreError as exc:
        print(json.dumps({"status": "corrupt_store", "error": str(exc)}, indent=2))
        return 4
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "invalid_arguments", "error": str(exc)}, indent=2))
        return 2
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def _cmd_recover(args: argparse.Namespace) -> int:
    store = TransactionalMemoryStore(Path(args.store))
    removed = store.recover_orphan_temps()
    print(json.dumps({"status": "ok", "removed_orphan_temps": removed}, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    q = sub.add_parser("query", help="Run fail-closed retrieval and store-wide governance")
    q.add_argument("--store", required=True, help="Path to canonical JSON store or derived cache")
    q.add_argument("--storage-mode", choices=VALID_STORAGE_MODES, default="auto",
                   help="Explicit storage mode (default: auto; derived enforced beside canonical JSONL files)")
    q.add_argument("--repo", help="Git worktree root used to compute live SHA-256 digests and missing paths")
    q.add_argument("--source-root", help="Canonical YAML/JSONL root for derived cache freshness check")
    q.add_argument("--task", required=True, help="Task description or query text")
    q.add_argument("--path", action="append", help="Exact repo-relative path anchor (repeatable)")
    q.add_argument("--symbol", action="append", help="Exact symbol anchor (repeatable)")
    q.add_argument("--version", action="append", help="Verified runtime/tool version as tool=ver (repeatable)")
    q.add_argument("--changed", action="append", help="Known modified/dirty repo-relative path (repeatable)")
    q.add_argument("--trigger-absent", action="append", help="Episode ID whose trigger is absent (repeatable)")
    q.add_argument("--claims-json", help="Schema 2/3 Step A claims by episode ID, as JSON or @path")
    q.add_argument("--confirm-trigger", action="append", help="Episode ID whose trigger is confirmed (repeatable)")
    q.add_argument(
        "--allow-unconfirmed-triggers",
        action="store_true",
        help="Opt out of the fail-closed default: episodes without a confirmed trigger may be selected",
    )
    q.add_argument("--mode", choices=("current_evidence", "historical_research"), default="current_evidence")
    q.add_argument(
        "--response-schema",
        type=int,
        choices=(*VALID_RESPONSE_SCHEMAS, 3),
        default=1,
        help="Response JSON schema (1=frozen default; 2=structured evidence; 3=2 with candidate previews)",
    )
    q.add_argument("--max-records", type=int, default=3)
    q.add_argument("--max-chars", type=int, default=1800)
    q.add_argument("--relative-cutoff", type=float, default=0.60)
    q.add_argument("--no-anchor-dominance", action="store_true")
    q.add_argument(
        "--include-retrieval-diagnostics",
        action="store_true",
        help="Include opt-in retrieval_exclusions reasons in JSON output",
    )
    q.set_defaults(func=_cmd_query)

    g = sub.add_parser("get", help="Return full record(s) for ID(s) returned by query")
    g.add_argument("--store", required=True, help="Path to canonical JSON store or derived cache")
    g.add_argument("--storage-mode", choices=VALID_STORAGE_MODES, default="auto",
                   help="Explicit storage mode (default: auto; derived enforced beside canonical JSONL files)")
    g.add_argument("--source-root", help="Canonical YAML/JSONL root for derived cache freshness check")
    g.add_argument("--id", action="append", required=True, help="Record ID (repeatable for batch inspection)")
    g.set_defaults(func=_cmd_get)

    p = sub.add_parser("propose", help="Apply proposals through TransactionalMemoryStore with role boundary")
    p.add_argument("--store", required=True, help="Path to canonical JSON store")
    p.add_argument("--storage-mode", choices=VALID_STORAGE_MODES, default="auto",
                   help="Explicit storage mode (default: auto; derived targets reject direct writes)")
    p.add_argument("--proposal-json", required=True, help="Proposal JSON string or @/path/to/proposals.json")
    p.set_defaults(func=_cmd_propose)

    vc = sub.add_parser("verify-cache", help="Verify derived cache digests against canonical YAML sources")
    vc.add_argument("--store", required=True, help="Path to derived cache JSON")
    vc.add_argument("--source-root", help="Directory containing canonical YAML files")
    vc.set_defaults(func=_cmd_verify_cache)

    au = sub.add_parser("audit", help="Audit episodes for evidence and negative-experience preservation")
    au.add_argument("--store", required=True, help="Path to canonical JSON store or derived cache")
    au.add_argument("--storage-mode", choices=VALID_STORAGE_MODES, default="auto",
                    help="Explicit storage mode (default: auto; derived enforced beside canonical JSONL files)")
    au.add_argument("--source-root", help="Canonical YAML/JSONL root for derived cache freshness check")
    au.set_defaults(func=_cmd_audit)

    bs = sub.add_parser("bootstrap", help="Resumable Release 1 repository memory bootstrap (#14)")
    bs_sub = bs.add_subparsers(dest="bootstrap_action", required=True)

    bs_init = bs_sub.add_parser("init", help="Initialize opt-in storage and pinned repo identity")
    bs_init.add_argument("--repo", required=True, help="Target Git repository root")
    bs_init.add_argument("--storage", choices=("jsonl", "yaml"), required=True)
    bs_init.add_argument("--tracking", choices=("tracked", "local"), required=True)
    bs_init.add_argument("--journal", help=f"Journal path (default: <repo>/{DEFAULT_JOURNAL_REL})")
    bs_init.set_defaults(func=_cmd_bootstrap)

    bs_plan = bs_sub.add_parser("plan", help="Create deterministic bounded discovery slices")
    bs_plan.add_argument("--repo", required=True, help="Target Git repository root")
    bs_plan.add_argument("--journal", help=f"Journal path (default: <repo>/{DEFAULT_JOURNAL_REL})")
    bs_plan.add_argument("--slice-size", type=int, default=20)
    bs_plan.add_argument("--max-slices", type=int, default=50)
    bs_plan.set_defaults(func=_cmd_bootstrap)

    bs_rec = bs_sub.add_parser("record-slice", help="Record structured findings for one discovery slice")
    bs_rec.add_argument("--repo", help="Target Git repository root (defaults to journal parent)")
    bs_rec.add_argument("--journal", required=True, help="Journal path")
    bs_rec.add_argument("--slice-id", required=True, help="Slice ID from plan")
    bs_rec.add_argument("--findings-json", required=True, help="Findings JSON string or @path")
    bs_rec.add_argument("--worker-id", default="single-agent")
    bs_rec.set_defaults(func=_cmd_bootstrap)

    bs_recon = bs_sub.add_parser("reconcile", help="Verify live evidence and reconcile journal proposals")
    bs_recon.add_argument("--repo", required=True, help="Target Git repository root")
    bs_recon.add_argument("--journal", help=f"Journal path (default: <repo>/{DEFAULT_JOURNAL_REL})")
    bs_recon.set_defaults(func=_cmd_bootstrap)

    bs_stat = bs_sub.add_parser("status", help="Report slice coverage, pending slices, and unresolved evidence")
    bs_stat.add_argument("--journal", required=True, help="Journal path")
    bs_stat.set_defaults(func=_cmd_bootstrap)

    rec = sub.add_parser("recover", help="Safely remove orphan .tmp files under exclusive POSIX lock")
    rec.add_argument("--store", required=True, help="Path to JSON store")
    rec.set_defaults(func=_cmd_recover)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
