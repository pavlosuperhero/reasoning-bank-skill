"""Pure-function deterministic_v2 applicability verifier (Memory Core v2).

Implements the bounded initial verifier profile `deterministic_v2` specified in:
- memory_core/CONTRACT_v2_applies_when.md (DRAFT_V2, post-Round 4 adjudication)
- docs/research/applies-when-verifier-implementation-plan.md

Architectural invariants:
- Pure inner policy module: Python 3 standard library only, zero I/O, zero
  network/LLM calls, zero external state, zero mutation of caller inputs.
- Stage 6 host-authenticated confirmation is explicitly deferred and ignored
  fail-closed under `deterministic_v2`.
- Original raw Unicode code-point offsets are preserved for Stage 2 witness
  integrity and for Stage 4b/5 span checks; NFC + casefold normalization is
  applied strictly to token comparisons.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re
from types import MappingProxyType
from typing import Any, Literal, Mapping, Sequence
import unicodedata

PROFILE_DETERMINISTIC_V2 = "deterministic_v2"
VALID_VERIFIER_PROFILES: tuple[str, ...] = (PROFILE_DETERMINISTIC_V2,)

Verdict = Literal["verified", "excluded", "unconfirmed", "no_rule"]
ConfirmationBasis = Literal["deterministic_witness"]

_ALLOWED_ACTIONS: frozenset[str] = frozenset(
    {
        "modify",
        "perform",
        "design",
        "plan",
        "measure",
        "interpret",
        "diagnose",
        "pin",
        "resume",
        "compare",
        "expand",
    }
)
_ALLOWED_POLARITIES: frozenset[str] = frozenset(
    {"affirmed", "negated", "prohibited", "uncertain"}
)
_ALLOWED_INTENTS: frozenset[str] = frozenset(
    {
        "change_request",
        "explain_only",
        "hypothetical_only",
        "historical_inquiry",
        "diagnosis_of_observed_outcome",
        "unknown",
    }
)
_ALLOWED_TEMPORAL_SCOPES: frozenset[str] = frozenset(
    {"current_task", "historical", "unknown"}
)
_ALLOWED_DERIVED_FIELDS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "polarity": _ALLOWED_POLARITIES,
        "intent": _ALLOWED_INTENTS,
        "temporal_scope": _ALLOWED_TEMPORAL_SCOPES,
    }
)
_ALLOWED_TOP_LEVEL_KEYS: frozenset[str] = frozenset(
    {"schema_version", "lexicon", "any", "require", "excludes"}
)
_ALLOWED_LEXICON_KEYS: frozenset[str] = frozenset({"actions", "targets"})
_ALLOWED_LANGS: frozenset[str] = frozenset({"en", "uk"})
_TARGET_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_CLAUSE_PUNCT_SEPARATORS: frozenset[str] = frozenset({";", ".", "!", "?"})
_DIRECT_QUOTE_CHARS: frozenset[str] = frozenset(
    {'"', "`", "“", "”", "„", "‟", "«", "»"}
)
_SINGLE_QUOTE_CHARS: frozenset[str] = frozenset({"'", "‘", "’"})
_MD_BLOCKQUOTE_LINE_RE = re.compile(r"(?:^|\n)[ \t]*>")

# Stage-local reason priority (lower integer = higher priority).
_STAGE_REASON_PRIORITY: Mapping[int, Mapping[str, int]] = MappingProxyType(
    {
        1: MappingProxyType(
            {
                "unknown_schema_version": 0,
                "invalid_schema": 1,
                "invalid_lexicon": 2,
            }
        ),
        2: MappingProxyType(
            {
                "witness_not_in_task": 0,
                "no_witness": 1,
            }
        ),
        3: MappingProxyType(
            {
                "prohibited": 0,
                "negated": 1,
                "hypothetical_only": 2,
                "explain_only": 3,
                "uncertain_intent": 4,
            }
        ),
        4: MappingProxyType(
            {
                "contradicting_claims": 0,
                "uncertain_intent": 1,
            }
        ),
        5: MappingProxyType(
            {
                "binding_failed": 0,
                "unsupported_construction": 1,
            }
        ),
        7: MappingProxyType(
            {
                "rule_not_matched": 0,
                "scope_mismatch": 1,
                "prohibited": 2,
                "negated": 3,
                "hypothetical_only": 4,
                "explain_only": 5,
            }
        ),
    }
)


def _normalize_form(text: str) -> str:
    """Normalize text for lexicon/list comparison (NFC + casefold)."""
    return unicodedata.normalize("NFC", text).casefold()


def _is_word_start_char(ch: str) -> bool:
    cat = unicodedata.category(ch)
    return bool(cat) and cat[0] in ("L", "N")


def _is_word_cont_char(ch: str) -> bool:
    cat = unicodedata.category(ch)
    return bool(cat) and cat[0] in ("L", "N", "M")


@dataclass(frozen=True)
class _Token:
    raw: str
    norm: str
    start: int
    end: int


def _tokenize_raw(text: str) -> tuple[_Token, ...]:
    """Tokenize raw text while preserving exact raw Unicode code-point offsets.

    Handles NFD combining marks (attached to preceding L/N characters), astral
    code points, and internal apostrophe contractions (e.g. ``don't``).
    """
    tokens: list[_Token] = []
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if _is_word_start_char(ch):
            start = i
            i += 1
            while i < n:
                cur = text[i]
                if _is_word_cont_char(cur):
                    i += 1
                elif cur == "'" and i + 1 < n and _is_word_start_char(text[i + 1]):
                    i += 1
                else:
                    break
            raw = text[start:i]
            tokens.append(_Token(raw=raw, norm=_normalize_form(raw), start=start, end=i))
        else:
            i += 1
    return tuple(tokens)


def _phrase_tuple(phrase: str) -> tuple[str, ...]:
    return tuple(tok.norm for tok in _tokenize_raw(phrase))


def _compile_phrase_set(phrases: Sequence[str]) -> tuple[tuple[str, ...], ...]:
    compiled = tuple(_phrase_tuple(p) for p in phrases)
    # Sort longest-first for deterministic leftmost-longest resolution.
    return tuple(sorted(set(compiled), key=lambda t: (-len(t), t)))


# §2.3.3 Global closed lists (versioned with the contract).
_NEGATION_PHRASES: tuple[tuple[str, ...], ...] = _compile_phrase_set(
    (
        # EN
        "not",
        "don't",
        "do not",
        "must not",
        "never",
        "no",
        "without",
        "avoid",
        "refrain",
        "prohibit",
        "prohibited",
        "forbid",
        "forbidden",
        # UK
        "не",
        "без",
        "ніколи",
        "заборонено",
        "уникай",
        "ні за яких умов",
    )
)
_PROHIBITION_STRENGTHENING_PHRASES: tuple[tuple[str, ...], ...] = _compile_phrase_set(
    (
        # EN
        "under any circumstances",
        "never",
        "must not",
        "forbidden",
        "prohibited",
        # UK
        "ні за яких умов",
        "заборонено",
    )
)
_ALLOWED_LEAD_IN_PHRASES: frozenset[tuple[str, ...]] = frozenset(
    _compile_phrase_set(("please", "будь ласка"))
)
_CANCELLATION_PHRASES: tuple[tuple[str, ...], ...] = _compile_phrase_set(
    (
        # EN
        "cancel",
        "scratch",
        "ignore",
        "disregard",
        "never mind",
        "nevermind",
        "forget",
        "abort",
        "undo",
        "actually",
        "on second thought",
        # UK
        "скасуй",
        "скасувати",
        "відміни",
        "відмінити",
        "забудь",
        "ігноруй",
        "не треба",
        "не потрібно",
        "насправді",
        "передумав",
        "передумала",
    )
)
_ANAPHORIC_OBJECT_TOKENS: frozenset[str] = frozenset(
    _normalize_form(w)
    for w in (
        "it",
        "that",
        "this",
        "those",
        "them",
        "so",
        "це",
        "те",
        "його",
        "її",
        "їх",
    )
)
_LIGHT_AUX_PROVERB_TOKENS: frozenset[str] = frozenset(
    _normalize_form(w)
    for w in ("do", "does", "did", "be", "have", "робити", "роби")
)
_CONTRAST_WORDS: frozenset[str] = frozenset(
    _normalize_form(w) for w in ("but", "however", "though", "але", "однак")
)
_ALLOWED_GAP_WORDS: frozenset[str] = frozenset(
    _normalize_form(w)
    for w in ("the", "a", "an", "of", "for", "to", "in", "в", "у", "для", "до")
)
_INTERROGATIVE_OR_MODAL_OPENERS: frozenset[str] = frozenset(
    _normalize_form(w)
    for w in (
        # EN (excluding explain/describe)
        "what",
        "why",
        "how",
        "does",
        "should",
        "could",
        "would",
        "can",
        "may",
        # UK (excluding поясни/опиши)
        "що",
        "чому",
        "як",
        "чи",
        "можна",
        "варто",
    )
)
_EXPLAIN_OPENERS: frozenset[str] = frozenset(
    _normalize_form(w) for w in ("explain", "describe", "поясни", "опиши")
)
_CONDITIONAL_PHRASES: tuple[tuple[str, ...], ...] = _compile_phrase_set(
    ("if", "suppose", "what if", "якщо", "припустимо")
)
_HISTORICAL_PHRASES: tuple[tuple[str, ...], ...] = _compile_phrase_set(
    ("historically", "previously", "was", "were", "changed", "історично", "раніше", "було")
)


# ---------------------------------------------------------------------------
# Public immutable DTOs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WitnessSpan:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class ClaimReason:
    claim_index: int
    stage: int
    verdict: Literal["excluded", "unconfirmed"]
    claim_reason: str
    action: str | None = None
    target: str | None = None


@dataclass(frozen=True)
class TaskIntentEvidence:
    source: Literal["deterministic_construction"]
    action: str
    target: str
    polarity: Literal["affirmed"]
    witness: WitnessSpan
    action_form: str
    target_form: str
    lexicon_entry: str
    task_sha256: str


def _freeze_value(value: Any) -> Any:
    """Deep-freeze JSON-like nested values so caller inputs are never aliased."""
    if isinstance(value, Mapping):
        return MappingProxyType({k: _freeze_value(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_value(item) for item in value)
    return value


def _thaw_value(value: Any) -> Any:
    """Convert frozen nested structures into fresh JSON-serializable copies."""
    if isinstance(value, Mapping):
        return {k: _thaw_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_thaw_value(item) for item in value]
    return value


@dataclass(frozen=True)
class ApplicabilityResult:
    applicability_verdict: Verdict
    primary_reason: str
    reasons: tuple[ClaimReason, ...]
    stage_reached: int
    matched_rule: int | None
    claim: Mapping[str, Any] | None
    evidence: TaskIntentEvidence | None
    task_sha256: str
    confirmation: None
    confirmation_basis: ConfirmationBasis | None
    profile: str

    def to_dict(self) -> dict[str, Any]:
        """Return a fresh, deep-copied, JSON-serializable trace dictionary."""
        evidence_dict: dict[str, Any] | None = None
        if self.evidence is not None:
            evidence_dict = {
                "source": self.evidence.source,
                "action": self.evidence.action,
                "target": self.evidence.target,
                "polarity": self.evidence.polarity,
                "witness": {
                    "text": self.evidence.witness.text,
                    "start": self.evidence.witness.start,
                    "end": self.evidence.witness.end,
                },
                "action_form": self.evidence.action_form,
                "target_form": self.evidence.target_form,
                "lexicon_entry": self.evidence.lexicon_entry,
                "task_sha256": self.evidence.task_sha256,
            }
        return {
            "applicability_verdict": self.applicability_verdict,
            "primary_reason": self.primary_reason,
            "reasons": [
                {
                    "claim_index": r.claim_index,
                    "stage": r.stage,
                    "verdict": r.verdict,
                    "claim_reason": r.claim_reason,
                    "action": r.action,
                    "target": r.target,
                }
                for r in self.reasons
            ],
            "stage_reached": self.stage_reached,
            "matched_rule": self.matched_rule,
            "claim": _thaw_value(self.claim) if self.claim is not None else None,
            "evidence": evidence_dict,
            "task_sha256": self.task_sha256,
            "confirmation": None,
            "confirmation_basis": self.confirmation_basis,
            "profile": self.profile,
        }


ApplicabilityTrace = ApplicabilityResult


# ---------------------------------------------------------------------------
# Public hash utilities
# ---------------------------------------------------------------------------


def compute_task_sha256(task: str) -> str:
    """Return lowercase hex SHA-256 of task.encode('utf-8') without normalization."""
    if not isinstance(task, str):
        raise TypeError(f"task must be str, got {type(task).__name__}")
    return hashlib.sha256(task.encode("utf-8")).hexdigest()


def compute_episode_digest(record: Mapping[str, Any]) -> str:
    """Return lowercase hex SHA-256 of canonical JSON per CONTRACT_v2_applies_when §2.4.2."""
    canonical = json.dumps(
        record, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Internal structures for clauses, lexicon, and phrase matching
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Clause:
    index: int
    start: int
    end: int
    tokens: tuple[_Token, ...]
    ends_with_question_mark: bool


@dataclass(frozen=True)
class _PhraseMatch:
    start_tok: int
    end_tok: int
    raw_start: int
    raw_end: int
    phrase: tuple[str, ...]
    form_text: str


@dataclass(frozen=True)
class _CompiledLexicon:
    actions: Mapping[str, tuple[tuple[tuple[str, ...], str], ...]]
    targets: Mapping[str, tuple[tuple[tuple[str, ...], str], ...]]
    all_entries: tuple[tuple[str, str, tuple[str, ...], str], ...]


@dataclass(frozen=True)
class _CompiledRuleSet:
    any_pairs: tuple[tuple[str, str], ...]
    require: Mapping[str, str]
    excludes: tuple[Mapping[str, str], ...]
    lexicon: _CompiledLexicon


def _segment_clauses(
    task: str, all_tokens: tuple[_Token, ...]
) -> tuple[tuple[_Clause, ...], tuple[_Token, ...]]:
    """Split raw task into contiguous non-overlapping clauses.

    Splits on punctuation separators (``;``, ``.``, ``!``, ``?``) and whole-token
    contrast words from §2.3.3. Returns ``(clauses, contrast_tokens)``.
    """
    # Step 1: punctuation-delimited segments.
    punct_segments: list[tuple[int, int, bool]] = []
    seg_start = 0
    for idx, ch in enumerate(task):
        if ch in _CLAUSE_PUNCT_SEPARATORS:
            punct_segments.append((seg_start, idx, ch == "?"))
            seg_start = idx + 1
    if seg_start <= len(task):
        punct_segments.append((seg_start, len(task), False))

    clauses: list[_Clause] = []
    contrast_tokens: list[_Token] = []
    tok_cursor = 0
    total_tokens = len(all_tokens)

    for seg_s, seg_e, seg_ends_q in punct_segments:
        seg_tokens: list[_Token] = []
        while tok_cursor < total_tokens and all_tokens[tok_cursor].end <= seg_e:
            if all_tokens[tok_cursor].start >= seg_s:
                seg_tokens.append(all_tokens[tok_cursor])
            tok_cursor += 1

        # Step 2: split segment on contrast words.
        sub_start = seg_s
        sub_tokens: list[_Token] = []
        for tok in seg_tokens:
            if tok.norm in _CONTRAST_WORDS:
                contrast_tokens.append(tok)
                clauses.append(
                    _Clause(
                        index=len(clauses),
                        start=sub_start,
                        end=tok.start,
                        tokens=tuple(sub_tokens),
                        ends_with_question_mark=False,
                    )
                )
                sub_start = tok.end
                sub_tokens = []
            else:
                sub_tokens.append(tok)

        if sub_tokens or seg_ends_q or (seg_e > sub_start and not clauses):
            clauses.append(
                _Clause(
                    index=len(clauses),
                    start=sub_start,
                    end=seg_e,
                    tokens=tuple(sub_tokens),
                    ends_with_question_mark=seg_ends_q,
                )
            )
        elif seg_e > sub_start:
            clauses.append(
                _Clause(
                    index=len(clauses),
                    start=sub_start,
                    end=seg_e,
                    tokens=(),
                    ends_with_question_mark=seg_ends_q,
                )
            )

    return tuple(clauses), tuple(contrast_tokens)


def _match_phrases_leftmost_longest(
    tokens: Sequence[_Token],
    phrases_with_forms: Sequence[tuple[tuple[str, ...], str]],
) -> tuple[_PhraseMatch, ...]:
    """Leftmost-longest non-overlapping whole-token phrase scan."""
    if not tokens or not phrases_with_forms:
        return ()
    norms = tuple(t.norm for t in tokens)
    n = len(norms)
    # Pre-sort longest-first so first match at index i is longest.
    ordered = tuple(sorted(phrases_with_forms, key=lambda item: (-len(item[0]), item[0])))
    matches: list[_PhraseMatch] = []
    i = 0
    while i < n:
        matched: _PhraseMatch | None = None
        for phrase_toks, form_text in ordered:
            length = len(phrase_toks)
            if length == 0 or i + length > n:
                continue
            if norms[i : i + length] == phrase_toks:
                matched = _PhraseMatch(
                    start_tok=i,
                    end_tok=i + length,
                    raw_start=tokens[i].start,
                    raw_end=tokens[i + length - 1].end,
                    phrase=phrase_toks,
                    form_text=form_text,
                )
                break
        if matched is not None:
            matches.append(matched)
            i = matched.end_tok
        else:
            i += 1
    return tuple(matches)


def _contains_any_phrase(
    tokens: Sequence[_Token], phrases: Sequence[tuple[str, ...]]
) -> bool:
    if not tokens or not phrases:
        return False
    norms = tuple(t.norm for t in tokens)
    n = len(norms)
    for phrase in phrases:
        length = len(phrase)
        if length == 0 or length > n:
            continue
        for i in range(n - length + 1):
            if norms[i : i + length] == phrase:
                return True
    return False


def _matched_token_indices(
    tokens: Sequence[_Token], phrases: Sequence[tuple[str, ...]]
) -> set[int]:
    """Return token indices covered by leftmost-longest matches of phrases."""
    wrapped = tuple((p, " ".join(p)) for p in phrases)
    matches = _match_phrases_leftmost_longest(tokens, wrapped)
    covered: set[int] = set()
    for m in matches:
        covered.update(range(m.start_tok, m.end_tok))
    return covered


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_token_subsequence(needle: tuple[str, ...], haystack: tuple[str, ...]) -> bool:
    ln = len(needle)
    lh = len(haystack)
    if ln == 0 or ln > lh:
        return False
    for i in range(lh - ln + 1):
        if haystack[i : i + ln] == needle:
            return True
    return False


# ---------------------------------------------------------------------------
# Stage 1 — Record & Lexicon Validation
# ---------------------------------------------------------------------------


def _validate_stage1(
    record: Mapping[str, Any],
) -> tuple[_CompiledRuleSet | None, tuple[Verdict, str] | None]:
    if not isinstance(record, Mapping):
        return None, ("unconfirmed", "invalid_schema")
    if "applies_when" not in record:
        return None, ("no_rule", "no_applies_when")

    aw = record["applies_when"]
    if not isinstance(aw, Mapping):
        return None, ("unconfirmed", "invalid_schema")

    # Priority: unknown_schema_version > invalid_schema > invalid_lexicon
    ver = aw.get("schema_version")
    if not _is_strict_int(ver):
        return None, ("unconfirmed", "invalid_schema")
    if ver != 1:
        return None, ("unconfirmed", "unknown_schema_version")

    if not set(aw.keys()).issubset(_ALLOWED_TOP_LEVEL_KEYS):
        return None, ("unconfirmed", "invalid_schema")

    # Validate `any`
    any_raw = aw.get("any")
    if not isinstance(any_raw, (list, tuple)) or len(any_raw) == 0:
        return None, ("unconfirmed", "invalid_schema")
    any_pairs: list[tuple[str, str]] = []
    for entry in any_raw:
        if not isinstance(entry, Mapping):
            return None, ("unconfirmed", "invalid_schema")
        if set(entry.keys()) != {"action", "target"}:
            return None, ("unconfirmed", "invalid_schema")
        act = entry["action"]
        tgt = entry["target"]
        if not isinstance(act, str) or act not in _ALLOWED_ACTIONS:
            return None, ("unconfirmed", "invalid_schema")
        if not isinstance(tgt, str) or not _TARGET_ID_RE.match(tgt):
            return None, ("unconfirmed", "invalid_schema")
        any_pairs.append((act, tgt))

    # Validate `require`
    require_map: dict[str, str] = {}
    if "require" in aw:
        req_raw = aw["require"]
        if not isinstance(req_raw, Mapping):
            return None, ("unconfirmed", "invalid_schema")
        for field_name, expected_val in req_raw.items():
            if field_name not in _ALLOWED_DERIVED_FIELDS:
                return None, ("unconfirmed", "invalid_schema")
            if (
                not isinstance(expected_val, str)
                or expected_val not in _ALLOWED_DERIVED_FIELDS[field_name]
            ):
                return None, ("unconfirmed", "invalid_schema")
            require_map[field_name] = expected_val

    # Validate `excludes`
    excludes_list: list[Mapping[str, str]] = []
    if "excludes" in aw:
        exc_raw = aw["excludes"]
        if not isinstance(exc_raw, (list, tuple)):
            return None, ("unconfirmed", "invalid_schema")
        for item in exc_raw:
            if not isinstance(item, Mapping) or len(item) == 0:
                return None, ("unconfirmed", "invalid_schema")
            conj: dict[str, str] = {}
            for field_name, expected_val in item.items():
                if field_name not in _ALLOWED_DERIVED_FIELDS:
                    return None, ("unconfirmed", "invalid_schema")
                if (
                    not isinstance(expected_val, str)
                    or expected_val not in _ALLOWED_DERIVED_FIELDS[field_name]
                ):
                    return None, ("unconfirmed", "invalid_schema")
                conj[field_name] = expected_val
            excludes_list.append(MappingProxyType(conj))

    # Validate `lexicon`
    if "lexicon" not in aw:
        empty_lex = _CompiledLexicon(
            actions=MappingProxyType({}),
            targets=MappingProxyType({}),
            all_entries=(),
        )
        return (
            _CompiledRuleSet(
                any_pairs=tuple(any_pairs),
                require=MappingProxyType(require_map),
                excludes=tuple(excludes_list),
                lexicon=empty_lex,
            ),
            None,
        )

    lex_raw = aw["lexicon"]
    if not isinstance(lex_raw, Mapping):
        return None, ("unconfirmed", "invalid_lexicon")
    if not set(lex_raw.keys()).issubset(_ALLOWED_LEXICON_KEYS):
        return None, ("unconfirmed", "invalid_lexicon")

    seen_token_tuples: dict[tuple[str, ...], tuple[str, str]] = {}
    all_forms: list[tuple[str, str, tuple[str, ...], str, str]] = []
    actions_compiled: dict[str, list[tuple[tuple[str, ...], str]]] = {}
    targets_compiled: dict[str, list[tuple[tuple[str, ...], str]]] = {}

    for category in ("actions", "targets"):
        if category not in lex_raw:
            continue
        cat_map = lex_raw[category]
        if not isinstance(cat_map, Mapping):
            return None, ("unconfirmed", "invalid_lexicon")
        for entity_id, lang_map in cat_map.items():
            if not isinstance(entity_id, str):
                return None, ("unconfirmed", "invalid_lexicon")
            if category == "actions" and entity_id not in _ALLOWED_ACTIONS:
                return None, ("unconfirmed", "invalid_lexicon")
            if category == "targets" and not _TARGET_ID_RE.match(entity_id):
                return None, ("unconfirmed", "invalid_lexicon")
            if not isinstance(lang_map, Mapping):
                return None, ("unconfirmed", "invalid_lexicon")
            for lang, forms in lang_map.items():
                if lang not in _ALLOWED_LANGS:
                    return None, ("unconfirmed", "invalid_lexicon")
                if not isinstance(forms, (list, tuple)):
                    return None, ("unconfirmed", "invalid_lexicon")
                for form in forms:
                    if not isinstance(form, str) or not form.strip():
                        return None, ("unconfirmed", "invalid_lexicon")
                    nfc_form = unicodedata.normalize("NFC", form)
                    if nfc_form != nfc_form.casefold():
                        return None, ("unconfirmed", "invalid_lexicon")
                    norm_form = nfc_form.casefold()
                    toks = _phrase_tuple(form)
                    if not toks:
                        return None, ("unconfirmed", "invalid_lexicon")
                    if toks in seen_token_tuples:
                        return None, ("unconfirmed", "invalid_lexicon")
                    seen_token_tuples[toks] = (category, entity_id)
                    all_forms.append((category, entity_id, toks, norm_form, form))
                    if category == "actions":
                        actions_compiled.setdefault(entity_id, []).append((toks, form))
                    else:
                        targets_compiled.setdefault(entity_id, []).append((toks, form))

    # Cross-entity overlap ambiguity check (§2.3.1 rule 5).
    for cat_a, id_a, toks_a, norm_a, _ in all_forms:
        for cat_b, id_b, toks_b, norm_b, _ in all_forms:
            if (cat_a, id_a) == (cat_b, id_b):
                continue
            if _is_token_subsequence(toks_a, toks_b) or (norm_a in norm_b):
                return None, ("unconfirmed", "invalid_lexicon")

    compiled_lex = _CompiledLexicon(
        actions=MappingProxyType(
            {k: tuple(v) for k, v in actions_compiled.items()}
        ),
        targets=MappingProxyType(
            {k: tuple(v) for k, v in targets_compiled.items()}
        ),
        all_entries=tuple(
            (cat, eid, toks, form) for cat, eid, toks, _, form in all_forms
        ),
    )
    return (
        _CompiledRuleSet(
            any_pairs=tuple(any_pairs),
            require=MappingProxyType(require_map),
            excludes=tuple(excludes_list),
            lexicon=compiled_lex,
        ),
        None,
    )


# ---------------------------------------------------------------------------
# Stage 3 — Ordered Derived Safety Gates
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _ClauseStage3Reading:
    rejected: bool
    verdict: Literal["excluded", "unconfirmed"] | None
    reason: str | None
    derived_polarity: str | None
    derived_intent: str | None
    derived_temporal_scope: str | None


def _evaluate_clause_stage3(clause: _Clause) -> _ClauseStage3Reading:
    tokens = clause.tokens
    first_norm = tokens[0].norm if tokens else ""

    # 1. Question detection wins over conditional and blocks exclusion.
    is_question = clause.ends_with_question_mark or (
        first_norm in _INTERROGATIVE_OR_MODAL_OPENERS
    )
    if is_question:
        return _ClauseStage3Reading(
            rejected=True,
            verdict="unconfirmed",
            reason="uncertain_intent",
            derived_polarity=None,
            derived_intent="unknown",
            derived_temporal_scope=None,
        )

    # 2. Detect non-question clause signals.
    has_negation = _contains_any_phrase(tokens, _NEGATION_PHRASES)
    has_prohibition = has_negation and _contains_any_phrase(
        tokens, _PROHIBITION_STRENGTHENING_PHRASES
    )
    has_conditional = _contains_any_phrase(tokens, _CONDITIONAL_PHRASES)
    starts_explain = first_norm in _EXPLAIN_OPENERS
    has_historical = _contains_any_phrase(tokens, _HISTORICAL_PHRASES)

    # 3. Explanatory + historical -> historical inquiry -> uncertain_intent.
    if starts_explain and has_historical:
        return _ClauseStage3Reading(
            rejected=True,
            verdict="unconfirmed",
            reason="uncertain_intent",
            derived_polarity=None,
            derived_intent="historical_inquiry",
            derived_temporal_scope="historical",
        )

    # 4. Conflicting readings in one clause -> uncertain_intent.
    signal_count = int(has_negation) + int(has_conditional) + int(starts_explain)
    if signal_count >= 2:
        return _ClauseStage3Reading(
            rejected=True,
            verdict="unconfirmed",
            reason="uncertain_intent",
            derived_polarity=None,
            derived_intent="unknown",
            derived_temporal_scope=None,
        )

    # 5. Proved exclusions in strict priority.
    if has_prohibition:
        return _ClauseStage3Reading(
            rejected=True,
            verdict="excluded",
            reason="prohibited",
            derived_polarity="prohibited",
            derived_intent=None,
            derived_temporal_scope=None,
        )
    if has_negation:
        return _ClauseStage3Reading(
            rejected=True,
            verdict="excluded",
            reason="negated",
            derived_polarity="negated",
            derived_intent=None,
            derived_temporal_scope=None,
        )
    if has_conditional:
        return _ClauseStage3Reading(
            rejected=True,
            verdict="excluded",
            reason="hypothetical_only",
            derived_polarity=None,
            derived_intent="hypothetical_only",
            derived_temporal_scope=None,
        )
    if starts_explain:
        return _ClauseStage3Reading(
            rejected=True,
            verdict="excluded",
            reason="explain_only",
            derived_polarity=None,
            derived_intent="explain_only",
            derived_temporal_scope=None,
        )

    # 6. Surviving affirmative reading.
    return _ClauseStage3Reading(
        rejected=False,
        verdict=None,
        reason=None,
        derived_polarity="affirmed",
        derived_intent="historical_inquiry" if has_historical else "change_request",
        derived_temporal_scope="historical" if has_historical else "current_task",
    )


def _evaluate_covered_clauses_stage3(
    covered_clauses: Sequence[_Clause],
) -> _ClauseStage3Reading:
    if not covered_clauses:
        return _ClauseStage3Reading(
            rejected=False,
            verdict=None,
            reason=None,
            derived_polarity="affirmed",
            derived_intent="change_request",
            derived_temporal_scope="current_task",
        )
    if len(covered_clauses) == 1:
        return _evaluate_clause_stage3(covered_clauses[0])

    readings = tuple(_evaluate_clause_stage3(c) for c in covered_clauses)
    if any(r.reason == "uncertain_intent" for r in readings):
        return _ClauseStage3Reading(
            rejected=True,
            verdict="unconfirmed",
            reason="uncertain_intent",
            derived_polarity=None,
            derived_intent="unknown",
            derived_temporal_scope=None,
        )
    exclusion_reasons = {r.reason for r in readings if r.verdict == "excluded"}
    if len(exclusion_reasons) > 1:
        # Distinct exclusion types across spanned clauses -> conflicting readings.
        if not exclusion_reasons.issubset({"prohibited", "negated"}):
            return _ClauseStage3Reading(
                rejected=True,
                verdict="unconfirmed",
                reason="uncertain_intent",
                derived_polarity=None,
                derived_intent="unknown",
                derived_temporal_scope=None,
            )
    if "prohibited" in exclusion_reasons:
        return _ClauseStage3Reading(
            rejected=True,
            verdict="excluded",
            reason="prohibited",
            derived_polarity="prohibited",
            derived_intent=None,
            derived_temporal_scope=None,
        )
    if "negated" in exclusion_reasons:
        return _ClauseStage3Reading(
            rejected=True,
            verdict="excluded",
            reason="negated",
            derived_polarity="negated",
            derived_intent=None,
            derived_temporal_scope=None,
        )
    if "hypothetical_only" in exclusion_reasons:
        return _ClauseStage3Reading(
            rejected=True,
            verdict="excluded",
            reason="hypothetical_only",
            derived_polarity=None,
            derived_intent="hypothetical_only",
            derived_temporal_scope=None,
        )
    if "explain_only" in exclusion_reasons:
        return _ClauseStage3Reading(
            rejected=True,
            verdict="excluded",
            reason="explain_only",
            derived_polarity=None,
            derived_intent="explain_only",
            derived_temporal_scope=None,
        )

    any_historical = any(r.derived_temporal_scope == "historical" for r in readings)
    return _ClauseStage3Reading(
        rejected=False,
        verdict=None,
        reason=None,
        derived_polarity="affirmed",
        derived_intent="historical_inquiry" if any_historical else "change_request",
        derived_temporal_scope="historical" if any_historical else "current_task",
    )


# ---------------------------------------------------------------------------
# Stage 4b helpers
# ---------------------------------------------------------------------------


def _clause_is_targetless_anaphoric_negation(clause: _Clause) -> bool:
    """Return True if clause has a §2.3.3 negation with no explicit content object."""
    tokens = clause.tokens
    if not tokens:
        return False
    neg_indices = _matched_token_indices(tokens, _NEGATION_PHRASES)
    if not neg_indices:
        return False
    lead_in_indices = _matched_token_indices(tokens, tuple(_ALLOWED_LEAD_IN_PHRASES))
    for idx, tok in enumerate(tokens):
        if idx in neg_indices or idx in lead_in_indices:
            continue
        if tok.norm in _ALLOWED_GAP_WORDS:
            continue
        if tok.norm in _ANAPHORIC_OBJECT_TOKENS:
            continue
        if tok.norm in _LIGHT_AUX_PROVERB_TOKENS:
            continue
        return False
    return True


def _map_exclude_reason(conjunction: Mapping[str, str]) -> str:
    """Deterministic mapping of a matching Stage 7 excludes conjunction to reason."""
    if conjunction.get("polarity") == "prohibited":
        return "prohibited"
    if conjunction.get("polarity") == "negated":
        return "negated"
    if conjunction.get("intent") == "hypothetical_only":
        return "hypothetical_only"
    if conjunction.get("intent") == "explain_only":
        return "explain_only"
    return "scope_mismatch"


def _is_word_internal_apostrophe(task: str, pos: int) -> bool:
    """Return True if task[pos] sits between word characters (e.g. don't, об'єкт)."""
    return (
        pos > 0
        and pos + 1 < len(task)
        and _is_word_cont_char(task[pos - 1])
        and _is_word_start_char(task[pos + 1])
    )


def _clause_is_quoted_context(task: str, clause: _Clause) -> bool:
    """Return True if the containing clause is quoted text (§2.3.2).

    Detects ordinary, typographic, Ukrainian, and Markdown quoting inside the
    clause or enclosing the clause across clause separators, while preserving
    word-internal apostrophes (e.g. ``don't``, Ukrainian ``об'єкт``).
    """
    clause_text = task[clause.start : clause.end]
    if any(ch in _DIRECT_QUOTE_CHARS for ch in clause_text):
        return True

    # Non-word-internal single quotes inside the clause.
    for pos in range(clause.start, clause.end):
        if task[pos] in _SINGLE_QUOTE_CHARS and not _is_word_internal_apostrophe(
            task, pos
        ):
            return True

    # Markdown blockquote marker `>` on the line containing the clause.
    if _MD_BLOCKQUOTE_LINE_RE.search(clause_text):
        return True
    line_start = task.rfind("\n", 0, clause.start) + 1
    if _MD_BLOCKQUOTE_LINE_RE.match(task[line_start : clause.start]):
        return True

    # Enclosing Markdown code fences, inline code, or multi-clause quote spans before clause.
    prefix = task[: clause.start]
    if prefix.count("```") % 2 == 1 or prefix.count("~~~") % 2 == 1:
        return True
    if prefix.replace("```", "").count("`") % 2 == 1:
        return True
    if prefix.count('"') % 2 == 1:
        return True
    if prefix.count("«") > prefix.count("»"):
        return True
    if prefix.count("“") > prefix.count("”"):
        return True
    if prefix.count("„") > (prefix.count("“") + prefix.count("”")):
        return True

    # Unclosed non-word-internal single quotes (ordinary ' and typographic ‘/’) before clause.
    ascii_single_quotes = 0
    typo_single_open = 0
    typo_single_close = 0
    for pos in range(clause.start):
        ch = task[pos]
        if ch in _SINGLE_QUOTE_CHARS and not _is_word_internal_apostrophe(task, pos):
            if ch == "'":
                ascii_single_quotes += 1
            elif ch == "‘":
                typo_single_open += 1
            elif ch == "’":
                typo_single_close += 1
    if ascii_single_quotes % 2 == 1 or typo_single_open > typo_single_close:
        return True
    return False


def _terminal_result(
    *,
    verdict: Verdict,
    primary_reason: str,
    stage_reached: int,
    task_sha256: str,
    profile: str,
    reasons: tuple[ClaimReason, ...] = (),
) -> ApplicabilityResult:
    return ApplicabilityResult(
        applicability_verdict=verdict,
        primary_reason=primary_reason,
        reasons=reasons,
        stage_reached=stage_reached,
        matched_rule=None,
        claim=None,
        evidence=None,
        task_sha256=task_sha256,
        confirmation=None,
        confirmation_basis=None,
        profile=profile,
    )


# ---------------------------------------------------------------------------
# Public pure-function entrypoint
# ---------------------------------------------------------------------------


def verify_applicability(
    record: Mapping[str, Any],
    task: str,
    *,
    task_sha256: str | None = None,
    claims: Sequence[Mapping[str, Any]] = (),
    confirmation: Mapping[str, Any] | None = None,
    host_context: Mapping[str, Any] | None = None,
    profile: str = PROFILE_DETERMINISTIC_V2,
) -> ApplicabilityResult:
    """Pure deterministic Step B verifier for a single (record, task, claims) tuple.

    Under `deterministic_v2`, `confirmation` and `host_context` are ignored
    fail-closed (Stage 6 is explicitly deferred).
    """
    if profile not in VALID_VERIFIER_PROFILES:
        raise ValueError(
            f"Unsupported verifier profile {profile!r}; "
            f"expected one of {VALID_VERIFIER_PROFILES}"
        )
    if not isinstance(task, str):
        raise TypeError(f"task must be str, got {type(task).__name__}")
    if isinstance(claims, (str, bytes)) or not isinstance(claims, Sequence):
        raise TypeError("claims must be a sequence of claim mappings")

    # Explicitly unused in deterministic_v2 (Stage 6 deferred fail-closed).
    _ = confirmation
    _ = host_context

    actual_sha = compute_task_sha256(task)

    # ------------------------------------------------------------------
    # Stage 1 — Record & Lexicon Validation
    # ------------------------------------------------------------------
    compiled, stage1_err = _validate_stage1(record)
    if stage1_err is not None or compiled is None:
        verdict, reason = stage1_err if stage1_err is not None else (
            "unconfirmed",
            "invalid_schema",
        )
        return _terminal_result(
            verdict=verdict,
            primary_reason=reason,
            stage_reached=1,
            task_sha256=actual_sha,
            profile=profile,
        )

    # ------------------------------------------------------------------
    # Stage 2 — Input & Exact Witness Integrity
    # ------------------------------------------------------------------
    if task_sha256 is not None:
        if not isinstance(task_sha256, str) or task_sha256 != actual_sha:
            return _terminal_result(
                verdict="unconfirmed",
                primary_reason="witness_not_in_task",
                stage_reached=2,
                task_sha256=actual_sha,
                profile=profile,
            )

    if len(claims) == 0:
        return _terminal_result(
            verdict="unconfirmed",
            primary_reason="no_witness",
            stage_reached=2,
            task_sha256=actual_sha,
            profile=profile,
        )

    all_tokens = _tokenize_raw(task)
    clauses, contrast_tokens = _segment_clauses(task, all_tokens)
    record_id = str(record.get("id", "record"))

    # Per-claim working state (freshly allocated; caller inputs never mutated).
    rejected_by_idx: dict[int, ClaimReason] = {}
    valid_witnesses: dict[int, tuple[str, str, WitnessSpan, tuple[_Clause, ...]]] = {}

    for idx, raw_claim in enumerate(claims):
        if not isinstance(raw_claim, Mapping):
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=2,
                verdict="unconfirmed",
                claim_reason="witness_not_in_task",
            )
            continue

        action = raw_claim.get("action")
        target = raw_claim.get("target")
        if not isinstance(action, str) or not isinstance(target, str):
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=2,
                verdict="unconfirmed",
                claim_reason="witness_not_in_task",
                action=action if isinstance(action, str) else None,
                target=target if isinstance(target, str) else None,
            )
            continue

        w = raw_claim.get("witness")
        if w is None:
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=2,
                verdict="unconfirmed",
                claim_reason="no_witness",
                action=action,
                target=target,
            )
            continue

        if not isinstance(w, Mapping):
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=2,
                verdict="unconfirmed",
                claim_reason="witness_not_in_task",
                action=action,
                target=target,
            )
            continue

        w_text = w.get("text")
        w_start = w.get("start")
        w_end = w.get("end")
        if (
            not isinstance(w_text, str)
            or not _is_strict_int(w_start)
            or not _is_strict_int(w_end)
            or not (0 <= w_start < w_end <= len(task))
            or task[w_start:w_end] != w_text
        ):
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=2,
                verdict="unconfirmed",
                claim_reason="witness_not_in_task",
                action=action,
                target=target,
            )
            continue

        span = WitnessSpan(text=w_text, start=w_start, end=w_end)
        covered = tuple(
            c for c in clauses if c.start < span.end and span.start < c.end
        )
        valid_witnesses[idx] = (action, target, span, covered)

    # ------------------------------------------------------------------
    # Stage 3 — Ordered Derived Safety Gates (Per Claim)
    # ------------------------------------------------------------------
    stage3_readings: dict[int, _ClauseStage3Reading] = {}
    for idx, (action, target, _span, covered) in valid_witnesses.items():
        reading = _evaluate_covered_clauses_stage3(covered)
        stage3_readings[idx] = reading
        if reading.rejected and reading.verdict is not None and reading.reason is not None:
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=3,
                verdict=reading.verdict,
                claim_reason=reading.reason,
                action=action,
                target=target,
            )

    # ------------------------------------------------------------------
    # Stage 4 — Claim Consistency (Intra-Claim & Inter-Claim)
    # ------------------------------------------------------------------
    # Level 1: intra-claim hint vs derived values (only on claims surviving Stage 3).
    for idx, (action, target, _span, _covered) in valid_witnesses.items():
        if idx in rejected_by_idx:
            continue
        reading = stage3_readings[idx]
        raw_claim = claims[idx]
        hint_polarity = raw_claim.get("polarity")
        if hint_polarity is not None and hint_polarity != "affirmed":
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=4,
                verdict="unconfirmed",
                claim_reason="contradicting_claims",
                action=action,
                target=target,
            )
            continue
        hint_intent = raw_claim.get("intent")
        if (
            hint_intent is not None
            and hint_intent != "change_request"
            and hint_intent != reading.derived_intent
        ):
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=4,
                verdict="unconfirmed",
                claim_reason="contradicting_claims",
                action=action,
                target=target,
            )
            continue
        hint_scope = raw_claim.get("temporal_scope")
        if (
            hint_scope is not None
            and hint_scope != "current_task"
            and hint_scope != reading.derived_temporal_scope
        ):
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=4,
                verdict="unconfirmed",
                claim_reason="contradicting_claims",
                action=action,
                target=target,
            )

    # Level 2: inter-claim pairing on identical (action, target) using effective polarity.
    pair_effective: dict[tuple[str, str], list[tuple[int, str]]] = {}
    for idx, (action, target, _span, _covered) in valid_witnesses.items():
        reading = stage3_readings[idx]
        effective: str | None = None
        if reading.derived_polarity in ("negated", "prohibited"):
            effective = reading.derived_polarity
        elif reading.derived_polarity == "affirmed":
            hint_pol = claims[idx].get("polarity")
            if isinstance(hint_pol, str) and hint_pol in _ALLOWED_POLARITIES:
                effective = hint_pol
        if effective is not None:
            pair_effective.setdefault((action, target), []).append((idx, effective))

    for (action, target), members in pair_effective.items():
        has_aff = any(pol == "affirmed" for _, pol in members)
        has_neg = any(pol in ("negated", "prohibited") for _, pol in members)
        if has_aff and has_neg:
            for idx, _pol in members:
                if idx not in rejected_by_idx:
                    rejected_by_idx[idx] = ClaimReason(
                        claim_index=idx,
                        stage=4,
                        verdict="unconfirmed",
                        claim_reason="contradicting_claims",
                        action=action,
                        target=target,
                    )

    # ------------------------------------------------------------------
    # Stage 4b — Task-Text Contradiction Scan (whole task, per surviving claim)
    # ------------------------------------------------------------------
    any_clause_cancellation = any(
        _contains_any_phrase(c.tokens, _CANCELLATION_PHRASES)
        or _clause_is_targetless_anaphoric_negation(c)
        for c in clauses
    )

    for idx, (action, target, span, covered) in valid_witnesses.items():
        if idx in rejected_by_idx:
            continue
        covered_indices = {c.index for c in covered}
        action_forms = compiled.lexicon.actions.get(action, ())
        target_forms = compiled.lexicon.targets.get(target, ())

        # Precedence 1: 4b(a) Recognized contradiction in another clause.
        found_4ba = False
        if action_forms and target_forms:
            for c in clauses:
                if c.index in covered_indices:
                    continue
                if not _contains_any_phrase(c.tokens, _NEGATION_PHRASES):
                    continue
                a_matches = _match_phrases_leftmost_longest(c.tokens, action_forms)
                t_matches = _match_phrases_leftmost_longest(c.tokens, target_forms)
                if a_matches and t_matches:
                    if any(
                        am.end_tok <= tm.start_tok
                        for am in a_matches
                        for tm in t_matches
                    ):
                        found_4ba = True
                        break
        if found_4ba:
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=4,
                verdict="unconfirmed",
                claim_reason="contradicting_claims",
                action=action,
                target=target,
            )
            continue

        # Precedence 2: 4b(c) Unresolved cancellation or targetless anaphoric negation.
        if any_clause_cancellation:
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=4,
                verdict="unconfirmed",
                claim_reason="uncertain_intent",
                action=action,
                target=target,
            )
            continue

        # Precedence 3: 4b(b) Target-occurrence multiplicity & narrow E-09 exception.
        if target_forms:
            target_occs: list[tuple[int, _PhraseMatch]] = []
            for c in clauses:
                for m in _match_phrases_leftmost_longest(c.tokens, target_forms):
                    target_occs.append((c.index, m))
            k = len(target_occs)
            if k >= 2:
                rejected_by_idx[idx] = ClaimReason(
                    claim_index=idx,
                    stage=4,
                    verdict="unconfirmed",
                    claim_reason="uncertain_intent",
                    action=action,
                    target=target,
                )
                continue
            if k == 1:
                occ_clause_idx, occ_match = target_occs[0]
                inside_witness = (
                    span.start <= occ_match.raw_start and occ_match.raw_end <= span.end
                )
                if not inside_witness:
                    same_single_clause = (
                        len(covered) == 1 and occ_clause_idx == covered[0].index
                    )
                    if not same_single_clause:
                        rejected_by_idx[idx] = ClaimReason(
                            claim_index=idx,
                            stage=4,
                            verdict="unconfirmed",
                            claim_reason="uncertain_intent",
                            action=action,
                            target=target,
                        )
                        continue

    # ------------------------------------------------------------------
    # Stage 5 — Whole-Clause Construction Binding (5a before 5b)
    # ------------------------------------------------------------------
    bound_evidence: dict[int, TaskIntentEvidence] = {}
    for idx, (action, target, span, covered) in valid_witnesses.items():
        if idx in rejected_by_idx:
            continue

        # Sub-step 5a: Lexicon binding strictly inside witness using whole-task tokens.
        witness_tokens = tuple(
            t for t in all_tokens if span.start <= t.start and t.end <= span.end
        )
        action_forms = compiled.lexicon.actions.get(action, ())
        target_forms = compiled.lexicon.targets.get(target, ())

        action_matches = _match_phrases_leftmost_longest(witness_tokens, action_forms)
        target_matches = _match_phrases_leftmost_longest(witness_tokens, target_forms)

        if not action_matches or not target_matches:
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=5,
                verdict="unconfirmed",
                claim_reason="binding_failed",
                action=action,
                target=target,
            )
            continue

        # Sub-step 5b: Whole-clause syntactic construction check.
        # 1. Single-clause witness (no punctuation separator or contrast word in witness).
        has_punct_sep = any(ch in _CLAUSE_PUNCT_SEPARATORS for ch in span.text)
        has_contrast_sep = any(
            ct.start < span.end and span.start < ct.end for ct in contrast_tokens
        )
        if len(covered) != 1 or has_punct_sep or has_contrast_sep:
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=5,
                verdict="unconfirmed",
                claim_reason="unsupported_construction",
                action=action,
                target=target,
            )
            continue

        clause = covered[0]
        # 1b. Quoted text is not a supported construction (§2.3.2).
        if _clause_is_quoted_context(task, clause):
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=5,
                verdict="unconfirmed",
                claim_reason="unsupported_construction",
                action=action,
                target=target,
            )
            continue

        # Map witness matches to clause token indices by exact raw offset.
        act_m = action_matches[0]
        tgt_m = target_matches[0]
        tok_start_to_clause_idx = {t.start: ci for ci, t in enumerate(clause.tokens)}
        tok_end_to_clause_idx = {t.end: ci + 1 for ci, t in enumerate(clause.tokens)}
        if (
            act_m.raw_start not in tok_start_to_clause_idx
            or act_m.raw_end not in tok_end_to_clause_idx
            or tgt_m.raw_start not in tok_start_to_clause_idx
            or tgt_m.raw_end not in tok_end_to_clause_idx
        ):
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=5,
                verdict="unconfirmed",
                claim_reason="unsupported_construction",
                action=action,
                target=target,
            )
            continue

        act_c_start = tok_start_to_clause_idx[act_m.raw_start]
        act_c_end = tok_end_to_clause_idx[act_m.raw_end]
        tgt_c_start = tok_start_to_clause_idx[tgt_m.raw_start]

        # 2. Order: ACTION_FORM strictly precedes TARGET_FORM.
        if act_c_end > tgt_c_start:
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=5,
                verdict="unconfirmed",
                claim_reason="unsupported_construction",
                action=action,
                target=target,
            )
            continue

        # 3. Closed clause_prefix over ALL tokens before ACTION_FORM in the clause.
        prefix_norms = tuple(t.norm for t in clause.tokens[:act_c_start])
        if prefix_norms and prefix_norms not in _ALLOWED_LEAD_IN_PHRASES:
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=5,
                verdict="unconfirmed",
                claim_reason="unsupported_construction",
                action=action,
                target=target,
            )
            continue

        # 4. Bounded gap: 0..2 tokens from allowed function-word list.
        gap_tokens = clause.tokens[act_c_end:tgt_c_start]
        if len(gap_tokens) > 2 or any(
            t.norm not in _ALLOWED_GAP_WORDS for t in gap_tokens
        ):
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=5,
                verdict="unconfirmed",
                claim_reason="unsupported_construction",
                action=action,
                target=target,
            )
            continue

        # 5. No intervening lexicon form of a different action or target.
        other_phrases = tuple(
            (toks, form)
            for cat, eid, toks, form in compiled.lexicon.all_entries
            if not (
                (cat == "actions" and eid == action)
                or (cat == "targets" and eid == target)
            )
        )
        if gap_tokens and _match_phrases_leftmost_longest(gap_tokens, other_phrases):
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=5,
                verdict="unconfirmed",
                claim_reason="unsupported_construction",
                action=action,
                target=target,
            )
            continue

        bound_evidence[idx] = TaskIntentEvidence(
            source="deterministic_construction",
            action=action,
            target=target,
            polarity="affirmed",
            witness=span,
            action_form=act_m.form_text,
            target_form=tgt_m.form_text,
            lexicon_entry=f"{record_id}.lexicon",
            task_sha256=actual_sha,
        )

    # ------------------------------------------------------------------
    # Stage 6 — Explicitly deferred in deterministic_v2 (fail-closed)
    # ------------------------------------------------------------------
    # Stage 5a (binding_failed) and Stage 5b (unsupported_construction) remain
    # terminal. confirmation and host_context are ignored completely.

    # ------------------------------------------------------------------
    # Stage 7 — Rule Match & Deterministic Multi-Claim Aggregation
    # ------------------------------------------------------------------
    verified_candidates: list[tuple[int, int]] = []  # (matched_rule_idx, claim_idx)

    for idx, evidence in bound_evidence.items():
        reading = stage3_readings[idx]
        pair = (evidence.action, evidence.target)

        # 1. `any` pair match (atomic pair equality, lowest rule index).
        matched_rule_idx: int | None = None
        for r_idx, rule_pair in enumerate(compiled.any_pairs):
            if rule_pair == pair:
                matched_rule_idx = r_idx
                break
        if matched_rule_idx is None:
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=7,
                verdict="unconfirmed",
                claim_reason="rule_not_matched",
                action=evidence.action,
                target=evidence.target,
            )
            continue

        derived_fields = {
            "polarity": reading.derived_polarity,
            "intent": reading.derived_intent,
            "temporal_scope": reading.derived_temporal_scope,
        }

        # 2. `require` check against verifier-derived values.
        require_failed = False
        for field_name, expected_val in compiled.require.items():
            actual_val = derived_fields.get(field_name)
            if actual_val is None or actual_val == "unknown" or actual_val != expected_val:
                require_failed = True
                break
        if require_failed:
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=7,
                verdict="unconfirmed",
                claim_reason="scope_mismatch",
                action=evidence.action,
                target=evidence.target,
            )
            continue

        # 3. `excludes` check against verifier-derived values.
        excluded_reason: str | None = None
        for conj in compiled.excludes:
            if all(derived_fields.get(k) == v for k, v in conj.items()):
                excluded_reason = _map_exclude_reason(conj)
                break
        if excluded_reason is not None:
            rejected_by_idx[idx] = ClaimReason(
                claim_index=idx,
                stage=7,
                verdict="excluded",
                claim_reason=excluded_reason,
                action=evidence.action,
                target=evidence.target,
            )
            continue

        verified_candidates.append((matched_rule_idx, idx))

    rejected_ordered = tuple(
        rejected_by_idx[i] for i in sorted(rejected_by_idx.keys())
    )

    # Aggregation across claims (G7, order-invariant).
    if verified_candidates:
        verified_candidates.sort(key=lambda item: (item[0], item[1]))
        win_rule_idx, win_claim_idx = verified_candidates[0]
        return ApplicabilityResult(
            applicability_verdict="verified",
            primary_reason="ok",
            reasons=rejected_ordered,
            stage_reached=7,
            matched_rule=win_rule_idx,
            claim=_freeze_value(claims[win_claim_idx]),
            evidence=bound_evidence[win_claim_idx],
            task_sha256=actual_sha,
            confirmation=None,
            confirmation_basis="deterministic_witness",
            profile=profile,
        )

    set_verdict: Literal["excluded", "unconfirmed"] = (
        "excluded"
        if rejected_ordered and all(r.verdict == "excluded" for r in rejected_ordered)
        else "unconfirmed"
    )
    pool = [r for r in rejected_ordered if r.verdict == set_verdict]
    deciding = min(
        pool,
        key=lambda r: (
            -r.stage,
            _STAGE_REASON_PRIORITY.get(r.stage, {}).get(r.claim_reason, 999),
            r.claim_index,
        ),
    )
    return ApplicabilityResult(
        applicability_verdict=set_verdict,
        primary_reason=deciding.claim_reason,
        reasons=rejected_ordered,
        stage_reached=deciding.stage,
        matched_rule=None,
        claim=None,
        evidence=None,
        task_sha256=actual_sha,
        confirmation=None,
        confirmation_basis=None,
        profile=profile,
    )
