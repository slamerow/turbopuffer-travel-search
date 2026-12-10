"""Try different ways of blending keyword + semantic rankings and score each one.

Tunes on the 10 original queries, then checks the default and the winner on 6 held-out
queries the tuning never saw. Writes results/hybrid-tuning.md.

Run:  uv run python tune_hybrid.py
"""

import itertools
from datetime import datetime

from evaluate import HOLDOUT_SET, TUNING_SET, place_of, score
from results_writer import RESULTS_DIR
from search import DEFAULT_HYBRID, HybridConfig, build_filters, hybrid, semantic

GRID = [HybridConfig(sw, kw, rc, d) for (sw, kw), rc, d in itertools.product(
    [(1, 1), (2, 1), (3, 1), (1, 2)], [60, 20], [20, 10])]


def evaluate(config, tests, places):
    hits = possible = 0
    rr = 0.0
    for _title, q, f, expected in tests:
        res = hybrid(q, build_filters(**f), config=config)
        if res.error:
            raise SystemExit(res.error)
        h, p, first = score(res.rows, expected, places)
        hits, possible, rr = hits + h, possible + p, rr + (1 / first if first else 0)
    return hits, possible, rr / len(tests)


def semantic_baseline(tests, places):
    hits = possible = 0
    for _t, q, f, expected in tests:
        h, p, _ = score(semantic(q, build_filters(**f)).rows, expected, places)
        hits, possible = hits + h, possible + p
    return hits, possible


def main():
    places = place_of()
    rows = []
    for cfg in GRID:
        h, p, mrr = evaluate(cfg, TUNING_SET, places)
        rows.append((h, mrr, cfg, p))
        print(f"{cfg.label():55} hits {h}/{p}  MRR {mrr:.2f}")
    rows.sort(key=lambda r: (r[0], r[1]), reverse=True)
    best = rows[0][2]

    lines = ["# Hybrid tuning", "",
             f"Run {datetime.now():%Y-%m-%d %H:%M}. Scored by place, top 5. **MRR** (mean reciprocal rank): "
             "1.0 means the first result was always right; 0.5 means a right answer was typically at #2.", "",
             "## Tuning set (the 10 Phase 1 queries)", "",
             "| Blend | Hits@5 | MRR |", "|---|---|---|"]
    for h, mrr, cfg, p in rows:
        tag = " ← default" if cfg == DEFAULT_HYBRID else (" ← best" if cfg == best else "")
        lines.append(f"| {cfg.label()}{tag} | {h}/{p} | {mrr:.2f} |")

    lines += ["", "## Held-out check (6 new queries, never used for tuning)", "",
              "| Method | Hits@5 | MRR |", "|---|---|---|"]
    for name, cfg in (("Hybrid, default", DEFAULT_HYBRID), ("Hybrid, tuned", best)):
        h, p, mrr = evaluate(cfg, HOLDOUT_SET, places)
        lines.append(f"| {name} ({cfg.label()}) | {h}/{p} | {mrr:.2f} |")
        print(f"HOLDOUT {name}: {h}/{p} MRR {mrr:.2f}")
    sh, sp = semantic_baseline(HOLDOUT_SET, places)
    lines.append(f"| Semantic only (for reference) | {sh}/{sp} | – |")
    print(f"HOLDOUT semantic only: {sh}/{sp}")

    RESULTS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / "hybrid-tuning.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nBest on tuning set: {best.label()}\nWrote {RESULTS_DIR / 'hybrid-tuning.md'}")


if __name__ == "__main__":
    main()
