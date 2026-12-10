"""Streamlit UI: one search box, optional filters, three methods side by side.

Run:  uv run streamlit run app.py   (or double-click "Travel Search.command")
"""

import json

import streamlit as st

from prepare_data import PRIVATE_DIR
from results_writer import save_results
from search import search_all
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
  .timing {color: #9CA3AF; font-size: 0.75rem; margin-top: 0.4rem;}
</style>
""", unsafe_allow_html=True)

METHODS = {
    "keyword": ("🔤 Keyword", "BM25: matches your exact words. Rare words count more."),
    "semantic": ("🧭 Semantic", "Vector search: matches meaning, even with different words."),
    "hybrid": ("🔀 Hybrid", "Both at once, merged by rank (Reciprocal Rank Fusion)."),
}
EXAMPLES = ["relaxing hot spring bath", "ethical place to see rescued animals",
            "handmade knives like Kappabashi", "Taipei night market street food"]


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


# ---- Header ----------------------------------------------------------------
st.title("🔎 Travel search")
st.markdown("Search 276 activities from a five-month trip three different ways and compare the results "
            "side by side. Built on [turbopuffer](https://turbopuffer.com).")

countries, cities, categories = filter_options()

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
    save = st.checkbox("Also save these results to a shareable file (results/ folder)")

# ---- Results ---------------------------------------------------------------
if query:
    pick = lambda v: None if v == "Any" else v
    filters = {"country": pick(country), "city": pick(city), "category": pick(category)}
    active = ", ".join(v if k != "category" else pretty(v) for k, v in filters.items() if v)
    if active:
        st.caption(f"Filtered to: {active}")

    with st.spinner("Searching…"):
        results = search_all(query, **filters)

    cols = st.columns(3, gap="medium")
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
                        f"<div class='desc'>{esc(desc)}</div>",
                        unsafe_allow_html=True)
            if res.latency_ms is not None:
                st.markdown(f"<div class='timing'>⏱ {res.latency_ms:.0f} ms round trip · cache {res.cache or 'unknown'}"
                            f" · {REGION}</div>", unsafe_allow_html=True)

    st.divider()
    st.caption("How to read scores: they aren't comparable across columns. Keyword: higher is better. "
               "Semantic: a distance, so lower is better. Hybrid: fused rank points, higher is better. "
               f"Timings are informational only, not a benchmark. Namespace `{NAMESPACE}`.")
    if save:
        path = save_results(query, filters, results)
        st.success(f"Saved to {path}")
else:
    st.info("Type a search above, or click one of the examples.")
