"""Read/write lifecycle in a separate Git repository using the installed package."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from install import install_skill


def write_records(path, records):
    path.write_text("".join(json.dumps(record) + "\n" for record in records))


def source(path):
    return {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


class InstalledLifecycleTest(unittest.TestCase):
    def test_full_episode_from_standalone_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            dest, = install_skill("project", ["universal"], project_root=repo)
            cli = Path(dest["path"]).parent / "scripts/memory_core_cli.py"
            store = repo / "standalone.json"
            episode = {"id": "R1", "type": "episode", "status": "historical_observation",
                       "trigger": "Change score", "verification_and_limits": "Baseline only"}
            store.write_text(json.dumps({"schema_version": 1, "records": [episode]}))
            result = subprocess.run([sys.executable, "-I", "-B", cli, "get", "--store", store, "--id", "R1"],
                                    cwd=repo, capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(result.stdout), {"status": "ok", "record": episode})

    def test_canonical_handoff_and_subsequent_query(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "-q", tmp], check=True)
            (repo / "AGENTS.md").write_text("Use tracked canonical JSONL memory under memory/.")
            dest, = install_skill("project", ["universal"], project_root=repo)
            scripts = Path(dest["path"]).parent / "scripts"
            cli = scripts / "memory_core_cli.py"

            def run(*args, expected=0):
                proc = subprocess.run([sys.executable, "-I", "-B", *map(str, args)],
                                      cwd=repo, capture_output=True, text=True)
                self.assertEqual(proc.returncode, expected, proc.stderr + proc.stdout)
                return proc.stdout

            mem = repo / "memory"
            mem.mkdir()
            facts, episodes = mem / "facts.jsonl", mem / "episodes.jsonl"
            facts.touch()
            episodes.touch()
            store = mem / "store.jsonl"

            def rebuild():
                run(scripts / "memory/load_store.py", "--repo", repo)

            rebuild()
            empty = json.loads(run(cli, "query", "--repo", repo, "--store", store, "--task", "score"))
            self.assertEqual(empty["selected"], [])

            code = repo / "score.py"
            code.write_text("def score():\n    return 1\n")

            def check_score(value):
                run("-c", "import runpy,sys; assert runpy.run_path('score.py')['score']() "
                    "== int(sys.argv[1])", value)

            check_score(1)
            fact = dict(id="F1", type="fact", status="active", claim="score() returns 1",
                        symbols=["score"], sources=[source(code)])
            rule = {"schema_version": 1, "any": [{"action": "modify", "target": "score"}],
                    "lexicon": {"actions": {"modify": {"en": ["change"]}},
                                "targets": {"score": {"en": ["score"]}}}}
            evidence = repo / "baseline.txt"
            evidence.write_text("score() returned 1 in the baseline run.\n")
            episode = dict(id="R1", type="episode", status="historical_observation",
                           trigger="Change score", symbols=["score"], applies_when=rule,
                           observation="Baseline score was 1", action="Check the expected return",
                           verification_and_limits="Observed in the baseline only", sources=[source(evidence)])
            write_records(facts, [fact])
            write_records(episodes, [episode])
            rebuild()

            def query(task, ids=(), expected=0):
                claim = {"action": "modify", "target": "score", "polarity": "affirmed",
                         "intent": "change_request", "temporal_scope": "current_task",
                         "witness": {"start": 0, "end": len(task), "text": task}}
                path = repo / "claims.json"
                path.write_text(json.dumps({rid: [claim] for rid in ids}))
                return json.loads(run(cli, "query", "--repo", repo, "--store", store,
                                      "--response-schema", 2, "--symbol", "score", "--task", task,
                                      "--claims-json", "@" + str(path), expected=expected))

            task = "Change score"
            initial = query(task)
            self.assertEqual([r["id"] for r in initial["selected"]], ["F1"])
            self.assertEqual(initial["withheld"][0]["reason"], "no_witness")
            record = json.loads(run(cli, "get", "--store", store, "--source-root", repo, "--id", "R1"))
            self.assertEqual(record["record"], episode)
            self.assertEqual(query(task, ["R1"])["applicable_advice"][0]["confirmation_basis"],
                             "deterministic_witness")
            negative = query("Do not change score", ["R1"])
            self.assertFalse(negative["applicable_advice"])
            self.assertEqual(negative["withheld"][0]["applicability_result"], "trigger_absent")

            code.write_text("def score():\n    return 2\n")
            check_score(2)
            self.assertFalse(query(task)["selected"])
            successor = dict(fact, id="F2", claim="score() returns 2", sources=[source(code)])
            write_records(facts, [dict(fact, status="superseded", superseded_by="F2"), successor])
            updated = repo / "verified.txt"
            updated.write_text("After updating score(), the return-value check passed for 2.\n")
            write_records(episodes, [episode, dict(episode, id="R2", observation="Score changed to 2",
                                                   verification_and_limits="Verified on the updated score.py",
                                                   sources=[source(updated)])])
            self.assertEqual(query(task, expected=2)["status"], "stale_derived_cache")
            stale = json.loads(run(cli, "get", "--store", store, "--source-root", repo,
                                   "--id", "R1", expected=2))
            self.assertEqual(stale["status"], "stale_derived_cache")
            rebuild()
            final = query(task, ["R1", "R2"])
            self.assertEqual([r["id"] for r in final["selected"]], ["F2"])
            self.assertEqual({r["id"] for r in final["applicable_advice"]}, {"R1", "R2"})
            self.assertEqual(json.loads(run(cli, "verify-cache", "--store", store,
                                            "--source-root", repo))["status"], "ok")
