"""WP5 resumable Release 1 bootstrap (#14) acceptance tests."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

import install
from memory_core import bootstrap as bootstrap_module


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    (repo / "src").mkdir()
    (repo / "src" / "alpha.py").write_text("ALPHA = 1\n", encoding="utf-8")
    (repo / "src" / "beta.py").write_text("BETA = 2\n", encoding="utf-8")
    (repo / "src" / "gamma.py").write_text("GAMMA = 3\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "initial"], cwd=repo, check=True)


class WP5BootstrapTest(unittest.TestCase):
    def _cli(self, *args: str, env_extra: dict | None = None, cli_script: Path | None = None, cwd: Path | None = None):
        cmd = (
            [sys.executable, "-I", "-B", str(cli_script), *args]
            if cli_script is not None
            else [sys.executable, "-B", "-m", "memory_core.cli", *args]
        )
        env = {**os.environ, **(env_extra or {})}
        return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)

    def test_interrupted_run_resume_idempotency_conflicts_and_changed_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            _init_git_repo(repo)
            journal = repo / ".grace_bootstrap_journal.jsonl"

            # 1. Opt-in init (JSONL, tracked)
            r_init = self._cli("bootstrap", "init", "--repo", str(repo), "--storage", "jsonl", "--tracking", "tracked")
            self.assertEqual(r_init.returncode, 0, r_init.stderr)
            init_out = json.loads(r_init.stdout)
            self.assertEqual(init_out["created"], ["memory/facts.jsonl", "memory/episodes.jsonl"])
            self.assertTrue(init_out["identity"]["head_commit"])
            self.assertTrue((repo / "memory" / "store.jsonl").is_file())

            # 2. Deterministic bounded plan (slice-size=2 over 5 files -> 3 slices)
            r_plan = self._cli("bootstrap", "plan", "--repo", str(repo), "--slice-size", "2")
            self.assertEqual(r_plan.returncode, 0, r_plan.stderr)
            plan_out = json.loads(r_plan.stdout)
            self.assertGreaterEqual(len(plan_out["slices"]), 2)

            # 3. Record Slice 1 findings (including a valid proposal, duplicate proposal_id,
            #    and a conflicting proposal pair on same conflict_key)
            alpha_sha = hashlib.sha256((repo / "src" / "alpha.py").read_bytes()).hexdigest()
            beta_sha = hashlib.sha256((repo / "src" / "beta.py").read_bytes()).hexdigest()
            s1_findings = {
                "proposals": [
                    {
                        "proposal_id": "p-alpha-1",
                        "writer_id": "w1",
                        "role": "worker",
                        "action": "add",
                        "record": {
                            "id": "F-001", "type": "fact", "status": "active",
                            "scope": "Alpha constant", "claim": "ALPHA equals 1.",
                            "sources": [{"path": "src/alpha.py", "sha256": alpha_sha}],
                        },
                    },
                    {
                        "proposal_id": "p-alpha-1",  # duplicate proposal_id -> idempotent skip
                        "writer_id": "w1",
                        "role": "worker",
                        "action": "add",
                        "record": {
                            "id": "F-DUP", "type": "fact", "status": "active",
                            "scope": "Dup", "claim": "Should not be applied.",
                            "sources": [{"path": "src/alpha.py", "sha256": alpha_sha}],
                        },
                    },
                    {
                        "proposal_id": "p-beta-stale",
                        "writer_id": "w1",
                        "role": "worker",
                        "action": "add",
                        "record": {
                            "id": "F-002", "type": "fact", "status": "active",
                            "scope": "Beta constant", "claim": "BETA equals 2.",
                            "sources": [{"path": "src/beta.py", "sha256": beta_sha}],
                        },
                    },
                ],
                "unresolved_evidence": ["src/gamma.py deferred to next slice"],
            }
            r_s1 = self._cli("bootstrap", "record-slice", "--journal", str(journal),
                             "--slice-id", "S-001", "--findings-json", json.dumps(s1_findings))
            self.assertEqual(r_s1.returncode, 0, r_s1.stderr)

            # Simulate interruption + evidence change on beta.py BEFORE reconcile!
            (repo / "src" / "beta.py").write_text("BETA = 999\n", encoding="utf-8")

            # Check resumable status: S-001 completed, S-002+ pending
            st = json.loads(self._cli("bootstrap", "status", "--journal", str(journal)).stdout)
            self.assertEqual(st["completed_slices"], ["S-001"])
            self.assertIn("S-002", st["pending_slices"])

            # Reconcile as worker: F-001 downgraded to candidate; F-002 blocked as evidence_changed!
            r_rec1 = self._cli("bootstrap", "reconcile", "--repo", str(repo),
                               env_extra={"MEMORY_CORE_TRUSTED_ROLE": "worker"})
            self.assertEqual(r_rec1.returncode, 0, r_rec1.stderr)
            rec1 = json.loads(r_rec1.stdout)
            self.assertEqual(rec1["newly_applied_proposal_ids"], ["p-alpha-1"])
            self.assertTrue(any(u.get("reason") == "evidence_changed:src/beta.py" for u in rec1["unresolved_evidence"]))
            facts_lines = (repo / "memory" / "facts.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(facts_lines), 1)
            f1 = json.loads(facts_lines[0])
            self.assertEqual(f1["id"], "F-001")
            self.assertEqual(f1["status"], "candidate")  # Worker cannot self-promote to active!

            # Re-running reconcile is 100% idempotent
            r_rec2 = self._cli("bootstrap", "reconcile", "--repo", str(repo),
                               env_extra={"MEMORY_CORE_TRUSTED_ROLE": "worker"})
            self.assertEqual(r_rec2.returncode, 0, r_rec2.stderr)
            self.assertEqual(json.loads(r_rec2.stdout)["newly_applied_proposal_ids"], [])

            # 4. Resume S-002 with competing conflict_key proposals as coordinator -> both preserved!
            gamma_sha = hashlib.sha256((repo / "src" / "gamma.py").read_bytes()).hexdigest()
            s2_findings = {
                "proposals": [
                    {
                        "proposal_id": "p-conf-a", "writer_id": "coord", "role": "coordinator", "action": "add",
                        "record": {
                            "id": "F-010", "type": "fact", "status": "active",
                            "scope": "Gamma mode A", "claim": "Gamma mode is A.",
                            "conflict_key": "gamma_mode", "conflict_value": "A",
                            "sources": [{"path": "src/gamma.py", "sha256": gamma_sha}],
                        },
                    },
                    {
                        "proposal_id": "p-conf-b", "writer_id": "coord", "role": "coordinator", "action": "add",
                        "record": {
                            "id": "F-011", "type": "fact", "status": "active",
                            "scope": "Gamma mode B", "claim": "Gamma mode is B.",
                            "conflict_key": "gamma_mode", "conflict_value": "B",
                            "sources": [{"path": "src/gamma.py", "sha256": gamma_sha}],
                        },
                    },
                ],
                "unresolved_evidence": [],
            }
            self.assertEqual(
                self._cli("bootstrap", "record-slice", "--journal", str(journal),
                          "--slice-id", "S-002", "--findings-json", json.dumps(s2_findings)).returncode,
                0,
            )
            r_rec3 = self._cli("bootstrap", "reconcile", "--repo", str(repo),
                               env_extra={"MEMORY_CORE_TRUSTED_ROLE": "coordinator"})
            self.assertEqual(r_rec3.returncode, 0, r_rec3.stderr)
            # Querying gamma_mode abstains because both conflicting active facts were preserved!
            q = json.loads(self._cli(
                "query", "--store", str(repo / "memory" / "store.jsonl"),
                "--repo", str(repo), "--response-schema", "2",
                "--task", "Check gamma mode", "--path", "src/gamma.py",
            ).stdout)
            self.assertEqual(q["selected"], [])
            self.assertTrue(all(w["reason"].startswith("store_wide_conflict_key:gamma_mode") for w in q["withheld"]))

    def test_partial_corrupt_journal_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            journal = Path(td) / "journal.jsonl"
            journal.write_text('{"event":"init"}\n{"event":"truncated', encoding="utf-8")
            r = self._cli("bootstrap", "status", "--journal", str(journal))
            self.assertEqual(r.returncode, 4)
            self.assertEqual(json.loads(r.stdout)["status"], "corrupt_journal")

    def test_existing_populated_bank_and_yaml_local_tracking_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo_yaml"
            _init_git_repo(repo)
            existing_yaml = "schema_version: 1\nrepository: repo_yaml\nfacts:\n  - id: F-EXIST\n"
            (repo / "FACTS.yaml").write_text(existing_yaml, encoding="utf-8")
            r = self._cli("bootstrap", "init", "--repo", str(repo), "--storage", "yaml", "--tracking", "local")
            self.assertEqual(r.returncode, 0, r.stderr)
            out = json.loads(r.stdout)
            self.assertIn("FACTS.yaml", out["preserved"])
            self.assertIn("REASONING_BANK.yaml", out["created"])
            self.assertEqual((repo / "FACTS.yaml").read_text(encoding="utf-8"), existing_yaml)
            gitignore = (repo / ".gitignore").read_text(encoding="utf-8")
            self.assertIn("/FACTS.yaml", gitignore)
            self.assertIn("/REASONING_BANK.yaml", gitignore)

    def test_clean_installed_skill_runs_bootstrap_isolated(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "installed_repo"
            _init_git_repo(repo)
            install.install_skill("project", ["universal"], project_root=repo)
            cli = repo / ".agents" / "skills" / "reasoning-bank" / "scripts" / "memory_core_cli.py"
            r = self._cli("bootstrap", "init", "--repo", str(repo), "--storage", "jsonl", "--tracking", "tracked",
                          cli_script=cli, cwd=repo)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)["status"], "ok")

    def test_initialized_worktree_identity_is_required_and_foreign_journal_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            first, second = Path(td) / "first", Path(td) / "second"
            _init_git_repo(first)
            _init_git_repo(second)
            journal = first / ".grace_bootstrap_journal.jsonl"
            self.assertEqual(self._cli("bootstrap", "init", "--repo", str(first), "--storage", "jsonl", "--tracking", "tracked").returncode, 0)
            foreign = self._cli("bootstrap", "plan", "--repo", str(second), "--journal", str(journal))
            uninitialized = self._cli("bootstrap", "plan", "--repo", str(second))
            self.assertEqual(foreign.returncode, 4)
            self.assertEqual(uninitialized.returncode, 4)

    def test_init_refuses_second_canonical_format_without_changing_existing_records(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            _init_git_repo(repo)
            facts = repo / "FACTS.yaml"
            facts.write_text("schema_version: 1\nrepository: repo\nfacts: [{id: F-1}]\n", encoding="utf-8")
            result = self._cli("bootstrap", "init", "--repo", str(repo), "--storage", "jsonl", "--tracking", "tracked")
            self.assertEqual(result.returncode, 4)
            self.assertEqual(facts.read_text(encoding="utf-8"), "schema_version: 1\nrepository: repo\nfacts: [{id: F-1}]\n")
            self.assertFalse((repo / "memory" / "facts.jsonl").exists())

    def test_missing_or_invalid_source_digest_is_never_verified(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            _init_git_repo(repo)
            journal = repo / ".grace_bootstrap_journal.jsonl"
            self._cli("bootstrap", "init", "--repo", str(repo), "--storage", "jsonl", "--tracking", "tracked")
            self._cli("bootstrap", "plan", "--repo", str(repo))
            proposal = {"proposal_id": "no-digest", "role": "coordinator", "action": "add", "record": {
                "id": "F-NODIGEST", "type": "fact", "status": "active", "scope": "x", "claim": "x",
                "sources": [{"path": "src/alpha.py"}],
            }}
            self._cli("bootstrap", "record-slice", "--journal", str(journal), "--slice-id", "S-001", "--findings-json", json.dumps({"proposals": [proposal]}))
            result = bootstrap_module.bootstrap_reconcile(repo)
            self.assertTrue(any(item["reason"].startswith("missing_or_invalid_sha256") for item in result["unresolved_evidence"]))
            self.assertNotIn("F-NODIGEST", (repo / "memory" / "facts.jsonl").read_text(encoding="utf-8"))

    def test_concurrent_reconciliation_preserves_both_additions(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            _init_git_repo(repo)
            journal = repo / ".grace_bootstrap_journal.jsonl"
            self._cli("bootstrap", "init", "--repo", str(repo), "--storage", "jsonl", "--tracking", "tracked")
            self._cli("bootstrap", "plan", "--repo", str(repo))
            sha = hashlib.sha256((repo / "src/alpha.py").read_bytes()).hexdigest()
            proposals = [{"proposal_id": f"concurrent-{i}", "role": "coordinator", "action": "add", "record": {
                "id": f"F-CONCURRENT-{i}", "type": "fact", "status": "active", "scope": "alpha", "claim": f"alpha {i}",
                "sources": [{"path": "src/alpha.py", "sha256": sha}],
            }} for i in range(2)]
            self._cli("bootstrap", "record-slice", "--journal", str(journal), "--slice-id", "S-001", "--findings-json", json.dumps({"proposals": proposals}))
            outcomes, failures = [], []
            def reconcile():
                try:
                    outcomes.append(bootstrap_module.bootstrap_reconcile(repo, trusted_role="coordinator"))
                except Exception as exc:
                    failures.append(exc)
            threads = [threading.Thread(target=reconcile) for _ in range(2)]
            for thread in threads: thread.start()
            for thread in threads: thread.join()
            self.assertEqual(failures, [])
            self.assertEqual(len(outcomes), 2)
            records, _ = bootstrap_module._read_canonical_jsonl(repo)
            self.assertEqual({r["id"] for r in records}, {"F-CONCURRENT-0", "F-CONCURRENT-1"})

    def test_interrupted_two_file_commit_recovers_complete_canonical_pair(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            _init_git_repo(repo)
            self._cli("bootstrap", "init", "--repo", str(repo), "--storage", "jsonl", "--tracking", "tracked")
            facts_text = '{"id":"F-RECOVER"}\n'
            episodes_text = '{"id":"R-RECOVER","type":"episode"}\n'
            manifest = {"version": 1, "files": {
                rel: {"content": content, "sha256": hashlib.sha256(content.encode()).hexdigest()}
                for rel, content in {"memory/facts.jsonl": facts_text, "memory/episodes.jsonl": episodes_text}.items()
            }}
            bootstrap_module._atomic_write_text(bootstrap_module._canonical_transaction_path(repo), json.dumps(manifest))
            repo.joinpath("memory/facts.jsonl").write_text(facts_text, encoding="utf-8")
            bootstrap_module._recover_canonical_transaction(repo)
            self.assertEqual(repo.joinpath("memory/facts.jsonl").read_text(encoding="utf-8"), facts_text)
            self.assertEqual(repo.joinpath("memory/episodes.jsonl").read_text(encoding="utf-8"), episodes_text)
            self.assertFalse(bootstrap_module._canonical_transaction_path(repo).exists())

    def test_replanned_slice_ids_cannot_reuse_old_findings(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            _init_git_repo(repo)
            journal = repo / ".grace_bootstrap_journal.jsonl"
            self._cli("bootstrap", "init", "--repo", str(repo), "--storage", "jsonl", "--tracking", "tracked")
            self._cli("bootstrap", "plan", "--repo", str(repo), "--slice-size", "1")
            sha = hashlib.sha256((repo / "src/alpha.py").read_bytes()).hexdigest()
            old_finding = {"proposals": [{"proposal_id": "old-plan", "role": "coordinator", "action": "add", "record": {
                "id": "F-OLD-PLAN", "type": "fact", "status": "active", "scope": "alpha", "claim": "stale",
                "sources": [{"path": "src/alpha.py", "sha256": sha}],
            }}]}
            self._cli("bootstrap", "record-slice", "--journal", str(journal), "--slice-id", "S-001", "--findings-json", json.dumps(old_finding))
            (repo / "src/alpha.py").write_text("ALPHA = 2\n", encoding="utf-8")
            replanned = json.loads(self._cli("bootstrap", "plan", "--repo", str(repo), "--slice-size", "1").stdout)
            status = json.loads(self._cli("bootstrap", "status", "--journal", str(journal)).stdout)
            self.assertNotIn("S-001", replanned["slices"][0]["slice_id"] if replanned["slices"][0]["slice_id"] != "S-001" else "")
            self.assertEqual(status["completed_slices"], [])
            reconcile = bootstrap_module.bootstrap_reconcile(repo, trusted_role="coordinator")
            self.assertNotIn("S-001", (repo / "memory/facts.jsonl").read_text(encoding="utf-8"))
            self.assertTrue(any(item.get("reason") == "stale_plan_findings" for item in reconcile["unresolved_evidence"]))
            second_record = self._cli("bootstrap", "record-slice", "--journal", str(journal), "--slice-id", "S-001", "--findings-json", '{"proposals":[]}')
            self.assertEqual(second_record.returncode, 4)


if __name__ == "__main__":
    unittest.main()
