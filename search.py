"""The three search methods, plus optional metadata filters and repeat-visit grouping.

- keyword:  BM25 full-text ranking on the `text` field
- semantic: vector similarity; turbopuffer embeds the query with the same model as the documents
- hybrid:   both in one request, merged with Reciprocal Rank Fusion (RRF)

RRF in one line: every result earns weight / (rank_constant + its rank) from each list it
appears in, and the points are added up. Items ranked well by both methods rise to the top.

Grouping: documents for the same place on different days share a `place_key`. With
group=True, turbopuffer's `limit.per` returns at most one document per place, and the
row reports how many visits that place had (`visit_count`).
"""

import time
from dataclasses import dataclass, field

import turbopuffer

from tpuf_client import REGION, get_namespace

DISPLAY = ["title", "description", "category", "country", "city", "place_key", "visit_count"]


@dataclass
class HybridConfig:
    """How hybrid blends the two rankings. DEFAULT is turbopuffer's out-of-the-box RRF."""
    semantic_weight: float = 1
    keyword_weight: float = 1
    rank_constant: int = 60
    depth: int = 20  # how many candidates each method contributes before fusion

    def label(self):
        return (f"weights {self.semantic_weight:g}:{self.keyword_weight:g} (semantic:keyword), "
                f"k={self.rank_constant}, depth {self.depth}")


DEFAULT_HYBRID = HybridConfig()
# Chosen by tune_hybrid.py on the 10 original test queries, then checked on 6 held-out queries.
TUNED_HYBRID = HybridConfig(semantic_weight=2, keyword_weight=1, rank_constant=60, depth=10)


@dataclass
class SearchResult:
    method: str
    rows: list = field(default_factory=list)  # dicts: id, title, ..., visit_count, score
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


def _limit(k, group):
    if not group:
        return k
    return {"per": {"attributes": ["place_key"], "limit": 1}, "total": k}


def _rows(raw_rows):
    out = []
    for r in raw_rows:
        d = r.model_dump() if hasattr(r, "model_dump") else dict(r)
        out.append({"id": d.get("id"), **{k: d.get(k) for k in DISPLAY}, "score": d.get("$dist")})
    return out


def _one_per_place(rows, k):
    seen, out = set(), []
    for r in rows:
        if r["place_key"] in seen:
            continue
        seen.add(r["place_key"])
        out.append(r)
    return out[:k]


def _perf(res):
    perf = getattr(res, "performance", None)
    if perf is None:
        return None, None
    get = (lambda key: getattr(perf, key, None)) if not isinstance(perf, dict) else perf.get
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


def _query(rank_by, filters, k, group):
    res = get_namespace().query(rank_by=rank_by, filters=filters, limit=_limit(k, group),
                                include_attributes=DISPLAY)
    return res, _rows(res.rows)


def keyword(query, filters=None, k=5, group=True):
    return _run("keyword", lambda: _query(("text", "BM25", query), filters, k, group))


def semantic(query, filters=None, k=5, group=True):
    return _run("semantic", lambda: _query(("text", "ANN", ("Embed", query)), filters, k, group))


def hybrid(query, filters=None, k=5, group=True, config=TUNED_HYBRID):
    def fn():
        # Sub-queries are NOT grouped: if each list kept a different visit of the same place,
        # RRF would see two unrelated IDs and split that place's points between them
        # (observed: "Big Brother Mouse" fell to #3). Group after fusion instead.
        sub = {"limit": config.depth, "include_attributes": DISPLAY}
        if filters is not None:
            sub["filters"] = filters
        res = get_namespace().multi_query(
            queries=[
                {"rank_by": ("text", "ANN", ("Embed", query)), **sub},
                {"rank_by": ("text", "BM25", query), **sub},
            ],
            rerank_by=("RRF", {"weights": [config.semantic_weight, config.keyword_weight],
                               "rank_constant": config.rank_constant}),
            limit=config.depth * 2 if group else k,
        )
        rows = _rows(res.results[0].rows)
        return res, (_one_per_place(rows, k) if group else rows[:k])
    return _run("hybrid", fn)


def search_all(query, country=None, city=None, category=None, k=5, group=True, config=TUNED_HYBRID):
    f = build_filters(country, city, category)
    return {"keyword": keyword(query, f, k, group), "semantic": semantic(query, f, k, group),
            "hybrid": hybrid(query, f, k, group, config)}


if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) or "relaxing hot spring bath"
    print(f"Query: {q!r}  (region {REGION})")
    for name, r in search_all(q).items():
        print(f"\n== {name}  {r.latency_ms and round(r.latency_ms)} ms  cache={r.cache}")
        if r.error:
            print("  ERROR:", r.error)
        for i, row in enumerate(r.rows, 1):
            visits = f" ×{row['visit_count']} visits" if (row.get("visit_count") or 1) > 1 else ""
            print(f"  {i}. {row['id']} {row['title']}{visits}  [{row['city']}, {row['category']}]  score={row['score']}")
