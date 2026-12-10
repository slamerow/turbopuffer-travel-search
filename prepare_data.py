"""Step 1: turn the private travel CSVs into privacy-safe search documents.

Reads the original Activities + Legs CSVs (read-only), joins them on leg_id,
drops rows we agreed not to send, masks private details inside the text,
then runs a strict privacy check. If anything suspicious is left, it stops
and prints only the activity ID and the rule that fired -- never the text.

Output (outside the Git repo, in PRIVATE_DIR):
  clean_activities.csv   -> for Eli to skim before upload
  clean_activities.jsonl -> what ingest.py uploads

Run:  uv run python prepare_data.py
"""

import csv
import json
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

RAW_DIR = Path(os.getenv("RAW_DATA_DIR", "/Users/eli/turbopuffer_test_docs"))
PRIVATE_DIR = Path(os.getenv("PRIVATE_DIR", Path.home() / "turbopuffer_private"))
ACTIVITIES_CSV = RAW_DIR / "Backend for Asia Trip - Current Working Doc.xlsx - Activities.csv"
LEGS_CSV = RAW_DIR / "Backend for Asia Trip - Current Working Doc.xlsx - Legs.csv"

# --- Decisions approved by Eli (Phase 1) ---------------------------------
# Flights, check-ins, transfers and admin: nothing searchable is left after
# masking, and they hold the riskiest details.
EXCLUDED_CATEGORIES = {"arrival_departure", "admin_logistics"}
# Personal names live in .env (never committed), not in this file:
#   EXCLUDED_PEOPLE = people whose rows are left out entirely (any column)
#   PRIVATE_NAMES   = names/nicknames to mask as [name]
# Business names (e.g. a chef or artisan who runs a public class) are kept.
def _names(var):
    return [n.strip() for n in os.getenv(var, "").split(",") if n.strip()]


EXCLUDED_NAMES = _names("EXCLUDED_PEOPLE")
EXCLUDED_PEOPLE = re.compile(r"\b(" + "|".join(map(re.escape, EXCLUDED_NAMES)) + r")\b", re.IGNORECASE) \
    if EXCLUDED_NAMES else re.compile(r"(?!x)x")
PRIVATE_NAMES = _names("PRIVATE_NAMES")
if not PRIVATE_NAMES:
    sys.exit("Set PRIVATE_NAMES (comma-separated) in .env before preparing data.")
# Single capital initials used as names in notes, e.g. "W waits while T swims".
INITIALS = r"\b[WTE](?:['’]s)?\b(?![.-]\w)"

# Simplify display city names: "Maui (Kihei)" -> "Maui".
CITY_OVERRIDES = {"Sapporo (CTS)": "Sapporo", "Hulhumalé": "Hulhumale"}

# --- Masking rules: (label, pattern, replacement) -------------------------
TIME = r"\b\d{1,4}(?::\d{2})?(?:\s*[-–/]\s*\d{1,4}(?::\d{2})?)?\s*(?:AM|PM|am|pm|a\.m\.|p\.m\.)(?=\W|$)"
MASKS = [
    ("email", r"[\w.+-]+@[\w-]+\.[\w.]+", "[email]"),
    ("link", r"https?://\S+|www\.\S+", "[link]"),
    ("phone", r"\+?\d[\d\s().-]{7,}\d", "[phone]"),
    ("price", r"~?[$€£¥฿₫]\s?[\d,.]+(?:\s*[-–]\s*[$€£¥฿₫]?\s?[\d,.]+)?k?"
              r"|\b\d[\d,.]*\s?(?:USD|EUR|JPY|THB|VND|KRW|IDR|LAK|LKR|MVR|baht|yen|dong|won|kip|rupees?)\b", "[price]"),
    ("time", TIME, "[time]"),
    ("clock", r"\b\d{1,2}:\d{2}(?:ish)?", "[time]"),
    ("flight", r"\b[A-Z]{2}\s?\d{2,4}\b|\b[A-Z]\d\s?\d{2,4}\b", "[flight]"),
    ("code", r"\b(?=[A-Z0-9]{5,12}\b)(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]+\b", "[code]"),
    ("code", r"(?i)\b(?:confirmation|booking|reservation|ref(?:erence)?|pnr)\s*(?:#|no\.?|number|code)?\s*[:#]?\s*[A-Z0-9-]{4,}\b", "[code]"),
    ("address", r"\b\d{1,5}[A-Za-z]?\s+(?:[A-Z][\w'’.-]*\s+){0,5}(?:St|Street|Rd|Road|Ave|Avenue|Way|Hwy|Highway|Blvd|Lane|Ln|Dr|Drive|Jalan|Jl|Soi|Calle)\b\.?", "[address]"),
]


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def build_maskers(legs):
    """Lodging names and addresses come from the Legs file, so mask exactly those."""
    lodging = set()
    for leg in legs:
        for field in ("stay_name", "stay_address"):
            value = (leg.get(field) or "").strip()
            if len(value) >= 4:
                lodging.add(value)
            # also mask the distinctive first part of a stay name, e.g. "Proud Phu Fah"
            if field == "stay_name":
                for part in re.split(r"\s+[-–|(,]\s*|\s+by\s+", value):
                    if len(part) >= 6 and part.lower() not in {"airbnb", "hotel", "villa", "resort"}:
                        lodging.add(part.strip())
    flights = set()
    for leg in legs:
        for field in ("arrival_flight", "departure_flight"):
            value = (leg.get(field) or "").strip()
            if value:
                flights.add(value)
    return sorted(lodging, key=len, reverse=True), sorted(flights, key=len, reverse=True)


def mask(text, lodging, flights):
    out = re.sub(r"\s@\s", " at ", text)
    for value in flights:
        out = out.replace(value, "[flight]")
    for value in lodging:
        out = re.sub(re.escape(value), "[lodging]", out, flags=re.IGNORECASE)
    for _label, pattern, repl in MASKS:
        out = re.sub(pattern, repl, out)
    names = r"\b(?:" + "|".join(PRIVATE_NAMES) + r")(?:['’]s)?\b"
    out = re.sub(names, "[name]", out, flags=re.IGNORECASE)
    out = re.sub(INITIALS, "[name]", out)
    out = re.sub(r"\s+", " ", out).strip()
    return out


def privacy_violations(doc, lodging, flights):
    """Strict second pass. Returns a list of rule names that fired (never the text)."""
    text = f"{doc['title']} | {doc['description']}"
    hits = []
    checks = {
        "excluded_person": EXCLUDED_PEOPLE,
        "private_name": re.compile(r"\b(?:" + "|".join(PRIVATE_NAMES) + r")\b", re.IGNORECASE),
        "email": re.compile(r"@"),
        "link": re.compile(r"https?://|www\."),
        "phone_or_long_number": re.compile(r"\d{6,}|\+\d"),
        "currency": re.compile(r"[$€£¥฿₫]"),
        "clock_time": re.compile(r"\d:\d\d|\d\s?(?:AM|PM|am|pm)\b"),
        "code_like": re.compile(r"\b(?=[A-Z0-9]{5,}\b)(?=[A-Z0-9]*\d)[A-Z0-9]+\b"),
        "flight_like": re.compile(r"\b[A-Z]{2}\s?\d{2,4}\b"),
        "name_initial": re.compile(r"\b[WT]\b(?![.-]\w)"),
        "confirmation_word": re.compile(r"(?i)\b(confirmation|conf\s?#|pnr|booking ref)"),
    }
    for rule, rx in checks.items():
        if rx.search(text):
            hits.append(rule)
    low = text.lower()
    if any(v.lower() in low for v in lodging):
        hits.append("lodging_name_or_address")
    if any(v.lower() in low for v in flights):
        hits.append("flight_detail")
    return hits


def place_key(city, title):
    """Same place, different day -> same key. "Big Brother Mouse - second visit" and
    "Big Brother Mouse" in Luang Prabang both become "luang prabang|big brother mouse"."""
    s = title.lower()
    s = re.sub(r"\(.*?\)", "", s)                                     # "(early)", "(optional)"
    s = re.sub(r"\s+-\s+\w+\s+visit\b", "", s)                        # "- second visit"
    s = re.sub(r"^(first|second|third|final|last|2nd|3rd|\d+th)\s+(round of\s+)?", "", s)
    s = re.sub(r"^visit\s+", "", s)                                    # "Visit Pool Club"
    s = re.sub(r"\s+(ii|iii|iv)$|\s+(#\d+|day\s+\d+)\b", "", s)       # "II", "#1", "Day 2"
    s = re.sub(r"[^a-z0-9\[\] ]+", " ", s)
    return f"{city.lower()}|{re.sub(r'\s+', ' ', s).strip()}"


def main():
    activities = read_csv(ACTIVITIES_CSV)
    legs = read_csv(LEGS_CSV)
    legs_by_id = {leg["leg_id"]: leg for leg in legs}
    lodging, flights = build_maskers(legs)

    docs, dropped = [], {"category": 0, "excluded_person": 0, "no_leg": 0}
    for a in activities:
        if a["category"] in EXCLUDED_CATEGORIES:
            dropped["category"] += 1
            continue
        if any(EXCLUDED_PEOPLE.search(v or "") for v in a.values()):
            dropped["excluded_person"] += 1
            continue
        leg = legs_by_id.get(a["leg_id"])
        if not leg:
            dropped["no_leg"] += 1
            continue
        city = CITY_OVERRIDES.get(leg["city"], re.sub(r"\s*\(.*\)", "", leg["city"]).strip())
        title = mask(a["title"], lodging, flights)
        description = mask(a["description"] or "", lodging, flights)
        docs.append({
            "id": a["activity_id"],
            "title": title,
            "description": description,
            "text": f"{title}. {description}".strip(". ").strip(),
            "category": a["category"],
            "country": leg["country"],
            "city": city,
        })

    # Repeat visits: tag each doc with a place key and how many visits share it.
    counts = {}
    for d in docs:
        d["place_key"] = place_key(d["city"], d["title"])
        counts[d["place_key"]] = counts.get(d["place_key"], 0) + 1
    for d in docs:
        d["visit_count"] = counts[d["place_key"]]

    problems = {d["id"]: privacy_violations(d, lodging, flights) for d in docs}
    problems = {k: v for k, v in problems.items() if v}

    print(f"Read {len(activities)} activities; kept {len(docs)}; dropped {dropped}")
    if problems:
        print("\nPRIVACY CHECK FAILED. Nothing was written. Fix these (IDs and rules only):")
        for doc_id, rules in problems.items():
            print(f"  {doc_id}: {', '.join(rules)}")
        sys.exit(1)

    PRIVATE_DIR.mkdir(parents=True, exist_ok=True)
    fields = ["id", "title", "description", "category", "country", "city", "visit_count"]
    with open(PRIVATE_DIR / "clean_activities.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(docs)
    with open(PRIVATE_DIR / "clean_activities.jsonl", "w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    print(f"Privacy check passed. Wrote {len(docs)} documents to {PRIVATE_DIR}/clean_activities.csv (+ .jsonl)")


if __name__ == "__main__":
    main()
