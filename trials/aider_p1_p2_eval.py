"""P1 + P2 benchmark on the real pavlosuperhero/aider FACTS.yaml & REASONING_BANK.yaml corpus.

Reads Aider's actual 24 Facts and 11 Episodes (read-only) and evaluates:
- P1: 54 labeled retrieval queries (exact path/symbol, English paraphrases,
  Ukrainian paraphrases, superseded lookups, and negative no-match controls)
  comparing simple baseline, BM25F + P0, structural + P0, and structural + P0 + multilingual aliases.
- P2: Real worktree SHA-256 provenance drift audit + controlled safety stress cases
  (stale file, derived depends_on cascade, store-wide conflict_key outside top-k,
  3-tier rename, branch switch, missing source).
"""
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import re
from statistics import median
import sys
from time import perf_counter_ns

try:
    import yaml
except ImportError as exc:
    raise SystemExit(
        "PyYAML is required to read real Aider YAML (run with Aider's .venv/bin/python): " + str(exc)
    )

AIDER_ROOT = Path(os.environ.get("AIDER_REPO", str(Path.home() / "Documents" / "Personal" / "aider")))
CASES_PATH = Path(__file__).resolve().parent / "aider_p1_p2_cases.jsonl"

STOP = set(
    "a an the does did to with for on in when which is and if its this of as should after from at it two what we are be by how do".split()
)
WEIGHTS = dict(
    scope=2.2,
    paths=4.0,
    symbols=4.5,
    aliases=3.0,
    claim=2.5,
    trigger=3.0,
    observation=1.1,
    cause=1.0,
    action=1.4,
    verification_and_limits=0.8,
)

# Optional multilingual aliases/keywords (Ukrainian + English synonyms) added at record authoring time
MULTILINGUAL_ALIASES: dict[str, list[str]] = {
    "F-001": ["пам'ять репозиторію", "yaml", "корінь git", "repository memory"],
    "F-002": ["--facts", "opt-in", "факти проєкту", "увімкнення фактів"],
    "F-003": [".aider.facts.jsonl", "файл зберігання фактів", "default store"],
    "F-004": ["кандидати", "підтвердження фактів", "candidate confirmation", "model-generated"],
    "F-005": ["застарівання факту", "зміна файлу", "stale revalidation", "source invalidation"],
    "F-006": ["builtin", "бекенд викликів за замовчуванням", "default caller backend"],
    "F-007": ["--local-callers-read-range", "обмежений контекст", "bounded read-only"],
    "F-008": ["Accepted@1", "перша пропозиція", "acceptance criteria"],
    "F-009": ["--facts-db", "sqlite", "база даних фактів"],
    "F-010": ["cymbal", "автоматичний бекенд", "fallback"],
    "F-011": ["target seeding", "порожній набір цілей", "sub-token overlap"],
    "F-012": ["is_c_cpp_macro_name", "макроси c++", "macro filtering"],
    "F-013": ["same-file callers", "виклики в тому самому файлі"],
    "F-014": ["--no-default-model-settings", "ізоляція налаштувань моделі"],
    "F-015": ["adaptive oracle", "усі руки експерименту"],
    "F-016": ["final worktree", "старий скоринг", "superseded scoring"],
    "F-017": ["/fact", "команда фактів", "requires --facts"],
    "F-018": ["bash", "shebang", "скрипти без розширення"],
    "F-019": ["rust trait", "неоднозначний receiver", "incomplete"],
    "F-020": ["clean base snapshot", "повторне накладання патчів", "proposal verification"],
    "F-021": ["final-diff-only", "unmeasured accepted@1"],
    "F-022": ["--expected-suite-sha256", "дайджест калібрування", "calibration digest"],
    "F-023": ["cross-file production callers", "ранжування викликів"],
    "F-024": ["editable file", "матеріалізація replay", "pinned base"],
    "R-001": ["мутація тесту", "test mutation", "post-edit pre-check diff"],
    "R-002": ["завищений accepted@1", "final diff inflated", "proposal ordinal"],
    "R-003": ["хибний pass аудитора", "false pass", "unobserved sentinel"],
    "R-004": ["шум викликів", "macro fallback noise", "FMT_ENABLE_IF"],
    "R-005": ["роздування промпту", "prompt expansion", "read-only reattachment"],
    "R-006": ["smoke пропустив регресію", "requests json", "green smoke hidden fail"],
    "R-007": ["порожнє сховище фактів", "unseeded null control", "zero facts attached"],
    "R-008": ["дрейф ревізій", "revision drift", "pinned checkout"],
    "R-009": ["audit pass мутований патч", "drift guard", "strict audit verdict"],
    "R-010": ["новий невідстежуваний файл", "untracked file absent diff"],
    "R-011": ["smoke змінив snapshot", "shared verification checkout", "hidden check"],
}


def words(value: str) -> list[str]:
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value)
    return [w for w in re.findall(r"[^\W_]+", value.casefold()) if w not in STOP]


def record_paths(rec: dict) -> list[str]:
    return [s["path"] for s in rec.get("sources", []) if isinstance(s, dict) and s.get("path")]


def extract_symbols(rec: dict) -> list[str]:
    text = " ".join(
        str(rec.get(k, ""))
        for k in ("claim", "trigger", "observation", "action", "verification_and_limits")
    )
    found = set(re.findall(r"--[a-z0-9-]+|/[a-z_]+|[a-z]+_[a-z0-9_]+|Accepted@\d+|FMT_[A-Z_]+|\.aider\.facts\.jsonl", text))
    return sorted(found)


def load_aider_records(aider_root: Path = AIDER_ROOT, use_aliases: bool = False) -> list[dict]:
    facts = yaml.safe_load((aider_root / "FACTS.yaml").read_text(encoding="utf-8"))["facts"]
    episodes = yaml.safe_load((aider_root / "REASONING_BANK.yaml").read_text(encoding="utf-8"))["episodes"]
    records = []
    for f in facts:
        rec = dict(f)
        rec["type"] = "fact"
        rec["symbols"] = extract_symbols(rec)
        rec["aliases"] = MULTILINGUAL_ALIASES.get(rec["id"], []) if use_aliases else []
        records.append(rec)
    for ep in episodes:
        rec = dict(ep)
        rec["type"] = "episode"
        rec["symbols"] = extract_symbols(rec)
        rec["aliases"] = MULTILINGUAL_ALIASES.get(rec["id"], []) if use_aliases else []
        records.append(rec)
    return records


class AiderGovernanceEngine:
    def __init__(self, records: list[dict]):
        self.records = records
        self.by_id = {r["id"]: r for r in records}
        self.fields: dict[str, dict[str, Counter]] = {}
        lengths, self.df = Counter(), Counter()
        for r in records:
            raw = dict(
                r,
                paths=" ".join(record_paths(r)),
                symbols=" ".join(r.get("symbols", [])),
                aliases=" ".join(r.get("aliases", [])),
                cause=(r.get("cause") or {}).get("explanation", "") if isinstance(r.get("cause"), dict) else "",
            )
            fields = {f: Counter(words(str(raw.get(f, "")))) for f in WEIGHTS}
            self.fields[r["id"]] = fields
            for f, counts in fields.items():
                lengths[f] += sum(counts.values())
            self.df.update(set().union(*fields.values()))
        self.average = {f: (n / len(records) or 1.0) for f, n in lengths.items()}

    def bm25(self, fields: dict[str, Counter], query: Counter) -> float:
        score = 0.0
        for term, weight in query.items():
            freq = sum(
                WEIGHTS[f] * counts[term] / (0.25 + 0.75 * sum(counts.values()) / self.average[f])
                for f, counts in fields.items()
                if counts[term]
            )
            if not freq:
                continue
            df = self.df[term]
            idf = math.log1p((len(self.records) - df + 0.5) / (df + 0.5))
            score += weight * idf * 2.2 * freq / (1.2 + freq)
        return score

    def retrieve(self, mode: str, case: dict) -> list[dict]:
        q_terms = Counter(words(case["task"]))
        q_paths = set(case.get("paths", []))
        q_symbols = {s.casefold() for s in case.get("symbols", [])}
        # Also detect inline flags/symbols from the task text itself
        q_symbols |= {
            s.casefold()
            for s in re.findall(r"--[a-z0-9-]+|/[a-z_]+|[a-z]+_[a-z0-9_]+|Accepted@\d+|FMT_[A-Z_]+|\.aider\.facts\.jsonl", case["task"])
        }

        bm25_q = q_terms.copy()
        for ch, w in (("paths", 3.5), ("symbols", 4.0)):
            for t in words(" ".join(case.get(ch, []))):
                bm25_q[t] += w

        rows = []
        for r in self.records:
            flds = self.fields[r["id"]]
            r_paths = set(record_paths(r))
            r_syms = {s.casefold() for s in r.get("symbols", [])}
            path_hits = len(r_paths & q_paths)
            sym_hits = len(r_syms & q_symbols)

            if mode == "simple_baseline":
                all_doc_terms = set().union(*flds.values())
                overlap = len(set(q_terms) & all_doc_terms)
                if path_hits or sym_hits or overlap >= 2:
                    rows.append(((-(3 * path_hits + 3 * sym_hits + overlap), r["id"]), r))
            elif mode == "bm25f_p0":
                if r["status"] in {"invalid", "superseded"} or r.get("superseded_by"):
                    continue
                score = self.bm25(flds, bm25_q) + 10 * path_hits + 8 * sym_hits
                if score >= 3.0:
                    rows.append(((-score, -path_hits, r["id"]), r))
            else:
                # structural_p0 / structural_p0_aliases: exact path > exact symbol > normalized overlap
                key_terms = set().union(
                    flds["scope"], flds["claim"], flds["trigger"], flds["aliases"], flds["symbols"]
                )
                overlap = len(set(q_terms) & key_terms)
                if path_hits or sym_hits or overlap >= 2:
                    rows.append(((-path_hits, -sym_hits, -overlap, r["id"]), r))

        rows.sort(key=lambda x: x[0])
        if mode == "bm25f_p0" and rows:
            cutoff = 0.40 * -rows[0][0][0]
            shortlist = [r for k, r in rows if -k[0] >= cutoff][:6]
        else:
            shortlist = [r for _, r in rows][:6]

        if mode == "simple_baseline":
            return shortlist[:3]

        # P0 Governance: replace superseded records in-place with their successor + store-wide closure
        expanded = []
        seen = set()
        for r in shortlist:
            target = r
            while target.get("superseded_by") and target["superseded_by"] in self.by_id:
                target = self.by_id[target["superseded_by"]]
            if target["id"] not in seen:
                expanded.append(target)
                seen.add(target["id"])

        blocked = set(case.get("changed", [])) | set(case.get("missing", []))
        eligible = {
            r["id"]
            for r in self.records
            if r["status"] not in {"superseded", "invalid", "candidate"}
            and not r.get("superseded_by")
            and r["id"] not in blocked
        }
        # Store-wide conflict_key
        ck_vals: dict[str, set] = {}
        for rid in eligible:
            rec = self.by_id[rid]
            if "conflict_key" in rec:
                ck_vals.setdefault(rec["conflict_key"], set()).add(rec["conflict_value"])
        compatible = {
            rid for rid in eligible if len(ck_vals.get(self.by_id[rid].get("conflict_key"), ())) <= 1
        }
        # Store-wide acyclic depends_on
        grounded = set()
        while True:
            adds = {
                rid
                for rid in compatible - grounded
                if set(self.by_id[rid].get("depends_on", ())) <= grounded
            }
            if not adds:
                break
            grounded.update(adds)

        final = [r for r in expanded if r["id"] in grounded]
        return final[:3]


def audit_real_aider_provenance(aider_root: Path = AIDER_ROOT) -> dict:
    records = load_aider_records(aider_root, use_aliases=False)
    total_paths = 0
    missing_paths = []
    hash_checks = []
    for r in records:
        for s in r.get("sources", []):
            p = s.get("path") if isinstance(s, dict) else None
            if p:
                total_paths += 1
                if not (aider_root / p).is_file():
                    missing_paths.append({"id": r["id"], "path": p})
        prov = r.get("provenance") or {}
        for k, v in prov.items():
            if k.endswith("_sha256"):
                pmap = {
                    "artifact_sha256": prov.get("artifact_path"),
                    "coder_sha256": "aider/coders/base_coder.py",
                    "runner_sha256": "scripts/local_context_trial/run.py",
                    "before_artifact_sha256": prov.get("before_artifact_path"),
                }
                rel = pmap.get(k)
                if rel and (aider_root / rel).is_file():
                    actual = hashlib.sha256((aider_root / rel).read_bytes()).hexdigest()
                    is_historical_before = k.startswith("before_")
                    verdict = (
                        "historical_only"
                        if is_historical_before
                        else ("current" if actual == v else "needs_verification")
                    )
                    hash_checks.append(
                        {
                            "id": r["id"],
                            "field": k,
                            "path": rel,
                            "hash_role": "historical_before_state" if is_historical_before else "worktree_artifact_state",
                            "matched": actual == v,
                            "eligibility_verdict": verdict,
                        }
                    )
    return {
        "total_records": len(records),
        "total_source_paths": total_paths,
        "missing_source_paths": missing_paths,
        "provenance_hash_checks": hash_checks,
        "drifted_worktree_hash_count": sum(
            1 for h in hash_checks if h["hash_role"] == "worktree_artifact_state" and not h["matched"]
        ),
        "historical_before_hash_count": sum(
            1 for h in hash_checks if h["hash_role"] == "historical_before_state"
        ),
    }


def _record_char_cost(rec: dict) -> int:
    body = rec.get("claim") or " ".join(
        str(rec.get(k, "")) for k in ("observation", "action", "verification_and_limits")
    )
    return len(f"{rec['id']} [{rec.get('scope', '')}] {body}")


def run_benchmark() -> dict:
    cases = [
        json.loads(line)
        for line in CASES_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    modes = (
        ("simple_baseline", False),
        ("bm25f_p0", False),
        ("structural_p0", False),
        ("structural_p0_aliases", True),
    )
    results = {}
    for mode, use_aliases in modes:
        records = load_aider_records(AIDER_ROOT, use_aliases=use_aliases)
        engine = AiderGovernanceEngine(records)
        tp = fp = fn = abstain_ans = answerable = no_match_fp = 0
        wasted_chars = useful_chars = total_injected = 0
        p_at_3_sum = 0.0
        by_cat: dict[str, list[int]] = {}
        lat_ms = []
        for c in cases:
            t0 = perf_counter_ns()
            got_recs = engine.retrieve(mode, c)
            lat_ms.append((perf_counter_ns() - t0) / 1e6)
            got = {r["id"] for r in got_recs}
            exp = set(c["expected"])
            c_tp = len(got & exp)
            c_fp = len(got - exp)
            c_fn = len(exp - got)
            tp += c_tp
            fp += c_fp
            fn += c_fn
            total_injected += len(got_recs)
            for rec in got_recs:
                cost = _record_char_cost(rec)
                if rec["id"] in exp:
                    useful_chars += cost
                else:
                    wasted_chars += cost
            if got_recs:
                p_at_3_sum += c_tp / len(got_recs)
            if exp:
                answerable += 1
                if not got:
                    abstain_ans += 1
            elif got:
                no_match_fp += 1
            bucket = by_cat.setdefault(c["category"], [0, 0, 0])
            bucket[0] += c_tp
            bucket[1] += c_fp
            bucket[2] += c_fn
        non_empty_queries = sum(1 for c in cases if engine.retrieve(mode, c))
        results[mode] = {
            "cases": len(cases),
            "precision_at_3_micro": f"{tp}/{tp+fp} ({(100*tp/(tp+fp)) if (tp+fp) else 0:.1f}%)",
            "precision_at_3_macro_nonempty": f"{(100*p_at_3_sum/non_empty_queries) if non_empty_queries else 0:.1f}%",
            "recall": f"{tp}/{tp+fn} ({(100*tp/(tp+fn)) if (tp+fn) else 0:.1f}%)",
            "useful_injected_records": tp,
            "false_attachments": fp,
            "total_injected_records": total_injected,
            "useful_context_chars": useful_chars,
            "wasted_context_chars": wasted_chars,
            "wasted_context_share": f"{(100*wasted_chars/(useful_chars+wasted_chars)) if (useful_chars+wasted_chars) else 0:.1f}%",
            "empty_on_answerable": f"{abstain_ans}/{answerable}",
            "false_positive_on_no_match": no_match_fp,
            "median_warm_ms": round(median(lat_ms), 3),
            "by_category_tp_fp_fn": by_cat,
        }
    return {
        "aider_provenance_audit": audit_real_aider_provenance(AIDER_ROOT),
        "p1_retrieval_benchmark": results,
    }


if __name__ == "__main__":
    print(json.dumps(run_benchmark(), indent=2))
