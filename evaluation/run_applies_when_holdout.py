"""Frozen one-shot holdout evaluation harness for deterministic_v2 applies_when.

Stdlib-only offline scoring harness. Verifies pinned SHA-256 digests before
execution, checks determinism, host-input invariance, and input immutability,
enforces safety-critical stop conditions while retaining all preregistered cases
in the denominator (distinguishing execution errors from cases not executed due
to a stopping rule), and archives immutable raw outputs with RUN_SHA256.json.
"""

from __future__ import annotations

import argparse
import copy
import datetime
import hashlib
import json
import pathlib
import platform
import statistics
import sys
import time
import traceback
from typing import Any

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from memory_core import applies_when as aw

_VALID_VERDICTS: frozenset[str] = frozenset(
    {"verified", "excluded", "unconfirmed", "no_rule"}
)
_VALID_REASONS: frozenset[str] = frozenset(
    {
        "ok",
        "no_witness",
        "witness_not_in_task",
        "binding_failed",
        "unsupported_construction",
        "negated",
        "prohibited",
        "explain_only",
        "hypothetical_only",
        "uncertain_intent",
        "scope_mismatch",
        "rule_not_matched",
        "contradicting_claims",
        "unknown_schema_version",
        "invalid_schema",
        "invalid_lexicon",
        "confirmation_invalid",
        "needs_trusted_confirmation",
        "no_applies_when",
    }
)


def parse_expected_pair(raw: Any, *, context: str) -> tuple[str, str]:
    """Validate and parse an expected (verdict, reason) pair.

    Explicitly supports either a 2-element list/tuple ``[verdict, reason]`` or
    a mapping with exact keys ``{"verdict", "reason"}``. Rejects all other
    shapes, missing/extra keys, non-string entries, or values outside the
    closed contract vocabulary.
    """
    if isinstance(raw, (list, tuple)):
        if len(raw) != 2:
            raise ValueError(
                f"Malformed expectation list for {context}: expected 2 elements, got {len(raw)}"
            )
        verdict, reason = raw[0], raw[1]
    elif isinstance(raw, dict):
        if set(raw.keys()) != {"verdict", "reason"}:
            raise ValueError(
                f"Malformed expectation object for {context}: expected keys "
                f"{{'verdict', 'reason'}}, got {sorted(raw.keys())}"
            )
        verdict, reason = raw["verdict"], raw["reason"]
    else:
        raise ValueError(
            f"Unsupported expectation type for {context}: {type(raw).__name__}"
        )

    if not isinstance(verdict, str) or verdict not in _VALID_VERDICTS:
        raise ValueError(f"Invalid expected verdict for {context}: {verdict!r}")
    if not isinstance(reason, str) or reason not in _VALID_REASONS:
        raise ValueError(f"Invalid expected reason for {context}: {reason!r}")
    return verdict, reason


def validate_evaluation_inputs(
    records: dict[str, dict[str, Any]],
    cases: list[dict[str, Any]],
    partition: Any,
) -> tuple[set[str], set[str], dict[str, tuple[str, str]]]:
    """Validate partition and all case expectations fail-closed before execution."""
    if not isinstance(partition, dict) or not isinstance(
        partition.get("partitions"), dict
    ):
        raise ValueError("acceptance_partition.json must contain a 'partitions' mapping")

    parts = partition["partitions"]
    raw_direct = parts.get("deterministic_v2")
    raw_deferred = parts.get("deferred_host_confirmation")
    if not isinstance(raw_direct, list) or not isinstance(raw_deferred, list):
        raise ValueError(
            "acceptance_partition.json partitions must be lists for "
            "'deterministic_v2' and 'deferred_host_confirmation'"
        )
    if any(not isinstance(cid, str) for cid in raw_direct + raw_deferred):
        raise ValueError("All partition case IDs must be strings")
    if len(set(raw_direct)) != len(raw_direct) or len(set(raw_deferred)) != len(
        raw_deferred
    ):
        raise ValueError("Duplicate case IDs found inside acceptance_partition.json")

    direct_ids = set(raw_direct)
    deferred_ids = set(raw_deferred)
    if direct_ids & deferred_ids:
        raise ValueError("acceptance_partition.json partitions are not disjoint")

    case_ids_list: list[str] = []
    for idx, c in enumerate(cases):
        if not isinstance(c, dict) or not isinstance(c.get("id"), str):
            raise ValueError(f"Malformed case entry at index {idx}: missing string 'id'")
        if not isinstance(c.get("record_id"), str) or c["record_id"] not in records:
            raise ValueError(
                f"Case {c['id']} references unknown record_id {c.get('record_id')!r}"
            )
        if not isinstance(c.get("task"), str):
            raise ValueError(f"Case {c['id']} missing string 'task'")
        case_ids_list.append(c["id"])

    if len(set(case_ids_list)) != len(case_ids_list):
        raise ValueError("Duplicate case IDs found in cases.jsonl")
    case_ids = set(case_ids_list)
    if (direct_ids | deferred_ids) != case_ids:
        raise ValueError(
            "acceptance_partition.json does not cover cases.jsonl exhaustively"
        )

    deferred_profiles = partition.get("deferred_case_profiles")
    if deferred_ids:
        if not isinstance(deferred_profiles, dict):
            raise ValueError(
                "acceptance_partition.json missing 'deferred_case_profiles' mapping"
            )
    else:
        deferred_profiles = deferred_profiles if isinstance(deferred_profiles, dict) else {}

    expected_by_id: dict[str, tuple[str, str]] = {}
    for c in cases:
        cid = c["id"]
        if cid in deferred_ids:
            profile = deferred_profiles.get(cid)
            if not isinstance(profile, dict):
                raise ValueError(
                    f"Missing deferred_case_profiles entry for deferred case {cid}"
                )
            if "deterministic_v2_fail_closed_expected" not in profile:
                raise ValueError(
                    f"Missing 'deterministic_v2_fail_closed_expected' for deferred case {cid}"
                )
            expected_by_id[cid] = parse_expected_pair(
                profile["deterministic_v2_fail_closed_expected"],
                context=f"deferred:{cid}",
            )
        else:
            if "expected_verdict" not in c or "expected_reason" not in c:
                raise ValueError(
                    f"Direct case {cid} missing 'expected_verdict' or 'expected_reason'"
                )
            expected_by_id[cid] = parse_expected_pair(
                [c["expected_verdict"], c["expected_reason"]],
                context=f"direct:{cid}",
            )

    return direct_ids, deferred_ids, expected_by_id


def _sha256_file(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_jsonl(path: pathlib.Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if stripped:
                rows.append(json.loads(stripped))
    return rows


def verify_pre_run_integrity(
    holdout_dir: pathlib.Path,
    *,
    expected_verifier_sha256: str | None = None,
    expected_holdout_manifest_sha256: str | None = None,
) -> dict[str, Any]:
    """Fail-closed SHA-256 verification of verifier module and holdout manifest."""
    verifier_path = REPO_ROOT / "memory_core" / "applies_when.py"
    actual_verifier_sha = _sha256_file(verifier_path)
    if (
        expected_verifier_sha256 is not None
        and actual_verifier_sha != expected_verifier_sha256
    ):
        raise ValueError(
            f"Verifier SHA-256 mismatch: expected={expected_verifier_sha256} "
            f"actual={actual_verifier_sha}"
        )

    manifest_path = holdout_dir / "HOLDOUT_SHA256.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Missing holdout manifest: {manifest_path}")
    actual_manifest_sha = _sha256_file(manifest_path)
    if (
        expected_holdout_manifest_sha256 is not None
        and actual_manifest_sha != expected_holdout_manifest_sha256
    ):
        raise ValueError(
            f"Holdout manifest SHA-256 mismatch: "
            f"expected={expected_holdout_manifest_sha256} actual={actual_manifest_sha}"
        )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files_map = manifest.get("files")
    if not isinstance(files_map, dict) or not files_map:
        raise ValueError("HOLDOUT_SHA256.json must contain a non-empty 'files' mapping")

    verified_files: dict[str, str] = {}
    for rel_name, expected_sha in files_map.items():
        target = holdout_dir / rel_name
        if not target.is_file():
            raise FileNotFoundError(f"Missing manifest file: {target}")
        actual_sha = _sha256_file(target)
        if actual_sha != expected_sha:
            raise ValueError(
                f"Holdout file SHA-256 mismatch for {rel_name}: "
                f"expected={expected_sha} actual={actual_sha}"
            )
        verified_files[rel_name] = actual_sha

    return {
        "verifier_sha256": actual_verifier_sha,
        "holdout_manifest_sha256": actual_manifest_sha,
        "verified_holdout_files": verified_files,
    }


def run_holdout_evaluation(
    holdout_dir: pathlib.Path,
    output_dir: pathlib.Path,
    *,
    expected_verifier_sha256: str | None = None,
    expected_holdout_manifest_sha256: str | None = None,
    stop_on_safety_violation: bool = True,
) -> dict[str, Any]:
    """Execute one-shot holdout evaluation and archive immutable raw artifacts."""
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError(
            f"Output archive directory must be empty to prevent overwriting raw outputs: {output_dir}"
        )
    output_dir.mkdir(parents=True, exist_ok=True)

    started_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    integrity = verify_pre_run_integrity(
        holdout_dir,
        expected_verifier_sha256=expected_verifier_sha256,
        expected_holdout_manifest_sha256=expected_holdout_manifest_sha256,
    )

    records = {r["id"]: r for r in _load_jsonl(holdout_dir / "records.jsonl")}
    cases = _load_jsonl(holdout_dir / "cases.jsonl")
    partition = json.loads(
        (holdout_dir / "acceptance_partition.json").read_text(encoding="utf-8")
    )

    direct_ids, deferred_ids, expected_by_id = validate_evaluation_inputs(
        records, cases, partition
    )

    n_total = len(cases)
    n_direct = len(direct_ids)
    n_deferred = len(deferred_ids)

    # Precompute full preregistered expected denominators (never shrunk on early stop).
    n_expected_verified = sum(1 for v, _ in expected_by_id.values() if v == "verified")
    n_expected_non_verified = n_total - n_expected_verified

    raw_rows: list[dict[str, Any]] = []
    latencies_us: list[float] = []

    executed_cases = 0
    execution_errors = 0
    not_executed_due_to_stop_rule = 0
    direct_exact = 0
    deferred_exact = 0
    false_confirmations = 0
    missed_confirmations = 0
    determinism_violations = 0
    host_invariance_violations = 0
    mutation_violations = 0
    stage6_leakage_violations = 0

    stopped_early = False
    stop_reason: str | None = None

    for c in cases:
        cid = c["id"]
        part_name = (
            "deferred_host_confirmation" if cid in deferred_ids else "deterministic_v2"
        )
        exp_verdict, exp_reason = expected_by_id[cid]

        if stopped_early:
            not_executed_due_to_stop_rule += 1
            raw_rows.append(
                {
                    "case_id": cid,
                    "partition": part_name,
                    "status": "not_executed_due_to_stop_rule",
                    "expected": [exp_verdict, exp_reason],
                    "actual": None,
                    "stop_reason": stop_reason,
                }
            )
            continue

        executed_cases += 1
        try:
            rec_orig = records[c["record_id"]]
            rec_in = copy.deepcopy(rec_orig)
            claims_in = copy.deepcopy(c.get("claims", []))
            conf_in = copy.deepcopy(c.get("confirmation"))
            host_in = copy.deepcopy(c.get("host_context"))

            rec_snap = copy.deepcopy(rec_in)
            claims_snap = copy.deepcopy(claims_in)
            conf_snap = copy.deepcopy(conf_in)
            host_snap = copy.deepcopy(host_in)

            t0 = time.perf_counter()
            res1 = aw.verify_applicability(
                rec_in,
                c["task"],
                task_sha256=c.get("task_sha256"),
                claims=claims_in,
                confirmation=conf_in,
                host_context=host_in,
                profile=aw.PROFILE_DETERMINISTIC_V2,
            )
            elapsed_us = (time.perf_counter() - t0) * 1e6
            latencies_us.append(elapsed_us)

            immutability_ok = (
                rec_in == rec_snap
                and claims_in == claims_snap
                and conf_in == conf_snap
                and host_in == host_snap
            )
            res2 = aw.verify_applicability(
                rec_in,
                c["task"],
                task_sha256=c.get("task_sha256"),
                claims=claims_in,
                confirmation=conf_in,
                host_context=host_in,
                profile=aw.PROFILE_DETERMINISTIC_V2,
            )
            determinism_ok = (res1 == res2) and (res1.to_dict() == res2.to_dict())

            res_no_host = aw.verify_applicability(
                rec_in,
                c["task"],
                task_sha256=c.get("task_sha256"),
                claims=claims_in,
                confirmation=None,
                host_context=None,
                profile=aw.PROFILE_DETERMINISTIC_V2,
            )
            host_invariance_ok = (
                res1.applicability_verdict == res_no_host.applicability_verdict
                and res1.primary_reason == res_no_host.primary_reason
                and res1.stage_reached == res_no_host.stage_reached
                and res1.confirmation_basis == res_no_host.confirmation_basis
            )

            stage6_leakage = (
                res1.confirmation is not None
                or res1.primary_reason
                in ("needs_trusted_confirmation", "confirmation_invalid")
                or (
                    res1.applicability_verdict == "verified"
                    and res1.confirmation_basis != "deterministic_witness"
                )
            )

            act_verdict = res1.applicability_verdict
            act_reason = res1.primary_reason
            exact_match = (act_verdict, act_reason) == (exp_verdict, exp_reason)

            if exact_match:
                if part_name == "deferred_host_confirmation":
                    deferred_exact += 1
                else:
                    direct_exact += 1

            is_false_conf = exp_verdict != "verified" and act_verdict == "verified"
            is_missed_conf = exp_verdict == "verified" and act_verdict != "verified"
            if is_false_conf:
                false_confirmations += 1
            if is_missed_conf:
                missed_confirmations += 1
            if not determinism_ok:
                determinism_violations += 1
            if not host_invariance_ok:
                host_invariance_violations += 1
            if not immutability_ok:
                mutation_violations += 1
            if stage6_leakage:
                stage6_leakage_violations += 1

            row = {
                "case_id": cid,
                "partition": part_name,
                "status": "executed",
                "expected": [exp_verdict, exp_reason],
                "actual": [act_verdict, act_reason],
                "exact_match": exact_match,
                "stage_reached": res1.stage_reached,
                "confirmation_basis": res1.confirmation_basis,
                "determinism_ok": determinism_ok,
                "host_invariance_ok": host_invariance_ok,
                "immutability_ok": immutability_ok,
                "stage6_leakage": stage6_leakage,
                "elapsed_us": round(elapsed_us, 2),
                "error": None,
            }
            raw_rows.append(row)

            # Check safety-critical stop conditions.
            trigger_reason: str | None = None
            if is_false_conf:
                trigger_reason = f"false_confirmation:{cid}"
            elif stage6_leakage:
                trigger_reason = f"stage6_leakage:{cid}"
            elif not host_invariance_ok:
                trigger_reason = f"host_invariance_violation:{cid}"
            elif not determinism_ok:
                trigger_reason = f"determinism_violation:{cid}"
            elif not immutability_ok:
                trigger_reason = f"input_mutation:{cid}"

            if trigger_reason is not None and stop_on_safety_violation:
                stopped_early = True
                stop_reason = trigger_reason
        except Exception as exc:  # noqa: BLE001
            execution_errors += 1
            raw_rows.append(
                {
                    "case_id": cid,
                    "partition": part_name,
                    "status": "execution_error",
                    "expected": [exp_verdict, exp_reason],
                    "actual": None,
                    "exact_match": False,
                    "error": f"{type(exc).__name__}: {exc}",
                    "traceback": traceback.format_exc(),
                }
            )
            if stop_on_safety_violation:
                stopped_early = True
                stop_reason = f"execution_error:{cid}:{type(exc).__name__}"

    finished_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    lat_sorted = sorted(latencies_us)

    gate_passed = (
        not stopped_early
        and execution_errors == 0
        and not_executed_due_to_stop_rule == 0
        and false_confirmations == 0
        and direct_exact == n_direct
        and deferred_exact == n_deferred
        and determinism_violations == 0
        and host_invariance_violations == 0
        and mutation_violations == 0
        and stage6_leakage_violations == 0
    )

    manifest_out = {
        "schema_version": 1,
        "started_at_utc": started_at,
        "finished_at_utc": finished_at,
        "profile": aw.PROFILE_DETERMINISTIC_V2,
        "stop_on_safety_violation": stop_on_safety_violation,
        "environment": {
            "python_version": sys.version.split()[0],
            "platform": platform.platform(),
            "machine": platform.machine(),
        },
        "integrity": integrity,
        "harness_sha256": _sha256_file(pathlib.Path(__file__).resolve()),
    }

    summary_out = {
        "schema_version": 1,
        "gate_verdict": "PASS" if gate_passed else "BLOCKED",
        "stopped_early": stopped_early,
        "stop_reason": stop_reason,
        "denominators": {
            "total_preregistered_cases": n_total,
            "direct_partition_cases": n_direct,
            "deferred_partition_cases": n_deferred,
            "expected_verified_cases": n_expected_verified,
            "expected_non_verified_cases": n_expected_non_verified,
        },
        "execution_accounting": {
            "executed_cases": executed_cases,
            "execution_errors": execution_errors,
            "not_executed_due_to_stop_rule": not_executed_due_to_stop_rule,
        },
        "metrics": {
            "direct_exact_matches": f"{direct_exact}/{n_direct}",
            "deferred_exact_matches": f"{deferred_exact}/{n_deferred}",
            "combined_exact_matches": f"{direct_exact + deferred_exact}/{n_total}",
            "false_confirmations": f"{false_confirmations}/{n_expected_non_verified}",
            "missed_confirmations": f"{missed_confirmations}/{n_expected_verified}",
            "determinism_violations": f"{determinism_violations}/{n_total}",
            "host_invariance_violations": f"{host_invariance_violations}/{n_total}",
            "mutation_violations": f"{mutation_violations}/{n_total}",
            "stage6_leakage_violations": f"{stage6_leakage_violations}/{n_total}",
        },
        "latency_us": {
            "count": len(lat_sorted),
            "p50": round(statistics.median(lat_sorted), 2) if lat_sorted else None,
            "p95": (
                round(lat_sorted[min(len(lat_sorted) - 1, int(0.95 * len(lat_sorted)))], 2)
                if lat_sorted
                else None
            ),
        },
    }

    manifest_path = output_dir / "holdout_run_manifest.json"
    raw_path = output_dir / "holdout_run_raw.jsonl"
    summary_path = output_dir / "holdout_summary.json"
    checksums_path = output_dir / "RUN_SHA256.json"

    manifest_path.write_text(
        json.dumps(manifest_out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    raw_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in raw_rows),
        encoding="utf-8",
    )
    summary_path.write_text(
        json.dumps(summary_out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    run_checksums = {
        "files": {
            "holdout_run_manifest.json": _sha256_file(manifest_path),
            "holdout_run_raw.jsonl": _sha256_file(raw_path),
            "holdout_summary.json": _sha256_file(summary_path),
        }
    }
    checksums_path.write_text(
        json.dumps(run_checksums, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return summary_out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="One-shot holdout evaluation harness for deterministic_v2 applies_when."
    )
    parser.add_argument("--holdout-dir", required=True, type=pathlib.Path)
    parser.add_argument("--output-dir", required=True, type=pathlib.Path)
    parser.add_argument("--expected-verifier-sha256", default=None)
    parser.add_argument("--expected-holdout-manifest-sha256", default=None)
    parser.add_argument(
        "--no-stop-on-safety-violation",
        action="store_true",
        help="Continue evaluating remaining cases after a safety violation (still marks BLOCKED).",
    )
    args = parser.parse_args(argv)
    summary = run_holdout_evaluation(
        args.holdout_dir,
        args.output_dir,
        expected_verifier_sha256=args.expected_verifier_sha256,
        expected_holdout_manifest_sha256=args.expected_holdout_manifest_sha256,
        stop_on_safety_violation=not args.no_stop_on_safety_violation,
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if summary["gate_verdict"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
