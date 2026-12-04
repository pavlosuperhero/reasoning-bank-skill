"""Deterministic CLI workflow fixtures. Evidence decisions are scripted oracles."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

CORPUS = Path(__file__).resolve().parents[1] / "fixtures/applies_when"
SOURCE = "parser.py"
FRESH = b"CACHE_KEY = ('path',)\n"
LEGACY = {
    "id": "R-TEST", "type": "episode", "status": "historical_observation",
    "trigger": "Changing parser cache identity.", "scope": "Parser cache key",
    "observation": "The path-only key reused results across content changes.",
    "action": "Exercise a same-path change in the cache miss regression.",
    "verification_and_limits": "Check the live cache key and repeat the focused probe.",
    "sources": [{"path": SOURCE, "line": 1, "sha256": hashlib.sha256(FRESH).hexdigest()}],
}


def read_rows(name):
    return [json.loads(row) for row in (CORPUS / name).read_text().splitlines()]


def measure(label, records, task, steps, current=FRESH):
    """Count CLI invocations and logical source probes, plus raw stdout bytes."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        if current is not None:
            (root / SOURCE).write_bytes(current)
        store = root / "store.json"
        store.write_text(json.dumps({"schema_version": 1, "records": records}))
        cli = [sys.executable, "-B", "-m", "memory_core.cli"]
        query = cli + ["query", "--store", str(store), "--repo", tmp,
                       "--response-schema", "2", "--task", task, "--path", SOURCE]
        rid = records[0]["id"]
        cli_calls = source_probes = stdout_bytes = 0
        projections = []
        for operation, options, expected in steps:
            if operation == "inspect":
                source_probes += 1
                assert (root / SOURCE).read_bytes() == expected
                continue
            command = query + options if operation == "query" else (
                cli + ["get", "--store", str(store), "--id", rid]
            )
            raw = subprocess.check_output(command)
            cli_calls += 1
            stdout_bytes += len(raw)
            result = json.loads(raw)
            assert result["status"] == "ok", (label, result)
            if operation == "get":
                assert result["record"] == records[0]
                continue
            projections.append(result["budget"]["used_chars"])
            advice = [(item["id"], item["confirmation_basis"]) for item in result["applicable_advice"]]
            selected = [item["id"] for item in result["selected"]]
            if isinstance(expected, tuple):
                basis, facts = expected
                assert advice == [(rid, basis)] and selected == facts, (label, result)
                assert result["applicable_advice"][0]["eligibility_result"] == "historical_only"
            else:
                verdict = next(item for item in result["withheld"] if item["record_id"] == rid)
                assert not advice and not selected and verdict["reason"].startswith(expected), (label, result)
        print(json.dumps(dict(case=label, cli_calls=cli_calls, source_probes=source_probes,
                              stdout_bytes=stdout_bytes, projected_chars_by_query=projections,
                              verdict_assertions="passed", unsafe_admissions=0)))


def main():
    confirm = ["--confirm-trigger", LEGACY["id"]]
    pending = ("query", [], "trigger_not_confirmed")
    get = ("get", [], None)
    inspect = ("inspect", [], FRESH)
    admit = ("query", confirm, ("caller_asserted", []))
    positive = "Change parser cache identity"
    measure("fresh applicable legacy", [LEGACY], positive, [pending, get, inspect, admit])
    measure("shared path and keyword decoy", [LEGACY], "Document parser formatting",
            [pending, get, inspect, ("query", ["--trigger-absent", LEGACY["id"]], "trigger_absent")])
    measure("no decision after first query", [LEGACY], positive, [pending])
    for label, content in (
        ("changed bytes, recommendation still relevant", FRESH + b"# documentation\n"),
        ("changed bytes, path-only premise invalidated", b"CACHE_KEY = ('path', 'digest')\n"),
    ):
        measure(label, [LEGACY], positive,
                [("query", confirm, "digest_mismatch:"), get, ("inspect", [], content)], content)
    measure("missing source", [LEGACY], positive, [("query", confirm, "missing_source:")], None)
    measure("wrong version", [dict(LEGACY, required_versions={"parser": "1"})], positive,
            [("query", confirm + ["--version", "parser=2"], "version_mismatch:")])
    measure("dependency missing", [dict(LEGACY, depends_on=["absent"])], positive,
            [("query", confirm, "missing_dependency:")])
    fact = {"id": "F-TEST", "type": "fact", "status": "active", "claim": "Parser code is local."}
    measure("conflict beyond retrieval anchors",
            [dict(LEGACY, conflict_key="cache", conflict_value="path"),
             dict(fact, conflict_key="cache", conflict_value="digest")], positive,
            [("query", confirm, "store_wide_conflict_key:")])
    linked = [dict(LEGACY, must_link=[fact["id"]]), fact]
    measure("atomic group blocked by missing confirmation", linked, positive, [pending])
    measure("atomic group fits", linked, positive, [("query", confirm, ("caller_asserted", ["F-TEST"]))])
    measure("budget exhaustion and one redundant repeat", linked, positive,
            [pending, get, inspect] + [("query", confirm + ["--max-records", "1"], "budget_exceeded:")] * 2)
    cases = {case["id"]: case for case in read_rows("cases.jsonl")}
    rule = dict(read_rows("records.jsonl")[0], sources=LEGACY["sources"], status=LEGACY["status"])
    force = ["--confirm-trigger", rule["id"]]
    for label, case_id, expected, tamper in (
        ("missing witness", "V-01", "no_witness", None),
        ("invalid witness span", "V-01", "witness_not_in_task", 2),
        ("negated trigger", "N-01", "negated", None),
        ("verified witness", "V-01", ("deterministic_witness", []), None),
    ):
        case = cases[case_id]
        claims = [dict(claim, witness=dict(claim["witness"])) for claim in case["claims"]]
        if label == "missing witness":
            claims = []
        if tamper is not None:
            claims[0]["witness"]["start"] = tamper
        measure(label, [rule], case["task"],
                [("query", force + ["--claims-json", json.dumps({rule["id"]: claims})], expected)])

    case = cases["V-01"]
    witness = ["--claims-json", json.dumps({rule["id"]: case["claims"]})]
    measure("valid witness with stale source", [rule], case["task"],
            [("query", witness, "digest_mismatch:")], FRESH + b"# changed\n")


if __name__ == "__main__":
    main()
