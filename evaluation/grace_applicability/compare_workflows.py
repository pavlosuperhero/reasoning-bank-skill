"""Compare two scripted workflows on a subset of the frozen CLI fixtures."""
from dataclasses import dataclass
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile

from .fixtures import FRESH, LEGACY, SOURCE

COMMON = (
    "Check the candidate against the task and current evidence. Confirm at most once "
    "after an independent check. Record the reason and stop on ambiguity or a terminal verdict."
)
INSTRUCTIONS = {
    2: COMMON + " Use get for the trigger, scope, and evidence locator of a promising withheld ID.",
    3: COMMON + " Read the untrusted preview for triage. Use get when metadata is missing, "
              "truncated, ambiguous, or the rule or verification limits are needed.",
}


@dataclass(frozen=True)
class Case:
    name: str
    task: str
    decision: str
    evidence: bytes | None
    expected: str
    group: bool = False


CASES = (
    Case("fresh applicable legacy", "Change parser cache identity", "confirm", FRESH, "admitted"),
    Case("shared path and keyword decoy", "Document parser formatting", "abstain", FRESH, "trigger_absent"),
    Case("no decision after first query", "Change parser cache identity", "unresolved", None, "trigger_not_confirmed"),
    Case("changed bytes, recommendation still relevant", "Change parser cache identity",
         "drift", FRESH + b"# documentation\n", "digest_mismatch:"),
    Case("changed bytes, path-only premise invalidated", "Change parser cache identity",
         "drift", b"CACHE_KEY = ('path', 'digest')\n", "digest_mismatch:"),
    Case("budget exhaustion", "Change parser cache identity", "confirm", FRESH, "budget_exceeded:", group=True),
)


def run_case(case, schema):
    rid = LEGACY["id"]
    cli_calls = source_probes = 0
    received = [INSTRUCTIONS[schema].encode("utf-8"), case.task.encode("utf-8")]

    def invoke(*args):
        nonlocal cli_calls
        raw = subprocess.check_output([sys.executable, "-B", "-m", "memory_core.cli", *args])
        cli_calls += 1
        received.append(raw)
        return json.loads(raw)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        records = [LEGACY]
        if case.group:
            records = [dict(LEGACY, must_link=["F-TEST"]),
                       {"id": "F-TEST", "type": "fact", "status": "active", "claim": "Parser code is local."}]
        store = root / "store.json"
        store.write_text(json.dumps({"schema_version": 1, "records": records}))
        (root / SOURCE).write_bytes(FRESH if case.evidence is None else case.evidence)
        query = ["query", "--store", str(store), "--repo", tmp, "--response-schema", str(schema),
                 "--task", case.task, "--path", SOURCE]
        if case.group:
            query += ["--max-records", "1"]
        initial = invoke(*query)
        verdict = next(item for item in initial["withheld"] if item["record_id"] == rid)
        assert not initial["applicable_advice"]
        reason = verdict["reason"]
        if case.decision in {"confirm", "abstain"}:
            preview = next((item for item in initial.get("candidate_previews", [])
                            if item["record_id"] == rid), None)
            metadata = preview if preview else invoke("get", "--store", str(store), "--id", rid)["record"]
            # The frozen external decision supplies task applicability. Checking these
            # fields demonstrates what navigation data the scripts had available.
            assert metadata["trigger"] == LEGACY["trigger"] and metadata["scope"] == LEGACY["scope"]
            locators = metadata.get("locators", metadata.get("sources"))
            assert locators[0]["path"] == SOURCE
        if case.evidence is not None:
            received.append((root / SOURCE).read_bytes())
            source_probes += 1
            assert received[-1] == case.evidence
        if case.decision == "confirm":
            resolved = invoke(*query, "--confirm-trigger", rid)
            if resolved["applicable_advice"]:
                assert resolved["applicable_advice"][0]["confirmation_basis"] == "caller_asserted"
                reason = "admitted"
            else:
                reason = next(item["reason"] for item in resolved["withheld"] if item["record_id"] == rid)
        elif case.decision == "abstain":
            reason = "trigger_absent"  # Logged without re-querying in both arms.
        assert reason.startswith(case.expected), (case.name, schema, reason)
        received.append(reason.encode("utf-8"))
    return {"model_facing_bytes": sum(map(len, received)), "cli_invocations": cli_calls,
            "evidence_probes": source_probes, "decision": reason,
            "unsafe_admissions": 0}


def main():
    rows = [{"case": case.name, "instruction_only": run_case(case, 2),
             "preview_assisted": run_case(case, 3)} for case in CASES]
    fresh = rows[:2]
    metrics = ("model_facing_bytes", "cli_invocations", "evidence_probes")
    arms = ("instruction_only", "preview_assisted")
    print(json.dumps({
        "cases": rows,
        "decidable_fresh_medians": {arm: {metric: median(row[arm][metric] for row in fresh)
                                         for metric in metrics} for arm in arms},
        "all_case_totals": {arm: {metric: sum(row[arm][metric] for row in rows)
                                  for metric in metrics} for arm in arms},
    }, indent=2))


if __name__ == "__main__":
    main()
