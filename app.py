"""Streamlit UI: one search box, optional filters, three methods side by side.

Run:  uv run streamlit run app.py   (or double-click "Travel Search.command")
"""

import json
from pathlib import Path

import streamlit as st

from prepare_data import PRIVATE_DIR
from results_writer import save_results
from rewrite import LOW_CONFIDENCE, MODEL as REWRITE_MODEL, RewriteError, is_low_confidence, rewrite_query
from search import DEFAULT_HYBRID, TUNED_HYBRID, ai_judged, build_filters, search_all
from tpuf_client import NAMESPACE, REGION

st.set_page_config(page_title="Travel search · turbopuffer", page_icon="🔎", layout="wide")

st.markdown("""
<style>
  .block-container {padding-top: 2.2rem; max-width: 1300px;}
  .method-blurb {color: #6B7280; font-size: 0.85rem; margin-top: -0.6rem; margin-bottom: 0.8rem;}
  .meta {color: #4B5563; font-size: 0.82rem;}
  .chip {background: #E6F2F0; color: #0F766E; border-radius: 999px; padding: 1px 8px;
         font-size: 0.75rem; margin-left: 4px; white-space: nowrap;}
  .score {color: #9CA3AF; font-size: 0.75rem; float: right;}
  .desc {color: #374151; font-size: 0.85rem; margin-top: 0.3rem;}
  .visits {background: #FEF3C7; color: #92400E;}
  .timing {color: #9CA3AF; font-size: 0.75rem; margin-top: 0.4rem;}
</style>
""", unsafe_allow_html=True)

METHODS = {
    "keyword": ("🔤 Keyword", "BM25: matches your exact words. Rare words count more."),
    "semantic": ("🧭 Semantic", "Vector search: matches meaning, even with different words."),
    "hybrid": ("🔀 Hybrid", "Both at once, merged by rank (Reciprocal Rank Fusion)."),
    "ai_judged": ("⭐ Reranked", "turbopuffer's reranker shortlists 60 places, then an AI reads each note in context and picks the order."),
}
EXAMPLES = ["vibey atmosphere or experience", "relaxing hot spring bath", "ethical place to see rescued animals",
            "Taipei night market street food"]


def pretty(category):
    return category.replace("_&_", " & ").replace("_", " ").capitalize()


@st.cache_data
def filter_options():
    """Filter choices come from the local clean file (the same data that was uploaded)."""
    path = PRIVATE_DIR / "clean_activities.jsonl"
    if not path.exists():
        return [], [], []
    docs = [json.loads(line) for line in open(path, encoding="utf-8")]
    return (sorted({d["country"] for d in docs}), sorted({d["city"] for d in docs}),
            sorted({d["category"] for d in docs}))


def esc(text):
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render_grid(results, group):
    cols = st.columns(len(results), gap="medium")
    for col, (method, res) in zip(cols, results.items()):
        name, blurb = METHODS[method]
        with col:
            st.subheader(name)
            st.markdown(f"<div class='method-blurb'>{blurb}</div>", unsafe_allow_html=True)
            if res.error:
                st.error(res.error)
                continue
            if not res.rows:
                st.info("No matches. Try fewer filters or different words.")
            for i, row in enumerate(res.rows, 1):
                desc = row["description"] or ""
                desc = desc[:200] + ("…" if len(desc) > 200 else "")
                with st.container(border=True):
                    st.markdown(
                        f"<span class='score'>score {row['score']:.3g}</span>"
                        f"<b>{i}. {esc(row['title'])}</b><br>"
                        f"<span class='meta'>📍 {esc(row['city'])}, {esc(row['country'])}</span>"
                        f"<span class='chip'>{esc(pretty(row['category']))}</span>"
                        + (f"<span class='chip visits'>visited {row['visit_count']}×</span>"
                           if group and (row.get('visit_count') or 1) > 1 else "") +
                        f"<div class='desc'>{esc(desc)}</div>",
                        unsafe_allow_html=True)
            if res.latency_ms is not None:
                st.markdown(f"<div class='timing'>⏱ {res.latency_ms:.0f} ms round trip · cache {res.cache or 'unknown'}"
                            f" · {REGION}</div>", unsafe_allow_html=True)



# ---- Header ----------------------------------------------------------------
st.title("🔎 Travel search")
st.markdown("Search 276 activities from a five-month trip three different ways and compare the results "
            "side by side. Built on [turbopuffer](https://turbopuffer.com).")

countries, cities, categories = filter_options()
tab_search, tab_score = st.tabs(["🔎 Search", "📊 Scorecard"])

with tab_search:

    if "query" not in st.session_state:
        st.session_state.query = ""

    st.markdown("**Try:** ")
    ex_cols = st.columns(len(EXAMPLES))
    for col, ex in zip(ex_cols, EXAMPLES):
        if col.button(ex, use_container_width=True):
            st.session_state.query = ex

    query = st.text_input("Search", key="query", placeholder="Describe what you're looking for…",
                          label_visibility="collapsed")

    with st.expander("Filters", expanded=False):
        c1, c2, c3 = st.columns(3)
        country = c1.selectbox("Country", ["Any"] + countries)
        city = c2.selectbox("City", ["Any"] + cities)
        category = c3.selectbox("Category", ["Any"] + categories, format_func=lambda c: c if c == "Any" else pretty(c))
        group = st.toggle("Group repeat visits (show each place once)", value=True,
                          help="Some places were visited several times. Grouped, each place appears once "
                               "with a 'visited N times' tag.")
        tuned = st.toggle("Use tuned hybrid blend", value=True,
                          help=f"Tuned: {TUNED_HYBRID.label()}. Default: {DEFAULT_HYBRID.label()}.")
        judged = st.toggle("Add the ⭐ Reranked column (best scores; ~2 s, sends masked notes of up to 60 places to the AI)",
                           value=True)
        save = st.checkbox("Also save these results to a shareable file (results/ folder)")

    # ---- Results ---------------------------------------------------------------
    if query:
        pick = lambda v: None if v == "Any" else v
        filters = {"country": pick(country), "city": pick(city), "category": pick(category)}
        active = ", ".join(v if k != "category" else pretty(v) for k, v in filters.items() if v)
        if active:
            st.caption(f"Filtered to: {active}")

        with st.spinner("Searching…"):
            results = search_all(query, **filters, group=group,
                                     config=TUNED_HYBRID if tuned else DEFAULT_HYBRID)

        if judged:
            with st.spinner("Reranking…"):
                results["ai_judged"] = ai_judged(query, build_filters(**filters), group=group)
        render_grid(results, group)

        # ---- v2: query rewriting when semantic search isn't confident ----------
        low = False  # v3: the ⭐ Reranked column handles vague searches better; rewrite is on-demand only
        force = st.button("✨ Sharpen this search with AI", help="Sends only your search words to a small AI "
                          "model, which rewrites them into a concrete description. turbopuffer then searches again.")
        if low or force:
            best = results["semantic"].rows[0]["score"] if results["semantic"].rows else None
            reason = (f"Semantic search wasn't confident (best match distance {best:.2f}, above {LOW_CONFIDENCE})."
                      if low and best is not None else "You asked to sharpen this search.")
            try:
                with st.spinner("Asking the AI to sharpen the question…"):
                    rewritten = rewrite_query(query)
                st.markdown(f"### ✨ AI-sharpened search\n{reason} The AI only saw your words, never the trip data. "
                            f"It rewrote them as:\n\n> **{esc(rewritten)}**")
                with st.spinner("Searching again…"):
                    results2 = search_all(rewritten, **filters, group=group,
                                          config=TUNED_HYBRID if tuned else DEFAULT_HYBRID)
                render_grid(results2, group)
                st.caption(f"Rewrite model: {REWRITE_MODEL} via OpenRouter.")
            except RewriteError as e:
                st.warning(f"{reason} Couldn't sharpen it: {e}")

        st.divider()
        st.caption("How to read scores: they aren't comparable across columns. Keyword: higher is better. "
                   "Semantic: a distance, so lower is better. Hybrid: fused rank points, higher is better. Reranked: the order is the AI judge's; the score shown is turbopuffer's reranker score (0 to 1), kept for reference. "
                   f"Timings are informational only, not a benchmark. Namespace `{NAMESPACE}`.")
        if save:
            path = save_results(query, filters, results)
            st.success(f"Saved to {path}")
    else:
        st.info("Type a search above, or click one of the examples.")

with tab_score:
    path = Path(__file__).parent / "results" / "scorecard.json"
    if not path.exists():
        st.info("No scorecard yet. Run:  uv run python run_tests.py")
    else:
        data = json.loads(path.read_text())
        st.markdown(
            "Before running anything, I wrote down which activities *should* come back for each test query. "
            "This scores each method against those answers. **Hits** = right places in the top 5. "
            "**MRR** = how high the first right answer ranks on average (1.0 = always first). "
            "The **held-out** queries were never used to tune hybrid, so they're the fairer test. "
            "It's 16 hand-labelled queries: a sanity check, not a benchmark.")
        for key, label in (("tuning", "Tuning set: 10 Phase 1 queries"), ("holdout", "Held-out set: 6 new queries")):
            st.subheader(label)
            tot = data[key]["totals"]
            mcols = st.columns(len(tot))
            for c, (name, v) in zip(mcols, tot.items()):
                c.metric(name, f"{v['hits']}/{v['possible']}", f"MRR {v['mrr']}", delta_color="off")
            table = []
            for r in data[key]["rows"]:
                row = {"Test": r["test"], "Query": r["query"]}
                for name, m in r["methods"].items():
                    row[name] = f"{m['hits']}/{m['possible']}" + (f"  (1st @{m['first']})" if m["first"] else "  (none)")
                table.append(row)
            st.dataframe(table, hide_index=True, use_container_width=True)
        st.caption(f"Run {data['run_at']}. Hybrid tuned = {data['tuned']}; default = {data['default']}. "
                   "Repeat visits grouped.")
