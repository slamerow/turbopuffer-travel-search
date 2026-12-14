"""Create or update this demo's auth configs in Composio (Google Docs and Google Calendar):
Composio-managed Google sign-in, the chosen permissions, and a Composio-side tool allow-list.
Touches no Google account.

Run:  uv run python itinerary/setup_auth_config.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import composio_layer as cx  # noqa: E402

for service in cx.SERVICES:
    ac = cx.ensure_auth_config(service)
    print(service, json.dumps(cx.auth_config_summary(ac), indent=1))
