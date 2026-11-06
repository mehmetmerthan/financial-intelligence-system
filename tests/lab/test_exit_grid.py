"""The Lab's exit-rule study, offline: gaps bought at their own open from what was known before it, every rule of the
fixed grid on the same trades, the paired comparison with the primary rule, the report and the command."""
from __future__ import annotations

import datetime as dt

import pytest

from company.core.config import Paths
from company.departments.audit.exits import Rule
from company.lab.commands import exits_command
from company.lab.data import connect
from company.lab.exit_grid import GRID, PRIMARY, check_primary, exit_report, paired, run_exit_study
from company.lab.study import MIN_PRICE, OPEN_SETUPS, LabTrade, run_study
from company.services.prices.alpaca import Split
from tests.lab.test_lab import DAYS, SETTINGS, bar, flat
from tests.support.finviz_site import ROOT


def lab(path, bars, splits=()):
    conn = connect(path)
    conn.executemany("INSERT INTO bars VALUES (?, ?, ?, ?, ?, ?, ?)",
                     [(b.ticker, b.session.isoformat(), b.open, b.high, b.low, b.close, b.volume) for b in bars])
    conn.executemany("INSERT INTO splits VALUES (?, ?, ?, ?, ?)",
                     [(s.ticker, s.ex_date.isoformat(), s.kind, s.old_rate, s.new_rate) for s in splits])
    conn.commit()
    return conn


def exit_study(tmp_path, bars, splits=()):
    conn = lab(tmp_path / "lab.db", bars, splits)
    try:
        return run_exit_study(conn, SETTINGS.costs, MIN_PRICE)
    finally:
        conn.close()


def gapper(t, signal=25, path=(), before=5.0):
    """Flat at `before` on 300,000 shares, then `path` (o, h, l, c) from DAYS[signal] on 500,000 shares."""
    rows = flat(t, price=before, days=DAYS[:signal])
    rows += [bar(t, DAYS[k], o, h, lo, c, 500_000) for k, (o, h, lo, c) in enumerate(path, start=signal)
             if k < len(DAYS)]
    return rows


def of(result, symbol, setup, rule):
    return [t for t in result.trades if t.symbol == symbol and t.setup == setup and t.rule == rule]


def test_a_gap_is_bought_at_its_own_open_and_every_rule_runs_on_it(tmp_path):
    path = [(5.6, 6.2, 5.5, 5.9)] + [(5.9, 5.9, 5.9, 5.9)] * 19             # opens +12 % over the $5 close
    r = exit_study(tmp_path, flat("SPY", 100.0) + gapper("GAPR", path=path))
    day0 = of(r, "GAPR", "gap_up_open10", "time_0")
    assert len(day0) == 1 and of(r, "GAPR", "gap_up_open5", "time_0")
    t = day0[0]
    assert (t.signal, t.entry, t.entry_open, t.exit_at, t.exit_reason) == (DAYS[25], DAYS[25], 5.6, DAYS[25], "time")
    assert t.gross == pytest.approx(5.9 / 5.6 - 1)
    assert t.cost == pytest.approx(2 * (0.30 + 0.25) / 100)          # $5.60 open; the day before: $5 x 300,000 shares
    primary = of(r, "GAPR", "gap_up_open10", PRIMARY)[0]
    assert (primary.exit_at, primary.exit_reason) == (DAYS[30], "time")                  # 5 sessions after the entry
    assert {x.rule for x in r.trades if x.symbol == "GAPR" and x.setup == "gap_up_open5"} == {g.name for g in GRID}
    assert not [x for x in r.trades if x.setup not in OPEN_SETUPS]                      # no after-the-close setups
    assert r.counts["gap_up_open10:traded"] == 1


def test_the_universe_and_the_gap_use_only_what_was_known_before_the_open(tmp_path):
    crash = [(5.6, 5.7, 4.0, 4.2)] + [(4.2, 4.2, 4.2, 4.2)] * 19             # closes under the floor on its gap day
    under = [(5.6, 5.7, 5.5, 5.6)] + [(5.6, 5.6, 5.6, 5.6)] * 19             # gaps from a $4.90 close
    r = exit_study(tmp_path, flat("SPY", 100.0) + gapper("CRSH", path=crash) + gapper("UNDR", path=under, before=4.9))
    t = of(r, "CRSH", "gap_up_open10", "time_0")[0]                   # in: its close was not known at the open
    assert t.gross == pytest.approx(4.2 / 5.6 - 1) and t.exit_reason == "time"
    assert not [x for x in r.trades if x.symbol == "UNDR" and x.setup != "baseline_open"]   # $4.90 < the $5 floor
    stop = of(r, "CRSH", "gap_up_open10", PRIMARY)[0]
    assert (stop.exit_at, stop.exit_reason, stop.gross) == (DAYS[25], "stop", pytest.approx(-0.10))
    close_stop = of(r, "CRSH", "gap_up_open10", "stop10close_5")[0]
    assert (close_stop.exit_reason, close_stop.gross) == ("stop", pytest.approx(4.2 / 5.6 - 1))   # sold at the close


def test_a_split_on_the_gap_day_is_not_a_gap(tmp_path):
    up = [(56.0, 60, 55, 59)] + [(59, 59, 59, 59)] * 19                  # a 1-for-10 reverse split: the raw open x 11
    r = exit_study(tmp_path, flat("SPY", 100.0) + gapper("RSPL", path=up),
                   splits=[Split("RSPL", "reverse_split", DAYS[25], 10, 1)])
    assert r.counts["gap_up_open5:split_excluded"] == 1 and not of(r, "RSPL", "gap_up_open5", PRIMARY)


def test_the_close_setups_of_the_study_do_not_change(tmp_path):
    conn = lab(tmp_path / "lab.db", flat("SPY", 100.0) + gapper("GAPR", path=[(5.6, 6.2, 5.5, 5.9)] * 20))
    try:
        r = run_study(conn, [g for g in GRID if g.name == PRIMARY], SETTINGS.costs, MIN_PRICE)
        with pytest.raises(ValueError, match="unknown setups"):
            run_study(conn, list(GRID), SETTINGS.costs, MIN_PRICE, setups=("gap_up_tomorrow",))
    finally:
        conn.close()
    assert {t.setup for t in r.trades} <= {"baseline"} and "open_universe_days" not in r.counts


def trade(rule, net, day=DAYS[25], symbol="AAAA"):
    return LabTrade("gap_up_open5", symbol, day, day, rule, 5.0, day, "time", net, 0.0, net, 0.0, net)


def test_each_rule_is_compared_with_the_primary_on_the_same_trades():
    primary = [trade(PRIMARY, -0.10), trade(PRIMARY, 0.05, symbol="BBBB"), trade(PRIMARY, 0.0, symbol="CCCC")]
    other = [trade("time_5", -0.04), trade("time_5", 0.07, symbol="BBBB"), trade("time_5", 0.3, symbol="DDDD")]
    diffs = paired(primary, other, lambda t: True)
    assert [d for _, d in diffs] == [pytest.approx(0.06), pytest.approx(0.02)]          # DDDD has no primary trade
    with pytest.raises(ValueError, match="update GRID"):
        check_primary(Rule(PRIMARY, 5, stop_pct=12, target_pct=20))
    check_primary(next(r.rule() for r in SETTINGS.rules if r.name == SETTINGS.primary_rule))   # the firm's rule


def test_the_report_and_the_command(tmp_path):
    win = [(5.6, 6.9, 5.5, 6.8)] + [(6.8, 7.0, 6.7, 6.9)] * 19
    lose = [(5.6, 5.7, 4.9, 5.1)] + [(5.1, 5.3, 5.0, 5.2)] * 19
    bars = flat("SPY", 100.0) + gapper("WINR", signal=22, path=win) + gapper("LOSR", signal=25, path=lose)
    r = exit_study(tmp_path, bars)
    text = exit_report(r, DAYS[24])
    assert "## 1. The firm's trade under its primary rule (stop10_target20_5)" in text
    assert "| gap_up_open5 | all | 2 | 2 |" in text and "### baseline_open" in text
    assert "| gap_up_open5 | stop10close_5 |" in text and "## 4. The best rule before the holdout" in text
    assert "- **gap_up_open10:**" in text and "the holdout does not confirm it" in text
    paths = Paths.default(root=ROOT, data_dir=tmp_path / "data")
    assert exits_command(paths, None)[0] == 1                                    # no data/lab.db yet
    lab(tmp_path / "data" / "lab.db", bars).close()
    code, lines = exits_command(paths, dt.date(2025, 1, 24))
    report = tmp_path / "data" / "reports" / "lab" / f"exits-{dt.date.today()}-floor5.md"
    assert code == 0 and lines[0] == "price floor $5" and str(report) in lines[1] and report.exists()
    assert exits_command(paths, None, 0)[0] == 1
