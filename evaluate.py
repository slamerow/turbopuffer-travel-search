"""Test queries and scoring, shared by run_tests.py and tune_hybrid.py.

Expected relevant records were written down BEFORE the queries were run:
- TUNING_SET: the 10 queries agreed in Phase 1. Also used to tune hybrid blending.
- HOLDOUT_SET: 6 new queries written before any tuning ran, used only to check
  whether the tuned settings generalise beyond the queries they were tuned on.

Scoring counts *places*, not rows, so five visits to one place count as one answer.
"""

import json

from prepare_data import PRIVATE_DIR

TUNING_SET = [
    ("T1 Exact name", "Fushimi Inari", {}, ["a0060"]),
    ("T2 Exact name, repeated place", "Big Brother Mouse", {}, ["a0163", "a0166", "a0169", "a0174", "a0178"]),
    ("T3 Conceptual", "relaxing hot spring bath", {}, ["a0073", "a0075", "a0077", "a0130"]),
    ("T4 Conceptual", "ethical place to see rescued animals", {}, ["a0141", "a0170", "a0211", "a0213"]),
    ("T5 Conceptual", "learn to cook local dishes", {}, ["a0146", "a0160", "a0235", "a0196"]),
    ("T6 Conceptual", "hands-on fabric dyeing workshop", {}, ["a0095", "a0167", "a0234", "a0148"]),
    ("T7 Name + concept", "Taipei night market street food", {}, ["a0123", "a0129", "a0127"]),
    ("T8 Name + concept", "handmade knives like Kappabashi", {}, ["a0094", "a0349", "a0351"]),
    ("T9 Keyword + filter", "beach", {"country": "Vietnam"}, ["a0222", "a0224", "a0200", "a0201"]),
    ("T10 Keyword + filters", "temple", {"country": "Japan", "category": "temple_shrine"},
     ["a0060", "a0062", "a0065", "a0069", "a0093", "a0103"]),
]

HOLDOUT_SET = [
    ("H1 Conceptual", "snorkeling with sea turtles", {}, ["a0014", "a0035", "a0226"]),
    ("H2 Conceptual", "hike up to a viewpoint for sunrise or sunset", {},
     ["a0172", "a0124", "a0029", "a0340", "a0358"]),
    ("H3 Exact name", "Gion Matsuri", {}, ["a0063", "a0066", "a0067"]),
    ("H4 Conceptual", "swim with whale sharks", {}, ["a0311", "a0314", "a0317"]),
    ("H5 Conceptual", "scenic train or boat ride", {},
     ["a0064", "a0096", "a0165", "a0207", "a0116", "a0227"]),
    ("H6 Keyword + filter", "museum", {"country": "Spain"}, ["a0355", "a0348", "a0361"]),
]


def place_of():
    """activity id -> place_key, from the local clean file."""
    with open(PRIVATE_DIR / "clean_activities.jsonl", encoding="utf-8") as f:
        return {d["id"]: d["place_key"] for d in map(json.loads, f)}


def score(rows, expected_ids, places, k=5):
    """Returns (hits, possible, first_hit_rank or None), all counted by place."""
    expected = {places[i] for i in expected_ids if i in places}
    seen, hits, first = set(), 0, None
    for rank, r in enumerate(rows[:k], 1):
        p = places.get(r["id"], r["id"])
        if p in expected and p not in seen:
            hits += 1
            first = first or rank
        seen.add(p)
    return hits, min(k, len(expected)), first

# Eli's own definition of an ambiguous query. Confirmed by Eli 2026-12-10 (four proposed,
# three more added by Eli: Keawakapu sunset, Ningle Terrace at dusk, Shifen sky lanterns).
VIBES_SET = [
    ("V1 Open-ended", "good vibes", {},
     ["a0227", "a0123", "a0066", "a0061", "a0017", "a0053", "a0134"]),
]
