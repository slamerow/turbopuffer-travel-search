"""Everything that talks to Composio lives here.

Plain-language map of what this file does:
- USERS: the two simulated customers of "my app" (User A and User B). Each has a fixed,
  made-up application user ID. Composio files every Google connection under that ID.
- SERVICES: the two Google services the agent can use (Docs, Calendar). Each has its own
  "auth config" in Composio (the app-wide recipe: which Google app, which permissions, which
  tools may run), and each user connects each service separately.
- Google connection (managed auth): ask Composio for a sign-in link for a user, check whether
  that user has an active connection, read which Google account it is, and disconnect it.
- Tools: fetch the tool definitions from Composio so the AI model can request them, trimmed to
  the fields the job needs, and run an approved request for the ACTIVE user only.

What this file never does: see, store or print Google passwords or tokens. Composio keeps the
tokens; this app only ever holds a connection ID (like "ca_abc123"), which is a label, not a key.

Written against the Composio Python SDK 0.36.0 (checked against the installed source,
Dec 2026). Docs: https://docs.composio.dev
"""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

CREATE_TOOL = "GOOGLEDOCS_CREATE_DOCUMENT"
WRITE_TOOL = "GOOGLEDOCS_UPDATE_DOCUMENT_MARKDOWN"
EVENT_TOOL = "GOOGLECALENDAR_CREATE_EVENT"

SERVICES = {
    "docs": {
        "label": "Google Docs", "toolkit": "googledocs", "auth_config_name": "itinerary-demo-googledocs",
        # Composio's default for its managed Google Docs app (Eli chose to keep it).
        "scopes": ["https://www.googleapis.com/auth/drive", "https://www.googleapis.com/auth/documents",
                   "https://www.googleapis.com/auth/userinfo.email"],
        "tools": [CREATE_TOOL, WRITE_TOOL],
    },
    "calendar": {
        "label": "Google Calendar", "toolkit": "googlecalendar", "auth_config_name": "itinerary-demo-googlecalendar",
        # Composio's default for its managed Google Calendar app (the only two it offers).
        "scopes": ["https://www.googleapis.com/auth/calendar", "https://www.googleapis.com/auth/calendar.events"],
        "tools": [EVENT_TOOL],
    },
}
ALLOWED_TOOLS = [t for s in SERVICES.values() for t in s["tools"]]
SERVICE_OF_TOOL = {t: k for k, s in SERVICES.items() for t in s["tools"]}

# Field-level trimming. The calendar tool has ~30 inputs (attendees, recurrence, Meet links,
# sharing...). The AI is shown only the fields it needs; the app fixes the risky ones itself.
MODEL_FIELDS = {
    # Timed blocks only: start/end as naive local times plus an IANA timezone (checked by the app).
    EVENT_TOOL: ["summary", "description", "start_datetime", "end_datetime", "timezone", "location"],
}
FIXED_ARGS = {
    # create_meeting_room defaults to True in Composio's tool: every event would get a Meet link.
    # exclude_organizer defaults to False: Composio adds the organizer as a guest, so Google shows
    # them an invitation to accept ("needsAction") instead of a plain event on their own calendar.
    EVENT_TOOL: {"create_meeting_room": False, "exclude_organizer": True, "calendar_id": "primary", "send_updates": "none"},
}

PLAIN_TOOL_NAMES = {
    CREATE_TOOL: "Create a new Google Doc",
    WRITE_TOOL: "Write formatted content into an existing Google Doc",
    EVENT_TOOL: "Create a Google Calendar event",
}

# Two simulated customers. The IDs are what a real product would use for its own user records
# (e.g. a database row ID). They are fixed so the connections survive app restarts.
# The dropdown is NOT a login: anyone at this laptop can pick either user. See README.
USERS = {
    "A": {"label": "User A (new demo Google account)", "user_id": "itinerary-demo-user-a"},
    "B": {"label": "User B (burner Google account)", "user_id": "itinerary-demo-user-b"},
}


class SetupError(Exception):
    """Something is missing (a key, an auth config). Message is safe to show."""


_client = None


def client():
    """One Composio client for the whole app. Reads COMPOSIO_API_KEY from .env; never prints it."""
    global _client
    if _client is None:
        if not os.getenv("COMPOSIO_API_KEY"):
            raise SetupError("No Composio key yet. Paste it after COMPOSIO_API_KEY= in the .env file, "
                             "save, and restart the app.")
        from composio import Composio  # imported late so the rest of the app loads without it
        _client = Composio()  # default provider = OpenAI format, which OpenRouter also speaks
    return _client


# ---- Auth configs: "how this app connects to each Google service" (one per service) -------

_auth_config_ids = {}


def find_auth_config(service="docs", create_if_missing=True):
    """Return the ID of this demo's auth config for a service, creating it the first time.

    An auth config is the app-wide recipe for connecting to a service: which OAuth app and
    which permissions (scopes). It's set up once by the developer; every user's connection hangs
    off it. We use Composio's managed OAuth apps, so we never register our own app with Google.
    """
    if service in _auth_config_ids:
        return _auth_config_ids[service]
    s = SERVICES[service]
    items = client().auth_configs.list(toolkit_slug=s["toolkit"]).items
    mine = [a for a in items if a.name == s["auth_config_name"] and getattr(a, "status", "ENABLED") != "DISABLED"]
    if mine:
        ac = mine[0].id
    elif create_if_missing:
        ac = ensure_auth_config(service)
    else:
        raise SetupError(f"This demo's {s['label']} auth config doesn't exist yet.")
    _auth_config_ids[service] = ac
    return ac


def ensure_auth_config(service="docs"):
    """Create (or update) the auth config with the chosen scopes and a Composio-side allow-list:
    Composio refuses to run any other tool for connections made through this config."""
    c, s = client(), SERVICES[service]
    items = c.auth_configs.list(toolkit_slug=s["toolkit"]).items
    mine = [a for a in items if a.name == s["auth_config_name"]]
    if mine:
        ac_id = mine[0].id
    else:
        ac_id = c.auth_configs.create(s["toolkit"], {"type": "use_composio_managed_auth", "name": s["auth_config_name"],
                                                     "credentials": {"scopes": s["scopes"]}}).id
    c.auth_configs.update(ac_id, options={"type": "default", "scopes": s["scopes"],
                                          "tool_access_config": {"tools_available_for_execution": s["tools"]}})
    return ac_id


def auth_config_summary(auth_config_id):
    """Safe, display-only facts about an auth config (never credentials)."""
    a = client().auth_configs.get(auth_config_id)
    creds = a.credentials or {}
    scopes = creds.get("scopes") or creds.get("scope")
    if isinstance(scopes, str):
        scopes = [x for x in scopes.replace(",", " ").split() if x]
    return {
        "id": a.id, "name": a.name, "managed_by_composio": a.is_composio_managed, "auth_scheme": a.auth_scheme,
        "scopes_configured": scopes,
        "tools_available_for_execution": (a.tool_access_config.tools_available_for_execution
                                          if a.tool_access_config else None),
        "connections": int(a.no_of_connections or 0),
    }


# ---- One user's connection to one service ---------------------------------------------------

@dataclass
class Connection:
    status: str  # "connected", "not connected", or Composio's status word (e.g. expired)
    account_id: str | None = None  # Composio's connection ID, e.g. ca_xxx. A label, not a secret.
    email: str | None = None
    granted_scopes: list | None = None
    note: str | None = None

    @property
    def ok(self):
        return self.status == "connected"


def _granted_scopes(item):
    """Read ONLY the 'scope' field of a connection (what the user agreed to on Google's screen).
    The same object can hold tokens; we never read, keep or print anything else from it."""
    try:
        state = item.state.model_dump() if hasattr(item.state, "model_dump") else dict(item.state)
        scope = (state.get("val") or {}).get("scope")
    except Exception:
        return None
    if isinstance(scope, str):
        return sorted(s for s in scope.replace(",", " ").split() if s)
    if isinstance(scope, list):
        return sorted(scope)
    return None


def _proxy_get(endpoint, account_id, user_id):
    """Read-only GET to Google through Composio's proxy (the token stays inside Composio).
    Used by the APP for checks, never offered to the AI."""
    r = client().tools.proxy(endpoint=endpoint, method="GET", connected_account_id=account_id, user_id=user_id)
    data = getattr(r, "data", None)
    return data if isinstance(data, dict) else {}


def _connected_email(account_id, user_id):
    """Which Google account is this? Tries endpoints that each service's permissions allow."""
    for endpoint, pick in (
        ("https://www.googleapis.com/oauth2/v2/userinfo", lambda d: d.get("email")),
        ("https://www.googleapis.com/calendar/v3/calendars/primary", lambda d: d.get("id")),
    ):
        try:
            found = pick(_proxy_get(endpoint, account_id, user_id))
            if found and "@" in found:
                return found
        except Exception:
            continue
    return None


def get_connection(user_id, service="docs", with_email=True):
    """The user's current connection to a service, looked up by THEIR user ID only."""
    ac = find_auth_config(service)
    items = client().connected_accounts.list(user_ids=[user_id], auth_config_ids=[ac]).items
    if not items:
        return Connection("not connected")
    active = [i for i in items if i.status == "ACTIVE" and not getattr(i, "is_disabled", False)]
    if not active:
        latest = sorted(items, key=lambda i: i.updated_at)[-1]
        return Connection(latest.status.lower(), latest.id,
                          note=f"Composio says this connection is {latest.status}. Connect again.")
    item = sorted(active, key=lambda i: i.updated_at)[-1]
    note = None
    if len(active) > 1:
        note = (f"{len(active)} active connections for this user; using the newest. "
                "A real product would let the user pick or remove extras.")
    email = _connected_email(item.id, user_id) if with_email else None
    return Connection("connected", item.id, email, _granted_scopes(item), note)


def start_connection(user_id, service, callback_url):
    """Ask Composio for a hosted sign-in link for this user and service. Returns the URL.
    Uses connected_accounts.link(): initiate() is retired for Composio-managed OAuth (2026)."""
    req = client().connected_accounts.link(user_id, find_auth_config(service), callback_url=callback_url)
    return req.redirect_url


def disconnect(account_id):
    """Delete the connection in Composio. This removes Composio's record; Google still lists
    Composio under the account's third-party access until revoked there (seen in testing)."""
    return client().connected_accounts.delete(account_id)


# ---- Tools -----------------------------------------------------------------------------------

def tool_definitions(user_id, service="docs"):
    """What the AI model is shown: Composio's own definitions of ONLY this service's allowed
    tools, in the OpenAI "function calling" format, trimmed to MODEL_FIELDS where set. Also
    returns each tool's version (we run exactly the version the model saw), the Google
    permissions Composio says it needs, and the input fields the model may fill."""
    c = client()
    slugs = SERVICES[service]["tools"]
    raw = c.tools.get_raw_composio_tools(tools=slugs)
    meta = {}
    for t in raw:
        fields = sorted((t.input_parameters or {}).get("properties", {}).keys())
        meta[t.slug] = {"version": getattr(t, "version", None), "scopes_needed": list(getattr(t, "scopes", None) or []),
                        "input_fields": MODEL_FIELDS.get(t.slug, fields), "all_fields": len(fields)}
    missing = set(slugs) - set(meta)
    if missing:
        raise SetupError(f"Composio didn't return these tools: {', '.join(sorted(missing))}.")
    defs = []
    for d in c.tools.get(user_id=user_id, tools=slugs):
        d = dict(d)
        fn = {k: v for k, v in dict(d["function"]).items() if v is not None}
        keep = MODEL_FIELDS.get(fn["name"])
        if keep:
            params = dict(fn.get("parameters") or {})
            params["properties"] = {k: v for k, v in (params.get("properties") or {}).items() if k in keep}
            params["required"] = [r for r in (params.get("required") or []) if r in keep]
            fn["parameters"] = params
        d["function"] = fn
        defs.append(d)
    return defs, meta


def execute(slug, arguments, user_id, account_id, version):
    """Run ONE approved tool request for the active user.

    The account is chosen here, by the app, from the active user's connection. The AI model has
    no say: the tool definitions it sees contain no account or user field, and unexpected fields
    are dropped before this point. Risky fields are fixed by the app (FIXED_ARGS). The SDK sends
    this without automatic retries (a retry after a timeout could create a duplicate).
    """
    if slug not in ALLOWED_TOOLS:
        raise ValueError(f"Tool {slug} is not on the allowed list.")
    args = {**arguments, **FIXED_ARGS.get(slug, {})}
    return client().tools.execute(slug, args, user_id=user_id, connected_account_id=account_id, version=version)


def doc_markdown(document_id, user_id, account_id):
    """Read-only, run by the APP (not the AI): the doc's CURRENT content as Markdown, including any
    edits the user made in Google Docs. Uses Drive's export through Composio's proxy and the Docs
    connection the user already has (its drive scope covers it). Returns None if it can't."""
    try:
        r = client().tools.proxy(endpoint=f"https://www.googleapis.com/drive/v3/files/{document_id}/export"
                                 "?mimeType=text/markdown", method="GET",
                                 connected_account_id=account_id, user_id=user_id)
        data = getattr(r, "data", None)
        if isinstance(data, bytes):
            data = data.decode("utf-8", "replace")
        return data if isinstance(data, str) and data.strip() else None
    except Exception:
        return None


def doc_owner_email(document_id, user_id, account_id):
    """Verification run by the APP after a doc is created: who owns it, per Google Drive."""
    try:
        data = _proxy_get(f"https://www.googleapis.com/drive/v3/files/{document_id}?fields=owners(emailAddress)",
                          account_id, user_id)
        owners = data.get("owners") or []
        return owners[0].get("emailAddress") if owners else None
    except Exception:
        return None
