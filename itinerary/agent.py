"""The itinerary agent: an AI model (via OpenRouter) that turns selected activities into a
Google Doc, and then the doc's days into Google Calendar events, by REQUESTING Composio tools.
Nothing runs without human approval.

The loop, in plain words:
1. The app sends the model: the rules (system prompt), the input (selected activities, or the
   finished itinerary plus a start date), and Composio's tool definitions for ONE service.
2. The model answers with one or more tool requests. The app does NOT run them. It parks them
   as "waiting for approval" and checks them (allowed tool? sensible dates?).
3. A human approves each one. Only then the app asks Composio to run it, for the active user's
   connection to that service. Composio returns the result (e.g. the new document's ID).
4. The app hands the results back to the model, which requests the next step. Back to step 2.
5. When the model stops requesting tools, the run is done.

Runs are plain dicts kept in Streamlit's session state. Every change goes through the
functions below, which check the current status first, so a double click or a page rerun can't
execute the same request twice.
"""

import datetime as dt
import json
import os
import re
import time
import uuid

from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

import composio_layer as cx

load_dotenv()

MODEL = os.getenv("AGENT_MODEL", "anthropic/claude-haiku-5.5")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_MODEL_TURNS = 6  # safety stop: each job needs about 3

SYSTEM_ITINERARY = f"""You are an itinerary-writing agent inside a travel app.

You receive travel activities the user selected from their own trip notes, plus optional
instructions. Turn them into a Google Doc itinerary using the tools provided.

Planning:
- Group the activities into days. If the instructions give a number of days, use it.
  Otherwise choose a sensible number. Keep activities in the same city on the same day
  where possible, and order them sensibly within a day.
- Use every selected activity exactly once.

Writing (be generous with what the notes contain, strict about what they don't):
- Under each day heading, one short italic line saying what the day is about, based only on
  that day's activities.
- For each activity, 2 to 4 sentences built from its note: what it is, what the notes say
  stood out, and any practical detail the notes mention (booking, cost, what to bring,
  how it went). If visit_count is present, mention it was visited that many times.
- If a note is short, keep that entry short. Never invent opening hours, prices, travel times,
  distances, addresses, transport, or details that aren't in the notes. You may follow
  ordering instructions (e.g. "temples in the mornings") by placing items in that order, but
  don't state clock times unless the note gives them.
- End with "## From your notes" listing practical tips that appear in the notes (booking,
  what to bring, warnings). Leave this section out if the notes have none.

Doc format (Markdown):
- Title: short, e.g. "Taiwan itinerary: 3 days". Decide the full day-by-day plan BEFORE step 1,
  because the title can't be changed later. The Markdown must start with "# " plus exactly the
  same title, and contain exactly as many "## Day N" sections as the title says. The app checks
  this and sends back any draft that doesn't match.
- "## Day N: [city or theme]" per day, then the italic line, then bullets:
  "- Morning (suggested): **Activity title** (category, city): note" or the same with
  "Afternoon (suggested)". You choose the slot from what suits the activity and the notes
  (e.g. the notes say morning light is best); it is a suggestion the user can swap, so never
  present it as a fact. Spread a day's activities across both slots where sensible.
  No tables, images or links.

Tools:
- Step 1: call {cx.CREATE_TOOL} with the title only.
- Step 2: call {cx.WRITE_TOOL} with the document ID returned by step 1 and the full Markdown.
- One tool at a time. No other tools. Don't ask questions. After the content is written,
  reply with one short sentence and no tool call.
"""

SYSTEM_TEST = f"""You are testing a Google Docs connection. Call {cx.CREATE_TOOL} exactly once to create
a document with the exact title given by the user. Do not call any other tool. After it
succeeds, reply with one short sentence and no tool call."""

SYSTEM_CALENDAR = f"""You turn a finished day-by-day itinerary into Google Calendar events.

You receive the itinerary (Markdown, with "## Day N" headings and one bullet per activity)
and the trip's start date.
- Create exactly ONE timed event per ACTIVITY (each bullet under a Day heading), using
  {cx.EVENT_TOOL}. A day with three activities gets three events on that date.
  Don't create events for the "From your notes" section.
- The activity's date = start date + (N - 1) days, where N is its Day number.
- Use the slot written on the activity's line (the user may have edited it):
  Morning = 09:00 to 12:00, Afternoon = 13:00 to 17:00. If a line has no slot, use Morning.
- start_datetime and end_datetime: local time with NO offset and no Z, e.g. 2027-01-13T09:00:00.
- timezone: the IANA timezone of the activity's city (e.g. Asia/Ho_Chi_Minh, Pacific/Honolulu).
- summary: the activity's bold title, exactly as written in the itinerary.
- description: first line "Suggested [morning/afternoon] slot (times are not from your notes).",
  second line "Day N: [the day's heading text]", then the activity's text from the itinerary,
  using only the itinerary's wording. No HTML.
- location: the activity's city.
- Request all the events in one response (several tool calls at once). No other tools.
  After they are done, reply with one short sentence and no tool call.
"""


class AgentError(Exception):
    """A failure that's safe to show on screen (never contains keys or raw payloads)."""


# ---- What the model is allowed to see about the activities --------------------------------

SAFE_FIELDS = ("title", "city", "country", "category", "description", "visit_count")


def sanitize(rows):
    """Only the selected rows, only display fields. No internal IDs, scores or the rest of the
    dataset. Descriptions are the already-masked notes stored in turbopuffer."""
    out = []
    for n, r in enumerate(rows, 1):
        item = {"item": n}
        for f in SAFE_FIELDS:
            v = r.get(f)
            if v in (None, ""):
                continue
            if f == "category":
                v = v.replace("_&_", " & ").replace("_", " ")
            if f == "description":
                v = re.sub(r"\s+", " ", v).strip()[:1500]
            if f == "visit_count" and (v or 1) <= 1:
                continue
            item[f] = v
        out.append(item)
    return out


# ---- OpenRouter ----------------------------------------------------------------------------

def call_model(messages, tools, parallel=False):
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        raise AgentError("No OpenRouter key. Add OPENROUTER_API_KEY=... to .env and restart.")
    body = {"model": MODEL, "messages": messages, "tools": tools, "tool_choice": "auto",
            "parallel_tool_calls": parallel, "temperature": 0, "max_tokens": 12000}
    try:
        r = requests.post(OPENROUTER_URL, headers={"Authorization": f"Bearer {key}"}, json=body, timeout=180)
    except requests.RequestException as e:
        raise AgentError(f"Couldn't reach OpenRouter ({type(e).__name__}).") from None
    if r.status_code != 200:
        try:
            msg = r.json().get("error", {}).get("message", "")
        except ValueError:
            msg = ""
        raise AgentError(f"OpenRouter returned HTTP {r.status_code}. {msg[:300]}")
    data = r.json()
    if not data.get("choices"):
        raise AgentError("OpenRouter returned no answer. " + str(data.get("error", ""))[:300])
    return data["choices"][0]["message"], data.get("usage") or {}


# ---- The run (a dict in session state) -----------------------------------------------------

def new_run(mode, user_key, user_id, account_id, expected_email=None, records=None, instructions="",
            itinerary_md=None, start_date=None, n_days=None):
    """Create a run. mode: "itinerary" | "test" (Docs) | "calendar".
    account_id is frozen here: the whole run uses this user's connection to that service."""
    return {
        "run_id": uuid.uuid4().hex[:8], "mode": mode,
        "service": "calendar" if mode == "calendar" else "docs",
        "user_key": user_key, "user_id": user_id, "account_id": account_id, "expected_email": expected_email,
        "status": "starting",  # starting → waiting_approval ⇄ executing → done | failed | rejected | stopped
        "messages": [], "tools": None, "tool_meta": None,
        "pending": [],  # tool requests from the model's latest turn
        "handled_call_ids": [],  # every request ever approved/rejected (duplicate guard)
        "doc_ids": [], "doc_title": None, "doc_url": None, "owner_email": None, "markdown": None,
        "events": [],  # calendar events created: {date, summary, link}
        "turns": 0, "records": records or [], "instructions": instructions,
        "itinerary_md": itinerary_md, "start_date": start_date, "n_days": n_days,
        "activity": [],
    }


def log(run, who, text, status="info", detail=None):
    run["activity"].append({"t": time.strftime("%H:%M:%S"), "who": who, "text": text,
                            "status": status, "detail": detail})


def _extract_doc_id(data):
    """Find the Google document ID in Composio's result, wherever the tool puts it."""
    if isinstance(data, dict):
        for k in ("documentId", "document_id", "id"):
            v = data.get(k)
            if isinstance(v, str) and len(v) > 20:
                return v
        for v in data.values():
            found = _extract_doc_id(v)
            if found:
                return found
    return None


def _find_key(data, key):
    if isinstance(data, dict):
        if key in data and data[key]:
            return data[key]
        for v in data.values():
            found = _find_key(v, key)
            if found:
                return found
    return None


def body_text(args):
    return next((args[k] for k in ("markdown", "content", "text", "markdown_text", "description")
                 if isinstance(args.get(k), str)), None)


def describe_call(call, run):
    """Plain-language one-liner for a tool request."""
    name, args = call["name"], call["args"]
    plain = cx.PLAIN_TOOL_NAMES.get(name, name)
    bits = []
    if name == cx.EVENT_TOOL:
        start = str(args.get("start_datetime") or args.get("start_date") or "?")
        end = str(args.get("end_datetime") or "")
        bits.append(f"“{args.get('summary', '(no title)')}” on {start[:10]}, {start[11:16]} to {end[11:16]} "
                    f"({args.get('timezone') or 'no timezone'})")
        if args.get("location"):
            bits.append(f"in {args['location']}")
    else:
        if args.get("title"):
            bits.append(f"title “{args['title']}”")
        doc = args.get("id") or args.get("document_id")
        if doc:
            reuse = " (the ID Composio returned in the earlier step ✓)" if doc in run["doc_ids"] else \
                    " (⚠ not an ID returned earlier in this run)"
            bits.append(f"document …{str(doc)[-8:]}{reuse}")
        text = body_text(args)
        if text:
            bits.append(f"{len(text.splitlines())} lines of content")
    return plain + (": " + ", ".join(bits) if bits else "")


def _title_days(title):
    m = re.search(r"(\d+)\s*days?\b", title or "", flags=re.I)
    return int(m.group(1)) if m else None


def _check_write(call, run):
    """Before a human sees the 'write content' request: does the content agree with the doc's title
    (set in the create step, can't be changed afterwards)? Returns a problem description or None."""
    md = body_text(call["args"]) or ""
    title = run.get("doc_title")
    problems = []
    days_in_body = count_days(md)
    days_in_title = _title_days(title)
    if days_in_title is not None and days_in_body != days_in_title:
        problems.append(f"the document title says {days_in_title} days but the content has {days_in_body} day sections")
    first = next((ln.strip() for ln in md.splitlines() if ln.strip()), "")
    if title and first.startswith("# ") and first[2:].strip() != title.strip():
        problems.append(f"the heading inside the content (\"{first[2:].strip()}\") differs from the document title (\"{title}\")")
    return "; ".join(problems) or None


def _check_call(call, run):
    """App-side checks before a human sees the request. Returns a warning string or None."""
    if call["name"] != cx.EVENT_TOOL:
        return None
    a = call["args"]
    s_raw, e_raw = str(a.get("start_datetime") or ""), str(a.get("end_datetime") or "")
    if any(x.endswith("Z") or re.search(r"[+-]\d{1,2}:?\d{2}$", x[10:]) for x in (s_raw, e_raw)):
        return "Times include a UTC offset; they must be local times plus a timezone."
    try:
        start = dt.datetime.fromisoformat(s_raw)
        end = dt.datetime.fromisoformat(e_raw)
    except ValueError:
        return "Start/end times are missing or not in YYYY-MM-DDTHH:MM:SS format."
    try:
        ZoneInfo(a.get("timezone") or "")
    except Exception:
        return f"“{a.get('timezone') or '(none)'}” isn't a valid timezone name, so Google would fall back to UTC."
    trip_start = dt.date.fromisoformat(run["start_date"])
    trip_end = trip_start + dt.timedelta(days=(run["n_days"] or 1) - 1)
    if not trip_start <= start.date() <= trip_end:
        return f"Date {start.date()} is outside the trip ({trip_start} to {trip_end})."
    slot = {("09:00", "12:00"): "morning", ("13:00", "17:00"): "afternoon"}.get(
        (start.strftime("%H:%M"), end.strftime("%H:%M")) if start.date() == end.date() else None)
    if not slot:
        return "Times aren't one of the two blocks (9:00 to 12:00 or 13:00 to 17:00, same day)."
    title = (a.get("summary") or "").strip().lower()
    plan = plan_slots(run["itinerary_md"]).get(title)
    if not plan:
        return "This title isn't one of the activities in the itinerary."
    day_n, planned_slot = plan
    want_date = trip_start + dt.timedelta(days=day_n - 1)
    if start.date() != want_date:
        return f"The itinerary has this on Day {day_n} ({want_date}), not {start.date()}."
    if planned_slot and planned_slot != slot:
        return f"The itinerary says {planned_slot} for this, but the request is for the {slot}."
    me = (start.date().isoformat(), title)
    taken = [(str(p["args"].get("start_datetime") or "")[:10], (p["args"].get("summary") or "").strip().lower())
             for p in run["pending"] if p is not call and p["state"] != "rejected"]
    taken += [(e["date"], (e["summary"] or "").strip().lower()) for e in run["events"]]
    if me in taken:
        return f"There's already an event called this on {start.date()} in this run."
    return None


def plan_slots(markdown):
    """From the itinerary text (possibly edited by the user): activity title (lowercase) ->
    (day number, "morning" | "afternoon" | None), read from each bullet's slot label."""
    out, day = {}, None
    for line in (markdown or "").splitlines():
        m = re.match(r"^##\s*(?:\*\*)?\s*Day\s+(\d+)", line, flags=re.I)
        if m:
            day = int(m.group(1))
            continue
        if re.match(r"^##\s", line):
            day = None
            continue
        b = re.match(r"^\s*[-*]\s+(.*?)\*\*(.+?)\*\*", line)
        if day and b:
            prefix = b.group(1).lower()
            slot = "afternoon" if "afternoon" in prefix else "morning" if "morning" in prefix else None
            out[b.group(2).strip().lower()] = (day, slot)
    return out


def _take_model_turn(run):
    """Ask the model for its next move. Parks any tool requests for approval."""
    if run["turns"] >= MAX_MODEL_TURNS:
        run["status"] = "failed"
        log(run, "App", f"Stopped after {MAX_MODEL_TURNS} AI turns (safety limit).", "error")
        return
    run["turns"] += 1
    msg, usage = call_model(run["messages"], run["tools"], parallel=run["mode"] == "calendar")
    tokens = usage.get("total_tokens")
    run["messages"].append({k: v for k, v in msg.items() if k in ("content", "tool_calls") and v is not None}
                           | {"role": "assistant"})
    calls = msg.get("tool_calls") or []
    made_something = run["doc_ids"] or run["events"]
    if not calls:
        run["status"] = "done" if made_something else "failed"
        text = (msg.get("content") or "").strip() or "(no message)"
        log(run, "AI model", f"Finished: {text[:300]}", "ok" if made_something else "error",
            f"{tokens} tokens" if tokens else None)
        if not made_something:
            log(run, "App", "The model stopped without doing anything.", "error")
        return
    allowed_here = set(cx.SERVICES[run["service"]]["tools"])
    for c in calls:
        name = c["function"]["name"]
        try:
            args = json.loads(c["function"].get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        call = {"id": c["id"], "name": name, "args": args, "state": "pending" if name in allowed_here else "blocked"}
        run["pending"].append(call)
        if call["state"] == "blocked":
            log(run, "App", f"Blocked a request for a tool that isn't allowed here ({name}).", "error")
            continue
        if name == cx.WRITE_TOOL:
            problem = _check_write(call, run)
            if problem:
                call["state"] = "bounced"
                call["problem"] = problem
                log(run, "App", f"Sent the AI's draft back without writing anything: {problem}.", "error")
                continue
        call["warning"] = _check_call(call, run)
        log(run, "AI model", f"Requested: {describe_call(call, run)}", "request",
            f"Tool: {name}" + (f" · {tokens} tokens this turn" if tokens else "")
            + (f" · ⚠ {call['warning']}" if call["warning"] else ""))
    n_pending = len([p for p in run["pending"] if p["state"] == "pending"])
    if n_pending > 1:
        log(run, "App", f"The AI asked for {n_pending} actions at once. Each one waits for your approval.")
    for p in run["pending"]:
        if p["state"] in ("blocked", "bounced"):
            err = "Tool not allowed." if p["state"] == "blocked" else (
                f"Not written. Fix this and call {cx.WRITE_TOOL} again with the corrected full Markdown: "
                f"{p['problem']}. The document title is fixed: \"{run.get('doc_title')}\".")
            run["messages"].append({"role": "tool", "tool_call_id": p["id"],
                                    "content": json.dumps({"successful": False, "error": err})})
            run["handled_call_ids"].append(p["id"])
            p["state"] = "done_blocked"
    if any(p["state"] == "pending" for p in run["pending"]):
        run["status"] = "waiting_approval"
    else:
        run["pending"] = []
        _take_model_turn(run)


def start(run):
    """Called once, from a button's callback."""
    if run["status"] != "starting":
        return
    try:
        tools, meta = cx.tool_definitions(run["user_id"], run["service"])
        if run["mode"] == "test":
            tools = [t for t in tools if t["function"]["name"] == cx.CREATE_TOOL]
        run["tools"], run["tool_meta"] = tools, meta
        trimmed = [f"{s} (v{m['version']}, {len(m['input_fields'])} of {m['all_fields']} input fields)"
                   for s, m in meta.items() if s in [t["function"]["name"] for t in tools]]
        log(run, "App", f"Gave the AI exactly {len(tools)} tool(s), defined by Composio: " + ", ".join(trimmed))
        if run["mode"] == "test":
            system, user = SYSTEM_TEST, f"Title: {run['instructions']}"
            log(run, "App", f"Asked the AI model ({MODEL}) to create a test doc. No travel data was sent.")
        elif run["mode"] == "calendar":
            system = SYSTEM_CALENDAR
            user = (f"Trip start date: {run['start_date']}\nNumber of days: {run['n_days']}\n\n"
                    f"Itinerary:\n{run['itinerary_md']}")
            log(run, "App", f"Sent the AI the finished itinerary ({run['n_days']} days) and your start date "
                f"{run['start_date']}. Nothing else.")
        else:
            system = SYSTEM_ITINERARY
            user = json.dumps({"activities": run["records"], "instructions": run["instructions"] or "(none)"},
                              ensure_ascii=False, indent=1)
            log(run, "App", f"Sent the AI model ({MODEL}) your {len(run['records'])} selected activities "
                "(title, place, category, visits, note) and your instructions. Nothing else from your data.")
        run["messages"] = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        _take_model_turn(run)
    except (AgentError, cx.SetupError) as e:
        run["status"] = "failed"
        log(run, "App", str(e), "error")
    except Exception as e:  # unexpected: show the type, not the payload
        run["status"] = "failed"
        log(run, "App", f"Unexpected error starting the run ({type(e).__name__}): {str(e)[:200]}", "error")


def _after_handled(run):
    """Once every request from this turn is approved or rejected, decide what happens next."""
    if any(p["state"] == "pending" for p in run["pending"]):
        run["status"] = "waiting_approval"
        return
    states = [p["state"] for p in run["pending"]]
    run["pending"] = []
    if "failed" in states:
        run["status"] = "failed"
        log(run, "App", "Stopped because an action failed. Nothing is retried automatically.", "error")
        return
    if "rejected" in states:
        run["status"] = "stopped" if any(s == "done" for s in states) or run["doc_ids"] or run["events"] else "rejected"
        log(run, "App", "Stopped here because you rejected at least one request. Approved actions were kept.", "info")
        return
    try:
        _take_model_turn(run)
    except AgentError as e:
        run["status"] = "failed"
        log(run, "App", str(e), "error")


def approve(run, call_id, active_user_key):
    """Approve one tool request. Guarded against duplicates and user mix-ups."""
    call = next((p for p in run["pending"] if p["id"] == call_id), None)
    if call is None or call_id in run["handled_call_ids"] or call["state"] != "pending":
        log(run, "App", "Ignored a repeated click: that request was already handled.")
        return
    if active_user_key != run["user_key"]:
        log(run, "App", "Refused: the active user changed since this run started.", "error")
        run["status"] = "failed"
        return
    # Mark as handled BEFORE calling Composio, so a rerun mid-call can never send it twice.
    call["state"] = "executing"
    run["handled_call_ids"].append(call_id)
    run["status"] = "executing"
    log(run, "You", f"Approved: {describe_call(call, run)}", "ok")

    allowed_fields = set(run["tool_meta"][call["name"]]["input_fields"])
    args = {k: v for k, v in call["args"].items() if k in allowed_fields}
    dropped = set(call["args"]) - set(args)
    if dropped:
        log(run, "App", f"Dropped fields the AI isn't allowed to set: {', '.join(sorted(dropped))}.")
    fixed = cx.FIXED_ARGS.get(call["name"])
    log(run, "App → Composio", f"Run {call['name']} for User {run['user_key']} (user ID {run['user_id']}), "
        f"using their {cx.SERVICES[run['service']]['label']} connection …{run['account_id'][-6:]}",
        detail=("Fixed by the app, not the AI: " + ", ".join(f"{k}={v}" for k, v in fixed.items())) if fixed else None)
    try:
        result = cx.execute(call["name"], args, run["user_id"], run["account_id"],
                            run["tool_meta"][call["name"]]["version"])
    except Exception as e:
        result = {"successful": False, "data": None, "error": f"{type(e).__name__}: {str(e)[:300]}"}
    ok = bool(result.get("successful"))
    call["state"] = "done" if ok else "failed"
    data = result.get("data")
    if ok:
        if call["name"] == cx.EVENT_TOOL:
            link = _find_key(data, "htmlLink")
            organizer = _find_key(data, "organizer")
            org_email = organizer.get("email") if isinstance(organizer, dict) else None
            when = str(args.get("start_datetime") or "")
            run["events"].append({"date": when[:10], "time": f"{when[11:16]} to {str(args.get('end_datetime') or '')[11:16]}",
                                  "summary": args.get("summary"), "link": link})
            log(run, "Composio → Google", "Completed ✓ · event created"
                + (f" in the calendar of {org_email}" if org_email else ""), "ok")
            exp = run.get("expected_email")
            if org_email and exp and org_email.lower() != exp.lower():
                log(run, "App check", f"Calendar owner {org_email} does NOT match {exp} ✗", "error")
        else:
            doc_id = _extract_doc_id(data)
            if doc_id and doc_id not in run["doc_ids"]:
                run["doc_ids"].append(doc_id)
                run["doc_url"] = f"https://docs.google.com/document/d/{doc_id}/edit"
            log(run, "Composio → Google", "Completed ✓" + (f" · document ID …{doc_id[-8:]}" if doc_id else ""), "ok")
            if call["name"] == cx.WRITE_TOOL:
                run["markdown"] = body_text(args)
            if call["name"] == cx.CREATE_TOOL:
                run["doc_title"] = args.get("title")
            if doc_id and call["name"] == cx.CREATE_TOOL:
                _verify_owner(run, doc_id)
    else:
        log(run, "Composio → Google", f"Failed ✗ · {str(result.get('error'))[:300]}", "error")

    content = json.dumps({"successful": ok, "data": data, "error": result.get("error")}, default=str)[:4000]
    run["messages"].append({"role": "tool", "tool_call_id": call_id, "content": content})
    if not ok:  # don't run anything else from this batch
        for p in run["pending"]:
            if p["state"] == "pending":
                p["state"] = "rejected"
                run["handled_call_ids"].append(p["id"])
                run["messages"].append({"role": "tool", "tool_call_id": p["id"],
                                        "content": json.dumps({"successful": False, "error": "Skipped."})})
    _after_handled(run)


def approve_all(run, active_user_key):
    for p in [p for p in run["pending"] if p["state"] == "pending" and not p.get("warning")]:
        if run["status"] in ("failed",):
            break
        approve(run, p["id"], active_user_key)


def _verify_owner(run, doc_id):
    """App-side check (not the agent): which Google account owns the new doc?"""
    owner = cx.doc_owner_email(doc_id, run["user_id"], run["account_id"])
    run["owner_email"] = owner
    expected = run.get("expected_email")
    if owner and expected:
        same = owner.lower() == expected.lower()
        log(run, "App check", f"Google Drive says the doc's owner is {owner}: "
            + ("matches this user's connected account ✓" if same else f"does NOT match {expected} ✗"),
            "ok" if same else "error")
    elif owner:
        log(run, "App check", f"Google Drive says the doc's owner is {owner}.")
    else:
        log(run, "App check", "Couldn't read the doc's owner automatically. Open the link while signed in "
            "to this user's Google account to confirm.")


def reject(run, call_id):
    call = next((p for p in run["pending"] if p["id"] == call_id), None)
    if call is None or call_id in run["handled_call_ids"] or call["state"] != "pending":
        return
    call["state"] = "rejected"
    run["handled_call_ids"].append(call_id)
    run["messages"].append({"role": "tool", "tool_call_id": call_id,
                            "content": json.dumps({"successful": False, "error": "Rejected by the user."})})
    log(run, "You", f"Rejected: {describe_call(call, run)}. Nothing was sent to Google for it.", "error")
    _after_handled(run)


def count_days(markdown):
    return len(re.findall(r"^##\s*(?:\*\*)?\s*Day\s+\d+", markdown or "", flags=re.M | re.I))


def normalize_export(markdown):
    """Google's Markdown export differs from what we wrote: headings come back wrapped in bold
    ("## **Day 1: X**"), bullets use "*", and some punctuation is backslash-escaped. Undo that."""
    md = re.sub(r"\\([\\`*_{}\[\]()#+\-.!:|~])", r"\1", markdown or "")
    md = re.sub(r"^(#+)\s*\*\*(.*?)\*\*\s*$", r"\1 \2", md, flags=re.M)
    md = re.sub(r"^(\s*)\* ", r"\1- ", md, flags=re.M)
    return md
