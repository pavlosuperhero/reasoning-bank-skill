"""Development ablation of trigger predicates on the frozen A1 control set (no holdout)."""
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from memory_core import MemoryIndex, WorktreeState
from trials.aider_p1_p2_eval import AIDER_ROOT, CASES_PATH, load_aider_records
from trials.candidate_predicates import CANDIDATES

CONTROL = Path(__file__).parent / "audit" / "control_set_a1.jsonl"
KW = dict(anchor_dominance=True, relative_cutoff=0.75)


def run() -> dict:
    records = load_aider_records(AIDER_ROOT, use_aliases=True)
    idx = MemoryIndex(records)
    ctrl = [json.loads(l) for l in CONTROL.read_text(encoding="utf-8").splitlines() if l.strip()]
    ep_ids = {r["id"] for r in records if r.get("type") == "episode"}
    out = {}
    for name, fn in CANDIDATES.items():
        rows, lat = [], []
        for c in ctrl:
            t0 = time.perf_counter()
            conf, hist = fn(records, c["task"], c["paths"], c["symbols"])
            mode = "historical_research" if hist else "current_evidence"
            res = idx.query(c["task"], paths=c["paths"], symbols=c["symbols"], mode=mode,
                            state=WorktreeState(confirmed_trigger_ids=conf), **KW)
            lat.append((time.perf_counter() - t0) * 1000)
            rid = c["episode_id"]
            applicable = rid in conf
            in_current = mode == "current_evidence" and rid in {r["id"] for r in res.selected}
            accessible = rid in ({r["id"] for r in res.selected} | {r["id"] for r, _ in res.historical})
            ctx = sum(MemoryIndex._estimate_chars(r) for r in res.selected)
            rows.append(dict(id=c["id"], group=c["group"], lang=c["lang"], episode=rid, mode=mode,
                             expected_applicable=c["trigger_applicable"], got_applicable=applicable,
                             expected_current=c["current_evidence_allowed"], got_current=in_current,
                             accessible=accessible, ctx_chars=ctx,
                             other_episodes_confirmed=sorted((conf & ep_ids) - {rid})))
        def cnt(f): return sum(1 for r in rows if f(r))
        out[name] = {
            "false_confirmations": cnt(lambda r: r["got_applicable"] and not r["expected_applicable"]),
            "false_abstentions": cnt(lambda r: not r["got_applicable"] and r["expected_applicable"]),
            "current_leakage": cnt(lambda r: r["got_current"] and not r["expected_current"]),
            "missed_current": cnt(lambda r: not r["got_current"] and r["expected_current"]),
            "by_lang": {L: {"false_confirmations": cnt(lambda r: r["lang"] == L and r["got_applicable"] and not r["expected_applicable"]),
                            "false_abstentions": cnt(lambda r: r["lang"] == L and not r["got_applicable"] and r["expected_applicable"])}
                        for L in ("en", "uk")},
            "ctx_chars_total": sum(r["ctx_chars"] for r in rows),
            "latency_ms_median": round(sorted(lat)[len(lat) // 2], 3),
            "rows": rows,
        }
    return out


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, ensure_ascii=False))
