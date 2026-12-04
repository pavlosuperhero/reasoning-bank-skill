"""Bounded, non-authoritative projection of withheld schema 2 candidates."""
import json
from pathlib import PurePosixPath, PureWindowsPath
from urllib.parse import urlsplit

from memory_core.engine import GovernanceResult, MemoryIndex

MAX_RECORDS = 2
MAX_BYTES = 1024
MAX_LOCATOR_BYTES = 256
NEXT_STEP = {"trigger_not_confirmed": "inspect_trigger", "no_witness": "inspect_rule"}
DRIFT_REASONS = ("digest_mismatch:", "source_changed:", "provenance_digest_drifted:")


def _compact(value) -> str:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    # Escape lone surrogate code points from stored JSON before writing UTF-8.
    return text.encode("utf-8", errors="backslashreplace").decode("utf-8")


def _bounded(value, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return value if len(value) <= limit else value[:limit - 1] + "…"


def _locator(source: dict) -> dict:
    path = source.get("path")
    if (
        isinstance(path, str) and path and PurePosixPath(path).parts
        and not PurePosixPath(path).is_absolute() and ".." not in PurePosixPath(path).parts
        and not PureWindowsPath(path).drive and "\\" not in path
        and not any(ord(char) < 32 or ord(char) == 127 for char in path)
    ):
        locator = {"path": path}
        line = source.get("line")
        if type(line) is int and line > 0:
            if line >= 10 ** MAX_LOCATOR_BYTES:
                return {}
            locator["line"] = line
        return locator

    url = source.get("url")
    if isinstance(url, str) and not any(char.isspace() or ord(char) < 32 for char in url):
        try:
            parts = urlsplit(url)
            if parts.scheme == "https" and parts.hostname:
                return {"url": url}
        except ValueError:
            pass
    return {}


def _locators(record: dict) -> list[dict]:
    locators = []
    for source in record.get("sources") or ():
        if not isinstance(source, dict):
            continue
        locator = _locator(source)
        if locator and len(_compact(locator).encode("utf-8")) <= MAX_LOCATOR_BYTES:
            locators.append(locator)
            if len(locators) == 2:
                break
    return locators


def render_candidate_previews(result: GovernanceResult) -> tuple[str, dict[str, int]]:
    """Return the exact array serialized on stdout and its independent budget."""
    withheld = {verdict.record_id: verdict.reason for verdict in result.withheld}
    entries = []
    used_bytes = 2  # Array brackets.
    omitted_count = 0
    for record in result.candidates:
        reason = withheld.pop(record["id"], "")
        next_step = NEXT_STEP.get(reason)
        if reason.startswith(DRIFT_REASONS):
            next_step = "revalidate_source"
        if next_step is None or not MemoryIndex._is_episode_record(record):
            continue

        entry = _compact({
            "record_id": record["id"],
            "kind": "unverified_candidate",
            "reason": _bounded(reason, 120),
            "scope": _bounded(record.get("scope"), 180),
            "trigger": _bounded(record.get("trigger"), 180),
            "locators": _locators(record),
            "next_step": next_step,
        })
        item_bytes = len(entry.encode("utf-8")) + bool(entries)  # Inter-item comma.
        if len(entries) >= MAX_RECORDS or used_bytes + item_bytes > MAX_BYTES:
            omitted_count += 1
            continue
        entries.append(entry)
        used_bytes += item_bytes

    return "[" + ",".join(entries) + "]", {
        "used_bytes": used_bytes, "max_bytes": MAX_BYTES,
        "max_records": MAX_RECORDS, "omitted_count": omitted_count,
    }
