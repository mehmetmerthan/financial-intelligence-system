"""Screener toolset validation: every code checked against the catalog before any request."""
from __future__ import annotations

import pytest

from company.services.finviz.errors import ValidationError

from .conftest import ROOT


def test_list_filters_stock_view_matches_tree(make_gateway, catalog):
    gw = make_gateway()
    rows = gw.list_filters().rows
    assert len(rows) == catalog.tree["counts"]["filters_stock_view"] == 77
    assert {"name", "code_prefix", "description", "option_count"} == set(rows[0].model_dump())
    etf = gw.list_filters(applies_to="etf")
    assert all(r.code_prefix for r in etf.rows) and etf.meta.notes  # Elite-only ETF filters are reported as hidden
    tech = gw.list_filters(tab="Technical").meta.notes
    assert tech == ["Elite only, not available: After-Hours Close, After-Hours Change"]
    assert {r.code_prefix for r in gw.list_filters(tab="News").rows} == {"news_date"}


def test_list_filters_rejects_unknown_tab(make_gateway):
    with pytest.raises(ValidationError) as e:
        make_gateway().list_filters(tab="Fundamentals")
    assert "Fundamental" in e.value.suggestions


def test_describe_filter(make_gateway):
    d = make_gateway().describe_filter("cap")
    assert d.options[0].code == "cap_mega" and d.options[0].semantics["unit"] == "USD"
    assert any("custom ranges" in n for n in d.meta.notes)
    with pytest.raises(ValidationError) as e:
        make_gateway().describe_filter("capp")
    assert "cap" in e.value.suggestions


@pytest.mark.parametrize("prefix", ["ah_close", "sh_trades", "etf_aum"])
def test_describe_filter_elite_only_is_an_error(make_gateway, prefix):
    with pytest.raises(ValidationError, match="Elite only") as e:
        make_gateway().describe_filter(prefix)
    assert e.value.input == "code_prefix"


def test_find_option_exact(make_gateway):
    gw = make_gateway()
    assert gw.find_option("cap", {"operator": "<", "value": 300, "unit": "M$"}).code == "cap_microunder"
    assert gw.find_option("cap", {"operator": ">=", "value": 200, "unit": "B$"}).code == "cap_mega"
    assert gw.find_option("cap", {"operator": "between", "min": 10, "max": 200, "unit": "B$"}).code == "cap_large"
    assert gw.find_option("sec", {"label": "technology"}).code == "sec_technology"


def test_find_option_nearest_error(make_gateway):
    with pytest.raises(ValidationError) as e:
        make_gateway().find_option("cap", {"operator": "<", "value": 250, "unit": "M$"})
    assert e.value.input == "intent" and any("cap_microunder" in s for s in e.value.suggestions)


def test_find_option_list_filter_needs_label(make_gateway):
    with pytest.raises(ValidationError, match="label"):
        make_gateway().find_option("sec", {"operator": "=", "value": 1})


def test_build_screen_url(make_gateway):
    b = make_gateway().build_screen(filters=["cap_mega", "geo_usa"], signal="ta_topgainers", sort="marketcap",
                                    descending=True, columns=[1, "price", 66], tickers=["msft"])
    assert b.url == "https://finviz.com/screener?v=151&s=ta_topgainers&f=cap_mega,geo_usa&o=-marketcap&t=MSFT&c=1,65,66"


def test_build_screen_adds_ticker_column_and_defaults(make_gateway, catalog):
    gw = make_gateway()
    assert gw.build_screen(columns=[65]).url.endswith("&c=1,65")
    assert gw.build_screen().url.endswith("&c=" + ",".join(map(str, catalog.default_columns())))


@pytest.mark.parametrize("kwargs,input_name,problem", [
    ({"filters": ["cap_zzzz"]}, "filters", "unknown filter code"),
    ({"filters": ["sh_opt_restricted"]}, "filters", "Elite-only option"),
    ({"filters": ["sh_trades_o100"]}, "filters", "Elite-only"),
    ({"filters": ["cap_mega", "cap_large"]}, "filters", "two options of one filter"),
    ({"signal": "ta_topgainer"}, "signal", "unknown signal"),
    ({"sort": "marketcapp"}, "sort", "unknown sort"),
    ({"view": "111"}, "view", "151 only"),
    ({"view": "211"}, "view", "free_visual"),
    ({"view": "999"}, "view", "unknown view"),
    ({"columns": [999]}, "columns", "unknown column"),
    ({"columns": [65, 65]}, "columns", "twice"),
    ({"tickers": ["MSFT", "bad ticker!"]}, "tickers", "bad ticker"),
])
def test_build_screen_rejects(make_gateway, kwargs, input_name, problem):
    with pytest.raises(ValidationError) as e:
        make_gateway().build_screen(**kwargs)
    assert e.value.input == input_name and problem in e.value.problem


def test_unknown_code_suggests_nearest(make_gateway):
    with pytest.raises(ValidationError) as e:
        make_gateway().build_screen(filters=["cap_megaa"])
    assert "cap_mega" in e.value.suggestions


def test_required_filters_merge_and_conflict(make_gateway):
    gw = make_gateway(rules=["geo_usa"])
    assert gw.rules.merge(["cap_mega"]) == (["cap_mega", "geo_usa"], ["geo_usa"])
    assert gw.rules.merge(["geo_usa"]) == (["geo_usa"], ["geo_usa"])
    with pytest.raises(ValidationError) as e:
        gw.build_screen(filters=["geo_canada"])
    assert "mandatory" in e.value.problem and e.value.suggestions == ["geo_usa"]


@pytest.mark.parametrize("rules,problem", [(["cap_zzzz"], "unknown"), (["sh_opt_restricted"], "Elite"),
                                           (["cap_mega", "cap_large"], "two options")])
def test_required_filters_validated_at_startup(make_gateway, rules, problem):
    with pytest.raises(ValidationError, match=problem):
        make_gateway(rules=rules)


def test_default_rules_file_is_empty():
    import yaml
    assert yaml.safe_load((ROOT / "config" / "finviz_rules.yaml").read_text(encoding="utf-8")) == {"required_filters": []}


@pytest.mark.parametrize("url,problem", [
    ("https://example.com/screener?v=151&c=1", "not a finviz.com URL"),
    ("https://finviz.com/stock?t=MSFT", "not a screener URL"),
    ("https://finviz.com/screener?v=151&r=21&c=1", "unsupported parameters"),
    ("https://finviz.com/screener?f=cap_mega&c=1", "missing v=151"),
])
def test_parse_screen_url_rejects(make_gateway, url, problem):
    with pytest.raises(ValidationError, match=problem):
        make_gateway().tools.parse_screen_url(url)
