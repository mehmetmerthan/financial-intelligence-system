"""The Lab's earnings study, offline: the SEC filings fetch (resumable, share classes once, a refusal stops it), the
release's reaction session from its acceptance time, the earnings setups and their controls, the conditions known at the
open, the report and the commands. Constructed bars and filings (test values)."""
from __future__ import annotations

import datetime as dt

import pytest

from company.core.clock import NY
from company.core.config import Paths
from company.lab.commands import earnings_command, filings_command
from company.lab.data import connect
from company.lab.earnings import earnings_report, reaction, run_earnings_study
from company.lab.filings import NOT_LISTED, fetch_filings, prepare
from company.services.news.edgar import EdgarError, Filing
from tests.lab.test_lab import SETTINGS, bar, flat
from tests.support.finviz_site import ROOT

RULES = [r.rule() for r in SETTINGS.rules]
DAY0 = dt.date(2025, 1, 1)
DAYS = [DAY0 + dt.timedelta(days=i) for i in range(85)]          # consecutive test sessions (SPY has a bar on each)
SINCE = dt.date(2023, 12, 1)


def at(day, hour, minute=0):
    return dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=NY)


# ----------------------------------------------------------------------------- the reaction session
def test_the_reaction_session_is_the_first_open_after_the_release():
    fri, sat, mon = dt.date(2026, 11, 6), dt.date(2026, 11, 7), dt.date(2026, 11, 9)
    sessions = [dt.date(2026, 11, 5), fri, mon]
    s = set(sessions)
    assert reaction(at(fri, 7, 5), fri, sessions, s) == (fri, "before_open")
    assert reaction(at(fri, 16, 10), fri, sessions, s) == (mon, "after_close")         # over the weekend
    assert reaction(at(sat, 10), sat, sessions, s) == (mon, "after_close")             # a day without a session
    assert reaction(at(fri, 11), fri, sessions, s) == (None, "during_session")
    assert reaction(at(fri, 7), dt.date(2026, 11, 4), sessions, s) == (None, "filed_another_day")
    assert reaction(at(mon, 17), mon, sessions, s) == (None, "after_the_data")


# ----------------------------------------------------------------------------- the fetch
def filing(form, day, items=(), accepted=None, report=None, acc=None):
    return Filing(form=form, filed=day, accession=acc or f"{form}-{day}", items=tuple(items), url="https://sec/x",
                  accepted=accepted, report_date=report)


class FakeSec:
    enabled = True

    def __init__(self, tickers, histories, fail=(), refuse=None):
        self.tickers, self.histories, self.fail, self.refuse = tickers, histories, set(fail), refuse
        self.refused, self.asked = "", []

    def ticker_map(self):
        return self.tickers, 1

    def history(self, cik, since):
        self.asked.append(cik)
        if cik == self.refuse:
            self.refused = "HTTP 429 for https://data.sec.gov/x"
            raise EdgarError("SEC refused the request")
        if cik in self.fail:
            raise EdgarError("HTTP 500 for https://data.sec.gov/x")
        return self.histories[cik], 1

    def close(self):
        pass


def lab(path, bars, filings=(), fetched=()):
    conn = connect(path)
    prepare(conn)
    conn.executemany("INSERT INTO bars VALUES (?, ?, ?, ?, ?, ?, ?)",
                     [(b.ticker, b.session.isoformat(), b.open, b.high, b.low, b.close, b.volume) for b in bars])
    conn.executemany("INSERT INTO filings VALUES (?, ?, ?, ?, ?, ?, ?, ?)", filings)
    conn.executemany("INSERT INTO filings_fetched VALUES (?, ?, ?, ?, ?, ?)", fetched)
    conn.commit()
    return conn


def test_the_filings_fetch_keeps_the_studies_forms_and_resumes(tmp_path):
    day = dt.date(2025, 3, 3)
    history = [filing("8-K", day, ("2.02", "9.01"), at(day, 16, 5), day), filing("4", day), filing("10-Q", day),
               filing("424B5", day), filing("8-K/A", day, ("2.02",))]
    sec = FakeSec({"AAA": (1, "A Corp"), "AAB": (1, "A Corp"), "BBB": (2, "B Inc")}, {1: history, 2: history[:1]},
                  fail={2})
    conn = lab(tmp_path / "lab.db", [b for t in ("AAA", "AAB", "BBB", "ZZZ", "SPY") for b in flat(t, days=DAYS[:3])])
    out = fetch_filings(conn, sec, SINCE)
    assert (out.symbols, out.fetched, out.shared, out.not_listed, out.failed) == (4, 1, 1, 1, 1)
    assert sec.asked == [1, 2] and "BBB (CIK 2): HTTP 500" in out.errors[0]                # AAB shares AAA's CIK
    forms = conn.execute("SELECT form FROM filings WHERE symbol = 'AAA' ORDER BY form").fetchall()
    assert [f for (f,) in forms] == ["10-Q", "424B5", "8-K", "8-K/A"]                       # no Form 4
    row = conn.execute("SELECT accepted, report_date, items FROM filings WHERE symbol = 'AAB' AND form = '8-K'")
    assert row.fetchone() == ("2025-03-03T16:05:00-05:00", "2025-03-03", "2.02,9.01")
    assert conn.execute("SELECT note FROM filings_fetched WHERE symbol = 'ZZZ'").fetchone() == (NOT_LISTED,)
    sec.fail = set()
    again = fetch_filings(conn, sec, SINCE)
    assert (again.fetched, again.skipped, again.failed) == (1, 3, 0) and sec.asked == [1, 2, 2]
    conn.close()


def test_a_refusal_stops_the_fetch(tmp_path):
    sec = FakeSec({"AAA": (1, "A"), "BBB": (2, "B")}, {2: []}, refuse=1)
    conn = lab(tmp_path / "lab.db", [b for t in ("AAA", "BBB", "SPY") for b in flat(t, days=DAYS[:3])])
    out = fetch_filings(conn, sec, SINCE)
    assert out.refused.startswith("HTTP 429") and sec.asked == [1] and out.fetched == 0
    assert "stopped: SEC refused" in "\n".join(out.lines())
    conn.close()


# ----------------------------------------------------------------------------- the study
SIGNAL = 60                                                        # after 50 sessions: SPY's trend is known


def mover(t, path, before=5.0):
    rows = flat(t, price=before, days=DAYS[:SIGNAL])
    return rows + [bar(t, DAYS[k], o, h, lo, c, 500_000) for k, (o, h, lo, c) in enumerate(path, start=SIGNAL)
                   if k < len(DAYS)]


def release(symbol, cik, when, report, acc):
    return (symbol, cik, acc, "8-K", when.date().isoformat(), report.isoformat(), when.isoformat(), "2.02,9.01")


def tenq(symbol, cik):
    return (symbol, cik, f"q-{symbol}", "10-Q", DAYS[10].isoformat(), DAYS[0].isoformat(),
            at(DAYS[10], 8).isoformat(), "")


def fetched(symbol, cik):
    return (symbol, SINCE.isoformat(), cik, 1, "2026-11-07T00:00:00+00:00", "" if cik else NOT_LISTED)


def world(tmp_path):
    up = [(5.6, 6.0, 5.5, 5.9)] + [(5.9, 5.9, 5.9, 5.9)] * 24       # +12 % at the open
    down = [(4.6, 4.7, 4.4, 4.5)] + [(4.5, 4.5, 4.5, 4.5)] * 24     # -8 %
    gap8 = [(5.4, 5.5, 5.3, 5.4)] + [(5.4, 5.4, 5.4, 5.4)] * 24     # +8 %
    spy = [bar("SPY", d, 100 + 0.1 * i, 100 + 0.1 * i, 100 + 0.1 * i, 100 + 0.1 * i, 1e8) for i, d in enumerate(DAYS)]
    bars = (spy + mover("ERNU", up) + mover("ERNB", down) + mover("NOEA", gap8) + mover("GONE", gap8)
            + mover("INTR", gap8) + mover("LATE", gap8) + mover("FRGN", gap8) + mover("TODO", gap8))
    s = DAYS[SIGNAL]
    filings = [release("ERNU", 1, at(DAYS[SIGNAL - 1], 16, 10), DAYS[SIGNAL - 1], "e1"), tenq("ERNU", 1),
               release("ERNB", 2, at(s, 7, 0), s, "e2"), tenq("ERNB", 2), tenq("NOEA", 3),
               release("INTR", 4, at(s, 11, 0), s, "e4"), tenq("INTR", 4),
               release("LATE", 5, at(DAYS[SIGNAL + 1], 7), DAYS[SIGNAL - 1], "e5"), tenq("LATE", 5)]
    done = [fetched("ERNU", 1), fetched("ERNB", 2), fetched("NOEA", 3), fetched("GONE", None), fetched("INTR", 4),
            fetched("LATE", 5), fetched("FRGN", 6)]
    return lab(tmp_path / "lab.db", bars, filings, done)


def of(result, symbol, setup, rule="stop10_target20_5"):
    return [t for t in result.trades if t.symbol == symbol and t.setup == setup and t.rule == rule]


def test_earnings_reactions_and_their_controls_are_bought_at_the_open(tmp_path):
    conn = world(tmp_path)
    try:
        r, coverage = run_earnings_study(conn, RULES, SETTINGS.costs, 5.0, SINCE)
    finally:
        conn.close()
    assert (coverage["symbols_listed"], coverage["symbols_not_listed"], coverage["symbols_us_filers"]) == (6, 1, 5)
    assert coverage["releases"] == 4 and coverage["release:after_close"] == 1 and coverage["release:before_open"] == 1
    assert coverage["release:during_session"] == 1 and coverage["release:filed_another_day"] == 1
    up = of(r, "ERNU", "earn_gap_up10")[0]
    assert (up.signal, up.entry, up.entry_open) == (DAYS[SIGNAL], DAYS[SIGNAL], 5.6) and of(r, "ERNU", "earn_all")
    f = r.features[("ERNU", DAYS[SIGNAL])]
    assert (f.gap, f.prior, f.spy_up, f.timing) == (pytest.approx(0.12), 0.0, True, "after_close")
    assert of(r, "ERNB", "earn_gap_down5") and not of(r, "ERNB", "earn_gap_up5")
    assert r.features[("ERNB", DAYS[SIGNAL])].timing == "before_open"
    assert of(r, "NOEA", "gap_up5_no_earn") and of(r, "GONE", "gap_up5_unlisted")
    assert not [t for t in r.trades if t.symbol in ("INTR", "LATE") and t.setup != "baseline_open"]   # near a release
    assert not [t for t in r.trades if t.symbol == "FRGN" and t.setup != "baseline_open"]   # no 10-Q: no control
    assert coverage["symbols_not_fetched"] == 1                                     # TODO: not fetched yet
    assert not [t for t in r.trades if t.symbol == "TODO" and t.setup != "baseline_open"]   # not counted as unlisted


def test_the_report_and_the_commands(tmp_path):
    conn = world(tmp_path)
    try:
        r, coverage = run_earnings_study(conn, RULES, SETTINGS.costs, 5.0, SINCE)
    finally:
        conn.close()
    text = earnings_report(r, coverage, RULES, "stop10_target20_5", DAYS[30], SINCE)
    assert "Releases (8-K item 2.02): 4; with a reaction session: 1 before the open, 1 after the close" in text
    assert "| earn_gap_up5 | all | 1 | 1 |" in text and "## 2. earn_gap_down5 by condition" in text
    assert "| release | after the close | 1 |" in text and "## 3. What holds up" in text
    paths = Paths.default(root=ROOT, data_dir=tmp_path / "data")
    assert earnings_command(paths, None)[0] == 1                                     # no data/lab.db
    world(tmp_path / "data").close()
    code, lines = earnings_command(paths, DAYS[30])
    report = tmp_path / "data" / "reports" / "lab" / f"earnings-{dt.date.today()}-floor5.md"
    assert code == 0 and str(report) in lines[1] and report.exists()
    off = FakeSec({}, {})
    off.enabled = False
    assert filings_command(paths, edgar=off)[0] == 1                                 # no SEC contact: nothing done


def test_the_study_refuses_without_filings(tmp_path):
    conn = lab(tmp_path / "lab.db", flat("SPY", 100.0, days=DAYS) + flat("AAA", days=DAYS))
    try:
        with pytest.raises(ValueError, match="no SEC filings yet"):
            run_earnings_study(conn, RULES, SETTINGS.costs, 5.0, SINCE)
    finally:
        conn.close()
