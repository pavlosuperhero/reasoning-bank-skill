"""Deterministic coordinator reconciliation for sequential and concurrent writers (P5)."""
from copy import deepcopy
from dataclasses import dataclass

VALID_ROLES = frozenset({"worker", "coordinator", "owner"})
PRIVILEGED_ROLES = frozenset({"coordinator", "owner"})
VALID_ACTIONS = frozenset({"add", "supersede", "flag_needs_verification"})
UNPRIVILEGED_EPISODE_STATUSES = frozenset(
    {"unresolved", "historical_observation", "historical_failure"}
)


NEGATIVE_EXPERIENCE_FIELDS: tuple[str, ...] = (
    "failed_alternatives",
    "counterexamples",
    "tradeoffs",
    "applicability_boundaries",
)


def audit_episode_evidence_preservation(
    record: dict,
    *,
    predecessor: dict | None = None,
) -> list[str]:
    """Audit an Episode record for evidence and negative-experience preservation.

    Returns deterministic finding strings (empty list means no issues detected).
    Never mutates inputs and preserves all unknown fields.
    """
    is_episode = record.get("type") == "episode" or "trigger" in record
    if not is_episode:
        return []
    rid = record.get("id", "<unknown>")
    findings: list[str] = []
    for req in ("trigger", "scope", "observation", "action", "verification_and_limits"):
        val = record.get(req)
        if not isinstance(val, str) or not val.strip():
            findings.append(f"{rid}: missing_or_empty:{req}")
    sources = record.get("sources")
    if not isinstance(sources, list) or not sources:
        findings.append(f"{rid}: missing_sources")
    for field_name in NEGATIVE_EXPERIENCE_FIELDS:
        if field_name in record:
            val = record[field_name]
            if not isinstance(val, list) or not val:
                findings.append(f"{rid}: empty_or_malformed:{field_name}")
    if predecessor is not None:
        pred_id = predecessor.get("id", "<predecessor>")
        for field_name in NEGATIVE_EXPERIENCE_FIELDS:
            if predecessor.get(field_name) and not record.get(field_name):
                findings.append(
                    f"{rid}: dropped_negative_experience_from_{pred_id}:{field_name}"
                )
    return findings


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
    *,
    trusted_role: str | None = None,
) -> tuple[list[dict], list[str]]:
    """Reconcile concurrent/sequential memory proposals without silent overwrites.

    Invariants enforced (fail-closed):
    - Every proposal `role` must be in `VALID_ROLES` (`worker`, `coordinator`, `owner`);
      unknown/unfamiliar roles are rejected rather than treated as privileged.
    - When the host supplies `trusted_role` (authenticated boundary), proposals claiming
      higher privilege than `trusted_role` are rejected fail-closed.
    - Parallel workers never silently overwrite an existing active record or earlier
      episode observation.
    - Any valid role may flag a record `needs_verification` (fail closed).
    - Only `owner` or `coordinator` may promote a Fact to `active`, certify an episode as
      `verified_*`, or mark a predecessor `superseded`.
    - Unprivileged new Facts default/downgrade to `candidate`; unprivileged new Episodes
      claiming verified statuses downgrade to `unresolved` pending owner/coordinator review.
    - Concurrent active proposals on the same `conflict_key` with different values are BOTH
      preserved so store-wide compatibility abstains until resolved by the owner.
    - Existing unknown fields on superseded records are preserved verbatim.
    - Replaying an already-applied `proposal_id` is an idempotent no-op.
    """
    if trusted_role is not None and trusted_role not in VALID_ROLES:
        raise ValueError(f"Invalid trusted_role: {trusted_role!r}")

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

        if prop.role not in VALID_ROLES:
            audit_log.append(f"REJECTED invalid role={prop.role!r} by {prop.writer_id}")
            continue

        if prop.action not in VALID_ACTIONS:
            audit_log.append(f"REJECTED invalid action={prop.action!r} by {prop.writer_id}")
            continue

        if trusted_role is not None:
            if trusted_role not in PRIVILEGED_ROLES and prop.role in PRIVILEGED_ROLES:
                audit_log.append(
                    f"REJECTED privilege escalation by {prop.writer_id}: "
                    f"claimed role={prop.role!r} exceeds trusted_role={trusted_role!r}"
                )
                continue
            effective_role = trusted_role
        else:
            effective_role = prop.role

        if prop.action == "flag_needs_verification":
            tid = prop.target_id
            if tid and tid in store:
                store[tid]["needs_verification_flag"] = True
                if prop.proposal_id:
                    seen_pids.add(prop.proposal_id)
                audit_log.append(f"{prop.writer_id} flagged {tid} needs_verification ({prop.reason})")
            continue

        if prop.action == "supersede":
            if effective_role not in PRIVILEGED_ROLES:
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
            for finding in audit_episode_evidence_preservation(new_rec, predecessor=store[tid]):
                audit_log.append(f"AUDIT_WARNING: {finding}")
            store[tid]["status"] = "superseded"
            store[tid]["superseded_by"] = new_id
            for finding in audit_episode_evidence_preservation(new_rec):
                audit_log.append(f"AUDIT_WARNING: {finding}")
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
            if effective_role not in PRIVILEGED_ROLES:
                if not is_episode:
                    if new_rec.get("status") != "candidate":
                        orig = new_rec.get("status")
                        new_rec["status"] = "candidate"
                        audit_log.append(
                            f"DOWNGRADED worker fact {new_id} ({orig!r} -> 'candidate') pending owner confirmation"
                        )
                else:
                    orig = new_rec.get("status")
                    if orig not in UNPRIVILEGED_EPISODE_STATUSES:
                        new_rec["status"] = "unresolved"
                        audit_log.append(
                            f"DOWNGRADED worker episode {new_id} ({orig!r} -> 'unresolved') pending owner/coordinator verification"
                        )
            for finding in audit_episode_evidence_preservation(new_rec):
                audit_log.append(f"AUDIT_WARNING: {finding}")
            store[new_id] = new_rec
            order.append(new_id)
            if prop.proposal_id:
                seen_pids.add(prop.proposal_id)
            audit_log.append(f"{prop.writer_id} added {new_id} (status={new_rec.get('status')})")

    return [store[rid] for rid in order], audit_log
