"""Write side-by-side results to a Markdown file you can open, screenshot and share."""

import re
from datetime import datetime
from pathlib import Path

from tpuf_client import NAMESPACE, REGION

RESULTS_DIR = Path(__file__).parent / "results"


def _cell(text):
    return (text or "").replace("|", "/").replace("\n", " ")


def render(query, filters, results, expected=None, title=None):
    f = ", ".join(f"{k}={v}" for k, v in (filters or {}).items() if v) or "none"
    lines = [f"### {title or query}", "", f"**Query:** `{query}`  ·  **Filters:** {f}"]
    if expected:
        lines.append(f"  ·  **Expected relevant:** {', '.join(expected)}")
    lines += ["", "| # | Keyword (BM25) | Semantic (vector) | Hybrid (RRF) |", "|---|---|---|---|"]
    k = max((len(r.rows) for r in results.values()), default=0)
    for i in range(k):
        cells = []
        for m in ("keyword", "semantic", "hybrid"):
            rows = results[m].rows
            if i < len(rows):
                r = rows[i]
                hit = " ✅" if expected and r["id"] in expected else ""
                cells.append(f"{r['id']}{hit} {_cell(r['title'])} ({r['city']}, {r['category']}; {r['score']:.3g})")
            else:
                cells.append("")
        lines.append(f"| {i + 1} | " + " | ".join(cells) + " |")
    for m in ("keyword", "semantic", "hybrid"):
        r = results[m]
        if r.error:
            lines.append(f"\n**{m} error:** {r.error}")
        elif not r.rows:
            lines.append(f"\n**{m}:** no results")
    timing = "; ".join(f"{m} {r.latency_ms:.0f} ms ({r.cache or '?'})" for m, r in results.items()
                       if r.latency_ms is not None)
    lines += ["", f"<sub>Latency (informational, region {REGION}, cache temperature in brackets): {timing}</sub>", ""]
    return "\n".join(lines)


def save_results(query, filters, results, expected=None):
    RESULTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    slug = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-")[:40]
    path = RESULTS_DIR / f"{stamp}-{slug}.md"
    path.write_text(f"# Search results\n\nNamespace `{NAMESPACE}` · {datetime.now():%Y-%m-%d %H:%M}\n\n"
                    + render(query, filters, results, expected), encoding="utf-8")
    return path
