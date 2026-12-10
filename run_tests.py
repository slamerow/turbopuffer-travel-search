"""Run every test query, score each method against the answers written down in advance,
and write a scorecard plus side-by-side results.

Outputs (in results/):
  scorecard.md / scorecard.json  -> the summary table (the app's Scorecard tab reads the JSON)
  test-run-<time>.md             -> full side-by-side results for every query

Run:  uv run python run_tests.py
"""

import json
from datetime import datetime

from evaluate import HOLDOUT_SET, TUNING_SET, place_of, score
from results_writer import RESULTS_DIR, render
from search import DEFAULT_HYBRID, TUNED_HYBRID, build_filters, hybrid, keyword, search_all, semantic
from tpuf_client import NAMESPACE, REGION

METHODS = {
    "Keyword": lambda q, f: keyword(q, f),
    "Semantic": lambda q, f: semantic(q, f),
    "Hybrid (default)": lambda q, f: hybrid(q, f, config=DEFAULT_HYBRID),
    "Hybrid (tuned)": lambda q, f: hybrid(q, f, config=TUNED_HYBRID),
}


def scorecard(tests, places):
    table = []
    for title, q, f, expected in tests:
        row = {"test": title, "query": q, "filters": f, "methods": {}}
        for name, fn in METHODS.items():
            res = fn(q, build_filters(**f))
            if res.error:
                raise SystemExit(f"{name} failed on {q!r}: {res.error}")
            hits, possible, first = score(res.rows, expected, places)
            row["methods"][name] = {"hits": hits, "possible": possible, "first": first}
        table.append(row)
    return table


def totals(table):
    out = {}
    for name in METHODS:
        hits = sum(r["methods"][name]["hits"] for r in table)
        possible = sum(r["methods"][name]["possible"] for r in table)
        mrr = sum(1 / r["methods"][name]["first"] if r["methods"][name]["first"] else 0 for r in table) / len(table)
        out[name] = {"hits": hits, "possible": possible, "mrr": round(mrr, 2)}
    return out


def md_table(table, tot):
    names = list(METHODS)
    lines = ["| Test | Query | " + " | ".join(names) + " |", "|---|---|" + "---|" * len(names)]
    for r in table:
        cells = []
        for n in names:
            m = r["methods"][n]
            cells.append(f"{m['hits']}/{m['possible']}" + (f" (1st @{m['first']})" if m["first"] else " (none)"))
        lines.append(f"| {r['test']} | `{r['query']}` | " + " | ".join(cells) + " |")
    lines.append("| **Total** | | " + " | ".join(
        f"**{tot[n]['hits']}/{tot[n]['possible']}**, MRR {tot[n]['mrr']}" for n in names) + " |")
    return "\n".join(lines)


def main():
    places = place_of()
    tuning, holdout = scorecard(TUNING_SET, places), scorecard(HOLDOUT_SET, places)
    t_tot, h_tot = totals(tuning), totals(holdout)
    RESULTS_DIR.mkdir(exist_ok=True)
    now = datetime.now()
    json.dump({"run_at": f"{now:%Y-%m-%d %H:%M}", "tuned": TUNED_HYBRID.label(), "default": DEFAULT_HYBRID.label(),
               "tuning": {"rows": tuning, "totals": t_tot}, "holdout": {"rows": holdout, "totals": h_tot}},
              open(RESULTS_DIR / "scorecard.json", "w"), indent=1)

    intro = (f"Run {now:%Y-%m-%d %H:%M}, namespace `{NAMESPACE}`, region `{REGION}`. Repeat visits grouped "
             "(one result per place). **Hits** = how many of the places I'd marked relevant in advance appear in "
             "the top 5, out of the most possible. **1st @n** = position of the first right answer. **MRR** = average "
             "of 1/position of the first right answer (1.0 = always first). Small, hand-labelled sample: "
             "a sanity check, not a benchmark.\n\n"
             f"Hybrid default = {DEFAULT_HYBRID.label()}. Hybrid tuned = {TUNED_HYBRID.label()}, chosen on the tuning "
             "set only.")
    (RESULTS_DIR / "scorecard.md").write_text(
        f"# Scorecard\n\n{intro}\n\n## Tuning set (10 Phase 1 queries)\n\n{md_table(tuning, t_tot)}\n\n"
        f"## Held-out set (6 queries never used for tuning)\n\n{md_table(holdout, h_tot)}\n", encoding="utf-8")

    sections = []
    for title, q, f, expected in TUNING_SET + HOLDOUT_SET:
        sections.append(render(q, f, search_all(q, **f), expected, title))
    (RESULTS_DIR / f"test-run-{now:%Y%m%d-%H%M%S}.md").write_text(
        f"# Side-by-side results ({now:%Y-%m-%d %H:%M})\n\nGrouped by place; hybrid uses the tuned blend. "
        "✅ = marked relevant in advance.\n\n" + "\n".join(sections), encoding="utf-8")

    for label, tot in (("TUNING", t_tot), ("HOLDOUT", h_tot)):
        print(label, {n: f"{v['hits']}/{v['possible']} MRR {v['mrr']}" for n, v in tot.items()})
    print(f"Wrote {RESULTS_DIR}/scorecard.md, scorecard.json and the side-by-side file")


if __name__ == "__main__":
    main()
