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

**What that means.** "Good vibes" is ambiguous: Eli means lively and atmospheric, the AI guessed relaxed. Rewriting sharpens the *question* but can't judge each *activity's* full context. The next fix should judge the candidates themselves (see section 7).

---

## 7. v3: judge each activity in context, and look wider first (2026-12-10)

**The problem.** For "good vibes", Eli's clearly atmospheric activities ranked far down: semantic put the lantern-lit stroll at #144 and Tonghua night market at #108. Their notes are short and practical, so nothing in the words says "vibey". Eli's point: *a sparse note doesn't mean the activity isn't vibey; look at what the activity is.*

**The answer key (confirmed by Eli).** Seven activities: Lantern-lit riverside stroll (Hoi An), Tonghua night market (Taipei), Gion Matsuri night, Gion at dusk + Pontocho (Kyoto), plus three Eli added: Sunset at Keawakapu Beach, Ningle Terrace at dusk, Shifen sky lantern release. A top-5 list can hold at most 5 of them.

**What I built, in two stages.**
1. **Find candidates.** Semantic and keyword search each pull their top results from turbopuffer.
2. **Judge them.** turbopuffer's built-in reranker (`zeroentropy/zerank-2`) reads each candidate's full note next to the question and shortlists the best 60 places. Then an AI judge (Claude Haiku via OpenRouter, approved by Eli) reads those 60 masked notes and is told explicitly: judge the activity in context, not how many words the note has.

**Step 1: turbopuffer's reranker alone (option A) wasn't enough.** It lifted the lantern stroll to #2, but scored only 1 of 5 on "good vibes" and slipped on the held-out set (16/22 vs semantic's 18/22).

**Step 2: adding the AI judge (option B)** got 3 of 5. But two of Eli's answers could never appear, because **the reranker only reorders what stage 1 finds.** So I measured how many of the 7 even reach it:

| How deep stage 1 looks | Semantic finds | Keyword finds | Both together |
|---|---|---|---|
| top 30 each | 1 of 7 | 1 of 7 | 2 of 7 |
| top 50 each (v3a) | 2 of 7 | 1 of 7 | 3 of 7 |
| top 100 each (v3b) | 4 of 7 | 1 of 7 | 5 of 7 |
| all 276 | 7 of 7 | | 7 of 7 |

**Step 3: look wider.** Going from 50 to 100 deep and letting the judge read 60 instead of 30 places:

| Method | Tuning (of 31) | Held-out (of 22) | "good vibes" (of 5) |
|---|---|---|---|
| Semantic | 26 | 18 | 0 |
| Hybrid (tuned) | 24 | 17 | 0 |
| turbopuffer reranker only | 29 | 16 | 1 |
| v3a: 50 deep, judge reads 30 | 31 | 18–20 | 3 |
| **v3b: 100 deep, judge reads 60 (now in the app)** | **31** | **17–19** | **4** |

Held-out is shown as a range because I ran it 4 times and the AI judge varies by a point or two between runs. The two versions are within that noise of each other and of plain semantic (18), so the wider version didn't hurt the specific searches. For "good vibes", v3b's top 5 in one run was: Lantern-lit stroll, Gwangalli Beach evening walk, Ningle Terrace at dusk, Gion at dusk, Hamoa Beach.

**What still misses.** Tonghua night market and the Shifen lanterns don't make the top 10 even when the judge reads all 224 places. Their notes are about food stalls, a waterfall and a train, so the AI picks evening walks and dusk scenes first. Reading everything (all 276) scored *worse* at the top (3 of 5, not 4), because more choices meant more plausible distractors like a farewell beach dinner. I didn't tune the judge's instructions to force these two in, because that would be fitting the test to the answer.

**Honest caveats.**
- **Small sample.** "Good vibes" is one query with a 7-item key, so 3 → 4 out of 5 is one result moving. Directionally clear, statistically thin.
- **I wrote the judge's instructions after seeing the sparse-note problem**, so the vibes result isn't a blind test. The tuning and held-out sets weren't used to write it, and they didn't drop.
- **Not perfectly repeatable**: the AI judge's order shifts slightly between runs.
- **Cost of the extra step**: about 2–3 seconds per search (vs ~0.1 s for semantic) and an OpenRouter call per search. Masked notes of the top 60 places go to OpenRouter, which Eli approved.
- **At 276 notes you could rerank everything; at real scale you can't.** In a real product with millions of rows, stage 1 has to find the right candidates. The lesson that carries over: measure recall at stage 1 (did the right answers even make the shortlist?) before blaming the ranking.

**The story so far.**
- **v1** was limited by what was written in the notes.
- **v2** sharpened vague *questions* with AI rewriting.
- **v3** judges each *activity* in context, and looks wider before judging. That took "good vibes" from 0 of 5 to 4 of 5 without hurting the specific searches.

**Follow-up check: does every stage see the title? Yes.** Eli asked whether "Shifen sky lantern release" is judged on its title or only its description. Every stage sees the title:
- Keyword, semantic and turbopuffer's reranker all use one `text` field built as "title. description", so the title is part of what's indexed.
- The AI judge gets the title on its own line, plus city, category and the first 300 characters of the note.

So the misses aren't caused by a missing title. They have two real causes:
1. **Stage 1 doesn't fetch it.** Semantic search ranks Shifen #183 of 276 for "good vibes", so it's outside even the 100-deep pool. The words "good vibes" just don't sit close to "lantern release + waterfall" in the embedding.
2. **When the AI does see it, it prefers others.** With all 276 notes reranked and Shifen in the judge's 60, the judge still chose dusk walks and evening scenes for its top 10.

Fixing (1) at this size means reranking everything; fixing (2) means steering the judge toward the answer. I stopped here because of diminishing returns.
