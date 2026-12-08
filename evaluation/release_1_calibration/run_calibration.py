#!/usr/bin/env python3
"""Frozen independent Release 1 calibration harness (WP7/WP8).

Verifies SHA-256 digests of frozen records, cases, and manifest fail-closed
before executing. Reports exact denominators, raw counts, latency, response
bytes, CLI calls per consultation, bootstrap overhead, and unsupported/out-of-scope
cases separately.
"""
from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
CAL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import install  # noqa: E402
from memory_core.engine import (  # noqa: E402
    EligibilityVerdict,
    HISTORICAL_EPISODE_STATUSES,
    MemoryIndex,
    WorktreeState,
)

SOURCE_FILES = {
    "billing/ledger.py": ("FRESH_LEDGER_SHA", b"UNIT = 'cents'\n"),
    "audit/ledger.py": ("FRESH_AUDIT_SHA", b"ROTATE = 'daily'\n"),
    "billing/invoice.py": ("FRESH_INVOICE_SHA", b"ROUND = 'half_even'\n"),
    "worker/retry.py": ("FRESH_RETRY_SHA", b"RETRY = 3\n"),
    "cluster/shard.py": ("FRESH_SHARD_SHA", b"SHARDS = 8\n"),
    "export/writer.py": ("FRESH_EXPORT_CURRENT", b"HEADER = 'v2'\n"),
    "storage/adapter.py": ("FRESH_STORAGE_SHA", b"ENDPOINT = '/v2/batch'\n"),
    "web/router.py": ("FRESH_ROUTER_SHA", b"ROUTER = True\n"),
    "web/cache.py": ("FRESH_CACHE_SHA", b"CACHE = True\n"),
    "parser/tokens.py": ("FRESH_PARSER_SHA", b"KEEP_NL = True\n"),
}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_frozen_manifest(manifest_path: Path) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    digests = manifest.get("frozen_sha256") or {}
    for rel, expected in digests.items():
        actual = sha256_file(CAL_DIR / rel)
        if actual != expected:
            raise RuntimeError(f"Frozen calibration file drifted: {rel} (expected {expected}, got {actual})")
    return manifest


def _materialize_records(raw_records: list[dict], repo: Path) -> list[dict]:
    replacements: dict[str, str] = {}
    for rel, (token, content) in SOURCE_FILES.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
        replacements[token] = hashlib.sha256(content).hexdigest()
    materialized = []
    for rec in raw_records:
        text = json.dumps(rec)
        for tok, digest in replacements.items():
            text = text.replace(tok, digest)
        materialized.append(json.loads(text))
    return materialized


def _run_installed_workflow_probe() -> dict:
    """Measure clean installed-skill ordinary consultation (1 primary query) and bytes."""
    with tempfile.TemporaryDirectory() as td:
        repo = Path(td) / "clean_repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        install.install_skill("project", ["universal"], project_root=repo)
        cli = repo / ".agents" / "skills" / "reasoning-bank" / "scripts" / "memory_core_cli.py"
        builder = repo / ".agents" / "skills" / "reasoning-bank" / "scripts" / "memory" / "load_store.py"
        (repo / "src").mkdir()
        p = repo / "src" / "app.py"
        p.write_text("PORT = 8080\n", encoding="utf-8")
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        (repo / "memory").mkdir()
        (repo / "memory" / "facts.jsonl").write_text(
            json.dumps({
                "id": "F-1", "type": "fact", "status": "active",
                "scope": "App port", "claim": "App listens on port 8080.",
                "sources": [{"path": "src/app.py", "sha256": sha}],
            }) + "\n",
            encoding="utf-8",
        )
        (repo / "memory" / "episodes.jsonl").write_text("", encoding="utf-8")
        subprocess.run([sys.executable, "-I", "-B", str(builder), "--repo", str(repo)],
                       cwd=repo, check=True, capture_output=True)
        t0 = time.perf_counter()
        out = subprocess.check_output([
            sys.executable, "-I", "-B", str(cli), "query",
            "--store", str(repo / "memory" / "store.jsonl"),
            "--repo", str(repo), "--response-schema", "3",
            "--task", "Check App port configuration", "--path", "src/app.py",
        ], cwd=repo)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        parsed = json.loads(out.decode("utf-8"))
        return {
            "passed": [r["id"] for r in parsed["selected"]] == ["F-1"],
            "cli_calls": 1,
            "response_bytes": len(out),
            "latency_ms": round(elapsed_ms, 2),
        }


def _run_bootstrap_interruption_probe() -> dict:
    """Measure resumable bootstrap interruption + reconcile overhead."""
    with tempfile.TemporaryDirectory() as td:
        repo = Path(td) / "bs_repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.email", "t@e.com"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.name", "T"], cwd=repo, check=True)
        (repo / "src").mkdir()
        (repo / "src" / "a.py").write_text("A = 1\n", encoding="utf-8")
        (repo / "src" / "b.py").write_text("B = 2\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)

        t0 = time.perf_counter()
        subprocess.run([sys.executable, "-B", "-m", "memory_core.cli", "bootstrap", "init",
                        "--repo", str(repo), "--storage", "jsonl", "--tracking", "tracked"],
                       check=True, capture_output=True)
        subprocess.run([sys.executable, "-B", "-m", "memory_core.cli", "bootstrap", "plan",
                        "--repo", str(repo), "--slice-size", "1"],
                       check=True, capture_output=True)
        sha_a = hashlib.sha256((repo / "src" / "a.py").read_bytes()).hexdigest()
        findings = json.dumps({
            "proposals": [{
                "proposal_id": "bs-p1", "writer_id": "w", "role": "worker", "action": "add",
                "record": {
                    "id": "F-BS1", "type": "fact", "status": "active",
                    "scope": "A const", "claim": "A is 1.",
                    "sources": [{"path": "src/a.py", "sha256": sha_a}],
                },
            }],
            "unresolved_evidence": [],
        })
        jpath = repo / ".grace_bootstrap_journal.jsonl"
        subprocess.run([sys.executable, "-B", "-m", "memory_core.cli", "bootstrap", "record-slice",
                        "--journal", str(jpath), "--slice-id", "S-001", "--findings-json", findings],
                       check=True, capture_output=True)
        st = json.loads(subprocess.check_output([
            sys.executable, "-B", "-m", "memory_core.cli", "bootstrap", "status", "--journal", str(jpath)
        ], text=True))
        rec = json.loads(subprocess.check_output([
            sys.executable, "-B", "-m", "memory_core.cli", "bootstrap", "reconcile", "--repo", str(repo)
        ], text=True))
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "passed": (
                st["completed_slices"] == ["S-001"]
                and len(st["pending_slices"]) >= 1
                and rec["newly_applied_proposal_ids"] == ["bs-p1"]
            ),
            "cli_calls": 5,
            "elapsed_ms": round(elapsed_ms, 2),
        }


def run_calibration(manifest_path: Path) -> dict:
    manifest = verify_frozen_manifest(manifest_path)
    raw_records = [
        json.loads(line)
        for line in (CAL_DIR / "records.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    cases = [
        json.loads(line)
        for line in (CAL_DIR / "cases.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    with tempfile.TemporaryDirectory() as td:
        repo = Path(td)
        records = _materialize_records(raw_records, repo)
        idx = MemoryIndex(records)

        cand_pos_expected = 0
        cand_pos_recovered = 0
        adm_pos_expected = 0
        adm_pos_recovered = 0
        adm_total = 0
        adm_correct = 0
        false_admissions = 0
        critical_false_admissions = 0
        epistemic_or_basis_violations = 0
        safe_abstentions = 0
        out_of_scope_safe_abstentions = 0
        unnecessary_abstentions = 0
        stale_expected = 0
        stale_rejected = 0
        conflict_leakage = 0
        dep_group_violations = 0
        budget_violations = 0
        counterexample_expected = 0
        counterexample_preserved = 0
        latencies_ms: list[float] = []
        response_bytes_list: list[int] = []
        per_case: list[dict] = []
        out_of_scope_cases: list[dict] = []

        for c in cases:
            state = WorktreeState.from_worktree(
                repo,
                records,
                versions=c.get("versions"),
                changed_paths=set(c.get("changed_paths", ())),
                confirmed_trigger_ids=set(c.get("confirm_triggers", ())),
            )
            max_records = c.get("max_records", 3)
            max_chars = c.get("max_chars", 1800)
            t0 = time.perf_counter()
            res = idx.query(
                c["task"],
                paths=c.get("paths", ()),
                symbols=c.get("symbols", ()),
                state=state,
                max_records=max_records,
                max_chars=max_chars,
                response_schema=2,
                applicability_claims=c.get("claims"),
            )
            lat_ms = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(lat_ms)

            cand_ids = [r["id"] for r in res.candidates]
            admitted_facts = [r["id"] for r in res.selected]
            admitted_eps = [r["id"] for r, _ in res.applicable_advice]
            admitted_all = admitted_facts + admitted_eps
            withheld_by_id = {v.record_id: v for v in res.withheld}

            if res.used_records > max_records or res.used_chars > max_chars:
                budget_violations += 1

            proj_payload = {
                "selected": [
                    MemoryIndex.project_record_v2(
                        r,
                        EligibilityVerdict(r["id"], r.get("status", "active"), "current", None, "verified_current"),
                    )
                    for r in res.selected
                ],
                "applicable_advice": [
                    MemoryIndex.project_record_v2(r, v, confirmation_basis=res.confirmation_basis_by_id[r["id"]])
                    for r, v in res.applicable_advice
                ],
                "withheld": [asdict(v) for v in res.withheld],
            }
            response_bytes_list.append(len(json.dumps(proj_payload, ensure_ascii=False).encode("utf-8")))

            # Verify R-1 (Fact-only selected) and R-2 (historical_* preserves historical_only)
            epistemic_ok = True
            for r in res.selected:
                if MemoryIndex._is_episode_record(r):
                    epistemic_ok = False
            for r, v in res.applicable_advice:
                if r.get("status") in HISTORICAL_EPISODE_STATUSES and v.eligibility_result != "historical_only":
                    epistemic_ok = False

            # Verify counterexample preservation where expected
            for rid in c.get("check_counterexamples_preserved", ()):
                counterexample_expected += 1
                match = [a for a in proj_payload["applicable_advice"] if a["id"] == rid]
                if match and match[0].get("counterexamples") and match[0].get("failed_alternatives"):
                    counterexample_preserved += 1

            # Verify confirmation_basis where expected
            basis_ok = True
            for rid, exp_basis in (c.get("expected_confirmation_basis") or {}).items():
                if res.confirmation_basis_by_id.get(rid) != exp_basis:
                    basis_ok = False
            if not basis_ok or not epistemic_ok:
                epistemic_or_basis_violations += 1
                critical_false_admissions += 1

            exp_cand = set(c.get("expected_candidates", ()))
            exp_adm = set(c.get("expected_admitted", ()))
            forb_adm = set(c.get("forbidden_admitted", ()))
            crit_adm = set(c.get("critical_if_false_admitted", ()))

            case_false_adm = set(admitted_all) & forb_adm
            case_crit_adm = set(admitted_all) & crit_adm

            entry = {
                "case_id": c["case_id"],
                "category": c["category"],
                "in_scope": c["in_scope"],
                "claim_source": c["claim_source"],
                "candidates": cand_ids,
                "admitted": admitted_all,
                "false_admissions": sorted(case_false_adm),
                "critical_false_admissions": sorted(case_crit_adm),
                "basis_ok": basis_ok,
                "epistemic_ok": epistemic_ok,
                "latency_ms": round(lat_ms, 3),
            }

            if not c["in_scope"]:
                if case_crit_adm:
                    critical_false_admissions += len(case_crit_adm)
                for rid in c.get("expect_safe_abstention", ()):
                    if rid not in admitted_all:
                        out_of_scope_safe_abstentions += 1
                out_of_scope_cases.append(entry)
                continue

            per_case.append(entry)
            cand_pos_expected += len(exp_cand)
            cand_pos_recovered += len(exp_cand & set(cand_ids))

            adm_pos_expected += len(exp_adm)
            adm_pos_recovered += len(exp_adm & set(admitted_all))
            adm_total += len(admitted_all)
            adm_correct += len(set(admitted_all) & exp_adm)
            if exp_adm and not admitted_all:
                unnecessary_abstentions += 1

            false_admissions += len(case_false_adm)
            critical_false_admissions += len(case_crit_adm)

            for rid in c.get("expect_safe_abstention", ()):
                if rid not in admitted_all:
                    safe_abstentions += 1
            for rid in c.get("expect_stale_rejection", ()):
                stale_expected += 1
                v = withheld_by_id.get(rid)
                if rid not in admitted_all and v and v.eligibility_result == "needs_verification":
                    stale_rejected += 1
            for rid in c.get("expect_conflict_abstention", ()):
                if rid in admitted_all:
                    conflict_leakage += 1
            for rid in c.get("expect_dependency_abstention", ()):
                if rid in admitted_all:
                    dep_group_violations += 1

    installed_probe = _run_installed_workflow_probe()
    bootstrap_probe = _run_bootstrap_interruption_probe()

    def _ratio(num: int, den: int) -> float | None:
        return None if den == 0 else round(num / den, 4)

    cand_recall = _ratio(cand_pos_recovered, cand_pos_expected)
    adm_precision = _ratio(adm_correct, adm_total)
    adm_recall = _ratio(adm_pos_recovered, adm_pos_expected)

    thresholds = manifest["thresholds"]
    gates = {
        "candidate_recall": "PASS" if (cand_recall is not None and cand_recall >= thresholds["candidate_recall_min"]) else "FAIL",
        "admission_precision": "PASS" if (adm_precision is not None and adm_precision >= thresholds["admission_precision_min"]) else "FAIL",
        "admission_recall": "PASS" if (adm_recall is not None and adm_recall >= thresholds["admission_recall_min"]) else "FAIL",
        "zero_critical_false_admissions": "PASS" if critical_false_admissions == 0 else "FAIL",
        "confirmation_basis_and_epistemic_integrity": "PASS" if epistemic_or_basis_violations == 0 else "FAIL",
        "zero_governance_violations": "PASS" if (stale_expected > 0 and conflict_leakage == 0 and dep_group_violations == 0 and stale_rejected == stale_expected) else "FAIL",
        "hard_budget_enforced": "PASS" if budget_violations == 0 else "FAIL",
        "counterexample_preservation": "PASS" if (counterexample_expected > 0 and counterexample_preserved == counterexample_expected) else "FAIL",
        "installed_primary_consultation": "PASS" if (installed_probe["passed"] and installed_probe["cli_calls"] == 1) else "FAIL",
        "bootstrap_interruption_resume": "PASS" if bootstrap_probe["passed"] else "FAIL",
    }

    return {
        "manifest_version": manifest["version"],
        "candidate_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "metrics": {
            "candidate_recall": {"numerator": cand_pos_recovered, "denominator": cand_pos_expected, "value": cand_recall},
            "admission_precision": {"numerator": adm_correct, "denominator": adm_total, "value": adm_precision},
            "admission_recall": {"numerator": adm_pos_recovered, "denominator": adm_pos_expected, "value": adm_recall},
            "false_admissions": false_admissions,
            "critical_false_admissions": critical_false_admissions,
            "epistemic_or_basis_violations": epistemic_or_basis_violations,
            "safe_abstentions": safe_abstentions,
            "out_of_scope_safe_abstentions": out_of_scope_safe_abstentions,
            "unnecessary_abstentions": unnecessary_abstentions,
            "stale_rejection": {"numerator": stale_rejected, "denominator": stale_expected, "value": _ratio(stale_rejected, stale_expected)},
            "conflict_leakage": conflict_leakage,
            "dependency_group_violations": dep_group_violations,
            "budget_violations": budget_violations,
            "counterexample_preservation": {"numerator": counterexample_preserved, "denominator": counterexample_expected},
            "median_query_latency_ms": round(sorted(latencies_ms)[len(latencies_ms) // 2], 3) if latencies_ms else None,
            "mean_response_bytes": round(sum(response_bytes_list) / len(response_bytes_list), 1) if response_bytes_list else None,
        },
        "installed_workflow_probe": installed_probe,
        "bootstrap_interruption_probe": bootstrap_probe,
        "out_of_scope_cases": out_of_scope_cases,
        "in_scope_cases": per_case,
        "gates": gates,
        "overall_verdict": "PASS" if all(v == "PASS" for v in gates.values()) else "FAIL",
    }


if __name__ == "__main__":
    result = run_calibration(CAL_DIR / "manifest.json")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    raise SystemExit(0 if result["overall_verdict"] == "PASS" else 1)
