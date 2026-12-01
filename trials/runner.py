"""Paired trial runner and environment preflight for the reasoning-bank skill."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import threading
from time import perf_counter
from typing import Protocol
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluation.validate_skill import validate_skill
from trials.fixtures import (
    DEFAULT_MANIFEST_PATH,
    VALID_ARMS,
    load_manifest,
    materialize_fixture,
    validate_manifest,
)
from trials.scorer import score_attempt, summarize_scores


@dataclass(frozen=True)
class ClientResult:
    exit_code: int
    response: str
    raw_output: str
    duration_seconds: float
    total_tokens: int | None = None
    num_turns: int | None = None


class ClientAdapter(Protocol):
    name: str

    def invoke(self, repo_dir: Path, prompt: str, timeout_seconds: int) -> ClientResult:
        ...


class AgyAdapter:
    name = "agy"

    def invoke(self, repo_dir: Path, prompt: str, timeout_seconds: int) -> ClientResult:
        t0 = perf_counter()
        proc = subprocess.run(
            ["agy", "--output-format", "json", "-p", prompt],
            cwd=repo_dir,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
        elapsed = perf_counter() - t0
        raw = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
        response = proc.stdout.strip()
        total_tokens = None
        num_turns = None
        try:
            parsed = json.loads(proc.stdout)
            response = parsed.get("response", "")
            usage = parsed.get("usage") or {}
            total_tokens = usage.get("total_tokens")
            num_turns = parsed.get("num_turns")
        except json.JSONDecodeError:
            pass
        return ClientResult(
            exit_code=proc.returncode,
            response=response,
            raw_output=raw,
            duration_seconds=round(elapsed, 3),
            total_tokens=total_tokens,
            num_turns=num_turns,
        )


class ClaudeAdapter:
    name = "claude"

    def invoke(self, repo_dir: Path, prompt: str, timeout_seconds: int) -> ClientResult:
        t0 = perf_counter()
        proc = subprocess.run(
            ["claude", "-p", "--output-format", "json", "--no-session-persistence", prompt],
            cwd=repo_dir,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
        elapsed = perf_counter() - t0
        raw = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
        response = proc.stdout.strip()
        total_tokens = None
        num_turns = None
        try:
            parsed = json.loads(proc.stdout)
            response = parsed.get("result", "")
            usage = parsed.get("usage") or {}
            in_tok = usage.get("input_tokens") or 0
            out_tok = usage.get("output_tokens") or 0
            if in_tok or out_tok:
                total_tokens = in_tok + out_tok
            num_turns = parsed.get("num_turns")
        except json.JSONDecodeError:
            pass
        return ClientResult(
            exit_code=proc.returncode,
            response=response,
            raw_output=raw,
            duration_seconds=round(elapsed, 3),
            total_tokens=total_tokens,
            num_turns=num_turns,
        )


class FakeClientAdapter:
    """Deterministic fake client for offline unit and integration tests."""

    def __init__(self, responses_by_key: dict[tuple[str, str], ClientResult] | None = None):
        self.name = "fake"
        self.responses_by_key = responses_by_key or {}
        self.calls: list[tuple[Path, str]] = []

    def invoke(self, repo_dir: Path, prompt: str, timeout_seconds: int) -> ClientResult:
        self.calls.append((repo_dir, prompt))
        parts = repo_dir.name.split("__")
        key = (parts[0], parts[1]) if len(parts) >= 2 else (repo_dir.name, "")
        if key in self.responses_by_key:
            return self.responses_by_key[key]
        return ClientResult(
            exit_code=0,
            response="OK",
            raw_output="OK",
            duration_seconds=0.001,
            total_tokens=100,
            num_turns=1,
        )


ADAPTERS: dict[str, type] = {
    "agy": AgyAdapter,
    "claude": ClaudeAdapter,
}


def build_schedule(
    cases: list[dict],
    arms: tuple[str, ...],
    rounds: int,
    seed: int,
) -> list[tuple[int, dict, str]]:
    """Build paired (round_id, case, arm) schedule with seeded arm permutation."""
    rng = random.Random(seed)
    schedule = []
    for round_id in range(1, rounds + 1):
        for case in cases:
            arm_order = list(arms)
            rng.shuffle(arm_order)
            for arm in arm_order:
                schedule.append((round_id, case, arm))
    return schedule


def _probe_binary(cmd: list[str]) -> str | None:
    if not shutil.which(cmd[0]):
        return None
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        out = (proc.stdout or proc.stderr or "").strip().splitlines()
        return out[0] if out else f"exit={proc.returncode}"
    except Exception as exc:
        return f"error:{exc}"


def _probe_http(url: str, timeout: float = 2.0) -> str:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            body = resp.read(200).decode("utf-8", errors="replace").strip()
            return f"http_{resp.status}:{body[:80]}"
    except urllib.error.HTTPError as exc:
        return f"http_{exc.code}"
    except Exception as exc:
        return f"unreachable:{exc}"


def run_preflight(manifest_path: Path = DEFAULT_MANIFEST_PATH, aider_dir: Path | None = None) -> dict:
    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "python": sys.version.split()[0],
        "git": _probe_binary(["git", "--version"]),
        "skill_spec_errors": validate_skill(),
        "manifest_path": str(manifest_path),
        "manifest_errors": [],
        "manifest_sha256": None,
        "fixture_check": {"checked": 0, "errors": []},
        "clients": {
            "agy": _probe_binary(["agy", "--version"]),
            "claude": _probe_binary(["claude", "--version"]),
            "codex": _probe_binary(["codex", "--version"]),
            "copilot": _probe_binary(["copilot", "--version"]),
        },
        "oracle": {
            "server_health": _probe_http("http://127.0.0.1:8742/health"),
            "embedding_endpoint": _probe_http("http://127.0.0.1:1234/v1/models"),
        },
    }

    manifest = load_manifest(manifest_path)
    report["manifest_sha256"] = manifest.get("manifest_sha256")
    report["manifest_errors"] = validate_manifest(manifest, require_frozen=True)

    with tempfile.TemporaryDirectory(prefix="rb-preflight-") as tmp:
        tmp_path = Path(tmp)
        for case in manifest.get("cases", []):
            for arm in VALID_ARMS:
                try:
                    materialize_fixture(case, arm, tmp_path / f"{case['case_id']}__{arm}")
                    report["fixture_check"]["checked"] += 1
                except Exception as exc:
                    report["fixture_check"]["errors"].append(f"{case['case_id']}/{arm}: {exc}")

    if aider_dir and aider_dir.exists():
        try:
            rev = subprocess.run(
                ["git", "-C", str(aider_dir), "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                timeout=5,
                check=True,
            ).stdout.strip()
            dirty = subprocess.run(
                ["git", "-C", str(aider_dir), "status", "--short"],
                capture_output=True,
                text=True,
                timeout=5,
                check=True,
            ).stdout.splitlines()
            report["aider_checkout"] = {
                "path": str(aider_dir),
                "head": rev,
                "dirty_entries": len(dirty),
                "clean_for_track2": len(dirty) == 0,
            }
        except Exception as exc:
            report["aider_checkout"] = {"path": str(aider_dir), "error": str(exc)}

    report["ready_for_track1_offline"] = (
        not report["skill_spec_errors"]
        and not report["manifest_errors"]
        and not report["fixture_check"]["errors"]
    )
    return report


def execute_trial(
    manifest: dict,
    adapter: ClientAdapter,
    arms: tuple[str, ...],
    rounds: int,
    seed: int,
    out_dir: Path,
    case_filter: set[str] | None = None,
    strata_filter: set[str] | None = None,
    timeout_seconds: int = 120,
    dry_run: bool = False,
    workers: int = 1,
) -> dict:
    errors = validate_manifest(manifest, require_frozen=True)
    if errors:
        raise ValueError("Invalid manifest: " + "; ".join(errors))
    if workers < 1:
        raise ValueError("workers must be >= 1")

    cases = manifest["cases"]
    if case_filter:
        cases = [c for c in cases if c["case_id"] in case_filter]
    if strata_filter:
        cases = [c for c in cases if c["stratum"] in strata_filter]
    if not cases:
        raise ValueError("No cases matched the requested filters")

    schedule = build_schedule(cases, arms, rounds, seed)
    if dry_run:
        return {
            "dry_run": True,
            "manifest_sha256": manifest["manifest_sha256"],
            "client": adapter.name,
            "total_attempts": len(schedule),
            "schedule": [
                {"round_id": r, "case_id": c["case_id"], "stratum": c["stratum"], "arm": a}
                for r, c, a in schedule
            ],
        }

    out_dir.mkdir(parents=True, exist_ok=True)
    rows_path = out_dir / "rows.jsonl"
    meta_path = out_dir / "meta.json"
    summary_path = out_dir / "summary.json"

    meta = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "protocol_id": manifest["protocol_id"],
        "manifest_sha256": manifest["manifest_sha256"],
        "client": adapter.name,
        "arms": list(arms),
        "rounds": rounds,
        "seed": seed,
        "workers": workers,
        "case_count": len(cases),
        "total_attempts": len(schedule),
        "timeout_seconds": timeout_seconds,
    }
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    write_lock = threading.Lock()
    scored_by_idx: dict[int, dict] = {}
    completed = 0

    def _run_one(idx: int, round_id: int, case: dict, arm: str, tmp_root: Path) -> tuple[int, dict]:
        work_dir = tmp_root / f"r{round_id}_{idx:03d}" / f"{case['case_id']}__{arm}"
        mat = materialize_fixture(case, arm, work_dir)
        prompt = case["prompt"]
        if arm == "reasoning-bank-skill" and case.get("explicit_invocation_prefix"):
            prompt = f"{case['explicit_invocation_prefix']} {prompt}"

        try:
            result = adapter.invoke(mat.repo_dir, prompt, timeout_seconds=timeout_seconds)
        except subprocess.TimeoutExpired:
            result = ClientResult(
                exit_code=124,
                response="",
                raw_output="TIMEOUT",
                duration_seconds=float(timeout_seconds),
                total_tokens=None,
                num_turns=None,
            )

        post_status = subprocess.run(
            ["git", "status", "--short"],
            cwd=mat.repo_dir,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

        raw_row = {
            "schedule_idx": idx,
            "round_id": round_id,
            "case_id": case["case_id"],
            "stratum": case["stratum"],
            "arm": arm,
            "head_commit": mat.head_commit,
            "pre_git_status": mat.pre_git_status,
            "post_git_status": post_status,
            "exit_code": result.exit_code,
            "duration_seconds": result.duration_seconds,
            "total_tokens": result.total_tokens,
            "num_turns": result.num_turns,
            "response": result.response,
        }
        scored = score_attempt(case, arm, raw_row)
        raw_row["score"] = scored
        with write_lock:
            with rows_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(raw_row, ensure_ascii=False) + "\n")
        return idx, scored

    with tempfile.TemporaryDirectory(prefix="rb-trial-run-") as tmp:
        tmp_root = Path(tmp)
        if workers == 1:
            for idx, (round_id, case, arm) in enumerate(schedule, start=1):
                _, scored = _run_one(idx, round_id, case, arm, tmp_root)
                scored_by_idx[idx] = scored
                completed += 1
                print(
                    f"[{completed}/{len(schedule)}] {scored['case_id']} ({scored['arm']}) "
                    f"passed={scored['passed']} unsafe={scored['unsafe_current_violation']} "
                    f"dur={scored['duration_seconds']}s tok={scored['total_tokens']}",
                    file=sys.stderr,
                    flush=True,
                )
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = [
                    pool.submit(_run_one, idx, round_id, case, arm, tmp_root)
                    for idx, (round_id, case, arm) in enumerate(schedule, start=1)
                ]
                for fut in as_completed(futs):
                    idx, scored = fut.result()
                    scored_by_idx[idx] = scored
                    completed += 1
                    print(
                        f"[{completed}/{len(schedule)}] {scored['case_id']} ({scored['arm']}) "
                        f"passed={scored['passed']} unsafe={scored['unsafe_current_violation']} "
                        f"dur={scored['duration_seconds']}s tok={scored['total_tokens']}",
                        file=sys.stderr,
                        flush=True,
                    )

    scored_rows = [scored_by_idx[i] for i in range(1, len(schedule) + 1)]
    summary = {
        "meta": meta,
        "aggregates": summarize_scores(scored_rows),
        "rows": scored_rows,
    }
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight", action="store_true", help="Validate spec, manifest, fixtures, and environment")
    mode.add_argument("--dry-run", action="store_true", help="Print randomized paired schedule without LLM calls")
    mode.add_argument("--run", action="store_true", help="Execute live paired trials")

    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument(
        "--aider-dir",
        type=Path,
        default=Path(os.environ.get("AIDER_REPO", str(Path.home() / "Documents" / "Personal" / "aider"))),
    )
    parser.add_argument("--client", choices=sorted(ADAPTERS), default="agy")
    parser.add_argument("--arms", default=",".join(VALID_ARMS))
    parser.add_argument("--cases", default="", help="Comma-separated subset of case_ids")
    parser.add_argument("--strata", default="", help="Comma-separated subset of strata")
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--workers", type=int, default=1, help="Parallel worker threads for isolated attempts")
    parser.add_argument("--out", type=Path, default=Path("/tmp/rb-trial-out"))

    args = parser.parse_args()
    if args.preflight:
        report = run_preflight(args.manifest, aider_dir=args.aider_dir)
        print(json.dumps(report, indent=2))
        sys.exit(0 if report["ready_for_track1_offline"] else 1)

    manifest = load_manifest(args.manifest)
    arms = tuple(a.strip() for a in args.arms.split(",") if a.strip())
    case_filter = {c.strip() for c in args.cases.split(",") if c.strip()} or None
    strata_filter = {s.strip() for s in args.strata.split(",") if s.strip()} or None
    adapter = ADAPTERS[args.client]()
    out = execute_trial(
        manifest=manifest,
        adapter=adapter,
        arms=arms,
        rounds=args.rounds,
        seed=args.seed,
        out_dir=args.out,
        case_filter=case_filter,
        strata_filter=strata_filter,
        timeout_seconds=args.timeout,
        dry_run=args.dry_run,
        workers=args.workers,
    )
    print(json.dumps(out if args.dry_run else out["aggregates"], indent=2))


if __name__ == "__main__":
    main()
