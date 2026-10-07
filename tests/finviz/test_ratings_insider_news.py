"""get_analyst_ratings, get_insider (same page as get_quote) and get_news limit / since_days, on fixtures.
Oracle: the catalog examples (first row of each sample ticker)."""
from __future__ import annotations

import datetime as dt

import pytest

from company.services.finviz.errors import ParseError, ValidationError
from company.services.finviz.parsers.quote import INSIDER, RATINGS, parse_quote_page

from .conftest import QUOTE_FIXTURES, RAW_MSFT, captured, html


@pytest.mark.parametrize("ticker", ["MSFT", "TDUP", "KOSS"])
@pytest.mark.parametrize("block,section", [("analyst_ratings", RATINGS), ("insider_trading", INSIDER)])
def test_first_rows_equal_catalog_examples(catalog, ticker, block, section):
    rel, role = QUOTE_FIXTURES[ticker]
    b = parse_quote_page(html(rel), catalog)[block]
    assert "error" not in b
    ex = {f["key"]: f[role] for f in catalog.free_fields(section)}
    if all(v is None for v in ex.values()):  # documented empty state (KOSS has no ratings)
        assert b == {"rows": [], "absent": True}
    else:
        assert b["rows"][0] == ex


@pytest.mark.parametrize("ticker,ratings,insider", [("MSFT", 20, 24), ("TDUP", 20, 39), ("KOSS", 0, 1), ("SPY", 0, 0)])
def test_row_counts_include_rows_behind_show_previous(catalog, ticker, ratings, insider):
    raw = parse_quote_page(html(QUOTE_FIXTURES[ticker][0]), catalog)
    assert (len(raw["analyst_ratings"]["rows"]), len(raw["insider_trading"]["rows"])) == (ratings, insider)


def test_raw_http_page_has_the_same_blocks(catalog):
    raw = parse_quote_page(html(RAW_MSFT), catalog)
    assert len(raw["analyst_ratings"]["rows"]) == 20 and len(raw["insider_trading"]["rows"]) == 24


def test_ratings_and_insider_share_the_quote_page(make_gateway, site, catalog):
    gw = make_gateway(at=captured(QUOTE_FIXTURES["MSFT"][0]))
    q = gw.get_quote("MSFT")
    r = gw.get_analyst_ratings("MSFT")
    i = gw.get_insider("MSFT", limit=40)
    assert len(site.calls) == 1 and q.meta.requests_used == 1
    assert (r.meta.requests_used, r.meta.from_cache, i.meta.requests_used) == (0, True, 0)
    d = r.to_dict()
    expected = {k: float(catalog.field("quote.overview.snapshot", k)["example_large"]) for k in ("recom", "target_price")}
    assert len(d["analyst_ratings"]) == 20 and d["snapshot"] == expected
    first, upgrade = d["analyst_ratings"][0], d["analyst_ratings"][1]
    assert first == {"rating_date": "2026-09-30", "rating_action": "Reiterated", "rating_analyst": "Piper Sandler",
                     "rating_change_from": None, "rating_change_to": "Overweight",
                     "rating_price_target_from": 550.0, "rating_price_target_to": 610.0}
    assert (upgrade["rating_change_from"], upgrade["rating_change_to"], upgrade["rating_price_target_to"]) == ("Hold", "Buy", 575.0)
    di = i.to_dict()
    assert len(di["insider_trading"]) == 24 and set(di["snapshot"]) == {"insider_own", "insider_trans"}
    assert di["insider_trading"][0] == {"insider_name": "Hood Amy", "insider_relationship": "EVP, Chief Financial Officer",
                                        "insider_trade_date": "2026-09-14", "insider_transaction": "Sale",
                                        "insider_cost": 498.27, "insider_shares": 41674, "insider_value": 20764845,
                                        "insider_shares_total": 533624, "insider_sec_form4": "2026-09-15T18:04:00-04:00"}


def test_limits(make_gateway):
    gw = make_gateway(at=captured(QUOTE_FIXTURES["TDUP"][0]))
    assert len(gw.get_insider("TDUP").insider_trading) == 20                 # default 20
    assert len(gw.get_insider("TDUP", limit=40).insider_trading) == 39       # all rows on the page
    assert len(gw.get_analyst_ratings("TDUP", limit=5).analyst_ratings) == 5
    with pytest.raises(ValidationError, match="between 1 and 20"):
        gw.get_analyst_ratings("TDUP", limit=21)
    with pytest.raises(ValidationError, match="between 1 and 40"):
        gw.get_insider("TDUP", limit=0)


def test_empty_states(make_gateway):
    koss = make_gateway(at=captured(QUOTE_FIXTURES["KOSS"][0])).get_analyst_ratings("KOSS")
    assert koss.analyst_ratings == [] and any("no analyst ratings table" in n for n in koss.meta.notes)
    gw = make_gateway(at=captured(QUOTE_FIXTURES["SPY"][0]))
    spy = gw.get_insider("SPY")
    assert spy.insider_trading == [] and spy.snapshot.model_dump() == {"insider_own": None, "insider_trans": None}
    assert any("ETF page" in n for n in spy.meta.notes)


def test_broken_ratings_block_fails_only_its_tool(make_gateway, site, tmp_path):
    site.quote_override["MSFT"] = html(QUOTE_FIXTURES["MSFT"][0]).replace(">Price Target Change<", ">Target<", 1)
    gw = make_gateway()
    assert gw.get_quote("MSFT").header.ticker == "MSFT"          # the shared page still serves get_quote ...
    assert gw.get_insider("MSFT").insider_trading                # ... and the other block
    with pytest.raises(ParseError, match="analyst_ratings header") as e:
        gw.get_analyst_ratings("MSFT")
    assert e.value.debug_path and (tmp_path / "data" / "debug").exists()


def test_news_limit_since_days_and_why_moving(make_gateway, site):
    gw = make_gateway(at=captured(QUOTE_FIXTURES["MSFT"][0]))   # fetched 2026-10-04 17:53 ET
    default = gw.get_news("MSFT")
    assert len(default.news) == 20 and "20 of 100 headlines" in default.meta.notes[0]
    recent = gw.get_news("MSFT", limit=100, since_days=1)
    cutoff = captured(QUOTE_FIXTURES["MSFT"][0]) - dt.timedelta(days=1)
    assert recent.news and all(n.news_datetime >= cutoff for n in recent.news)
    assert len(recent.news) < 100
    tiny = gw.get_news("MSFT", limit=1, since_days=1)
    assert len(tiny.news) == 1 and tiny.why_moving is not None   # why_moving is always returned
    assert len(site.calls) == 1                                   # one page load, trimmed afterwards
    with pytest.raises(ValidationError, match="between 1 and 100"):
        gw.get_news("MSFT", limit=101)
