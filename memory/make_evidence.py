"""Rebuild memory/evidence/*.txt from git. Each snapshot is a verbatim excerpt plus a header naming its commit,
path and the SHA-256 of the full file at that commit, so it can be re-derived and checked: `python3 memory/make_evidence.py --check`."""
import hashlib, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "memory" / "evidence"
# name -> (commit, path, selector). selector: ("lines", a, b) | ("all",) | ("grep", needle, before, after)
SNAPSHOTS = {
    "R-001-lexical-negatives-round5": ("8b93024", "trials/audit/review_negatives_a1_round5.jsonl", ("all",)),
    "R-001-adapter-known-gaps": ("8b93024", "memory_core/test_confirmation_known_gaps.py", ("all",)),
    "R-001-adapter-docstring": ("26b52ab", "memory_core/confirmation.py", ("lines", 1, 24)),
    "R-001-v2-status": ("6054800", "memory_core/CONTRACT_v2_applies_when.md", ("lines", 1, 8)),
    "R-002-metric-definitions": ("11170ac", "trials/PREREGISTRATION.md", ("grep", "Metric definitions", 0, 3)),
    "R-002-ablation-summary": ("2d8ef8b", "trials/audit/candidate_ablation_a1_results.json", ("grep", '"C0_baseline"', 0, 14)),
    "R-003-role-resolution": ("0d46b81", "memory_core/cli.py", ("grep", "TRUSTED_ROLE_ENV", 0, 14)),
    "R-003-confirmation-boundary": ("51d98d1", "memory_core/CONTRACT_v2_applies_when.md", ("grep", "2.4.1 Trust boundary", 0, 16)),
    "R-004-review-round1": ("37795f3", "evaluation/fixtures/applies_when/review_round1.json", ("lines", 1, 24)),
    "R-004-readjudication": ("6054800", "evaluation/fixtures/applies_when/adjudication_g2_g4.json", ("lines", 1, 14)),
}


class SourceUnavailable(RuntimeError):
    """The commit is not in this clone (for example an unmerged branch that was not fetched)."""


def git_show(commit: str, path: str) -> bytes:
    res = subprocess.run(["git", "show", f"{commit}:{path}"], cwd=ROOT, capture_output=True)
    if res.returncode != 0:
        raise SourceUnavailable(f"{commit}:{path}: {res.stderr.decode(errors='replace').strip()}")
    return res.stdout


def excerpt(raw: bytes, selector: tuple) -> str:
    lines = raw.decode("utf-8").splitlines()
    if selector[0] == "all":
        return "\n".join(lines)
    if selector[0] == "lines":
        return "\n".join(lines[selector[1] - 1:selector[2]])
    if selector[0] == "grep":
        i = next(n for n, l in enumerate(lines) if selector[1] in l)
        return "\n".join(lines[max(0, i - selector[2]):i + selector[3] + 1])
    raise ValueError(selector)


def render(name: str) -> str:
    commit, path, selector = SNAPSHOTS[name]
    raw = git_show(commit, path)
    head = (f"# evidence snapshot: {name}\n# source_commit: {commit}\n# source_path: {path}\n"
            f"# source_file_sha256: {hashlib.sha256(raw).hexdigest()}\n# selector: {selector}\n"
            "# Verbatim excerpt of the file at that commit. Not live code: it records what the evidence said.\n---\n")
    return head + excerpt(raw, selector) + "\n"


def main(argv: list[str]) -> int:
    """Exit 0: all snapshots match. 1: a snapshot differs from git. 3: some source commits are not in this clone, so
    that part could NOT be checked (this is not a pass)."""
    OUT.mkdir(parents=True, exist_ok=True)
    bad = unavailable = 0
    for name in SNAPSHOTS:
        try:
            text = render(name)
        except SourceUnavailable as exc:
            unavailable += 1
            print("UNAVAILABLE", name, "-", str(exc).splitlines()[0][:100])
            continue
        target = OUT / f"{name}.txt"
        if "--check" in argv:
            if not target.exists() or target.read_text(encoding="utf-8") != text:
                print("MISMATCH", name); bad += 1
        else:
            target.write_text(text, encoding="utf-8")
    if bad:
        print(f"{bad} mismatches")
        return 1
    if unavailable:
        print(f"NOT VERIFIED: {unavailable} of {len(SNAPSHOTS)} snapshots have no source commit in this clone")
        return 3
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
