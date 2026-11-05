"""The Lab (D56), offline: the read-only asset list, the universe, the resumable fetch and the event study on
constructed bars (test values) with known trades, measured with the Audit's exit and cost functions."""
from __future__ import annotations

import datetime as dt

import pytest

from company.departments.audit.trades import TradeSettings
from company.core.config import Paths
from company.lab.commands import firm_floor, study_command
from company.lab.data import connect, eligible, fetch
from company.lab.study import BASELINE_EVERY, MIN_PRICE, day_bootstrap, report, run_study, sampled
from company.services.prices.alpaca import (ASSETS_PATH, AlpacaBars, AlpacaError, Asset, Bar, BarsResult,
                                             PricesConfig, Split, mock_transport)
from company.services.web_log import WebLog
from tests.support.finviz_site import ROOT

SETTINGS = TradeSettings.load(ROOT / "config" / "measurement.yaml")
RULES = [r.rule() for r in SETTINGS.rules]
DAY0 = dt.date(2025, 1, 1)
DAYS = [DAY0 + dt.timedelta(days=i) for i in range(45)]          # consecutive test sessions (SPY has a bar on each)


def asset(symbol, name="Example Corp", exchange="NASDAQ", status="active"):
    return Asset(symbol=symbol, name=name, exchange=exchange, status=status, asset_class="us_equity", tradable=True)


# ----------------------------------------------------------------------------- the asset list
def test_the_asset_list_is_one_get_on_the_assets_host(tmp_path):
    seen = []

    def answer(path, query, headers):
        seen.append((path, query))
        return 200, [{"symbol": "abcd", "name": "Abcd Inc", "exchange": "NASDAQ", "status": "inactive",
                      "class": "us_equity", "tradable": False}], None
    s = PricesConfig.load(ROOT / "config" / "prices.yaml").alpaca
    client = AlpacaBars("k", "s", s, web_log=WebLog(tmp_path / "web.log"), transport=mock_transport(answer),
                        sleep=lambda x: None)
    got, used = client.assets("inactive")
    assert got == [Asset("ABCD", "Abcd Inc", "NASDAQ", "inactive", "us_equity", False)] and used == 1
    assert seen == [(ASSETS_PATH, {"status": "inactive", "asset_class": "us_equity"})]
    assert "https://paper-api.alpaca.markets/v2/assets\t200\talpaca" in (tmp_path / "web.log").read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        client.assets("all")


def test_an_asset_answer_that_is_not_a_list_is_an_error(tmp_path):
    s = PricesConfig.load(ROOT / "config" / "prices.yaml").alpaca
    client = AlpacaBars("k", "s", s, transport=mock_transport(lambda p, q, h: (200, {"message": "x"}, None)),
                        sleep=lambda x: None)
    with pytest.raises(AlpacaError, match="not a list"):
        client.assets("active")


def test_the_universe_keeps_plain_common_stocks():
    assert eligible(asset("ABCD")) and eligible(asset("XYZ", "Xyz Holdings Ltd American Depositary Shares", "NYSE"))
    assert eligible(asset("TBIO", "Telesis Bio Inc Common Stock", "OTC", "inactive"))     # delisted to OTC: kept
    for a in (asset("ABCD", exchange="ARCA"), asset("AB.C"), asset("ABCDEF"), asset("SPYX", "SPDR S&P ETF Trust", "ARCA"),
              asset("SPAC", "Sky Acquisition Corp"), asset("WRNT", "Xyz Corp Warrants"), asset("BOND", "Xyz 5% Notes")):
        assert not eligible(a), a


# ----------------------------------------------------------------------------- the fetch
class FakeClient:
    def __init__(self, assets, bars, splits=(), fail=()):
        self._assets, self._bars, self._splits, self.fail = assets, bars, list(splits), set(fail)
        self.asked = []

    def assets(self, status):
        return [a for a in self._assets if a.status == status], 1

    def daily_bars(self, tickers, start, end):
        self.asked.append(tuple(tickers))
        out = BarsResult(requests=1)
        if self.fail & set(tickers):
            out.failed, out.errors = list(tickers), ["HTTP 500 after 3 attempts"]
            return out
        for b in self._bars:
            if b.ticker in tickers and start <= b.session <= end:
                out.bars[(b.ticker, b.session)] = b
        return out

    def splits(self, tickers, start, end):
        return [s for s in self._splits if s.ticker in tickers], 1, []


def bar(t, d, o, h, l, c, v):
    return Bar(t, d, o, h, l, c, v)


def flat(t, price=5.0, volume=300_000, days=DAYS):
    return [bar(t, d, price, price, price, price, volume) for d in days]


def test_the_fetch_stores_the_universe_and_resumes(tmp_path):
    assets = [asset("ABCD"), asset("GONE", status="inactive"), asset("SPAC", "Sky Acquisition Corp")]
    client = FakeClient(assets, flat("ABCD") + flat("GONE") + flat("SPY", 100.0), fail={"GONE"})
    conn = connect(tmp_path / "lab.db")
    out = fetch(conn, client, DAY0, DAYS[-1])
    assert out.assets == {"active": 2, "inactive": 1} and out.eligible == 2
    assert client.asked == [("ABCD", "GONE", "SPY")] and out.chunks_failed == 1 and "HTTP 500" in out.errors[0]
    client.fail = set()
    again = fetch(conn, client, DAY0, DAYS[-1])
    assert again.symbols_done == 3 and again.bars == 3 * len(DAYS)
    last = fetch(conn, client, DAY0, DAYS[-1])
    assert last.symbols_skipped == 3 and last.symbols_done == 0 and len(client.asked) == 2   # done symbols: not again
    assert conn.execute("SELECT bars FROM fetched WHERE symbol = 'GONE'").fetchone() == (len(DAYS),)
    assert conn.execute("SELECT COUNT(*) FROM assets WHERE eligible = 1").fetchone() == (2,)
    conn.close()


# ----------------------------------------------------------------------------- the study
def study(tmp_path, bars, splits=(), min_price=MIN_PRICE):
    conn = connect(tmp_path / "lab.db")
    conn.executemany("INSERT INTO bars VALUES (?, ?, ?, ?, ?, ?, ?)",
                     [(b.ticker, b.session.isoformat(), b.open, b.high, b.low, b.close, b.volume) for b in bars])
    conn.executemany("INSERT INTO splits VALUES (?, ?, ?, ?, ?)",
                     [(s.ticker, s.ex_date.isoformat(), s.kind, s.old_rate, s.new_rate) for s in splits])
    try:
        return run_study(conn, RULES, SETTINGS.costs, min_price)
    finally:
        conn.close()


def mover(t, signal=25, path=None, end=len(DAYS)):
    """Flat at $5 on 300,000 shares, then +15 % on 4 x volume on DAYS[signal], then `path` (o, h, l, c) per session."""
    rows = flat(t, days=DAYS[:signal])
    rows.append(bar(t, DAYS[signal], 5.1, 5.8, 5.0, 5.75, 1_200_000))
    for k, (o, h, l, c) in enumerate(path or [], start=signal + 1):
        if k < end:
            rows.append(bar(t, DAYS[k], o, h, l, c, 500_000))
    return rows


def test_a_gainer_is_bought_at_the_next_open_and_measured_like_the_audit(tmp_path):
    path = [(6.0, 7.3, 5.9, 7.0)] + [(7.0, 7.0, 7.0, 7.0)] * 15            # the target (+20 %) on the entry day
    r = study(tmp_path, flat("SPY", 100.0) + mover("WINR", path=path))
    by_rule = {t.rule: t for t in r.trades if t.setup == "gainer_rvol"}
    assert set(by_rule) == {"time_5", "stop10_target20_5", "stop15_target30_10"}
    t = by_rule["stop10_target20_5"]
    assert (t.entry, t.entry_open, t.exit_at, t.exit_reason) == (DAYS[26], 6.0, DAYS[26], "target")
    assert t.gross == pytest.approx(0.20) and t.cost == pytest.approx(2 * (0.30 + 0.10) / 100)   # $6; $6.9M volume
    assert t.net == pytest.approx(0.192) and t.spy == 0 and t.excess == pytest.approx(0.192)
    assert by_rule["time_5"].exit_at == DAYS[31] and by_rule["time_5"].gross == pytest.approx(7 / 6 - 1)
    assert not [x for x in r.trades if x.setup in ("gap_up_rvol", "loser_rvol")]   # open +2 %: no gap
    assert r.counts["gainer_rvol:traded"] == 1


def test_a_delisted_name_leaves_at_its_last_close_and_stays_in(tmp_path):
    r = study(tmp_path, flat("SPY", 100.0) + mover("GONE", path=[(6.0, 6.2, 5.6, 5.7), (5.6, 5.7, 5.5, 5.5)]))
    t = next(x for x in r.trades if x.setup == "gainer_rvol" and x.rule == "time_5")
    assert (t.exit_at, t.exit_reason) == (DAYS[27], "last_close") and t.gross == pytest.approx(5.5 / 6 - 1)


def test_no_entry_bar_split_windows_and_the_end_of_the_data_are_counted_not_traded(tmp_path):
    r = study(tmp_path, flat("SPY", 100.0) + mover("NOEN", path=[]) + mover("SPLT", path=[(6, 6, 6, 6)] * 12)
              + mover("LATE", signal=40, path=[(6, 6, 6, 6)] * 4),
              splits=[Split("SPLT", "reverse_split", DAYS[28], 1, 10)])
    assert r.counts["gainer_rvol:no_entry"] == 1 and r.counts["gainer_rvol:split_excluded"] == 1
    assert r.counts["gainer_rvol:incomplete"] == 1 and not [t for t in r.trades if t.setup == "gainer_rvol"]


def test_the_baseline_is_a_fixed_sample_of_universe_days(tmp_path):
    r = study(tmp_path, flat("SPY", 100.0) + flat("BASE", days=DAYS))
    expected = sum(sampled("BASE", d) for d in DAYS[20:45 - 11])                  # room for the 10-session rule
    assert r.counts["baseline:traded"] == expected and r.counts["universe_days"] == len(DAYS) - 20
    assert sampled("BASE", DAYS[0]) == sampled("BASE", DAYS[0]) and BASELINE_EVERY == 40


def test_a_thin_or_sub_dollar_name_is_outside_the_universe(tmp_path):
    r = study(tmp_path, flat("SPY", 100.0) + flat("THIN", volume=100_000) + flat("PENY", price=0.8, volume=900_000))
    assert r.counts["universe_days"] == 0


def test_the_universe_uses_the_firms_price_floor(tmp_path):
    paths = Paths.default(root=ROOT, data_dir=tmp_path / "data")
    assert firm_floor(paths) == MIN_PRICE == 5.0                                     # config/finviz_rules.yaml (D57)
    bars = flat("SPY", 100.0) + flat("THRE", price=3.0, volume=900_000)
    assert study(tmp_path / "a", bars).counts["universe_days"] == 0                   # $3: under the $5 floor
    assert study(tmp_path / "b", bars, min_price=1.0).counts["universe_days"] == len(DAYS) - 20
    conn = connect(tmp_path / "data" / "lab.db")                                      # data/lab.db for the command
    conn.executemany("INSERT INTO bars VALUES (?, ?, ?, ?, ?, ?, ?)",
                     [(b.ticker, b.session.isoformat(), b.open, b.high, b.low, b.close, b.volume) for b in bars])
    conn.commit()
    conn.close()
    code, lines = study_command(paths, None)
    stamp = f"{dt.date.today()}-floor5"
    assert code == 0 and lines[0] == "price floor $5" and f"study-{stamp}.md" in lines[1]
    text = (tmp_path / "data" / "reports" / "lab" / f"study-{stamp}.md").read_text(encoding="utf-8")
    assert "Universe per day: close >= $5," in text
    assert study_command(paths, None, 1.0)[1][0] == "price floor $1" and study_command(paths, None, 0)[0] == 1


def test_the_bootstrap_resamples_days_and_the_report_lists_every_setup(tmp_path):
    path = [(6.0, 7.3, 5.9, 7.0)] + [(7.0, 7.0, 7.0, 7.0)] * 15
    r = study(tmp_path, flat("SPY", 100.0) + mover("WINR", path=path) + mover("LOSR", path=[(5.0, 5.1, 4.0, 4.2)] * 16))
    low, high = day_bootstrap([t for t in r.trades if t.rule == "time_5" and t.setup == "gainer_rvol"])
    assert low != low and high != high                                            # one day: no interval
    text = report(r, RULES, "stop10_target20_5", dt.date(2025, 1, 20))
    assert "| gainer_rvol | stop10_target20_5 (primary) | all | 2 |" in text
    assert "from 2025-01-20 (holdout)" in text and "## The primary rule by entry price" in text
    assert "gainer_rvol: traded 2, no entry 0, split excluded 0, too recent 0" in text
