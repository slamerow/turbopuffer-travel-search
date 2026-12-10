# Travel search with turbopuffer: keyword vs semantic vs hybrid

A small, hands-on experiment. I loaded 276 activities from a real (privacy-masked) five-month family trip into [turbopuffer](https://turbopuffer.com). Then I ran the same queries three ways: keyword (BM25), semantic (vector), and hybrid (both, fused with Reciprocal Rank Fusion). I also ran them with and without metadata filters (country, city, category).

I built it to understand the product firsthand: the developer experience, how the search methods behave, and where the trade-offs are. **It is not a benchmark.** With only 276 documents, it says nothing about scale, cost or performance.

## What's here

| File | What it does |
|---|---|
| `prepare_data.py` | Joins the private Activities + Legs CSVs on `leg_id`, drops excluded rows and masks private details. It then runs a strict privacy check that blocks output if anything suspicious remains. It writes the clean file **outside** the repo. |
| `ingest.py` | Uploads to turbopuffer namespace `eli-travel-search-v1`. Safe to re-run: activity IDs are the document IDs, so re-running overwrites instead of duplicating. |
| `search.py` | The three methods plus filters, with clear error messages. `uv run python search.py your query` works from the terminal. |
| `app.py` | Streamlit UI: a search box, three filters, and the top 5 from each method side by side. |
| `run_tests.py` | Runs the 10 agreed test queries and writes a side-by-side Markdown report to `results/`. |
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
- **Hybrid** sends one `multi_query` with two sub-queries (vector top 20 and BM25 top 20, same filters) and `rerank_by=("RRF",)`. turbopuffer fuses them on the server. Each document gets 1/(60 + rank) points from each list it appears in, and the points are added up.
- **Privacy.**
  - Excluded: flight, check-in and admin rows (83), plus rows mentioning two specific people (4).
  - Masked as `[name]`, `[time]` and so on: names, initials, times, prices, codes, flight numbers, phone numbers, emails, links, street addresses and lodging names.
  - Never sent: dates, addresses, URLs, notes, flights and coordinates.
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

## Observations (what I actually saw)

**Keyword (BM25) was the most precise on exact names.** For "Fushimi Inari", BM25 returned exactly one result, the right one, and stopped. Semantic and hybrid also ranked it first, but filled the rest of the list with other Kyoto temples. For an exact-name lookup, "nothing else matches" is the honest answer.

**Keyword failed on meaning and was fooled by shared words.** For "relaxing hot spring bath", it ranked a *spring rolls* cooking class first. The Hakone onsen rows never say "hot spring", so BM25 couldn't find them. For "ethical place to see rescued animals", it pulled in an egg-coffee café.

**Semantic search won every conceptual query** (3–7). It found the onsen rows from "hot spring", the bear and primate sanctuaries from "rescued animals", and the batik and eco-printing classes from "fabric dyeing". On query 7 it put all three Taipei food spots first, even though "Taipei" appears only in the city field, not in the searchable text. My guess, which I haven't verified, is that the model knows Raohe and Yongkang are in Taipei.

**Semantic search never says "no match."** It always returns the 5 nearest documents, relevant or not. For the hot-spring query, its 5th result was "Slow afternoon" in Madrid.

**Hybrid did not always improve relevance.** It was the best method once (query 4) and tied on the easy queries (1, 2, 8, 9, 10). It did *worse* than semantic alone on four queries (3, 5, 6 and 7), most sharply on 5 and 6.

The reason is how RRF works: the #1 keyword result gets as many points as the #1 semantic result. So when keyword's top picks are noise, they get promoted, like a pizza lunch for "cook", or a cheese workshop and a tailor fitting for "workshop".

Weighting semantic 2:1 (`rerank_by=("RRF", {"weights": [2, 1]})`) improved queries 3, 5 and 7, made 4 worse, and didn't fix 6. No single weight is right; it depends on the data and the queries.

**Filters were the most reliable way to improve relevance.** Adding `city = Taipei` to query 7 put all three Taipei food spots in the top 3 for *every* method. That includes keyword, which scored 0 without the filter. With `country = Japan` and `category = temple_shrine`, semantic and hybrid got 5 of 5. Filtering and ranking happen in one query, with no second step.

**Repeated activities crowd the results.** "Big Brother Mouse" (5 visits) fills all five slots in every method, which leaves no room for anything else. The two identical "Long onsen + kaiseki dinner" rows got *identical* semantic scores and took two slots. A real product would probably merge repeats or group results by title. turbopuffer has a `group_by` option for that, which I didn't try.

**Latency (informational only).** Every query reported turbopuffer's own `cache_temperature: hot`. Round trips from a Mac on home Wi-Fi to aws-us-east-1 were mostly 60–200 ms, with one outlier around 440 ms. I never saw a cold query, so I can't say anything about cold-start behavior.

## Limitations

- 276 documents, 10 queries and one person judging relevance. These are anecdotes, not statistics.
- The relevance lists are mine, written beforehand, and others might judge differently. For example, is a cheese-making workshop a "hands-on workshop"? I said partly.
- Masking removes words, and tags like `[name]` get indexed as words. Some activities lost useful context.
- I tried only one embedding model and the default BM25 settings. No reranking model, no `group_by`, and no score threshold.

## Friction summary (details in FRICTION.md)

1. The quickstart's default region (`gcp-us-central1`) is one the regions page says to avoid for new workloads.
2. The quickstart says it uses native embeddings, then lists five other options. I had to read it twice to find the default.
3. The Python 3.11+ requirement is on PyPI, not in the quickstart, and a stock Mac has Python 3.9.
4. Native embeddings limit each write to 256 documents. I only found that out from an error message, though a friendly one.
5. `top_k` vs `limit`, and `multi_query` appearing only on the hybrid page, sent me to the SDK source to check.
6. `$dist` means "higher is better" for BM25 and "lower is better" for vectors.
7. **Pleasant surprise:** one field can be both BM25-indexed and natively embedded, so hybrid search needed no separate embedding pipeline. The whole build is about 600 lines of Python, most of it privacy cleaning and UI.
