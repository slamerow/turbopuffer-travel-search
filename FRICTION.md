# FRICTION.md

Running log of anything confusing or surprising in turbopuffer's docs, SDK or setup.
Each line was written at the moment it happened, not reconstructed afterwards.

## Setup and docs (Phase 1–2)

- **Default region is discouraged by the docs themselves.** Every quickstart snippet uses `gcp-us-central1`, but the Regions page says that region is compute-constrained and to pick another for new workloads.
- **"The snippets use native embeddings" vs. a page full of other options.** The quickstart says it uses native embeddings, then its Python section offers local BGE, Cohere, Gemini, Fireworks and Voyage as alternatives. It took a second read to see which is the default.
- **Python 3.11+ required.** A stock Mac ships Python 3.9, so `pip install turbopuffer` is not the first step for a non-developer; I needed to install `uv` to get a newer Python. The quickstart doesn't mention the minimum version (PyPI does).
- **`top_k` vs `limit`.** The PyPI README uses `top_k=10`; the docs use `limit=10`. Both seem to work, but it's not explained that they're aliases until you read the Query reference.
- **`multi_query` lives on the hybrid page.** The Query reference describes a `queries` field in the HTTP API; the Python method name `ns.multi_query(...)` only shows up in the hybrid search and RRF examples.
- **Native embedding dims default is 4096 but examples use 1024.** You have to set `dims` yourself to match the examples.
- **Is a full-text field also filterable?** The schema comment says `full_text_search: True` "sets filterable: false", while another page says turbopuffer still builds the indexes you turn on. I avoided the question by filtering only on separate fields (country, city, category).
- **Pricing has no free trial and no plain unit prices.** The pricing page shows a $16/month minimum and a calculator, but I couldn't find a simple per-GB or per-query rate written out. The signup page offers a refund within 30 days.
- **Good surprise:** one attribute can be both BM25-searchable and natively embedded (`full_text_search` + `embed` on the same `text` field), so a single text column powers keyword, semantic and hybrid search. That's not obvious from the quickstart, but it's in the Schema examples.
- **Privacy note found in the docs:** native embedding inference is run by a subprocessor (Baseten) in the same geography as your region. That's worth knowing before sending any text.

## Build (Phase 2)

- **Hidden 256-document batch limit for native embeddings.** My first upload of 276 documents failed with HTTP 400: "cowardly refusing to embed a large batch of documents(276). your batch limit is currently 256". The error message was friendly and clear, but I hadn't seen this limit on the write or embedding pages beforehand (the embedding page talks about requests/min and tokens/min rate limits). Fix: upload in batches of 100.
- **`$dist` means opposite things depending on the method.** In BM25 queries a higher `$dist` is better; in vector (cosine distance) queries lower is better; after RRF it's the fused score (higher is better). Same field name, three meanings. I had to add a caption in the UI explaining it.
- **Hybrid result shape.** With `rerank_by=("RRF",)` the fused list comes back as `response.results[0].rows`. That only makes sense after reading the RRF section, because without `rerank_by` the same call returns one result list per sub-query.

## Experiment (Phase 3)

- **Never saw a "cold" query.** Every response reported `cache_temperature: hot`, even the first query right after the upload. I assume writing the data warmed the cache, but that's a guess; I couldn't demonstrate a cold query in this session.
- **Weighted RRF exists, but no weight was universally better.** `rerank_by=("RRF", {"weights": [2, 1]})` helped 3 of my test queries and hurt 1. Nice to have, but there's no guidance on how to choose weights; you have to tune them on your own data.
- **Semantic search never returns "no results."** It always returns the nearest k documents, even when nothing is relevant. Without a score cut-off, users see confident-looking wrong answers (e.g. "Slow afternoon" for "relaxing hot spring bath"). BM25 returns nothing when no word matches, which is often more honest.
- **`group_by` is for counting, not for de-duplicating results.** I expected `group_by` to give "one result per place". It only works with `aggregate_by` (counts, sums). The feature I actually needed is called diversification: `limit={"per": {"attributes": ["place_key"], "limit": 1}, "total": 5}`. It works well, but I only found it by searching the full docs for "dedup".
- **Diversify *after* fusing, not before.** When I applied `limit.per` inside each hybrid sub-query, keyword search kept one visit of Big Brother Mouse and semantic kept a different one. RRF treated them as two unrelated documents, split the points, and the place dropped from #1 to #3. Fix: fuse ungrouped lists, then keep one row per place. That's logical once you see it, but the docs don't warn about combining the two.
- **Re-running ingest re-embeds everything.** Adding two new fields meant re-uploading all 276 documents, and (as far as I can tell) re-embedding all of them. That's trivial here, but at scale you'd use `patch_rows` for new attributes so you don't pay to re-embed unchanged text.

## v2: query rewriting (OpenRouter, not turbopuffer)

- **"Confidence" isn't built in, so I improvised it.** turbopuffer returns the vector distance, but there's no "is this a good match?" signal. I used "best distance above 0.65", and found that one-word queries ("temple" 0.75) look weak even when results are fine, while "somewhere fun" (0.59) looks fine even though it's vague. A threshold on raw distance is a blunt tool.
- **The rewrite isn't perfectly repeatable.** Even with temperature 0, the AI phrased "vibey atmosphere or experience" differently on two runs. Results that depend on an AI step can shift slightly from run to run.
- **turbopuffer itself needed no changes for v2.** The rewritten text goes through the same `("Embed", text)` query. It's a nice property that the search layer didn't care where the query came from.
- **Hidden "thinking" tokens ate the answer.** The rewrite model spends tokens reasoning before it replies. With a small `max_tokens` cap, the AI judge sometimes ran out and returned an empty answer. Raising the cap fixed it. That's an OpenRouter/model detail, not a turbopuffer one, but it cost a debugging round.
- **turbopuffer's native reranker was a one-line change.** `rerank_by={"model": "zeroentropy/zerank-2", "attribute": "text", "query": q}` on the same multi-query, plus adding `text` to `include_attributes`. There was no new account or key, and it's billed through turbopuffer.
- **The reranker can't rescue what stage 1 didn't fetch.** Obvious in hindsight, but the docs don't say how deep to fetch before reranking. For "good vibes", only 3 of 7 right answers were in the top 50 of semantic + keyword; at 100, 5 were. I had to measure recall at each depth myself. A "how many candidates should I rerank?" note in the reranking docs would help.
- **Reranking everything wasn't better.** Feeding the AI judge all 224 places scored worse at the top than 60, because more candidates meant more plausible distractors. Deeper isn't automatically better; there's a sweet spot to find.
- **Reranker scores show next to a different order.** In the app the AI judge sets the order, but the score shown is still the reranker's, so it isn't sorted. I added a caption explaining it.
