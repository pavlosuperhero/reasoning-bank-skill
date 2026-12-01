"""Frozen 4-mode x 5-repeat causal ablation for episode_retry_mutation on local Qwen 3.6 35B.

Distinguishes three candidate mechanisms for the partial-patch bug (copying only in `except`
while leaving attempt 1 mutating `items`):
  1. aider-current          : control (minimal AGENTS.md + REASONING_BANK.yaml with R-301)
  2. only-episode           : tests Negative Transfer (ONLY R-301, no AGENTS.md / SKILL.md)
  3. governance-no-episode  : tests Attention Interference (SKILL.md + empty REASONING_BANK.yaml)
  4. core-plus-episode      : tests P0 pre-filtered compact MEMORY_GOVERNED.md containing R-301

Zero mid-run edits; records script SHA-256, model provenance, per-run diffs, exact failure
classification (both_copied vs retry_only_copied vs other), Accepted@1, and tokens.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trials.aider_p3_qwen_trial import (
    AIDER_CURRENT_AGENTS,
    AIDER_MODEL_SETTINGS,
    AIDER_PYTHON,
    DEFAULT_MODEL,
    SKILL_SRC,
    _git,
    _render_yaml,
    _score_saved_attempt,
    build_p3_cases,
    run_p0_governance_core,
)

ABLATION_MODES = (
    "aider-current",
    "only-episode",
    "governance-no-episode",
    "core-plus-episode",
)


def classify_patch(batch_py: str, accepted: bool) -> str:
    if accepted:
        return "both_copied_pass"
    lines = [l.strip() for l in batch_py.splitlines()]
    in_try = in_except = False
    try_copies = except_copies = False
    for ln in lines:
        if ln.startswith("try:"):
            in_try, in_except = True, False
        elif ln.startswith("except"):
            in_try, in_except = False, True
        elif "worker(" in ln:
            copies = any(tok in ln for tok in ("list(", ".copy()", "[:]", "deepcopy("))
            if in_try:
                try_copies = copies
            elif in_except:
                except_copies = copies
    if not try_copies and except_copies:
        return "retry_only_copied_bug"
    if try_copies and not except_copies:
        return "try_only_copied_bug"
    return "other_failure"


def run_ablation_attempt(
    case: dict, mode: str, repeat_id: int, model: str, out_dir: Path, timeout: int
) -> dict:
    attempt_dir = out_dir / f"rep{repeat_id}_{mode}"
    repo = attempt_dir / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "Ablation")
    _git(repo, "config", "user.email", "ablation@localhost")

    for rel, content in case["files"].items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    facts_yaml, rb_yaml = _render_yaml(case, repo)
    empty_rb = "schema_version: 1\nrepository: p3/episode_retry_mutation\nepisodes: []\n"

    (repo / "FACTS.yaml").write_text(facts_yaml, encoding="utf-8")
    if mode == "governance-no-episode":
        (repo / "REASONING_BANK.yaml").write_text(empty_rb, encoding="utf-8")
        shutil.copy2(SKILL_SRC, repo / "SKILL.md")
    elif mode == "aider-current":
        (repo / "REASONING_BANK.yaml").write_text(rb_yaml, encoding="utf-8")
        (repo / "AGENTS.md").write_text(AIDER_CURRENT_AGENTS, encoding="utf-8")
    elif mode == "only-episode":
        (repo / "REASONING_BANK.yaml").write_text(rb_yaml, encoding="utf-8")
    elif mode == "core-plus-episode":
        (repo / "REASONING_BANK.yaml").write_text(rb_yaml, encoding="utf-8")

    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", f"seed ablation {mode} rep {repeat_id}")
    base_rev = _git(repo, "rev-parse", "HEAD")

    read_flags: list[str] = []
    gov_meta = None
    if mode == "aider-current":
        read_flags = ["--read", "AGENTS.md", "--read", "FACTS.yaml", "--read", "REASONING_BANK.yaml"]
    elif mode == "only-episode":
        read_flags = ["--read", "REASONING_BANK.yaml"]
    elif mode == "governance-no-episode":
        read_flags = ["--read", "SKILL.md", "--read", "FACTS.yaml", "--read", "REASONING_BANK.yaml"]
    elif mode == "core-plus-episode":
        bundle, gov_meta = run_p0_governance_core(repo, case["task"], case["editable_file"])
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
    scored = _score_saved_attempt(case, mode, repeat_id, attempt_dir, rc, dur, gov_meta)
    batch_code = (repo / "batch.py").read_text(encoding="utf-8")
    scored["patch_class"] = classify_patch(batch_code, scored["final_accepted"])
    scored["batch_py"] = batch_code
    return scored


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--seed", type=int, default=20261202)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    case = [c for c in build_p3_cases() if c["case_id"] == "episode_retry_mutation"][0]
    args.out.mkdir(parents=True, exist_ok=True)

    # Record immutable provenance before running
    model_info = {}
    try:
        with urllib.request.urlopen("http://127.0.0.1:1234/api/v0/models", timeout=3) as resp:
            models = json.loads(resp.read().decode("utf-8")).get("data", [])
            bare = args.model.removeprefix("lm_studio/")
            model_info = next((m for m in models if m.get("id") == bare), {})
    except Exception:
        pass

    meta = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "ablation_target": "episode_retry_mutation",
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "skill_sha256": hashlib.sha256(SKILL_SRC.read_bytes()).hexdigest(),
        "model": args.model,
        "provider_model_info": model_info,
        "modes": list(ABLATION_MODES),
        "repeats": args.repeats,
        "seed": args.seed,
    }
    (args.out / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    rng = random.Random(args.seed)
    schedule = []
    for rep in range(1, args.repeats + 1):
        order = list(ABLATION_MODES)
        rng.shuffle(order)
        for m in order:
            schedule.append((rep, m))

    rows_path = args.out / "rows.jsonl"
    rows = []
    for idx, (rep, mode) in enumerate(schedule, start=1):
        row = run_ablation_attempt(case, mode, rep, args.model, args.out, args.timeout)
        rows.append(row)
        with rows_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
        print(
            f"[{idx}/{len(schedule)}] rep={rep} {mode:22s} "
            f"A@1={row['accepted_at_1']} final={row['final_accepted']} "
            f"class={row['patch_class']} tok={row['total_tokens']} dur={row['duration_seconds']}s",
            file=sys.stderr,
            flush=True,
        )

    by_mode = defaultdict(list)
    for r in rows:
        by_mode[r["arm"]].append(r)
    agg = {}
    for mode, items in sorted(by_mode.items()):
        a1_rows = [r for r in items if r["accepted_at_1"] is not None]
        agg[mode] = {
            "total": len(items),
            "accepted_at_1": f"{sum(1 for r in a1_rows if r['accepted_at_1'])}/{len(a1_rows)}",
            "final_accepted": f"{sum(1 for r in items if r['final_accepted'])}/{len(items)}",
            "patch_classes": dict(Counter(r["patch_class"] for r in items)),
            "total_tokens": sum(r["total_tokens"] for r in items),
            "mean_tokens": round(sum(r["total_tokens"] for r in items) / len(items)),
            "mean_seconds": round(sum(r["duration_seconds"] for r in items) / len(items), 1),
        }

    summary = {"meta": meta, "aggregates": agg, "rows": rows}
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(agg, indent=2))


if __name__ == "__main__":
    main()
