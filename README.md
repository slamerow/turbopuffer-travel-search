# Travel search with turbopuffer: keyword vs semantic vs hybrid, then reranking

A small, hands-on experiment. I loaded 276 activities from a real (privacy-masked) five-month family trip into [turbopuffer](https://turbopuffer.com). Then I ran the same queries three ways: keyword (BM25), semantic (vector), and hybrid (both, fused with Reciprocal Rank Fusion). I also ran them with and without metadata filters (country, city, category). Later versions added AI query rewriting (v2) and turbopuffer's native reranker plus an AI judge (v3).

I built it to understand the product firsthand: the developer experience, how the search methods behave, and where the trade-offs are. **It is not a benchmark.** With only 276 documents, it says nothing about scale, cost or performance.

## What's here

| File | What it does |
|---|---|
| `prepare_data.py` | Joins the private Activities + Legs CSVs on `leg_id`, drops excluded rows and masks private details. It then runs a strict privacy check that blocks output if anything suspicious remains. It writes the clean file **outside** the repo. |
| `ingest.py` | Uploads to turbopuffer namespace `eli-travel-search-v1`. Safe to re-run: activity IDs are the document IDs, so re-running overwrites instead of duplicating. |
| `search.py` | The three methods plus filters and repeat-visit grouping, with clear error messages. `uv run python search.py your query` works from the terminal. |
| `app.py` | Streamlit UI: a search box, filters, the top 5 from each method side by side, and a Scorecard tab. `Travel Search.command` launches it with a double-click on a Mac. |
| `evaluate.py` | The 16 test queries (10 tuning + 6 held-out) with the right answers written down in advance, plus scoring. |
| `run_tests.py` | Scores every method against those answers (`results/scorecard.md`) and writes side-by-side results. |
| `tune_hybrid.py` | Tries 16 ways of blending keyword and semantic rankings, picks the best on the tuning set, and checks it on the held-out set. |
| `rewrite.py` / `eval_rewrite.py` | v2: optional AI query rewriting for vague searches, and its evaluation. |
| `eval_rerank.py` | v3: turbopuffer's native reranker and the AI judge, scored on all three answer sets. |
| `IMPROVEMENTS.md` | What I noticed, what I changed, and before/after numbers. |
| `FRICTION.md` | Live log of what confused or surprised me in the docs, SDK and setup. |
| `EXPLAINER.md` | One-page plain-English explainer and likely interview questions. |

## Setup

Requires [uv](https://docs.astral.sh/uv/), which installs Python 3.12 for you. The turbopuffer SDK needs Python 3.11+.

```bash
cp .env.example .env          # then paste your key after TURBOPUFFER_API_KEY=
uv sync
uv run python prepare_data.py # needs the private CSVs; set RAW_DATA_DIR in .env if they live elsewhere
uv run python ingest.py
uv run streamlit run app.py   # opens http://localhost:8501
```

Optional: add `OPENROUTER_API_KEY=` to `.env` for the v2 "✨ Sharpen" button and the v3 ⭐ Reranked column. Without it, those two features show an error message and everything else works.

## Architecture (deliberately minimal)

```
private CSVs ──prepare_data.py──▶ clean_activities.jsonl (outside repo, reviewed by hand)
                                        │
                                   ingest.py (batches of 100)
                                        ▼
                     turbopuffer namespace, region aws-us-east-1
                     one `text` field = full_text_search (BM25)
                                     + embed (nvidia/nemotron-3-embed-8b, 1024 dims)
                     filterable: country, city, category
                                        ▲
                        search.py ◀── app.py (Streamlit) / run_tests.py
```

- **One text field, three methods.** `text` is the title plus the masked description. The schema marks it for both BM25 indexing and native embedding. turbopuffer creates the vectors itself: for documents when they're written, and for queries through `("Embed", query)`. That guarantees the same model on both sides, with no separate embedding API or local model.
- **Hybrid** sends one `multi_query` with two sub-queries (vector and BM25, same filters) and `rerank_by=("RRF", ...)`. Out of the box that's 20 candidates each with equal weight; the tuned version the app uses by default takes 10 each and weights semantic 2:1. turbopuffer fuses them on the server. Each document gets 1/(60 + rank) points from each list it appears in, and the points are added up.
- **Privacy.**
  - Excluded: flight, check-in and admin rows (83), plus rows mentioning two specific people (4).
  - Masked as `[name]`, `[time]` and so on: names, initials, times, prices, codes, flight numbers, phone numbers, emails, links, street addresses and lodging names.
  - Never sent: the dates, times, location-name, address, URL and separate `notes` columns, and all flight details. Only the title, masked description, category, country and city are uploaded.
  - v3 only: the masked title and description of up to 60 candidate places go to an AI model via OpenRouter for judging. The v2 rewrite sends only the search words.
  - A second scanner fails the build if anything slips through, printing only IDs and rule names. Raw and cleaned data never enter Git.

## Results: the 10 test queries

I wrote down which records *should* come back for each query **before** running any search. "Hits" means how many of the top 5 were on that list. `run_tests.py` produces the full side-by-side output.

| # | Query | Filter | Keyword | Semantic | Hybrid | Max |
|---|---|---|---|---|---|---|
| 1 | Fushimi Inari | – | 1 | 1 | 1 | 1 |
| 2 | Big Brother Mouse | – | 5 | 5 | 5 | 5 |
| 3 | relaxing hot spring bath | – | 1 | **4** | 3 | 4 |
| 4 | ethical place to see rescued animals | – | 1 | 2 | **3** | 4 |
| 5 | learn to cook local dishes | – | 1 | **3** | 1 | 4 |
| 6 | hands-on fabric dyeing workshop | – | 1 | **3** | 1 | 4 |
| 7 | Taipei night market street food | – | 0 | **3** | 2 | 3 |
| 8 | handmade knives like Kappabashi | – | 3 | 3 | 3 | 3 |
| 9 | beach | country = Vietnam | 2 | 3 | 3 | 4 |
| 10 | temple | Japan + temple_shrine | 3 | 5 | 5 | 5 |

These first-pass numbers count rows and use the out-of-the-box hybrid blend. For the later scoring by place, the tuned hybrid and 6 held-out queries, see **Improvements** below.

## Observations (what I actually saw)

**Keyword (BM25) was the most precise on exact names.** For "Fushimi Inari", BM25 returned exactly one result, the right one, and stopped. Semantic and hybrid also ranked it first, but filled the rest of the list with other Kyoto temples. For an exact-name lookup, "nothing else matches" is the honest answer.

**Keyword failed on meaning and was fooled by shared words.** For "relaxing hot spring bath", it ranked a *spring rolls* cooking class first. The Hakone onsen rows never say "hot spring", so BM25 couldn't find them. For "ethical place to see rescued animals", it pulled in an egg-coffee café.

**Semantic search was best on most conceptual queries** (3, 5, 6, 7; hybrid edged it on 4). It found the onsen rows from "hot spring", the bear and primate sanctuaries from "rescued animals", and the batik and eco-printing classes from "fabric dyeing". On query 7 it put all three Taipei food spots first, even though "Taipei" appears only in the city field, not in the searchable text. My guess, which I haven't verified, is that the model knows Raohe and Yongkang are in Taipei.

**Semantic search never says "no match."** It always returns the 5 nearest documents, relevant or not. For the hot-spring query, its 5th result was "Slow afternoon" in Madrid.

**Hybrid did not always improve relevance.** It was the best method once (query 4) and tied on the easy queries (1, 2, 8, 9, 10). It did *worse* than semantic alone on four queries (3, 5, 6 and 7), most sharply on 5 and 6.

The reason is how RRF works: the #1 keyword result gets as many points as the #1 semantic result. So when keyword's top picks are noise, they get promoted, like a pizza lunch for "cook", or a cheese workshop and a tailor fitting for "workshop".

Weighting semantic 2:1 (`rerank_by=("RRF", {"weights": [2, 1]})`) improved queries 3, 5 and 7, made 4 worse, and didn't fix 6. No single weight is right; it depends on the data and the queries.

**Filters were the most reliable way to improve relevance.** Adding `city = Taipei` to query 7 put all three Taipei food spots in the top 3 for *every* method. That includes keyword, which scored 0 without the filter. With `country = Japan` and `category = temple_shrine`, semantic and hybrid got 5 of 5. Filtering and ranking happen in one query, with no second step.

**Repeated activities crowd the results.** "Big Brother Mouse" (5 visits) fills all five slots in every method, which leaves no room for anything else. The two identical "Long onsen + kaiseki dinner" rows got *identical* semantic scores and took two slots. **Fixed afterwards:** results are now grouped by place with turbopuffer's `limit.per` diversification. See IMPROVEMENTS.md.

**Latency (informational only).** Every query reported turbopuffer's own `cache_temperature: hot`. Round trips from a Mac on home Wi-Fi to aws-us-east-1 were mostly 60–200 ms, with one outlier around 440 ms. I never saw a cold query, so I can't say anything about cold-start behavior.

## Improvements after the first pass (details in IMPROVEMENTS.md)

Scored by place, top 5, against answers written down in advance:

| | Tuning set (10 queries) | Held-out set (6 queries) |
|---|---|---|
| Keyword only | 13/31 | 15/22 |
| Semantic only | **26/31** | **18/22** |
| Hybrid, default blend | 21/31 | 16/22 |
| Hybrid, tuned (semantic 2:1, 10 candidates each) | 24/31 | 17/22 |

1. **Grouping repeat visits** cut result slots wasted on already-shown places from 17 of 226 to 0.
2. **Tuning the hybrid blend** closed most of the gap to semantic search and held up on queries it never saw (16 to 17 held-out). It still didn't beat semantic alone on this data, where meaning matters more than exact words.

## v2: AI query rewriting for vague searches

**v1's limit:** the notes are mostly logistics, so mood-style questions ("vibey", "chill") had little to match. **v2** sends *only the search words* to a small AI model (`anthropic/claude-haiku-5.5` via OpenRouter). The model rewrites them into a concrete description, and turbopuffer searches again. The AI never sees trip data and never answers the question itself. It's optional (`OPENROUTER_API_KEY` in `.env`) and runs when you click "✨ Sharpen this search". I first tried running it automatically whenever semantic search looked unconfident, but that signal was unreliable (see below), so it's now on demand.

Measured (`eval_rewrite.py`, full table in IMPROVEMENTS.md):
- **Vague queries:** rewriting clearly helped. "vibey atmosphere or experience" went from a scattered mix to the lantern-lit stroll, a night market and Gion at dusk. "Chill" found cafés, parks and quiet neighborhood walks.
- **Specific queries:** rewriting *everything* hurt. Semantic fell from 44 to 34 hits out of 53, because the AI embellished good queries. Rewriting only when not confident left them roughly unchanged (43/53).
- **When to rewrite** is the hard part. Raw distance is a blunt signal for "vague": one-word queries look weak even when they're fine.

## v3: judging each activity in context

v2 helped vague *questions*, but "good vibes" still missed my most atmospheric activities (a lantern-lit riverside stroll, Ningle Terrace at dusk), because their notes are short and practical. A sparse note doesn't mean a dull activity. v3 adds a two-stage search, shown as the ⭐ Reranked column in the app:
1. Semantic and keyword search each pull their top 100 from turbopuffer.
2. turbopuffer's native reranker (`zeroentropy/zerank-2`) shortlists the best 60 places. Then an AI judge (Claude Haiku via OpenRouter) reads those masked notes and orders them, judging the activity in context rather than the length of the note.

Measured (`eval_rerank.py`, details in IMPROVEMENTS.md section 7), hits in the top 5:
- **"good vibes"** (my 7-item answer key; at most 5 fit in a top 5): semantic 0, reranker alone 1, v3 **4**.
- **Specific searches didn't regress:** tuning 31/31 (semantic 26), held-out 17–19 across 4 runs (semantic 18).
- **The key lesson: the reranker only reorders what stage 1 finds.** At 50 results per method, only 3 of the 7 right answers reached it; at 100, 5 did. Measure that first.
- **Costs:** about 2–3 seconds per search instead of ~0.1 s, plus an OpenRouter call that sends masked notes for up to 60 places.
- **Still missed:** the Shifen sky lanterns and Tonghua night market. Semantic search ranks Shifen 183rd of 276 for "good vibes", and even when shown both, the AI judge preferred dusk walks. I didn't tune the judge's instructions to force them in, since that would fit the test to the answer.

## Open-ended query example: "vibey atmosphere or experience"

This query has no answer key (only "good vibes" does), so this is exploration, not scoring. It describes the v1 methods. Keyword grabbed notes that literally say "vibe" (a pool club, a walking street). Semantic returned a loose mix; its best match had a distance of 0.69, weaker than the 0.30–0.60 typical of specific queries. Hybrid inherited both. Rephrasing it as "lively evening atmosphere with lanterns and music" gave coherent answers from all three methods: Gion Matsuri at night, Gion at dusk, Ningle Terrace at dusk, the cruise's evening karaoke. Search can only match what's written down, and these notes mostly describe logistics, not how a place felt.

## Limitations

- 276 documents, 16 answer-keyed queries plus one open-ended one, and one person judging relevance. These are anecdotes, not statistics.
- The AI steps (v2 rewrite, v3 judge) aren't perfectly repeatable: results shift slightly between runs. I wrote the judge's instructions after seeing the sparse-note problem, so the "good vibes" result isn't a blind test.
- The relevance lists are mine, written beforehand, and others might judge differently. For example, is a cheese-making workshop a "hands-on workshop"? I said partly.
- Masking removes words, and tags like `[name]` get indexed as words. Some activities lost useful context.
- I tried only one embedding model and the default BM25 settings, and no score threshold. v3 adds one reranking model plus an AI judge, tested on one open-ended query.
- At 276 notes, the reranker could read everything. At real scale it can't, so stage 1 has to find the right candidates.
- The hybrid blend was tuned on 10 queries and checked on only 6 held-out ones. That's enough to see a direction, not to prove a setting.

## Friction summary (details in FRICTION.md)

1. The quickstart's default region (`gcp-us-central1`) is one the regions page says to avoid for new workloads.
2. The quickstart says it uses native embeddings, then lists five other options. I had to read it twice to find the default.
3. The Python 3.11+ requirement is on PyPI, not in the quickstart, and a stock Mac has Python 3.9.
4. Native embeddings limit each write to 256 documents. I only found that out from an error message, though a friendly one.
5. `top_k` vs `limit`, and `multi_query` appearing only on the hybrid page, sent me to the SDK source to check.
6. `$dist` means "higher is better" for BM25 and "lower is better" for vectors.
7. **Pleasant surprise:** one field can be both BM25-indexed and natively embedded, so hybrid search needed no separate embedding pipeline. The whole build is about 1,250 lines of Python, most of it privacy cleaning, evaluation scripts and UI.
