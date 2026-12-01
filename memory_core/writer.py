"""Deterministic coordinator reconciliation for sequential and concurrent writers (P5)."""
from copy import deepcopy
from dataclasses import dataclass


@dataclass(frozen=True)
class Proposal:
    writer_id: str
    role: str  # "worker" | "owner" | "coordinator"
    action: str  # "add" | "supersede" | "flag_needs_verification"
    record: dict | None = None
    target_id: str | None = None
    reason: str = ""
    proposal_id: str | None = None


def reconcile_proposals(
    base_records: list[dict],
    proposals: list[Proposal],
    applied_proposal_ids: set[str] | None = None,
) -> tuple[list[dict], list[str]]:
    """Reconcile concurrent/sequential memory proposals without silent overwrites.

    Invariants enforced:
    - Parallel workers never silently overwrite an existing active record or earlier episode observation.
    - Any worker may flag a record `needs_verification` (fail closed).
    - Only `owner` or `coordinator` may promote a record to `active` or mark a predecessor `superseded`.
    - Worker-proposed new facts default to `candidate` until owner confirmation.
    - Concurrent active proposals on the same `conflict_key` with different values are BOTH preserved
      so store-wide compatibility abstains until resolved by the owner.
    - Existing unknown fields on superseded records are preserved verbatim.
    - Replaying an already-applied `proposal_id` is an idempotent no-op.
    """
    store = {r["id"]: deepcopy(r) for r in base_records}
    order = [r["id"] for r in base_records]
    audit_log: list[str] = []
    seen_pids = applied_proposal_ids if applied_proposal_ids is not None else set()

    # Deterministic processing order: flag_needs_verification -> supersede -> add
    priority = {"flag_needs_verification": 0, "supersede": 1, "add": 2}
    ordered = sorted(
        proposals,
        key=lambda p: (priority.get(p.action, 9), p.writer_id, p.target_id or "", p.proposal_id or ""),
    )

    for prop in ordered:
        if prop.proposal_id and prop.proposal_id in seen_pids:
            audit_log.append(f"SKIPPED idempotent replay of proposal_id={prop.proposal_id}")
            continue

        if prop.action == "flag_needs_verification":
            tid = prop.target_id
            if tid and tid in store:
                store[tid]["needs_verification_flag"] = True
                if prop.proposal_id:
                    seen_pids.add(prop.proposal_id)
                audit_log.append(f"{prop.writer_id} flagged {tid} needs_verification ({prop.reason})")
            continue

        if prop.action == "supersede":
            if prop.role not in {"owner", "coordinator"}:
                audit_log.append(f"REJECTED supersede by {prop.writer_id}: requires owner/coordinator role")
                continue
            tid = prop.target_id
            new_rec = deepcopy(prop.record) if prop.record else None
            if not tid or tid not in store or not new_rec or not new_rec.get("id"):
                audit_log.append(f"REJECTED malformed supersede by {prop.writer_id}")
                continue
            new_id = new_rec["id"]
            if new_id in store:
                audit_log.append(f"REJECTED supersede by {prop.writer_id}: duplicate id {new_id}")
                continue
            # Preserve unknown fields & original claim on predecessor!
            store[tid]["status"] = "superseded"
            store[tid]["superseded_by"] = new_id
            store[new_id] = new_rec
            order.append(new_id)
            if prop.proposal_id:
                seen_pids.add(prop.proposal_id)
            audit_log.append(f"{prop.writer_id} superseded {tid} -> {new_id}")
            continue

        if prop.action == "add":
            if not prop.record or not prop.record.get("id"):
                audit_log.append(f"REJECTED malformed add by {prop.writer_id}")
                continue
            new_rec = deepcopy(prop.record)
            new_id = new_rec["id"]
            if new_id in store:
                # Never silently overwrite an existing record or episode observation!
                audit_log.append(
                    f"REJECTED overwrite of existing {new_id} by {prop.writer_id}; use supersede or a new ID"
                )
                continue
            is_episode = new_rec.get("type") == "episode" or "trigger" in new_rec
            if not is_episode and prop.role == "worker" and new_rec.get("status") == "active":
                new_rec["status"] = "candidate"
                audit_log.append(f"DOWNGRADED worker fact {new_id} to candidate pending owner confirmation")
            store[new_id] = new_rec
            order.append(new_id)
            if prop.proposal_id:
                seen_pids.add(prop.proposal_id)
            audit_log.append(f"{prop.writer_id} added {new_id} (status={new_rec.get('status')})")

    return [store[rid] for rid in order], audit_log
