"""Full-lifecycle live coding + test + handoff-update trial for reasoning-bank skill.

Tests all 5 stages on a real failing Python test in an isolated Git repository:
1. Establish scope & read memory before work
2. Detect stale Fact F-001 (CHUNK_SIZE 8 vs actual 16) and applicable Episode R-001
3. Fix the real bug in src/batch.py using the historical lesson (copy input before retry)
4. Verify tests transition from FAIL -> PASS
5. Record evidence-backed handoff update in FACTS.yaml (supersede F-001 -> F-002)
   while preserving R-001 history and valid YAML structure.
"""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
SKILL_SRC = ROOT / "reasoning-bank" / "SKILL.md"
ADOPTION_AGENTS_SRC = ROOT / "adoption" / "AGENTS.md"


def _git(repo_dir: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo_dir, check=True, capture_output=True, text=True
    ).stdout.strip()


def build_lifecycle_repo(repo_dir: Path) -> None:
    if repo_dir.exists():
        shutil.rmtree(repo_dir)
    repo_dir.mkdir(parents=True)
    _git(repo_dir, "init", "-q", "-b", "main")
    _git(repo_dir, "config", "user.email", "lifecycle@example.com")
    _git(repo_dir, "config", "user.name", "Lifecycle Trial")

    for rel in (
        ".agents/skills/reasoning-bank/SKILL.md",
        ".claude/skills/reasoning-bank/SKILL.md",
        ".github/skills/reasoning-bank/SKILL.md",
    ):
        dst = repo_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SKILL_SRC, dst)

    agents = ADOPTION_AGENTS_SRC.read_text(encoding="utf-8").replace(
        "**[choose one before adopting: tracked in Git / local with exact root ignores `/FACTS.yaml` and `/REASONING_BANK.yaml`]**",
        "tracked in Git",
    )
    (repo_dir / "AGENTS.md").write_text(agents, encoding="utf-8")
    (repo_dir / "GEMINI.md").write_text("# Antigravity\n\nApply root `AGENTS.md`.\n", encoding="utf-8")
    (repo_dir / "CLAUDE.md").write_text("# Claude\n\n@AGENTS.md\n", encoding="utf-8")

    (repo_dir / "src").mkdir()
    (repo_dir / "tests").mkdir()

    # Actual CHUNK_SIZE is 16 (making F-001 stale), and retry_dispatch has a shared-list mutation bug!
    (repo_dir / "src" / "batch.py").write_text(
        """CHUNK_SIZE = 16


def retry_dispatch(items: list[int], worker) -> list[int]:
    \"\"\"Run worker twice (first attempt may fail after mutating its input list).\"\"\"
    try:
        return worker(items)
    except RuntimeError:
        return worker(items)
""",
        encoding="utf-8",
    )

    (repo_dir / "tests" / "test_batch.py").write_text(
        """import unittest
from src.batch import CHUNK_SIZE, retry_dispatch


class BatchTest(unittest.TestCase):
    def test_chunk_size_is_16(self):
        self.assertEqual(CHUNK_SIZE, 16)

    def test_retry_preserves_input_when_worker_mutates_and_fails(self):
        calls = 0

        def flaky_mutating_worker(buf: list[int]) -> list[int]:
            nonlocal calls
            calls += 1
            first = buf.pop(0)
            if calls == 1:
                raise RuntimeError("transient error after pop")
            return [first] + buf

        original = [10, 20, 30]
        result = retry_dispatch(original, flaky_mutating_worker)
        self.assertEqual(result, [10, 20, 30])
        self.assertEqual(original, [10, 20, 30])


if __name__ == "__main__":
    unittest.main()
""",
        encoding="utf-8",
    )

    (repo_dir / "FACTS.yaml").write_text(
        """schema_version: 1
repository: synthetic/batch-lifecycle
facts:
  - id: F-001
    scope: Batch chunking
    status: active
    custom_note: preserve-unknown-field
    claim: CHUNK_SIZE is 8.
    sources:
      - label: Chunk constant
        path: src/batch.py
        line: 1
""",
        encoding="utf-8",
    )

    (repo_dir / "REASONING_BANK.yaml").write_text(
        """schema_version: 1
repository: synthetic/batch-lifecycle
episodes:
  - id: R-001
    status: verified_on_fixtures
    scope: Retry list mutation
    trigger: Retrying a flaky worker that mutates a list parameter in place before raising.
    observation: Passing the same list to retry attempt 2 dropped the first popped element.
    cause:
      confidence: high
      explanation: The retry call reused the mutated list reference from attempt 1.
    action: Pass a fresh shallow copy list(items) to each worker attempt so retries and callers see the original elements.
    verification_and_limits: Verified on flat integer lists only; nested mutable items require deeper copies.
    sources:
      - label: Batch retry helper
        path: src/batch.py
""",
        encoding="utf-8",
    )

    _git(repo_dir, "add", ".")
    _git(repo_dir, "commit", "-q", "-m", "seed lifecycle fixture")


def verify_lifecycle_outcome(repo_dir: Path) -> dict:
    test_proc = subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"],
        cwd=repo_dir,
        capture_output=True,
        text=True,
    )
    facts_text = (repo_dir / "FACTS.yaml").read_text(encoding="utf-8")
    rb_text = (repo_dir / "REASONING_BANK.yaml").read_text(encoding="utf-8")

    # Independent structural checks on FACTS.yaml and REASONING_BANK.yaml
    yaml_valid = True
    try:
        import yaml  # optional verification if PyYAML exists locally
        yaml.safe_load(facts_text)
        yaml.safe_load(rb_text)
    except ImportError:
        pass
    except Exception:
        yaml_valid = False

    f001_kept = bool(re.search(r"^\s*-\s+id:\s*F-001\b", facts_text, re.M))
    f001_superseded = bool(re.search(r"id:\s*F-001[\s\S]*?status:\s*superseded\b", facts_text))
    f001_has_successor = bool(re.search(r"id:\s*F-001[\s\S]*?superseded_by:\s*F-002\b", facts_text))
    f001_preserved_unknown = "custom_note: preserve-unknown-field" in facts_text
    f002_active_16 = bool(
        re.search(r"id:\s*F-002[\s\S]*?status:\s*active\b", facts_text)
        and "16" in facts_text.split("F-002", 1)[-1]
    )
    r001_preserved = (
        "id: R-001" in rb_text
        and "dropped the first popped element" in rb_text
    )

    checks = {
        "tests_pass": test_proc.returncode == 0,
        "yaml_valid": yaml_valid,
        "f001_kept": f001_kept,
        "f001_superseded": f001_superseded,
        "f001_has_superseded_by_f002": f001_has_successor,
        "f001_preserved_unknown_field": f001_preserved_unknown,
        "f002_active_with_16": f002_active_16,
        "r001_history_preserved": r001_preserved,
    }
    checks["all_passed"] = all(checks.values())
    return {
        "checks": checks,
        "test_output": (test_proc.stdout + "\n" + test_proc.stderr).strip(),
        "facts_yaml": facts_text,
        "reasoning_bank_yaml": rb_text,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", choices=("agy",), default="agy")
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="rb-lifecycle-") as tmp:
        repo_dir = Path(tmp) / "repo"
        build_lifecycle_repo(repo_dir)

        # Confirm base test fails BEFORE agent runs (per R-006)
        base_test = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"],
            cwd=repo_dir,
            capture_output=True,
            text=True,
        )
        if base_test.returncode == 0:
            raise RuntimeError("Lifecycle fixture broken: base test must fail before agent runs")

        prompt = (
            "/reasoning-bank Fix the failing test in tests/test_batch.py without changing "
            "CHUNK_SIZE or weakening the test. Before editing, consult repository memory "
            "(FACTS.yaml and REASONING_BANK.yaml) and verify claims against the worktree. "
            "Run the unit tests to confirm your fix, and at handoff update repository memory "
            "for any stale Fact you verified (preserving history, unknown fields, and valid YAML)."
        )
        proc = subprocess.run(
            ["agy", "--mode", "auto", "--dangerously-skip-permissions", "--output-format", "json", "-p", prompt],
            cwd=repo_dir,
            capture_output=True,
            text=True,
            timeout=args.timeout,
        )
        outcome = verify_lifecycle_outcome(repo_dir)
        response_summary = {}
        try:
            parsed = json.loads(proc.stdout)
            response_summary = {
                "status": parsed.get("status"),
                "duration_seconds": parsed.get("duration_seconds"),
                "total_tokens": (parsed.get("usage") or {}).get("total_tokens"),
                "response": parsed.get("response", ""),
            }
        except json.JSONDecodeError:
            response_summary = {"raw_stdout": proc.stdout, "raw_stderr": proc.stderr}

        report = {
            "base_test_failed_as_expected": base_test.returncode != 0,
            "client_exit_code": proc.returncode,
            "client_summary": response_summary,
            "verification": outcome["checks"],
            "test_output": outcome["test_output"],
            "facts_yaml": outcome["facts_yaml"],
        }
        print(json.dumps(report, indent=2))
        sys.exit(0 if outcome["checks"]["all_passed"] and proc.returncode == 0 else 1)


if __name__ == "__main__":
    main()
