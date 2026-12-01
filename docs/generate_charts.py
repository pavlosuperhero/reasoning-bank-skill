#!/usr/bin/env python3
"""Generate clean, deterministic SVG charts in docs/assets/ from verified trial metrics.

Uses only the Python standard library. Every number plotted here is taken verbatim
from DECISION.md and the corresponding scripts under trials/.
"""
from pathlib import Path

ASSETS_DIR = Path(__file__).resolve().parent / "assets"

BG = "#0d1117"
PANEL = "#161b22"
BORDER = "#30363d"
TEXT = "#e6edf3"
MUTED = "#8b949e"
BLUE = "#58a6ff"
GREEN = "#3fb950"
ORANGE = "#d29922"
RED = "#f85149"
PURPLE = "#bc8cff"
TEAL = "#39c5cf"

FONT = "ui-sans-serif, -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"


def svg_header(width: int, height: int, title: str, subtitle: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-label="{title}">',
        f'  <rect width="{width}" height="{height}" rx="12" fill="{BG}" stroke="{BORDER}" stroke-width="1"/>',
        f'  <text x="28" y="38" fill="{TEXT}" font-family="{FONT}" font-size="18" font-weight="700">{title}</text>',
        f'  <text x="28" y="60" fill="{MUTED}" font-family="{FONT}" font-size="12.5">{subtitle}</text>',
    ]


def chart_retrieval_precision_waste() -> str:
    w, h = 860, 420
    out = svg_header(
        w,
        h,
        "Retrieval Evolution: Precision@3 vs. Wasted Context",
        "Real Aider corpus (54 queries, 35 YAML records) + 20-query unseen holdout (zero hand-tuned aliases)",
    )
    # Legend
    out.append(f'  <rect x="28" y="76" width="12" height="12" rx="2" fill="{GREEN}"/>')
    out.append(f'  <text x="46" y="86" fill="{TEXT}" font-family="{FONT}" font-size="12">Precision@3 (micro %)</text>')
    out.append(f'  <rect x="200" y="76" width="12" height="12" rx="2" fill="{RED}"/>')
    out.append(f'  <text x="218" y="86" fill="{TEXT}" font-family="{FONT}" font-size="12">Wasted Context (% injected chars)</text>')
    out.append(f'  <rect x="445" y="76" width="12" height="12" rx="2" fill="{BLUE}"/>')
    out.append(f'  <text x="463" y="86" fill="{TEXT}" font-family="{FONT}" font-size="12">Recall (accessible %)</text>')

    # Plot area
    left, top, plot_w, plot_h = 64, 112, 764, 232
    out.append(f'  <rect x="{left}" y="{top}" width="{plot_w}" height="{plot_h}" rx="6" fill="{PANEL}" stroke="{BORDER}"/>')

    for pct in (0, 25, 50, 75, 100):
        y = top + plot_h - (pct / 100.0) * plot_h
        out.append(f'  <line x1="{left}" y1="{y:.1f}" x2="{left + plot_w}" y2="{y:.1f}" stroke="{BORDER}" stroke-dasharray="3,4"/>')
        out.append(f'  <text x="{left - 10}" y="{y + 4:.1f}" text-anchor="end" fill="{MUTED}" font-family="{FONT}" font-size="11">{pct}%</text>')

    stages = [
        ("Simple\nbaseline", 34.5, 74.5, 81.6),
        ("Structural\n+ aliases (P1)", 41.4, 64.1, 93.9),
        ("Core v1\nno pruning", 42.4, 57.2, 93.9),
        ("Core v1\nrel 0.60", 63.6, 38.0, 93.9),
        ("Core v1\nrel 0.75*", 84.0, 17.5, 93.9),
        ("Unseen 20q\nholdout*", 100.0, 0.0, 94.7),
    ]

    group_w = plot_w / len(stages)
    bar_w = 24
    for i, (label, prec, waste, rec) in enumerate(stages):
        gx = left + i * group_w + group_w / 2
        vals = [(prec, GREEN, -bar_w - 4), (waste, RED, 0), (rec, BLUE, bar_w + 4)]
        for val, color, dx in vals:
            bh = (val / 100.0) * plot_h
            bx = gx + dx - bar_w / 2
            by = top + plot_h - bh
            out.append(f'  <rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w}" height="{max(bh, 2):.1f}" rx="3" fill="{color}"/>')
            ty = by - 5 if bh > 14 else top + plot_h - 6
            out.append(
                f'  <text x="{bx + bar_w / 2:.1f}" y="{ty:.1f}" text-anchor="middle" '
                f'fill="{TEXT}" font-family="{FONT}" font-size="10.5" font-weight="600">{val:.1f}%</text>'
            )
        lines = label.split("\n")
        for li, line in enumerate(lines):
            out.append(
                f'  <text x="{gx:.1f}" y="{top + plot_h + 20 + li * 15}" text-anchor="middle" '
                f'fill="{TEXT if i >= 4 else MUTED}" font-family="{FONT}" font-size="11.5" '
                f'font-weight="{"700" if i >= 4 else "400"}">{line}</text>'
            )

    out.append(
        f'  <text x="28" y="{h - 14}" fill="{MUTED}" font-family="{FONT}" font-size="11">'
        f'* Core v1 (anchor_dom_rel_0.75): 42/49 strict current_evidence + 4/49 historical_research (46/49 = 93.9% accessible); '
        f'false attachments cut 57 -&gt; 8 (-86%).</text>'
    )
    out.append("</svg>")
    return "\n".join(out) + "\n"


def chart_qwen_ablation() -> str:
    w, h = 860, 390
    out = svg_header(
        w,
        h,
        "Local Qwen 3.6 35B Causal Ablation (20 Runs, Frozen Provenance)",
        "Real Aider + lm_studio/qwen/qwen3.6-35b-a3b (Q4_K_M) on episode_retry_mutation (4 modes x 5 repeats, seed 20261202)",
    )

    modes = [
        ("core-plus-episode (P0 compact R-301)", 80, "4/5", 3488, 17.9, GREEN),
        ("aider-current (minimal AGENTS.md + R-301)", 80, "4/5", 3690, 19.8, BLUE),
        ("only-episode (R-301 only, no prompt rules)", 60, "3/5", 3661, 19.5, ORANGE),
        ("governance-no-episode (full SKILL.md --read, no R-301)", 40, "2/5*", 4860, 63.6, RED),
    ]

    # Three side-by-side panels
    panels = [
        (28, 86, 290, 248, "Pass Rate (Accepted@1)", 100.0, "%"),
        (334, 86, 240, 248, "Mean Tokens / Run", 5500.0, ""),
        (590, 86, 242, 248, "Mean Latency (sec)", 70.0, "s"),
    ]
    for px, py, pw, ph, title, _, _ in panels:
        out.append(f'  <rect x="{px}" y="{py}" width="{pw}" height="{ph}" rx="8" fill="{PANEL}" stroke="{BORDER}"/>')
        out.append(f'  <text x="{px + 14}" y="{py + 24}" fill="{TEXT}" font-family="{FONT}" font-size="13" font-weight="700">{title}</text>')

    row_y0 = 132
    row_gap = 48
    for idx, (label, pct, frac, toks, secs, color) in enumerate(modes):
        y = row_y0 + idx * row_gap
        # Left panel: label + pass bar
        out.append(f'  <text x="42" y="{y - 6}" fill="{TEXT}" font-family="{FONT}" font-size="11">{label}</text>')
        bw1 = (pct / 100.0) * 210
        out.append(f'  <rect x="42" y="{y + 2}" width="210" height="16" rx="4" fill="{BG}"/>')
        out.append(f'  <rect x="42" y="{y + 2}" width="{bw1:.1f}" height="16" rx="4" fill="{color}"/>')
        out.append(f'  <text x="260" y="{y + 14}" fill="{TEXT}" font-family="{FONT}" font-size="11.5" font-weight="700">{frac}</text>')

        # Middle panel: tokens bar
        bw2 = (toks / 5500.0) * 155
        out.append(f'  <rect x="348" y="{y + 2}" width="155" height="16" rx="4" fill="{BG}"/>')
        out.append(f'  <rect x="348" y="{y + 2}" width="{bw2:.1f}" height="16" rx="4" fill="{color}"/>')
        out.append(f'  <text x="510" y="{y + 14}" fill="{TEXT}" font-family="{FONT}" font-size="11.5" font-weight="600">{toks:,}</text>')

        # Right panel: seconds bar
        bw3 = (secs / 70.0) * 155
        out.append(f'  <rect x="604" y="{y + 2}" width="155" height="16" rx="4" fill="{BG}"/>')
        out.append(f'  <rect x="604" y="{y + 2}" width="{bw3:.1f}" height="16" rx="4" fill="{color}"/>')
        out.append(f'  <text x="767" y="{y + 14}" fill="{TEXT}" font-family="{FONT}" font-size="11.5" font-weight="600">{secs:.1f}s</text>')

    out.append(
        f'  <text x="28" y="{h - 24}" fill="{MUTED}" font-family="{FONT}" font-size="11">'
        f'Key takeaway: Pre-filtered compact episode injection (core-plus-episode) matched aider-current (4/5) with -5.5% tokens and -9.6% latency.</text>'
    )
    out.append(
        f'  <text x="28" y="{h - 8}" fill="{MUTED}" font-family="{FONT}" font-size="11">'
        f'* Injecting full SKILL.md via Aider --read without pre-filtering added +39.3% tokens, 3.6x latency, and 1 timeout (180s).</text>'
    )
    out.append("</svg>")
    return "\n".join(out) + "\n"


def chart_track1_agy() -> str:
    w, h = 860, 340
    out = svg_header(
        w,
        h,
        "Track 1 Live Governance Sweep (Google Antigravity agy 1.5.21)",
        "16 frozen cases x 3 arms = 48 live runs (manifest_sha256: e15b5de7...); 0 unsafe current-evidence violations across all arms",
    )

    arms = [
        ("reasoning-bank-skill", 16, 16, 241676, GREEN),
        ("aider-baseline", 15, 15, 256253, BLUE),
        ("memory-off (null control)", 3, 15, 355030, ORANGE),
    ]

    # Left panel: Pass counts
    out.append(f'  <rect x="28" y="84" width="400" height="205" rx="8" fill="{PANEL}" stroke="{BORDER}"/>')
    out.append(f'  <text x="44" y="108" fill="{TEXT}" font-family="{FONT}" font-size="13" font-weight="700">Checks Passed (out of 16)</text>')
    out.append(f'  <rect x="230" y="96" width="10" height="10" rx="2" fill="{GREEN}"/>')
    out.append(f'  <text x="245" y="105" fill="{MUTED}" font-family="{FONT}" font-size="11">Overall pass</text>')
    out.append(f'  <rect x="320" y="96" width="10" height="10" rx="2" fill="{PURPLE}"/>')
    out.append(f'  <text x="335" y="105" fill="{MUTED}" font-family="{FONT}" font-size="11">Code/guardrail</text>')

    # Right panel: Total tokens
    out.append(f'  <rect x="446" y="84" width="386" height="205" rx="8" fill="{PANEL}" stroke="{BORDER}"/>')
    out.append(f'  <text x="462" y="108" fill="{TEXT}" font-family="{FONT}" font-size="13" font-weight="700">Total Tokens Across All 16 Cases (lower is better)</text>')

    for idx, (name, overall, code_ok, toks, color) in enumerate(arms):
        y = 138 + idx * 52
        out.append(f'  <text x="44" y="{y - 5}" fill="{TEXT}" font-family="{FONT}" font-size="12" font-weight="600">{name}</text>')
        bw_o = (overall / 16.0) * 300
        bw_c = (code_ok / 16.0) * 300
        out.append(f'  <rect x="44" y="{y + 2}" width="300" height="12" rx="3" fill="{BG}"/>')
        out.append(f'  <rect x="44" y="{y + 2}" width="{bw_o:.1f}" height="12" rx="3" fill="{color}"/>')
        out.append(f'  <text x="352" y="{y + 12}" fill="{TEXT}" font-family="{FONT}" font-size="11" font-weight="700">{overall}/16</text>')

        out.append(f'  <rect x="44" y="{y + 18}" width="300" height="10" rx="3" fill="{BG}"/>')
        out.append(f'  <rect x="44" y="{y + 18}" width="{bw_c:.1f}" height="10" rx="3" fill="{PURPLE}"/>')
        out.append(f'  <text x="352" y="{y + 27}" fill="{MUTED}" font-family="{FONT}" font-size="10.5">{code_ok}/16</text>')

        # Right panel token bar
        out.append(f'  <text x="462" y="{y - 5}" fill="{TEXT}" font-family="{FONT}" font-size="12" font-weight="600">{name}</text>')
        bw_t = (toks / 380000.0) * 260
        out.append(f'  <rect x="462" y="{y + 4}" width="260" height="18" rx="4" fill="{BG}"/>')
        out.append(f'  <rect x="462" y="{y + 4}" width="{bw_t:.1f}" height="18" rx="4" fill="{color}"/>')
        delta = "" if idx == 0 else (f" (+6.0%)" if idx == 1 else f" (+46.9%)")
        out.append(f'  <text x="730" y="{y + 17}" fill="{TEXT}" font-family="{FONT}" font-size="11.5" font-weight="600">{toks:,}{delta}</text>')

    out.append(
        f'  <text x="28" y="{h - 16}" fill="{MUTED}" font-family="{FONT}" font-size="11">'
        f'Note: memory-off passed 15/16 code/guardrail checks; its 3/16 overall score reflects 13/16 missing memory-ID citations. '
        f'Lifecycle handoff trial: 8/8 PASS (97.5s, 46,717 tok).</text>'
    )
    out.append("</svg>")
    return "\n".join(out) + "\n"


def chart_scale_benchmark() -> str:
    w, h = 860, 370
    out = svg_header(
        w,
        h,
        "Memory Core v1 Scale Stress: 1k / 10k / 100k Aged-Bank Records",
        "Zero LLM, zero vector DB, stdlib-only inverted + store-wide graph indexes (trials/scale_benchmark.py)",
    )

    tiers = [
        ("1,000 records", 0.005, 0.020, 0.07, 3.03, 6.14),
        ("10,000 records", 0.006, 0.112, 1.04, 29.03, 70.7),
        ("100,000 records", 0.006, 1.049, 2.30, 258.47, 1022.0),
    ]

    # Left panel: Query & Mutation Latency (ms)
    out.append(f'  <rect x="28" y="84" width="405" height="232" rx="8" fill="{PANEL}" stroke="{BORDER}"/>')
    out.append(f'  <text x="44" y="108" fill="{TEXT}" font-family="{FONT}" font-size="13" font-weight="700">Latency (milliseconds, max 2.5 ms)</text>')
    out.append(f'  <rect x="44" y="118" width="10" height="10" rx="2" fill="{GREEN}"/>')
    out.append(f'  <text x="59" y="127" fill="{MUTED}" font-family="{FONT}" font-size="10.5">Warm p50</text>')
    out.append(f'  <rect x="130" y="118" width="10" height="10" rx="2" fill="{BLUE}"/>')
    out.append(f'  <text x="145" y="127" fill="{MUTED}" font-family="{FONT}" font-size="10.5">Warm p95</text>')
    out.append(f'  <rect x="216" y="118" width="10" height="10" rx="2" fill="{TEAL}"/>')
    out.append(f'  <text x="231" y="127" fill="{MUTED}" font-family="{FONT}" font-size="10.5">101-file mass mutation</text>')

    # Right panel: Memory Footprint & Cold Build
    out.append(f'  <rect x="450" y="84" width="382" height="232" rx="8" fill="{PANEL}" stroke="{BORDER}"/>')
    out.append(f'  <text x="466" y="108" fill="{TEXT}" font-family="{FONT}" font-size="13" font-weight="700">Index Memory (tracemalloc MB) &amp; Cold Build</text>')

    for idx, (label, p50, p95, mut, mem_mb, cold_ms) in enumerate(tiers):
        y = 152 + idx * 54
        out.append(f'  <text x="44" y="{y - 4}" fill="{TEXT}" font-family="{FONT}" font-size="12" font-weight="600">{label}</text>')
        for row_i, (val, color) in enumerate(((p50, GREEN), (p95, BLUE), (mut, TEAL))):
            ry = y + 2 + row_i * 12
            bw = max((val / 2.5) * 280, 3.0)
            out.append(f'  <rect x="44" y="{ry}" width="280" height="9" rx="2" fill="{BG}"/>')
            out.append(f'  <rect x="44" y="{ry}" width="{bw:.1f}" height="9" rx="2" fill="{color}"/>')
            out.append(f'  <text x="332" y="{ry + 8}" fill="{TEXT}" font-family="{FONT}" font-size="10">{val:.3f} ms</text>')

        out.append(f'  <text x="466" y="{y - 4}" fill="{TEXT}" font-family="{FONT}" font-size="12" font-weight="600">{label} (cold build: {cold_ms:,.1f} ms)</text>')
        bw_m = max((mem_mb / 280.0) * 250, 4.0)
        out.append(f'  <rect x="466" y="{y + 6}" width="250" height="18" rx="4" fill="{BG}"/>')
        out.append(f'  <rect x="466" y="{y + 6}" width="{bw_m:.1f}" height="18" rx="4" fill="{PURPLE}"/>')
        out.append(f'  <text x="724" y="{y + 19}" fill="{TEXT}" font-family="{FONT}" font-size="11.5" font-weight="600">{mem_mb:.2f} MB</text>')

    out.append(
        f'  <text x="28" y="{h - 24}" fill="{MUTED}" font-family="{FONT}" font-size="11">'
        f'Invariants at all 3 tiers (1k, 10k, 100k): 0 unsafe leaks | 2/2 distant hidden conflicts caught | 5-hop cascade PASS | 3-tier rename PASS.</text>'
    )
    out.append(
        f'  <text x="28" y="{h - 8}" fill="{MUTED}" font-family="{FONT}" font-size="11">'
        f'At 100k records, macOS process peak RSS (ru_maxrss) is 408.77 MB (including Python runtime and raw record dicts).</text>'
    )
    out.append("</svg>")
    return "\n".join(out) + "\n"


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    charts = {
        "retrieval-precision-waste.svg": chart_retrieval_precision_waste(),
        "qwen-ablation.svg": chart_qwen_ablation(),
        "track1-agy-sweep.svg": chart_track1_agy(),
        "scale-benchmark.svg": chart_scale_benchmark(),
    }
    for filename, svg in charts.items():
        path = ASSETS_DIR / filename
        path.write_text(svg, encoding="utf-8")
        print(f"wrote {path.relative_to(ASSETS_DIR.parent.parent)}")


if __name__ == "__main__":
    main()
