"""Trade outcomes (D51), offline: exit rules on daily bars, costs, open entry, survivorship, early finals, no entry."""
from __future__ import annotations

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from company.departments.audit.bars import capture_alpaca
from company.departments.audit.exits import DayBar, Rule, first_exit
from company.departments.audit.trades import (Bucket, CostSettings, RuleSettings, TradeSettings, bucket_pct,
                                              measure_trades, round_trip_cost)
from company.services.database.tables import RunRow, TradeOutcomeRow
from tests.audit.test_measure import CAL, D, H, db, ny, prediction  # noqa: F401 (db is a fixture)
from tests.support.alpaca import FakeAlpaca, alpaca_client
from tests.support.finviz_site import ROOT

CONFIG = TradeSettings.load(ROOT / "config" / "measurement.yaml")
COSTS = CONFIG.costs
NO_COST = CostSettings(spread_by_price=[Bucket(pct=0)], slippage_by_dollar_volume=[Bucket(pct=0)])


def day(d, o, h, lo, c):
    return DayBar(D(d), o, h, lo, c)


# ---------------------------------------------------------------------------------------------- exit rules
def test_no_stop_or_target_hit_leaves_the_time_exit_to_the_caller():
    days = [day("2026-10-05", 10, 10.5, 9.5, 10.2), day("2026-10-06", 10.2, 11, 9.8, 10.9)]
    assert first_exit(10, days, Rule("r", 1, stop_pct=10, target_pct=20)) is None


def test_a_stop_or_target_inside_a_session_fills_at_its_price():
    stop = first_exit(10, [day("2026-10-05", 10, 10.4, 8.9, 9.1)], Rule("r", 5, stop_pct=10, target_pct=20))
    assert (stop.session, stop.price, stop.reason) == (D("2026-10-05"), pytest.approx(9.0), "stop")
    target = first_exit(10, [day("2026-10-05", 10, 10.4, 9.6, 10.1), day("2026-10-06", 10.1, 12.5, 10, 12)],
                        Rule("r", 5, stop_pct=10, target_pct=20))
    assert (target.session, target.price, target.reason) == (D("2026-10-06"), pytest.approx(12.0), "target")


def test_both_in_one_range_counts_as_the_stop():
    out = first_exit(10, [day("2026-10-05", 10, 12.5, 8.5, 11)], Rule("r", 5, stop_pct=10, target_pct=20))
    assert out.reason == "stop" and out.price == pytest.approx(9.0)


def test_a_gap_through_the_stop_or_target_fills_at_the_open():
    rule = Rule("r", 5, stop_pct=10, target_pct=20)
    down = first_exit(10, [day("2026-10-05", 10, 10.2, 9.5, 9.8), day("2026-10-06", 7.5, 8, 7, 7.8)], rule)
    assert (down.price, down.reason) == (7.5, "stop")
    up = first_exit(10, [day("2026-10-05", 10, 10.2, 9.5, 9.8), day("2026-10-06", 14, 15, 13, 14.5)], rule)
    assert (up.price, up.reason) == (14, "target")


def test_a_time_only_rule_never_exits_early():
    assert first_exit(10, [day("2026-10-05", 10, 20, 1, 5)], Rule("t", 5)) is None


def test_a_stop_on_closes_ignores_lows_and_opens_below_it_and_sells_at_the_close():
    rule = Rule("c", 5, stop_pct=10, target_pct=20, stop_on_close=True)
    wick = [day("2026-10-05", 10, 10.4, 8.5, 9.6), day("2026-10-06", 8.8, 9.9, 8.6, 9.5)]   # traded / opened below 9
    assert first_exit(10, wick, rule) is None
    assert first_exit(10, wick, Rule("i", 5, stop_pct=10)).reason == "stop"            # the intraday stop would sell
    out = first_exit(10, wick + [day("2026-10-07", 9.4, 9.5, 8.7, 8.8)], rule)
    assert (out.session, out.price, out.reason) == (D("2026-10-07"), 8.8, "stop")
    both = first_exit(10, [day("2026-10-05", 10, 12.5, 8.5, 8.6)], rule)                 # the target came before the close
    assert (both.price, both.reason) == (pytest.approx(12.0), "target")
    gap = first_exit(10, [day("2026-10-05", 10, 10.2, 9.5, 9.8), day("2026-10-06", 14, 15, 13, 14.5)], rule)
    assert (gap.price, gap.reason) == (14, "target")


# ---------------------------------------------------------------------------------------------- settings, costs
def test_costs_take_the_bucket_of_the_price_and_of_the_dollar_volume():
    assert bucket_pct(COSTS.spread_by_price, 7.5) == 0.30 and bucket_pct(COSTS.spread_by_price, 50) == 0.08
    assert bucket_pct(COSTS.slippage_by_dollar_volume, None) == 0.50              # unknown: the dearest bucket
    assert round_trip_cost(7.5, 3_000_000, COSTS) == pytest.approx(2 * (0.30 + 0.25) / 100)


def test_the_configured_rules_and_their_checks():
    assert CONFIG.primary_rule == "stop10_target20_5"
    assert {r.horizon for r in CONFIG.rules} <= {1, 3, 5, 10}
    with pytest.raises(ValidationError, match="primary_rule"):
        TradeSettings(primary_rule="x", rules=[RuleSettings(name="a", horizon=5)], costs=COSTS)
    with pytest.raises(ValidationError, match="ascending"):
        CostSettings(spread_by_price=[Bucket(below=5, pct=1), Bucket(below=2, pct=1), Bucket(pct=0)],
                     slippage_by_dollar_volume=[Bucket(pct=0)])


# ---------------------------------------------------------------------------------------------- the measurement pass
def settings(*rules, costs=NO_COST):
    return TradeSettings(primary_rule=rules[0].name, rules=list(rules), costs=costs)


def capture(s, rows, now, splits=None):
    """rows: {session: {ticker: (open, high, low, close[, volume])}} -> Alpaca's bars stored for `now`."""
    fake = FakeAlpaca({(t, D(d)): v for d, by in rows.items() for t, v in by.items()}, splits=splits)
    return capture_alpaca(s, CAL, now, H, alpaca_client(fake, now), 0.5)


def trades(s, ticker="KOSS", subject_type="prediction"):
    return {o.rule: o for o in s.scalars(select(TradeOutcomeRow).where(TradeOutcomeRow.ticker == ticker,
                                                                         TradeOutcomeRow.subject_type == subject_type))}


WEEK = {"2026-10-02": {"KOSS": (3.9, 4.1, 3.8, 4.0, 2_000_000), "SPY": (695.0, 697.0, 694.0, 696.0)},
        "2026-10-05": {"KOSS": (3.80, 4.00, 3.70, 4.00, 900_000), "SPY": (698.0, 701.0, 697.0, 700.0)},
        "2026-10-06": {"KOSS": (4.10, 4.50, 4.00, 4.40, 800_000), "SPY": (701.0, 708.0, 700.0, 707.0)}}


def test_a_time_exit_from_the_entry_open_after_the_cost(db):
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        now = ny("2026-10-07T08:00")
        capture(s, WEEK, now)
        counts = measure_trades(s, CAL, now, settings(RuleSettings(name="t1", horizon=1), costs=COSTS))
        o = trades(s)["t1"]
        assert (o.status, o.entry_session, o.exit_session, o.exit_at, o.exit_reason) == (
            "measured", D("2026-10-05"), D("2026-10-06"), D("2026-10-06"), "time")
        assert o.entry_open == 3.80 and o.exit_price == 4.40 and o.gross_ret == pytest.approx(4.40 / 3.80 - 1)
        assert o.cost == pytest.approx(2 * (0.50 + 0.10) / 100)          # price under $5; $8M the session before
        assert o.ret == pytest.approx(o.gross_ret - o.cost)
        assert o.spy_return == pytest.approx(707.0 / 698.0 - 1) and o.excess == pytest.approx(o.ret - o.spy_return)
        assert o.measured_at == now and o.flags == []
    assert counts["measured"] == 3 and counts["no_entry"] == 1      # the pick, the candidate, the baseline; ZZZ


def test_a_stop_ends_the_trade_early_and_it_is_final_at_once(db):
    rows = {**WEEK, "2026-10-06": {"KOSS": (3.60, 3.70, 3.30, 3.50), "SPY": (701.0, 708.0, 700.0, 707.0)}}
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        now = ny("2026-10-07T08:00")
        capture(s, rows, now)
        measure_trades(s, CAL, now, settings(RuleSettings(name="s10", horizon=5, stop_pct=10, target_pct=20)))
        o = trades(s)["s10"]
        assert (o.status, o.exit_at, o.exit_reason) == ("measured", D("2026-10-06"), "stop")
        assert o.exit_price == pytest.approx(3.42) and o.ret == pytest.approx(-0.10)
        assert o.exit_session == D("2026-10-12")                              # the time exit it did not need


def test_a_trade_waits_for_its_bars_and_is_never_changed_once_final(db):
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        now = ny("2026-10-07T08:00")
        capture(s, WEEK, now)
        rule = settings(RuleSettings(name="t3", horizon=3))
        measure_trades(s, CAL, now, rule)
        assert trades(s)["t3"].status == "pending"
        later = ny("2026-10-09T08:00")
        capture(s, {"2026-10-07": {"KOSS": (4.4, 4.6, 4.3, 4.5), "SPY": (707.0, 709.0, 705.0, 708.0)},
                    "2026-10-08": {"KOSS": (4.5, 4.8, 4.4, 4.7), "SPY": (708.0, 711.0, 707.0, 710.0)}}, later)
        measure_trades(s, CAL, later, rule)
        o = trades(s)["t3"]
        assert (o.status, o.exit_at, o.exit_price) == ("measured", D("2026-10-08"), 4.7)
        o.exit_price = 99.0                                                   # a final row is left alone
        measure_trades(s, CAL, later, rule)
        assert trades(s)["t3"].exit_price == 99.0


def test_a_name_without_bars_at_the_end_exits_at_its_last_close(db):
    """Survivorship: a delisted or halted name stays in the averages at its last close, flagged."""
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        now = ny("2026-10-09T08:00")
        spy = {"2026-10-07": {"SPY": (707.0, 709.0, 705.0, 708.0)}, "2026-10-08": {"SPY": (708.0, 711.0, 707.0, 710.0)}}
        capture(s, {**WEEK, **spy}, now)                                      # no KOSS bar on Wednesday or Thursday
        measure_trades(s, CAL, now, settings(RuleSettings(name="t3", horizon=3)))
        o = trades(s)["t3"]
        assert (o.status, o.exit_at, o.exit_price, o.exit_reason) == ("measured", D("2026-10-06"), 4.40, "last_close")
        assert "exit_at_last_close" in o.flags and "halted_days" in o.flags
        assert o.spy_return == pytest.approx(707.0 / 698.0 - 1)               # SPY to the same session


def test_no_entry_bar_means_no_trade_counted_outside_the_averages(db):
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        now = ny("2026-10-07T08:00")
        capture(s, {d: {"SPY": by["SPY"]} for d, by in WEEK.items()}, now)   # Alpaca answered without KOSS
        measure_trades(s, CAL, now, settings(RuleSettings(name="t1", horizon=1)))
        o = trades(s)["t1"]
        assert o.status == "no_entry" and o.ret is None and o.measured_at == now


def test_a_split_inside_the_window_is_adjusted_to_the_entry_basis(db):
    rows = {**WEEK, "2026-10-06": {"KOSS": (41.0, 45.0, 40.0, 44.0), "SPY": (701.0, 708.0, 700.0, 707.0)}}
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        now = ny("2026-10-07T08:00")
        capture(s, rows, now, splits=[("KOSS", "reverse_split", D("2026-10-06"), 1.0, 10.0)])
        measure_trades(s, CAL, now, settings(RuleSettings(name="s10", horizon=1, stop_pct=10, target_pct=20)))
        o = trades(s)["s10"]
        assert o.exit_reason == "time" and o.exit_price == pytest.approx(4.4) and "split_adjusted" in o.flags


def test_cohort_c1_gets_no_trade_outcomes(db):
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        s.get(RunRow, "r1").cohort_key = "55154a9d7325192f"
        now = ny("2026-10-07T08:00")
        capture(s, WEEK, now)
        assert sum(measure_trades(s, CAL, now, CONFIG).values()) == 0
        assert s.scalars(select(TradeOutcomeRow)).first() is None


def test_the_mandate_trade_plan_and_the_primary_rule_must_agree():
    """The agents read the mandate's trade plan; the scorecard uses the primary rule (D51)."""
    from company.app import trade_plan_mismatch
    from company.core.config import Mandate
    mandate = Mandate.load(ROOT / "config" / "mandate.yaml")
    assert trade_plan_mismatch(mandate, CONFIG) == ""
    assert "Trade plan: buy at the open of the first regular session after the decision; sell at a 10 % loss or at a " \
           "20 % gain from that open" in mandate.text()
    other = settings(RuleSettings(name="wide", horizon=5, stop_pct=15, target_pct=30))
    assert "differs from config/measurement.yaml primary_rule wide" in trade_plan_mismatch(mandate, other)
