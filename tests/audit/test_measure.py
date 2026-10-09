"""Close-to-close measurement (D30, D37) and audit steps 1-2, offline."""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select

from company.core.clock import NY, load_calendar
from company.departments.audit.measure import capture_targets, measure
from company.services.database.engine import Database
from company.services.database.repositories import Blobs, Runs
from company.services.database.tables import (AssessmentRow, BaselineRow, CandidateRow, DecisionRow, LlmCallRow,
                                              OutcomeRow, PredictionRow, PriceBarRow, PriceCaptureRow, ScreenRow)
from company.services.prices.finviz_source import FinvizPriceSource
from tests.support.finviz_site import ROOT

CAL = load_calendar(ROOT)
D = dt.date.fromisoformat
H = [1, 3, 5, 10]


def ny(s):
    return dt.datetime.fromisoformat(s).replace(tzinfo=NY)


@pytest.fixture
def db(tmp_path):
    d = Database.for_file(tmp_path / "company.db")
    d.create_schema()
    yield d
    d.dispose()


def prediction(s, ticker, decided_at, run_id="r1"):
    Runs.create(s, id=run_id, kind="daily", trading_date=CAL.first_open_after(decided_at), slot=True,
                started_at=decided_at)
    screen = ScreenRow(run_id=run_id, attempt=1, n=1, caller=f"c:{run_id}", created_at=decided_at)
    call = LlmCallRow(run_id=run_id, agent="x", provider="fake", model="fake", max_tokens=1, timeout_s=1,
                      started_at=decided_at)
    s.add_all([screen, call])
    s.flush()
    cand = CandidateRow(run_id=run_id, ticker=ticker, reason="r", screen_id=screen.id)
    s.add(cand)
    s.flush()
    a = AssessmentRow(run_id=run_id, candidate_id=cand.id, ticker=ticker, direction="up", confidence=3,
                      expected_move="small", news_verdict="genuine", catalyst="c", evidence=[], red_flags=[],
                      thesis_breakers=[], summary="s", input_blob=Blobs.put(s, "{}"), llm_call_id=call.id,
                      assessed_at=decided_at)
    d = DecisionRow(run_id=run_id, status="made", decided_at=decided_at)
    s.add_all([a, d])
    s.flush()
    p = PredictionRow(decision_id=d.id, run_id=run_id, assessment_id=a.id, ticker=ticker, direction="up", conviction=3,
                      horizon_sessions=5, rank=1, thesis="t", invalidation="i", rationale_tr="r", rejected_note="-")
    s.add(p)
    s.add(BaselineRow(run_id=run_id, tickers=[ticker, "ZZZ"], seed=1, universe_size=2, drawn_at=decided_at))
    s.flush()
    return p


def closes(s, data, captured=None):
    """data: {session: {ticker: close}} -> one capture per session (requested = its tickers)."""
    for session, by_ticker in data.items():
        cap = PriceCaptureRow(run_id=None, session=D(session), source="test", requested=sorted(by_ticker),
                              returned=sorted(t for t, v in by_ticker.items() if v is not None), failed_chunks=[],
                              session_state="premarket", captured_at=captured or ny(f"{session}T08:00"))
        s.add(cap)
        s.flush()
        for t, v in by_ticker.items():
            if v is not None:
                s.add(PriceBarRow(ticker=t, session=D(session), close=v, capture_id=cap.id))


def outcome(s, subject_type, horizon, ticker="KOSS"):
    return s.scalars(select(OutcomeRow).where(OutcomeRow.subject_type == subject_type, OutcomeRow.horizon == horizon,
                                              OutcomeRow.ticker == ticker)).one()


def test_close_to_close_from_the_first_session_after_the_decision(db):
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))                  # Monday pre-market -> entry = Monday's close
        closes(s, {"2026-10-05": {"KOSS": 4.00, "SPY": 700.0}, "2026-10-06": {"KOSS": 4.40, "SPY": 707.0}})
        counts = measure(s, CAL, ny("2026-10-07T08:00"), H)
        o = outcome(s, "prediction", 1)
        assert (o.entry_session, o.exit_session, o.status) == (D("2026-10-05"), D("2026-10-06"), "measured")
        assert o.ret == pytest.approx(0.10) and o.spy_return == pytest.approx(0.01) and o.excess == pytest.approx(0.09)
        assert o.measured_at == ny("2026-10-07T08:00") and o.flags == []
        assert outcome(s, "prediction", 3).status == "pending"         # exit Thursday: not captured yet
        assert outcome(s, "candidate", 1).status == "measured" and outcome(s, "baseline", 1).status == "measured"
        assert outcome(s, "baseline", 1, ticker="ZZZ").status == "missing_data"   # no close, capture time passed
        assert counts["measured"] == 3 and counts["pending"] > 0


def test_a_decision_after_the_open_enters_on_the_next_session(db):
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T09:45"))
        measure(s, CAL, ny("2026-10-05T10:00"), H)
        assert outcome(s, "prediction", 5).entry_session == D("2026-10-06")
        assert outcome(s, "prediction", 5).exit_session == D("2026-10-13")


def test_holidays_are_skipped_inside_a_horizon(db):
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-11-25T08:00"))                  # entry Wed; Thanksgiving Thu is closed
        measure(s, CAL, ny("2026-11-25T08:05"), H)
        assert outcome(s, "prediction", 1).exit_session == D("2026-11-27")


def test_a_missed_morning_run_makes_that_close_missing_data_forever(db):
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        measure(s, CAL, ny("2026-10-06T09:31"), H)                     # Tuesday's capture window has passed
        o = outcome(s, "prediction", 5)
        assert o.status == "missing_data" and o.ret is None
        closes(s, {"2026-10-05": {"KOSS": 4.0, "SPY": 700.0}})          # arrives too late: nothing changes
        measure(s, CAL, ny("2026-10-20T08:00"), H)
        assert outcome(s, "prediction", 5).status == "missing_data"


def test_ticker_missing_needs_a_capture_that_worked(db):
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        closes(s, {"2026-10-05": {"KOSS": None, "SPY": 700.0}})         # requested, Finviz returned no row
        measure(s, CAL, ny("2026-10-06T08:00"), H)
        assert outcome(s, "prediction", 1).status == "ticker_missing"


def test_moves_beyond_60_percent_and_gaps_are_flagged(db):
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))
        closes(s, {"2026-10-05": {"KOSS": 1.00, "SPY": 700.0}, "2026-10-06": {"KOSS": 1.70, "SPY": 701.0},
                   "2026-10-08": {"KOSS": 1.80, "SPY": 702.0}})        # 2026-10-07 never captured
        measure(s, CAL, ny("2026-10-09T08:00"), H)
        o = outcome(s, "prediction", 3)
        assert o.status == "measured" and o.flags == ["move_over_60pct", "closes_incomplete"]


def test_capture_targets_are_open_subjects_plus_spy(db):
    with db.session() as s:
        prediction(s, "KOSS", ny("2026-10-05T08:30"))                  # window 2026-10-05 .. 2026-10-20
        assert capture_targets(s, CAL, D("2026-10-02"), H) == ["SPY"]  # before the entry session
        assert capture_targets(s, CAL, D("2026-10-05"), H) == ["KOSS", "SPY", "ZZZ"]
        measure(s, CAL, ny("2026-10-30T08:00"), H)                     # everything lost by now: all final
        assert capture_targets(s, CAL, D("2026-10-06"), H) == ["SPY"]


def test_finviz_price_source_returns_prev_close_only(tmp_path):
    from company.services.finviz import FinvizGateway
    from company.services.finviz.fetcher import mock_transport
    from tests.support.finviz_site import QUOTE_FIXTURES, Clock, FixtureSite, captured

    clock = Clock(captured(QUOTE_FIXTURES["MSFT"][0]))
    gw = FinvizGateway(ROOT, data_dir=tmp_path / "d", transport=mock_transport(FixtureSite()), clock=clock,
                       sleep=clock.sleep)
    cap = FinvizPriceSource(gw).capture(["MSFT", "KOSS", "ZZZZ"], D("2026-10-02"))
    assert cap.closes == {"MSFT": 517.53, "KOSS": 3.86} and cap.missing == ["ZZZZ"]   # fixture's Prev Close values
