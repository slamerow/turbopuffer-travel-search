"""Compare semantic, tuned hybrid and native reranking against the answer key.

Run:  uv run python eval_rerank.py   -> results/rerank-eval.md
"""

from datetime import datetime

from evaluate import HOLDOUT_SET, TUNING_SET, VIBES_SET, place_of, score
from results_writer import RESULTS_DIR
from search import RERANK_MODEL, ai_judged, build_filters, hybrid, reranked, semantic

METHODS = {
    "Semantic": lambda q, f: semantic(q, f),
    "Hybrid (tuned)": lambda q, f: hybrid(q, f),
    "Reranked (depth 50)": lambda q, f: reranked(q, f, depth=50),
    "Rerank + AI judge (v3a: 50 deep, judge reads 30)": lambda q, f: ai_judged(q, f, candidates=30, depth=50),
    "Rerank + AI judge (v3b: 100 deep, judge reads 60)": lambda q, f: ai_judged(q, f),
}


def main():
    places = place_of()
    lines = ["# Native reranking evaluation", "",
             f"Run {datetime.now():%Y-%m-%d %H:%M}. Reranker `{RERANK_MODEL}` (turbopuffer native) reads each "
             "candidate's full note next to the original question. Hits@5 by place; (1st @n) = rank of first right answer.", ""]
    for label, tests in (("Tuning set", TUNING_SET), ("Held-out set", HOLDOUT_SET),
                         ("Open-ended (Eli's confirmed key, 7 answers; hits@5 can be at most 5)", VIBES_SET)):
        lines += [f"## {label}", "", "| Test | Query | " + " | ".join(METHODS) + " |", "|---|---|" + "---|" * len(METHODS)]
        tot = {m: [0, 0, 0.0] for m in METHODS}
        for title, q, fd, expected in tests:
            cells = []
            for m, fn in METHODS.items():
                res = fn(q, build_filters(**fd))
                if res.error:
                    raise SystemExit(f"{m}: {res.error}")
                h, p, first = score(res.rows, expected, places)
                tot[m][0] += h; tot[m][1] += p; tot[m][2] += (1 / first if first else 0)
                cells.append(f"{h}/{p}" + (f" (1st @{first})" if first else " (none)"))
            lines.append(f"| {title} | `{q}` | " + " | ".join(cells) + " |")
        lines.append("| **Total** | | " + " | ".join(
            f"**{v[0]}/{v[1]}**, MRR {v[2] / len(tests):.2f}" for v in tot.values()) + " |")
        lines.append("")
        print(label, {m: f"{v[0]}/{v[1]} MRR {v[2] / len(tests):.2f}" for m, v in tot.items()})
    RESULTS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / "rerank-eval.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
