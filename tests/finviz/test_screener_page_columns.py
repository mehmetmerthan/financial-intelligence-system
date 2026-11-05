"""The screener page's columns, mapped from the rendered captures of 2026-10-23 (owner's go, 2 page loads; masked):
every cell the saved pages hold comes out of the page's JSON block as shown, all 111 mapped stock columns convert, the
presets run again, and the columns the page computes, codes or shows only for ETFs are refused."""
from __future__ import annotations

import sys
from urllib.parse import parse_qs, urlparse

import pytest
from bs4 import BeautifulSoup

from company.services.finviz import FinvizGateway
from company.services.finviz.errors import ParseError, ValidationError
from company.services.finviz.parsers.screener import page_block, page_cell, parse_screener_page

from .conftest import FIX, ROOT
from .test_new_screener_page import gateway

pytestmark = pytest.mark.real_page_columns

WIDE = FIX / "screener.views" / "stocks_wide_columns__2026-10-23.html"       # 113 columns; the last 17 drawn when saved
FORMATS = FIX / "screener.views" / "stocks_format_columns__2026-10-23.html"  # 13 columns, every cell drawn


def drawn(path):
    """-> {ticker: {column id: shown cell}} of the cells a saved rendered page holds."""
    soup = BeautifulSoup(path.read_text(encoding="utf-8"), "lxml")
    ids = [int(x) for x in parse_qs(urlparse(page_block(soup)["url"]).query)["c"][0].split(",")]
    heads = sorted(soup.select("[role=columnheader]"), key=lambda h: int(h["aria-colindex"]))
    assert len(heads) == len(ids)
    column = {h["aria-colindex"]: cid for h, cid in zip(heads, ids)}
    cells = {}
    for r in soup.select("[role=row]"):
        row = {column[c["aria-colindex"]]: c.get_text(" ", strip=True) for c in r.select("[role=gridcell]")}
        if row:
            cells[row[1]] = row
    return ids, cells


@pytest.mark.parametrize("path, expected", [(WIDE, 320), (FORMATS, 220)])          # 16 x 20 and 11 x 20 cells
def test_every_cell_the_saved_page_holds_comes_out_as_shown(path, expected):
    c = FinvizGateway(ROOT).catalog
    ids, cells = drawn(path)
    mapped = [i for i in ids if i in c.page_columns]
    rows = parse_screener_page(path.read_text(encoding="utf-8"), [], mapped, c.page_columns)["rows"]
    got = {row[mapped.index(1)]: dict(zip(mapped, row)) for row in rows}
    pairs = [(got[t][cid], text or "-") for t, shown in cells.items() for cid, text in shown.items()
             if cid in c.page_columns]
    assert [a for a, b in pairs if a != b] == [] and len(pairs) == expected


def test_the_page_rounds_and_writes_values_as_the_rendered_pages_show():
    assert page_cell(3.245, "decimal2") == "3.24" and page_cell(6.739999999999999, "decimal2") == "6.74"   # half to even
    assert page_cell(64525, "millions_mb2") == "64.53B" and page_cell(16095, "millions_mb2") == "16.10B"  # away from 0
    assert page_cell(5081985.5, "millions_mb2") == "5081.99B" and page_cell(-0.85, "millions_mb2") == "-0.85M"
    assert page_cell(-0.003067704975956431, "percent2") == "-0.00%"
    assert page_cell("2026-11-02T16:30:00", "earnings_mon_d_slash") == "Nov 02/a"
    assert page_cell("2026-10-30T08:30:00", "earnings_mon_d_slash") == "Oct 30/b"
    assert page_cell("2026-10-30T00:00:00", "earnings_mon_d_slash") == "Oct 30"                # no time: no session
    assert page_cell("1980-12-12", "date_mdy") == "12/12/1980"
    assert page_cell("/news/402536/x", "finviz_url") == "https://finviz.com/news/402536/x"
    with pytest.raises(ParseError, match="not a string"):
        page_cell(20261030, "date_mdy")


def test_all_mapped_columns_convert_and_the_presets_run_again(tmp_path):
    rules = tmp_path / "rules.yaml"            # columns, not the universe (test_universe_rules.py): no price floor
    rules.write_text("required_filters: [cap_smallunder]\nrow_bounds: {market_cap: {min: 50000000}}\n",
                     encoding="utf-8")
    gw, _ = gateway(tmp_path, {"/screener/stocks": WIDE.read_text(encoding="utf-8")}, rules)
    ids = sorted(gw.catalog.page_columns)
    rows = {r["ticker"]: r for r in gw.run_screen(gw.build_screen(columns=ids).url).to_dict()["rows"]}
    assert len(ids) == 111 and len(rows) == 20
    b = rows["BBAI"]
    assert (b["market_cap"], b["income"], b["enterprise_value"]) == (1.02e9, -85.82e6, 723.09e6)
    assert (b["earnings_date"], b["earnings_timing"], b["ipo_date"]) == ("2026-10-27", "after_close", "2021-04-05")
    assert b["news_url"].startswith("https://finviz.com/news/402536/") and b["optionable"] is True
    assert rows["AAPL"]["market_cap"] == 5081.99e9 and rows["AAPL"]["dividend_ex_date"] == "2026-08-10"
    assert len(gw.run_preset_screen("top_gainers").to_dict()["rows"]) == 20       # Rel Volume (64) is mapped


def test_computed_coded_and_etf_only_columns_are_refused(tmp_path):
    gw, _ = gateway(tmp_path, {})
    with pytest.raises(ValidationError, match=r"columns \[109\] are ETF-only"):
        gw.build_screen(columns=[1, 109])                                           # AUM
    with pytest.raises(ValidationError, match=r"computes or codes their values \(\[134, 153\]\)"):
        gw.build_screen(columns=[1, 134, 153])                                      # 52W Range, Candlestick
    listed = {c["id"] for c in gw.list_columns().to_dict()["rows"]}
    assert listed == set(gw.catalog.page_columns) and len(listed) == 111 and 64 in listed


def test_a_rendered_screener_page_keeps_the_columns_its_headers_show():
    sys.path.insert(0, str(ROOT / "scripts" / "mapping"))
    import mask_hidden_data as M
    soup = BeautifulSoup('<div role="columnheader" data-column-id="ticker"></div>'
                         '<div role="columnheader" data-column-id="relativeVolume"></div>', "lxml")
    data = {"url": "/screener/stocks?v=151&c=1,64", "data": {"rows": []}}
    assert M.screener_shown_keys(data, soup) == {"ticker", "relativeVolume"}
    assert M.screener_shown_keys({"url": "/screener/stocks?v=111", "selectedColumns": ["price"]}) == {"price", "ticker"}
