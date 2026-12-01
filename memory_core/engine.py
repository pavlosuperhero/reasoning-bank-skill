"""Indexed, deterministic memory retrieval and governance engine (stdlib-only).

Supports 100,000+ records via inverted retrieval indexes and O(1) store-wide
governance lookups (conflict_key, cannot_link, must_link, depends_on, source_path):

  1. Retrieval (structural-first + anchor dominance + relative cutoff; top-3 is a
     ceiling, never a quota).
  2. Per-record eligibility (separates stored lifecycle_status, per-checkout
     eligibility_result, and episode applicability_result; historical_before_state
     digests never mark historical episodes invalid).
  3. Dependency closure (store-wide acyclic hard `depends_on` propagation;
     `related_episodes` is navigation-only and never cascades).
  4. Store-wide compatibility (`conflict_key`, `cannot_link`, complete `must_link`
     resolved across the entire store, independent of retrieval top-k).
"""
from collections import defaultdict, deque
from dataclasses import dataclass, field
import re
from typing import Iterable

STOP_WORDS = frozenset(
    "a an the does did to with for on in when which is and if its this of as should after from at it two what we are be by how do".split()
)
SYMBOL_RE = re.compile(
    r"--[a-z0-9-]+|/[a-z_]+|[a-z]+_[a-z0-9_]+|Accepted@\d+|FMT_[A-Z_]+|\.aider\.facts\.jsonl"
)
CAMEL_RE = re.compile(r"([a-z0-9])([A-Z])")
TOKEN_RE = re.compile(r"[^\W_]+")


def tokenize(text: str) -> list[str]:
    if not text:
        return []
    split = CAMEL_RE.sub(r"\1 \2", text)
    return [w for w in TOKEN_RE.findall(split.casefold()) if w not in STOP_WORDS]


def record_source_paths(rec: dict) -> list[str]:
    return [
        s["path"]
        for s in rec.get("sources", ())
        if isinstance(s, dict) and s.get("path")
    ]


@dataclass(frozen=True)
class RenameEvent:
    old_path: str
    new_path: str
    confirmed_unambiguous: bool
    same_content_hash: bool
    same_semantic_scope: bool


@dataclass
class WorktreeState:
    """Snapshot of source-file hashes, missing paths, renames, versions, and absent triggers."""

    file_hashes: dict[str, str] = field(default_factory=dict)
    changed_paths: set[str] = field(default_factory=set)
    missing_paths: set[str] = field(default_factory=set)
    renames: dict[str, RenameEvent] = field(default_factory=dict)
    versions: dict[str, str] = field(default_factory=dict)
    trigger_absent_ids: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class EligibilityVerdict:
    record_id: str
    lifecycle_status: str
    eligibility_result: str  # current | needs_verification | historical_only | blocked | unconfirmed
    applicability_result: str | None  # applicable_advice | hypothesis_only | trigger_absent | None
    reason: str
    updated_paths: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class GovernanceResult:
    mode: str
    candidates: list[dict]
    selected: list[dict]
    historical: list[tuple[dict, EligibilityVerdict]]
    withheld: list[EligibilityVerdict]
    provenance_updates: dict[str, dict[str, str]]


class MemoryIndex:
    """Inverted + graph-indexed deterministic memory store (pure Python stdlib)."""

    def __init__(self, records: Iterable[dict]):
        self.by_id: dict[str, dict] = {}
        self.by_path: dict[str, set[str]] = defaultdict(set)
        self.by_symbol: dict[str, set[str]] = defaultdict(set)
        self.by_token: dict[str, set[str]] = defaultdict(set)
        self.key_tokens_by_id: dict[str, frozenset[str]] = {}
        self.paths_by_id: dict[str, frozenset[str]] = {}
        self.symbols_by_id: dict[str, frozenset[str]] = {}

        # O(1) store-wide governance indexes
        self.by_conflict_key: dict[str, set[str]] = defaultdict(set)
        self.cannot_link_of: dict[str, set[str]] = defaultdict(set)
        self.must_link_of: dict[str, set[str]] = defaultdict(set)
        self.depends_on: dict[str, set[str]] = defaultdict(set)
        self.dependents_of: dict[str, set[str]] = defaultdict(set)
        self.by_source_path: dict[str, set[str]] = defaultdict(set)

        for rec in records:
            self._add_record(rec)

    def _add_record(self, rec: dict) -> None:
        rid = rec["id"]
        self.by_id[rid] = rec

        paths = frozenset(record_source_paths(rec))
        self.paths_by_id[rid] = paths
        for p in paths:
            self.by_path[p].add(rid)
            self.by_source_path[p].add(rid)

        # Also track provenance artifact paths for source-change lookups
        prov = rec.get("provenance") or {}
        for pkey in ("artifact_path", "before_artifact_path"):
            pp = prov.get(pkey)
            if pp:
                self.by_source_path[pp].add(rid)

        syms = {s.casefold() for s in rec.get("symbols", ())}
        text_for_syms = " ".join(
            str(rec.get(k, ""))
            for k in ("claim", "trigger", "observation", "action")
        )
        syms |= {s.casefold() for s in SYMBOL_RE.findall(text_for_syms)}
        frozen_syms = frozenset(syms)
        self.symbols_by_id[rid] = frozen_syms
        for sym in frozen_syms:
            self.by_symbol[sym].add(rid)

        key_text = " ".join(
            [
                str(rec.get("scope", "")),
                str(rec.get("claim", "")),
                str(rec.get("trigger", "")),
                " ".join(rec.get("aliases", ())),
                " ".join(rec.get("keywords", ())),
                " ".join(rec.get("symbols", ())),
            ]
        )
        toks = frozenset(tokenize(key_text))
        self.key_tokens_by_id[rid] = toks
        for tok in toks:
            self.by_token[tok].add(rid)

        if "conflict_key" in rec and rec["conflict_key"]:
            self.by_conflict_key[rec["conflict_key"]].add(rid)

        for partner in rec.get("cannot_link", ()):
            self.cannot_link_of[rid].add(partner)
            self.cannot_link_of[partner].add(rid)

        for companion in rec.get("must_link", ()):
            self.must_link_of[rid].add(companion)

        # Only explicit hard `depends_on` forms invalidation edges (`related_episodes` never cascades!)
        for dep in rec.get("depends_on", ()):
            self.depends_on[rid].add(dep)
            self.dependents_of[dep].add(rid)

    def _resolve_successor(self, rid: str) -> str:
        seen = {rid}
        cur = rid
        while True:
            rec = self.by_id.get(cur)
            if not rec:
                return cur
            succ = rec.get("superseded_by")
            if not succ or succ not in self.by_id or succ in seen:
                return cur
            seen.add(succ)
            cur = succ

    def _evaluate_record_direct(self, rid: str, state: WorktreeState) -> EligibilityVerdict:
        rec = self.by_id[rid]
        lifecycle = rec.get("status", "unknown")
        is_episode = rec.get("type") == "episode" or "trigger" in rec

        # Lifecycle gates
        if lifecycle in {"superseded", "invalid"} or rec.get("superseded_by"):
            return EligibilityVerdict(
                rid, lifecycle, "blocked", None, "superseded_or_invalid"
            )
        if not is_episode and lifecycle in {"candidate", "unconfirmed"}:
            return EligibilityVerdict(
                rid, lifecycle, "unconfirmed", None, "unconfirmed_candidate"
            )
        if not is_episode and lifecycle != "active":
            return EligibilityVerdict(
                rid, lifecycle, "unconfirmed", None, f"unfamiliar_status:{lifecycle}"
            )

        # Explicit worker/coordinator revalidation flag (fail closed)
        if rec.get("needs_verification_flag"):
            return EligibilityVerdict(
                rid,
                lifecycle,
                "needs_verification",
                "hypothesis_only" if is_episode else None,
                "flagged_needs_verification",
            )

        # Version constraints
        for tool, req_ver in (rec.get("required_versions") or {}).items():
            cur_ver = state.versions.get(tool)
            if cur_ver is not None and cur_ver != req_ver:
                return EligibilityVerdict(
                    rid,
                    lifecycle,
                    "needs_verification",
                    "trigger_absent" if is_episode else None,
                    f"version_mismatch:{tool}({cur_ver}!={req_ver})",
                )

        # Source presence, 3-tier rename policy, and SHA-256 worktree freshness
        updated_paths: dict[str, str] = {}
        for src in rec.get("sources", ()):
            if not isinstance(src, dict) or not src.get("path"):
                continue
            path = src["path"]
            if path in state.renames:
                ev = state.renames[path]
                if ev.confirmed_unambiguous and ev.same_content_hash and ev.same_semantic_scope:
                    updated_paths[path] = ev.new_path
                    path = ev.new_path
                else:
                    return EligibilityVerdict(
                        rid,
                        lifecycle,
                        "needs_verification",
                        "hypothesis_only" if is_episode else None,
                        f"rename_requires_revalidation:{path}->{ev.new_path}",
                    )
            if path in state.missing_paths:
                return EligibilityVerdict(
                    rid,
                    lifecycle,
                    "blocked",
                    "trigger_absent" if is_episode else None,
                    f"missing_source:{path}",
                )
            if path in state.changed_paths:
                return EligibilityVerdict(
                    rid,
                    lifecycle,
                    "needs_verification",
                    "hypothesis_only" if is_episode else None,
                    f"source_changed:{path}",
                )
            expected_sha = src.get("sha256")
            if expected_sha and path in state.file_hashes and state.file_hashes[path] != expected_sha:
                return EligibilityVerdict(
                    rid,
                    lifecycle,
                    "needs_verification",
                    "hypothesis_only" if is_episode else None,
                    f"digest_mismatch:{path}",
                )

        # Provenance digests on episodes: distinguish historical before_* digests from worktree digests!
        prov = rec.get("provenance") or {}
        for k, expected_sha in prov.items():
            if not k.endswith("_sha256"):
                continue
            if k.startswith("before_"):
                # Permanent invariant: historical before-repair digest is historical_only, never invalidates!
                continue
            pmap = {
                "artifact_sha256": prov.get("artifact_path"),
                "coder_sha256": "aider/coders/base_coder.py",
                "runner_sha256": "scripts/local_context_trial/run.py",
            }
            rel = pmap.get(k)
            if rel and (
                rel in state.changed_paths
                or (rel in state.file_hashes and state.file_hashes[rel] != expected_sha)
            ):
                return EligibilityVerdict(
                    rid,
                    lifecycle,
                    "needs_verification",
                    "hypothesis_only" if is_episode else None,
                    f"provenance_digest_drifted:{rel}",
                )

        if is_episode:
            # Permanent invariant: episode historical observation is always preserved; applicability is separate.
            if rid in state.trigger_absent_ids:
                return EligibilityVerdict(
                    rid, lifecycle, "historical_only", "trigger_absent", "trigger_absent", updated_paths
                )
            if lifecycle == "unresolved":
                return EligibilityVerdict(
                    rid, lifecycle, "historical_only", "hypothesis_only", "unresolved_episode", updated_paths
                )
            return EligibilityVerdict(
                rid, lifecycle, "current", "applicable_advice", "verified_applicable", updated_paths
            )

        return EligibilityVerdict(rid, lifecycle, "current", None, "verified_current", updated_paths)

    def propagate_source_changes(self, state: WorktreeState) -> dict[str, EligibilityVerdict]:
        """Compute O(|affected|) blast radius of changed/missing/renamed sources across hard `depends_on`."""
        affected_roots: set[str] = set()
        for p in state.changed_paths | state.missing_paths | set(state.renames):
            affected_roots |= self.by_source_path.get(p, set())
        for p, h in state.file_hashes.items():
            for rid in self.by_source_path.get(p, ()):
                rec = self.by_id[rid]
                for s in rec.get("sources", ()):
                    if isinstance(s, dict) and s.get("path") == p and s.get("sha256") and s["sha256"] != h:
                        affected_roots.add(rid)
                prov = rec.get("provenance") or {}
                for k, v in prov.items():
                    if k.endswith("_sha256") and not k.startswith("before_") and v != h:
                        affected_roots.add(rid)

        verdicts: dict[str, EligibilityVerdict] = {}
        queue: deque[str] = deque()

        for rid in affected_roots:
            v = self._evaluate_record_direct(rid, state)
            verdicts[rid] = v
            if v.eligibility_result in {"needs_verification", "blocked", "unconfirmed"}:
                queue.append(rid)

        while queue:
            src_id = queue.popleft()
            for dep_id in self.dependents_of.get(src_id, ()):
                if dep_id in verdicts and verdicts[dep_id].eligibility_result != "current":
                    continue
                rec = self.by_id[dep_id]
                verdicts[dep_id] = EligibilityVerdict(
                    dep_id,
                    rec.get("status", "unknown"),
                    "needs_verification",
                    None,
                    f"cascaded_from:{src_id}",
                )
                queue.append(dep_id)
        return verdicts

    def _check_store_wide_governance(
        self, rid: str, state: WorktreeState, cache: dict[str, EligibilityVerdict], stack: set[str]
    ) -> EligibilityVerdict:
        """Evaluate record + transitive acyclic depends_on + store-wide conflict_key/cannot_link/must_link."""
        if rid in cache:
            return cache[rid]
        if rid in stack:
            rec = self.by_id[rid]
            return EligibilityVerdict(
                rid, rec.get("status", "unknown"), "needs_verification", None, "cyclic_depends_on"
            )

        direct = self._evaluate_record_direct(rid, state)
        if direct.eligibility_result != "current":
            cache[rid] = direct
            return direct

        stack.add(rid)
        try:
            # 1. Acyclic hard `depends_on` closure across entire store
            for dep_id in self.depends_on.get(rid, ()):
                if dep_id not in self.by_id:
                    v = EligibilityVerdict(
                        rid, direct.lifecycle_status, "needs_verification", None, f"missing_dependency:{dep_id}"
                    )
                    cache[rid] = v
                    return v
                dep_v = self._check_store_wide_governance(dep_id, state, cache, stack)
                if dep_v.eligibility_result != "current":
                    v = EligibilityVerdict(
                        rid,
                        direct.lifecycle_status,
                        "needs_verification",
                        None,
                        f"dependency_ungrounded:{dep_id}({dep_v.eligibility_result})",
                    )
                    cache[rid] = v
                    return v

            # 2. Store-wide `conflict_key` lookup (independent of retrieval top-k!)
            rec = self.by_id[rid]
            ck = rec.get("conflict_key")
            if ck:
                my_val = rec.get("conflict_value")
                for partner_id in self.by_conflict_key.get(ck, ()):
                    if partner_id == rid:
                        continue
                    partner_rec = self.by_id[partner_id]
                    if partner_rec.get("conflict_value") == my_val:
                        continue
                    partner_direct = self._evaluate_record_direct(partner_id, state)
                    if partner_direct.eligibility_result == "current":
                        v = EligibilityVerdict(
                            rid,
                            direct.lifecycle_status,
                            "blocked",
                            None,
                            f"store_wide_conflict_key:{ck}(partner={partner_id})",
                        )
                        cache[rid] = v
                        return v

            # 3. Store-wide `cannot_link` lookup (independent of retrieval top-k!)
            for partner_id in self.cannot_link_of.get(rid, ()):
                if partner_id not in self.by_id:
                    continue
                partner_direct = self._evaluate_record_direct(partner_id, state)
                if partner_direct.eligibility_result == "current":
                    v = EligibilityVerdict(
                        rid,
                        direct.lifecycle_status,
                        "blocked",
                        None,
                        f"store_wide_cannot_link:{partner_id}",
                    )
                    cache[rid] = v
                    return v

            # 4. Store-wide complete `must_link` lookup
            for comp_id in self.must_link_of.get(rid, ()):
                if comp_id not in self.by_id:
                    v = EligibilityVerdict(
                        rid, direct.lifecycle_status, "blocked", None, f"missing_must_link:{comp_id}"
                    )
                    cache[rid] = v
                    return v
                comp_v = self._check_store_wide_governance(comp_id, state, cache, stack)
                if comp_v.eligibility_result != "current":
                    v = EligibilityVerdict(
                        rid,
                        direct.lifecycle_status,
                        "blocked",
                        None,
                        f"incomplete_must_link:{comp_id}({comp_v.eligibility_result})",
                    )
                    cache[rid] = v
                    return v

            cache[rid] = direct
            return direct
        finally:
            stack.discard(rid)

    def query(
        self,
        task: str,
        *,
        paths: Iterable[str] = (),
        symbols: Iterable[str] = (),
        state: WorktreeState | None = None,
        mode: str = "current_evidence",
        max_records: int = 3,
        max_chars: int = 1800,
        anchor_dominance: bool = True,
        relative_cutoff: float = 0.60,
        max_token_df_ratio: float = 0.50,
    ) -> GovernanceResult:
        """Retrieve bounded candidates using inverted indexes and govern them store-wide.

        Modes:
        - `current_evidence` (default): only `current` records enter `selected`; all
          historical/hypothesis/superseded/stale/conflicting items go to `withheld`.
        - `historical_research`: keeps `selected` strictly for `current` records AND
          additionally surfaces `historical_only` / `hypothesis_only` / `superseded`
          items in `historical` with their explicit EligibilityVerdict labels (never
          silently mixed into current truth).
        """
        if mode not in {"current_evidence", "historical_research"}:
            raise ValueError(f"Unsupported read mode: {mode!r}")

        worktree = state or WorktreeState()
        q_paths = set(paths)
        q_syms = {s.casefold() for s in symbols} | {s.casefold() for s in SYMBOL_RE.findall(task)}
        q_tokens = set(tokenize(task))

        # Candidate generation strictly via inverted posting lists (sub-linear in N!)
        candidate_ids: set[str] = set()
        for p in q_paths:
            candidate_ids |= self.by_path.get(p, set())
        for sym in q_syms:
            candidate_ids |= self.by_symbol.get(sym, set())

        # Token posting lists (skip ubiquitous tokens > max_token_df_ratio when store is large)
        n_docs = max(len(self.by_id), 1)
        token_hits: dict[str, int] = defaultdict(int)
        for tok in q_tokens:
            posting = self.by_token.get(tok)
            if not posting:
                continue
            if n_docs >= 50 and (len(posting) / n_docs) > max_token_df_ratio:
                continue
            for rid in posting:
                token_hits[rid] += 1
        for rid, cnt in token_hits.items():
            if cnt >= 2:
                candidate_ids.add(rid)

        if not candidate_ids:
            return GovernanceResult(
                mode=mode, candidates=[], selected=[], historical=[], withheld=[], provenance_updates={}
            )

        scored = []
        for rid in candidate_ids:
            p_hits = len(self.paths_by_id[rid] & q_paths)
            s_hits = len(self.symbols_by_id[rid] & q_syms)
            overlap = token_hits.get(rid) or len(self.key_tokens_by_id[rid] & q_tokens)
            if not (p_hits or s_hits or overlap >= 2):
                continue
            composite = 10.0 * p_hits + 8.0 * s_hits + 1.5 * overlap
            scored.append((p_hits, s_hits, overlap, composite, rid))

        if not scored:
            return GovernanceResult(
                mode=mode, candidates=[], selected=[], historical=[], withheld=[], provenance_updates={}
            )

        scored.sort(key=lambda t: (-t[0], -t[1], -t[2], t[4]))

        # Anchor dominance + relative cutoff: top-3 is a CEILING, never a fill quota!
        best_p, best_s, _, best_comp, _ = scored[0]
        has_strong_anchor = (best_p > 0) or (best_s > 0)
        filtered = []
        for p_hits, s_hits, overlap, comp, rid in scored:
            if anchor_dominance:
                if has_strong_anchor and p_hits == 0 and s_hits == 0:
                    continue
                if best_s > 0 and s_hits == 0 and p_hits == 0:
                    continue
                if comp < relative_cutoff * best_comp:
                    continue
            filtered.append(rid)
            if len(filtered) >= 6:
                break

        # In current_evidence mode, replace superseded records in-place with accepted successor;
        # in historical_research mode, retain BOTH the historical superseded record and its successor.
        shortlist: list[dict] = []
        seen: set[str] = set()
        for rid in filtered:
            if mode == "historical_research" and rid not in seen:
                shortlist.append(self.by_id[rid])
                seen.add(rid)
            resolved = self._resolve_successor(rid)
            if resolved not in seen:
                shortlist.append(self.by_id[resolved])
                seen.add(resolved)

        # Store-wide governance evaluation (O(1) per constraint, independent of top-k!)
        verdict_cache: dict[str, EligibilityVerdict] = {}
        selected: list[dict] = []
        historical: list[tuple[dict, EligibilityVerdict]] = []
        withheld: list[EligibilityVerdict] = []
        provenance_updates: dict[str, dict[str, str]] = {}
        char_used = 0

        for rec in shortlist:
            rid = rec["id"]
            v = self._check_store_wide_governance(rid, worktree, verdict_cache, set())
            if v.updated_paths:
                provenance_updates[rid] = v.updated_paths
            if v.eligibility_result == "current":
                body = rec.get("claim") or " ".join(
                    str(rec.get(k, "")) for k in ("observation", "action", "verification_and_limits")
                )
                est_chars = len(f"{rid} [{rec.get('scope', '')}] {body}")
                if len(selected) < max_records and (char_used + est_chars <= max_chars or not selected):
                    selected.append(rec)
                    char_used += est_chars
            elif mode == "historical_research" and (
                v.eligibility_result == "historical_only"
                or v.reason == "superseded_or_invalid"
            ):
                if len(historical) < max_records:
                    historical.append((rec, v))
                withheld.append(v)
            else:
                withheld.append(v)

        return GovernanceResult(
            mode=mode,
            candidates=shortlist,
            selected=selected,
            historical=historical,
            withheld=withheld,
            provenance_updates=provenance_updates,
        )
