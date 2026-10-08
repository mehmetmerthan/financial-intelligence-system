"""Memory brief (D34): ticker-level history only, outcomes as measured at decision time, current run excluded."""
from __future__ import annotations

import datetime as dt

import pytest

from company.core.clock import NY
from company.core.config import MemoryConfig
from company.services.database.engine import Database
from company.services.database.repositories import Blobs, Runs
from company.services.database.tables import AssessmentRow, CandidateRow, LlmCallRow, OutcomeRow, ScreenRow
from company.services.memory.briefs import MemoryService

D1 = dt.datetime(2026, 10, 1, 8, 30, tzinfo=NY)
FLAGS = MemoryConfig(ticker_history=True, track_record=False, screen_performance=False, history_items=5)


@pytest.fixture
def db(tmp_path):
    d = Database.for_file(tmp_path / "company.db")
    d.create_schema()
    yield d
    d.dispose()


def assessment(s, run_id, ticker, at):
    Runs.create(s, id=run_id, kind="daily", trading_date=at.date(), slot=True, started_at=at)
    screen = ScreenRow(run_id=run_id, attempt=1, n=1, caller=f"c:{run_id}", created_at=at)
    call = LlmCallRow(run_id=run_id, agent="news_analyst", provider="fake", model="fake", max_tokens=1, timeout_s=1,
                      started_at=at)
    s.add_all([screen, call])
    s.flush()
    cand = CandidateRow(run_id=run_id, ticker=ticker, reason="r", screen_id=screen.id)
    s.add(cand)
    s.flush()
    a = AssessmentRow(run_id=run_id, candidate_id=cand.id, ticker=ticker, direction="up", confidence=4,
                      expected_move="medium", news_verdict="genuine", catalyst="c", evidence=[], red_flags=[],
                      thesis_breakers=[], summary="s", input_blob=Blobs.put(s, "{}"), llm_call_id=call.id,
                      assessed_at=at)
    s.add(a)
    s.flush()
    return a


def outcome(s, a, horizon, measured_at, status="measured", ret=0.05, excess=0.03):
    s.add(OutcomeRow(run_id=a.run_id, subject_type="candidate", subject_id=a.id, ticker=a.ticker, horizon=horizon,
                     subject_at=a.assessed_at, entry_session=D1.date(), exit_session=D1.date(), entry_price=1,
                     exit_price=1.05, ret=ret, spy_return=0.02, excess=excess, status=status, flags=[],
                     measured_at=measured_at))


def test_history_shows_outcomes_known_at_decision_time_and_excludes_this_run(db):
    now = dt.datetime(2026, 10, 8, 8, 30, tzinfo=NY)
    with db.session() as s:
        a = assessment(s, "old", "KOSS", D1)
        outcome(s, a, 1, D1 + dt.timedelta(days=2))
        outcome(s, a, 5, now + dt.timedelta(days=1))                         # measured later: not known yet
        outcome(s, a, 3, D1 + dt.timedelta(days=4), status="missing_data", ret=None, excess=None)
        assessment(s, "today", "KOSS", now)
        assessment(s, "other", "MSFT", D1 + dt.timedelta(days=1))
    brief = MemoryService(db, FLAGS).ticker_history("KOSS", now, exclude_run_id="today")
    (only,) = brief["earlier_assessments"]
    assert only["session"] == "2026-10-01" and only["confidence"] == 4
    assert only["outcomes"] == {"1_sessions": {"return_pct": 5.0, "excess_pct": 3.0}, "3_sessions": "missing_data",
                                "5_sessions": "pending"}
    assert brief["earlier_picks"] == []


def test_aggregate_briefs_are_off_in_v0(db):
    m = MemoryService(db, FLAGS)
    assert m.track_record(D1) is None and m.screen_performance(D1) is None
    off = MemoryService(db, FLAGS.model_copy(update={"ticker_history": False}))
    assert off.ticker_history("KOSS", D1, "x") is None
    with pytest.raises(NotImplementedError, match="D34"):
        MemoryService(db, FLAGS.model_copy(update={"track_record": True})).track_record(D1)
