# EXPLAINER: the project in one page

## What I built

I took 276 activities from my family's five-month trip through Asia, the US and Spain, and masked the private details. I put them in turbopuffer, a search database that stores its data cheaply in object storage (like Amazon S3) and keeps what's being used in a fast cache.

Every activity is one document. The document has a searchable text field (title + description) and three filter fields (country, city, category). I search it three ways and show the top five from each side by side in a small Streamlit web app:

- **Keyword (BM25):** matches the actual words. Rare words count more. Doesn't know synonyms.
- **Semantic (vector):** turbopuffer turns each text into a list of 1,024 numbers that captures its meaning (an "embedding"). It does the same for the query, then finds the closest documents. "Hot spring" finds "onsen".
- **Hybrid:** runs both at once and merges the two rankings.

turbopuffer created the embeddings for me ("native embeddings"), so I didn't need a separate AI service or a model on my laptop. One field powers all three search methods.

## How hybrid ranking works, in plain language

Imagine two judges each ranking the contestants. One judge reads for exact words, the other for meaning. You can't average their raw scores, because they use different scales. Instead, each contestant earns points based only on their *place* in each judge's list: 1 ÷ (60 + place). You add the points, and the highest total wins. That's **Reciprocal Rank Fusion (RRF)**.

Something both judges like rises to the top. Something only one judge loves still scores well. turbopuffer does this on its own servers, in one request.

The catch I found: RRF trusts both judges equally. When the keyword judge is confidently wrong (for example, ranking "spring rolls" first for "hot spring"), that mistake gets promoted.

**How I improved it:** I tried 16 blends, tuned on 10 queries and checked on 6 the tuning never saw. Giving the meaning judge twice the weight raised hybrid from 21 to 24 right answers out of 31, and from 16 to 17 out of 22 on the unseen queries. Semantic alone still edged it out (18/22), because on travel notes meaning matters more than exact words.

## What surprised me

1. **Hybrid wasn't automatically better.** It beat both methods on one query and tied on five. On the other four it did worse than semantic alone.
2. **Filters mattered more than the ranking method.** Adding "city = Taipei" fixed the keyword search's 0-for-3 result instantly.
3. **Semantic search is never "empty."** It always returns its nearest five, even when nothing fits. Keyword search can honestly say "no match."
4. **Repeated activities hog the results.** Five Big Brother Mouse visits filled all five slots. Grouping by place, with turbopuffer's `limit.per` option, took the wasted slots from 17 to 0. I had to merge the two rankings *before* grouping, or the same place got split into two and lost credit.
5. **The setup was fast once Python was sorted.** The hard parts were privacy cleaning and a 256-document batch limit for native embeddings, which I only found through an error message. The search itself was a few lines of code.

## v2: sharpening vague questions

My notes are mostly logistics, so a question like "something vibey" had little to match. v2 adds a small AI step. When the search isn't confident, the AI rewrites the question into a concrete description ("lantern-lit streets, live music, night markets"), and turbopuffer searches again. The AI sees only the question, never my data, and doesn't answer anything itself.

What I measured: it clearly improved vague questions. But rewriting *every* question made specific ones worse, because the AI embellished them. On semantic search, right answers fell from 44 to 34 out of 53. Rewriting only when confidence is low kept specific questions roughly unchanged. The hard part is knowing when a question is vague.

## v3: judging each activity, not just the words

"Good vibes" still missed my best evenings, like the lantern-lit stroll in Hoi An, because the note just says "stroll, boat ride, street food". v3 adds two steps on top of the search. turbopuffer's built-in reranker reads each candidate note next to the question and shortlists 60. Then an AI judge reads those and orders them, told to judge what the activity *is*, not how much was written about it.

What I measured: "good vibes" went from 0 to 4 of the top 5 on my 7-item answer key, and the specific searches held steady. The surprise: the first version only got 3, because **the reranker can only reorder what the first search hands it**. Only 3 of my 7 right answers were even in the first 50 results. Looking 100 deep got 5 of 7 into the pool. At my size I could just rerank everything, but at turbopuffer's scale you can't, so first-stage recall is the thing to measure.

## Five questions a turbopuffer engineer will likely ask, with suggested answers

**1. "Why did you choose native embeddings over running your own model?"**
One model handles both documents and queries, so there's no risk of a mismatch. There was no second API key and nothing to host. It cost a fraction of a cent for my data. The trade-offs are that text leaves my laptop for inference (so I masked it first), and I'm tied to the models turbopuffer offers.

**2. "Hybrid underperformed semantic on some queries. Why, and what would you try next?"**
RRF only looks at rank, not confidence, so a BM25 top result that's noise gets the same points as a great semantic match. I tried weighted RRF: tuned on 10 queries, checked on 6 held-out ones. Semantic 2:1 lifted hybrid from 21/31 to 24/31 and from 16/22 to 17/22 on the held-out set, but semantic alone was still slightly better (18/22). My read: this data rewards meaning, and hybrid earns its keep on rare names, codes and exact phrases, which my queries barely tested. Next I'd add those queries. I did later try turbopuffer's reranking model: on its own it helped the tuning set (29/31) but slipped on held-out (16/22).

**3. "What does this tell you about turbopuffer's performance or cost?"**
Honestly, nothing. It's 276 documents. Queries came back in roughly 60–200 ms from my home Wi-Fi, and turbopuffer reported every one as "hot" (cached), so I never saw a cold query. turbopuffer's pitch is about scale: lots of data sitting cheaply in object storage, with a cache for what's in use. You'd need far more data and realistic traffic to evaluate it.

**4. "How did you handle private data?"**
I dropped rows that are all logistics (flights, check-ins, admin) and masked names, codes, prices, times, contacts and lodging in the rest. A second, stricter scanner blocks the upload if anything slips through, and it prints only IDs, never text. I reviewed the cleaned file by hand before anything was sent. Raw and cleaned data never go into Git, and neither does the API key.

**5. "What was the most confusing part of the developer experience?"**
The quickstart. It defaults to a region the docs themselves say to avoid, says it uses native embeddings while listing five alternatives, and doesn't mention the Python 3.11 requirement. I also hit the 256-document embedding batch limit only as an error. The good side: the error was clear, and one field doing both keyword and vector search made hybrid search much simpler than I expected. FRICTION.md has the full log.

## Talking points in 30 seconds

"I indexed my real travel data, about 276 activities, in turbopuffer with native embeddings, and compared keyword, semantic and hybrid search on queries with answers I wrote down in advance. Keyword was most precise on exact names. Semantic won the 'describe what I want' queries. Out of the box, hybrid lost to semantic because rank fusion promotes keyword noise. Tuning the blend closed most of that gap, and the gain held on queries I hadn't tuned on. Grouping repeat visits stopped one place from filling the whole page, and metadata filters were the biggest single win. The setup took an afternoon, and most of that was privacy cleaning, not turbopuffer."
