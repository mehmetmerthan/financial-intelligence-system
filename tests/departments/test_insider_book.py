"""The insider book (D63), offline: the buyer rule, the buys new since the previous session on the captured Finviz
insider page (2026-10-05), the universe, step 9 in a full daily run with the fake LLM and a fake Alpaca, the cooldown,
the measurement (entry, time exit, no entry, delisted, splits, costs) and the report section. Bars are test values."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from sqlalchemy import select

from company.app import Company, daily
from company.core.clock import NY, FakeClock, load_calendar
from company.core.insider_book import InsiderBookSettings, is_insider, is_officer
from company.departments.audit.insider_book import mark, measure_book
from company.departments.audit.trades import TradeSettings
from company.departments.research.insider_scan import new_buys, universe
from company.llm.providers.fake import FakeProvider
from company.llm.providers.fake_responders import DRY_RUN_SCRIPTS
from company.services.database.tables import InsiderSignalRow
from company.services.finviz import FinvizGateway
from company.services.finviz.fetcher import mock_transport
from company.services.prices.alpaca import Bar, Split
from tests.support.alpaca import FakeAlpaca, alpaca_client
from tests.support.finviz_site import ROOT, FixtureSite, fixture_rules

CAL = load_calendar(ROOT)
MONDAY = dt.datetime(2026, 10, 5, 8, 0, tzinfo=NY)
SETTINGS = InsiderBookSettings.load(ROOT / "config" / "insider_book.yaml")
COSTS = TradeSettings.load(ROOT / "config" / "measurement.yaml").costs
FRI, MON = dt.date(2026, 10, 2), dt.date(2026, 10, 5)


def gateway(tmp_path, clock, site=None):
    return FinvizGateway(ROOT, data_dir=tmp_path / "finviz", rules_path=fixture_rules(tmp_path),
                         transport=mock_transport(site or FixtureSite()), clock=clock.time, sleep=clock.sleep)


def sessions_before(day, n):
    out, d = [], day
    for _ in range(n):
        d = CAL.previous_trading_day(d)
        out.append(d)
    return sorted(out)


def bars_for(ticker, price, volume, days):
    return {(ticker, d): (price, price * 1.01, price * 0.99, price, volume) for d in days}


def test_the_buyer_rule():
    assert is_insider("Director") and is_insider("CEO AND PRESIDENT") and is_insider("See Remarks")
    assert is_insider("Director, 10% Owner") and is_insider("Vicepresident")
    assert not is_insider("10% Owner") and not is_insider("")
    assert is_officer("Chief Financial Officer") and is_officer("Vicepresident") and not is_officer("Director")


def test_the_new_buys_on_the_captured_page(tmp_path):
    page = gateway(tmp_path, FakeClock(MONDAY)).insider_buys()
    assert len(page["rows"]) == 200 and page["requests_used"] == 1
    found = new_buys(page["rows"], FRI, MON, SETTINGS)
    assert sorted(found) == ["AUBN", "CINT", "GME", "PAM", "PROP"]                  # XAIR and JCTC: 10 % owners
    assert len(found["AUBN"]) == 4 and found["GME"][0]["insider_value"] == 17_084_270
    assert new_buys(page["rows"], MON, MON + dt.timedelta(days=1), SETTINGS) == {}   # filed before the window
    strict = SETTINGS.model_copy(update={"stale_days": 20})
    assert "PROP" not in new_buys(page["rows"], FRI, MON, strict)                    # traded Sep 03, filed Oct 02


def test_the_universe_from_the_bars_before_the_open():
    days = sessions_before(MON, 25)
    raw = {**bars_for("OKAY", 30.0, 300_000, days), **bars_for("THIN", 30.0, 50_000, days),
           **bars_for("BIG", 30.0, 5_000_000, days), **bars_for("CHEAP", 4.0, 900_000, days)}
    bars = {k: Bar(k[0], k[1], *v) for k, v in raw.items()}
    figures, why = universe(bars, "OKAY", MON, 5.0, SETTINGS)
    assert why == "" and figures["prev_close"] == 30.0 and figures["avg_dollar_volume"] == 9_000_000
    assert "average volume" in universe(bars, "THIN", MON, 5.0, SETTINGS)[1]
    assert "average dollar volume" in universe(bars, "BIG", MON, 5.0, SETTINGS)[1]
    assert "under the $5 floor" in universe(bars, "CHEAP", MON, 5.0, SETTINGS)[1]
    assert "sessions of bars" in universe(bars, "NONE", MON, 5.0, SETTINGS)[1]


def build(tmp_path, bars):
    clock = FakeClock(MONDAY)
    return Company.build(ROOT, data_dir=tmp_path / "data", clock=clock, finviz=gateway(tmp_path, clock),
                         provider=FakeProvider(dict(DRY_RUN_SCRIPTS)), env_file=False, environ={},
                         bars=alpaca_client(FakeAlpaca(bars), clock.now))


def test_step_9_records_the_days_positions_in_a_full_run(tmp_path):
    days = sessions_before(MON, 25)
    bars = {**bars_for("AUBN", 30.0, 300_000, days), **bars_for("CINT", 8.0, 900_000, days),
            **bars_for("GME", 25.0, 9_000_000, days), **bars_for("PAM", 4.0, 900_000, days)}
    c = build(tmp_path, bars)
    out = daily(c, calibration=True)
    with c.db.session() as s:
        rows = list(s.scalars(select(InsiderSignalRow).order_by(InsiderSignalRow.ticker)))
    assert [r.ticker for r in rows] == ["AUBN", "CINT"]
    aubn = rows[0]
    assert (aubn.entry_session, aubn.exit_session, aubn.horizon) == (MON, CAL.nth_session(MON, 61), 60)
    assert (aubn.buys, aubn.buyers, aubn.officer, aubn.value) == (4, 4, True, 743 + 1402 + 2007 + 1288)
    assert aubn.status == "open" and aubn.prev_dollar_volume == 9_000_000
    report = out.report.read_text(encoding="utf-8")
    assert "## İçeriden alım defteri (D63)" in report and "| AUBN | 5,440 |" in report
    assert "| 9 İçeriden alımlar | tamam |" in report


def test_without_alpaca_the_step_is_skipped_with_a_note(tmp_path):
    clock = FakeClock(MONDAY)
    c = Company.build(ROOT, data_dir=tmp_path / "data", clock=clock, finviz=gateway(tmp_path, clock),
                      provider=FakeProvider(dict(DRY_RUN_SCRIPTS)), env_file=False, environ={})
    out = daily(c, calibration=True)
    report = out.report.read_text(encoding="utf-8")
    assert "| 9 İçeriden alımlar | atlandı |" in report and "Alpaca keys are not set" in report


def position(**kw):
    base = dict(ticker="AUBN", entry_session=MON, exit_session=CAL.nth_session(MON, 61), horizon=60,
                prev_dollar_volume=9_000_000.0, status="open", entry_open=None, cost=None, last_session=None,
                last_close=None, gross_ret=None, ret=None, exit_reason="", measured_at=None)
    return SimpleNamespace(**{**base, **kw})


def daily_bars(ticker, first, n, price=30.0, step=0.1):
    out, d = {}, first
    for k in range(n):
        p = price + step * k
        out[d] = Bar(ticker, d, p, p, p, p, 300_000)
        d = CAL.next_trading_day(d)
    return out


def test_a_position_is_marked_then_closed_at_its_time_exit():
    r = position()
    settled = CAL.nth_session(MON, 10)
    assert mark(r, daily_bars("AUBN", MON, 10), [], CAL, settled, COSTS) == "open"
    assert r.entry_open == 30.0 and r.last_session == settled and r.cost > 0
    assert abs(r.gross_ret - (30.9 / 30.0 - 1)) < 1e-9 and r.ret == r.gross_ret - r.cost
    full = daily_bars("AUBN", MON, 70)
    assert mark(r, full, [], CAL, CAL.nth_session(MON, 70), COSTS) == "closed" and r.exit_reason == "time"
    assert r.last_session == r.exit_session and abs(r.last_close - (30.0 + 0.1 * 60)) < 1e-9


def test_no_entry_a_delisted_name_and_a_split():
    r = position()
    assert mark(r, {}, [], CAL, CAL.nth_session(MON, 3), COSTS) == "open"            # not settled long enough
    assert mark(r, {}, [], CAL, CAL.nth_session(MON, 7), COSTS) == "no_entry"
    gone = position()
    assert mark(gone, daily_bars("AUBN", MON, 12), [], CAL, CAL.nth_session(MON, 20), COSTS) == "closed"
    assert gone.exit_reason == "last_close" and gone.last_session == CAL.nth_session(MON, 12)
    split = position()
    bars = daily_bars("AUBN", MON, 10, step=0.0)
    for d in list(bars)[5:]:
        bars[d] = Bar("AUBN", d, 3.0, 3.0, 3.0, 3.0, 3_000_000)                      # a 10-for-1 split
    sp = Split("AUBN", "forward_split", CAL.nth_session(MON, 6), 10.0, 1.0)
    mark(split, bars, [sp], CAL, CAL.nth_session(MON, 10), COSTS)
    assert abs(split.gross_ret) < 1e-9                                                # 3.0 x 10 on the entry basis


def test_the_measurement_fetches_only_settled_positions(tmp_path):
    days = sessions_before(MON, 25)
    c = build(tmp_path, bars_for("AUBN", 30.0, 300_000, days))
    with c.db.session() as s:
        from company.services.database.repositories import Runs
        Runs.create(s, id="r1", kind="daily", trading_date=MON, slot=True, started_at=MONDAY)
        s.add(InsiderSignalRow(run_id="r1", ticker="AUBN", entry_session=MON, exit_session=CAL.nth_session(MON, 61),
                               horizon=60, filed_at=MONDAY, buys=1, buyers=1, officer=True, value=5000.0, owners=[],
                               prev_dollar_volume=9e6, created_at=MONDAY, status="open"))
        s.commit()
    fake = FakeAlpaca(bars_for("AUBN", 31.0, 300_000, [MON, CAL.next_trading_day(MON)]))
    with c.db.session() as s:
        early = measure_book(s, CAL, MONDAY, alpaca_client(fake, lambda: MONDAY), COSTS)
        assert early == {"open": 1, "closed": 0, "no_entry": 0, "requests": 0, "errors": []} and fake.requests == []
        later = dt.datetime(2026, 10, 7, 8, 0, tzinfo=NY)
        out = measure_book(s, CAL, later, alpaca_client(fake, lambda: later), COSTS)
        row = s.scalars(select(InsiderSignalRow)).one()
        assert out["open"] == 1 and row.entry_open == 31.0 and row.last_session == CAL.next_trading_day(MON)
