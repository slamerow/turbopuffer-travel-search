"""Everything that talks to Composio lives here.

Plain-language map of what this file does:
- USERS: the two simulated customers of "my app" (User A and User B). Each has a fixed,
  made-up application user ID. Composio files every Google connection under that ID.
- Google connection (managed auth): ask Composio for a sign-in link for a user, check whether
  that user has an active connection, read which Google account it is, and disconnect it.
- Tools: fetch the Google Docs tool definitions (name, description, input fields) from Composio
  so the AI model can request them, and run an approved request for the ACTIVE user only.

What this file never does: see, store or print Google passwords or tokens. Composio keeps the
tokens; this app only ever holds a connection ID (like "ca_abc123"), which is a label, not a key.

Written against the Composio Python SDK 0.36.0 (checked against the installed source,
Dec 2026). Docs: https://docs.composio.dev
"""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

TOOLKIT = "googledocs"

# The ONLY tools the AI model is shown. Chosen after reading their schemas (see check_setup.py):
#  - CREATE: makes a new, empty-ish doc with a title and returns its document ID.
#  - WRITE: writes Markdown (headings, bullets) into an existing doc, identified by that ID.
# Two separate steps on purpose: it shows how the agent carries the ID from step 1 into step 2.
CREATE_TOOL = os.getenv("ITINERARY_CREATE_TOOL", "GOOGLEDOCS_CREATE_DOCUMENT")
WRITE_TOOL = os.getenv("ITINERARY_WRITE_TOOL", "GOOGLEDOCS_UPDATE_DOCUMENT_MARKDOWN")
ALLOWED_TOOLS = [CREATE_TOOL, WRITE_TOOL]

PLAIN_TOOL_NAMES = {
    "GOOGLEDOCS_CREATE_DOCUMENT": "Create a new Google Doc",
    "GOOGLEDOCS_CREATE_DOCUMENT_MARKDOWN": "Create a new Google Doc with formatted content",
    "GOOGLEDOCS_UPDATE_DOCUMENT_MARKDOWN": "Write formatted content into an existing Google Doc",
    "GOOGLEDOCS_INSERT_TEXT_ACTION": "Insert text into an existing Google Doc",
}

# Two simulated customers. The IDs are what a real product would use for its own user records
# (e.g. a database row ID). They are fixed so the connections survive app restarts.
# The dropdown is NOT a login: anyone at this laptop can pick either user. See README.
USERS = {
    "A": {"label": "User A (new demo Google account)", "user_id": "itinerary-demo-user-a"},
    "B": {"label": "User B (burner Google account)", "user_id": "itinerary-demo-user-b"},
}


class SetupError(Exception):
    """Something is missing (a key, the Google Docs auth config). Message is safe to show."""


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


# ---- Auth config: "how this app connects to Google" (one for all users) -------------------

AUTH_CONFIG_NAME = "itinerary-demo-googledocs"
SCOPE_SETS = {
    # Composio's managed Google app offers exactly these three (checked Dec 2026).
    "default": ["https://www.googleapis.com/auth/drive", "https://www.googleapis.com/auth/documents",
                "https://www.googleapis.com/auth/userinfo.email"],
    # Narrower alternative (not used; Eli chose the default): no Drive. Docs (all docs in the account) + the user's email address.
    "narrow": ["https://www.googleapis.com/auth/documents", "https://www.googleapis.com/auth/userinfo.email"],
}


def find_auth_config(create_if_missing=False):
    """Return the ID of this demo's Google Docs auth config.

    An auth config is the app-wide recipe for connecting to Google Docs: which OAuth app and
    which permissions (scopes). It's set up once by the developer; every user's connection hangs
    off it. We use Composio's managed OAuth app, so we never register our own app with Google.
    """
    pinned = os.getenv("COMPOSIO_GOOGLEDOCS_AUTH_CONFIG_ID")
    if pinned:
        return pinned
    items = client().auth_configs.list(toolkit_slug=TOOLKIT).items
    mine = [a for a in items if a.name == AUTH_CONFIG_NAME and getattr(a, "status", "ENABLED") != "DISABLED"]
    if mine:
        return mine[0].id
    if not create_if_missing:
        raise SetupError("This demo's Google Docs auth config doesn't exist yet. "
                         "Run: uv run python itinerary/setup_auth_config.py")
    return ensure_auth_config(os.getenv("ITINERARY_SCOPES", "default"))


def ensure_auth_config(scope_set="default"):
    """Create (or update) the demo's auth config with:
    - the chosen Google permissions (scopes), and
    - a Composio-side allow-list: Composio will refuse to run any tool except ALLOWED_TOOLS
      for connections made through this config, whatever the app or the AI asks for.
    """
    c = client()
    scopes = SCOPE_SETS[scope_set]
    items = c.auth_configs.list(toolkit_slug=TOOLKIT).items
    mine = [a for a in items if a.name == AUTH_CONFIG_NAME]
    if mine:
        ac_id = mine[0].id
    else:
        ac_id = c.auth_configs.create(TOOLKIT, {"type": "use_composio_managed_auth", "name": AUTH_CONFIG_NAME,
                                                "credentials": {"scopes": scopes}}).id
    c.auth_configs.update(ac_id, options={"type": "default", "scopes": scopes,
                                          "tool_access_config": {"tools_available_for_execution": ALLOWED_TOOLS}})
    return ac_id


def auth_config_summary(auth_config_id):
    """Safe, display-only facts about the auth config (never credentials)."""
    a = client().auth_configs.get(auth_config_id)
    creds = a.credentials or {}
    scopes = creds.get("scopes") or creds.get("scope")
    return {
        "id": a.id,
        "name": a.name,
        "managed_by_composio": a.is_composio_managed,
        "auth_scheme": a.auth_scheme,
        "scopes_configured": scopes,
        "restricted_to_tools": a.restrict_to_following_tools or [],
        "tools_available_for_execution": (a.tool_access_config.tools_available_for_execution
                                           if a.tool_access_config else None),
        "connections": int(a.no_of_connections or 0),
    }


# ---- One user's Google connection ----------------------------------------------------------

@dataclass
class Connection:
    status: str  # "connected", "not connected", or Composio's status word (e.g. EXPIRED)
    account_id: str | None = None  # Composio's connection ID, e.g. ca_xxx. A label, not a secret.
    email: str | None = None
    granted_scopes: list | None = None
    note: str | None = None

    @property
    def ok(self):
        return self.status == "connected"

    def short_id(self):
        return f"…{self.account_id[-6:]}" if self.account_id else "none"


def _granted_scopes(item):
    """Read ONLY the 'scope' field of a connection (what the user agreed to on Google's screen).
    The same object can hold tokens; we never read, keep or print anything else from it."""
    try:
        state = item.state.model_dump() if hasattr(item.state, "model_dump") else dict(item.state)
        val = state.get("val") or {}
        scope = val.get("scope")
    except Exception:
        return None
    if isinstance(scope, str):
        return sorted(s for s in scope.replace(",", " ").split() if s)
    if isinstance(scope, list):
        return sorted(scope)
    return None


def _connected_email(account_id, user_id):
    """Which Google account is this? Asked by the APP (not the AI), read-only, through Composio's
    proxy, so the token stays inside Composio. Tries two Google endpoints; either may be
    unavailable depending on which permissions the connection has."""
    c = client()
    for endpoint, pick in (
        ("https://www.googleapis.com/oauth2/v2/userinfo", lambda d: d.get("email")),
        ("https://www.googleapis.com/drive/v3/about?fields=user(emailAddress)",
         lambda d: (d.get("user") or {}).get("emailAddress")),
    ):
        try:
            r = c.tools.proxy(endpoint=endpoint, method="GET", connected_account_id=account_id,
                              user_id=user_id)
            data = getattr(r, "data", None)
            if isinstance(data, dict) and pick(data):
                return pick(data)
        except Exception:
            continue
    return None


def get_connection(user_id, auth_config_id, with_email=True):
    """The user's current Google Docs connection, looked up by THEIR user ID only."""
    items = client().connected_accounts.list(user_ids=[user_id], auth_config_ids=[auth_config_id]).items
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


def start_connection(user_id, auth_config_id, callback_url):
    """Ask Composio for a hosted sign-in link for this user. Returns the URL to open.

    Uses connected_accounts.link(): the SDK marks the older initiate() as retired for
    Composio-managed OAuth (2026)."""
    req = client().connected_accounts.link(user_id, auth_config_id, callback_url=callback_url)
    return req.redirect_url


def disconnect(account_id):
    """Delete the connection in Composio. Note: this removes Composio's copy of the access.
    Google may still list Composio under the account's third-party access until revoked there."""
    return client().connected_accounts.delete(account_id)


# ---- Tools -----------------------------------------------------------------------------------

def tool_definitions(user_id):
    """What the AI model is shown: Composio's own definitions of ONLY the allowed tools, already in
    the OpenAI "function calling" format. Also returns each tool's version (so we run exactly the
    version the model saw) and the Google permissions Composio says each tool needs."""
    c = client()
    raw = c.tools.get_raw_composio_tools(tools=ALLOWED_TOOLS)
    meta = {t.slug: {"version": getattr(t, "version", None),
                     "scopes_needed": list(getattr(t, "scopes", None) or []),
                     "input_fields": sorted((t.input_parameters or {}).get("properties", {}).keys())}
            for t in raw}
    missing = set(ALLOWED_TOOLS) - set(meta)
    if missing:
        raise SetupError(f"Composio didn't return these tools: {', '.join(sorted(missing))}.")
    defs = [dict(d) for d in c.tools.get(user_id=user_id, tools=ALLOWED_TOOLS)]
    for d in defs:  # plain dicts for the HTTP request; drop the empty "strict" flag
        d["function"] = {k: v for k, v in dict(d["function"]).items() if v is not None}
    return defs, meta


def execute(slug, arguments, user_id, account_id, version):
    """Run ONE approved tool request for the active user.

    The account is chosen here, by the app, from the active user's connection. The AI model has
    no say: the tool definitions it sees contain no account or user field, and we drop any
    unexpected fields it sends. The SDK sends this without automatic retries (a retry after a
    timeout could create a second doc).
    """
    if slug not in ALLOWED_TOOLS:
        raise ValueError(f"Tool {slug} is not on the allowed list.")
    return client().tools.execute(slug, arguments, user_id=user_id, connected_account_id=account_id,
                                  version=version)


def doc_owner_email(document_id, user_id, account_id):
    """Verification step run by the APP after the doc is created: ask Google Drive (through
    Composio's proxy, read-only) who owns the new doc. Returns None if not permitted."""
    try:
        r = client().tools.proxy(
            endpoint=f"https://www.googleapis.com/drive/v3/files/{document_id}?fields=owners(emailAddress)",
            method="GET", connected_account_id=account_id, user_id=user_id)
        data = getattr(r, "data", None) or {}
        owners = data.get("owners") or []
        return owners[0].get("emailAddress") if owners else None
    except Exception:
        return None
