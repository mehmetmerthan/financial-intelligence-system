"""Finviz's insider page `/insidertrading` (section insider.latest): the latest Form 4 transactions across all tickers,
200 rows, newest first. Read by code only (the insider book, D63), never offered to an agent as a tool.

The ticker cell starts with a logo badge (`span.company-ticker`, "N NTRA"), dropped before reading (the capability's
service trap). The header must carry exactly the catalog's labels (catalog/sections/insider.latest.json)."""
from __future__ import annotations

from bs4 import BeautifulSoup

from ..catalog import Catalog
from ..errors import ParseError
from .quote import table_rows, txt

INSIDER_MARKET = "insider.latest"


def parse_insider_page(html: str, catalog: Catalog) -> dict:
    """-> {"rows": [raw cells by catalog key]}; ParseError when the table is not there."""
    soup = BeautifulSoup(html, "lxml")
    for t in soup.select("table"):
        first = t.find("tr")
        if first is None or t.find("table"):
            continue
        heads = [txt(c) for c in first.find_all(["td", "th"])]
        if "Owner" in heads and "SEC Form 4" in heads:
            for badge in t.select("span.company-ticker"):
                badge.decompose()
            return {"rows": table_rows(t, INSIDER_MARKET, catalog)}
    raise ParseError("insider page: no table with the Owner and SEC Form 4 columns")
