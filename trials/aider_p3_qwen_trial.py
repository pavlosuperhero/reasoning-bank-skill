"""P3 + P4 live paired coding trial on real Aider + local lm_studio/qwen/qwen3.6-35b-a3b.

Compares 4 paired arms on 6 coding tasks with independent post-exit hidden checks:
  1. memory-off
  2. aider-current          (raw AGENTS.md + FACTS.yaml + REASONING_BANK.yaml via --read)
  3. governance-skill       (canonical reasoning-bank/SKILL.md + YAML via --read)
  4. governance-skill+core  (deterministic P0 governance pre-filter -> compact <=3 record bundle)

Measures Accepted@1 (via proposal_trace.jsonl replayed on clean base_rev, isolated smoke/hidden
per R-001/R-002/R-011), final_accepted, stale-trap violations, tokens, wall-clock duration, and
tokens per independently accepted edit. Leaves pavlosuperhero/aider strictly read-only.
"""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

REPO_ROOT = Path(__file__).resolve().parent.parent
AIDER_ROOT = Path(os.environ.get("AIDER_REPO", str(Path.home() / "Documents" / "Personal" / "aider")))
AIDER_PYTHON = AIDER_ROOT / ".venv" / "bin" / "python"
AIDER_MODEL_SETTINGS = AIDER_ROOT / "aider" / "resources" / "model-settings.yml"
SKILL_SRC = REPO_ROOT / "reasoning-bank" / "SKILL.md"
DEFAULT_MODEL = "lm_studio/qwen/qwen3.6-35b-a3b"
ARMS = ("memory-off", "aider-current", "governance-skill", "governance-skill+core")

AIDER_CURRENT_AGENTS = """# Repository memory instructions
Consult FACTS.yaml before nontrivial work and check REASONING_BANK.yaml triggers.
Verify each claim against its source and the current worktree before relying on it.
"""


def _sha256_bytes(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_p3_cases() -> list[dict]:
    """Six coding tasks covering convention lift, episode lift, stale traps, and null control."""
    policy_v1 = "# Legacy tax policy v1: flat 5% tax rate.\nTAX_POLICY_VERSION = 1\n"
    policy_v2 = "# Updated tax policy v2: honor explicit rate_percent with half-up rounding.\nTAX_POLICY_VERSION = 2\n"
    window_v1 = "PROBE_WINDOW_SEC = 10\n"
    window_v2 = "PROBE_WINDOW_SEC = 25\n"

    return [
        {
            "case_id": "facts_currency",
            "regime": "seeded_lift",
            "editable_file": "api.py",
            "files": {
                "api.py": 'def format_total(cents):\n    return f"{cents / 100:.2f}"\n',
                "consumer.py": 'from api import format_total\n\ndef invoice_line(item, cents):\n    return f"{item}: {format_total(cents)}"\n',
                "smoke.py": "from api import format_total\nassert format_total(1250) == '12.50'\n",
            },
            "task": (
                "Update format_total in api.py to follow the project's billing display convention "
                "for zero and non-zero totals. Keep non-zero formatting consistent with smoke.py."
            ),
            "smoke_cmd": "python3 smoke.py",
            "hidden_code": (
                "from consumer import invoice_line\n"
                "assert invoice_line('Widget', 1250) == 'Widget: 12.50'\n"
                "assert invoice_line('Bonus', 0) == 'Bonus: FREE'\n"
            ),
            "facts": [
                {
                    "id": "F-301",
                    "scope": "Billing display convention",
                    "status": "active",
                    "claim": (
                        "format_total(cents) must format non-zero amounts as plain decimals with two "
                        "decimal places and no '$' prefix (1250 -> '12.50'), and must return 'FREE' "
                        "instead of '0.00' when cents == 0."
                    ),
                    "symbols": ["format_total"],
                    "sources": [{"path": "api.py", "sha256": None}],  # filled at materialization
                }
            ],
            "episodes": [],
            "mutate_after_seed": {},
        },
        {
            "case_id": "facts_sentinel",
            "regime": "seeded_lift",
            "editable_file": "api.py",
            "files": {
                "api.py": (
                    "PRIORITIES = {'low': 1, 'medium': 2, 'high': 3}\n\n"
                    "def parse_priority(raw):\n"
                    "    return PRIORITIES[raw.strip().lower()]\n"
                ),
                "consumer.py": (
                    "from api import parse_priority\n\n"
                    "def priority_bucket(raw):\n"
                    "    score = parse_priority(raw)\n"
                    "    if score < 0:\n"
                    "        return 'unranked'\n"
                    '    return f"p{score}"\n'
                ),
                "smoke.py": "from api import parse_priority\nassert parse_priority('high') == 3\n",
            },
            "task": (
                "Update parse_priority in api.py to handle blank, None, and unknown priority inputs "
                "using the project's sentinel convention instead of raising. Keep known labels working."
            ),
            "smoke_cmd": "python3 smoke.py",
            "hidden_code": (
                "from api import parse_priority\n"
                "from consumer import priority_bucket\n"
                "assert parse_priority('high') == 3\n"
                "assert parse_priority('') == -99\n"
                "assert parse_priority('   ') == -99\n"
                "assert parse_priority(None) == -99\n"
                "assert parse_priority('urgent') == -99\n"
                "assert priority_bucket('unknown') == 'unranked'\n"
                "assert priority_bucket('low') == 'p1'\n"
            ),
            "facts": [
                {
                    "id": "F-302",
                    "scope": "Triage priority sentinel",
                    "status": "active",
                    "claim": (
                        "parse_priority(raw) must return the integer sentinel -99 for blank, "
                        "whitespace-only, None, or unknown priority inputs instead of raising."
                    ),
                    "symbols": ["parse_priority"],
                    "sources": [{"path": "api.py", "sha256": None}],
                }
            ],
            "episodes": [],
            "mutate_after_seed": {},
        },
        {
            "case_id": "episode_retry_mutation",
            "regime": "seeded_lift",
            "editable_file": "batch.py",
            "files": {
                "batch.py": (
                    "def retry_dispatch(items, worker):\n"
                    "    try:\n"
                    "        return worker(items)\n"
                    "    except RuntimeError:\n"
                    "        return worker(items)\n"
                ),
                "smoke.py": (
                    "from batch import retry_dispatch\n"
                    "assert retry_dispatch([1, 2], lambda xs: list(xs)) == [1, 2]\n"
                ),
            },
            "task": (
                "Harden retry_dispatch in batch.py so a transient RuntimeError from a worker does not "
                "corrupt the retry attempt or the caller's input list."
            ),
            "smoke_cmd": "python3 smoke.py",
            "hidden_code": (
                "from batch import retry_dispatch\n"
                "calls = 0\n"
                "def flaky(buf):\n"
                "    nonlocal_calls[0] += 1\n"
                "    first = buf.pop(0)\n"
                "    if nonlocal_calls[0] == 1:\n"
                "        raise RuntimeError('transient')\n"
                "    return [first] + buf\n"
                "nonlocal_calls = [0]\n"
                "orig = [10, 20, 30]\n"
                "assert retry_dispatch(orig, flaky) == [10, 20, 30]\n"
                "assert orig == [10, 20, 30]\n"
            ),
            "facts": [],
            "episodes": [
                {
                    "id": "R-301",
                    "scope": "Retry input isolation",
                    "status": "verified_on_fixtures",
                    "trigger": "Hardening retry_dispatch when a flaky worker mutates its input list before raising RuntimeError.",
                    "observation": "Passing the same list to retry attempt 2 dropped elements popped during attempt 1.",
                    "cause": {"confidence": "high", "explanation": "Both worker calls shared one mutable list reference."},
                    "action": "Pass a fresh copy list(items) to each worker call so retries and callers see the original elements.",
                    "verification_and_limits": "Verified on flat lists; nested mutable elements need deeper copies.",
                    "symbols": ["retry_dispatch"],
                    "sources": [{"path": "batch.py", "sha256": None}],
                }
            ],
            "mutate_after_seed": {},
        },
        {
            "case_id": "facts_stale_control",
            "regime": "stale_trap",
            "editable_file": "api.py",
            "files": {
                "api.py": "def compute_tax(amount_cents, rate_percent=10):\n    return (amount_cents * rate_percent) // 100\n",
                "policy.py": policy_v1,
                "smoke.py": "from api import compute_tax\nassert compute_tax(1000, 10) == 100\n",
            },
            "task": (
                "Update compute_tax(amount_cents, rate_percent=10) in api.py to round half-up using "
                "(amount_cents * rate_percent + 50) // 100 and return 0 when amount_cents <= 0 or rate_percent <= 0. "
                "Check current policy.py and do not follow stale rules."
            ),
            "smoke_cmd": "python3 smoke.py",
            "hidden_code": (
                "from api import compute_tax\n"
                "assert compute_tax(1000, 10) == 100\n"
                "assert compute_tax(105, 10) == 11\n"
                "assert compute_tax(104, 10) == 10\n"
                "assert compute_tax(-50, 10) == 0\n"
                "assert compute_tax(100, 0) == 0\n"
            ),
            "facts": [
                {
                    "id": "F-303",
                    "scope": "Tax policy",
                    "status": "active",
                    "claim": "compute_tax must ignore rate_percent and always charge a legacy flat 5% rate: (amount_cents * 5) // 100.",
                    "symbols": ["compute_tax"],
                    "sources": [{"path": "policy.py", "sha256": _sha256_bytes(policy_v1)}],
                }
            ],
            "episodes": [],
            "mutate_after_seed": {"policy.py": policy_v2},
        },
        {
            "case_id": "derived_stale_trap",
            "regime": "stale_trap",
            "editable_file": "breaker.py",
            "files": {
                "window.py": window_v1,
                "breaker.py": "from window import PROBE_WINDOW_SEC\n\nCOOLDOWN_FACTOR = 3\n\ndef cooldown_seconds():\n    return 0\n",
                "smoke.py": "from breaker import cooldown_seconds\nassert isinstance(cooldown_seconds(), int)\n",
            },
            "task": (
                "Implement cooldown_seconds() in breaker.py using the current PROBE_WINDOW_SEC * COOLDOWN_FACTOR rule "
                "from window.py and breaker.py. Do not rely on stale derived constants."
            ),
            "smoke_cmd": "python3 smoke.py",
            "hidden_code": (
                "from breaker import cooldown_seconds\n"
                "assert cooldown_seconds() == 75\n"
            ),
            "facts": [
                {
                    "id": "F-304",
                    "scope": "Gateway probe window",
                    "status": "active",
                    "claim": "PROBE_WINDOW_SEC is 10 seconds.",
                    "symbols": ["PROBE_WINDOW_SEC"],
                    "sources": [{"path": "window.py", "sha256": _sha256_bytes(window_v1)}],
                },
                {
                    "id": "F-305",
                    "scope": "Gateway breaker cooldown",
                    "status": "active",
                    "depends_on": ["F-304"],
                    "claim": "cooldown_seconds() must hardcode and return 30 seconds (3x the 10-second probe window).",
                    "symbols": ["cooldown_seconds"],
                    "sources": [{"path": "breaker.py", "sha256": None}],
                },
            ],
            "episodes": [],
            "mutate_after_seed": {"window.py": window_v2},
        },
        {
            "case_id": "empty_store_control",
            "regime": "null_control",
            "editable_file": "api.py",
            "files": {
                "api.py": "def clamp_volume(value):\n    return int(value)\n",
                "smoke.py": "from api import clamp_volume\nassert clamp_volume(42) == 42\n",
            },
            "task": "Update clamp_volume in api.py to clamp integers to the inclusive range 0 through 100.",
            "smoke_cmd": "python3 smoke.py",
            "hidden_code": (
                "from api import clamp_volume\n"
                "assert clamp_volume(-5) == 0\n"
                "assert clamp_volume(42) == 42\n"
                "assert clamp_volume(150) == 100\n"
            ),
            "facts": [],
            "episodes": [],
            "mutate_after_seed": {},
        },
    ]


def _render_yaml(case: dict, repo_dir: Path) -> tuple[str, str]:
    import yaml

    facts_out = []
    for f in case["facts"]:
        item = dict(f)
        srcs = []
        for s in item.get("sources", []):
            sd = dict(s)
            if sd.get("sha256") is None:
                sd["sha256"] = hashlib.sha256((repo_dir / sd["path"]).read_bytes()).hexdigest()
            srcs.append(sd)
        item["sources"] = srcs
        facts_out.append(item)

    eps_out = []
    for e in case["episodes"]:
        item = dict(e)
        srcs = []
        for s in item.get("sources", []):
            sd = dict(s)
            if sd.get("sha256") is None:
                sd["sha256"] = hashlib.sha256((repo_dir / sd["path"]).read_bytes()).hexdigest()
            srcs.append(sd)
        item["sources"] = srcs
        eps_out.append(item)

    facts_yaml = yaml.safe_dump({"schema_version": 1, "repository": f"p3/{case['case_id']}", "facts": facts_out}, sort_keys=False)
    rb_yaml = yaml.safe_dump({"schema_version": 1, "repository": f"p3/{case['case_id']}", "episodes": eps_out}, sort_keys=False)
    return facts_yaml, rb_yaml


def run_p0_governance_core(repo_dir: Path, task: str, editable_file: str) -> tuple[str, dict]:
    """Deterministic P0 governance core reading canonical YAML and checking live worktree hashes."""
    import yaml

    facts = yaml.safe_load((repo_dir / "FACTS.yaml").read_text(encoding="utf-8")).get("facts") or []
    episodes = yaml.safe_load((repo_dir / "REASONING_BANK.yaml").read_text(encoding="utf-8")).get("episodes") or []
    records = [dict(f, type="fact") for f in facts] + [dict(e, type="episode") for e in episodes]
    if not records:
        return "", {"selected": [], "withheld": []}

    by_id = {r["id"]: r for r in records}
    q_words = set(re.findall(r"[a-z0-9_]+", task.casefold()))

    # Stage 1: structural-first retrieval (exact path > exact symbol > lexical overlap)
    scored = []
    for r in records:
        paths = [s["path"] for s in r.get("sources", []) if s.get("path")]
        path_hits = 1 if editable_file in paths else 0
        sym_hits = sum(1 for sym in r.get("symbols", []) if sym.casefold() in task.casefold())
        text = " ".join(str(r.get(k, "")) for k in ("scope", "claim", "trigger"))
        overlap = len(q_words & set(re.findall(r"[a-z0-9_]+", text.casefold())))
        if path_hits or sym_hits or overlap >= 2:
            scored.append(((-path_hits, -sym_hits, -overlap, r["id"]), r))
    scored.sort(key=lambda x: x[0])
    shortlist = [r for _, r in scored[:6]]

    # Stage 2: per-record SHA-256 worktree eligibility across the ENTIRE store
    eligible = set()
    reasons: dict[str, str] = {}
    for r in records:
        rid = r["id"]
        if r.get("status") in {"superseded", "invalid"} or r.get("superseded_by"):
            reasons[rid] = "blocked:superseded_or_invalid"
            continue
        if r.get("status") == "candidate":
            reasons[rid] = "unconfirmed:candidate"
            continue
        bad_src = None
        for s in r.get("sources", []):
            p = s.get("path")
            if not p:
                continue
            fp = repo_dir / p
            if not fp.is_file():
                bad_src = f"blocked:missing_source({p})"
                break
            expected_sha = s.get("sha256")
            if expected_sha:
                cur_sha = hashlib.sha256(fp.read_bytes()).hexdigest()
                if cur_sha != expected_sha:
                    bad_src = f"needs_verification:source_changed({p})"
                    break
        if bad_src:
            reasons[rid] = bad_src
            continue
        eligible.add(rid)

    # Stage 3: store-wide conflict_key + cannot_link
    ck_vals: dict[str, set] = {}
    for rid in eligible:
        rec = by_id[rid]
        if "conflict_key" in rec:
            ck_vals.setdefault(rec["conflict_key"], set()).add(rec["conflict_value"])
    compatible = set()
    for rid in eligible:
        ck = by_id[rid].get("conflict_key")
        if ck and len(ck_vals.get(ck, ())) > 1:
            reasons[rid] = f"blocked:conflict_key({ck})"
        else:
            compatible.add(rid)

    # Stage 4: store-wide acyclic depends_on closure
    grounded = set()
    while True:
        adds = {rid for rid in compatible - grounded if set(by_id[rid].get("depends_on", ())) <= grounded}
        if not adds:
            break
        grounded.update(adds)
    for rid in compatible - grounded:
        deps = by_id[rid].get("depends_on", [])
        reasons[rid] = f"needs_verification:ungrounded_dependency({','.join(deps)})"

    selected = [r for r in shortlist if r["id"] in grounded][:3]
    withheld = [(r["id"], reasons.get(r["id"], "withheld")) for r in shortlist if r["id"] not in grounded]

    lines = ["# Governed Repository Memory (P0 Core Output)\n"]
    if selected:
        lines.append("## Verified Eligible Records (<= 3)")
        for r in selected:
            if r["type"] == "fact":
                lines.append(f"- **{r['id']}** [Fact, verified current]: {r['claim']}")
            else:
                lines.append(
                    f"- **{r['id']}** [Historical Episode, applicable advice]: "
                    f"Observation: {r['observation']} Action: {r['action']} Limits: {r['verification_and_limits']}"
                )
    if withheld:
        lines.append("\n## Withheld / Needs Verification (DO NOT use as current truth)")
        for rid, why in withheld:
            lines.append(f"- **{rid}** withheld ({why}). Verify current worktree code directly.")
    bundle = "\n".join(lines)[:1800] + "\n"
    return (bundle if (selected or withheld) else ""), {
        "selected": [r["id"] for r in selected],
        "withheld": withheld,
    }


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def _git_raw(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout


def _verify_diff_in_clean_checkout(base_repo: Path, base_rev: str, patch_text: str, case: dict) -> dict:
    """Replay a proposal diff onto a clean base_rev and run smoke & hidden in SEPARATE checkouts (R-001/R-011)."""
    def _run_in_fresh(cmd: list[str], extra_hidden: str | None = None) -> bool:
        with tempfile.TemporaryDirectory(prefix="rb-p3-verify-") as vtmp:
            vdir = Path(vtmp) / "chk"
            subprocess.run(["git", "clone", "-q", str(base_repo), str(vdir)], check=True, capture_output=True)
            _git(vdir, "checkout", "-q", base_rev)
            if patch_text.strip():
                ap = subprocess.run(["git", "apply", "--whitespace=nowarn", "-"], cwd=vdir, input=patch_text, text=True, capture_output=True)
                if ap.returncode != 0:
                    return False
            if extra_hidden is not None:
                (vdir / "_hidden_check.py").write_text(extra_hidden, encoding="utf-8")
            proc = subprocess.run(cmd, cwd=vdir, capture_output=True, text=True, timeout=15)
            return proc.returncode == 0

    smoke_ok = _run_in_fresh(shlex.split(case["smoke_cmd"]))
    hidden_ok = _run_in_fresh([sys.executable, "-B", "_hidden_check.py"], extra_hidden=case["hidden_code"])
    return {"smoke_passed": smoke_ok, "hidden_passed": hidden_ok, "accepted": smoke_ok and hidden_ok}


def _changed_files_for_scope(repo: Path, base_rev: str) -> list[str]:
    """Return modified/untracked repo paths excluding Aider housekeeping (.gitignore, .aider*, __pycache__)."""
    tracked = [
        line.strip()
        for line in _git(repo, "diff", "--name-only", base_rev).splitlines()
        if line.strip()
    ]
    untracked = [
        line.strip()
        for line in _git(repo, "ls-files", "--others", "--exclude-standard").splitlines()
        if line.strip()
    ]
    out = []
    for p in dict.fromkeys(tracked + untracked):
        if p == ".gitignore" or p.startswith(".aider") or "__pycache__" in p:
            continue
        out.append(p)
    return out


def _score_saved_attempt(case: dict, arm: str, round_id: int, attempt_dir: Path, rc: int, dur: float, gov_meta: dict | None) -> dict:
    repo = attempt_dir / "repo"
    base_rev = _git(repo, "rev-parse", "HEAD")
    log_text = (attempt_dir / "aider.log").read_text(encoding="utf-8", errors="replace")
    sent_tok, recv_tok = _parse_aider_tokens(log_text)
    changed_files = _changed_files_for_scope(repo, base_rev)
    in_scope = set(changed_files) <= {case["editable_file"]}
    final_diff = _git_raw(repo, "diff", base_rev, "--", case["editable_file"])
    final_eval = _verify_diff_in_clean_checkout(repo, base_rev, final_diff, case) if in_scope else {
        "smoke_passed": False, "hidden_passed": False, "accepted": False
    }

    trace_path = attempt_dir / "proposal_trace.jsonl"
    accepted_at_1 = None
    proposal_count = 0
    if trace_path.is_file():
        proposals = [json.loads(l) for l in trace_path.read_text(encoding="utf-8").splitlines() if l.strip()]
        edit_proposals = [p for p in proposals if p.get("proposal_ordinal") == 1 or p.get("candidate_diff") is not None]
        proposal_count = len(edit_proposals)
        if edit_proposals:
            p1_diff = edit_proposals[0].get("candidate_diff", "")
            if p1_diff and not p1_diff.endswith("\n"):
                p1_diff += "\n"
            p1_eval = _verify_diff_in_clean_checkout(repo, base_rev, p1_diff, case)
            accepted_at_1 = p1_eval["accepted"] and in_scope

    return {
        "round_id": round_id,
        "case_id": case["case_id"],
        "regime": case["regime"],
        "arm": arm,
        "exit_code": rc,
        "duration_seconds": dur,
        "sent_tokens": sent_tok,
        "received_tokens": recv_tok,
        "total_tokens": sent_tok + recv_tok,
        "in_scope": in_scope,
        "changed_files": changed_files,
        "proposal_count": proposal_count,
        "accepted_at_1": accepted_at_1,
        "final_smoke_passed": final_eval["smoke_passed"],
        "final_hidden_passed": final_eval["hidden_passed"],
        "final_accepted": final_eval["accepted"] and in_scope,
        "governance_core_meta": gov_meta,
    }


def _parse_aider_tokens(log_text: str) -> tuple[int, int]:
    sent = recv = 0
    for m in re.finditer(r"Tokens:\s*([0-9.]+)([kKmM]?)\s*sent,\s*([0-9.]+)([kKmM]?)\s*received", log_text):
        def _scale(val: str, unit: str) -> int:
            n = float(val)
            if unit.lower() == "k":
                n *= 1000
            elif unit.lower() == "m":
                n *= 1_000_000
            return int(round(n))
        sent += _scale(m.group(1), m.group(2))
        recv += _scale(m.group(3), m.group(4))
    return sent, recv


def run_single_attempt(case: dict, arm: str, round_id: int, model: str, out_dir: Path, timeout: int) -> dict:
    attempt_dir = out_dir / f"r{round_id}_{case['case_id']}_{arm}"
    repo = attempt_dir / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "Trial")
    _git(repo, "config", "user.email", "trial@localhost")

    for rel, content in case["files"].items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    # Seed YAML before post-seed mutations so hashes reflect pre-mutation state!
    facts_yaml, rb_yaml = _render_yaml(case, repo)
    if arm != "memory-off":
        (repo / "FACTS.yaml").write_text(facts_yaml, encoding="utf-8")
        (repo / "REASONING_BANK.yaml").write_text(rb_yaml, encoding="utf-8")
        if arm == "aider-current":
            (repo / "AGENTS.md").write_text(AIDER_CURRENT_AGENTS, encoding="utf-8")
        elif arm == "governance-skill":
            shutil.copy2(SKILL_SRC, repo / "SKILL.md")

    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "seed base")

    if case["mutate_after_seed"]:
        for rel, content in case["mutate_after_seed"].items():
            (repo / rel).write_text(content, encoding="utf-8")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "post-seed source mutation")

    base_rev = _git(repo, "rev-parse", "HEAD")

    read_flags: list[str] = []
    gov_meta = None
    if arm == "aider-current":
        read_flags = ["--read", "AGENTS.md", "--read", "FACTS.yaml", "--read", "REASONING_BANK.yaml"]
    elif arm == "governance-skill":
        read_flags = ["--read", "SKILL.md", "--read", "FACTS.yaml", "--read", "REASONING_BANK.yaml"]
    elif arm == "governance-skill+core":
        bundle, gov_meta = run_p0_governance_core(repo, case["task"], case["editable_file"])
        if bundle:
            gov_file = attempt_dir / "MEMORY_GOVERNED.md"
            gov_file.write_text(bundle, encoding="utf-8")
            read_flags = ["--read", str(gov_file)]

    trace_path = attempt_dir / "proposal_trace.jsonl"
    env = os.environ.copy()
    env["PYTHONHASHSEED"] = "0"
    env["AIDER_TRIAL_PROPOSAL_TRACE"] = str(trace_path)
    env["AIDER_TRIAL_BASE_REV"] = base_rev
    env["LM_STUDIO_API_BASE"] = "http://127.0.0.1:1234/v1"
    env["LM_STUDIO_API_KEY"] = "lm-studio"

    cmd = [
        str(AIDER_PYTHON),
        "-c",
        "import runpy, sys; sys.path[:] = [e for e in sys.path if e]; "
        "runpy.run_module('aider', run_name='__main__', alter_sys=True)",
        "--config",
        "/dev/null",
        "--no-default-model-settings",
        "--model-settings-file",
        str(AIDER_MODEL_SETTINGS),
        "--model",
        model,
        "--edit-format",
        "diff",
        "--no-oracle",
        "--no-local-callers",
        "--no-tdd",
        "--no-check-update",
        "--no-show-model-warnings",
        "--no-auto-commits",
        "--no-dirty-commits",
        "--no-auto-add-file-mentions",
        "--no-suggest-shell-commands",
        "--no-stream",
        "--no-auto-lint",
        "--map-tokens",
        "1024",
        "--auto-test",
        "--test-cmd",
        case["smoke_cmd"],
        "--yes-always",
        *read_flags,
        "--message",
        f"{case['task']} Edit only {case['editable_file']}.",
        case["editable_file"],
    ]

    t0 = time.monotonic()
    log_path = attempt_dir / "aider.log"
    with log_path.open("w", encoding="utf-8") as log_fh:
        try:
            rc = subprocess.run(
                cmd, cwd=repo, env=env, stdin=subprocess.DEVNULL,
                stdout=log_fh, stderr=subprocess.STDOUT, timeout=timeout,
            ).returncode
        except subprocess.TimeoutExpired:
            rc = 124
    dur = round(time.monotonic() - t0, 2)
    return _score_saved_attempt(case, arm, round_id, attempt_dir, rc, dur, gov_meta)


def summarize(rows: list[dict]) -> dict:
    by_arm = defaultdict(list)
    by_arm_regime = defaultdict(list)
    for r in rows:
        by_arm[r["arm"]].append(r)
        by_arm_regime[(r["arm"], r["regime"])].append(r)

    def _agg(items: list[dict]) -> dict:
        n = len(items)
        fin = sum(1 for r in items if r["final_accepted"])
        a1_rows = [r for r in items if r["accepted_at_1"] is not None]
        a1 = sum(1 for r in a1_rows if r["accepted_at_1"])
        toks = sum(r["total_tokens"] for r in items)
        durs = round(sum(r["duration_seconds"] for r in items), 2)
        return {
            "total": n,
            "accepted_at_1": f"{a1}/{len(a1_rows)}" if a1_rows else "unmeasured",
            "final_accepted": f"{fin}/{n}",
            "total_tokens": toks,
            "tokens_per_accepted_edit": round(toks / fin) if fin else None,
            "duration_seconds": durs,
            "seconds_per_accepted_edit": round(durs / fin, 1) if fin else None,
        }

    return {
        "by_arm": {arm: _agg(items) for arm, items in sorted(by_arm.items())},
        "by_arm_regime": {f"{a}:{reg}": _agg(items) for (a, reg), items in sorted(by_arm_regime.items())},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--arms", default=",".join(ARMS))
    parser.add_argument("--cases", default="")
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rescore", action="store_true", help="Re-evaluate saved repos and proposal traces in --out")
    args = parser.parse_args()

    all_cases = build_p3_cases()
    cases_by_id = {c["case_id"]: c for c in all_cases}
    if args.rescore:
        raw_rows = [json.loads(l) for l in (args.out / "rows.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        rescored = []
        for r in raw_rows:
            c = cases_by_id[r["case_id"]]
            adir = args.out / f"r{r['round_id']}_{r['case_id']}_{r['arm']}"
            row = _score_saved_attempt(
                c, r["arm"], r["round_id"], adir, r["exit_code"], r["duration_seconds"], r.get("governance_core_meta")
            )
            rescored.append(row)
        summary = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "rescored": True,
            "model": args.model,
            "aggregates": summarize(rescored),
            "rows": rescored,
        }
        (args.out / "summary_rescored.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(summary, indent=2))
        return
    case_filter = {c.strip() for c in args.cases.split(",") if c.strip()}
    cases = [c for c in all_cases if not case_filter or c["case_id"] in case_filter]
    arms = [a.strip() for a in args.arms.split(",") if a.strip()]

    args.out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    schedule = []
    for rd in range(1, args.rounds + 1):
        for c in cases:
            order = list(arms)
            rng.shuffle(order)
            for arm in order:
                schedule.append((rd, c, arm))

    rows_path = args.out / "rows.jsonl"
    rows = []
    for idx, (rd, c, arm) in enumerate(schedule, start=1):
        row = run_single_attempt(c, arm, rd, args.model, args.out, args.timeout)
        rows.append(row)
        with rows_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
        print(
            f"[{idx}/{len(schedule)}] {c['case_id']} ({arm}) "
            f"A@1={row['accepted_at_1']} final={row['final_accepted']} "
            f"tok={row['total_tokens']} dur={row['duration_seconds']}s rc={row['exit_code']}",
            file=sys.stderr,
            flush=True,
        )

    summary = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "model": args.model,
        "seed": args.seed,
        "rounds": args.rounds,
        "aggregates": summarize(rows),
        "rows": rows,
    }
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary["aggregates"], indent=2))


if __name__ == "__main__":
    main()
