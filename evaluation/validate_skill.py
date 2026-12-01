"""Validate reasoning-bank/SKILL.md against the Agent Skills spec and check fixtures."""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = ROOT / "reasoning-bank"
SKILL_MD = SKILL_DIR / "SKILL.md"
ALLOWED_FRONTMATTER_KEYS = {
    "name",
    "description",
    "license",
    "compatibility",
    "metadata",
    "allowed-tools",
}
PORTABLE_REQUIRED_KEYS = {"name", "description"}
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def parse_frontmatter(text: str):
    lines = text.splitlines()
    if len(lines) < 3 or lines[0].strip() != "---":
        raise ValueError("SKILL.md must start with YAML frontmatter delimiter '---'")
    end = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end = idx
            break
    if end is None:
        raise ValueError("SKILL.md frontmatter is missing closing '---'")
    fields = {}
    for raw in lines[1:end]:
        if not raw.strip():
            continue
        if ":" not in raw:
            raise ValueError(f"Unsupported frontmatter line: {raw!r}")
        key, value = raw.split(":", 1)
        fields[key.strip()] = value.strip()
    body = "\n".join(lines[end + 1 :]).strip()
    return fields, body


def validate_skill():
    errors = []
    if not SKILL_MD.is_file():
        return [f"Missing {SKILL_MD}"]
    text = SKILL_MD.read_text(encoding="utf-8")
    try:
        fm, body = parse_frontmatter(text)
    except ValueError as exc:
        return [str(exc)]

    missing = PORTABLE_REQUIRED_KEYS - set(fm)
    if missing:
        errors.append(f"Missing required frontmatter keys: {sorted(missing)}")
    unknown = set(fm) - ALLOWED_FRONTMATTER_KEYS
    if unknown:
        errors.append(f"Non-spec frontmatter keys: {sorted(unknown)}")
    client_specific = set(fm) - PORTABLE_REQUIRED_KEYS
    if client_specific:
        errors.append(f"Optional/non-minimal frontmatter keys present: {sorted(client_specific)}")

    name = fm.get("name", "")
    if not (1 <= len(name) <= 64):
        errors.append(f"name length out of range (1..64): {len(name)}")
    if not NAME_RE.match(name):
        errors.append(f"name violates lowercase alphanumeric/single-hyphen rule: {name!r}")
    if name != SKILL_DIR.name:
        errors.append(f"name {name!r} does not match parent directory {SKILL_DIR.name!r}")

    desc = fm.get("description", "")
    if not desc:
        errors.append("description must be non-empty")
    elif len(desc) > 1024:
        errors.append(f"description exceeds 1024 characters: {len(desc)}")

    if not body:
        errors.append("SKILL.md body must be non-empty")
    return errors


def validate_examples():
    errors = []
    ex_dir = ROOT / "examples"
    for fname in ("FACTS.yaml", "REASONING_BANK.yaml"):
        path = ex_dir / fname
        if not path.is_file():
            errors.append(f"Missing example file: {path}")
            continue
        content = path.read_text(encoding="utf-8")
        if "schema_version: 1" not in content:
            errors.append(f"{fname} missing schema_version: 1")
        for match in re.finditer(r"^\s+path:\s*(.+)$", content, re.M):
            rel = match.group(1).strip().strip("'\"")
            if not (ex_dir / rel).is_file():
                errors.append(f"{fname} cites missing example path: {rel}")
    return errors


def validate_eval_fixtures():
    errors = []
    eval_dir = ROOT / "evaluation"
    records = [json.loads(line) for line in (eval_dir / "records.jsonl").read_text().splitlines() if line.strip()]
    cases = [json.loads(line) for line in (eval_dir / "cases.jsonl").read_text().splitlines() if line.strip()]
    baseline = [json.loads(line) for line in (eval_dir / "baseline.jsonl").read_text().splitlines() if line.strip()]

    ids = [r["id"] for r in records]
    if len(ids) != len(set(ids)):
        errors.append("Duplicate record IDs in evaluation/records.jsonl")
    id_set = set(ids)
    for r in records:
        if "superseded_by" in r and r["superseded_by"] not in id_set:
            errors.append(f"{r['id']} has unknown superseded_by target {r['superseded_by']}")
        for dep in r.get("depends_on", ()):
            if dep not in id_set:
                errors.append(f"{r['id']} has unknown depends_on target {dep}")

    case_names = [c["name"] for c in cases]
    base_names = [b["name"] for b in baseline]
    if case_names != base_names:
        errors.append("cases.jsonl and baseline.jsonl case names differ")
    for c in cases:
        for key in ("relevant", "expected", "changed", "unavailable", "version_mismatch", "trigger_absent"):
            for rid in c.get(key, ()):
                if rid not in id_set:
                    errors.append(f"case {c['name']} references unknown record {rid} in {key}")
    for b in baseline:
        for key in ("rank", "final"):
            for rid in b.get(key, ()):
                if rid not in id_set:
                    errors.append(f"baseline {b['name']} references unknown record {rid} in {key}")
    return errors


def main():
    all_errors = []
    all_errors.extend(validate_skill())
    all_errors.extend(validate_examples())
    all_errors.extend(validate_eval_fixtures())
    if all_errors:
        for err in all_errors:
            print(f"FAIL: {err}", file=sys.stderr)
        sys.exit(1)
    fm, body = parse_frontmatter(SKILL_MD.read_text(encoding="utf-8"))
    print(
        f"OK: Agent Skills spec valid (name={fm['name']}, "
        f"description_chars={len(fm['description'])}, body_lines={len(body.splitlines())}); "
        f"examples and evaluation fixtures verified."
    )


if __name__ == "__main__":
    main()
