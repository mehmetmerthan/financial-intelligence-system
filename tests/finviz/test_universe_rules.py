"""The firm's universe (owner decision 2026-10-10, docs/decisions/0002 D43): config/finviz_rules.yaml holds the
mandatory filters and the market-cap floor, config/mandate.yaml states the same universe in plain words, and every
executed screen applies both. Offline: the fixture site ignores Finviz filters, so only the row bound filters rows."""
from __future__ import annotations

import json

import pytest
import yaml

from company.core.config import Mandate
from company.services.finviz import FinvizGateway
from company.services.finviz.catalog import Catalog
from company.services.finviz.errors import ValidationError
from company.services.finviz.fetcher import mock_transport
from company.services.finviz.rules import Rules
from tests.support.finviz_site import QUOTE_FIXTURES, ROOT, Clock, FixtureSite, captured

RULES = ROOT / "config" / "finviz_rules.yaml"
UNIVERSE = ["cap_smallunder", "sh_price_o5", "sh_avgvol_o200", "industry_stocksexshell"]
CATALOG = Catalog(ROOT)


def real_gateway(tmp_path) -> FinvizGateway:
    clock = Clock(captured(QUOTE_FIXTURES["MSFT"][0]))
    return FinvizGateway(ROOT, data_dir=tmp_path / "data", transport=mock_transport(FixtureSite()), clock=clock,
                         sleep=clock.sleep)


def test_the_rules_file_holds_the_owners_universe():
    assert yaml.safe_load(RULES.read_text(encoding="utf-8")) == {
        "required_filters": UNIVERSE, "row_bounds": {"market_cap": {"min": 50000000}, "prev_close": {"min": 5.0}},
        "required_columns": ["news_time"]}
    rules = Rules(CATALOG, RULES)                                     # free catalog options only, else it raises
    assert rules.required == UNIVERSE and rules.describe_bounds() == "market_cap >= 50,000,000, prev_close >= 5"


def test_the_mandate_states_the_same_universe_in_plain_words():
    text = Mandate.load(ROOT / "config" / "mandate.yaml").text()
    for words in ("between $50 million and $2 billion", "price over $5 (also at the last close)", "over 200,000 shares",
                  "no ETFs, funds or shell companies"):
        assert words in text, words


def test_every_screen_gets_the_mandatory_filters_and_the_market_cap_floor(tmp_path):
    gw = real_gateway(tmp_path)
    assert any("market_cap >= 50,000,000" in n for n in gw.build_screen(filters=["geo_usa"]).meta.notes)
    r = gw.run_screen(gw.build_screen(filters=["geo_usa"], columns=[1, 65]).url, caller="test")
    url = r.meta.source_urls[0]
    assert r.meta.mandatory_filters_applied == UNIVERSE and all(code in url for code in UNIVERSE)
    assert url.endswith("c=1,65,6,81,135")                              # the bounds' and News Time are added
    # KOSS ($36.5M) is under the market-cap floor, TDUP closed under the $5 floor (D57) and SPY has no market cap;
    # MSFT stays only because the fixture site ignores cap_smallunder, which Finviz applies live
    assert [row["ticker"] for row in r.rows] == ["MSFT"] and r.total == 4
    assert (r.meta.rows_loaded, r.meta.rows_dropped, r.meta.rows_dropped_empty) == (4, 3, 1)
    assert any("3 of 4 loaded rows dropped (1 without a value)" in n for n in r.meta.notes)
    log = json.loads((tmp_path / "data" / "screen_log.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert log["returned_tickers"] == ["MSFT"] and log["mandatory_filters_applied"] == UNIVERSE


def test_presets_run_inside_the_universe_and_one_preset_always_conflicts(tmp_path):
    gw = real_gateway(tmp_path)
    r = gw.run_preset_screen("top_gainers")
    assert r.meta.mandatory_filters_applied == UNIVERSE and all(c in r.meta.source_urls[0] for c in UNIVERSE)
    assert {row.ticker for row in r.rows} == {"MSFT"}
    assert (r.meta.rows_loaded, r.meta.rows_dropped, r.meta.rows_dropped_empty) == (4, 3, 1)
    with pytest.raises(ValidationError, match="mandatory filter cap_smallunder"):
        gw.run_preset_screen("large_cap_gainers")                      # its own cap_largeover is outside the universe


@pytest.mark.parametrize("code", ["cap_micro", "sh_price_o10", "sh_avgvol_o500", "industry_biotechnology"])
def test_a_screen_cannot_change_a_mandatory_filter_even_to_narrow_it(tmp_path, code):
    with pytest.raises(ValidationError, match="mandatory"):
        real_gateway(tmp_path).build_screen(filters=[code])


def test_tracked_tickers_and_the_health_check_are_not_limited_by_the_universe(tmp_path):
    gw = real_gateway(tmp_path)
    bars = gw.price_bars(["KOSS", "TDUP", "SPY"])                      # under a floor / no market cap: still tracked
    assert sorted(b.ticker for b in bars.rows) == ["KOSS", "SPY", "TDUP"] and not bars.missing_tickers
    health = gw.health()                                               # its screen sets no conflicting filter
    assert health["checked"]["screen_rows"] == 1, health["problems"]


def test_bounds_keep_rows_inside_and_drop_rows_without_a_value(tmp_path):
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump({"required_filters": [], "row_bounds": {"price": {"min": 1, "max": 5}}}),
                    encoding="utf-8")
    rules = Rules(CATALOG, path)
    kept, counts, (note,) = rules.apply_bounds([{"price": 0.5}, {"price": 1}, {"price": 5}, {"price": 5.01},
                                                {"price": None}])
    assert kept == [{"price": 1}, {"price": 5}] and "3 of 5 loaded rows dropped (1 without a value)" in note
    assert counts == {"rows_loaded": 5, "rows_dropped": 3, "rows_dropped_empty": 1}
    rules_without_bounds = Rules(CATALOG, tmp_path / "missing.yaml")
    assert rules_without_bounds.apply_bounds([{"price": None}]) == (
        [{"price": None}], {"rows_loaded": 1, "rows_dropped": 0, "rows_dropped_empty": 0}, [])
    assert rules.with_bound_columns(["1", "65"]) == ["1", "65"] and rules.with_bound_columns([1]) == [1, 65]


@pytest.mark.parametrize("bounds,problem", [
    ({"market_capp": {"min": 1}}, "not a numeric screener column"), ({"ticker": {"min": 1}}, "not a numeric"),
    ({"market_cap": {}}, "min and/or max"), ({"market_cap": {"low": 1}}, "min and/or max"),
    ({"market_cap": {"min": "50M"}}, "min and/or max"), ({"market_cap": {"min": 5, "max": 1}}, "min above max")])
def test_row_bounds_are_validated_at_startup(tmp_path, bounds, problem):
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump({"required_filters": [], "row_bounds": bounds}), encoding="utf-8")
    with pytest.raises(ValidationError, match=problem):
        Rules(CATALOG, path)


def test_presets_that_conflict_with_the_rules_are_never_offered():
    from company.services.finviz.tool_specs import input_schema, role_blocks, tool_description, tool_definitions
    rules, blocks = Rules(CATALOG, RULES), role_blocks(ROOT)
    for r in (None, rules):
        text = tool_description(CATALOG, "run_preset_screen", blocks, r)
        enum = input_schema(CATALOG, "run_preset_screen", r)["properties"]["name"]["enum"]
        offered = r is None
        assert ("large_cap_gainers" in text) == offered and ("large_cap_gainers" in enum) == offered
        assert "top_gainers" in text and "top_gainers" in enum and "earnings_before_open" in enum
    (tool,) = tool_definitions(CATALOG, ROOT, ["run_preset_screen"], rules)
    assert "large_cap_gainers" not in str(tool) and len(tool["input_schema"]["properties"]["name"]["enum"]) == 16


def test_build_screen_lists_the_sort_codes():
    from company.services.finviz.tool_specs import role_blocks, tool_description
    text = tool_description(CATALOG, "build_screen", role_blocks(ROOT))
    for part in ("relativevolume = Relative Volume", "news_date = Latest News", "earningsdate = Earnings Date",
                 "change = Change"):
        assert part in text, part
