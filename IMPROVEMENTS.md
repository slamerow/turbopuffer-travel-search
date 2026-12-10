# IMPROVEMENTS.md

A running log of what I noticed, what I changed, and what happened, using real numbers from `run_tests.py` and `tune_hybrid.py` only. Newest entries at the bottom.

**How it's measured:** I wrote down the right answers for each test query *before* running it. "Hits" counts how many of those right places show up in the top 5. "MRR" (mean reciprocal rank) measures how high the first right answer lands, where 1.0 means it was always #1. There are 10 **tuning** queries (the original Phase 1 set) and 6 **held-out** queries. I wrote the held-out queries before any tuning and never tuned on them, so they're the fairer test. With 16 hand-labelled queries on 276 activities, this is a sanity check, not a benchmark.

---

## 1. Repeat visits were crowding out results

**What we saw.** The same place on different days was stored as separate activities. "Big Brother Mouse" (5 visits) filled all 5 result slots in every method. The two identical onsen evenings took 2 slots with exactly the same score. Across all 16 test queries and three methods, **17 of 226 result slots** were spent on a place already shown higher up.

**What we changed.**
- Each activity now carries a `place_key` (city + cleaned-up title, so "Big Brother Mouse – second visit" groups with "Big Brother Mouse") and a `visit_count`.
- Searches use turbopuffer's built-in diversification, `limit={"per": {"attributes": ["place_key"], "limit": 1}, "total": 5}`, to return one result per place.
- The app shows a "visited 5×" tag, and there's a switch to turn grouping off for comparison.

**After.** **0 of 225** slots went to repeats. Big Brother Mouse now takes one slot, and four other results get a chance.

**Gotcha worth telling an engineer.** My first version grouped *inside* each half of the hybrid search. Keyword kept one visit of Big Brother Mouse and semantic kept a *different* one. The ranking merge treated them as two unrelated documents, split the credit, and the place fell from #1 to #3. The fix is to merge first, then group. (Logged in FRICTION.md.)

---

## 2. Hybrid search was losing to semantic search

**What we saw.** Out of the box, hybrid scored **21/31** on the tuning set. Semantic alone scored **26/31**. Keyword's confident mistakes ("spring rolls" for "hot spring", a pizza lunch for "learn to cook") got as much credit in the merge as semantic's good answers.

**What we changed.** I tried 16 blends of turbopuffer's ranking merge (Reciprocal Rank Fusion). The blends varied three settings: how much to trust each method (1:1, 2:1, 3:1, 1:2), how steeply rank matters (60 vs 20), and how many candidates each method contributes (20 vs 10). I chose the winner on the tuning set only. It was **semantic weighted 2:1 over keyword, with 10 candidates each**.

**After.**

| | Tuning set (10 queries) | Held-out set (6 queries) |
|---|---|---|
| Keyword only | 13/31, MRR 0.78 | 15/22, MRR 0.72 |
| Semantic only | **26/31, MRR 1.00** | **18/22, MRR 0.92** |
| Hybrid, default blend | 21/31, MRR 0.88 | 16/22, MRR 0.83 |
| Hybrid, tuned blend | 24/31, MRR 0.95 | 17/22, MRR 0.92 |

- **Tuning helped, including on queries it never saw.** On the held-out set, hybrid went from 16 to 17 right answers, and its first right answer moved up (MRR 0.83 to 0.92).
- **It didn't beat semantic alone on this data.** Semantic was still slightly ahead (18 vs 17 held-out).
- **Trusting keyword more (1:2) made it worse,** at 18/31 on the tuning set.

**Honest read.** On short, descriptive travel notes, meaning matters more than exact words, so semantic search does most of the work. Hybrid's job is insurance for queries embeddings handle badly, like rare names, codes, SKUs or exact phrases. My queries didn't include many of those, because the place names were also understood by the embedding model. A fairer test of hybrid would add queries like that.

---

## Ideas not yet tried

- A reranking model on the merged top 20. turbopuffer supports this (`rerank_by` with a model), but it's an extra paid call, so it needs approval first.
- Dropping keyword results with very low BM25 scores before merging, so weak keyword matches can't get in.
- Queries with exact codes or rare names, to test where hybrid should win.
