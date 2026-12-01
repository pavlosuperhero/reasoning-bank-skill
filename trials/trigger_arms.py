"""UNSAFE EXPERIMENTAL BASELINE (frozen C0). Do not wire into runtime.

`confirm_triggers` here confirms negated-change queries ("Do not change scoring; explain it") and is kept
unchanged only so the A1 arms (2 false confirmations on the control set) stay reproducible. Use
`memory_core.confirmation.confirm_triggers_safe` for any integration.

Two independent evaluation arms for episode trigger confirmation (protocol amendment A1).

The confirmation predicate is mechanical and label-blind: it reads only the query
(task, paths, symbols) and the record (trigger text, source paths). It never sees
`expected`. Threshold MIN_TRIGGER_OVERLAP is fixed before results are inspected.
"""
import re

MIN_TRIGGER_OVERLAP = 2
_STOP = frozenset("the and for with that this from into when then than are was were has have not but can "
                  "its their there which while where what how does did using use used new add adding".split())
DECOY_TASK = "Rename a color variable in the documentation website stylesheet"


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9_]{4,}", text.lower()) if t not in _STOP}


def _source_paths(rec: dict) -> set[str]:
    return {s.get("path") for s in rec.get("sources", []) if isinstance(s, dict) and s.get("path")}


def confirm_triggers(records: list[dict], task: str, paths=(), symbols=()) -> set[str]:
    """Episode IDs whose trigger is evidenced by the query: path anchor AND token overlap."""
    query_tokens = _tokens(task) | _tokens(" ".join(symbols))
    anchors = set(paths)
    out = set()
    for rec in records:
        if rec.get("type") != "episode" and "trigger" not in rec:
            continue
        if anchors & _source_paths(rec) and len(query_tokens & _tokens(str(rec.get("trigger", "")))) >= MIN_TRIGGER_OVERLAP:
            out.add(rec["id"])
    return out
