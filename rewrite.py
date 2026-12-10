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
            json={"model": MODEL, "temperature": 0, "max_tokens": 1000,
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


# ---- Option B: AI judge over search candidates (approved by Eli 2026-12-10) ----------
# Sends the MASKED title + description of up to ~30 candidates (the same cleaned text
# already stored in turbopuffer) plus the question. Returns candidate IDs in best-first order.
JUDGE_SYSTEM = (
    "You rank travel activities from someone's trip notes by how well each one fits their search. "
    "Judge the whole activity in context (what it is, where, the atmosphere it implies), not how "
    "many words the note has: a short, sparse note is not automatically a good match. "
    "Reply with only a JSON array of the IDs of the best matches, best first, at most 10 IDs."
)


def judge(query, rows, timeout=40):
    import json as _json
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        raise RewriteError("No OpenRouter key in .env.")
    items = "\n".join(f"{r['id']}: {r['title']} ({r['city']}, {r['category']}). {(r['description'] or '')[:300]}"
                      for r in rows)
    try:
        resp = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": MODEL, "temperature": 0, "max_tokens": 2000,
                  "messages": [{"role": "system", "content": JUDGE_SYSTEM},
                               {"role": "user", "content": f"Search: {query}\n\nActivities:\n{items}"}]},
            timeout=timeout,
        )
    except requests.RequestException:
        raise RewriteError("Could not reach OpenRouter.") from None
    if resp.status_code != 200:
        raise RewriteError(f"OpenRouter error (HTTP {resp.status_code}).")
    text = resp.json()["choices"][0]["message"].get("content") or ""
    start, end = text.find("["), text.rfind("]")
    try:
        ids = _json.loads(text[start:end + 1])
    except ValueError:
        raise RewriteError("The AI judge returned something that wasn't a list of IDs.") from None
    by_id = {r["id"]: r for r in rows}
    ordered = [by_id[i] for i in ids if i in by_id]
    return ordered + [r for r in rows if r["id"] not in {o["id"] for o in ordered}]
