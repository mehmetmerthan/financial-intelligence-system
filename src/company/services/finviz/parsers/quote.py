"""Quote page (/stock?t=<T>&p=d) -> raw display strings of every v0 block, keyed by catalog field keys.

Ported from scripts/mapping/extract_fields.py (the extractor that produced the catalog), so the parser reads
exactly the cells the catalog examples came from. Only UI-visible data is read (CLAUDE.md masking rule):
DOM cells, plus the three "why is it moving" keys the page displays (ticker, headline, dateTime), which raw HTML
carries only in its init-data script. Any mismatch with the catalog raises ParseError.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from collections import defaultdict

from bs4 import BeautifulSoup

from ..catalog import Catalog
from ..errors import ParseError

STOCK, ETF = "quote.overview.snapshot", "quote.etf.snapshot"
HEADER, PROFILE, NEWS, WHY = "quote.overview.header", "quote.overview.profile", "quote.overview.news", "quote.overview.why_moving"
RATINGS, INSIDER = "quote.overview.analyst_ratings", "quote.overview.insider_trading"
WHY_SCRIPT_IDS = ("why-stock-moving-init-data-0", "why-stock-moving-init-data")
# The header's category links point to screener filters. The industry link's prefix became `industry_` (seen
# 2026-11-04, after the screener moved to /screener/stocks, D48); `ind_` is the form of the 2026-10 captures.
CATEGORY_BY_PREFIX = {"sec": "Sector", "ind": "Industry", "industry": "Industry", "geo": "Country",
                      "cap": "Market cap group", "exch": "Exchange"}
MASK = "__ELITE_MASKED__"
# The analyst ratings table of the page as seen on 2026-11-04 (a server-rendered island, table `styled-table-new`) adds
# the column "Implied Upside" (the price target against the price); it is not in the catalog and is not read.
RATINGS_EXTRA_COLUMNS = frozenset({"Implied Upside"})


def txt(el) -> str:
    """Visible text with a space between elements ("553.72 -6.54%", not "553.72-6.54%")."""
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip() if el is not None else ""


def dedupe(labels: list[str]) -> list[str]:
    seen: dict[str, int] = defaultdict(int)
    out = []
    for lab in labels:
        seen[lab] += 1
        out.append(lab if seen[lab] == 1 else f"{lab} ({seen[lab]})")
    return out


def is_locked(cell) -> bool:
    """Free users see a lock icon linking to /elite instead of the value."""
    return not txt(cell) and cell.select_one('a[href*="/elite"] use[href*="lock"]') is not None


def parse_quote_page(html: str, catalog: Catalog) -> dict:
    """-> {ticker, header, snapshot_section, snapshot, profile, news[], why_moving, analyst_ratings, insider_trading}
    (raw strings). The ratings and insider blocks are isolated: their ParseError is stored in the block ({"error"})
    so it fails get_analyst_ratings / get_insider only, never get_quote or get_news."""
    soup = BeautifulSoup(html, "lxml")
    why_raw = None
    for sid in WHY_SCRIPT_IDS:
        sc = soup.find("script", id=sid)
        if sc is not None and (sc.string or "").strip():
            why_raw = sc.string
            break
    for t in soup(["script", "style", "noscript", "iframe"]):
        t.decompose()
    header = parse_header(soup, catalog)
    section, snapshot = parse_snapshot(soup, catalog)
    return {
        "ticker": header["ticker"],
        "header": header,
        "snapshot_section": section,
        "snapshot": snapshot,
        "profile": parse_profile(soup) if section == STOCK else None,
        "news": parse_news(soup),
        "news_table_missing": soup.select_one("#news-table") is None,
        "why_moving": parse_why_moving(soup, why_raw, header["ticker"]),
        "analyst_ratings": isolated(parse_ratings, soup, catalog),
        "insider_trading": isolated(parse_insider, soup, catalog),
    }


def isolated(fn, soup, catalog: Catalog) -> dict:
    try:
        return fn(soup, catalog)
    except ParseError as e:
        return {"rows": [], "absent": False, "error": e.problem}


def table_rows(table, section_id: str, catalog: Catalog, ignore: frozenset[str] = frozenset()) -> list[dict]:
    """Header row must carry exactly the catalog labels (plus the named columns that are not read); every data row maps
    cell -> catalog key by header position."""
    trs = table.find_all("tr")
    header = [txt(c) for c in trs[0].find_all(["th", "td"])] if trs else []
    labels = catalog.label_map(section_id)
    if sorted(h for h in header if h not in ignore) != sorted(labels):
        raise ParseError(f"{section_id} header {header} differs from the catalog labels {list(labels)}")
    rows = []
    for tr in trs[1:]:
        tds = tr.find_all("td")
        if len(tds) != len(header):
            raise ParseError(f"{section_id} row with {len(tds)} cells, header has {len(header)}")
        rows.append({labels[h]["key"]: txt(td) for h, td in zip(header, tds) if h not in ignore})
    return rows


def parse_ratings(soup, catalog: Catalog) -> dict:
    """Analyst ratings: all rows in the page, incl. those behind the free "Show Previous Ratings" link (class hidden).
    No table = documented empty state (uncovered stocks, ETFs). Two layouts: `table.js-table-ratings` (the 2026-10
    captures) and, since 2026-11-04, the table in the island `ssr-island-analyst-ratings-*`, whose analyst cell starts
    with a badge of the firm's initial (`span.company-ticker`, not read) and which adds RATINGS_EXTRA_COLUMNS."""
    t = soup.select_one("table.js-table-ratings")
    if t is not None:
        return {"rows": table_rows(t, RATINGS, catalog), "absent": False}
    t = soup.select_one('[id^="ssr-island-analyst-ratings"] table')
    if t is None:
        return {"rows": [], "absent": True}
    for badge in t.select("span.company-ticker"):
        badge.decompose()
    return {"rows": table_rows(t, RATINGS, catalog, ignore=RATINGS_EXTRA_COLUMNS), "absent": False}


def parse_insider(soup, catalog: Catalog) -> dict:
    """Insider transactions table (header contains "Relationship"); no table on ETF pages."""
    for t in soup.select("table.body-table"):
        first = t.find("tr")
        if not t.find("table") and first is not None and "Relationship" in [txt(c) for c in first.find_all(["td", "th"])]:
            return {"rows": table_rows(t, INSIDER, catalog), "absent": False}
    return {"rows": [], "absent": True}


def parse_header(soup, catalog: Catalog) -> dict:
    h = soup.select_one(".quote-header-wrapper")
    if h is None:
        raise ParseError("quote header (.quote-header-wrapper) not found")
    h1 = h.select_one("h1")
    ticker = (h1.get("data-ticker") if h1 is not None else None) or txt(h1)
    by_label: dict[str, str | None] = {"Ticker": ticker, "Company": txt(h.select_one("a.tab-link")) or None}
    boxes, seen = [], set()
    for strong in h.select("strong.quote-price_price"):
        box = strong.find_parent(lambda t: t.name == "div" and t.find("span", class_="sr-only") is not None
                                 and "Percentage change" in t.get_text())
        if box is None or id(box) in seen:
            continue
        seen.add(id(box))
        t = txt(box)
        lab = txt(box.find(class_="sr-only"))
        if any(b[0] == lab for b in boxes):  # sticky copies repeat a box
            continue
        price = strong.get_text(strip=True)
        m_dt = re.search(re.escape(price) + r"\s+(.*?)\s+Dollar change", t)
        m_chg = re.search(r"Dollar change\s+([-+]?[\d.,]+)", t)
        m_pct = re.search(r"Percentage change\s+\(([-+]?[\d.,]+%)\)", t)
        boxes.append((lab, price, m_dt[1] if m_dt else None, m_chg[1] if m_chg else None, m_pct[1] if m_pct else None))
    if not boxes:
        raise ParseError("quote header has no price box")
    for name, box in zip(("Main", "Extended"), boxes[:2] + [(None,) * 5] * (2 - len(boxes[:2]))):
        lab, price, dtm, chg, pct = box
        by_label.update({f"{name} price label": lab, f"{name} price": price, f"{name} price date/time": dtm,
                         f"{name} change $": chg, f"{name} change %": pct})
    found = {}
    for a in h.select("a.quote-header_category"):
        m = re.search(r"[?&]f=([a-z]+)_", a.get("href", ""))
        if not m or m[1] not in CATEGORY_BY_PREFIX:
            raise ParseError(f"quote header category link with unknown filter: {a.get('href')!r}")
        found[CATEGORY_BY_PREFIX[m[1]]] = txt(a)
    for lab in CATEGORY_BY_PREFIX.values():
        by_label[lab] = found.get(lab)
    labels = catalog.label_map(HEADER)
    if set(by_label) != set(labels):
        raise ParseError(f"quote header labels differ from the catalog: {sorted(set(by_label) ^ set(labels))}")
    if not ticker or not by_label["Main price"]:
        raise ParseError("quote header without ticker or price")
    return {labels[lab]["key"]: by_label[lab] for lab in labels}


def parse_snapshot(soup, catalog: Catalog) -> tuple[str, dict]:
    tables = soup.select("table.snapshot-table2")
    tds = [td for t in tables for td in t.find_all("td")]
    if not tds or len(tds) % 2:
        raise ParseError(f"snapshot table not found or odd cell count ({len(tds)})")
    labels = dedupe([txt(tds[i]) for i in range(0, len(tds), 2)])
    values = tds[1::2]
    page = set(labels)
    section = next((sid for sid in (STOCK, ETF) if set(catalog.label_map(sid)) == page), None)
    if section is None:
        diff = min(((sid, page ^ set(catalog.label_map(sid))) for sid in (STOCK, ETF)), key=lambda x: len(x[1]))
        raise ParseError(f"snapshot labels match neither stock nor ETF catalog (closest {diff[0]}, differs: {sorted(diff[1])[:8]})")
    fields = catalog.label_map(section)
    out = {}
    for lab, cell in zip(labels, values):
        f = fields[lab]
        locked = is_locked(cell)
        if f["availability"] != "free":
            continue  # Elite-only cells are never read
        if locked:
            raise ParseError(f"snapshot cell {lab!r} ({f['key']}) is locked, catalog says free")
        out[f["key"]] = txt(cell)
    return section, out


def parse_profile(soup) -> dict | None:
    bio = soup.select_one(".quote_profile-bio")
    off = soup.select_one(".quote_profile-officers")
    first = off.find_all(recursive=False)[0] if off is not None and off.find_all(recursive=False) else None
    parts = [txt(x) for x in first.find_all(recursive=False)] if first is not None else []
    if bio is None and not parts:
        return None
    return {"company_description": txt(bio) or None, "officer_title": parts[0] if parts else None,
            "officer_name": parts[1] if len(parts) > 1 else None}


def parse_news(soup) -> list[dict]:
    """News rows. A page without the news table (seen live 2026-10-09: AACP, a SPAC) has no news: [] (owner decision
    2026-10-09); the gateway adds a `news_table_missing` note and the research department watches the share."""
    t = soup.select_one("#news-table")
    if t is None:
        return []
    rows = []
    for r in t.find_all("tr"):
        a = r.select_one("a.tab-link-news")
        if a is None:
            continue
        tds = r.find_all("td")
        src = r.select_one(".news-link-right span")
        rows.append({"news_datetime": txt(tds[0]), "news_headline": txt(a), "news_source": txt(src).strip("()") or None,
                     "news_link": a.get("href")})
    return rows


def why_moving_display(date_time: str) -> str:
    """ISO dateTime of the init data -> the text the page shows ('Oct 02, 1:30 PM'); seconds are not displayed."""
    d = dt.datetime.fromisoformat(date_time.split(".")[0])
    return f"{d:%b %d}, {d.hour % 12 or 12}:{d.minute:02d} {'PM' if d.hour >= 12 else 'AM'}"


def parse_why_moving(soup, script_text: str | None, ticker: str) -> dict | None:
    root = soup.select_one(".js-why-stock-moving-root")
    shown = re.sub(r"\s+More$", "", txt(root))
    if shown:  # rendered page: the root holds the displayed line
        m = re.match(r"^([A-Z][a-z]{2} \d{2}, \d{1,2}:\d{2} [AP]M)\s+(.*)$", shown)
        if not m:
            raise ParseError(f"why-moving line has no date/time: {shown[:60]!r}")
        return {"why_moving_datetime": m[1], "why_moving_headline": m[2]}
    if not script_text:
        return None  # documented empty state (no item for this ticker)
    try:
        item = json.loads(script_text).get("whyMoving") or {}
    except json.JSONDecodeError as e:
        raise ParseError(f"why-moving init data is not JSON: {e}") from None
    if not item:
        return None
    if item.get("ticker") not in (ticker, None) or MASK in (item.get("headline"), item.get("dateTime")):
        raise ParseError(f"why-moving item for {item.get('ticker')!r} on the {ticker} page, or masked values")
    if not item.get("headline") or not item.get("dateTime"):
        raise ParseError("why-moving item without headline or dateTime")
    return {"why_moving_datetime": why_moving_display(item["dateTime"]), "why_moving_headline": item["headline"].strip()}
