"""Quote parser on the fixtures. Oracle: the catalog examples (raw display strings) of each sample ticker."""
from __future__ import annotations

import pytest

from company.services.finviz.errors import ParseError
from company.services.finviz.parsers.quote import ETF, STOCK, parse_quote_page

from .conftest import QUOTE_FIXTURES, RAW_MSFT, html

NEW_MSFT = "quote.overview/msft__raw_http__2026-11-04.html"     # the page as seen on 2026-11-04 (gateway, masked)
TRUNCATED = {"company_description": 100, "news_headline": 120, "news_link": 120, "why_moving_headline": 120}


def same(key: str, example, got) -> bool:
    if example is None:
        return got is None
    if key in TRUNCATED and isinstance(example, str) and example.endswith("…"):
        return got is not None and got.startswith(example[:-1])
    if key in TRUNCATED:
        return got is not None and got[:TRUNCATED[key]] == example
    return example == got


@pytest.mark.parametrize("ticker", list(QUOTE_FIXTURES))
def test_raw_values_equal_catalog_examples(catalog, ticker):
    rel, role = QUOTE_FIXTURES[ticker]
    raw = parse_quote_page(html(rel), catalog)
    assert raw["ticker"] == ticker
    assert raw["snapshot_section"] == (ETF if ticker == "SPY" else STOCK)
    blocks = [("quote.overview.header", raw["header"]), (raw["snapshot_section"], raw["snapshot"])]
    if raw["profile"]:
        blocks.append(("quote.overview.profile", raw["profile"]))
    blocks.append(("quote.overview.news", raw["news"][0]))
    bad = []
    for sid, rec in blocks:
        for f in catalog.free_fields(sid):
            if role not in f and "example" not in f:
                continue  # no example of this sample in the catalog (e.g. ETF news)
            ex = f.get(role) if role in f else f.get("example")
            if not same(f["key"], ex, rec.get(f["key"])):
                bad.append((sid, f["key"], ex, rec.get(f["key"])))
    assert not bad
    assert len(raw["news"]) == 100


@pytest.mark.parametrize("ticker", list(QUOTE_FIXTURES))
def test_why_moving_matches_catalog_or_documented_empty_state(catalog, ticker):
    rel, role = QUOTE_FIXTURES[ticker]
    raw = parse_quote_page(html(rel), catalog)
    fields = {f["key"]: f for f in catalog.free_fields("quote.overview.why_moving")}
    ex_dt = fields["why_moving_datetime"].get(role)
    if ex_dt is None:
        assert raw["why_moving"] is None
    else:
        assert raw["why_moving"]["why_moving_datetime"] == ex_dt
        assert same("why_moving_headline", fields["why_moving_headline"][role], raw["why_moving"]["why_moving_headline"])


def test_etf_has_no_profile(catalog):
    raw = parse_quote_page(html(QUOTE_FIXTURES["SPY"][0]), catalog)
    assert raw["profile"] is None and raw["header"]["market_cap_group"] is None


def test_raw_http_page_parses_every_key(catalog):
    """The live gateway reads raw HTTP pages: same blocks, why_moving only in the init-data script."""
    raw = parse_quote_page(html(RAW_MSFT), catalog)
    assert set(raw["snapshot"]) == {f["key"] for f in catalog.free_fields(STOCK)}
    assert all(raw["snapshot"][k] for k in raw["snapshot"])
    assert len(raw["news"]) == 100 and raw["news"][0]["news_datetime"].startswith("Today ")
    assert raw["profile"]["company_description"]


def test_why_moving_from_init_data_equals_displayed_line(catalog):
    rendered = parse_quote_page(html(QUOTE_FIXTURES["MSFT"][0]), catalog)["why_moving"]
    raw = parse_quote_page(html(RAW_MSFT), catalog)["why_moving"]
    assert raw == rendered


def test_unknown_snapshot_label_raises(catalog):
    page = html(QUOTE_FIXTURES["MSFT"][0]).replace(">Shs Outstand<", ">Shares Out (new)<", 1)
    with pytest.raises(ParseError, match="snapshot labels"):
        parse_quote_page(page, catalog)


def test_missing_snapshot_raises(catalog):
    page = html(QUOTE_FIXTURES["MSFT"][0]).replace("snapshot-table2", "snapshot-tableX")
    with pytest.raises(ParseError, match="snapshot table"):
        parse_quote_page(page, catalog)


def test_locked_free_cell_raises(catalog):
    lock = '<a href="/elite"><svg><use href="/x.svg#lockOutline"></use></svg></a>'
    page = html(QUOTE_FIXTURES["MSFT"][0]).replace("<b><small class=\"text-2xs\">Yes / Yes</small></b>", lock, 1)
    assert page != html(QUOTE_FIXTURES["MSFT"][0])
    with pytest.raises(ParseError, match="locked"):
        parse_quote_page(page, catalog)


def test_the_page_of_2026_11_04_parses(catalog):
    """The page as the gateway saw it on 2026-11-04: header links to /screener/stocks with `industry_`, the ratings in a
    server-rendered island with the firm's initial as a badge and an extra column, Insider Own and Trans shown as "-"."""
    raw = parse_quote_page(html(NEW_MSFT), catalog)
    assert raw["ticker"] == "MSFT" and raw["snapshot_section"] == STOCK
    assert raw["header"]["industry"] == "Software - Infrastructure" and raw["header"]["sector"] == "Technology"
    assert raw["snapshot"]["insider_own"] == "-" and raw["snapshot"]["insider_trans"] == "-"
    assert raw["snapshot"]["inst_own"] == "84.20%"
    rows = raw["analyst_ratings"]["rows"]
    assert len(rows) == 20 and not raw["analyst_ratings"]["absent"]
    assert set(rows[0]) == {f["key"] for f in catalog.free_fields("quote.overview.analyst_ratings")}
    assert rows[0] == {"rating_date": "Oct 29, 2026", "rating_action": "Downgrade",
                       "rating_analyst": "Griffin Securities", "rating_change": "Buy → Neutral",
                       "rating_price_target_change": ""}
    assert rows[1]["rating_analyst"] == "Melius" and rows[1]["rating_price_target_change"] == "$665"
    assert rows[2] == {"rating_date": "Sep 30, 2026", "rating_action": "Reiterated", "rating_analyst": "Piper Sandler",
                       "rating_change": "Overweight", "rating_price_target_change": "$550 → $610"}
    assert len(raw["insider_trading"]["rows"]) > 0


def test_a_new_ratings_column_is_refused(catalog):
    page = html(NEW_MSFT).replace(">Implied Upside</th>", ">Upside (new)</th>", 1)
    assert page != html(NEW_MSFT)
    assert "differs from the catalog" in parse_quote_page(page, catalog)["analyst_ratings"]["error"]


def test_header_reads_the_new_screener_links(catalog):
    """Since 2026-11-04 the header links to /screener/stocks and writes the industry filter `industry_` (debug page
    of the MSFT health check, rehearsal 20261105-1d98a4); the old form stays readable."""
    old = html(RAW_MSFT)
    new = (old.replace('screener?v=111&f=ind_softwareinfrastructure', 'screener/stocks?v=111&f=industry_softwareinfrastructure')
           .replace('screener?v=111&f=', 'screener/stocks?v=111&f='))
    assert new != old and "f=industry_softwareinfrastructure" in new
    assert parse_quote_page(new, catalog)["header"] == parse_quote_page(old, catalog)["header"]
    assert parse_quote_page(new, catalog)["header"]["industry"] == "Software - Infrastructure"


def test_unknown_header_filter_raises(catalog):
    page = html(RAW_MSFT).replace('f=ind_softwareinfrastructure', 'f=newprefix_softwareinfrastructure')
    with pytest.raises(ParseError, match="unknown filter"):
        parse_quote_page(page, catalog)


def test_missing_header_raises(catalog):
    page = html(QUOTE_FIXTURES["MSFT"][0]).replace("quote-header-wrapper", "quote-header-gone")
    with pytest.raises(ParseError, match="quote header"):
        parse_quote_page(page, catalog)
