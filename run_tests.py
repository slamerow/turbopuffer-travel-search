"""Run the 10 agreed test queries and write one side-by-side results file.

Expected relevant records were written down in Phase 1, before any search ran.
Run:  uv run python run_tests.py
"""

from datetime import datetime

from results_writer import RESULTS_DIR, render
from search import search_all
from tpuf_client import NAMESPACE, REGION

TESTS = [
    ("1. Exact name", "Fushimi Inari", {}, ["a0060"]),
    ("2. Exact name, repeated activity", "Big Brother Mouse", {}, ["a0163", "a0166", "a0169", "a0174", "a0178"]),
    ("3. Conceptual (data says 'onsen')", "relaxing hot spring bath", {}, ["a0073", "a0075", "a0077", "a0130"]),
    ("4. Conceptual", "ethical place to see rescued animals", {}, ["a0141", "a0170", "a0211", "a0213"]),
    ("5. Conceptual", "learn to cook local dishes", {}, ["a0146", "a0160", "a0235", "a0196"]),
    ("6. Conceptual", "hands-on fabric dyeing workshop", {}, ["a0095", "a0167", "a0234", "a0148"]),
    ("7. Name + concept", "Taipei night market street food", {}, ["a0123", "a0129", "a0127"]),
    ("8. Name + concept", "handmade knives like Kappabashi", {}, ["a0094", "a0349", "a0351"]),
    ("9. Keyword + filter", "beach", {"country": "Vietnam"}, ["a0222", "a0224", "a0200", "a0201"]),
    ("10. Keyword + filters", "temple", {"country": "Japan", "category": "temple_shrine"},
     ["a0060", "a0062", "a0065", "a0069", "a0093", "a0103"]),
]


def precision(rows, expected):
    return sum(1 for r in rows if r["id"] in expected)


def main():
    RESULTS_DIR.mkdir(exist_ok=True)
    sections, summary = [], ["| Test | Query | Keyword hits@5 | Semantic hits@5 | Hybrid hits@5 | Possible |",
                             "|---|---|---|---|---|---|"]
    for title, query, filters, expected in TESTS:
        results = search_all(query, **filters)
        sections.append(render(query, filters, results, expected, title))
        hits = [precision(results[m].rows, expected) for m in ("keyword", "semantic", "hybrid")]
        possible = min(5, len(expected))
        summary.append(f"| {title} | `{query}` | {hits[0]} | {hits[1]} | {hits[2]} | {possible} |")
        print(f"{title:40} kw={hits[0]} sem={hits[1]} hyb={hits[2]} / {possible}")

    path = RESULTS_DIR / f"test-run-{datetime.now():%Y%m%d-%H%M%S}.md"
    path.write_text(
        f"# Test run: {datetime.now():%Y-%m-%d %H:%M}\n\nNamespace `{NAMESPACE}`, region `{REGION}`. "
        "✅ = a record I'd marked relevant in Phase 1, before running anything. "
        "\"Hits@5\" = how many of the top 5 were on that list. It's a sanity check on ~276 documents, "
        "not a benchmark.\n\n## Summary\n\n" + "\n".join(summary) + "\n\n## Side-by-side results\n\n"
        + "\n".join(sections), encoding="utf-8")
    print(f"\nWrote {path}")


if __name__ == "__main__":
    main()
