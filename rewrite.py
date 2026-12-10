"""v2: query rewriting for vague searches.

When semantic search isn't confident (its best match is far away), a small AI model
rewrites the user's question into a concrete description of what such an activity
would look like in travel notes, and turbopuffer searches again with that.

Privacy: the AI receives ONLY the words typed in the search box. It never sees trip data,
search results, or anything from the namespace. It never answers the question itself;
it only returns a better search phrase. turbopuffer still does all of the retrieval.

Uses OpenRouter (OPENROUTER_API_KEY in .env).
"""

import os

import requests
from dotenv import load_dotenv

load_dotenv()

MODEL = os.getenv("REWRITE_MODEL", "anthropic/claude-haiku-5.5")
# Semantic distance (lower = closer). Most specific test queries had a best match of
# 0.30-0.60; "vibey atmosphere or experience" was 0.69. Short one-word queries can also
# land above 0.65, so this trigger is a heuristic (see README / IMPROVEMENTS.md).
LOW_CONFIDENCE = float(os.getenv("REWRITE_THRESHOLD", "0.65"))

SYSTEM = (
    "You rewrite vague travel-search queries into one concrete search phrase. "
    "The search runs over short personal trip-planning notes about activities "
    "(temples, markets, beaches, hikes, classes, food, boat rides, festivals, etc.). "
    "Describe what activities matching the user's intent would concretely involve: "
    "settings, sensory details, time of day, types of places. Keep the user's specific "
    "names, places and constraints. Do not invent specific venue names. Do not answer "
    "or recommend anything. Reply with only the rewritten phrase, at most 25 words."
)


class RewriteError(Exception):
    pass


def is_low_confidence(semantic_result):
    rows = getattr(semantic_result, "rows", None) or []
    return not rows or (rows[0]["score"] is not None and rows[0]["score"] > LOW_CONFIDENCE)


def rewrite_query(query, timeout=20):
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        raise RewriteError("No OpenRouter key. Add OPENROUTER_API_KEY=... to .env to enable rewriting.")
    try:
        r = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": MODEL, "temperature": 0, "max_tokens": 80,
                  "messages": [{"role": "system", "content": SYSTEM},
                               {"role": "user", "content": query}]},
            timeout=timeout,
        )
    except requests.RequestException:
        raise RewriteError("Could not reach OpenRouter. Check your internet connection.") from None
    if r.status_code == 401:
        raise RewriteError("OpenRouter rejected the key. Check OPENROUTER_API_KEY in .env.")
    if r.status_code != 200:
        raise RewriteError(f"OpenRouter error (HTTP {r.status_code}).")
    text = (r.json().get("choices") or [{}])[0].get("message", {}).get("content", "") or ""
    text = text.strip().strip('"').splitlines()[0].strip() if text.strip() else ""
    if not text:
        raise RewriteError("The AI returned an empty rewrite.")
    return text
