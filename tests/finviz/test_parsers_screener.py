"""Screener parser. Oracle: catalog/screener/columns.json examples (MSFT, TDUP, KOSS, SPY) of all 130 columns."""
from __future__ import annotations

import pytest

from company.services.finviz.errors import ParseError
from company.services.finviz.parsers.screener import parse_screener_page

from .conftest import ALL_COLUMNS, ALL_COLUMNS_ORDER, html, subset_page


def headers(catalog, ids):
    return [catalog.columns[i]["header_label"] for i in ids]


def test_all_130_columns_equal_catalog_examples(catalog):
    data = parse_screener_page(html(ALL_COLUMNS), headers(catalog, ALL_COLUMNS_ORDER))
    assert data["total"] == 4 and len(data["rows"]) == 4
    t = ALL_COLUMNS_ORDER.index(1)
    bad = []
    for cells in data["rows"]:
        ticker = cells[t]
        for cid, cell in zip(ALL_COLUMNS_ORDER, cells):
            ex = catalog.columns[cid]["examples"].get(ticker)
            if ex != cell and not (cid in (136, 137, 150) and ex and cell.startswith(ex[:40])):
                bad.append((cid, ticker, ex, cell))
    assert not bad


def test_ticker_cell_drops_logo_letter(catalog):
    data = parse_screener_page(subset_page([1, 65]), headers(catalog, [1, 65]))
    assert [r[0] for r in data["rows"]] == ["KOSS", "MSFT", "SPY", "TDUP"]


def test_default_custom_view_fixture(catalog):
    shown = [0, 1, 2, 3, 4, 5, 6, 7, 67, 65, 66]  # Finviz's default custom view shows Volume before Price
    assert sorted(shown) == catalog.default_columns()
    data = parse_screener_page(html("screener.views/v151_samples__2026-10-05.html"), headers(catalog, shown))
    assert data["total"] == 4 and {r[1] for r in data["rows"]} == {"MSFT", "TDUP", "KOSS", "SPY"}


def test_raw_http_screener_page(catalog):
    v111 = ["No.", "Ticker", "Company", "Sector", "Industry", "Country", "Market Cap", "P/E", "Price", "Change %", "Volume"]
    data = parse_screener_page(html("screener.views/v111_default__raw_http__2026-10-05.html"), v111)
    assert data["total"] == 11702 and len(data["rows"]) == 20 and data["rows"][0][1] == "A"


def test_header_mismatch_raises(catalog):
    with pytest.raises(ParseError, match="header"):
        parse_screener_page(subset_page([1, 65, 66]), headers(catalog, [1, 66, 65]))


def test_duplicate_header_labels_are_mapped_by_position(catalog):
    assert catalog.columns[14]["header_label"] == catalog.columns[75]["header_label"] == "Dividend"
    data = parse_screener_page(subset_page([1, 14, 75], ["MSFT"]), headers(catalog, [1, 14, 75]))
    assert data["rows"] == [["MSFT", catalog.columns[14]["examples"]["MSFT"], catalog.columns[75]["examples"]["MSFT"]]]


def test_missing_total_raises(catalog):
    page = subset_page([1, 65]).replace("screener-total", "screener-gone").replace("Total", "Tot")
    with pytest.raises(ParseError, match="total"):
        parse_screener_page(page, headers(catalog, [1, 65]))


def test_zero_results_without_table():
    page = '<html><body><div id="screener-total">0 Total</div></body></html>'
    assert parse_screener_page(page, ["Ticker"]) == {"total": 0, "rows": []}
