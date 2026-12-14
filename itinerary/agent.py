"""The itinerary agent: an AI model (via OpenRouter) that turns selected activities into a
Google Doc by REQUESTING Composio's Google Docs tools. Nothing runs without human approval.

The loop, in plain words:
1. The app sends the model: the rules (system prompt), the selected activities (only those,
   only safe fields), the user's instructions, and Composio's tool definitions.
2. The model answers with a tool request ("call GOOGLEDOCS_CREATE_DOCUMENT with title=...").
   The app does NOT run it. It parks it as "waiting for approval".
3. A human clicks Approve. Only then the app asks Composio to run it, for the active user's
   Google connection. Composio returns the result (e.g. the new document ID).
4. The app hands that result back to the model, which requests the next step (write the
   content into the document with that ID). Back to step 2.
5. When the model stops requesting tools, the run is done.

The run is a plain dict kept in Streamlit's session state. Every change goes through the
functions below, which check the current status first, so a double click or a page rerun can't
execute the same request twice.
"""

import json
import os
import re
import time
import uuid

import requests
from dotenv import load_dotenv

import composio_layer as cx

load_dotenv()

MODEL = os.getenv("AGENT_MODEL", "anthropic/claude-haiku-5.5")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_MODEL_TURNS = 6  # safety stop: the job needs ~3 (create, write, final message)

SYSTEM = f"""You are an itinerary-writing agent inside a travel app.

You receive travel activities the user selected from their own trip notes, plus optional
instructions. Turn them into a simple Google Doc itinerary using the tools provided.

Planning rules:
- Group the activities into days. If the instructions give a number of days, use it.
  Otherwise choose a sensible number. Keep activities in the same city on the same day
  where possible, and order them sensibly within a day.
- For each activity write one short note (one or two sentences) using ONLY facts in that
  activity's source text. Never invent opening hours, prices, travel times, distances,
  addresses, transport, or details that aren't in the source. If the source says little,
  say little. You may follow ordering instructions (e.g. "temples in the mornings") by
  placing items in that order, but don't state clock times unless the source gives them.
- Use every selected activity exactly once.

Doc format (keep it plain):
- Title: short, e.g. "Taiwan itinerary: 3 days".
- Content in Markdown: one "## Day N: <city or theme>" heading per day, then "- **Activity
  title**: note" bullets. No tables, images, links or other styling.

Tool rules:
- Step 1: call {cx.CREATE_TOOL} to create the document with the title.
- Step 2: call {cx.WRITE_TOOL} with the document ID returned by step 1 to write the content.
- Call one tool at a time. Do not call any other tools. Do not ask questions; make reasonable
  choices. After the content is written, reply with one short sentence and no tool call.
"""


TEST_SYSTEM = f"""You are testing a Google Docs connection. Call {cx.CREATE_TOOL} exactly once to create
a document with the exact title given by the user. Do not call any other tool. After it
succeeds, reply with one short sentence and no tool call."""


class AgentError(Exception):
    """A failure that's safe to show on screen (never contains keys or raw payloads)."""


# ---- What the model is allowed to see about the activities --------------------------------

SAFE_FIELDS = ("title", "city", "country", "category", "description", "visit_count")


def sanitize(rows):
    """Only the selected rows, only display fields, trimmed. No internal IDs, scores or the
    rest of the dataset. Descriptions are the already-masked notes stored in turbopuffer."""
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
                v = re.sub(r"\s+", " ", v).strip()[:600]
            if f == "visit_count" and (v or 1) <= 1:
                continue
            item[f] = v
        out.append(item)
    return out


# ---- OpenRouter ----------------------------------------------------------------------------

def call_model(messages, tools):
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        raise AgentError("No OpenRouter key. Add OPENROUTER_API_KEY=... to .env and restart.")
    body = {"model": MODEL, "messages": messages, "tools": tools, "tool_choice": "auto",
            "parallel_tool_calls": False, "temperature": 0, "max_tokens": 6000}
    try:
        r = requests.post(OPENROUTER_URL, headers={"Authorization": f"Bearer {key}"}, json=body, timeout=120)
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

def new_run(user_key, user_id, account_id, records, instructions, expected_email=None, mode="itinerary"):
    """Create the run. account_id is frozen here: the whole run uses this user's connection.
    mode="test" is the minimal connection test: one approved call that creates an empty doc."""
    return {
        "run_id": uuid.uuid4().hex[:8], "mode": mode,
        "user_key": user_key, "user_id": user_id, "account_id": account_id,
        "expected_email": expected_email,
        "status": "starting",  # starting → waiting_approval ⇄ executing → done | failed | rejected
        "messages": [], "tools": None, "tool_meta": None,
        "pending": [],  # tool calls the model requested and nobody has approved yet
        "handled_call_ids": [],  # every tool call ever approved/rejected (duplicate guard)
        "doc_ids": [],  # document IDs Composio returned in this run
        "doc_url": None, "owner_email": None,
        "turns": 0, "records": records, "instructions": instructions,
        "activity": [],  # what the activity panel shows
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


def describe_call(name, args, run):
    """Plain-language one-liner for a tool request, plus whether it reuses an earlier doc ID."""
    plain = cx.PLAIN_TOOL_NAMES.get(name, name)
    bits = []
    if args.get("title"):
        bits.append(f"title “{args['title']}”")
    doc = args.get("document_id") or args.get("documentId") or args.get("id")
    if doc:
        reuse = " (the ID Composio returned in the earlier step ✓)" if doc in run["doc_ids"] else \
                " (⚠ not an ID returned earlier in this run)"
        bits.append(f"document …{str(doc)[-8:]}{reuse}")
    text_field = next((args[k] for k in ("markdown", "content", "text", "markdown_text") if isinstance(args.get(k), str)), None)
    if text_field:
        bits.append(f"{len(text_field.splitlines())} lines of content")
    return plain + (": " + ", ".join(bits) if bits else "")


def _take_model_turn(run):
    """Ask the model for its next move. Parks any tool requests for approval."""
    if run["turns"] >= MAX_MODEL_TURNS:
        run["status"] = "failed"
        log(run, "App", f"Stopped after {MAX_MODEL_TURNS} AI turns (safety limit).", "error")
        return
    run["turns"] += 1
    msg, usage = call_model(run["messages"], run["tools"])
    tokens = usage.get("total_tokens")
    run["messages"].append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls") and v is not None}
                           | {"role": "assistant"})
    calls = msg.get("tool_calls") or []
    if not calls:
        run["status"] = "done" if run["doc_ids"] else "failed"
        text = (msg.get("content") or "").strip() or "(no message)"
        log(run, "AI model", f"Finished: {text[:300]}", "ok" if run["doc_ids"] else "error",
            f"{tokens} tokens" if tokens else None)
        if not run["doc_ids"]:
            log(run, "App", "The model stopped without creating a document.", "error")
        return
    for c in calls:
        name = c["function"]["name"]
        try:
            args = json.loads(c["function"].get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        allowed = name in cx.ALLOWED_TOOLS
        run["pending"].append({"id": c["id"], "name": name, "args": args, "state": "pending" if allowed else "blocked"})
        if allowed:
            log(run, "AI model", f"Requested a tool: {describe_call(name, args, run)}", "request",
                f"Tool: {name}" + (f" · {tokens} tokens this turn" if tokens else ""))
        else:
            log(run, "App", f"Blocked a request for a tool that isn't allowed ({name}).", "error")
    if any(p["state"] == "pending" for p in run["pending"]):
        run["status"] = "waiting_approval"
    else:
        _answer_blocked(run)
        _take_model_turn(run)


def _answer_blocked(run):
    for p in run["pending"]:
        if p["state"] == "blocked":
            run["messages"].append({"role": "tool", "tool_call_id": p["id"],
                                    "content": json.dumps({"successful": False, "error": "Tool not allowed."})})
            run["handled_call_ids"].append(p["id"])
    run["pending"] = [p for p in run["pending"] if p["state"] != "blocked"]


def start(run):
    """Called once, from the Build button's callback."""
    if run["status"] != "starting":
        return
    try:
        tools, meta = cx.tool_definitions(run["user_id"])
        if run["mode"] == "test":  # the test only needs the create tool
            tools = [t for t in tools if t["function"]["name"] == cx.CREATE_TOOL]
        run["tools"], run["tool_meta"] = tools, meta
        log(run, "App", f"Gave the AI exactly {len(tools)} tools, defined by Composio: "
            + ", ".join(f"{s} (v{m['version']})" for s, m in meta.items()), "info")
        if run["mode"] == "test":
            run["messages"] = [{"role": "system", "content": TEST_SYSTEM},
                               {"role": "user", "content": f"Title: {run['instructions']}"}]
            log(run, "App", f"Asked the AI model ({MODEL}) to create a test doc. No travel data was sent.", "info")
        else:
            payload = {"activities": run["records"], "instructions": run["instructions"] or "(none)"}
            run["messages"] = [{"role": "system", "content": SYSTEM},
                               {"role": "user", "content": json.dumps(payload, ensure_ascii=False, indent=1)}]
            log(run, "App", f"Sent the AI model ({MODEL}) your {len(run['records'])} selected activities "
                "(title, place, category, note only) and your instructions. Nothing else from your data.", "info")
        _take_model_turn(run)
    except (AgentError, cx.SetupError) as e:
        run["status"] = "failed"
        log(run, "App", str(e), "error")
    except Exception as e:  # unexpected: show the type, not the payload
        run["status"] = "failed"
        log(run, "App", f"Unexpected error starting the run ({type(e).__name__}): {str(e)[:200]}", "error")


def approve(run, call_id, active_user_key):
    """Approve one tool request. Guarded three ways against duplicates and mix-ups."""
    call = next((p for p in run["pending"] if p["id"] == call_id), None)
    if call is None or call_id in run["handled_call_ids"] or call["state"] != "pending":
        log(run, "App", "Ignored a repeated click: that request was already handled.", "info")
        return
    if active_user_key != run["user_key"]:
        log(run, "App", "Refused: the active user changed since this run started.", "error")
        run["status"] = "failed"
        return
    # Mark as handled BEFORE calling Composio, so a rerun mid-call can never send it twice.
    call["state"] = "executing"
    run["handled_call_ids"].append(call_id)
    run["status"] = "executing"
    log(run, "You", f"Approved: {describe_call(call['name'], call['args'], run)}", "ok")

    schema_fields = set(run["tool_meta"][call["name"]]["input_fields"])
    args = {k: v for k, v in call["args"].items() if k in schema_fields}
    dropped = set(call["args"]) - set(args)
    if dropped:
        log(run, "App", f"Dropped fields the tool doesn't define: {', '.join(sorted(dropped))}.", "info")

    log(run, "App → Composio", f"Run {call['name']} for User {run['user_key']} "
        f"(user ID {run['user_id']}), using their Google connection …{run['account_id'][-6:]}", "info")
    try:
        result = cx.execute(call["name"], args, run["user_id"], run["account_id"],
                            run["tool_meta"][call["name"]]["version"])
    except Exception as e:
        result = {"successful": False, "data": None, "error": f"{type(e).__name__}: {str(e)[:300]}"}
    ok = bool(result.get("successful"))
    call["state"] = "done" if ok else "failed"
    data = result.get("data")
    if ok:
        doc_id = _extract_doc_id(data)
        if doc_id and doc_id not in run["doc_ids"]:
            run["doc_ids"].append(doc_id)
            run["doc_url"] = f"https://docs.google.com/document/d/{doc_id}/edit"
        log(run, "Composio → Google", "Completed ✓" + (f" · document ID …{doc_id[-8:]}" if doc_id else ""), "ok")
        if doc_id and call["name"] == cx.CREATE_TOOL:
            _verify_owner(run, doc_id)
    else:
        log(run, "Composio → Google", f"Failed ✗ · {str(result.get('error'))[:300]}", "error")

    # Give the model the real result (trimmed) so it can take the next step.
    content = json.dumps({"successful": ok, "data": data, "error": result.get("error")}, default=str)[:4000]
    run["messages"].append({"role": "tool", "tool_call_id": call_id, "content": content})
    run["pending"] = [p for p in run["pending"] if p["state"] == "pending"]
    if not ok:
        run["status"] = "failed"
        log(run, "App", "Stopped the run because the action failed. Nothing is retried automatically.", "error")
        return
    if run["pending"]:
        run["status"] = "waiting_approval"
        return
    try:
        _take_model_turn(run)
    except AgentError as e:
        run["status"] = "failed"
        log(run, "App", str(e), "error")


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
        log(run, "App check", f"Google Drive says the doc's owner is {owner}.", "info")
    else:
        log(run, "App check", "Couldn't read the doc's owner automatically (the connection may not "
            "allow it). Open the link while signed in to this user's Google account to confirm.", "info")


def reject(run, call_id):
    call = next((p for p in run["pending"] if p["id"] == call_id), None)
    if call is None or call_id in run["handled_call_ids"] or call["state"] != "pending":
        return
    call["state"] = "rejected"
    run["handled_call_ids"].append(call_id)
    run["pending"] = []
    run["status"] = "rejected"
    log(run, "You", f"Rejected: {describe_call(call['name'], call['args'], run)}. Nothing was sent to Google; "
        "the run is stopped.", "error")
