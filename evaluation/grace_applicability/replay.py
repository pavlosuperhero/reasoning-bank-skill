"""Replay saved CLI interactions in temporary copies of the pilot snapshots."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

T1 = "Fix automatic test failure reflection duplicate and oversized model-facing output while preserving terminal output exit behavior TDD observations and manual /test /run interactive behavior"
REPAIR = "Repair actual automatic test reflections without duplicate failure logs, bound oversized accepted manual /test and /run output with head and tail diagnostics, preserve TDD observations and interactive behavior"
T2 = "Investigate and fix Aider repo-map tag cache invalidation when a generator atomically replaces a source file at the same path while preserving modification time and byte size; preserve unchanged-file reuse, refresh policies, and forced refresh; verify in-process recomputation and persisted cache reopen behavior."
BANK = {
    "facts": "d5c0b5f2823c1c8df9dc1fc474d6073462bbad5d02f3875d7cc349a342434b4f",
    "episodes": "a505c67eed36dbe53620de1d272d58af4648b6022e434d56f6a46e6c40f964fc",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pilot", type=Path)
    parser.add_argument("skill_scripts", type=Path)
    args = parser.parse_args()
    pilot, scripts = args.pilot.resolve(), args.skill_scripts.resolve()
    cases = (
        ("T1 before", T1, "baseline", "on", "trial-query1.json", ["R-018"]),
        ("T1 repair", REPAIR, "baseline", "on", "trial-query2.json", ["R-018"]),
        ("T2 before", T2, "t2/on", "t2/on", "trial-query-before.json", ["R-028", "R-029"]),
        ("T2 after", T2, "t2/on", "t2/on", "trial-query-after.json", ["R-028", "R-029"]),
    )
    matches = []
    for label, task, snapshot, arm, saved, ids in cases:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            shutil.copytree(
                pilot / snapshot, root, symlinks=True,
                ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", "store.jsonl", "*.lock"),
            )
            if label == "T1 repair":
                subprocess.run(
                    ["patch", "--batch", "-p1", "-i", str(pilot / "private/on-first.patch")],
                    cwd=root, check=True, stdout=subprocess.DEVNULL,
                )
            if label == "T2 before":
                shutil.copyfile(pilot / "baseline/aider/repomap.py", root / "aider/repomap.py")
            for name, digest in BANK.items():
                assert hashlib.sha256((root / f"memory/{name}.jsonl").read_bytes()).hexdigest() == digest
            subprocess.run(
                [sys.executable, "-B", str(scripts / "memory/load_store.py"), "--repo", str(root)],
                cwd=root, check=True, stdout=subprocess.DEVNULL,
            )
            cli = [sys.executable, "-B", str(scripts / "memory_core_cli.py")]
            query = cli + ["query", "--store", "memory/store.jsonl", "--repo", ".",
                           "--response-schema", "2", "--task", task]
            raw = subprocess.check_output(query, cwd=root)
            result = json.loads(raw)
            saved_bytes = (pilot / arm / "memory" / saved).read_bytes()
            verdicts = {v["record_id"]: v["reason"] for v in result["withheld"]}
            expected = json.loads(saved_bytes)
            match = raw == saved_bytes
            matches.append(match)
            diagnostic = {
                "case": label, "stdout_bytes": len(raw), "byte_match": match,
                "projected_chars": result["budget"]["used_chars"],
                "reasons": {rid: verdicts.get(rid) for rid in ids},
            }
            if not match:
                diagnostic["different_keys"] = [k for k in expected if expected[k] != result.get(k)]
            print(json.dumps(diagnostic))
            for rid in ids:
                record = subprocess.check_output(
                    cli + ["get", "--store", "memory/store.jsonl", "--source-root", ".", "--id", rid],
                    cwd=root,
                )
                assert "applies_when" not in json.loads(record)["record"]
                # This is a gate probe simulating a caller assertion, not trial behavior
                # or a determination that an episode belongs in this task.
                confirmed = json.loads(subprocess.check_output(query + ["--confirm-trigger", rid], cwd=root))
                item = next((i for i in confirmed["applicable_advice"] if i["id"] == rid), {})
                print(json.dumps({"id": rid, "get_stdout_bytes": len(record),
                                  "probe_confirmation_basis": item.get("confirmation_basis"),
                                  "probe_reason": next((v["reason"] for v in confirmed["withheld"]
                                                        if v["record_id"] == rid), None)}))
    return 0 if all(matches) else 1


if __name__ == "__main__":
    sys.exit(main())
