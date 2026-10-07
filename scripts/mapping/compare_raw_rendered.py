"""Compare raw_http and rendered_dom fixtures of the same URL (Phase 2, owner request 2026-10-05).

Usage:
  .venv/Scripts/python scripts/mapping/compare_raw_rendered.py
      Writes logs/compare_raw_rendered.json and prints a markdown summary table.

For every raw_http fixture in fixtures/finviz/manifest.json whose URL also has a rendered_dom
fixture, it reports:
  - byte sizes, <title> equality;
  - counts of data-bearing elements (table, tr, select[data-filter], option, a[href], canvas)
    after removing script/style/iframe/noscript/svg;
  - element signatures (tag.firstclass or tag#id) whose counts differ most → what JavaScript adds
    or removes;
  - embedded JSON blocks (<script type="application/json" id=...>) present in the raw HTML;
  - key blocks (selectors per page type) with counts in both versions;
  - numeric-token coverage: share of numeric tokens of the rendered visible text that also appear
    (a) in the raw visible text, (b) anywhere in the raw HTML (incl. embedded JSON / scripts).
Note: the two versions were fetched hours apart; for live pages (home, news, insider, futures,
forex, crypto, maps) value differences are expected and only structure is meaningful.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

OUT = common.ROOT / "logs" / "compare_raw_rendered.json"
NUM = re.compile(r"(?<![\w.])-?\d[\d,]*\.\d+[%BMKT]?|(?<![\w.])-?\d{1,3}(?:,\d{3})+")

# Key blocks per section_id (selector -> count in raw and rendered). Every comparison also reports
# "largest table rows" (rows of the table with most rows) as a generic measure.
QUOTE_COMMON = {"snapshot cells": "table.snapshot-table2 td"}
KEY_BLOCKS = {
    "quote.overview": {**QUOTE_COMMON,
                       "news rows": "#news-table tr",
                       "analyst rating rows": "table.js-table-ratings tr",
                       "statement rows": "table.quote_statements-table tr",
                       "insider rows": "table.body-table tr",
                       "fundamental charts": ".quote_fundamental-charts > *",
                       "chart canvas": "canvas",
                       "institutional holder links": "a[href*='/insidertrading/managers/']"},
    "quote.short_interest": {**QUOTE_COMMON, "short-interest rows": "table.financials-table tr"},
    "quote.financials": {**QUOTE_COMMON, "estimate tables": "table.financials-table",
                         "statement rows": "table.quote_statements-table tr"},
    "quote.revenue": {**QUOTE_COMMON, "breakdown tables": "table.financials-table"},
    "quote.dividends": {**QUOTE_COMMON, "dividend table rows": "table.financials-table tr"},
    "quote.forecast": {**QUOTE_COMMON, "estimate tables": "table.financials-table"},
    "quote.options": {**QUOTE_COMMON, "strike rows": "table.border-separate tr"},
    "quote.filings": {**QUOTE_COMMON, "filing links to sec.gov": "a[href*='sec.gov']"},
    "screener.views": {"filter selects": "select[data-filter]", "filter options": "select[data-filter] option",
                       "result ticker links": "a.tab-link", "total count": "#screener-total"},
    "screener.filters": {"filter selects": "select[data-filter]", "filter options": "select[data-filter] option",
                         "result ticker links": "a.tab-link", "total count": "#screener-total"},
    "home": {"tables": "table", "ticker links": "a[href^='stock?t='], a[href^='/stock?t=']"},
    "news.market": {"news rows": "table.styled-table-new tr"},
    "insider.latest": {"transaction rows": "table.styled-table-new tr"},
    "insider.managers": {"manager links": "a[href*='/insidertrading/managers/']"},
    "insider.funds": {"fund links": "a[href*='/insidertrading/funds/']"},
    "groups": {"canvas": "canvas"},
    "calendar.earnings": {"rows": "table tr"},
    "calendar.dividends": {"rows": "table tr"},
    "calendar.economic": {"rows": "table tr"},
    "calendar.earnings_season_preview": {"ticker links": "a[href*='stock?t=']"},
    "maps": {"canvas": "canvas"},
    "futures": {"contract links": "a[href*='t=']", "canvas": "canvas"},
    "forex": {"pair links": "a[href*='t=']", "canvas": "canvas"},
    "crypto": {"coin links": "a[href*='t=']", "canvas": "canvas"},
}


def largest_table_rows(s: BeautifulSoup) -> int:
    return max((len(t.find_all("tr")) for t in s.find_all("table") if not t.find_parent("table")), default=0)


def clean(html: str) -> BeautifulSoup:
    s = BeautifulSoup(html, "lxml")
    for t in s(["script", "style", "iframe", "noscript", "svg"]):
        t.decompose()
    return s


def signatures(s: BeautifulSoup) -> Counter:
    c = Counter()
    for el in s.body.find_all(True) if s.body else []:
        if el.get("id"):
            c[f"{el.name}#{el['id']}"] += 1
        elif el.get("class"):
            c[f"{el.name}.{el['class'][0]}"] += 1
    return c


def compare(raw_path: Path, ren_path: Path, section_id: str) -> dict:
    raw_html = raw_path.read_text(encoding="utf-8")
    ren_html = ren_path.read_text(encoding="utf-8")
    raw_full = BeautifulSoup(raw_html, "lxml")
    raw, ren = clean(raw_html), clean(ren_html)
    counts = {}
    for name, sel in [("table", "table"), ("tr", "tr"), ("select[data-filter]", "select[data-filter]"),
                      ("option", "option"), ("a[href]", "a[href]"), ("canvas", "canvas")]:
        counts[name] = [len(raw.select(sel)), len(ren.select(sel))]
    sr, sn = signatures(raw), signatures(ren)
    diff = sorted(((k, sr.get(k, 0), sn.get(k, 0)) for k in set(sr) | set(sn)),
                  key=lambda x: -abs(x[2] - x[1]))
    js_added = [f"{k}: {a}→{b}" for k, a, b in diff if b > a][:8]
    js_removed = [f"{k}: {a}→{b}" for k, a, b in diff if a > b][:5]
    embedded = [f"{sc.get('id')} ({len(sc.string or '')} chars)"
                for sc in raw_full.find_all("script", attrs={"type": "application/json"})]
    big_inline = [len(sc.string or "") for sc in raw_full.find_all("script")
                  if not sc.get("src") and len(sc.string or "") > 20000]
    kb = {name: [len(raw.select(sel)), len(ren.select(sel))]
          for name, sel in KEY_BLOCKS.get(section_id, {}).items()}
    kb["largest table rows"] = [largest_table_rows(raw), largest_table_rows(ren)]
    ren_text = ren.body.get_text(" ", strip=True) if ren.body else ""
    raw_text = raw.body.get_text(" ", strip=True) if raw.body else ""
    tokens = set(NUM.findall(ren_text))
    in_text = sum(1 for t in tokens if t in raw_text)
    in_html = sum(1 for t in tokens if t in raw_html)
    return {
        "bytes": [len(raw_html), len(ren_html)],
        "title_equal": (raw_full.title.get_text(strip=True) if raw_full.title else None)
        == (BeautifulSoup(ren_html, "lxml").title.get_text(strip=True) if "<title" in ren_html else None),
        "counts_raw_rendered": counts,
        "key_blocks_raw_rendered": kb,
        "js_added_top": js_added,
        "js_removed_top": js_removed,
        "embedded_json_scripts": embedded,
        "large_inline_scripts_chars": big_inline,
        "numeric_tokens_rendered": len(tokens),
        "share_in_raw_visible_text": round(in_text / len(tokens), 3) if tokens else None,
        "share_in_raw_html_incl_scripts": round(in_html / len(tokens), 3) if tokens else None,
    }


def main() -> int:
    m = json.loads((common.FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8"))
    rendered = {(v["url"], v["section_id"]): v for v in m.values()
                if v.get("kind") == "rendered_dom" and not v.get("state")}
    results = {}
    for v in sorted(m.values(), key=lambda x: x["html"]):
        if v.get("kind") != "raw_http":
            continue
        ren = rendered.get((v["url"], v["section_id"]))
        if not ren:
            continue
        r = compare(common.ROOT / v["html"], common.ROOT / ren["html"], v["section_id"])
        r.update({"url": v["url"], "section_id": v["section_id"], "raw": v["html"], "rendered": ren["html"]})
        results[v["html"]] = r
    OUT.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("| section | raw KB / rendered KB | tr raw/rend | key blocks raw/rendered | numeric tokens in raw text / raw html | embedded JSON |")
    print("|---|---|---|---|---|---|")
    for r in results.values():
        kb = "; ".join(f"{k} {a}/{b}" for k, (a, b) in r["key_blocks_raw_rendered"].items())
        print(f"| {r['section_id']} | {r['bytes'][0]//1024}/{r['bytes'][1]//1024} | "
              f"{r['counts_raw_rendered']['tr'][0]}/{r['counts_raw_rendered']['tr'][1]} | {kb} | "
              f"{r['share_in_raw_visible_text']} / {r['share_in_raw_html_incl_scripts']} | "
              f"{', '.join(r['embedded_json_scripts']) or '-'} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
