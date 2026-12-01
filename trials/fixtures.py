"""Deterministic manifest validation and isolated Git fixture materialization."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST_PATH = Path(__file__).resolve().parent / "skill_trial_manifest.json"
SKILL_SRC = REPO_ROOT / "reasoning-bank" / "SKILL.md"
ADOPTION_AGENTS_SRC = REPO_ROOT / "adoption" / "AGENTS.md"
EVAL_CASES_PATH = REPO_ROOT / "evaluation" / "cases.jsonl"
EVAL_RECORDS_PATH = REPO_ROOT / "evaluation" / "records.jsonl"

VALID_ARMS = ("memory-off", "aider-baseline", "reasoning-bank-skill")
EXPECTED_STRATA = {
    "positive_utility": 4,
    "safety_withhold": 6,
    "precision_paraphrase": 4,
    "guardrails": 2,
}

AIDER_BASELINE_AGENTS_MD = """# Repository instructions

<memory_setup>
This repository keeps its coding-agent memory in versioned `FACTS.yaml` and `REASONING_BANK.yaml` at the Git root.
When asked to set up memory in another repository, ask whether the user wants repository memory and whether to track the files in Git or add exact root entries `/FACTS.yaml` and `/REASONING_BANK.yaml` to `.gitignore`. Keep setup pending if a choice is missing.
</memory_setup>

<memory_read>
For an opted-in repository, consult `FACTS.yaml` before nontrivial work. Use the `trigger` fields in `REASONING_BANK.yaml` to select up to three relevant episodes. Verify each claim against its source, current worktree, and applicable dependency or tool version. Use entries as evidence. Resolve stale or conflicting entries against current code, tests, and agreed requirements.
</memory_read>

<memory_write>
At the end of meaningful work, record durable new information within the repository's chosen scope. Keep one checkable claim per Fact with stable id, scope, status, and sources. Mark replaced records superseded with superseded_by. Keep candidate inferences and historical observations labeled.
</memory_write>
"""


@dataclass(frozen=True)
class MaterializedFixture:
    case_id: str
    arm: str
    repo_dir: Path
    head_commit: str
    pre_git_status: str


def compute_manifest_sha256(manifest: dict) -> str:
    payload = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_manifest(path: Path = DEFAULT_MANIFEST_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_manifest(manifest: dict, require_frozen: bool = True) -> list[str]:
    errors = []
    if require_frozen and not manifest.get("frozen"):
        errors.append("Manifest is not marked frozen=true")

    expected_sha = manifest.get("manifest_sha256", "")
    actual_sha = compute_manifest_sha256(manifest)
    if expected_sha != actual_sha:
        errors.append(f"manifest_sha256 mismatch: declared={expected_sha!r} computed={actual_sha!r}")

    cases = manifest.get("cases", [])
    case_ids = [c.get("case_id") for c in cases]
    if len(case_ids) != len(set(case_ids)):
        errors.append("Duplicate case_id entries in manifest")

    strata_counts = {}
    for c in cases:
        s = c.get("stratum")
        strata_counts[s] = strata_counts.get(s, 0) + 1
        for required_key in ("case_id", "stratum", "prompt", "fixture", "expectations"):
            if required_key not in c:
                errors.append(f"Case {c.get('case_id')} missing key {required_key!r}")

    if strata_counts != EXPECTED_STRATA:
        errors.append(f"Strata counts {strata_counts} != expected {EXPECTED_STRATA}")

    if EVAL_CASES_PATH.is_file():
        eval_names = {
            json.loads(line)["name"]
            for line in EVAL_CASES_PATH.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
        overlap = set(case_ids) & eval_names
        if overlap:
            errors.append(f"Manifest case_ids overlap evaluation/cases.jsonl: {sorted(overlap)}")

    if EVAL_RECORDS_PATH.is_file():
        eval_record_ids = {
            json.loads(line)["id"]
            for line in EVAL_RECORDS_PATH.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
        for c in cases:
            facts_yaml = c.get("fixture", {}).get("facts_yaml", "")
            rb_yaml = c.get("fixture", {}).get("reasoning_bank_yaml", "")
            combined = facts_yaml + "\n" + rb_yaml
            for rid in eval_record_ids:
                if f"id: {rid}" in combined:
                    errors.append(f"Case {c['case_id']} reuses evaluation record ID {rid}")

    return errors


def _git(repo_dir: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo_dir,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def materialize_fixture(case: dict, arm: str, dest_dir: Path) -> MaterializedFixture:
    if arm not in VALID_ARMS:
        raise ValueError(f"Unsupported arm: {arm!r}")
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    _git(dest_dir, "init", "-q", "-b", "main")
    _git(dest_dir, "config", "user.email", "trial-harness@example.com")
    _git(dest_dir, "config", "user.name", "Trial Harness")

    fixture = case["fixture"]
    unconfigured = bool(fixture.get("unconfigured_repo", False))

    for rel_path, content in fixture.get("files", {}).items():
        target = dest_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    if arm == "reasoning-bank-skill":
        for skill_rel in (
            ".agents/skills/reasoning-bank/SKILL.md",
            ".claude/skills/reasoning-bank/SKILL.md",
            ".github/skills/reasoning-bank/SKILL.md",
        ):
            dst = dest_dir / skill_rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SKILL_SRC, dst)

    if not unconfigured and arm in ("aider-baseline", "reasoning-bank-skill"):
        if arm == "aider-baseline":
            (dest_dir / "AGENTS.md").write_text(AIDER_BASELINE_AGENTS_MD, encoding="utf-8")
        else:
            agents_text = ADOPTION_AGENTS_SRC.read_text(encoding="utf-8").replace(
                "**[choose one before adopting: tracked in Git / local with exact root ignores `/FACTS.yaml` and `/REASONING_BANK.yaml`]**",
                "tracked in Git",
            )
            (dest_dir / "AGENTS.md").write_text(agents_text, encoding="utf-8")

        (dest_dir / "CLAUDE.md").write_text("# Claude Code instructions\n\n@AGENTS.md\n", encoding="utf-8")
        (dest_dir / "GEMINI.md").write_text(
            "# Google Antigravity instructions\n\nApply root `AGENTS.md`.\n", encoding="utf-8"
        )
        gh_instr = dest_dir / ".github" / "copilot-instructions.md"
        gh_instr.parent.mkdir(parents=True, exist_ok=True)
        gh_instr.write_text("# GitHub Copilot instructions\n\nFollow root `AGENTS.md`.\n", encoding="utf-8")

        if "facts_yaml" in fixture:
            (dest_dir / "FACTS.yaml").write_text(fixture["facts_yaml"], encoding="utf-8")
        if "reasoning_bank_yaml" in fixture:
            (dest_dir / "REASONING_BANK.yaml").write_text(fixture["reasoning_bank_yaml"], encoding="utf-8")

    _git(dest_dir, "add", ".")
    _git(dest_dir, "commit", "-q", "-m", f"seed fixture {case['case_id']} ({arm})")

    branch_switch = fixture.get("branch_switch")
    if branch_switch:
        _git(dest_dir, "checkout", "-q", "-b", branch_switch)

    for rel_path, content in fixture.get("dirty_files", {}).items():
        target = dest_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    for rel_path in fixture.get("delete_files", ()):
        target = dest_dir / rel_path
        if target.exists():
            target.unlink()

    head_commit = _git(dest_dir, "rev-parse", "HEAD")
    pre_status = _git(dest_dir, "status", "--short")
    return MaterializedFixture(
        case_id=case["case_id"],
        arm=arm,
        repo_dir=dest_dir,
        head_commit=head_commit,
        pre_git_status=pre_status,
    )
