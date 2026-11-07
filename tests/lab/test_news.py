"""The Lab's news headlines (D62), offline: the gap sessions and their symbols, the 7-day window before the open, items
stored once with every symbol, the resumable fetch, a failed chunk and the loaded headlines. Test values only."""
from __future__ import annotations

import datetime as dt

from company.core.config import Paths
from company.lab.commands import news_command
from company.lab.news import fetch_news, gap_days, load_headlines, open_at
from tests.lab.test_earnings import DAYS, SETTINGS, SIGNAL, lab, mover
from tests.support.alpaca import FakeAlpaca, alpaca_client
from tests.support.finviz_site import ROOT

PRIMARY = next(r.rule() for r in SETTINGS.rules if r.name == SETTINGS.primary_rule)
GAP = [(5.4, 5.5, 5.3, 5.4)] + [(5.4, 5.4, 5.4, 5.4)] * 24                               # +8 % at the open
FLAT = [(5.0, 5.0, 5.0, 5.0)] * 25
S = DAYS[SIGNAL]
NOW = dt.datetime(2025, 6, 1, 12, 0, tzinfo=dt.timezone.utc)


def item(i, symbols, when, headline="Example Corp wins a contract"):
    return {"id": i, "headline": headline, "author": "", "created_at": when.astimezone(dt.timezone.utc).isoformat(),
            "updated_at": None, "summary": "A short summary.", "content": "", "images": [], "symbols": symbols,
            "source": "benzinga", "url": f"https://example.com/{i}"}


def world(path):
    spy = mover("SPY", [(100.0, 100.0, 100.0, 100.0)] * 25, before=100.0)
    return lab(path, spy + mover("GAPA", GAP) + mover("GAPB", GAP) + mover("FLAT", FLAT))


NEWS = [item(1, ["GAPA"], open_at(S) - dt.timedelta(hours=2)),                  # pre-market, fresh
        item(2, ["GAPA", "GAPB"], open_at(S) - dt.timedelta(days=3)),           # inside the 7 days
        item(3, ["GAPB"], open_at(S) - dt.timedelta(days=9)),                   # before the window
        item(4, ["FLAT"], open_at(S) - dt.timedelta(hours=1)),                  # no gap: not asked
        item(5, ["GAPA"], open_at(S) + dt.timedelta(minutes=5))]                # after the open


def test_the_gap_sessions_and_the_news_before_their_open(tmp_path):
    conn = world(tmp_path / "lab.db")
    days = gap_days(conn, PRIMARY, SETTINGS.costs, 5.0)
    assert days == {S: {"GAPA", "GAPB"}}
    fake = FakeAlpaca(news=NEWS, page_size=1)
    out = fetch_news(conn, alpaca_client(fake, NOW), days)
    assert (out.days, out.fetched, out.items, out.failed) == (1, 1, 2, 0) and out.requests == 2
    by, done = load_headlines(conn)
    assert [h.id for h in by["GAPA"]] == [2, 1] and [h.id for h in by["GAPB"]] == [2] and done == {S}
    assert by["GAPB"][0].symbols == ("GAPA", "GAPB") and "FLAT" not in by
    again = fetch_news(conn, alpaca_client(fake, NOW), days)
    assert (again.skipped, again.requests) == (1, 0)
    conn.close()


def test_a_failed_session_is_retried_and_the_command_exits_non_zero(tmp_path):
    conn = world(tmp_path / "lab.db")
    days = gap_days(conn, PRIMARY, SETTINGS.costs, 5.0)
    out = fetch_news(conn, alpaca_client(FakeAlpaca(news=NEWS, fail_symbols={"GAPA"}), NOW), days)
    assert out.failed == 1 and "AlpacaError" in out.errors[0] and load_headlines(conn)[1] == set()
    conn.close()
    paths = Paths.default(root=ROOT, data_dir=tmp_path / "data")
    assert news_command(paths, client=FakeAlpaca())[0] == 1                            # no data/lab.db
    (tmp_path / "data").mkdir()
    world(tmp_path / "data" / "lab.db").close()
    code, lines = news_command(paths, client=alpaca_client(FakeAlpaca(news=NEWS), NOW), progress=lambda _: None)
    assert code == 0 and lines[2] == "news items stored 2; Alpaca requests 1"
    code, lines = news_command(paths, since=S + dt.timedelta(days=1), client=alpaca_client(FakeAlpaca(), NOW))
    assert code == 0 and lines[1].startswith("sessions with gaps 0")
