"""Finviz's screener page since 2026-10-21 (/screener/stocks; ETFs at /screener/etf): one JSON block instead of an HTML
table. The pages were captured on 2026-10-22 (owner's go; masked). Values are read by catalog/screener/page_columns.json
and shown as the page shows them; an unmapped column is refused; a ticker the stocks page lacks (SPY) comes from the
ETF screener."""
from __future__ import annotations

import json

import pytest

from company.services.finviz import FinvizGateway
from company.services.finviz.errors import ValidationError
from company.services.finviz.fetcher import mock_transport
from company.services.finviz.parsers.screener import parse_screener_page

from .conftest import ALL_COLUMNS, FIX, ROOT, Clock, FixtureSite, captured

pytestmark = pytest.mark.real_page_columns

C1_PAGE = FIX / "screener.views" / "stocks_c1_rules__raw_http__2026-10-22.html"     # the c1 rules, overview columns
DEFAULT = [0, 1, 2, 3, 4, 5, 6, 7, 65, 66, 67]


def gateway(tmp_path, pages):
    """The fixture site, with `pages` (path -> HTML) for the new screener addresses."""
    site = FixtureSite()

    def respond(url):
        for path, html in pages.items():
            if f"finviz.com{path}?" in url:
                site.calls.append(url)
                return 200, html, None
        return site(url)
    clock = Clock(captured(ALL_COLUMNS))
    gw = FinvizGateway(ROOT, data_dir=tmp_path, transport=mock_transport(respond), clock=clock, sleep=clock.sleep)
    return gw, site


def json_page(rows, screener="stocks"):
    """A page in the new layout (the block's shape as captured), with test values."""
    block = {"url": f"/screener/{screener}?v=151", "screenerType": screener, "selectedColumns": ["ticker"],
             "data": {"rows": rows, "totalCount": len(rows), "firstRow": 0, "pageSize": 20}}
    return f'<html><body><script type="application/json">{json.dumps(block)}</script></body></html>'


def test_the_new_page_gives_the_display_strings_of_the_old_one():
    c = FinvizGateway(ROOT).catalog
    html = C1_PAGE.read_text(encoding="utf-8")
    d = parse_screener_page(html, [c.columns[i]["header_label"] for i in DEFAULT], DEFAULT, c.page_columns)
    assert d["total"] == 1544 and len(d["rows"]) == 20
    assert d["rows"][0] == ["1", "AADX", "Applied Aerospace & Defense Inc", "Industrials", "Aerospace & Defense", "USA",
                            "1.82B", "-", "10.56", "-0.19%", "708"]
    assert d["rows"][1][6:] == ["29.63M", "5.38", "1.45", "0.17%", "9,201"] and d["rows"][19][0] == "20"


def test_a_screen_and_the_health_check_on_the_new_page(tmp_path):
    gw, site = gateway(tmp_path, {"/screener/stocks": C1_PAGE.read_text(encoding="utf-8")})
    r = gw.run_screen(gw.build_screen(columns=DEFAULT).url)
    row = r.to_dict()["rows"][0]
    assert r.meta.total_results == 1544 and row["ticker"] == "AADX" and row["market_cap"] == 1.82e9
    assert row["pe"] is None and row["price"] == 10.56 and row["change_pct"] == -0.19 and row["volume"] == 708
    assert "/screener/stocks?v=151&f=" in site.calls[-1]                       # the new address, no redirect
    h = gw.health()
    assert h["ok"], h["problems"]


def test_unmapped_columns_and_the_presets_that_use_them_are_refused(tmp_path):
    gw, _ = gateway(tmp_path, {})
    with pytest.raises(ValidationError, match="not available on Finviz's screener page since 2026-10-21"):
        gw.build_screen(columns=[1, 64])                                       # Rel Volume: not mapped yet
    with pytest.raises(ValidationError, match="64"):
        gw.run_preset_screen("top_gainers")
    assert {c["id"] for c in gw.list_columns().to_dict()["rows"]} == set(gw.catalog.page_columns)   # 33 columns


def test_spy_comes_from_the_etf_screener(tmp_path):
    stock = {"text": {"ticker": "OPK"}, "numbers": {"open": 1.21, "high": 1.25, "low": 1.19, "price": 1.24,
                                                   "prevClose": 1.2, "change": 3.3333, "volume": 1234567}}
    spy = {"text": {"ticker": "SPY"}, "numbers": {"open": 661.1, "high": 663.0, "low": 659.5, "price": 662.24,
                                                 "prevClose": 660.0, "change": 0.3393, "volume": 51234567}}
    gw, site = gateway(tmp_path, {"/screener/stocks": json_page([stock]), "/screener/etf": json_page([spy], "etf")})
    r = gw.price_bars(["OPK", "SPY"])
    rows = {x["ticker"]: x for x in r.to_dict()["rows"]}
    assert set(rows) == {"OPK", "SPY"} and r.missing_tickers == [] and r.failed_tickers == []
    assert rows["SPY"]["prev_close"] == 660.0 and rows["SPY"]["price"] == 662.24 and rows["OPK"]["volume"] == 1234567
    assert [u.split("?")[0] for u in site.calls] == ["https://finviz.com/screener/stocks",
                                                     "https://finviz.com/screener/etf"]
    assert r.meta.requests_used == 2
