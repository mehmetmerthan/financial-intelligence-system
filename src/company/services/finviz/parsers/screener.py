"""Screener result page -> total count and rows of raw display strings, in the requested column order.

Since 2026-10-21 Finviz serves the screener at /screener/stocks (and ETFs at /screener/etf): the page draws its table
in the browser from one JSON block (data/rows/i/text|numbers/<key>, data/totalCount, data/firstRow). Each requested
column is read from its key and formatted as the page shows it (catalog/screener/page_columns.json, verified on the
rendered pages of 2026-10-22 and 2026-10-23), so the rows are the same display strings as before; a column without a
mapping is a ParseError. The old page (an HTML table with "#1 / N Total", kept in the fixtures) is still read: header labels are
not unique ("Dividend" is column 14 and 75), so cells are mapped by position: the page header must equal the header
labels of the requested column ids, in order, or ParseError is raised.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

from bs4 import BeautifulSoup

from ..errors import ParseError
from ..fetcher import DEFAULT_BASE_URL
from .quote import txt

TOTAL_RE = re.compile(r"#(\d+) / (\d+) Total")


def parse_total(soup) -> int:
    el = soup.select_one("#screener-total")
    text = txt(el) if el is not None else ""
    m = TOTAL_RE.search(text)
    if m:
        return int(m[2])
    if re.search(r"\b0 Total\b", text or soup.get_text(" ")):
        return 0
    raise ParseError("screener total ('#1 / N Total') not found")


def _fixed(x: float, decimals: int, rounding: str = ROUND_HALF_EVEN) -> str:
    """The page rounds the printed number (its shortest decimal form): a plain number half to even (3.245 -> "3.24"),
    a number shown with K/M/B/T half away from zero (64.525 -> "64.53B"); seen on the rendered pages of 2026-10-23."""
    return format(Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-decimals), rounding=rounding), "f")


def _suffix(x: float) -> str:
    for cut, s in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(x) >= cut:
            return _fixed(x / cut, 2, ROUND_HALF_UP) + s
    return _fixed(x, 2, ROUND_HALF_UP)


def _millions_mb(x: float) -> str:
    """Market Cap, Income, Enterprise Value: M below 1,000 million, B above, never K or T ("5103.93B", "-0.85M")."""
    return _fixed(x / 1000, 2, ROUND_HALF_UP) + "B" if abs(x) >= 1000 else _fixed(x, 2, ROUND_HALF_UP) + "M"


def _earnings(v: str) -> str:
    """'2026-11-02T16:30:00' -> 'Nov 02/a' (from 16:00), '...T08:30:00' -> '/b' (before 09:30); the date alone at 00:00,
    during the session or without a time. Only 08:30 and 16:30 were seen (2026-10-23)."""
    t = dt.datetime.fromisoformat(v)
    day = t.strftime("%b %d")
    if "T" not in v or dt.time(0) == t.time() or dt.time(9, 30) <= t.time() < dt.time(16):
        return day
    return f"{day}/{'a' if t.time() >= dt.time(16) else 'b'}"


# the formats the page shows its values in (catalog/screener/page_columns.json "formats")
PAGE_FORMATS = {
    "text": lambda v: str(v),
    "decimal2": lambda v: _fixed(v, 2),
    "percent2": lambda v: _fixed(v, 2) + "%",
    "integer_commas": lambda v: f"{int(_fixed(v, 0)):,}",
    "integer": lambda v: _fixed(v, 0),
    "suffix2_millions": lambda v: _suffix(v * 1e6),
    "suffix2_units": lambda v: _suffix(v),
    "millions_mb2": _millions_mb,
    "date_mdy": lambda v: dt.date.fromisoformat(v[:10]).strftime("%m/%d/%Y"),
    "earnings_mon_d_slash": _earnings,
    "finviz_url": lambda v: DEFAULT_BASE_URL + v if v.startswith("/") else v,       # the page shows Finviz links whole
}
STRING_FORMATS = ("date_mdy", "earnings_mon_d_slash", "finviz_url")


def page_block(soup) -> dict | None:
    """The new page's JSON block (it holds data/rows), or None for the old page."""
    for sc in soup.find_all("script", type="application/json"):
        text = sc.string or ""
        if '"totalCount"' in text:
            try:
                block = json.loads(text)
            except ValueError as e:
                raise ParseError(f"screener JSON block unreadable: {e}") from None
            if isinstance(block.get("data"), dict) and isinstance(block["data"].get("rows"), list):
                return block
    return None


def page_cell(value, fmt: str) -> str:
    if value is None or value == "":
        return "-"
    if fmt in STRING_FORMATS:
        if not isinstance(value, str):
            raise ParseError(f"screener value {value!r} is not a string (format {fmt})")
    elif fmt != "text" and (not isinstance(value, (int, float)) or isinstance(value, bool)):
        raise ParseError(f"screener value {value!r} is not a number (format {fmt})")
    try:
        return PAGE_FORMATS[fmt](value)
    except ValueError as e:
        raise ParseError(f"screener value {value!r} does not fit format {fmt}: {e}") from None


def parse_page_block(block: dict, ids: list[int], columns_map: dict[int, dict]) -> dict:
    """The new page: -> {total, rows: [[display string, ...] in ids order]}."""
    data = block["data"]
    if not isinstance(data.get("totalCount"), int):
        raise ParseError("screener totalCount not found in the page's JSON block")
    missing = [i for i in ids if i not in columns_map]
    if missing:
        raise ParseError(f"screener columns {missing} are not mapped on Finviz's screener page since 2026-10-21 "
                         "(catalog/screener/page_columns.json)")
    first = int(data.get("firstRow") or 0)
    rows = []
    for n, r in enumerate(data["rows"]):
        cells = []
        for cid in ids:
            m = columns_map[cid]
            if m["format"] == "row_number":
                cells.append(str(first + n + 1))
                continue
            cells.append(page_cell((r.get(m["part"]) or {}).get(m["key"]), m["format"]))
        rows.append(cells)
    return {"total": data["totalCount"], "rows": rows}


def cell_text(td, is_ticker: bool) -> str:
    if is_ticker:  # the cell also holds the logo letter ("K KOSS"); the ticker link is clean
        a = td.select_one("a.tab-link")
        return txt(a) if a is not None else (td.get("data-boxover-ticker") or txt(td))
    return txt(td)


def parse_screener_page(html: str, expected_headers: list[str], ids: list[int] | None = None,
                        columns_map: dict[int, dict] | None = None) -> dict:
    """-> {total, rows: [[raw cell, ...] in expected_headers order]}."""
    soup = BeautifulSoup(html, "lxml")
    block = page_block(soup)
    if block is not None:
        if ids is None or columns_map is None:
            raise ParseError("the screener page since 2026-10-21 needs the column ids and their map")
        return parse_page_block(block, ids, columns_map)
    total = parse_total(soup)
    table = soup.select_one("table.screener_table")
    if table is None:
        if total == 0:
            return {"total": 0, "rows": []}
        raise ParseError(f"screener table not found (total {total})")
    trs = table.find_all("tr")
    header = [txt(c) for c in trs[0].find_all(["th", "td"])] if trs else []
    if header != expected_headers:
        raise ParseError(f"screener header {header} differs from the requested columns {expected_headers}")
    rows = []
    for tr in trs[1:]:
        tds = tr.find_all("td")
        if len(tds) != len(header):
            raise ParseError(f"screener row with {len(tds)} cells, header has {len(header)}")
        rows.append([cell_text(td, h == "Ticker") for td, h in zip(tds, header)])
    return {"total": total, "rows": rows}
