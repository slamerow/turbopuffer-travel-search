"""Bare-bones Streamlit UI: one search box, optional filters, three methods side by side.

Run:  uv run streamlit run app.py
"""

import json

import streamlit as st

from prepare_data import PRIVATE_DIR
from results_writer import save_results
from search import search_all
from tpuf_client import NAMESPACE, REGION

st.set_page_config(page_title="turbopuffer travel search", layout="wide")
st.title("Travel search: keyword vs semantic vs hybrid")
st.caption(f"turbopuffer namespace `{NAMESPACE}` in region `{REGION}` (N. Virginia)")


@st.cache_data
def filter_options():
    """Read filter choices from the local clean file (the same data that was uploaded)."""
    path = PRIVATE_DIR / "clean_activities.jsonl"
    if not path.exists():
        return [], [], []
    docs = [json.loads(line) for line in open(path, encoding="utf-8")]
    return (sorted({d["country"] for d in docs}), sorted({d["city"] for d in docs}),
            sorted({d["category"] for d in docs}))


countries, cities, categories = filter_options()

query = st.text_input("Search", placeholder="e.g. relaxing hot spring bath")
c1, c2, c3 = st.columns(3)
country = c1.selectbox("Country", ["(any)"] + countries)
city = c2.selectbox("City", ["(any)"] + cities)
category = c3.selectbox("Category", ["(any)"] + categories)
save = st.checkbox("Also save these results to a shareable file in results/")

if "searches" not in st.session_state:
    st.session_state.searches = 0

if query:
    pick = lambda v: None if v == "(any)" else v
    filters = {"country": pick(country), "city": pick(city), "category": pick(category)}
    with st.spinner("Searching..."):
        results = search_all(query, **filters)
    st.session_state.searches += 1

    cols = st.columns(3)
    labels = {"keyword": "Keyword (BM25)", "semantic": "Semantic (vector)", "hybrid": "Hybrid (RRF)"}
    for col, (method, res) in zip(cols, results.items()):
        with col:
            st.subheader(labels[method])
            if res.error:
                st.error(res.error)
                continue
            if not res.rows:
                st.info("No results. Try fewer filters or different words.")
            for i, row in enumerate(res.rows, 1):
                st.markdown(f"**{i}. {row['title']}**  \n"
                            f"{row['city']}, {row['country']} · `{row['category']}` · score {row['score']:.4g}")
                desc = row["description"] or ""
                st.caption(desc[:220] + ("…" if len(desc) > 220 else ""))
            st.caption(f"⏱ {res.latency_ms:.0f} ms round trip (server {res.server_ms} ms), "
                       f"cache: {res.cache or 'unknown'}, region {REGION}. Informational only, not a benchmark.")

    st.caption("Scores aren't comparable across columns. BM25 scores: higher is better. Semantic: cosine "
               "distance, lower is better. Hybrid: RRF points, higher is better.")
    if save:
        path = save_results(query, filters, results)
        st.success(f"Saved to {path}")
