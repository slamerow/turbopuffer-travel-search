"""The three search methods, plus optional metadata filters.

- keyword:  BM25 full-text ranking on the `text` field
- semantic: vector similarity; turbopuffer embeds the query with the same model as the documents
- hybrid:   both of the above in one request, merged with Reciprocal Rank Fusion (RRF)

RRF in one line: every result earns 1 / (60 + its rank) from each list it appears in, and
the points are added up. Items ranked well by both methods rise to the top.
"""

import time
from dataclasses import dataclass, field

import turbopuffer

from tpuf_client import REGION, get_namespace

DISPLAY = ["title", "description", "category", "country", "city"]
CANDIDATES = 20  # how deep each list goes before fusion


@dataclass
class SearchResult:
    method: str
    rows: list = field(default_factory=list)  # dicts: id, title, description, category, country, city, score
    latency_ms: float | None = None  # round trip measured from this laptop
    server_ms: float | None = None
    cache: str | None = None  # turbopuffer's own label: hot / warm / cold
    error: str | None = None


def build_filters(country=None, city=None, category=None):
    parts = [(attr, "Eq", value) for attr, value in
             (("country", country), ("city", city), ("category", category)) if value]
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else ("And", tuple(parts))


def _rows(raw_rows):
    out = []
    for r in raw_rows:
        d = r.model_dump() if hasattr(r, "model_dump") else dict(r)
        out.append({
            "id": d.get("id"),
            **{k: d.get(k) for k in DISPLAY},
            "score": d.get("$dist"),
        })
    return out


def _perf(res):
    perf = getattr(res, "performance", None)
    if perf is None:
        return None, None
    get = (lambda k: getattr(perf, k, None)) if not isinstance(perf, dict) else perf.get
    return get("server_total_ms"), get("cache_temperature")


def _run(method, fn):
    started = time.perf_counter()
    try:
        res, rows = fn()
    except turbopuffer.NotFoundError:
        return SearchResult(method, error="The search index doesn't exist yet. Run ingest.py first.")
    except turbopuffer.AuthenticationError:
        return SearchResult(method, error="turbopuffer rejected the API key. Check the key in .env.")
    except turbopuffer.APIStatusError as e:
        return SearchResult(method, error=f"turbopuffer error (HTTP {e.status_code}): {e.message}")
    except turbopuffer.APIConnectionError:
        return SearchResult(method, error="Could not reach turbopuffer. Check your internet connection.")
    except RuntimeError as e:
        return SearchResult(method, error=str(e))
    latency = (time.perf_counter() - started) * 1000
    server_ms, cache = _perf(res)
    return SearchResult(method, rows, latency, server_ms, cache)


def keyword(query, filters=None, k=5):
    def fn():
        res = get_namespace().query(rank_by=("text", "BM25", query), filters=filters,
                                    limit=k, include_attributes=DISPLAY)
        return res, _rows(res.rows)
    return _run("keyword", fn)


def semantic(query, filters=None, k=5):
    def fn():
        res = get_namespace().query(rank_by=("text", "ANN", ("Embed", query)), filters=filters,
                                    limit=k, include_attributes=DISPLAY)
        return res, _rows(res.rows)
    return _run("semantic", fn)


def hybrid(query, filters=None, k=5):
    def fn():
        sub = {"filters": filters, "limit": CANDIDATES, "include_attributes": DISPLAY}
        if filters is None:
            sub.pop("filters")
        res = get_namespace().multi_query(
            queries=[
                {"rank_by": ("text", "ANN", ("Embed", query)), **sub},
                {"rank_by": ("text", "BM25", query), **sub},
            ],
            rerank_by=("RRF",),
            limit=k,
        )
        return res, _rows(res.results[0].rows)[:k]
    return _run("hybrid", fn)


def search_all(query, country=None, city=None, category=None, k=5):
    f = build_filters(country, city, category)
    return {"keyword": keyword(query, f, k), "semantic": semantic(query, f, k), "hybrid": hybrid(query, f, k)}


if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) or "relaxing hot spring bath"
    print(f"Query: {q!r}  (region {REGION})")
    for name, r in search_all(q).items():
        print(f"\n== {name}  {r.latency_ms and round(r.latency_ms)} ms  cache={r.cache}")
        if r.error:
            print("  ERROR:", r.error)
        for i, row in enumerate(r.rows, 1):
            print(f"  {i}. {row['id']} {row['title']}  [{row['city']}, {row['category']}]  score={row['score']}")
