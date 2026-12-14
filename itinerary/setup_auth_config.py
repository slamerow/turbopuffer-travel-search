"""Create or update this demo's Google Docs auth config in Composio. Touches no Google account.

Run:  uv run python itinerary/setup_auth_config.py narrow     (Docs + email, no Drive)
      uv run python itinerary/setup_auth_config.py default    (Composio's default incl. full Drive)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import composio_layer as cx  # noqa: E402

mode = sys.argv[1] if len(sys.argv) > 1 else "default"
ac = cx.ensure_auth_config(mode)
print(json.dumps(cx.auth_config_summary(ac), indent=1))
