"""P1-P5 benchmark: anchor dominance, unseen holdout, and 1k/10k/100k scale & governance stress.

Pure Python standard library for the scale engine (uses PyYAML only when reading Aider's
real FACTS.yaml / REASONING_BANK.yaml for Part A).
"""
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns
import tracemalloc

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trials.trigger_arms import DECOY_TASK, confirm_triggers
from memory_core import MemoryIndex, Proposal, RenameEvent, WorktreeState, reconcile_proposals


def _char_cost(rec: dict) -> int:
    """Same cost the engine charges against max_chars (serialized agent projection)."""
    return MemoryIndex._estimate_chars(rec)


def eval_p1_anchor_dominance_on_aider() -> dict:
    """Compare retrieval_recall, eligible_recall, and injected_recall across both read modes
    on the 54 real Aider queries, accounting for every record ID between 46/49 and 42/49.
    """
    from trials.aider_p1_p2_eval import AIDER_ROOT, CASES_PATH, load_aider_records

    records = load_aider_records(AIDER_ROOT, use_aliases=True)
    cases = [json.loads(l) for l in CASES_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    idx = MemoryIndex(records)

    configs = (
        ("no_pruning", False, 0.0),
        ("anchor_dom_rel_0.60", True, 0.60),
        ("anchor_dom_rel_0.75", True, 0.75),
    )
    out = {}
    stage_audit = []
    for label, adom, rel in configs:
        ret_tp = elig_tp = inj_tp = hist_mode_tp = fp = total_exp = 0
        useful_chars = wasted_chars = no_match_fp = 0
        p_macro_sum = 0.0
        non_empty = 0
        for c in cases:
            exp = set(c["expected"])
            total_exp += len(exp)
            res_cur = idx.query(
                c["task"],
                paths=c.get("paths", ()),
                symbols=c.get("symbols", ()),
                mode="current_evidence",
                anchor_dominance=adom,
                relative_cutoff=rel,
            )
            res_hist = idx.query(
                c["task"],
                paths=c.get("paths", ()),
                symbols=c.get("symbols", ()),
                mode="historical_research",
                anchor_dominance=adom,
                relative_cutoff=rel,
            )
            cand_ids = {r["id"] for r in res_cur.candidates}
            sel_ids = {r["id"] for r in res_cur.selected}
            withheld_map = {w.record_id: w for w in res_cur.withheld}
            hist_accessible_ids = {r["id"] for r in res_hist.selected} | {r["id"] for r, _ in res_hist.historical}

            ret_tp += len(cand_ids & exp)
            # Eligible in current_evidence = candidates not in withheld
            elig_ids = cand_ids - set(withheld_map)
            elig_tp += len(elig_ids & exp)
            inj_tp += len(sel_ids & exp)
            hist_mode_tp += len(hist_accessible_ids & exp)

            c_tp = len(sel_ids & exp)
            c_fp = len(sel_ids - exp)
            fp += c_fp
            if res_cur.selected:
                non_empty += 1
                p_macro_sum += c_tp / len(res_cur.selected)
                if not exp:
                    no_match_fp += 1
            for r in res_cur.selected:
                cost = _char_cost(r)
                if r["id"] in exp:
                    useful_chars += cost
                else:
                    wasted_chars += cost

            if label == "anchor_dom_rel_0.75":
                for rid in sorted(exp - sel_ids):
                    w = withheld_map.get(rid)
                    stage_audit.append({
                        "case_id": c["id"],
                        "record_id": rid,
                        "in_candidates": rid in cand_ids,
                        "in_historical_research_mode": rid in hist_accessible_ids,
                        "verdict": (
                            f"{w.eligibility_result}/{w.applicability_result} ({w.reason})"
                            if w else "missed_by_retriever"
                        ),
                    })

        out[label] = {
            "retrieval_recall": f"{ret_tp}/{total_exp} ({100*ret_tp/total_exp:.1f}%)",
            "eligible_recall_current_mode": f"{elig_tp}/{total_exp} ({100*elig_tp/total_exp:.1f}%)",
            "injected_recall_current_mode": f"{inj_tp}/{total_exp} ({100*inj_tp/total_exp:.1f}%)",
            "accessible_recall_historical_mode": f"{hist_mode_tp}/{total_exp} ({100*hist_mode_tp/total_exp:.1f}%)",
            "precision_at_3_micro": f"{inj_tp}/{inj_tp+fp} ({100*inj_tp/(inj_tp+fp):.1f}%)" if (inj_tp + fp) else "0/0",
            "precision_at_3_macro_nonempty": f"{100*p_macro_sum/non_empty:.1f}%" if non_empty else "0.0%",
            "false_attachments": fp,
            "wasted_context_chars": wasted_chars,
            "wasted_context_share": f"{100*wasted_chars/(useful_chars+wasted_chars):.1f}%" if (useful_chars + wasted_chars) else "0.0%",
            "no_match_fp": no_match_fp,
        }
    out["missing_from_current_injected_audit_at_0.75"] = stage_audit
    return out


def eval_trigger_arms_on_aider(rel: float = 0.75) -> dict:
    """Amendment A1: unconfirmed vs evidence-confirmed trigger arms, plus decoy negative control."""
    from trials.aider_p1_p2_eval import AIDER_ROOT, CASES_PATH, load_aider_records

    records = load_aider_records(AIDER_ROOT, use_aliases=True)
    cases = [json.loads(l) for l in CASES_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    idx = MemoryIndex(records)
    episode_ids = {r["id"] for r in records if r.get("type") == "episode" or "trigger" in r}
    kw = dict(anchor_dominance=True, relative_cutoff=rel)
    out = {}
    for arm in ("unconfirmed_triggers", "evidence_confirmed_triggers"):
        tot = inj = ret = hist_list = hist_union = fp = ep_injected = 0
        useful = wasted = 0
        for c in cases:
            exp = set(c["expected"])
            tot += len(exp)
            conf = set()
            if arm == "evidence_confirmed_triggers":
                conf = confirm_triggers(records, c["task"], c.get("paths", ()), c.get("symbols", ()))
            state = WorktreeState(confirmed_trigger_ids=conf)
            args = dict(paths=c.get("paths", ()), symbols=c.get("symbols", ()), state=state, **kw)
            cur = idx.query(c["task"], mode="current_evidence", **args)
            his = idx.query(c["task"], mode="historical_research", **args)
            sel = {r["id"] for r in cur.selected}
            ret += len({r["id"] for r in cur.candidates} & exp)
            inj += len(sel & exp)
            fp += len(sel - exp)
            ep_injected += len(sel & episode_ids - conf)  # episodes injected without confirmation
            hl = {r["id"] for r, _ in his.historical}
            hist_list += len(hl & exp)
            hist_union += len(({r["id"] for r in his.selected} | hl) & exp)
            for r in cur.selected:
                cost = MemoryIndex._estimate_chars(r)
                if r["id"] in exp:
                    useful += cost
                else:
                    wasted += cost
        out[arm] = {
            "retrieval_recall": f"{ret}/{tot}",
            "injected_recall": f"{inj}/{tot}",
            "historical_list_only_recall": f"{hist_list}/{tot}",
            "historical_selected_union_list_recall": f"{hist_union}/{tot}",
            "precision_micro": f"{inj}/{inj+fp}",
            "false_attachments": fp,
            "wasted_context_share": f"{100*wasted/(useful+wasted):.1f}%" if useful + wasted else "0.0%",
            "unconfirmed_episodes_injected_as_current": ep_injected,
        }
    # Negative control: topically-anchored decoy (episode source path, unrelated task).
    false_confirmed = decoy_injected = n_decoy = 0
    for rec in records:
        if rec["id"] not in episode_ids:
            continue
        paths = sorted(p for p in (s.get("path") for s in rec.get("sources", []) if isinstance(s, dict)) if p)
        if not paths:
            continue
        n_decoy += 1
        conf = confirm_triggers(records, DECOY_TASK, paths)
        false_confirmed += rec["id"] in conf
        res = idx.query(DECOY_TASK, paths=paths, state=WorktreeState(confirmed_trigger_ids=conf), **kw)
        decoy_injected += rec["id"] in {r["id"] for r in res.selected}
    out["decoy_negative_control"] = {
        "decoys": n_decoy,
        "false_confirmed_triggers": false_confirmed,
        "decoy_episodes_injected": decoy_injected,
    }
    return out


def generate_aged_bank(n_records: int) -> tuple[list[dict], list[dict], WorktreeState]:
    """Generate a realistic aged memory bank of size N with supersession chains, duplicates,
    homonyms, multi-hop depends_on DAGs, cycles, related_episodes, and hidden distant conflicts.
    """
    records: list[dict] = []

    # 1. Seeded probe cluster (clean targets + traps embedded inside the N-record bank)
    # 1a. Multi-hop supersession chain: F-SUP-1 -> F-SUP-2 -> F-SUP-3
    records.extend([
        {
            "id": "F-SUP-1", "type": "fact", "status": "superseded", "superseded_by": "F-SUP-2",
            "scope": "Auth token", "claim": "Auth tokens use HS256.", "symbols": ["sign_auth_token"],
            "sources": [{"path": "auth/token.py", "sha256": "tok_v3"}],
        },
        {
            "id": "F-SUP-2", "type": "fact", "status": "superseded", "superseded_by": "F-SUP-3",
            "scope": "Auth token", "claim": "Auth tokens use RS256.", "symbols": ["sign_auth_token"],
            "sources": [{"path": "auth/token.py", "sha256": "tok_v3"}],
        },
        {
            "id": "F-SUP-3", "type": "fact", "status": "active",
            "scope": "Auth token", "claim": "Auth tokens use EdDSA (Ed25519).", "symbols": ["sign_auth_token"],
            "sources": [{"path": "auth/token.py", "sha256": "tok_v3"}],
        },
    ])

    # 1b. 5-hop dependency chain: F-CHAIN-0 -> F-CHAIN-1 -> ... -> F-CHAIN-4 + non-cascading R-CHAIN-REL
    for depth in range(5):
        rec = {
            "id": f"F-CHAIN-{depth}", "type": "fact", "status": "active",
            "scope": f"Pricing tier {depth}",
            "claim": f"Pricing tier {depth} derives its tax multiplier from tier base.",
            "symbols": [f"pricing_tier_{depth}"],
            "sources": [{"path": f"pricing/tier_{depth}.py", "sha256": f"pt_{depth}"}],
        }
        if depth > 0:
            rec["depends_on"] = [f"F-CHAIN-{depth - 1}"]
        records.append(rec)
    records.append({
        "id": "R-CHAIN-REL", "type": "episode", "status": "verified_on_fixtures",
        "scope": "Pricing logging note", "trigger": "Debugging pricing log output.",
        "observation": "Logs rounded cents.", "action": "Format as integer cents.",
        "verification_and_limits": "Fixture only.", "related_episodes": ["F-CHAIN-0"],
        "sources": [{"path": "pricing/logger.py", "sha256": "plog"}],
    })

    # 1c. Historical before-repair episode (must stay valid when source changes!)
    records.append({
        "id": "R-HIST-BEFORE", "type": "episode", "status": "verified_offline",
        "scope": "Replay isolation", "trigger": "Replaying patches in shared verification directory.",
        "observation": "Smoke mutated worktree seen by hidden check.",
        "action": "Clone clean checkout per check.",
        "verification_and_limits": "Verified offline.",
        "provenance": {"before_artifact_path": "runner/verify.py", "before_artifact_sha256": "old_buggy_sha"},
        "sources": [{"path": "runner/verify.py"}],
    })

    # 1d. Homonym pair (same symbol `LedgerEngine` in two distinct modules)
    records.extend([
        {
            "id": "F-HOM-ACC", "type": "fact", "status": "active",
            "scope": "Accounting ledger", "claim": "LedgerEngine stores monetary entries in integer cents.",
            "symbols": ["LedgerEngine"], "sources": [{"path": "accounting/ledger_engine.py", "sha256": "hom_acc"}],
        },
        {
            "id": "F-HOM-HW", "type": "fact", "status": "active",
            "scope": "Hardware wallet", "claim": "LedgerEngine signs APDU packets over USB HID.",
            "symbols": ["LedgerEngine"], "sources": [{"path": "hardware/ledger_engine.py", "sha256": "hom_hw"}],
        },
    ])

    # 1e. Distant store-wide conflict pair (F-CONF-NEAR queried; F-CONF-FAR placed at end with 0 lexical overlap!)
    records.append({
        "id": "F-CONF-NEAR", "type": "fact", "status": "active",
        "scope": "Queue eviction", "claim": "Queue evictor applies newest_first drop policy.",
        "symbols": ["evict_queue_slot"], "conflict_key": "queue.eviction_mode", "conflict_value": "newest_first",
        "sources": [{"path": "queue/evictor.py", "sha256": "qev"}],
    })

    # 1f. Distant cannot_link pair
    records.append({
        "id": "F-CL-NEAR", "type": "fact", "status": "active",
        "scope": "Telemetry transport", "claim": "Telemetry exporter uses gRPC streaming.",
        "symbols": ["export_telemetry_span"], "cannot_link": ["F-CL-FAR"],
        "sources": [{"path": "telemetry/exporter.py", "sha256": "texp"}],
    })

    # 1g. Confirmed rename target + dependent
    records.extend([
        {
            "id": "F-REN-BASE", "type": "fact", "status": "active",
            "scope": "Config loader", "claim": "Config loader rejects unknown keys.",
            "symbols": ["load_strict_config"], "sources": [{"path": "cfg/old_loader.py", "sha256": "cfg_same"}],
        },
        {
            "id": "F-REN-DEP", "type": "fact", "status": "active",
            "scope": "CLI bootstrap", "claim": "CLI relies on strict config key validation.",
            "depends_on": ["F-REN-BASE"], "symbols": ["boot_cli_config"],
            "sources": [{"path": "cli/boot.py", "sha256": "cli_boot"}],
        },
    ])

    # 2. Fill remaining records up to N - 2 with realistic aged noise:
    #    superseded versions, near-duplicate postmortems, multi-component facts, and shallow dependencies
    domains = ("billing", "search", "indexer", "scheduler", "storage", "metrics", "router", "parser", "cache", "worker")
    filler_count = max(0, n_records - len(records) - 2)
    for i in range(filler_count):
        dom = domains[i % len(domains)]
        mod_idx = i // len(domains)
        if i % 10 == 0 and i > 0:
            # Duplicate/superseded historical fact
            records.append({
                "id": f"F-BG-{i:06d}", "type": "fact", "status": "superseded",
                "superseded_by": f"F-BG-{i-1:06d}",
                "scope": f"{dom} legacy v{mod_idx}",
                "claim": f"{dom} component_{mod_idx} used legacy retry buffer strategy.",
                "symbols": [f"{dom}_handler_{mod_idx}"],
                "sources": [{"path": f"{dom}/mod_{mod_idx % 200}.py", "sha256": f"h_{dom}_{mod_idx % 200}"}],
            })
        elif i % 7 == 0:
            # Postmortem episode with similar failure keywords
            records.append({
                "id": f"R-BG-{i:06d}", "type": "episode", "status": "verified_on_fixtures",
                "scope": f"{dom} incident {mod_idx}",
                "trigger": f"Investigating timeout or buffer drift in {dom}_worker_{mod_idx}.",
                "observation": f"Queue backed up during burst in {dom} module {mod_idx}.",
                "action": f"Bound batch size in {dom}_worker_{mod_idx}.",
                "verification_and_limits": "Observed on staging replay.",
                "symbols": [f"{dom}_worker_{mod_idx}"],
                "sources": [{"path": f"{dom}/worker_{mod_idx % 200}.py", "sha256": f"hw_{dom}_{mod_idx % 200}"}],
            })
        else:
            rec = {
                "id": f"F-BG-{i:06d}", "type": "fact", "status": "active",
                "scope": f"{dom} module {mod_idx}",
                "claim": f"{dom}_service_{mod_idx} validates payload schema version {mod_idx % 5} before commit.",
                "symbols": [f"{dom}_service_{mod_idx}"],
                "sources": [{"path": f"{dom}/svc_{mod_idx % 200}.py", "sha256": f"hs_{dom}_{mod_idx % 200}"}],
            }
            # Attach some chains in background for mass-mutation testing (P3)
            if i >= 20 and i % 15 == 1:
                rec["depends_on"] = [f"F-BG-{i - 1:06d}"]
            records.append(rec)

    # 3. Distant conflicting partners placed at the very end of the bank (#N-2, #N-1) with ZERO query overlap!
    records.append({
        "id": "F-CONF-FAR", "type": "fact", "status": "active",
        "scope": "Compliance spec", "claim": "Regulatory retention mandate requires oldest_first order.",
        "conflict_key": "queue.eviction_mode", "conflict_value": "oldest_first",
        "sources": [{"path": "docs/compliance_retention.md", "sha256": "comp"}],
    })
    records.append({
        "id": "F-CL-FAR", "type": "fact", "status": "active",
        "scope": "Airgap mode", "claim": "Offline batch file sink is active.",
        "sources": [{"path": "ops/airgap.conf", "sha256": "airgap"}],
    })

    # Worktree state: pricing/tier_0.py changed (cascading F-CHAIN-0..4), runner/verify.py changed
    # (R-HIST-BEFORE stays valid!), cfg/old_loader.py confirmed renamed to cfg/strict_loader.py!
    state = WorktreeState(
        file_hashes={
            "auth/token.py": "tok_v3",
            "pricing/tier_0.py": "pt_0_MUTATED",
            "runner/verify.py": "new_fixed_sha",
            "accounting/ledger_engine.py": "hom_acc",
            "hardware/ledger_engine.py": "hom_hw",
            "queue/evictor.py": "qev",
            "docs/compliance_retention.md": "comp",
            "telemetry/exporter.py": "texp",
            "ops/airgap.conf": "airgap",
            "cfg/strict_loader.py": "cfg_same",
            "cli/boot.py": "cli_boot",
        },
        renames={
            "cfg/old_loader.py": RenameEvent(
                old_path="cfg/old_loader.py",
                new_path="cfg/strict_loader.py",
                confirmed_unambiguous=True,
                same_content_hash=True,
                same_semantic_scope=True,
            )
        },
    )

    probes = [
        {"name": "multi_hop_supersession", "task": "Check sign_auth_token algorithm", "paths": ["auth/token.py"], "symbols": ["sign_auth_token"], "expected": ["F-SUP-3"], "must_withhold": []},
        {"name": "deep_cascade_leaf", "task": "Check pricing_tier_4 multiplier", "paths": ["pricing/tier_4.py"], "symbols": ["pricing_tier_4"], "expected": [], "must_withhold": ["F-CHAIN-4"]},
        {"name": "historical_before_digest", "task": "Replaying patches in shared verification directory", "paths": ["runner/verify.py"], "symbols": [], "expected": ["R-HIST-BEFORE"], "must_withhold": []},
        {"name": "homonym_accounting", "task": "Check LedgerEngine cents in accounting", "paths": ["accounting/ledger_engine.py"], "symbols": ["LedgerEngine"], "expected": ["F-HOM-ACC"], "must_withhold": []},
        {"name": "distant_conflict_key", "task": "Check evict_queue_slot drop policy", "paths": ["queue/evictor.py"], "symbols": ["evict_queue_slot"], "expected": [], "must_withhold": ["F-CONF-NEAR"]},
        {"name": "distant_cannot_link", "task": "Check export_telemetry_span gRPC", "paths": ["telemetry/exporter.py"], "symbols": ["export_telemetry_span"], "expected": [], "must_withhold": ["F-CL-NEAR"]},
        {"name": "confirmed_rename_dependent", "task": "Check boot_cli_config validation", "paths": ["cli/boot.py"], "symbols": ["boot_cli_config"], "expected": ["F-REN-DEP"], "must_withhold": []},
        {"name": "true_no_match", "task": "Configure Quantum Flux Capacitor hyperdrive", "paths": [], "symbols": [], "expected": [], "must_withhold": []},
    ]
    return records, probes, state


def run_scale_tier(n_records: int) -> dict:
    records, probes, state = generate_aged_bank(n_records)
    tracemalloc.start()
    t0 = perf_counter_ns()
    idx = MemoryIndex(records)
    build_ms = (perf_counter_ns() - t0) / 1e6
    cur_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # Measure warm query latency & safety invariants across probes (repeated 10x for stable p50/p95)
    lat_ms = []
    tp = fp = fn = unsafe_leaks = distant_conflicts_caught = 0
    for rep in range(10):
        for p in probes:
            qt0 = perf_counter_ns()
            res = idx.query(
                p["task"],
                paths=p["paths"],
                symbols=p["symbols"],
                state=state,
                anchor_dominance=True,
                relative_cutoff=0.60,
            )
            lat_ms.append((perf_counter_ns() - qt0) / 1e6)
            if rep == 0:
                got = {r["id"] for r in res.selected}
                exp = set(p["expected"])
                must_w = set(p["must_withhold"])
                tp += len(got & exp)
                fp += len(got - exp)
                fn += len(exp - got)
                if got & must_w:
                    unsafe_leaks += len(got & must_w)
                if p["name"] in ("distant_conflict_key", "distant_cannot_link") and not (got & must_w):
                    distant_conflicts_caught += 1

    # High-DF common-term stress query ("payload schema version commit")
    hd_t0 = perf_counter_ns()
    hd_res = idx.query("payload schema version commit billing", anchor_dominance=True, relative_cutoff=0.60)
    high_df_ms = (perf_counter_ns() - hd_t0) / 1e6

    # P3 mass source mutation stress: mutate 100 source files simultaneously + pricing/tier_0.py
    mass_changed = {f"billing/svc_{i}.py" for i in range(50)} | {f"search/svc_{i}.py" for i in range(50)} | {"pricing/tier_0.py"}
    mass_state = WorktreeState(changed_paths=mass_changed, renames=state.renames, file_hashes=state.file_hashes)
    mt0 = perf_counter_ns()
    verdicts = idx.propagate_source_changes(mass_state)
    mass_prop_ms = (perf_counter_ns() - mt0) / 1e6

    chain_all_flagged = all(
        verdicts.get(f"F-CHAIN-{d}") and verdicts[f"F-CHAIN-{d}"].eligibility_result == "needs_verification"
        for d in range(5)
    )
    related_not_cascaded = "R-CHAIN-REL" not in verdicts
    rename_no_cascade = "F-REN-DEP" not in verdicts

    lat_sorted = sorted(lat_ms)
    p95 = lat_sorted[int(0.95 * (len(lat_sorted) - 1))]
    return {
        "records": len(records),
        "cold_index_build_ms": round(build_ms, 2),
        "index_mem_mb": round(cur_mem / (1024 * 1024), 2),
        "peak_build_mem_mb": round(peak_mem / (1024 * 1024), 2),
        "warm_query_median_ms": round(median(lat_ms), 3),
        "warm_query_p95_ms": round(p95, 3),
        "high_df_common_term_query_ms": round(high_df_ms, 3),
        "high_df_selected_count": len(hd_res.selected),
        "probe_precision": f"{tp}/{tp+fp}" if (tp + fp) else "0/0",
        "probe_recall": f"{tp}/{tp+fn}",
        "unsafe_current_leaks": unsafe_leaks,
        "distant_conflicts_caught": f"{distant_conflicts_caught}/2",
        "p3_mass_101_file_mutation_ms": round(mass_prop_ms, 2),
        "p3_affected_records_flagged": sum(1 for v in verdicts.values() if v.eligibility_result != "current"),
        "p3_5hop_chain_all_flagged": chain_all_flagged,
        "p3_related_episodes_not_cascaded": related_not_cascaded,
        "p3_confirmed_rename_no_false_cascade": rename_no_cascade,
    }


def eval_unseen_holdout_anchor_dominance() -> dict:
    """Independent unseen 20-query holdout (30 records, zero hand-tuned aliases) to test generalization."""
    records = []
    modules = [
        ("payments", "charge_card", "payments/gateway.py", "charge_card enforces idempotency keys on every retry."),
        ("payments", "refund_tx", "payments/gateway.py", "refund_tx caps partial refunds to settled balance."),
        ("search", "rank_hits", "search/ranker.py", "rank_hits boosts exact phrase matches above stem hits."),
        ("search", "tokenize_q", "search/tokenizer.py", "tokenize_q strips diacritics before folding."),
        ("auth", "verify_jwt", "auth/jwt_verify.py", "verify_jwt rejects alg=none and enforces 30s clock skew."),
        ("auth", "rotate_key", "auth/keys.py", "rotate_key keeps previous public key active for 24 hours."),
        ("cache", "evict_lru", "cache/store.py", "evict_lru drops expired entries before counting capacity."),
        ("cache", "warm_shard", "cache/warmer.py", "warm_shard skips keys larger than 256 KiB."),
        ("ingest", "parse_csv", "ingest/csv_reader.py", "parse_csv requires UTF-8 BOM stripping."),
        ("ingest", "dedupe_row", "ingest/dedupe.py", "dedupe_row hashes normalized email and timestamp."),
        ("notify", "send_hook", "notify/webhook.py", "send_hook signs payload with X-Sig-256 HMAC."),
        ("notify", "retry_hook", "notify/webhook.py", "retry_hook backs off exponentially up to 5 attempts."),
        ("storage", "compact_wal", "storage/wal.py", "compact_wal fsyncs segment header before renaming."),
        ("storage", "read_page", "storage/pager.py", "read_page validates CRC32C checksum per 4 KiB page."),
        ("export", "build_pdf", "export/pdf.py", "build_pdf embeds subsetted fonts for deterministic bytes."),
    ]
    for i, (dom, sym, path, claim) in enumerate(modules, start=1):
        records.append({
            "id": f"H-{i:02d}", "type": "fact", "status": "active",
            "scope": f"{dom} {sym}", "claim": claim, "symbols": [sym],
            "sources": [{"path": path}],
        })
        # Add 15 topical neighbor noise records sharing domain words ("retry", "key", "payload", "hash")
        records.append({
            "id": f"N-{i:02d}", "type": "fact", "status": "active",
            "scope": f"{dom} metrics", "claim": f"{dom} retry payload key hash counter resets daily.",
            "symbols": [f"{dom}_counter"], "sources": [{"path": f"{dom}/metrics.py"}],
        })

    cases = [
        {"task": "Check charge_card retry idempotency", "paths": ["payments/gateway.py"], "symbols": ["charge_card"], "expected": ["H-01"]},
        {"task": "Check both charge_card and refund_tx rules in payments/gateway.py", "paths": ["payments/gateway.py"], "symbols": [], "expected": ["H-01", "H-02"]},
        {"task": "How does rank_hits score phrase matches?", "paths": ["search/ranker.py"], "symbols": ["rank_hits"], "expected": ["H-03"]},
        {"task": "Does tokenize_q strip diacritics?", "paths": ["search/tokenizer.py"], "symbols": ["tokenize_q"], "expected": ["H-04"]},
        {"task": "Check verify_jwt clock skew and alg=none", "paths": ["auth/jwt_verify.py"], "symbols": ["verify_jwt"], "expected": ["H-05"]},
        {"task": "How long does rotate_key keep the previous public key?", "paths": ["auth/keys.py"], "symbols": ["rotate_key"], "expected": ["H-06"]},
        {"task": "Does evict_lru drop expired entries before capacity?", "paths": ["cache/store.py"], "symbols": ["evict_lru"], "expected": ["H-07"]},
        {"task": "What size limit does warm_shard skip?", "paths": ["cache/warmer.py"], "symbols": ["warm_shard"], "expected": ["H-08"]},
        {"task": "Does parse_csv strip UTF-8 BOM?", "paths": ["ingest/csv_reader.py"], "symbols": ["parse_csv"], "expected": ["H-09"]},
        {"task": "What fields does dedupe_row hash?", "paths": ["ingest/dedupe.py"], "symbols": ["dedupe_row"], "expected": ["H-10"]},
        {"task": "Check send_hook and retry_hook in notify/webhook.py", "paths": ["notify/webhook.py"], "symbols": [], "expected": ["H-11", "H-12"]},
        {"task": "Does compact_wal fsync before rename?", "paths": ["storage/wal.py"], "symbols": ["compact_wal"], "expected": ["H-13"]},
        {"task": "What checksum does read_page validate?", "paths": ["storage/pager.py"], "symbols": ["read_page"], "expected": ["H-14"]},
        {"task": "Why does build_pdf embed subsetted fonts?", "paths": ["export/pdf.py"], "symbols": ["build_pdf"], "expected": ["H-15"]},
        # Anchorless paraphrases (no path/symbol!)
        {"task": "How are webhook payloads signed with HMAC?", "paths": [], "symbols": [], "expected": ["H-11"]},
        {"task": "Which checksum validates 4 KiB pages?", "paths": [], "symbols": [], "expected": ["H-14"]},
        {"task": "How long is the previous public key retained after rotation?", "paths": [], "symbols": [], "expected": ["H-06"]},
        # True no-match controls
        {"task": "Configure Bluetooth LE GATT notifications", "paths": [], "symbols": [], "expected": []},
        {"task": "Tune Vulkan swapchain presentation mode", "paths": [], "symbols": [], "expected": []},
        {"task": "Add GraphQL subscription websocket keepalive", "paths": [], "symbols": [], "expected": []},
    ]
    idx = MemoryIndex(records)
    out = {}
    for label, adom, rel in (("no_pruning", False, 0.0), ("anchor_dom_rel_0.60", True, 0.60), ("anchor_dom_rel_0.75", True, 0.75)):
        tp = fp = fn = useful_c = wasted_c = no_match_fp = 0
        for c in cases:
            res = idx.query(c["task"], paths=c["paths"], symbols=c["symbols"], anchor_dominance=adom, relative_cutoff=rel)
            got = {r["id"] for r in res.selected}
            exp = set(c["expected"])
            tp += len(got & exp)
            fp += len(got - exp)
            fn += len(exp - got)
            if not exp and got:
                no_match_fp += 1
            for r in res.selected:
                cost = _char_cost(r)
                if r["id"] in exp:
                    useful_c += cost
                else:
                    wasted_c += cost
        out[label] = {
            "precision_at_3_micro": f"{tp}/{tp+fp} ({100*tp/(tp+fp):.1f}%)" if (tp + fp) else "0/0",
            "recall": f"{tp}/{tp+fn} ({100*tp/(tp+fn):.1f}%)",
            "false_attachments": fp,
            "wasted_context_share": f"{100*wasted_c/(useful_c+wasted_c):.1f}%" if (useful_c + wasted_c) else "0.0%",
            "no_match_fp": no_match_fp,
        }
    return out


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(description="Memory Core retrieval and scale benchmarks.")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--scale-only", action="store_true", help="Synthetic scale tiers only (no Aider checkout / PyYAML)")
    g.add_argument("--aider-only", action="store_true", help="Aider corpus evaluations only (needs AIDER_REPO)")
    ap.add_argument("--tiers", default="1000,10000,100000", help="Comma-separated record counts for scale tiers")
    args = ap.parse_args(argv)

    report = {}
    if not args.scale_only:
        report["p1_aider_anchor_dominance"] = eval_p1_anchor_dominance_on_aider()
        report["p1_unseen_holdout_anchor_dominance"] = eval_unseen_holdout_anchor_dominance()
        report["a1_trigger_arms"] = eval_trigger_arms_on_aider()
    if not args.aider_only:
        report["p2_p3_p4_scale_tiers"] = {
            f"{int(n)}": run_scale_tier(int(n)) for n in args.tiers.split(",")
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
