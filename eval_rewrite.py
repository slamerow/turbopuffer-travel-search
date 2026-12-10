"""Measure v2 query rewriting against the same answer key.

For each of the 16 test queries: score keyword / semantic / hybrid on the original words,
then on the AI-rewritten words. Also reports what the "only when not confident" policy
would do. Prints the rewrites for a few open-ended queries (no answer key for those).
Writes results/rewrite-eval.md.

Run:  uv run python eval_rewrite.py
"""

from datetime import datetime

from evaluate import HOLDOUT_SET, TUNING_SET, place_of, score
from results_writer import RESULTS_DIR
from rewrite import LOW_CONFIDENCE, MODEL, is_low_confidence, rewrite_query
from search import build_filters, hybrid, keyword, semantic

METHODS = {"Keyword": keyword, "Semantic": semantic, "Hybrid (tuned)": hybrid}
OPEN_ENDED = ["vibey atmosphere or experience", "somewhere fun", "chill", "something memorable for a rainy day"]


def run(q, f, expected, places):
    return {name: score(fn(q, f).rows, expected, places)[0] for name, fn in METHODS.items()}


def main():
    places = place_of()
    lines = [f"# Query rewriting (v2) evaluation", "",
             f"Run {datetime.now():%Y-%m-%d %H:%M}. Rewrite model `{MODEL}` via OpenRouter; it sees only the query "
             f"text. Low-confidence trigger: best semantic distance > {LOW_CONFIDENCE}. Hits@5 by place against the "
             "answer key Eli approved.", "",
             "| Test | Original query | Rewritten query | Triggered? | Keyword | Semantic | Hybrid |", "|---|---|---|---|---|---|---|"]
    tot = {k: {"orig": 0, "rw": 0, "policy": 0} for k in METHODS}
    possible = 0
    for title, q, fd, expected in TUNING_SET + HOLDOUT_SET:
        f = build_filters(**fd)
        sem = semantic(q, f)
        trig = is_low_confidence(sem)
        rw = rewrite_query(q)
        o, r = run(q, f, expected, places), run(rw, f, expected, places)
        possible += score([], expected, places)[1]
        cells = []
        for k in METHODS:
            tot[k]["orig"] += o[k]
            tot[k]["rw"] += r[k]
            tot[k]["policy"] += r[k] if trig else o[k]
            cells.append(f"{o[k]} → {r[k]}")
        lines.append(f"| {title} | `{q}` | {rw} | {'yes' if trig else 'no'} | " + " | ".join(cells) + " |")
        print(f"{title:32} trig={trig!s:5} {o} -> {r}")
    lines += ["", f"**Totals (hits@5 out of {possible}):**", "",
              "| Method | Original words | Always rewrite | Rewrite only when not confident |", "|---|---|---|---|"]
    for k, v in tot.items():
        lines.append(f"| {k} | {v['orig']} | {v['rw']} | {v['policy']} |")
    lines += ["", "## Open-ended queries (no answer key: judge by eye)", ""]
    for q in OPEN_ENDED:
        rw = rewrite_query(q)
        before = [r["title"] for r in semantic(q).rows]
        after = [r["title"] for r in semantic(rw).rows]
        b_best, a_best = semantic(q).rows[0]["score"], semantic(rw).rows[0]["score"]
        lines += [f"**`{q}`** → *{rw}*", "",
                  f"- Before (semantic, best distance {b_best:.2f}): " + " · ".join(before),
                  f"- After (semantic, best distance {a_best:.2f}): " + " · ".join(after), ""]
    RESULTS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / "rewrite-eval.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[-4 * len(OPEN_ENDED) - 8:]))


if __name__ == "__main__":
    main()
