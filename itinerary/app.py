"""Itinerary agent demo: turbopuffer search → pick activities → AI agent → Composio → Google Doc.

Run:  uv run streamlit run itinerary/app.py --server.port 8502
      (or double-click "Itinerary Agent.command")

Two simulated users (A and B) each connect their own Google account through Composio.
The dropdown is NOT a login system; see itinerary/README.md.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT)]  # this folder + the search project

import streamlit as st  # noqa: E402

import agent  # noqa: E402
import composio_layer as cx  # noqa: E402

APP_URL = "http://localhost:8502"

st.set_page_config(page_title="Itinerary agent · Composio", page_icon="🗓", layout="centered")
st.markdown("""
<style>
  .block-container {padding-top: 2rem; max-width: 900px;}
  .act {font-size: 0.88rem; padding: 4px 0; border-bottom: 1px solid #ECEBE6;}
  .who {font-weight: 600; color: #0F766E;}
  .t {color: #9CA3AF; font-size: 0.75rem; margin-right: 6px;}
  .detail {color: #6B7280; font-size: 0.78rem;}
  .error .who {color: #B91C1C;}
  .request .who {color: #92400E;}
</style>""", unsafe_allow_html=True)

# Session keys that belong to ONE user. Cleared whenever the simulated user changes.
ACCOUNT_KEYS = ("run", "connect_url", "selected", "results", "confirm_disconnect", "notice")


def clear_account_state():
    for k in ACCOUNT_KEYS:
        st.session_state.pop(k, None)
    st.session_state.conn = {}  # force a fresh connection lookup for the new user


# ---- 1. Who is using the app? ----------------------------------------------------------------
st.title("🗓 Itinerary agent")
st.caption("Search your travel notes, pick activities, and an AI agent writes a Google Doc itinerary. "
           "The AI asks for actions; Composio carries them out in the active user's Google account, "
           "only after you approve.")

qp = st.query_params
if "active_user" not in st.session_state:
    st.session_state.active_user = qp.get("user") if qp.get("user") in cx.USERS else "A"
    st.session_state.conn = {}
user_key = st.selectbox("Simulate user", list(cx.USERS), key="active_user",
                        format_func=lambda k: cx.USERS[k]["label"], on_change=clear_account_state)
user = cx.USERS[user_key]
st.caption(f"App user ID sent to Composio: `{user['user_id']}`. This dropdown only picks which customer "
           "the app acts for. It is a demo of account routing, not a login or real tenant isolation.")

# Back from Google sign-in? Composio adds ?status=... to the return link.
if qp.get("status"):
    st.info(f"Back from the Google sign-in. Composio reported: **{qp.get('status')}**. "
            "The status below is checked fresh from Composio.")
    st.session_state.conn = {}
    st.query_params.clear()
    st.query_params["user"] = user_key

# ---- 2. Google connection ----------------------------------------------------------------------
try:
    AUTH_CONFIG = st.session_state.get("auth_config") or cx.find_auth_config(create_if_missing=True)
    st.session_state.auth_config = AUTH_CONFIG
except cx.SetupError as e:
    st.error(str(e))
    st.stop()
except Exception as e:
    st.error(f"Couldn't reach Composio ({type(e).__name__}). Check the COMPOSIO_API_KEY in .env "
             f"and your internet connection. Details: {str(e)[:200]}")
    st.stop()


def connection(refresh=False):
    if refresh or user_key not in st.session_state.conn:
        st.session_state.conn[user_key] = cx.get_connection(user["user_id"], AUTH_CONFIG)
    return st.session_state.conn[user_key]


def on_connect():
    try:
        st.session_state.connect_url = cx.start_connection(user["user_id"], AUTH_CONFIG,
                                                           f"{APP_URL}/?user={user_key}")
    except Exception as e:
        st.session_state.notice = f"Couldn't start the Google sign-in ({type(e).__name__}): {str(e)[:200]}"


def on_disconnect(account_id):
    try:
        cx.disconnect(account_id)
        st.session_state.notice = (f"Disconnected User {user_key}'s Google connection in Composio "
                                   f"(…{account_id[-6:]}).")
    except Exception as e:
        st.session_state.notice = f"Disconnect failed ({type(e).__name__}): {str(e)[:200]}"
    st.session_state.pop("run", None)
    st.session_state.conn = {}


st.subheader(f"Google connection for User {user_key}")
if st.session_state.get("notice"):
    st.info(st.session_state.pop("notice"))
try:
    conn = connection()
except Exception as e:
    st.error(f"Couldn't check the connection ({type(e).__name__}): {str(e)[:200]}")
    st.stop()

c1, c2 = st.columns([3, 1])
if conn.ok:
    c1.success(f"Connected · {conn.email or 'email not available'} · connection …{conn.account_id[-6:]}")
else:
    c1.warning(f"Not connected ({conn.status}).")
if c2.button("↻ Refresh status", use_container_width=True):
    conn = connection(refresh=True)
    st.rerun()
if conn.note:
    st.caption(conn.note)

if not conn.ok:
    st.button(f"Connect Google for User {user_key}", type="primary", on_click=on_connect)
    if st.session_state.get("connect_url"):
        st.markdown(
            f"**Next:** open the sign-in link below **in a private (incognito) window** so Google doesn't "
            f"reuse an account you're already signed in to. Sign in with "
            f"**{'your new demo account' if user_key == 'A' else 'your burner account'}** only. "
            "When it's done, come back here and click **↻ Refresh status**.")
        st.code(st.session_state.connect_url, language=None)
        st.caption("Copy the link above (button at its right edge), then in Chrome press Cmd+Shift+N "
                   "and paste it into the new private window.")
else:
    with st.expander("Disconnect this user's Google (for the disconnect test)"):
        st.checkbox(f"Yes, remove User {user_key}'s Google connection from Composio", key="confirm_disconnect")
        st.button("Disconnect", disabled=not st.session_state.get("confirm_disconnect"),
                  on_click=on_disconnect, args=(conn.account_id,))

with st.expander("Permissions: what the AI can ask for vs. what Google granted"):
    try:
        _, meta = cx.tool_definitions(user["user_id"])
        st.markdown("**Tools shown to the AI** (the only actions it can request):")
        for slug, m in meta.items():
            st.markdown(f"- `{slug}` (v{m['version']}): {cx.PLAIN_TOOL_NAMES.get(slug, '')}. "
                        f"Google permissions Composio lists for it: "
                        + (", ".join(f"`{s.rsplit('/', 1)[-1]}`" for s in m["scopes_needed"]) or "none listed"))
    except Exception as e:
        st.caption(f"Couldn't load tool definitions ({type(e).__name__}).")
    try:
        acs = st.session_state.get("ac_summary") or cx.auth_config_summary(AUTH_CONFIG)
        st.session_state.ac_summary = acs
        st.markdown("**Google permissions the app asks for** (set once, by the developer, in Composio):")
        for s_ in acs["scopes_configured"] or []:
            st.markdown(f"- `{s_}`")
        allow = ", ".join(f"`{t}`" for t in acs.get("tools_available_for_execution") or []) or "not restricted"
        st.markdown(f"**Tools Composio will run for these connections** (Composio-side allow-list): {allow}")
    except Exception as e:
        st.caption(f"Couldn't load the auth config ({type(e).__name__}).")
    st.markdown("**Google permissions this connection actually holds** (what the user agreed to):")
    if conn.ok and conn.granted_scopes:
        for s in conn.granted_scopes:
            st.markdown(f"- `{s}`")
    else:
        st.caption("Not available (not connected, or Composio didn't report the granted scopes).")
    st.caption("If the granted list is broader than the tools need (e.g. full Google Drive access to create "
               "one doc), that gap is permission the app holds but doesn't use. See itinerary/README.md.")

# ---- Optional: the minimal connection test -----------------------------------------------------
run = st.session_state.get("run")
busy = bool(run and run["status"] in ("starting", "waiting_approval", "executing"))


def on_start(mode):
    if st.session_state.get("run") and st.session_state.run["status"] in ("starting", "waiting_approval", "executing"):
        return  # a run is already in progress: ignore repeated clicks
    c = st.session_state.conn.get(user_key)
    if not c or not c.ok:
        st.session_state.notice = "Connect Google for this user first."
        return
    if mode == "test":
        records, instr = [], f"Composio connection test · User {user_key}"
    else:
        records = agent.sanitize(list(st.session_state.get("selected", {}).values()))
        instr = st.session_state.get("instructions", "").strip()
    r = agent.new_run(user_key, user["user_id"], c.account_id, records, instr, c.email, mode)
    st.session_state.run = r
    agent.start(r)


with st.expander("Connection test (one approved tool call that creates an empty test doc)"):
    st.caption("Checks that the AI model, via OpenRouter, can request Composio's 'create document' tool, "
               "and that Composio can run it in this user's Google account after you approve.")
    st.button("Run connection test", disabled=busy or not conn.ok, on_click=on_start, args=("test",))

# ---- 3. Search and select ------------------------------------------------------------------------
st.subheader("Find activities")
st.session_state.setdefault("selected", {})
query = st.text_input("Search your travel notes", placeholder="e.g. temples in Taipei, night market food…")
if query:
    try:
        from search import hybrid
        res = hybrid(query, k=8, group=True)
        rows = res.rows if not res.error else []
        if res.error:
            st.error(res.error)
    except Exception as e:
        rows = []
        st.error(f"Search failed ({type(e).__name__}): {str(e)[:200]}")
    for row in rows:
        rid = row["id"]
        checked = st.checkbox(f"**{row['title']}** · {row['city']}, {row['country']}",
                              value=rid in st.session_state.selected, key=f"pick_{user_key}_{rid}",
                              help=(row.get("description") or "")[:300])
        if checked:
            st.session_state.selected[rid] = row
        else:
            st.session_state.selected.pop(rid, None)

sel = st.session_state.selected
if sel:
    st.markdown(f"**Selected ({len(sel)}):** " + " · ".join(r["title"] for r in sel.values()))
    if st.button("Clear selection"):
        st.session_state.selected = {}
        st.rerun()
else:
    st.caption("Nothing selected yet. Search, then tick the activities you want. Selections stay as you search again.")

# ---- 4. Instructions and build -------------------------------------------------------------------
st.text_area("Instructions for the agent (optional)", key="instructions",
             placeholder="e.g. 3 days, temples in the mornings")
st.button("Build itinerary", type="primary", disabled=busy or not sel or not conn.ok,
          on_click=on_start, args=("itinerary",))
if not conn.ok:
    st.caption("Connect Google for this user to enable the button.")

# ---- 5. Agent activity, approval, result ---------------------------------------------------------
run = st.session_state.get("run")
if run:
    st.subheader("Agent activity")
    st.caption(f"Run {run['run_id']} · User {run['user_key']} · status: **{run['status'].replace('_', ' ')}**. "
               "Every line below is a real request or response, written in plain language.")
    for a in run["activity"]:
        detail = f"<div class='detail'>{a['detail']}</div>" if a["detail"] else ""
        st.markdown(f"<div class='act {a['status']}'><span class='t'>{a['t']}</span>"
                    f"<span class='who'>{a['who']}:</span> {a['text']}{detail}</div>", unsafe_allow_html=True)

    for call in [p for p in run["pending"] if p["state"] == "pending"]:
        st.subheader("Approval needed")
        st.markdown(f"The AI wants to: **{agent.describe_call(call['name'], call['args'], run)}**  \n"
                    f"Google account: **{run.get('expected_email') or 'User ' + run['user_key']}** "
                    f"(connection …{run['account_id'][-6:]})")
        body = next((call["args"][k] for k in ("markdown", "content", "text", "markdown_text")
                     if isinstance(call["args"].get(k), str)), None)
        if body:
            with st.expander("Preview the content it will write", expanded=True):
                st.markdown(body)
        b1, b2 = st.columns(2)
        b1.button("✅ Approve and run", key=f"ok_{call['id']}", type="primary", use_container_width=True,
                  on_click=agent.approve, args=(run, call["id"], user_key))
        b2.button("✋ Reject", key=f"no_{call['id']}", use_container_width=True,
                  on_click=agent.reject, args=(run, call["id"]))

    if run["doc_url"]:
        st.success("Document created in Google Docs.")
        st.link_button("Open the Google Doc", run["doc_url"])
        st.caption("Open it while signed in to this user's Google account to confirm where it landed.")
    if not busy and st.button("Start over"):
        st.session_state.pop("run", None)
        st.rerun()
