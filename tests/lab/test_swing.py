"""The short-term strategies (D65), offline: the RSI, the fade's short trade with its stop and borrow, the pullback's
exit at the 5-session average and its one-position rule, the ETF strategy, the pass test, the live data's storage
through a fake client, and the command on constructed databases (test values)."""
from __future__ import annotations

import datetime as dt

import pytest

from company.core.config import Paths
from company.departments.audit.trades import TradeSettings, round_trip_cost
from company.lab.commands import swing_command, swing_data_command
from company.lab.data import connect
from company.lab.swing import (BORROW_PER_YEAR, ETF_DIP, FADE, PULLBACK, SCHEMA, SwingTrade, rsi2, run_etfs,
                               run_small_caps, store_swing_data, verdict)
from company.services.prices.alpaca import Asset, Bar, BarsResult
from tests.support.finviz_site import ROOT

COSTS = TradeSettings.load(ROOT / "config" / "measurement.yaml").costs
DAY0 = dt.date(2025, 1, 1)


def sessions(n, start=DAY0):
    return [start + dt.timedelta(days=i) for i in range(n)]


def put(conn, symbol, days, bars, table="bars"):
    conn.executemany(f"INSERT INTO {table} VALUES (?, ?, ?, ?, ?, ?, ?)",
                     [(symbol, d.isoformat(), *b) for d, b in zip(days, bars)])
    conn.commit()


def flat(n, price=10.0, volume=300_000):
    return [(price, price, price, price, volume)] * n


def test_rsi2_is_wilders_two_session_rsi():
    assert rsi2([10, 11]) == [None, None]
    got = rsi2([10, 11, 10, 9])
    assert got[:2] == [None, None] and got[2] == pytest.approx(50.0) and got[3] == pytest.approx(25.0)
    assert rsi2([1, 2, 3, 4])[3] == 100.0 and rsi2([5, 5, 5])[2] == 50.0


def fade_db(tmp_path):
    days = sessions(40)
    conn = connect(tmp_path / "lab.db")
    put(conn, "SPY", days, flat(40, 500.0, 1e8))
    # GAPA: 25 quiet sessions at $10, a 25 % gap that fades, then drifts down
    gapa = flat(25) + [(12.5, 13.0, 10.5, 11.0, 2_000_000)] + [(c + 0.2, c + 0.4, c - 0.2, c, 900_000)
                                                                for c in (10.8, 10.5, 10.0, 9.5, 9.0)] + flat(9, 9.0)
    # GAPB: a 25 % gap, then the next session opens above the 20 % stop
    gapb = flat(25) + [(12.5, 13.0, 12.0, 12.8, 2_000_000), (15.5, 16.0, 15.0, 15.2, 2_000_000)] + flat(13, 15.0)
    put(conn, "GAPA", days, gapa)
    put(conn, "GAPB", days, gapb)
    return conn, days


def test_the_fade_sells_the_gap_short_at_its_open_with_a_stop_and_a_borrow(tmp_path):
    conn, days = fade_db(tmp_path)
    out = run_small_caps(conn, COSTS, 5.0, (FADE,))
    by = {(t.symbol, t.setup, t.rule): t for t in out.trades}
    cost = round_trip_cost(12.5, 10.0 * 300_000, COSTS)          # the previous session's dollar volume
    same_day = by[("GAPA", "fade_gap10", "s_time0")]
    assert same_day.entry == days[25] and same_day.exit_at == days[25] and same_day.side == "short"
    assert same_day.gross == pytest.approx(1 - 11.0 / 12.5) and same_day.borrow == 0
    assert same_day.net == pytest.approx(1 - 11.0 / 12.5 - cost) and same_day.gap == pytest.approx(0.25)
    held = by[("GAPA", "fade_gap10", "s_stop20_5")]              # no stop: the close 5 sessions later
    assert held.exit_at == days[30] and held.exit_reason == "time" and held.gross == pytest.approx(1 - 9.0 / 12.5)
    assert held.borrow == pytest.approx(5 * BORROW_PER_YEAR / 360)
    assert ("GAPA", "fade_gap20", "s_stop20_5") in by                # a 25 % gap is in both setups
    stopped = by[("GAPB", "fade_gap10", "s_stop20_5")]           # opens above the stop: filled at that open
    assert stopped.exit_at == days[26] and stopped.exit_reason == "stop"
    assert stopped.gross == pytest.approx(1 - 15.5 / 12.5)
    assert by[("GAPB", "fade_gap10", "s_time5")].exit_reason == "time"
    assert out.counts["fade_gap10:traded"] == 2


def test_a_stop_touched_inside_the_entry_session_fills_at_the_stop(tmp_path):
    days = sessions(40)
    conn = connect(tmp_path / "lab.db")
    put(conn, "SPY", days, flat(40, 500.0, 1e8))
    put(conn, "RUNR", days, flat(25) + [(11.0, 14.0, 10.8, 13.5, 3_000_000)] + flat(14, 13.0))
    out = run_small_caps(conn, COSTS, 5.0, (FADE,))
    t = next(t for t in out.trades if t.rule == "s_stop20_5")
    assert t.exit_at == days[25] and t.exit_reason == "stop" and t.gross == pytest.approx(-0.20)


def test_small_caps_outside_the_universe_are_not_traded(tmp_path):
    days = sessions(40)
    conn = connect(tmp_path / "lab.db")
    put(conn, "SPY", days, flat(40, 500.0, 1e8))
    put(conn, "THIN", days, flat(25, 10.0, 50_000) + [(12.5, 13.0, 10.5, 11.0, 2e6)] + flat(14, 11.0, 50_000))
    put(conn, "BIGG", days, flat(25, 100.0, 2e6) + [(125.0, 130.0, 105.0, 110.0, 9e6)] + flat(14, 110.0, 2e6))
    put(conn, "LOWP", days, flat(25, 4.0, 1e6) + [(5.0, 5.2, 4.2, 4.4, 9e6)] + flat(14, 4.4, 1e6))
    assert run_small_caps(conn, COSTS, 5.0, (FADE,)).trades == []


def pullback_series(n_up=110):
    closes = [20 + 0.1 * i for i in range(n_up)]
    top = closes[-1]
    closes += [top - 1.0, top - 2.0, top + 0.5, top + 0.6] + [top + 0.6] * 10
    return [(c, c + 0.1, c - 0.1, c, 400_000) for c in closes]


def test_the_pullback_buys_the_next_open_and_sells_above_the_five_session_average(tmp_path):
    bars = pullback_series()
    days = sessions(len(bars))
    conn = connect(tmp_path / "lab.db")
    put(conn, "SPY", days, flat(len(bars), 500.0, 1e8))
    put(conn, "TRND", days, bars)
    out = run_small_caps(conn, COSTS, 5.0, (PULLBACK,))
    primary = [t for t in out.trades if t.rule == "l_sma5_5"]
    assert len(primary) == 1                                     # the second down day falls inside the trade: busy
    t = primary[0]
    assert t.signal == days[110] and t.entry == days[111] and t.entry_price == pytest.approx(bars[111][0])
    assert t.exit_at == days[112] and t.exit_reason == "signal" and t.side == "long" and t.borrow == 0
    cost = round_trip_cost(bars[111][0], bars[110][3] * 400_000, COSTS)
    assert t.net == pytest.approx(bars[112][3] / bars[111][0] - 1 - cost)
    assert out.counts["pullback_rsi2:busy"] == 1


def test_the_etf_strategy_reads_etf_bars(tmp_path):
    closes = [300 + 0.5 * i for i in range(210)]
    top = closes[-1]
    closes += [top - 5, top - 10, top + 2] + [top + 2] * 12
    bars = [(c, c + 1, c - 1, c, 5e7) for c in closes]
    days = sessions(len(bars))
    conn = connect(tmp_path / "lab.db")
    for statement in SCHEMA:
        conn.execute(statement)
    put(conn, "SPY", days, bars, table="etf_bars")
    out = run_etfs(conn, COSTS)
    t = next(t for t in out.trades if t.rule == "l_sma5_10")
    assert t.strategy == "etf_dip" and t.symbol == "SPY" and t.signal == days[210] and t.entry == days[211]
    assert t.exit_reason == "signal" and t.exit_at == days[212]


def trade(day, net, strategy="fade", setup="fade_gap10", rule="s_stop20_5"):
    return SwingTrade(strategy, setup, rule, "short", "X", day, day, day, "time", 10.0, net, 0.0, 0.0, net, True)


def test_the_pass_test_needs_both_periods_the_holdout_and_five_good_years():
    holdout = dt.date(2025, 7, 1)
    years_a = [dt.date(y, m, d) for y in (2020, 2021, 2022, 2023) for m in (2, 5, 8, 11) for d in (3, 10)]
    years_b = [dt.date(y, m, d) for y in (2024, 2025, 2026) for m in (2, 5, 8) for d in (3, 10)]
    good = verdict(FADE, [trade(d, 0.01) for d in years_a], [trade(d, 0.01) for d in years_b], holdout)
    assert good.passed and good.positive_years == 7
    other_rule = [trade(d, 0.01, rule="s_time0") for d in years_a]
    assert not verdict(FADE, other_rule, [trade(d, 0.01) for d in years_b], holdout).passed   # primary only
    weak = [trade(d, 0.01 if d.year in (2020, 2021) else -0.002) for d in years_a]
    v = verdict(FADE, weak, [trade(d, 0.01 if d.year == 2024 else -0.001) for d in years_b], holdout)
    assert not v.passed and v.positive_years == 3
    no_holdout = [trade(d, 0.01 if d < holdout else -0.01) for d in years_b]
    assert not verdict(FADE, [trade(d, 0.01) for d in years_a], no_holdout, holdout).passed
    assert verdict(ETF_DIP, [], [], holdout).passed is False


class FakeAlpaca:
    def __init__(self, errors=()):
        self.errors, self.closed = list(errors), False

    def assets(self, status):
        if status == "active":
            return [Asset("ABCD", "Abcd", "NASDAQ", "active", "us_equity", True, True, True),
                    Asset("HARD", "Hard", "NASDAQ", "active", "us_equity", True, True, False)], 1
        return [Asset("GONE", "Gone", "OTC", "inactive", "us_equity", False)], 1

    def daily_bars(self, tickers, start, end):
        out = BarsResult(requests=2, errors=list(self.errors))
        for t in tickers:
            out.bars[(t, start)] = Bar(t, start, 1.0, 2.0, 0.5, 1.5, 100.0)
        return out

    def close(self):
        self.closed = True


def test_the_swing_data_stores_the_lending_flags_and_the_etf_bars(tmp_path):
    conn = connect(tmp_path / "lab.db")
    lines, requests, errors = store_swing_data(conn, FakeAlpaca(), dt.date(2026, 11, 6))
    assert requests == 4 and errors == []
    assert sorted(conn.execute("SELECT symbol, status, shortable, easy_to_borrow FROM borrow")) == [
        ("ABCD", "active", 1, 1), ("GONE", "inactive", 0, 0), ("HARD", "active", 1, 0)]
    assert sorted(r[0] for r in conn.execute("SELECT symbol FROM etf_bars")) == ["IWM", "QQQ", "SPY"]
    assert "easy to borrow 1" in lines[0]


def test_the_swing_data_command_fails_on_an_error_and_needs_the_lab(tmp_path):
    paths = Paths.default(root=ROOT, data_dir=tmp_path / "data")
    assert swing_data_command(paths, client=FakeAlpaca())[0] == 1                 # no data/lab.db yet
    connect(paths.data_dir / "lab.db").close()
    client = FakeAlpaca(errors=["HTTP 500 after 3 attempts"])
    code, lines = swing_data_command(paths, client=client)
    assert code == 1 and client.closed and any("HTTP 500" in x for x in lines)
    assert swing_data_command(paths, client=FakeAlpaca())[0] == 0


def test_the_swing_command_writes_a_report_on_both_databases(tmp_path):
    paths = Paths.default(root=ROOT, data_dir=tmp_path / "data")
    code, lines = swing_command(paths)
    assert code == 1 and "does not exist" in lines[0]
    for name, start in (("lab-2020.db", dt.date(2022, 1, 3)), ("lab.db", dt.date(2025, 1, 1))):
        bars = pullback_series()
        days = sessions(len(bars), start)
        conn = connect(paths.data_dir / name)
        put(conn, "SPY", days, flat(len(bars), 500.0, 1e8))
        put(conn, "TRND", days, bars)
        conn.close()
    code, lines = swing_command(paths)
    assert code == 0 and lines[0] == "price floor $5" and "ETF strategy was not run" in lines[2]
    report = next((paths.data_dir / "reports" / "lab").glob("swing-*-floor5.md")).read_text(encoding="utf-8")
    assert "## The verdict" in report and "| pullback | long | pullback_rsi2 / l_sma5_5 |" in report
    assert any(x.startswith("pullback: not passed") for x in lines)
