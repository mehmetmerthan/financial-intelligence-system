"""Screener result page -> total count and rows of raw display strings, in the requested column order.

Header labels are not unique ("Dividend" is column 14 and 75), so cells are mapped by position: the page header
must equal the header labels of the requested column ids, in order, or ParseError is raised.
"""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from ..errors import ParseError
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


def cell_text(td, is_ticker: bool) -> str:
    if is_ticker:  # the cell also holds the logo letter ("K KOSS"); the ticker link is clean
        a = td.select_one("a.tab-link")
        return txt(a) if a is not None else (td.get("data-boxover-ticker") or txt(td))
    return txt(td)


def parse_screener_page(html: str, expected_headers: list[str]) -> dict:
    """-> {total, rows: [[raw cell, ...] in expected_headers order]}."""
    soup = BeautifulSoup(html, "lxml")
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
