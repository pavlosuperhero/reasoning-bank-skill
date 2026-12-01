"""Candidate trigger-confirmation predicates for the A1 development ablation.

Frozen before any run on the control set. Each returns (confirmed_ids, historical_intent).
All are label-blind: they read only the query and the record, never expected labels.
`historical_intent` routes a query to historical_research instead of current_evidence.
"""
import re

from trials.trigger_arms import MIN_TRIGGER_OVERLAP, _source_paths, confirm_triggers

_STOP = frozenset("the and for with that this from into when then than are was were has have not but can its their "
                  "there which while where what how does did using use used new add adding or".split())
# Written before running the control set; general Ukrainian equivalents of trigger vocabulary, not per-case fixes.
UK_ALIASES = {"R-007": ["сховище фактів", "факти проєкту", "вимірювання ефекту", "діагностика", "C2"],
              "R-002": ["підрахунок", "scoring", "знаменники звіту"],
              "R-006": ["smoke", "зелений тест"], "R-008": ["фіксація ревізій", "відновлення запуску"]}
NEGATION = ("do not", "don't", "dont", "without changing", "no need to change", "not change", "не змінюй", "не міняй",
            "без зміни", "не змінювати")
HISTORICAL = ("historically", "history of", "історично", "історія")
QUESTION_START = ("what ", "why ", "how ", "explain", "does ", "що ", "чому ", "як ", "поясни")
# Versioned scope amendments (trials/audit/r007_scope_amendment.json); only used by candidate 2/3.
AMENDED_SCOPE = {"R-007": "Measuring the effect or cost of project Facts diagnosing observed outcome identified project-Facts trial "
                          "zero fact attachments explicitly unseeded C2 store"}


def _tok(text: str) -> set[str]:
    return {t for t in re.findall(r"\w{4,}", text.lower()) if t not in _STOP and not t.isdigit()}


def _episodes(records):
    return [r for r in records if r.get("type") == "episode" or "trigger" in r]


def _flags(task: str):
    low = task.lower()
    return any(n in low for n in NEGATION), any(h in low for h in HISTORICAL), low.lstrip().startswith(QUESTION_START)


def c0_baseline(records, task, paths, symbols):
    return confirm_triggers(records, task, paths, symbols), False


def c1_scope_aliases(records, task, paths, symbols):
    """Baseline rule (path AND >=2 tokens) over trigger + amended scope + Ukrainian aliases."""
    q = _tok(task) | _tok(" ".join(symbols))
    out = set()
    neg, hist, _ = _flags(task)
    for r in _episodes(records):
        text = " ".join([str(r.get("trigger", "")), AMENDED_SCOPE.get(r["id"], ""), " ".join(UK_ALIASES.get(r["id"], []))])
        anchored = set(paths) & _source_paths(r)
        if anchored and len(q & _tok(text)) >= MIN_TRIGGER_OVERLAP and not neg:
            out.add(r["id"])
    return out, hist


def c3_lexical_intent(records, task, paths, symbols):
    """No mandatory path anchor: >=75% of trigger tokens covered, with negation and question-intent gates."""
    q = _tok(task) | _tok(" ".join(symbols))
    neg, hist, question = _flags(task)
    out = set()
    for r in _episodes(records):
        trig = _tok(str(r.get("trigger", "")) + " " + AMENDED_SCOPE.get(r["id"], ""))
        base = _tok(str(r.get("trigger", "")))
        if neg or not base:
            continue
        coverage = len(q & base) / len(base)
        interpretive = bool(base & {"interpreting", "diagnosing", "measuring"})
        if question and not interpretive:
            continue
        if coverage >= 0.75 or (set(paths) & _source_paths(r) and len(q & trig) >= MIN_TRIGGER_OVERLAP):
            out.add(r["id"])
    return out, hist


CANDIDATES = {"C0_baseline": c0_baseline, "C1_scope_aliases": c1_scope_aliases, "C3_lexical_intent": c3_lexical_intent}


def c4_safe_adapter(records, task, paths, symbols):
    """The shipped safe adapter (memory_core.confirmation), evaluated as another candidate."""
    from memory_core.confirmation import confirm_triggers_safe

    r = confirm_triggers_safe(records, task, paths=paths, symbols=symbols)
    return r.confirmed, r.historical_intent


CANDIDATES["C4_safe_adapter"] = c4_safe_adapter
