"""The itinerary parts of the travel search page (Streamlit).

- user_bar(): top of the page. "Simulate user" dropdown + each user's Google connections.
- add_button(): the "Add to itinerary" button under each search result.
- panel(): below the results. Selected activities, instructions, Build, the agent's activity
  log, approvals, the doc link, then "Push to Google Calendar".

The dropdown is NOT a login system. It demonstrates routing actions to the right user's
connection, not authentication or tenant isolation. See itinerary/README.md.
"""

import datetime as dt
import html

import streamlit as st

import agent
import composio_layer as cx

APP_URL = "http://localhost:8501"
SERVICES = ("docs", "calendar")

# Session keys that belong to ONE user. Cleared whenever the simulated user changes.
ACCOUNT_KEYS = ("run", "cal_run", "connect_url", "selected", "notice", "confirm_disconnect_docs",
                "confirm_disconnect_calendar", "ac_summary")

CSS = """
<style>
  .act {font-size: 0.86rem; padding: 4px 0; border-bottom: 1px solid #ECEBE6;}
  .act .who {font-weight: 600; color: #0F766E;}
  .act .t {color: #9CA3AF; font-size: 0.75rem; margin-right: 6px;}
  .act .detail {color: #6B7280; font-size: 0.78rem;}
  .act.error .who {color: #B91C1C;}
  .act.request .who {color: #92400E;}
  .userbar {background: #F0EFEA; border-radius: 10px; padding: 0.6rem 0.9rem; margin-bottom: 0.6rem;}
</style>
"""


def _clear_account_state():
    for k in ACCOUNT_KEYS:
        st.session_state.pop(k, None)
    st.session_state.conn = {}


def _user():
    return st.session_state.active_user, cx.USERS[st.session_state.active_user]


def connection(service, refresh=False):
    key, user = _user()
    cache = st.session_state.setdefault("conn", {})
    if refresh or (key, service) not in cache:
        cache[(key, service)] = cx.get_connection(user["user_id"], service)
    return cache[(key, service)]


def _busy(name="run"):
    r = st.session_state.get(name)
    return bool(r and r["status"] in ("starting", "waiting_approval", "executing"))


# ---- Top of page ---------------------------------------------------------------------------

def user_bar():
    st.markdown(CSS, unsafe_allow_html=True)
    qp = st.query_params
    if "active_user" not in st.session_state:
        st.session_state.active_user = qp.get("user") if qp.get("user") in cx.USERS else "A"
        st.session_state.conn = {}
    if qp.get("status"):  # back from a Google sign-in: Composio adds ?status=...
        st.session_state.notice = f"Back from the Google sign-in (Composio reported: {qp.get('status')})."
        st.session_state.conn = {}
        st.session_state.pop("connect_url", None)
        st.query_params.clear()

    c1, c2, c3 = st.columns([1.3, 1, 1])
    c1.selectbox("Simulate user", list(cx.USERS), key="active_user", format_func=lambda k: cx.USERS[k]["label"],
                 on_change=_clear_account_state,
                 help="Picks which customer the app acts for. Not a login: it shows account routing only.")
    key, user = _user()
    for col, service in zip((c2, c3), SERVICES):
        label = cx.SERVICES[service]["label"]
        try:
            c = connection(service)
            col.markdown(f"**{label}**  \n" + (f"🟢 {c.email or 'connected'}" if c.ok else f"⚪ {c.status}"))
        except Exception as e:
            col.markdown(f"**{label}**  \n🔴 can't reach Composio ({type(e).__name__})")
    if st.session_state.get("notice"):
        st.info(st.session_state.pop("notice"))
    with st.expander(f"Google connections for User {key} (app user ID `{user['user_id']}`)",
                     expanded=bool(st.session_state.get("connect_url"))):
        _connections_panel()


def _on_connect(service):
    key, user = _user()
    try:
        url = cx.start_connection(user["user_id"], service, f"{APP_URL}/?user={key}")
        st.session_state.connect_url = (service, url)
    except Exception as e:
        st.session_state.notice = f"Couldn't start the Google sign-in ({type(e).__name__}): {str(e)[:200]}"


def _on_disconnect(service, account_id):
    key, _ = _user()
    try:
        cx.disconnect(account_id)
        st.session_state.notice = (f"Disconnected User {key}'s {cx.SERVICES[service]['label']} connection in Composio "
                                   f"(…{account_id[-6:]}). Google still lists Composio until you remove it at "
                                   "myaccount.google.com/connections.")
    except Exception as e:
        st.session_state.notice = f"Disconnect failed ({type(e).__name__}): {str(e)[:200]}"
    st.session_state.pop("run" if service == "docs" else "cal_run", None)
    st.session_state.conn = {}


def _connections_panel():
    key, user = _user()
    st.caption("Each user connects each Google service separately, through Composio's hosted sign-in. "
               "The app never sees Google passwords or tokens; Composio stores them.")
    if st.button("↻ Refresh status"):
        st.session_state.conn = {}
        st.rerun()
    for service in SERVICES:
        s = cx.SERVICES[service]
        st.markdown(f"#### {s['label']}")
        try:
            c = connection(service)
        except Exception as e:
            st.error(f"Couldn't check ({type(e).__name__}): {str(e)[:200]}")
            continue
        if c.ok:
            st.success(f"Connected · {c.email or 'email not available'} · connection …{c.account_id[-6:]}")
            if c.note:
                st.caption(c.note)
        else:
            st.warning(f"Not connected ({c.status}).")
            st.button(f"Connect {s['label']} for User {key}", key=f"connect_{service}", on_click=_on_connect,
                      args=(service,), type="primary")
            pending = st.session_state.get("connect_url")
            if pending and pending[0] == service:
                who = "your new demo account" if key == "A" else "your burner account"
                st.markdown(f"Open this link **in a private window** (Cmd+Shift+N) and sign in with **{who}** only. "
                            "Then come back and click **↻ Refresh status**.")
                st.code(pending[1], language=None)
        with st.popover("Permissions: tools vs. what Google granted"):
            try:
                acs = cx.auth_config_summary(cx.find_auth_config(service))
                st.markdown("**The app asks Google for** (set once by the developer in Composio):")
                st.markdown("\n".join(f"- `{x}`" for x in acs["scopes_configured"] or []) or "_not reported_")
                allow = ", ".join(f"`{t}`" for t in acs.get("tools_available_for_execution") or []) or "not restricted"
                st.markdown(f"**Composio will only run:** {allow}")
                _, meta = cx.tool_definitions(user["user_id"], service)
                for slug, m in meta.items():
                    st.markdown(f"**AI sees `{slug}`** (v{m['version']}) with {len(m['input_fields'])} of "
                                f"{m['all_fields']} input fields: {', '.join(m['input_fields'])}. Composio lists "
                                "these Google permissions as enough: "
                                + ", ".join(f"`{x.rsplit('/', 1)[-1]}`" for x in m["scopes_needed"]))
            except Exception as e:
                st.caption(f"Couldn't load details ({type(e).__name__}).")
            st.markdown("**This connection actually holds:** "
                        + (", ".join(f"`{x.rsplit('/', 1)[-1]}`" for x in c.granted_scopes) if c.ok and c.granted_scopes
                           else "_not connected or not reported_"))
        if c.ok:
            cb = st.checkbox(f"Yes, disconnect User {key}'s {s['label']}", key=f"confirm_disconnect_{service}")
            st.button("Disconnect", key=f"disc_{service}", disabled=not cb, on_click=_on_disconnect,
                      args=(service, c.account_id))


# ---- Add buttons on search results ---------------------------------------------------------

def _toggle(row):
    sel = st.session_state.setdefault("selected", {})
    if row["id"] in sel:
        sel.pop(row["id"])
    else:
        sel[row["id"]] = row


def add_button(row, key_prefix):
    sel = st.session_state.setdefault("selected", {})
    on = row["id"] in sel
    st.button("✓ In itinerary" if on else "＋ Add to itinerary", key=f"add_{key_prefix}_{row['id']}",
              on_click=_toggle, args=(row,), type="secondary", use_container_width=True,
              help="Click again to remove." if on else None)


# ---- The itinerary panel -------------------------------------------------------------------

def _start_docs(mode):
    if _busy("run"):
        return  # a run is already in progress: ignore repeated clicks
    key, user = _user()
    c = st.session_state.conn.get((key, "docs"))
    if not c or not c.ok:
        st.session_state.notice = "Connect Google Docs for this user first."
        return
    if mode == "test":
        r = agent.new_run("test", key, user["user_id"], c.account_id, c.email,
                          instructions=f"Composio connection test · User {key}")
    else:
        r = agent.new_run("itinerary", key, user["user_id"], c.account_id, c.email,
                          records=agent.sanitize(list(st.session_state.get("selected", {}).values())),
                          instructions=st.session_state.get("instructions", "").strip())
    st.session_state.pop("cal_run", None)
    st.session_state.run = r
    agent.start(r)


def _start_calendar():
    if _busy("cal_run"):
        return
    key, user = _user()
    c = st.session_state.conn.get((key, "calendar"))
    doc_run = st.session_state.get("run")
    if not c or not c.ok or not doc_run or not doc_run.get("markdown"):
        st.session_state.notice = "Connect Google Calendar and build an itinerary first."
        return
    md, source = doc_run["markdown"], "copy"
    if doc_run.get("doc_ids"):
        live = cx.doc_markdown(doc_run["doc_ids"][-1], doc_run["user_id"], doc_run["account_id"])
        if live and agent.count_days(live):
            md, source = agent.normalize_export(live), "live"
    r = agent.new_run("calendar", key, user["user_id"], c.account_id, c.email, itinerary_md=md,
                      start_date=st.session_state.trip_start.isoformat(), n_days=agent.count_days(md))
    if source == "live":
        agent.log(r, "App → Composio", "Read the CURRENT version of your Google Doc (read-only, through Composio, "
                  "with User " + key + "'s Docs connection), so any edits you made there are used.", "ok")
    else:
        agent.log(r, "App", "Couldn't read the Google Doc back, so this uses the app's copy of what the AI "
                  "wrote. Edits made in Google Docs are NOT included.", "error")
    st.session_state.cal_run = r
    agent.start(r)


def _activity(run):
    st.caption(f"Run {run['run_id']} · User {run['user_key']} · {cx.SERVICES[run['service']]['label']} · "
               f"status: **{run['status'].replace('_', ' ')}**. Every line is a real request or response, "
               "in plain language.")
    for a in run["activity"]:
        detail = f"<div class='detail'>{html.escape(a['detail'])}</div>" if a["detail"] else ""
        st.markdown(f"<div class='act {a['status']}'><span class='t'>{a['t']}</span>"
                    f"<span class='who'>{html.escape(a['who'])}:</span> {html.escape(a['text'])}{detail}</div>",
                    unsafe_allow_html=True)


def _approvals(run):
    key, _ = _user()
    pending = [p for p in run["pending"] if p["state"] == "pending"]
    if not pending:
        return
    acct = run.get("expected_email") or f"User {run['user_key']}"
    st.markdown(f"#### Approval needed ({len(pending)})")
    st.caption(f"Runs in **{acct}**'s {cx.SERVICES[run['service']]['label']} "
               f"(connection …{run['account_id'][-6:]}). Nothing happens until you approve.")
    if len(pending) > 1:
        clean = [p for p in pending if not p.get("warning")]
        st.button(f"✅ Approve all {len(clean)} listed below" + (" (skips ones with warnings)" if len(clean) < len(pending) else ""),
                  key=f"all_{run['run_id']}_{run['turns']}", type="primary",
                  on_click=agent.approve_all, args=(run, key), disabled=not clean)
    for call in pending:
        with st.container(border=True):
            st.markdown(f"**{agent.describe_call(call, run)}**")
            if call.get("warning"):
                st.warning(f"App check: {call['warning']}")
            body = agent.body_text(call["args"])
            if body:
                with st.expander("Preview the content", expanded=run["mode"] != "calendar"):
                    st.markdown(body) if run["mode"] != "calendar" else st.text(body)
            b1, b2 = st.columns(2)
            b1.button("✅ Approve and run", key=f"ok_{call['id']}", use_container_width=True,
                      on_click=agent.approve, args=(run, call["id"], key))
            b2.button("✋ Reject", key=f"no_{call['id']}", use_container_width=True,
                      on_click=agent.reject, args=(run, call["id"]))


def panel():
    key, _ = _user()
    st.divider()
    st.header("🗓 Itinerary")
    sel = st.session_state.setdefault("selected", {})
    if sel:
        st.markdown(f"**Selected ({len(sel)}):** " + " · ".join(f"{r['title']} ({r['city']})" for r in sel.values()))
        if st.button("Clear selection"):
            st.session_state.selected = {}
            st.rerun()
    else:
        st.caption("Nothing selected yet. Click **＋ Add to itinerary** under any search result. "
                   "Selections stay while you search again.")
    try:
        docs = connection("docs")
    except Exception:
        docs = cx.Connection("unknown")
    st.text_area("Instructions for the agent (optional)", key="instructions",
                 placeholder="e.g. 3 days, temples in the mornings")
    c1, c2 = st.columns([1, 2])
    c1.button("Build itinerary", type="primary", disabled=_busy("run") or not sel or not docs.ok,
              on_click=_start_docs, args=("itinerary",))
    if not docs.ok:
        c2.caption(f"Connect Google Docs for User {key} at the top of the page to enable this.")
    with st.expander("Connection test (one approved call that creates an empty doc)"):
        st.button("Run connection test", disabled=_busy("run") or not docs.ok, on_click=_start_docs, args=("test",))

    run = st.session_state.get("run")
    if run:
        st.subheader("Agent activity: Google Doc")
        _activity(run)
        _approvals(run)
        if run["doc_url"]:
            st.success("Document created in Google Docs.")
            st.link_button("Open the Google Doc", run["doc_url"])
            st.caption("Open it while signed in to this user's Google account.")
        if not _busy("run") and st.button("Start over"):
            st.session_state.pop("run", None)
            st.session_state.pop("cal_run", None)
            st.rerun()

    if run and run["mode"] == "itinerary" and run["status"] == "done" and run.get("markdown"):
        _calendar_section(run)


def _calendar_section(doc_run):
    key, _ = _user()
    st.subheader("📅 Push to Google Calendar")
    n = agent.count_days(doc_run["markdown"])  # the live doc is re-read when you click Plan
    st.caption(f"Turns each activity in the {n}-day itinerary into its own event on its day, starting on the "
               "date you pick: Morning = 9:00 to 12:00, Afternoon = 13:00 to 17:00, in each city's local time. "
               "The slots are the AI's suggestions (your notes have no times). Swap them in the Google Doc "
               "first if you like: the app reads the doc's current version when you click Plan.")
    try:
        cal = connection("calendar")
    except Exception:
        cal = cx.Connection("unknown")
    st.date_input("Trip start date", key="trip_start", value=dt.date.today() + dt.timedelta(days=30),
                  format="YYYY-MM-DD")
    st.button("Plan calendar events", type="primary", disabled=_busy("cal_run") or not cal.ok or n == 0,
              on_click=_start_calendar)
    if not cal.ok:
        st.caption(f"Connect Google Calendar for User {key} at the top of the page to enable this.")
    cal_run = st.session_state.get("cal_run")
    if cal_run:
        _activity(cal_run)
        _approvals(cal_run)
        for e in cal_run["events"]:
            st.markdown(f"- {e['date']} {e.get('time', '')}: {e['summary']}" + (f" ([open]({e['link']}))" if e.get("link") else ""))
