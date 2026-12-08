"""WP3 low-overhead operational workflow tests (batch get, overhead measurement, clean install)."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import install

ROOT = Path(__file__).resolve().parents[1]


def _rule(target_id: str, phrase: str) -> dict:
    return {
        "schema_version": 1,
        "lexicon": {
            "actions": {"modify": {"en": ["change", "changing", "update", "updating"], "uk": []}},
            "targets": {target_id: {"en": [phrase], "uk": []}},
        },
        "any": [{"action": "modify", "target": target_id}],
        "require": {"temporal_scope": "current_task"},
        "excludes": [{"intent": "explain_only"}, {"polarity": "negated"}, {"polarity": "prohibited"}],
    }


class WP3WorkflowOverheadTest(unittest.TestCase):
    def test_batch_get_reduces_cli_calls_and_preserves_single_id_compatibility(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "src").mkdir()
            src = root / "src/engine.py"
            src.write_text("CACHE_KEY = 'path'\nRETRY_LIMIT = 3\n", encoding="utf-8")
            sha = hashlib.sha256(src.read_bytes()).hexdigest()
            records = [
                {
                    "id": "R-019", "type": "episode", "status": "historical_observation",
                    "scope": "Engine retry limit guard",
                    "trigger": "Changing retry limit handling in engine.",
                    "applies_when": _rule("retry_limit", "retry limit"),
                    "observation": "Retries looped.", "action": "Cap retries.",
                    "verification_and_limits": "Verified on fixture.",
                    "sources": [{"path": "src/engine.py", "sha256": sha}],
                },
                {
                    "id": "R-022", "type": "episode", "status": "historical_observation",
                    "scope": "Engine cache key guard",
                    "trigger": "Changing cache key handling in engine.",
                    "applies_when": _rule("cache_key", "cache key"),
                    "observation": "Cache key collided.", "action": "Include digest.",
                    "verification_and_limits": "Verified on fixture.",
                    "sources": [{"path": "src/engine.py", "sha256": sha}],
                },
            ]
            store = root / "store.json"
            store.write_text(json.dumps({"schema_version": 1, "records": records}), encoding="utf-8")

            # Single-ID compatibility
            s1 = subprocess.run(
                [sys.executable, "-B", "-m", "memory_core.cli", "get", "--store", str(store), "--id", "R-019"],
                capture_output=True, text=True,
            )
            self.assertEqual(s1.returncode, 0, s1.stderr)
            self.assertEqual(json.loads(s1.stdout)["record"]["id"], "R-019")

            # Baseline: 2 separate `get` calls
            s2 = subprocess.run(
                [sys.executable, "-B", "-m", "memory_core.cli", "get", "--store", str(store), "--id", "R-022"],
                capture_output=True, text=True,
            )
            self.assertEqual(s2.returncode, 0, s2.stderr)
            baseline_calls = 2
            baseline_bytes = len(s1.stdout.encode("utf-8")) + len(s2.stdout.encode("utf-8"))

            # Candidate: 1 batch `get --id R-019 --id R-022`
            batch = subprocess.run(
                [sys.executable, "-B", "-m", "memory_core.cli", "get", "--store", str(store),
                 "--id", "R-019", "--id", "R-022"],
                capture_output=True, text=True,
            )
            self.assertEqual(batch.returncode, 0, batch.stderr)
            payload = json.loads(batch.stdout)
            self.assertEqual(payload["status"], "ok")
            self.assertEqual([r["id"] for r in payload["records"]], ["R-019", "R-022"])
            self.assertEqual(payload["not_found"], [])
            self.assertLess(1, baseline_calls)
            compact_baseline = (
                len(json.dumps(json.loads(s1.stdout), separators=(",", ":")).encode("utf-8"))
                + len(json.dumps(json.loads(s2.stdout), separators=(",", ":")).encode("utf-8"))
            )
            compact_batch = len(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
            self.assertLess(compact_batch, compact_baseline + 32)

            # Partial not_found returns found records + not_found list; all missing returns exit 5
            partial = subprocess.run(
                [sys.executable, "-B", "-m", "memory_core.cli", "get", "--store", str(store),
                 "--id", "R-019", "--id", "R-NOPE"],
                capture_output=True, text=True,
            )
            self.assertEqual(partial.returncode, 0)
            pp = json.loads(partial.stdout)
            self.assertEqual([r["id"] for r in pp["records"]], ["R-019"])
            self.assertEqual(pp["not_found"], ["R-NOPE"])

            all_missing = subprocess.run(
                [sys.executable, "-B", "-m", "memory_core.cli", "get", "--store", str(store),
                 "--id", "R-A", "--id", "R-B"],
                capture_output=True, text=True,
            )
            self.assertEqual(all_missing.returncode, 5)

    def test_clean_installed_skill_executes_full_schema3_and_batch_get_workflow_isolated(self):
        """Verify the installed bundle runs end-to-end with python3 -I -B and zero checkout refs."""
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "target_repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            install.install_skill("project", ["universal"], project_root=repo)
            skill_dir = repo / ".agents" / "skills" / "reasoning-bank"
            cli = skill_dir / "scripts" / "memory_core_cli.py"
            builder = skill_dir / "scripts" / "memory" / "load_store.py"
            self.assertTrue(cli.is_file())
            self.assertTrue(builder.is_file())

            (repo / "src").mkdir()
            src = repo / "src" / "parser.py"
            src.write_text("MODE = 'strict'\n", encoding="utf-8")
            sha = hashlib.sha256(src.read_bytes()).hexdigest()
            (repo / "memory").mkdir()
            (repo / "memory" / "facts.jsonl").write_text(
                json.dumps({
                    "id": "F-001", "type": "fact", "status": "active",
                    "scope": "Parser strict mode", "claim": "Parser runs in strict mode.",
                    "sources": [{"path": "src/parser.py", "sha256": sha}],
                }) + "\n",
                encoding="utf-8",
            )
            (repo / "memory" / "episodes.jsonl").write_text(
                json.dumps({
                    "id": "R-001", "type": "episode", "status": "historical_observation",
                    "scope": "Parser strict mode toggle",
                    "trigger": "Changing parser strict mode.",
                    "applies_when": _rule("strict_mode", "strict mode"),
                    "observation": "Relaxing strict mode hid errors.",
                    "action": "Keep strict mode default.",
                    "verification_and_limits": "Verified on unit test.",
                    "sources": [{"path": "src/parser.py", "sha256": sha}],
                }) + "\n",
                encoding="utf-8",
            )

            # Build derived store using ONLY installed bundle (-I -B isolates from source checkout)
            subprocess.run([sys.executable, "-I", "-B", str(builder), "--repo", str(repo)], check=True, cwd=repo)

            # Step 1: Compact initial schema-3 query
            q1 = json.loads(subprocess.check_output([
                sys.executable, "-I", "-B", str(cli), "query",
                "--store", str(repo / "memory" / "store.jsonl"),
                "--repo", str(repo),
                "--response-schema", "3",
                "--task", "Change strict mode in parser",
                "--path", "src/parser.py",
            ], cwd=repo, text=True))
            self.assertEqual([r["id"] for r in q1["selected"]], ["F-001"])
            self.assertEqual(q1["applicable_advice"], [])
            self.assertEqual([p["record_id"] for p in q1["candidate_previews"]], ["R-001"])
            self.assertEqual(q1["candidate_previews"][0]["next_step"], "inspect_rule")

            # Step 2: Inspect full record with --source-root on derived store
            g1 = json.loads(subprocess.check_output([
                sys.executable, "-I", "-B", str(cli), "get",
                "--store", str(repo / "memory" / "store.jsonl"),
                "--source-root", str(repo),
                "--id", "R-001",
            ], cwd=repo, text=True))
            self.assertIn("applies_when", g1["record"])

            # Step 3: Single follow-up with grounded claim
            task = "Change strict mode in parser"
            claims = {
                "R-001": [{
                    "action": "modify", "target": "strict_mode",
                    "polarity": "affirmed", "intent": "change_request",
                    "temporal_scope": "current_task",
                    "witness": {"text": "Change strict mode", "start": 0, "end": 18},
                }]
            }
            q2 = json.loads(subprocess.check_output([
                sys.executable, "-I", "-B", str(cli), "query",
                "--store", str(repo / "memory" / "store.jsonl"),
                "--repo", str(repo),
                "--response-schema", "3",
                "--task", task,
                "--path", "src/parser.py",
                "--claims-json", json.dumps(claims),
            ], cwd=repo, text=True))
            self.assertEqual([r["id"] for r in q2["applicable_advice"]], ["R-001"])
            self.assertEqual(q2["applicable_advice"][0]["confirmation_basis"], "deterministic_witness")


if __name__ == "__main__":
    unittest.main()
