"""EXPERIMENTAL PROTOTYPE - NOT SAFE FOR RUNTIME (stdlib-only). Do not wire into the CLI.

Known false confirmations are recorded in trials/audit/review_negatives_a1_round5.jsonl and
memory_core/test_confirmation_known_gaps.py (negation outside a 3-token window or after the action;
mixing alternatives inside one trigger). Superseded in direction by a structured `applies_when`
contract; do not extend these heuristics.

Trigger-confirmation adapter.

Turns a task into `confirmed_trigger_ids` for `WorktreeState`, never the reverse: the retriever
may *find* episodes lexically, but only this adapter may *confirm* that an episode's trigger
situation is present. It is deliberately conservative (abstain unless the evidence is explicit).

Gates (all must pass for an episode):
- action verb: the task contains an action verb taken from the episode's own trigger
  (e.g. "changing", "pinning"); past tense ("changed") is not an action to take;
- negation scope: a negation only cancels the nearest following action verb, so
  "Do not change logging; change scoring" still confirms scoring;
- action/object pairing: the objects of the SAME active (non-negated) verb occurrence must cover
  a trigger object *phrase* of that trigger clause (every content word of the phrase), so
  "Change proposal logging" does not match "Changing proposal scoring". Object words from
  other clauses, negated clauses, or from `symbols` are never evidence of intent;
- exact path anchors and symbols are auxiliary only: they can never turn a failed pairing into
  a confirmation;
- historical intent ("historically", "історично") never confirms current applicability; it is
  reported via `historical_intent` so the caller can route to `historical_research`.

Limits: lexical, EN plus a small UK verb/object vocabulary. A structured `applies_when` field in
the record is the intended long-term contract; this adapter does not replace it.
"""
from dataclasses import dataclass, field
import re
from typing import Iterable

_STOP = frozenset("the and for with that this from into when then than are was were has have not but can its their "
                  "there which while where what how does did using use used new add adding".split())
_NEGATIONS = frozenset({"not", "dont", "don't", "never", "avoid", "no", "не", "ніколи"})
_CLAUSE_SPLIT = re.compile(r"[;.!?]+")
_CONTRAST = frozenset({"but", "however", "але", "однак"})
_NEGATING_BOUNDARY = frozenset({"without", "без"})
_HISTORICAL = ("historically", "history of", "історично", "історія")
_UK_VERBS = {"chang": ("змін", "міня"), "expan": ("розшир",), "design": ("проєктув", "розроб"), "plan": ("планув",),
             "pin": ("фіксув", "зафікс"), "measur": ("вимір",), "interpret": ("інтерпрет", "тлумач"),
             "resum": ("відновл",), "compar": ("порівня",), "bind": ("прив'яз",)}
_UK_OBJECTS = {"підрахунок": "scoring", "підрахунку": "scoring", "знаменник": "denominators", "знаменники": "denominators",
               "звіт": "report", "звіту": "report", "пропозиц": "proposal"}
_WORD = re.compile(r"[\w'’-]+", re.UNICODE)


def _norm(token: str) -> str:
    token = token.lower().strip("'’-")
    return token[:-1] if len(token) > 4 and token.endswith("s") and not token.endswith("ss") else token


def _stem(gerund: str) -> str:
    base = gerund[:-3]
    return base[:-1] if len(base) > 3 and base[-1] == base[-2] else base


_CLAUSE_HEAD = re.compile(r"(?:^|[,;]|\bor\b)\s*(?:and\s+)?([A-Za-z]+ing)\b", re.IGNORECASE)


def _trigger_verbs(trigger: str) -> dict[str, str]:
    """Only the head word of each trigger clause is an action ("Changing proposal scoring, ...");
    later -ing words such as "scoring" or "rescoring" are objects, not actions."""
    heads = (m.group(1).lower() for m in _CLAUSE_HEAD.finditer(trigger))
    return {_stem(t): t for t in heads if len(t) >= 6}


def _objects(trigger: str, verbs: dict[str, str]) -> set[str]:
    return {w for ph in _object_phrases(trigger, verbs) for w in ph}


def _object_phrases(trigger: str, verbs: dict[str, str]) -> list[frozenset[str]]:
    """Object phrases of a trigger: comma/`or`-separated noun groups, e.g.
    "Changing proposal scoring, report denominators, or historical rescoring" ->
    {proposal, scoring}, {report, denominator}, {historical, rescoring}."""
    heads = set(verbs.values())
    phrases: list[frozenset[str]] = []
    for chunk in re.split(r",|;|\bor\b|\band\b", trigger.lower()):
        words = [_norm(w) for w in _WORD.findall(chunk)
                 if len(w) >= 4 and w not in _STOP and w not in heads and not w.isdigit()]
        if words:
            phrases.append(frozenset(words))
    return phrases


def _verb_hit(token: str, stems: Iterable[str]) -> str | None:
    t = token.lower()
    if t.endswith("ed") or t.endswith("ли") or t.endswith("в"):
        return None  # past tense: not an action the user is about to take
    for st in stems:
        if t.startswith(st) and len(t) <= len(st) + 4:
            return st
        if any(t.startswith(u) for u in _UK_VERBS.get(st, ())):
            return st
    return None


@dataclass
class ConfirmationResult:
    confirmed: set[str] = field(default_factory=set)
    historical_intent: bool = False
    trace: dict[str, dict] = field(default_factory=dict)


def _split_clauses(task: str) -> list[tuple[list[str], bool]]:
    """(tokens, starts_negated); contrast words start a fresh clause; `without` negates the next one."""
    out: list[tuple[list[str], bool]] = []
    for raw in _CLAUSE_SPLIT.split(task):
        cur: list[str] = []
        neg_next = False
        for tok in _WORD.findall(raw):
            low = tok.lower()
            if low in _CONTRAST or low in _NEGATING_BOUNDARY:
                if cur:
                    out.append((cur, neg_next))
                cur, neg_next = [], low in _NEGATING_BOUNDARY
            else:
                cur.append(tok)
        if cur:
            out.append((cur, neg_next))
    return out


def _analyse(trigger: str, task: str) -> tuple[bool, list[set[str]], str]:
    """Returns (action_found, object word sets of each ACTIVE verb occurrence, negation_scope).

    Objects are kept per verb occurrence so a confirmation needs the verb and its own object
    together; negated occurrences contribute nothing.
    """
    verbs = _trigger_verbs(trigger)
    stems = list(verbs)
    occurrences: list[set[str]] = []
    negated_seen = False
    for tokens, clause_neg in _split_clauses(task):
        i = 0
        while i < len(tokens):
            st = _verb_hit(tokens[i], stems)
            if st is None:
                i += 1
                continue
            window_neg = clause_neg or any(t.lower() in _NEGATIONS for t in tokens[max(0, i - 3):i])
            j = i + 1
            while j < len(tokens) and _verb_hit(tokens[j], stems) is None and tokens[j].lower() not in _NEGATIONS:
                j += 1
            if window_neg:
                negated_seen = True
            else:
                occurrences.append({_UK_OBJECTS.get(t.lower(), _norm(t)) for t in tokens[i + 1:j]})
            i = j
    scope = ("none" if not (occurrences or negated_seen) else
             "action_active" if occurrences else "action_negated")
    return bool(occurrences), occurrences, scope


def confirm_triggers_safe(records: list[dict], task: str, paths: Iterable[str] = (),
                          symbols: Iterable[str] = ()) -> ConfirmationResult:
    low = task.lower()
    historical = any(h in low for h in _HISTORICAL)
    anchors = set(paths)
    result = ConfirmationResult(historical_intent=historical)
    for rec in records:
        if rec.get("type") != "episode" and "trigger" not in rec:
            continue
        trigger = str(rec.get("trigger", ""))
        verbs = _trigger_verbs(trigger)
        phrases = _object_phrases(trigger, verbs)
        action, occurrences, scope = _analyse(trigger, task)
        # Pairing: one active verb occurrence must carry EVERY word of one trigger object phrase.
        matched = [ph for ph in phrases if any(ph <= occ for occ in occurrences)]
        path_hit = bool(anchors & {s.get("path") for s in rec.get("sources", []) if isinstance(s, dict)})
        ok = bool(matched) and not historical
        result.trace[rec["id"]] = {
            "path_anchor_matched": path_hit,          # auxiliary only
            "symbols_used_as_evidence": False,        # symbols never establish intent
            "trigger_token_coverage": f"{len(matched)}/{len(phrases)} phrases",
            "matched_phrases": sorted(" ".join(sorted(ph)) for ph in matched),
            "intent_classification": "historical" if historical else ("action" if action else "no_action_verb"),
            "negation_scope": scope,
            "scope_matched": False,  # versioned applicability scopes are not activated (R-007 pending)
            "confirmation_result": "confirm" if ok else "abstain",
        }
        if ok:
            result.confirmed.add(rec["id"])
    return result
