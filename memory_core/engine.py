"""Indexed, deterministic memory retrieval and governance engine (stdlib-only).

Supports 100,000+ records via inverted retrieval indexes and O(1) store-wide
governance lookups (conflict_key, cannot_link, must_link, depends_on, source_path):

  1. Retrieval (structural-first + anchor dominance + relative cutoff; top-3 is a
     ceiling, never a quota).
  2. Per-record eligibility (fail-closed verification distinguishing verified,
     mismatch, and not_checked; separates stored lifecycle_status, per-checkout
     eligibility_result, and episode applicability_result; historical_before_state
     digests never mark historical episodes invalid).
  3. Dependency closure (store-wide acyclic hard `depends_on` propagation;
     `related_episodes` is navigation-only and never cascades).
  4. Store-wide compatibility (`conflict_key`, `cannot_link`, and atomic transitive
     `must_link` groups resolved across the entire store, independent of retrieval
     top-k, under a hard `max_records` and `max_chars` budget).
"""
from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field
import hashlib
import json
from pathlib import Path
import re
from typing import Iterable, Mapping, Sequence

from .applies_when import ApplicabilityResult, verify_applicability

VALID_RESPONSE_SCHEMAS = (1, 2)
HISTORICAL_EPISODE_STATUSES = frozenset({
    "historical_observation",
    "historical_failure",
    "historical_verified_repair",
})
VERIFIED_EPISODE_STATUSES = frozenset({
    "verified_offline",
    "verified_on_fixtures",
})
EPISODE_EPISTEMIC_ROLES: dict[str, str] = {
    "historical_observation": "observation_advice",
    "historical_failure": "failure_guardrail",
    "historical_verified_repair": "verified_repair_pattern",
    "verified_offline": "verified_episode_advice",
    "verified_on_fixtures": "verified_episode_advice",
}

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


def _valid_retrieval_path(path: object) -> bool:
    if not isinstance(path, str) or not path or "\0" in path:
        return False
    if "\\" in path or re.match(r"^[A-Za-z]:", path):
        return False
    return all(seg not in ("", ".", "..") for seg in path.split("/"))


def record_retrieval_paths(rec: dict) -> list[str]:
    """Optional exact repo-relative retrieval anchors, distinct from `sources` provenance."""
    raw = rec.get("retrieval_paths")
    if not isinstance(raw, list):
        return []
    return list(dict.fromkeys(p for p in raw if _valid_retrieval_path(p)))


@dataclass(frozen=True)
class RenameEvent:
    old_path: str
    new_path: str
    confirmed_unambiguous: bool
    same_content_hash: bool
    same_semantic_scope: bool


@dataclass
class WorktreeState:
    """Snapshot of source-file hashes, missing paths, renames, versions, and trigger evidence.

    Fail-closed contract:
    - If a record declares a source `sha256`, `provenance.*_sha256` (non-`before_*`),
      or `required_versions`, absence from `file_hashes` / `versions` is treated as
      `not_checked` -> `needs_verification` (never promoted to `current`).
    - For legacy trigger checks, if `confirmed_trigger_ids` is provided (not `None`), an episode not present in
      `confirmed_trigger_ids` is treated as `trigger_not_confirmed` -> `historical_only`
      + `hypothesis_only`.
    """

    file_hashes: dict[str, str] = field(default_factory=dict)
    changed_paths: set[str] = field(default_factory=set)
    missing_paths: set[str] = field(default_factory=set)
    renames: dict[str, RenameEvent] = field(default_factory=dict)
    versions: dict[str, str] = field(default_factory=dict)
    trigger_absent_ids: set[str] = field(default_factory=set)
    confirmed_trigger_ids: set[str] | None = None

    @classmethod
    def from_worktree(
        cls,
        repo_root: Path,
        records: Iterable[dict],
        *,
        versions: dict[str, str] | None = None,
        renames: dict[str, RenameEvent] | None = None,
        changed_paths: set[str] | None = None,
        trigger_absent_ids: set[str] | None = None,
        confirmed_trigger_ids: set[str] | None = None,
    ) -> "WorktreeState":
        """Inspect a real checkout on disk and compute live SHA-256 digests and missing paths."""
        root = Path(repo_root)
        rename_map = dict(renames or {})
        paths_to_check: set[str] = set()
        for rec in records:
            for p in record_source_paths(rec):
                paths_to_check.add(p)
                if p in rename_map:
                    paths_to_check.add(rename_map[p].new_path)
            prov = rec.get("provenance") or {}
            for pkey in ("artifact_path",):
                pp = prov.get(pkey)
                if pp:
                    paths_to_check.add(pp)
            if "coder_sha256" in prov:
                paths_to_check.add("aider/coders/base_coder.py")
            if "runner_sha256" in prov:
                paths_to_check.add("scripts/local_context_trial/run.py")

        file_hashes: dict[str, str] = {}
        missing_paths: set[str] = set()
        root_resolved = root.resolve()
        for rel in sorted(paths_to_check):
            target = root / rel
            try:
                target.resolve().relative_to(root_resolved)
            except ValueError:
                # Escapes the repo root (../, absolute path, symlink): never read it.
                missing_paths.add(rel)
                continue
            if target.is_file():
                file_hashes[rel] = hashlib.sha256(target.read_bytes()).hexdigest()
            elif rel not in rename_map:
                missing_paths.add(rel)

        return cls(
            file_hashes=file_hashes,
            changed_paths=set(changed_paths or ()),
            missing_paths=missing_paths,
            renames=rename_map,
            versions=dict(versions or {}),
            trigger_absent_ids=set(trigger_absent_ids or ()),
            confirmed_trigger_ids=set(confirmed_trigger_ids) if confirmed_trigger_ids is not None else None,
        )


@dataclass(frozen=True)
class EligibilityVerdict:
    record_id: str
    lifecycle_status: str
    eligibility_result: str  # current | needs_verification | historical_only | blocked | unconfirmed
    applicability_result: str | None  # applicable_advice | hypothesis_only | trigger_absent | None
    reason: str
    updated_paths: dict[str, str] = field(default_factory=dict)
    verification_status: str = "verified"  # verified | mismatch | not_checked


@dataclass(frozen=True)
class GovernanceResult:
    mode: str
    candidates: list[dict]
    selected: list[dict]
    historical: list[tuple[dict, EligibilityVerdict]]
    withheld: list[EligibilityVerdict]
    provenance_updates: dict[str, dict[str, str]]
    applicable_advice: list[tuple[dict, EligibilityVerdict]] = field(default_factory=list)
    used_records: int = 0
    used_chars: int = 0
    confirmation_basis_by_id: dict[str, str] = field(default_factory=dict)
    applicability_traces: dict[str, ApplicabilityResult] = field(default_factory=dict)
    retrieval_exclusions: list[dict] = field(default_factory=list)


@dataclass
class _QueryApplicability:
    task: str
    claims: Mapping[str, Sequence[Mapping]]
    task_sha256: str | None
    traces: dict[str, ApplicabilityResult] = field(default_factory=dict)
    confirmation_basis_by_id: dict[str, str] = field(default_factory=dict)

    def verify(self, record: dict) -> ApplicabilityResult:
        rid = record["id"]
        if rid not in self.traces:
            self.traces[rid] = verify_applicability(
                record, self.task, claims=self.claims.get(rid, ()), task_sha256=self.task_sha256
            )
        return self.traces[rid]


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
        # Retrieval anchors are a declared scope, not evidence: they feed candidate
        # generation and anchor hits only, never source freshness (by_source_path).
        self.paths_by_id[rid] = paths.union(record_retrieval_paths(rec)) if "retrieval_paths" in rec else paths
        for p in self.paths_by_id[rid]:
            self.by_path[p].add(rid)
        for p in paths:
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

        # Symmetric bidirectional must_link group membership
        for companion in rec.get("must_link", ()):
            if companion != rid:
                self.must_link_of[rid].add(companion)
                self.must_link_of[companion].add(rid)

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

    def _must_link_closure(self, rid: str) -> list[str]:
        """Return deterministic transitive closure of symmetric `must_link` companions.

        The anchor `rid` appears first, followed by all transitively linked IDs sorted
        for deterministic budget accounting and output order.
        """
        if rid not in self.must_link_of:
            return [rid]
        visited = {rid}
        queue: deque[str] = deque([rid])
        others: list[str] = []
        while queue:
            cur = queue.popleft()
            for comp in sorted(self.must_link_of.get(cur, ())):
                if comp not in visited:
                    visited.add(comp)
                    others.append(comp)
                    queue.append(comp)
        others.sort()
        return [rid, *others]

    @staticmethod
    def project_record(rec: dict) -> dict:
        """Compact projection injected into the agent; the full record stays behind `get(id)`."""
        body = rec.get("claim") or " ".join(
            str(rec.get(k, "")) for k in ("observation", "action", "verification_and_limits")
        )
        return {
            "id": rec["id"],
            "type": rec.get("type"),
            "status": rec.get("status"),
            "scope": rec.get("scope", ""),
            "text": body,
        }

    @staticmethod
    def project_record_v2(
        rec: dict,
        verdict: EligibilityVerdict,
        *,
        confirmation_basis: str | None = None,
    ) -> dict:
        """Structured schema-v2 projection separating Facts from Episodes and preserving provenance."""
        is_episode = rec.get("type") == "episode" or "trigger" in rec
        if not is_episode:
            return {
                "id": rec["id"],
                "type": "fact",
                "lifecycle_status": verdict.lifecycle_status,
                "eligibility_result": verdict.eligibility_result,
                "scope": rec.get("scope", ""),
                "claim": rec.get("claim", ""),
            }
        out: dict = {
            "id": rec["id"],
            "type": "episode",
            "lifecycle_status": verdict.lifecycle_status,
            "eligibility_result": verdict.eligibility_result,
            "applicability_result": verdict.applicability_result,
        }
        if confirmation_basis is not None:
            out["confirmation_basis"] = confirmation_basis
            out["epistemic_role"] = EPISODE_EPISTEMIC_ROLES[verdict.lifecycle_status]
        out["scope"] = rec.get("scope", "")
        out["observation"] = rec.get("observation", "")
        out["action"] = rec.get("action", "")
        out["verification_and_limits"] = rec.get("verification_and_limits", "")
        if isinstance(rec.get("counterexamples"), list) and rec["counterexamples"]:
            out["counterexamples"] = rec["counterexamples"]
        if isinstance(rec.get("failed_alternatives"), list) and rec["failed_alternatives"]:
            out["failed_alternatives"] = rec["failed_alternatives"]
        return out

    @staticmethod
    def _is_episode_record(rec: dict) -> bool:
        return rec.get("type") == "episode" or "trigger" in rec

    @classmethod
    def _is_admissible(cls, rec: dict, verdict: EligibilityVerdict, *, response_schema: int) -> bool:
        if response_schema == 1:
            return verdict.eligibility_result == "current"
        if cls._is_episode_record(rec):
            return (
                verdict.applicability_result == "applicable_advice"
                and verdict.eligibility_result in {"current", "historical_only"}
                and verdict.lifecycle_status in EPISODE_EPISTEMIC_ROLES
            )
        return verdict.eligibility_result == "current"

    @staticmethod
    def _estimate_chars(rec: dict) -> int:
        """Size of the serialized projection, i.e. what the agent actually receives."""
        return len(json.dumps(MemoryIndex.project_record(rec), ensure_ascii=False))

    def _evaluate_record_direct(
        self,
        rid: str,
        state: WorktreeState,
        *,
        require_trigger_confirmation: bool = False,
        response_schema: int = 1,
        applicability: _QueryApplicability | None = None,
    ) -> EligibilityVerdict:
        rec = self.by_id[rid]
        lifecycle = rec.get("status", "unknown")
        is_episode = rec.get("type") == "episode" or "trigger" in rec

        # Lifecycle gates
        if lifecycle in {"superseded", "invalid"} or rec.get("superseded_by"):
            return EligibilityVerdict(
                rid, lifecycle, "blocked", None, "superseded_or_invalid", verification_status="verified"
            )
        if not is_episode and lifecycle in {"candidate", "unconfirmed"}:
            return EligibilityVerdict(
                rid, lifecycle, "unconfirmed", None, "unconfirmed_candidate", verification_status="not_checked"
            )
        if not is_episode and lifecycle != "active":
            return EligibilityVerdict(
                rid,
                lifecycle,
                "unconfirmed",
                None,
                f"unfamiliar_status:{lifecycle}",
                verification_status="not_checked",
            )

        # Explicit worker/coordinator revalidation flag (fail closed)
        if rec.get("needs_verification_flag"):
            return EligibilityVerdict(
                rid,
                lifecycle,
                "needs_verification",
                "hypothesis_only" if is_episode else None,
                "flagged_needs_verification",
                verification_status="not_checked",
            )

        # Version constraints (fail closed when required version is not checked!)
        for tool, req_ver in (rec.get("required_versions") or {}).items():
            cur_ver = state.versions.get(tool)
            if cur_ver is None:
                return EligibilityVerdict(
                    rid,
                    lifecycle,
                    "needs_verification",
                    "hypothesis_only" if is_episode else None,
                    f"version_not_checked:{tool}(required={req_ver})",
                    verification_status="not_checked",
                )
            if cur_ver != req_ver:
                return EligibilityVerdict(
                    rid,
                    lifecycle,
                    "needs_verification",
                    "trigger_absent" if is_episode else None,
                    f"version_mismatch:{tool}({cur_ver}!={req_ver})",
                    verification_status="mismatch",
                )

        # Source presence, 3-tier rename policy, and fail-closed SHA-256 freshness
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
                        verification_status="mismatch",
                    )
            if path in state.missing_paths:
                return EligibilityVerdict(
                    rid,
                    lifecycle,
                    "blocked",
                    "trigger_absent" if is_episode else None,
                    f"missing_source:{path}",
                    verification_status="mismatch",
                )
            if path in state.changed_paths:
                return EligibilityVerdict(
                    rid,
                    lifecycle,
                    "needs_verification",
                    "hypothesis_only" if is_episode else None,
                    f"source_changed:{path}",
                    verification_status="mismatch",
                )
            expected_sha = src.get("sha256")
            if expected_sha:
                if path not in state.file_hashes:
                    return EligibilityVerdict(
                        rid,
                        lifecycle,
                        "needs_verification",
                        "hypothesis_only" if is_episode else None,
                        f"digest_not_checked:{path}",
                        verification_status="not_checked",
                    )
                if state.file_hashes[path] != expected_sha:
                    return EligibilityVerdict(
                        rid,
                        lifecycle,
                        "needs_verification",
                        "hypothesis_only" if is_episode else None,
                        f"digest_mismatch:{path}",
                        verification_status="mismatch",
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
            if rel:
                if rel in state.changed_paths:
                    return EligibilityVerdict(
                        rid,
                        lifecycle,
                        "needs_verification",
                        "hypothesis_only" if is_episode else None,
                        f"provenance_digest_drifted:{rel}",
                        verification_status="mismatch",
                    )
                if rel not in state.file_hashes:
                    return EligibilityVerdict(
                        rid,
                        lifecycle,
                        "needs_verification",
                        "hypothesis_only" if is_episode else None,
                        f"provenance_digest_not_checked:{rel}",
                        verification_status="not_checked",
                    )
                if state.file_hashes[rel] != expected_sha:
                    return EligibilityVerdict(
                        rid,
                        lifecycle,
                        "needs_verification",
                        "hypothesis_only" if is_episode else None,
                        f"provenance_digest_drifted:{rel}",
                        verification_status="mismatch",
                    )

        if is_episode:
            # Permanent invariant: episode historical observation is always preserved; applicability is separate.
            if rid in state.trigger_absent_ids:
                return EligibilityVerdict(
                    rid,
                    lifecycle,
                    "historical_only",
                    "trigger_absent",
                    "trigger_absent",
                    updated_paths,
                    verification_status="verified",
                )
            if lifecycle == "unresolved":
                return EligibilityVerdict(
                    rid,
                    lifecycle,
                    "historical_only",
                    "hypothesis_only",
                    "unresolved_episode",
                    updated_paths,
                    verification_status="not_checked",
                )
            # Fail-closed trigger evidence check: always mandatory in response_schema=2
            # regardless of require_trigger_confirmation, so an unconfirmed episode can never
            # enter applicable_advice or be labeled caller_asserted.
            needs_trigger_proof = (
                response_schema == 2
                or require_trigger_confirmation
                or bool(rec.get("require_trigger_confirmation"))
                or state.confirmed_trigger_ids is not None
            )
            if response_schema == 2 and "applies_when" in rec:
                trace = applicability.verify(rec) if applicability is not None else None
                if trace is None or trace.applicability_verdict != "verified":
                    excluded = trace is not None and trace.applicability_verdict == "excluded"
                    return EligibilityVerdict(
                        rid, lifecycle, "historical_only",
                        "trigger_absent" if excluded else "hypothesis_only",
                        trace.primary_reason if trace else "no_witness", updated_paths,
                        verification_status="verified" if excluded else "not_checked",
                    )
                applicability.confirmation_basis_by_id[rid] = "deterministic_witness"
            elif needs_trigger_proof and (
                state.confirmed_trigger_ids is None or rid not in state.confirmed_trigger_ids
            ):
                return EligibilityVerdict(
                    rid,
                    lifecycle,
                    "historical_only",
                    "hypothesis_only",
                    "trigger_not_confirmed",
                    updated_paths,
                    verification_status="not_checked",
                )
            elif applicability is not None:
                applicability.confirmation_basis_by_id[rid] = "caller_asserted"
            if response_schema == 2:
                if lifecycle in HISTORICAL_EPISODE_STATUSES:
                    return EligibilityVerdict(
                        rid,
                        lifecycle,
                        "historical_only",
                        "applicable_advice",
                        "verified_applicable",
                        updated_paths,
                        verification_status="verified",
                    )
                if lifecycle in VERIFIED_EPISODE_STATUSES:
                    return EligibilityVerdict(
                        rid,
                        lifecycle,
                        "current",
                        "applicable_advice",
                        "verified_applicable",
                        updated_paths,
                        verification_status="verified",
                    )
                return EligibilityVerdict(
                    rid,
                    lifecycle,
                    "unconfirmed",
                    "hypothesis_only",
                    f"unfamiliar_status:{lifecycle}",
                    updated_paths,
                    verification_status="not_checked",
                )
            return EligibilityVerdict(
                rid,
                lifecycle,
                "current",
                "applicable_advice",
                "verified_applicable",
                updated_paths,
                verification_status="verified",
            )

        return EligibilityVerdict(
            rid, lifecycle, "current", None, "verified_current", updated_paths, verification_status="verified"
        )

    def propagate_source_changes(self, state: WorktreeState) -> dict[str, EligibilityVerdict]:
        """Compute O(|affected|) blast radius of changed/missing/renamed sources across hard `depends_on`."""
        changed_files = set(state.changed_paths) | set(state.missing_paths) | set(state.renames)
        seed_ids: set[str] = set()
        for path in changed_files:
            seed_ids |= self.by_source_path.get(path, set())

        # Include only records whose recorded digest actually mismatches state.file_hashes
        for path, live_sha in state.file_hashes.items():
            for rid in self.by_source_path.get(path, ()):
                rec = self.by_id[rid]
                for src in rec.get("sources", ()):
                    if isinstance(src, dict) and src.get("path") == path:
                        exp = src.get("sha256")
                        if exp and exp != live_sha:
                            seed_ids.add(rid)
                prov = rec.get("provenance") or {}
                if prov.get("artifact_path") == path and prov.get("artifact_sha256") not in (None, live_sha):
                    seed_ids.add(rid)

        verdicts: dict[str, EligibilityVerdict] = {}
        queue: deque[str] = deque()
        for rid in sorted(seed_ids):
            v = self._evaluate_record_direct(rid, state)
            verdicts[rid] = v
            if v.eligibility_result != "current":
                queue.append(rid)

        # Cascade strictly along declared hard `depends_on` edges (NEVER `related_episodes`)
        while queue:
            upstream = queue.popleft()
            up_v = verdicts[upstream]
            for dep_rid in self.dependents_of.get(upstream, ()):
                if dep_rid in verdicts:
                    continue
                rec = self.by_id[dep_rid]
                verdicts[dep_rid] = EligibilityVerdict(
                    dep_rid,
                    rec.get("status", "unknown"),
                    "needs_verification",
                    None,
                    f"dependency_cascade:{upstream}({up_v.eligibility_result})",
                    verification_status="mismatch",
                )
                queue.append(dep_rid)

        return verdicts

    def _check_node_governance(
        self,
        rid: str,
        state: WorktreeState,
        node_cache: dict[str, EligibilityVerdict],
        dep_stack: set[str],
        *,
        require_trigger_confirmation: bool = False,
        response_schema: int = 1,
        applicability: _QueryApplicability | None = None,
    ) -> EligibilityVerdict:
        """Check direct eligibility, hard `depends_on`, store-wide `conflict_key`, and `cannot_link`."""
        if rid in node_cache:
            return node_cache[rid]
        if rid in dep_stack:
            rec = self.by_id.get(rid, {})
            return EligibilityVerdict(
                rid,
                rec.get("status", "unknown"),
                "needs_verification",
                None,
                "dependency_cycle",
                verification_status="mismatch",
            )

        rec = self.by_id[rid]
        direct = self._evaluate_record_direct(
            rid,
            state,
            require_trigger_confirmation=require_trigger_confirmation,
            response_schema=response_schema,
            applicability=applicability,
        )
        if not self._is_admissible(rec, direct, response_schema=response_schema):
            node_cache[rid] = direct
            return direct

        dep_stack.add(rid)
        try:
            # 1. Hard `depends_on` closure (store-wide, acyclic)
            is_ep = self._is_episode_record(rec)
            for dep_id in self.depends_on.get(rid, ()):
                if dep_id not in self.by_id:
                    v = EligibilityVerdict(
                        rid,
                        direct.lifecycle_status,
                        "needs_verification",
                        None,
                        f"missing_dependency:{dep_id}",
                        verification_status="mismatch",
                    )
                    node_cache[rid] = v
                    return v
                dep_v = self._check_node_governance(
                    dep_id,
                    state,
                    node_cache,
                    dep_stack,
                    require_trigger_confirmation=require_trigger_confirmation,
                    response_schema=response_schema,
                    applicability=applicability,
                )
                dep_rec = self.by_id[dep_id]
                # A Fact's hard `depends_on` strictly requires `eligibility_result == "current"`
                # (a historical_* Episode stays `historical_only` and cannot ground a current Fact).
                dep_ok = (
                    self._is_admissible(dep_rec, dep_v, response_schema=response_schema)
                    if (response_schema == 2 and is_ep)
                    else (dep_v.eligibility_result == "current")
                )
                if not dep_ok:
                    v = EligibilityVerdict(
                        rid,
                        direct.lifecycle_status,
                        "needs_verification",
                        None,
                        f"dependency_ungrounded:{dep_id}({dep_v.eligibility_result})",
                        verification_status=dep_v.verification_status,
                    )
                    node_cache[rid] = v
                    return v

            # 2. Store-wide `conflict_key` lookup (independent of retrieval top-k!)
            ck = rec.get("conflict_key")
            if ck:
                my_val = rec.get("conflict_value")
                for partner_id in self.by_conflict_key.get(ck, ()):
                    if partner_id == rid:
                        continue
                    partner_rec = self.by_id[partner_id]
                    if partner_rec.get("conflict_value") == my_val:
                        continue
                    partner_direct = self._evaluate_record_direct(
                        partner_id,
                        state,
                        require_trigger_confirmation=require_trigger_confirmation,
                        response_schema=response_schema,
                        applicability=applicability,
                    )
                    if self._is_admissible(partner_rec, partner_direct, response_schema=response_schema):
                        v = EligibilityVerdict(
                            rid,
                            direct.lifecycle_status,
                            "blocked",
                            None,
                            f"store_wide_conflict_key:{ck}(partner={partner_id})",
                            verification_status="mismatch",
                        )
                        node_cache[rid] = v
                        return v

            # 3. Store-wide `cannot_link` lookup (independent of retrieval top-k!)
            for partner_id in self.cannot_link_of.get(rid, ()):
                if partner_id not in self.by_id:
                    continue
                partner_rec = self.by_id[partner_id]
                partner_direct = self._evaluate_record_direct(
                    partner_id,
                    state,
                    require_trigger_confirmation=require_trigger_confirmation,
                    response_schema=response_schema,
                    applicability=applicability,
                )
                if self._is_admissible(partner_rec, partner_direct, response_schema=response_schema):
                    v = EligibilityVerdict(
                        rid,
                        direct.lifecycle_status,
                        "blocked",
                        None,
                        f"store_wide_cannot_link:{partner_id}",
                        verification_status="mismatch",
                    )
                    node_cache[rid] = v
                    return v

            node_cache[rid] = direct
            return direct
        finally:
            dep_stack.discard(rid)

    def _check_store_wide_governance(
        self,
        rid: str,
        state: WorktreeState,
        group_cache: dict[str, EligibilityVerdict],
        node_cache: dict[str, EligibilityVerdict],
        *,
        require_trigger_confirmation: bool = False,
        response_schema: int = 1,
        applicability: _QueryApplicability | None = None,
    ) -> EligibilityVerdict:
        """Evaluate node governance AND atomic transitive `must_link` group completeness."""
        if rid in group_cache:
            return group_cache[rid]

        rec = self.by_id[rid]
        node_v = self._check_node_governance(
            rid,
            state,
            node_cache,
            set(),
            require_trigger_confirmation=require_trigger_confirmation,
            response_schema=response_schema,
            applicability=applicability,
        )
        if not self._is_admissible(rec, node_v, response_schema=response_schema):
            group_cache[rid] = node_v
            return node_v

        # 4. Store-wide transitive `must_link` group completeness (supports mutual links safely!)
        closure = self._must_link_closure(rid)
        if len(closure) > 1:
            for comp_id in closure:
                if comp_id == rid:
                    continue
                if comp_id not in self.by_id:
                    v = EligibilityVerdict(
                        rid,
                        node_v.lifecycle_status,
                        "blocked",
                        None,
                        f"missing_must_link:{comp_id}",
                        verification_status="mismatch",
                    )
                    group_cache[rid] = v
                    return v
                comp_v = self._check_node_governance(
                    comp_id,
                    state,
                    node_cache,
                    set(),
                    require_trigger_confirmation=require_trigger_confirmation,
                    response_schema=response_schema,
                    applicability=applicability,
                )
                if not self._is_admissible(self.by_id[comp_id], comp_v, response_schema=response_schema):
                    v = EligibilityVerdict(
                        rid,
                        node_v.lifecycle_status,
                        "blocked",
                        None,
                        f"incomplete_must_link:{comp_id}({comp_v.eligibility_result})",
                        verification_status=comp_v.verification_status,
                    )
                    group_cache[rid] = v
                    return v

        group_cache[rid] = node_v
        return node_v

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
        require_trigger_confirmation: bool = True,
        response_schema: int = 1,
        applicability_claims: Mapping[str, Sequence[Mapping]] | None = None,
        task_sha256: str | None = None,
    ) -> GovernanceResult:
        """Retrieve bounded candidates using inverted indexes and govern them store-wide.

        Modes:
        - `current_evidence` (default): only active actionable records enter `selected`
          (and `applicable_advice` in schema 2); all historical/hypothesis/superseded/
          stale/conflicting/over-budget items go to `withheld`.
        - `historical_research`: keeps actionable context separate AND additionally
          surfaces `historical_only` / `hypothesis_only` / `superseded` items in
          `historical` with explicit EligibilityVerdict labels.

        Response schemas:
        - `1` (frozen v1 default): unchanged v1 `selected` + `historical` behavior.
        - `2` (`CONTRACT_cli_response_v2.md`): Fact-only `selected`, separated
          `applicable_advice` (Episodes preserving `historical_only` for `historical_*`),
          and a single global `(max_records, max_chars)` budget across
          `selected + applicable_advice + historical` (two-pass priority).
        """
        if mode not in {"current_evidence", "historical_research"}:
            raise ValueError(f"Unsupported read mode: {mode!r}")
        if response_schema not in VALID_RESPONSE_SCHEMAS:
            raise ValueError(f"Unsupported response_schema: {response_schema!r}")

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
        best_comp_by_kind: dict[bool, float] = {}
        for _, _, _, comp, rid in scored:
            is_ep = self._is_episode_record(self.by_id[rid])
            if is_ep not in best_comp_by_kind or comp > best_comp_by_kind[is_ep]:
                best_comp_by_kind[is_ep] = comp

        filtered: list[str] = []
        retrieval_exclusions: list[dict] = []
        kind_counts = {False: 0, True: 0}
        seen_resolved_for_cap: set[str] = set()
        for p_hits, s_hits, overlap, comp, rid in scored:
            is_ep = self._is_episode_record(self.by_id[rid])
            if anchor_dominance:
                if has_strong_anchor and p_hits == 0 and s_hits == 0:
                    retrieval_exclusions.append({
                        "record_id": rid,
                        "stage": "retrieval",
                        "reason": "anchor_dominance",
                        "p_hits": p_hits,
                        "s_hits": s_hits,
                        "overlap": overlap,
                        "score": comp,
                    })
                    continue
                if best_s > 0 and s_hits == 0 and p_hits == 0:
                    retrieval_exclusions.append({
                        "record_id": rid,
                        "stage": "retrieval",
                        "reason": "anchor_dominance",
                        "p_hits": p_hits,
                        "s_hits": s_hits,
                        "overlap": overlap,
                        "score": comp,
                    })
                    continue
                kind_best = best_comp_by_kind.get(is_ep, best_comp)
                exact_path_qualified = p_hits > 0 and (overlap >= 2 or s_hits > 0)
                if not exact_path_qualified and comp < relative_cutoff * kind_best:
                    retrieval_exclusions.append({
                        "record_id": rid,
                        "stage": "retrieval",
                        "reason": "relative_cutoff",
                        "p_hits": p_hits,
                        "s_hits": s_hits,
                        "overlap": overlap,
                        "score": comp,
                    })
                    continue
            if mode == "current_evidence":
                resolved_id = self._resolve_successor(rid)
                if resolved_id in seen_resolved_for_cap:
                    continue
                resolved_is_ep = self._is_episode_record(self.by_id[resolved_id])
                if kind_counts[resolved_is_ep] >= 6:
                    retrieval_exclusions.append({
                        "record_id": rid,
                        "stage": "retrieval",
                        "reason": "candidate_cap",
                        "p_hits": p_hits,
                        "s_hits": s_hits,
                        "overlap": overlap,
                        "score": comp,
                    })
                    continue
                seen_resolved_for_cap.add(resolved_id)
                kind_counts[resolved_is_ep] += 1
            else:
                if kind_counts[is_ep] >= 6:
                    retrieval_exclusions.append({
                        "record_id": rid,
                        "stage": "retrieval",
                        "reason": "candidate_cap",
                        "p_hits": p_hits,
                        "s_hits": s_hits,
                        "overlap": overlap,
                        "score": comp,
                    })
                    continue
                kind_counts[is_ep] += 1
            filtered.append(rid)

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
        group_cache: dict[str, EligibilityVerdict] = {}
        node_cache: dict[str, EligibilityVerdict] = {}
        selected: list[dict] = []
        applicable_advice: list[tuple[dict, EligibilityVerdict]] = []
        selected_ids: set[str] = set()
        historical: list[tuple[dict, EligibilityVerdict]] = []
        withheld: list[EligibilityVerdict] = []
        provenance_updates: dict[str, dict[str, str]] = {}

        if response_schema == 2:
            applicability = _QueryApplicability(task, applicability_claims or {}, task_sha256)
            used_records = 0
            used_chars = 0
            non_admissible: list[tuple[dict, EligibilityVerdict]] = []

            # Pass 1: actionable context (verified Facts -> selected, confirmed Episodes -> applicable_advice)
            for rec in shortlist:
                rid = rec["id"]
                if rid in selected_ids:
                    continue
                v = self._check_store_wide_governance(
                    rid,
                    worktree,
                    group_cache,
                    node_cache,
                    require_trigger_confirmation=require_trigger_confirmation,
                    response_schema=2,
                    applicability=applicability,
                )
                if v.updated_paths:
                    provenance_updates[rid] = v.updated_paths
                if self._is_admissible(rec, v, response_schema=2):
                    group_ids = self._must_link_closure(rid)
                    to_add = [self.by_id[mid] for mid in group_ids if mid not in selected_ids]
                    group_chars = 0
                    for item in to_add:
                        mid = item["id"]
                        mv = node_cache[mid]
                        basis = applicability.confirmation_basis_by_id.get(mid)
                        proj = self.project_record_v2(item, mv, confirmation_basis=basis)
                        group_chars += len(json.dumps(proj, ensure_ascii=False))
                    if used_records + len(to_add) <= max_records and used_chars + group_chars <= max_chars:
                        for item in to_add:
                            mid = item["id"]
                            mv = node_cache[mid]
                            if self._is_episode_record(item):
                                applicable_advice.append((item, mv))
                            else:
                                selected.append(item)
                            selected_ids.add(mid)
                            if mv.updated_paths:
                                provenance_updates[mid] = mv.updated_paths
                        used_records += len(to_add)
                        used_chars += group_chars
                    else:
                        withheld.append(
                            EligibilityVerdict(
                                rid,
                                v.lifecycle_status,
                                "blocked",
                                None,
                                f"budget_exceeded:group_size={len(to_add)},chars={group_chars},"
                                f"remaining_chars={max(max_chars - used_chars, 0)},max_records={max_records}",
                                verification_status="verified",
                            )
                        )
                else:
                    non_admissible.append((rec, v))

            # Pass 2: unconfirmed/superseded history strictly from remaining global budget (historical_research only)
            for rec, v in non_admissible:
                if mode == "historical_research" and (
                    v.eligibility_result == "historical_only"
                    or v.reason == "superseded_or_invalid"
                ):
                    entry = {
                        "record": self.project_record_v2(rec, v),
                        "verdict": asdict(v),
                    }
                    entry_chars = len(json.dumps(entry, ensure_ascii=False))
                    if used_records + 1 <= max_records and used_chars + entry_chars <= max_chars:
                        historical.append((rec, v))
                        used_records += 1
                        used_chars += entry_chars
                withheld.append(v)

            return GovernanceResult(
                mode=mode,
                candidates=shortlist,
                selected=selected,
                historical=historical,
                withheld=withheld,
                provenance_updates=provenance_updates,
                applicable_advice=applicable_advice,
                confirmation_basis_by_id=applicability.confirmation_basis_by_id,
                applicability_traces=applicability.traces,
                used_records=used_records,
                used_chars=used_chars,
                retrieval_exclusions=retrieval_exclusions,
            )

        char_used = 0
        hist_chars = 0

        for rec in shortlist:
            rid = rec["id"]
            if rid in selected_ids:
                continue
            v = self._check_store_wide_governance(
                rid,
                worktree,
                group_cache,
                node_cache,
                require_trigger_confirmation=require_trigger_confirmation,
                response_schema=1,
            )
            if v.updated_paths:
                provenance_updates[rid] = v.updated_paths
            if v.eligibility_result == "current":
                # Atomic transitive must_link group inclusion under hard max_records & max_chars budget
                group_ids = self._must_link_closure(rid)
                to_add = [self.by_id[mid] for mid in group_ids if mid not in selected_ids]
                group_chars = sum(self._estimate_chars(item) for item in to_add)
                if len(selected) + len(to_add) <= max_records and char_used + group_chars <= max_chars:
                    for item in to_add:
                        mid = item["id"]
                        selected.append(item)
                        selected_ids.add(mid)
                        mv = node_cache.get(mid)
                        if mv and mv.updated_paths:
                            provenance_updates[mid] = mv.updated_paths
                    char_used += group_chars
                else:
                    withheld.append(
                        EligibilityVerdict(
                            rid,
                            v.lifecycle_status,
                            "blocked",
                            None,
                            f"budget_exceeded:group_size={len(to_add)},chars={group_chars},"
                            f"remaining_chars={max(max_chars - char_used, 0)},max_records={max_records}",
                            verification_status="verified",
                        )
                    )
            elif mode == "historical_research" and (
                v.eligibility_result == "historical_only"
                or v.reason == "superseded_or_invalid"
            ):
                est = self._estimate_chars(rec)
                if len(historical) < max_records and hist_chars + est <= max_chars:
                    historical.append((rec, v))
                    hist_chars += est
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
            retrieval_exclusions=retrieval_exclusions,
        )
