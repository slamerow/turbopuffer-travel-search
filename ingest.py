"""Step 2: upload the privacy-checked documents to turbopuffer.

Safe to run again: each document's ID is its activity ID, and turbopuffer
replaces a document that has the same ID, so re-running never creates
duplicates. Documents that are no longer in the clean file are deleted.

Run:  uv run python ingest.py
"""

import json
import sys

import turbopuffer

from prepare_data import PRIVATE_DIR
from tpuf_client import EMBED_DIMS, EMBED_MODEL, NAMESPACE, REGION, get_namespace

BATCH = 100

SCHEMA = {
    # One text field powers all three search methods:
    #   full_text_search -> BM25 keyword search
    #   embed            -> turbopuffer turns the text into a vector (semantic search)
    "text": {
        "type": "string",
        "full_text_search": True,
        "embed": {"model": EMBED_MODEL, "dims": EMBED_DIMS},
    },
    # Display-only fields: not indexed (and billed at a discount).
    "title": {"type": "string", "filterable": False},
    "description": {"type": "string", "filterable": False},
    # Filterable metadata.
    "category": {"type": "string", "filterable": True},
    "country": {"type": "string", "filterable": True},
    "city": {"type": "string", "filterable": True},
    # Repeat-visit grouping: same place on different days shares a place_key.
    "place_key": {"type": "string", "filterable": True},
    "visit_count": {"type": "int", "filterable": False},
}


def load_docs():
    path = PRIVATE_DIR / "clean_activities.jsonl"
    if not path.exists():
        sys.exit("No clean data yet. Run:  uv run python prepare_data.py")
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def existing_ids(ns):
    try:
        res = ns.query(rank_by=("id", "asc"), limit=1000, include_attributes=["id"])
        return {row.id for row in res.rows}
    except turbopuffer.NotFoundError:
        return set()  # namespace doesn't exist yet


def main():
    docs = load_docs()
    ns = get_namespace()
    before = existing_ids(ns)

    upserted = 0
    try:
        # Native embeddings cap a single write at 256 documents, so upload in batches.
        for i in range(0, len(docs), BATCH):
            res = ns.write(upsert_rows=docs[i:i + BATCH], distance_metric="cosine_distance", schema=SCHEMA)
            upserted += getattr(res, "rows_affected", None) or len(docs[i:i + BATCH])
    except turbopuffer.APIStatusError as e:
        sys.exit(f"turbopuffer rejected the upload (HTTP {e.status_code}): {e.message}")
    except turbopuffer.APIConnectionError:
        sys.exit("Could not reach turbopuffer. Check your internet connection and try again.")

    stale = sorted(before - {d["id"] for d in docs})
    if stale:
        ns.write(deletes=stale)

    after = existing_ids(ns)
    print(f"Namespace '{NAMESPACE}' in {REGION}")
    print(f"Upserted {upserted} documents; deleted {len(stale)} stale ones.")
    print(f"Documents in namespace now: {len(after)} (expected {len(docs)})")


if __name__ == "__main__":
    main()
