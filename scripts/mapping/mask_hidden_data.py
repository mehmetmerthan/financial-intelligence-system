"""Mask every value that the free Finviz UI does not display (owner rule 2026-10-05).

Usage:
  .venv/Scripts/python scripts/mapping/mask_hidden_data.py [--all] [--file <fixture>] [--dry-run]
      --all       mask every HTML fixture and API body listed in fixtures/finviz/manifest.json
      --file F    mask one fixture (must be in the manifest)
      --dry-run   report what would change, write nothing
  Importable: mask_fixture(entry, manifest) is called automatically by import_mcp_capture.py,
  http_test.py and capture_pages.py right after a fixture is written. mask_page(text, section_id, url)
  masks an in-memory page without a counterpart (conservative); the Finviz gateway uses it only to save
  a page that failed to parse to data/debug/ (no unmasked copy is ever written).

Rule: "Parsers and scripts must not read any data that the free UI does not display; data outside
the visible range is treated as non-existent." Hidden values are replaced by MASK
("__ELITE_MASKED__"); dict keys and list lengths are kept, so the structure stays as evidence.

What is processed (data blocks):
  - <script type="application/json" id=...> blocks in HTML fixtures (rendered_dom and raw_http);
  - inline JS data literals: `var data = {...}` (price chart) and
    `window.FinvizInitGroupsPerformance([...])` (groups chart);
  - saved XHR/API response bodies (fixtures/finviz/api/*.json, kind raw_http).
Every block is matched to a rule in RULES (by block id + section_id, or by API path). Each rule is an
ALLOW-list: a leaf is kept only if the rule says the free UI displays it; everything else is masked.
A block without a rule is masked completely (and reported by verify_masking.py).
Visibility ranges are measured from the DOM of the "counterpart" page: the fixture itself for
rendered_dom, the rendered_dom fixture of the same URL for raw_http, and manifest field
`counterpart` for API bodies. Without a counterpart, range-dependent parts are masked.
The evidence behind each rule is documented in docs/finviz/masking-rules.md.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

MASK = "__ELITE_MASKED__"
MASK_VERSION = 4  # v4 (2026-10-23): screener.page - a rendered page keeps the columns its own headers show
#                    v3 (2026-10-22): screener.page - the new screener page's result rows keep only shown columns
# v2 (2026-10-05): lastTime kept (options List view "Last Trade"); rules for 4 new blocks
MANIFEST = common.FIXTURES_DIR / "manifest.json"
NUMERIC_TEXT = re.compile(r"-?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?")

INLINE_PATTERNS = {  # block id -> regex that ends right before the JSON literal
    "inline:chart_data": re.compile(r"\bvar\s+data\s*=\s*(?=\{)"),
    "inline:groups_performance": re.compile(r"FinvizInitGroupsPerformance\(\s*(?=\[)"),
}


# --------------------------------------------------------------------------- counterpart DOM
class Dom:
    """Visible text (incl. SVG text, link URLs, hover-popup data attributes) of a rendered page."""

    def __init__(self, path: Path | None):
        self.path = path
        self.soup = None
        self.text = ""
        if path and path.exists():
            s = BeautifulSoup(path.read_text(encoding="utf-8"), "lxml")
            extra = [a.get("href", "") for a in s.find_all("a")]
            for el in s.find_all(True):
                extra += [v for k, v in el.attrs.items() if k.startswith("data-boxover") and isinstance(v, str)]
            for t in s(["script", "style", "noscript", "iframe"]):
                t.decompose()
            self.soup = s
            self.text = re.sub(r"\s+", " ", s.get_text(" ")) + " " + " ".join(extra)

    def has(self, value) -> bool:
        if value is None or isinstance(value, bool) or value == MASK or not self.text:
            return False
        return any(v in self.text for v in variants(value))

    def table_header(self, selector: str) -> list[str]:
        if not self.soup:
            return []
        t = self.soup.select_one(selector)
        if not t or not t.find("tr"):
            return []
        return [c.get_text(" ", strip=True) for c in t.find("tr").find_all(["td", "th"])]

    def cell_texts(self, selector: str = "table") -> set[str]:
        if not self.soup:
            return set()
        return {c.get_text(" ", strip=True) for t in self.soup.select(selector) for c in t.find_all(["td", "th", "a"])}


def variants(v) -> set[str]:
    out: set[str] = set()
    if isinstance(v, str):
        s = v.strip()
        if len(s) >= 2:
            out.add(s)
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
        if m:
            d = dt.date(int(m[1]), int(m[2]), int(m[3]))
            out |= {d.strftime("%b %d, %Y"), d.strftime("%m/%d/%Y"), d.strftime("%b-%d-%y"), d.strftime("%m/%d/%y")}
        if not NUMERIC_TEXT.fullmatch(s):  # not a number: only the text/date variants apply
            return {x for x in out if len(x) >= 2}
        v = float(s.replace(",", ""))
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        f = float(v)
        if 1e9 < f < 3e9 or 1e12 < f < 3e12:
            d = dt.datetime.utcfromtimestamp(f / (1000 if f > 1e12 else 1)).date()
            out |= {d.strftime("%b %d, %Y"), d.strftime("%m/%d/%Y"), d.strftime("%b-%d-%y")}
        for k in (0, 1, 2, 3, 4):
            s = f"{f:.{k}f}"
            out |= {s, f"{f:,.{k}f}", f"{f * 100:.{k}f}%"}
        for div, suf in ((1e3, "K"), (1e6, "M"), (1e9, "B"), (1e12, "T")):
            if abs(f) >= div:
                out |= {f"{f / div:.2f}{suf}", f"{f / div:.1f}{suf}"}
    return {x for x in out if len(x) >= 2 and x not in ("0", "00", "0%", "-0", "1", "1%", "10", "0.0", "0.00")}


# --------------------------------------------------------------------------- generic walker
def apply(obj, keep, path=()):
    """Return (new_obj, kept, masked). keep(path, value) -> bool for leaves."""
    if isinstance(obj, dict):
        kept = masked = 0
        out = {}
        for k, v in obj.items():
            out[k], a, b = apply(v, keep, path + (k,))
            kept += a
            masked += b
        return out, kept, masked
    if isinstance(obj, list):
        kept = masked = 0
        out = []
        for i, v in enumerate(obj):
            x, a, b = apply(v, keep, path + (i,))
            out.append(x)
            kept += a
            masked += b
        return out, kept, masked
    if obj == MASK:
        return obj, 0, 1
    if keep(path, obj):
        return obj, 1, 0
    return MASK, 0, 1


def keys_only(path) -> tuple:
    return tuple(p for p in path if not isinstance(p, int))


# --------------------------------------------------------------------------- rules
# Each rule: (name, match(block_id, section_id, api_path) -> bool, make_keep(data, dom) -> keep fn)

def screener_shown_keys(data, soup=None) -> set:
    """The row keys the screener page shows. A rendered page (soup) names them itself: each column header carries its
    row key (`[role=columnheader]` `data-column-id`; checked on the rendered pages of 2026-10-22 and 2026-10-23, where
    the headers list every column the table shows, also those scrolled off screen). Without a rendered page: on a
    custom-column view (v=151 with c=) the URL's columns (the rendered pages show exactly those), mapped to their keys
    by catalog/screener/page_columns.json (a column not mapped there stays masked); on the other views the block's
    selectedColumns. The ticker always."""
    if not isinstance(data, dict):
        return {"ticker"}
    if soup is not None:
        heads = {h.get("data-column-id") for h in soup.select("[role=columnheader][data-column-id]")}
        if heads:
            return heads | {"ticker"}
    q = parse_qs(urlparse(str(data.get("url") or "")).query)
    if (q.get("v") or [""])[0] == "151" and q.get("c"):
        cols = {c["id"]: c for c in json.loads((common.ROOT / "catalog" / "screener" / "page_columns.json")
                                               .read_text(encoding="utf-8"))["columns"]}
        ids = [int(x) for x in q["c"][0].split(",") if x.strip().isdigit()]
        return {cols[i]["key"] for i in ids if i in cols and cols[i].get("key")} | {"ticker"}
    return set(data.get("selectedColumns") or []) | {"ticker"}


def r_screener_page(data, dom):
    """The screener page's one JSON block (since 2026-10-21 at /screener/stocks and /screener/etf; before, a
    settings-only block): the settings, filters and presets are configuration and kept. A result row
    (data/rows/i/text|numbers/<key>) keeps only the columns the page shows (screener_shown_keys); its other fields -
    prevClose when it is not a chosen column, the company's website, the security type, the sort order - are masked."""
    shown = screener_shown_keys(data, dom.soup if dom is not None else None)

    def keep(p, v):
        if len(p) >= 5 and p[0] == "data" and p[1] == "rows" and p[3] in ("text", "numbers"):
            return p[4] in shown
        return True
    return keep


def r_keep_all(data, dom):
    return lambda p, v: True


def r_mask_all(data, dom):
    return lambda p, v: False


def r_short_interest(data, dom):
    hdr_rows = 0
    if dom.soup:
        t = dom.soup.select_one("table.financials-table")
        hdr_rows = max(0, len(t.find_all("tr")) - 1) if t else 0
    return lambda p, v: isinstance(p[0], int) and p[0] < hdr_rows


def r_dividends(data, dom):
    top = {"lastClose", "dividendExDate", "dividendEstimate", "dividendTTM"}

    def keep(p, v):
        if len(p) == 1:
            return p[0] in top
        if p[0] == "dividendsData":
            return p[2] in {"Ticker", "Exdate", "Ordinary", "Special"}
        if p[0] == "dividendsAnnualData":
            if p[2] in {"Ticker", "FiscalPeriod", "Amount"}:
                return True
            if p[2] in {"Yield", "Payout"}:
                return dom.has(v)
        return False
    return keep


def r_revenue(data, dom):
    return lambda p, v: p[-1] in {"unit", "fiscal_year", "value"}


def r_filings(data, dom):
    item_keys = {"description", "document", "filing", "accessionNumber", "filingDate", "form", "reportDate",
                 "filingRootUrl", "primaryDocumentUrl"}

    def keep(p, v):
        k = keys_only(p)
        if k == ("formCategories", "label"):
            return True  # labels of the form-category combobox (observed in the UI)
        if k and k[0] == "descriptions":
            return dom.has(v)
        if k in {("initialPage",), ("initialSort",), ("initialFilter",), ("entries", "page"),
                 ("entries", "pageSize"), ("entries", "totalPages")}:
            return True
        if len(k) == 3 and k[:2] == ("entries", "items"):
            return k[2] in item_keys
        return False
    return keep


OPTION_KEYS = {"ticker", "exDate", "strike", "openInterest", "bidPrice", "askPrice", "lastClose", "lastChange",
               "lastVolume", "lastTime", "iv", "delta", "gamma", "theta", "vega", "rho", "type"}
# lastTime = "Last Trade" and ticker = "Contract Name" in the free List view (ov=list_date)


def r_options_route(data, dom):
    def keep(p, v):
        k = keys_only(p)
        if k in {("view",), ("expiries",), ("currentExpiry",), ("ticker",), ("lastClose",)}:
            return True
        return len(k) == 2 and k[0] == "options" and k[1] in OPTION_KEYS
    return keep


def r_options_api_chain(data, dom):
    def keep(p, v):
        k = keys_only(p)
        if k in {("ticker",), ("lastClose",)}:
            return True
        return len(k) == 2 and k[0] == "options" and k[1] in OPTION_KEYS
    return keep


def _ui_quarters(dom) -> set[tuple[str, str]]:
    hdr = " ".join(dom.table_header("table.financials-table"))
    return set(re.findall(r"Q(\d) '(\d\d)", hdr))


def _ui_years(dom) -> set[str]:
    hdr = " ".join(dom.table_header("table.financials-table"))
    return set() if "Q" in hdr else set(re.findall(r"\b(20\d\d|19\d\d)\b", hdr))


EARN_KEYS = {"ticker", "fiscalPeriod", "earningsDate", "epsActual", "epsEstimate", "epsReportedActual",
             "epsReportedEstimate", "salesActual", "salesEstimate", "epsAnalysts", "epsReportedAnalysts",
             "salesAnalysts"}
EARN_ANNUAL_KEYS = EARN_KEYS | {"peRatio", "peRatioGaap", "psRatio"}
REACTION_KEYS = {"price", "priceDiff", "spyPriceDiff"}


def r_earnings(data, dom):
    q = _ui_quarters(dom)
    years = _ui_years(dom)
    vis_q, vis_a, vis_r = set(), set(), set()
    for i, r in enumerate(data.get("earningsData") or []):
        m = re.match(r"(\d{4})Q(\d)$", str(r.get("fiscalPeriod")))
        if m and (m[2], m[1][2:]) in q:
            vis_q.add(i)
    for i, r in enumerate(data.get("earningsAnnualData") or []):
        m = re.search(r"(\d{4})", str(r.get("fiscalPeriod")))
        if m and m[1] in years:
            vis_a.add(i)
    for i, r in enumerate(data.get("priceReactionData") or []):
        if dom.has(r.get("reportDate")):
            vis_r.add(i)
    top_keep = {"earningsDate", "targetPrice", "targetPriceLow", "targetPriceHigh", "targetPriceAnalysts", "lastClose"}

    def keep(p, v):
        if len(p) == 1:
            return p[0] in top_keep
        name, i = p[0], p[1]
        if name == "earningsData":
            return i in vis_q and p[2] in EARN_KEYS
        if name == "earningsAnnualData":
            return i in vis_a and p[2] in EARN_ANNUAL_KEYS
        if name == "priceReactionData":
            if i not in vis_r:
                return False
            if len(p) == 3:
                return p[2] in {"ticker", "reportDate", "fiscalPeriod", "rsi"}
            return p[2] == "reactions" and p[-1] in REACTION_KEYS
        return False  # earningsRevisionsData, recommendationsData: not displayed as values
    return keep


def r_fa_charts(data, dom):
    box = dom.soup.select_one(".quote_fundamental-charts") if dom.soup else None
    labels = re.sub(r"\s+", " ", box.get_text(" ")) if box else ""

    def keep(p, v):
        # path: (annual|quarterly, 'values', series index, point index, 'name'|'value')
        if len(p) == 5 and p[1] == "values" and p[4] in ("name", "value"):
            name = data[p[0]]["values"][p[2]][p[3]].get("name")
            return bool(labels) and name not in (None, MASK) and str(name) in labels
        return False
    return keep


def r_institutional(data, dom):
    vis = {}
    for lst in ("managersOwnership", "fundsOwnership"):
        vis[lst] = {i for i, r in enumerate(data.get(lst) or []) if dom.has(r.get("name"))}
    return lambda p, v: len(p) == 3 and p[1] in vis.get(p[0], set()) and (p[2] != "investorId" or dom.has(v))


def r_insider_chart(data, dom):
    return lambda p, v: len(p) == 2 and p[1] == "date"


def r_why_moving(data, dom):
    return lambda p, v: len(p) == 2 and p[0] == "whyMoving" and p[1] in {"ticker", "headline", "dateTime"}


def r_js_indices(data, dom):
    def keep(p, v):
        if len(p) != 2:
            return False
        if p[1] in {"version", "ticker", "timeframe"}:
            return True
        return p[1] in {"lastClose", "perfDayPct", "perfDayUsd"} and dom.has(v)
    return keep


def r_map_data(data, dom):
    return lambda p, v: p[-1] in {"type", "subtype", "portfolioId", "portfolio", "version"} and "nodes" not in p


def r_map_perf_api(data, dom):
    return lambda p, v: p[-1] in {"subtype", "version"} and "nodes" not in p


def r_maps_counts(data, dom):
    return lambda p, v: dom.has(v)


def r_tiles(data, dom):  # futures / forex / crypto init data
    def keep(p, v):
        if len(p) != 2:
            return False
        if p[1] in {"label", "ticker"}:
            return True
        return p[1] in {"last", "change", "changeUsd", "high", "low"} and dom.has(v)
    return keep


def _calendar_items(entries):
    return entries.get("items") if isinstance(entries, dict) else entries


def r_calendar_dividends(data, dom):
    cells = dom.cell_texts("table")
    items = _calendar_items(data.get("data", {}).get("entries")) or []
    vis = {i for i, r in enumerate(items) if r.get("ticker") in cells}

    def keep(p, v):
        k = keys_only(p)
        if k in {("version",), ("data", "initialDateFrom"), ("data", "initialSort"), ("data", "initialPage"),
                 ("data", "entries", "page"), ("data", "entries", "pageSize"), ("data", "entries", "totalPages")}:
            return True
        if k[:3] == ("data", "entries", "items") and len(p) >= 5:  # p = (data, entries, items, i, key, ...)
            return p[3] in vis and k[3] in {"ticker", "company", "exdate", "ordinary", "special", "yield",
                                            "boxoverData"}
        return False
    return keep


def r_calendar_earnings(data, dom):
    cells = dom.cell_texts("table")
    items = _calendar_items(data.get("data", {}).get("entries")) or []
    vis = {i for i, r in enumerate(items) if isinstance(r, dict) and r.get("ticker") in cells}

    def keep(p, v):
        k = keys_only(p)
        if k in {("version",), ("data", "initialDateFrom"), ("data", "initialSort"), ("data", "initialPage"),
                 ("data", "entries", "page"), ("data", "entries", "pageSize"), ("data", "entries", "totalPages")}:
            return True
        if k[:3] == ("data", "entries", "items") and len(p) >= 5:  # p = (data, entries, items, i, key, ...)
            return p[3] in vis and dom.has(v)
        return False
    return keep


def r_calendar_economic(data, dom):
    items = data.get("data", {}).get("entries") or []
    vis = {i for i, r in enumerate(items) if dom.has(r.get("event"))}
    keys = {"date", "event", "reference", "actual", "forecast", "previous", "importance"}

    def keep(p, v):
        k = keys_only(p)
        if k in {("version",), ("data", "initialDateFrom")}:
            return True
        return k[:2] == ("data", "entries") and len(p) == 4 and p[2] in vis and p[3] in keys
    return keep


def r_season_preview(data, dom):
    links = set()
    if dom.soup:
        for a in dom.soup.find_all("a", href=True):
            m = re.search(r"[?&]t=([A-Z0-9.\-]+)", a["href"])
            if m:
                links.add(m[1])
    items = data.get("data", {}).get("entries") or []
    vis = {i for i, r in enumerate(items) if r.get("ticker") in links}

    def keep(p, v):
        k = keys_only(p)
        if k in {("version",), ("data", "initialDateFrom")}:
            return True
        if k[:2] == ("data", "entries") and len(p) >= 4 and p[2] in vis:
            return k[2] in {"date", "ticker", "company"} or k[2] == "boxoverData"
        return False
    return keep


def r_insider_lists(data, dom):
    items = data.get("items") or []
    vis = set()
    for i, r in enumerate(items):
        f = r.get("filer") or {}
        if any(dom.has(f.get(k)) for k in ("filerName", "seriesName")):
            vis.add(i)

    def keep(p, v):
        k = keys_only(p)
        if k in {("page",), ("pageSize",), ("totalPages",)}:
            return True
        if not (k and k[0] == "items" and len(p) >= 3 and p[1] in vis):
            return False
        if k == ("items", "slug") or k in {("items", "filer", "filerName"), ("items", "filer", "seriesName")}:
            return True
        if k[:2] == ("items", "topInvestments"):
            return (len(k) == 3 and k[2] in {"ticker", "percentageOfPortfolio", "value"} and dom.has(v)) or \
                   (len(k) == 4 and k[2] == "boxoverData" and dom.has(v))
        if k[:2] == ("items", "latestSummaries"):
            return len(k) == 3 and k[2] in {"reportDate", "totalSumOfUsdValue"} and dom.has(v)
        return False
    return keep


def r_groups_perf(data, dom):
    def keep(p, v):
        if len(p) != 2:
            return False
        if p[1] in {"ticker", "label", "group", "screenerUrl"}:
            return True
        return p[1].startswith("perf") and dom.has(v)
    return keep


def r_chart(data, dom):
    return lambda p, v: len(p) == 1 and p[0] in {"version", "ticker", "timeframe", "instrument", "premarket",
                                                 "aftermarket", "hasPatterns", "events", "noNewData"}


def r_statement_api(data, dom):
    H = V = 0
    if dom.soup:
        t = dom.soup.select_one("table.quote_statements-table")
        if t:
            rows = t.find_all("tr")
            H = len([c for c in rows[0].find_all(["td", "th"])[2:] if c.get_text(strip=True)])
            for r in rows[1:]:
                tds = r.find_all(["td", "th"])
                if tds and tds[0].get_text(" ", strip=True) in ("Period", "Period End Date"):
                    continue  # header-like rows show every period label/date; not value rows
                cells = [c for c in tds[2:] if not c.get("colspan")]
                V = max(V, len(cells))
            V = min(V, H)

    def keep(p, v):
        if p == ("currency",):
            return True
        if len(p) == 3 and p[0] == "data":
            limit = H if p[1] in ("Period", "Period End Date") else V
            return p[2] < limit
        return False
    return keep


def r_keep_if_displayed(data, dom):
    return lambda p, v: dom.has(v)


def r_futures_perf(data, dom):
    def keep(p, v):
        if len(p) == 3 and p[0] == "rows":
            return p[2] in {"ticker", "label", "group"} or dom.has(v)
        return False
    return keep


def r_news_api(data, dom):
    return lambda p, v: p == ("html",)


# (rule name, block-id predicate, section predicate, api path regex, factory)
RULES = [
    ("config.refresh_init", "refresh-init", None, None, r_keep_all),
    ("config.home_signal_settings", "js-home-signal-settings", None, None, r_keep_all),
    ("config.home_heatmap_settings", "js-home-heatmap-settings", None, None, r_keep_all),
    ("config.screener_presets", "screener-presets-data", None, None, r_keep_all),
    ("screener.page", "__unnamed__", r"^screener", None, r_screener_page),
    ("config.screener_route", "route-init-data", r"^screener", None, r_keep_all),
    ("quote.short_interest", "route-init-data", r"^quote\.short_interest$", None, r_short_interest),
    ("quote.dividends", "route-init-data", r"^quote\.dividends$", None, r_dividends),
    ("quote.revenue", "route-init-data", r"^quote\.revenue$", None, r_revenue),
    ("quote.filings", "route-init-data", r"^quote\.filings$", None, r_filings),
    ("quote.options", "route-init-data", r"^quote\.options", None, r_options_route),
    ("quote.earnings", "route-init-data", r"^quote\.(financials|forecast)$", None, r_earnings),
    ("quote.fa_charts", "fa-init-data-0", None, None, r_fa_charts),
    ("quote.institutional", "institutional-ownership-init-data-0", None, None, r_institutional),
    ("quote.insider_chart", "insider-init-data-0", None, None, r_insider_chart),
    ("why_moving", re.compile(r"^why-stock-moving-init-data(-0)?$"), None, None, r_why_moving),
    ("home.js_indices", "js-indices", None, None, r_js_indices),
    ("home.map_data", "map-data", None, None, r_map_data),
    ("tiles", re.compile(r"^(futures|forex|crypto)-init-data$"), None, None, r_tiles),
    ("calendar.dividends", "route-init-data", r"^calendar\.dividends$", None, r_calendar_dividends),
    ("calendar.earnings", "route-init-data", r"^calendar\.earnings$", None, r_calendar_earnings),
    ("calendar.economic", "route-init-data", r"^calendar\.economic$", None, r_calendar_economic),
    ("calendar.season_preview", "route-init-data", r"^calendar\.earnings_season_preview$", None, r_season_preview),
    ("insider.lists", "route-init-data", r"^insider\.(managers|funds)$", None, r_insider_lists),
    ("groups.performance", "inline:groups_performance", None, None, r_groups_perf),
    ("chart.inline", "inline:chart_data", None, None, r_chart),
    ("config.ticker_flag", "ticker-flag-init-data", None, None, r_keep_all),
    ("etf.fundflows", re.compile(r"^route-init-data-fundflows-\d+$"), None, None, r_mask_all),
    ("news.article_content", "news-content-init-data", None, None, r_keep_if_displayed),
    ("futures.performance", "futures-perf-init-data", None, None, r_futures_perf),
    ("api.statement", None, None, r"^/api/statement$", r_statement_api),
    ("api.quote_chart", None, None, r"^/api/quote$", r_chart),
    ("api.news_quote", None, None, r"^/api/news/quote/", r_news_api),
    ("api.options_expiries", None, None, r"^/api/options/[^/]+/expiries$", r_keep_all),
    ("api.options_chain", None, None, r"^/api/options/[^/]+$", r_options_api_chain),
    ("api.map_perf", None, None, r"^/api/map_perf$", r_map_perf_api),
    ("api.maps_counts", None, None, r"^/api/maps/counts$", r_maps_counts),
]


def find_rule(block_id: str | None, section_id: str, api_path: str | None):
    for name, bid, sec, api, fac in RULES:
        if api_path is not None:
            if api and re.search(api, api_path):
                return name, fac
            continue
        if bid is None:
            continue
        ok_id = bid.match(block_id or "") if hasattr(bid, "match") else bid == block_id
        if ok_id and (sec is None or re.search(sec, section_id)):
            return name, fac
    return None, r_mask_all


# --------------------------------------------------------------------------- blocks in files
class MaskingError(Exception):
    """A data block could not be located or parsed, so it could not be masked (never skipped silently)."""


def html_blocks(html: str, errors: list | None = None):
    """Yield (block_id, start, end, data) for JSON data blocks; start/end index the JSON text.

    Blocks that cannot be located verbatim in the file or cannot be parsed are appended to `errors`
    (dicts with block and error) instead of being skipped silently (owner rule 2026-10-05).
    """
    errors = errors if errors is not None else []
    s = BeautifulSoup(html, "lxml")
    seen = 0
    for sc in s.find_all("script"):
        if sc.get("src"):
            continue
        txt = sc.string or ""
        if sc.get("type") == "application/json":
            bid = sc.get("id") or "__unnamed__"
            if not txt.strip():
                continue  # empty JSON script: nothing to mask
            pos = html.find(txt, seen)
            if pos < 0:
                errors.append({"block": bid, "error": "script text not found verbatim in the file"})
                continue
            try:
                data = json.loads(txt)
            except json.JSONDecodeError as e:
                errors.append({"block": bid, "error": f"JSON parse error: {e}"})
                continue
            seen = pos + len(txt)
            yield bid, pos, pos + len(txt), data
            continue
        for bid, rx in INLINE_PATTERNS.items():
            m = rx.search(txt)
            if not m:
                continue
            base = html.find(txt)
            if base < 0:
                errors.append({"block": bid, "error": "inline script text not found verbatim in the file"})
                continue
            try:
                data, end = json.JSONDecoder().raw_decode(txt[m.end():])
            except json.JSONDecodeError as e:
                errors.append({"block": bid, "error": f"inline JSON parse error: {e}"})
                continue
            yield bid, base + m.end(), base + m.end() + end, data


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


@lru_cache(maxsize=64)
def _dom(path_str: str | None) -> Dom:
    return Dom(Path(path_str) if path_str else None)


def counterpart_path(entry: dict, manifest: dict) -> Path | None:
    if entry.get("counterpart"):
        return common.ROOT / entry["counterpart"]
    if entry.get("kind") == "rendered_dom":
        return common.ROOT / entry["html"]
    for v in manifest.values():
        if v.get("kind") == "rendered_dom" and v["url"] == entry["url"] and not v.get("state") \
                and v["section_id"] == entry["section_id"]:
            return common.ROOT / v["html"]
    return None


def plan_file(entry: dict, manifest: dict):
    """Return (new_text or None if unchanged, report list) without writing."""
    path = common.ROOT / entry["html"]
    cp = counterpart_path(entry, manifest)
    dom = _dom(str(cp) if cp else None)
    report = []
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        data = json.loads(text)
        api_path = urlparse(entry["url"]).path
        name, fac = find_rule(None, entry["section_id"], api_path)
        new, kept, masked = apply(data, fac(data, dom))
        report.append({"block": f"api:{api_path}", "rule": name, "kept": kept, "masked": masked})
        out = json.dumps(new, ensure_ascii=False, indent=None, separators=(",", ":"))
        return (out if out != text else None), report
    out, report = _mask_html(text, entry["section_id"], dom)
    return (out if out != text else None), report


def _mask_html(text: str, section_id: str, dom: Dom) -> tuple[str, list[dict]]:
    """Mask every data block of an HTML page; -> (masked text, report incl. PARSE_ERROR rows)."""
    pieces, last, report = [], 0, []
    errors: list = []
    for bid, a, b, data in html_blocks(text, errors):
        name, fac = find_rule(bid, section_id, None)
        new, kept, masked = apply(data, fac(data, dom))
        report.append({"block": bid, "rule": name, "kept": kept, "masked": masked})
        pieces.append(text[last:a])
        pieces.append(dumps(new) if masked else text[a:b])
        last = b
    pieces.append(text[last:])
    for err in errors:
        report.append({"block": err["block"], "rule": "PARSE_ERROR", "kept": 0, "masked": 0, "error": err["error"]})
    return "".join(pieces), report


def mask_page(text: str, section_id: str, url: str) -> str:
    """Mask an in-memory HTML page that has no rendered counterpart (range-dependent parts fully masked).

    Raises MaskingError if a data block cannot be processed, so the caller never writes an unmasked page.
    """
    out, report = _mask_html(text, section_id, _dom(None))
    errors = [r for r in report if r["rule"] == "PARSE_ERROR"]
    if errors:
        raise MaskingError(f"{url}: " + "; ".join(f"{r['block']}: {r['error']}" for r in errors))
    return out


def mask_fixture(entry: dict, manifest: dict, dry_run: bool = False) -> list[dict]:
    """Mask one fixture in place. Raises MaskingError if any data block could not be processed."""
    new_text, report = plan_file(entry, manifest)
    if new_text is not None and not dry_run:
        (common.ROOT / entry["html"]).write_text(new_text, encoding="utf-8")
    errors = [r for r in report if r["rule"] == "PARSE_ERROR"]
    if not dry_run:
        entry["masked"] = not errors
        entry["mask_version"] = MASK_VERSION
        entry["mask_report"] = report
    if errors:
        raise MaskingError(f"{entry['html']}: " + "; ".join(f"{r['block']}: {r['error']}" for r in errors))
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--file")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    entries = list(manifest.values())
    if a.file:
        want = Path(a.file).resolve()
        entries = [e for e in entries if (common.ROOT / e["html"]).resolve() == want]
        if not entries:
            print("file not in manifest")
            return 2
    elif not a.all:
        print(__doc__)
        return 2
    total_masked = 0
    unknown = set()
    failures = []
    for e in sorted(entries, key=lambda x: x["html"]):
        try:
            rep = mask_fixture(e, manifest, a.dry_run)
        except MaskingError as err:
            failures.append(str(err))
            print(f"ERROR {err}")
            continue
        m = sum(r["masked"] for r in rep)
        total_masked += m
        unknown |= {r["block"] for r in rep if r["rule"] is None}
        if m:
            print(f"{e['html']}: " + ", ".join(f"{r['block']}[{r['rule']}] masked {r['masked']} kept {r['kept']}"
                                               for r in rep if r["masked"]))
    if not a.dry_run:
        MANIFEST.write_text(json.dumps(dict(sorted(manifest.items())), indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8")
    print(f"done: {len(entries)} fixtures, {total_masked} leaves masked; blocks without a rule (fully masked): "
          f"{sorted(unknown) or 'none'}; FAILED: {len(failures)}")
    for f in failures:
        print(f"  FAILED {f}")
    if not a.dry_run:
        common.log_run("mask_hidden_data.py " + " ".join(sys.argv[1:]), len(entries) - len(failures), failures)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
