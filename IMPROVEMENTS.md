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

---

## 3. Answer key reviewed by the person who took the trip

**What we saw.** Claude wrote the answer key (the expected results for all 16 test queries) before any search ran, but Claude wasn't on the trip.

**What we changed.** Eli reviewed every query's expected results on 2026-12-10 and approved them without changes.

**After.** Scores are unchanged. The difference is who stands behind them: the relevance judgements now come from the person who was there.

---

## 4. Open-ended "vibe" queries (exploration, no answer key)

**What we tried.** `vibey atmosphere or experience`, grouped results, tuned hybrid.

**What we saw.**
- **Keyword** matched the literal word "vibe" in notes: a pool club, Sunday Walking Street, an aerial yoga class, "Afternoon at Beach or Pool". These were accidental matches on the word, not on what the query meant.
- **Semantic** returned a scattered mix: a childcare block in Ubud, the Hoi An lantern stroll, "Slow afternoon". Its best match scored a distance of 0.69. Specific queries usually scored 0.30–0.60, so 0.69 means nothing was a strong match.
- **Hybrid** inherited both problems.

**Rewording it** as `lively evening atmosphere with lanterns and music` gave coherent results from every method: Gion Matsuri at night, Gion at dusk + Pontocho, Ningle Terrace at dusk, the cruise's evening karaoke. **Semantic** and **hybrid** put a Gion Matsuri night first.

**Read.** "Vibe" is personal. The data is mostly planning notes, so they say *what* and *when*, rarely *how it felt*. Search can only find feelings that someone wrote down. Describing the vibe you want works far better than asking for "vibey."

---

## 5. v2: AI query rewriting for vague searches

**What we saw (v1's limit).** The uploaded notes are mostly logistics ("pickup at [time], bring cash"), not how places felt. So mood-style searches like "vibey atmosphere or experience" had nothing to match against. Semantic search returned a scattered mix, and its best match was weak, at distance 0.69.

**What we changed.** When semantic search isn't confident (best match distance above 0.65), a small AI model (`anthropic/claude-haiku-5.5` via OpenRouter) rewrites the user's words into a concrete description. turbopuffer then searches again with that description. The app also has a "✨ Sharpen this search" button.
- The AI sees **only the search words**, never trip data or results.
- It never answers; it only rephrases.
- The app shows the original and sharpened results one above the other.
- This adds an AI step that the original brief ruled out (it said "no chatbot"). Eli approved the change.

**Results on vague queries** (no answer key, so judged by eye plus best-match distance):

| Query | Best distance before → after | Top results after rewriting |
|---|---|---|
| vibey atmosphere or experience | 0.69 → 0.51 | Lantern-lit riverside stroll, Tonghua night market, Gion at dusk + Pontocho, Ningle Terrace at dusk |
| somewhere fun | 0.59 → 0.45 | Sunset deck party, village day boat, aerial yoga, a farm visit, a cooking class |
| chill | 0.67 → 0.46 | Yanaka + Kayaba Coffee, Kasai Rinkai Park, Slow afternoon, Shimokitazawa wander |
| something memorable for a rainy day | 0.65 → 0.62 | Still weak: the notes rarely mention indoor or rain |

Distances before and after come from different query text, so they're a rough signal of a closer match, not a strict score.

**Results on the 16 answer-keyed queries** (hits@5 out of 53, by place):

| Method | Original words | Always rewrite | Rewrite only when not confident |
|---|---|---|---|
| Keyword | 28 | 29 | 30 |
| Semantic | 44 | **34** | 43 |
| Hybrid (tuned) | 41 | 37 | 42 |

**Honest read.**
- **Rewriting helps vague queries and hurts specific ones.** Rewriting everything dropped semantic from 44 to 34. The AI turned "relaxing hot spring bath" into "steam rising over warm mineral water…" and lost the onsen rows. It also turned "scenic train or boat ride" into a long scene description that scored 0 of 5.
- **So rewriting is gated on low confidence.** With that gate, the specific queries were roughly unchanged (semantic 44 → 43, hybrid 41 → 42, keyword 28 → 30). Only "temple" and "museum" triggered it.
- **The trigger is imperfect.** One-word queries look "weak" even when they're fine, and "somewhere fun" (0.59) didn't trigger even though it's vague. The button covers those cases.
- **The story:** v1 was limited by what was written in the notes. v2 sharpens the *question* instead of rewriting the *data*. It's worth doing only for vague questions, and knowing when a question is vague is the hard part.

---

## 6. Correction: "good vibes" screenshot vs my check (2026-12-10)

**What happened.** I reported that "Slow afternoon" ranked #10 for "good vibes", with all top matches between 0.74 and 0.78. Eli's screenshot of the app showed it at #3 with 0.546. Both were real, but they showed different searches:
- My check ran the **original words**, "good vibes". The best match was 0.738, which is above the 0.65 threshold, so the app automatically ran an AI rewrite.
- Eli's screenshot showed the **AI-sharpened results** under the "✨ AI-sharpened search" heading. The rewrite read "good vibes" as *relaxed and unhurried* ("sunset beach walks, slow garden strolls, lazy afternoons…"). That's why a "Slow afternoon" note matches well there.

**Also observed.** The rewrite is not repeatable. Two runs gave two different phrasings, and the Tonghua night market ranked #5 on one run and #29 on the other. The app doesn't make it obvious enough which grid you're looking at.

**What that means.** "Good vibes" is ambiguous: Eli means lively and atmospheric, the AI guessed relaxed. Rewriting sharpens the *question* but can't judge each *activity's* full context. The next fix should judge the candidates themselves (see section 7, pending Eli's approval).
