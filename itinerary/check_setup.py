"""Setup check. Makes NO changes to any Google account.

What it does:
1. Confirms the keys exist in .env (never prints them).
2. Finds (or creates, once) the Google Docs "auth config" in your Composio project, using
   Composio's managed Google sign-in. Prints its safe details (no credentials).
3. Prints the definitions Composio gives for candidate Google Docs tools: input fields,
   version, and the Google permissions Composio says each needs.
4. Dry run: sends the allowed tool definitions to the AI model through OpenRouter and checks
   that it answers with a well-formed tool request. The request is printed and NOT executed.

Run:  uv run python itinerary/check_setup.py
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import requests  # noqa: E402

import agent  # noqa: E402
import composio_layer as cx  # noqa: E402

CANDIDATES = ["GOOGLEDOCS_CREATE_DOCUMENT", "GOOGLEDOCS_CREATE_DOCUMENT_MARKDOWN",
              "GOOGLEDOCS_UPDATE_DOCUMENT_MARKDOWN", "GOOGLEDOCS_INSERT_TEXT_ACTION"]


def section(t):
    print(f"\n=== {t} ===")


section("1. Keys")
for k in ("COMPOSIO_API_KEY", "OPENROUTER_API_KEY"):
    print(f"{k}: {'present' if os.getenv(k) else 'MISSING'}")

section("2. Google Docs auth config")
ac = cx.find_auth_config(create_if_missing=True)
print(json.dumps(cx.auth_config_summary(ac), indent=1))
try:
    tk = cx.client().toolkits.get("googledocs")
    d = tk.model_dump() if hasattr(tk, "model_dump") else {}
    for key in ("composio_managed_auth_schemes", "auth_config_details", "composio_managed_auth"):
        if d.get(key):
            print(f"toolkit.{key}:", json.dumps(d[key], default=str)[:3000])
    print("toolkit fields:", sorted(d.keys()))
except Exception as e:
    print("toolkit details unavailable:", type(e).__name__, str(e)[:200])

section("3. Candidate tool definitions")
raw = cx.client().tools.get_raw_composio_tools(tools=CANDIDATES)
for t in raw:
    params = t.input_parameters or {}
    props = params.get("properties", {})
    print(f"\n{t.slug}  version={t.version}  deprecated={t.is_deprecated}")
    print("  description:", (t.description or "")[:400].replace("\n", " "))
    print("  required:", params.get("required"))
    for name, p in props.items():
        print(f"   - {name} ({p.get('type')}): {(p.get('description') or '')[:160]}")
    print("  scopes:", t.scopes)
    if t.scope_requirements:
        print("  scope_requirements:", t.scope_requirements)
    outp = (t.output_parameters or {}).get("properties", {})
    print("  output fields:", list(outp.keys()))

section("4. OpenRouter model + dry-run tool request (NOT executed)")
key = os.getenv("OPENROUTER_API_KEY")
try:
    models = requests.get("https://openrouter.ai/api/v1/models", timeout=30).json()["data"]
    m = next((m for m in models if m["id"] == agent.MODEL), None)
    print(f"model {agent.MODEL}: {'found' if m else 'NOT FOUND'};",
          "supports tools:", bool(m and "tools" in (m.get("supported_parameters") or [])))
except Exception as e:
    print("couldn't list models:", type(e).__name__)
tools, meta = cx.tool_definitions(cx.USERS["A"]["user_id"])
print("tools given to the model:", [t["function"]["name"] for t in tools])
msgs = [{"role": "system", "content": agent.SYSTEM_TEST},
        {"role": "user", "content": "Title: dry run (not executed)"}]
msg, usage = agent.call_model(msgs, tools)
calls = msg.get("tool_calls") or []
print("model returned", len(calls), "tool call(s); tokens:", usage.get("total_tokens"))
for c in calls:
    print("  ->", c["function"]["name"], c["function"]["arguments"][:300])
print("\nNothing was executed. No Google account was touched.")
