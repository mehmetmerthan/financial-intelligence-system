"""End to end, offline (docs/versions/v0.md §13.1): a full run with the fake LLM and the fixture Finviz site, then
simulated later sessions that produce closes, outcomes for every horizon and a weekly scorecard."""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select

from company.app import EXIT_FAILED, EXIT_OK, Company, daily, measure, report_weekly
from company.core.board import Board
from company.core.clock import NY, FakeClock, load_calendar
from company.llm.providers.base import canonical_json
from company.llm.providers.fake import FakeProvider
from company.llm.providers.fake_responders import DRY_RUN_SCRIPTS, screener_specialist
from company.llm.replay import load_request
from company.services.database.repositories import Runs
from company.services.database.tables import (AssessmentRow, BaselineRow, LlmCallRow, OutcomeRow, PredictionRow,
                                              ScreenRow)
from company.services.finviz import FinvizGateway
from company.services.finviz.fetcher import mock_transport
from tests.support.finviz_site import ROOT, FixtureSite, fixture_rules
from tests.support.prices import ScriptedPrices

CAL = load_calendar(ROOT)
MONDAY = dt.datetime(2026, 10, 5, 8, 0, tzinfo=NY)
DAILY_MOVE = {"KOSS": 0.02, "MSFT": 0.005, "TDUP": -0.01, "SPY": 0.002}
START = {"KOSS": 3.0, "MSFT": 500.0, "TDUP": 1.0, "SPY": 700.0}


def synthetic_closes(first: dt.date, sessions: int) -> dict[tuple[str, dt.date], float]:
    out, d = {}, first
    for k in range(sessions):
        for t, move in DAILY_MOVE.items():
            out[(t, d)] = START[t] * (1 + move) ** k
        d = CAL.next_trading_day(d)
    return out


def company(tmp_path, scripts=None, at=MONDAY, prices=None):
    clock = FakeClock(at)
    finviz = FinvizGateway(ROOT, data_dir=tmp_path / "finviz", rules_path=fixture_rules(tmp_path),
                           transport=mock_transport(FixtureSite()), clock=clock.time, sleep=clock.sleep)
    c = Company.build(ROOT, data_dir=tmp_path / "data", clock=clock, finviz=finviz,
                      provider=FakeProvider(scripts or dict(DRY_RUN_SCRIPTS)), env_file=False, environ={})
    c.services["prices"] = prices or ScriptedPrices()
    return c


def test_a_full_day_then_eleven_mornings_of_closes_give_every_outcome_and_a_weekly_scorecard(tmp_path):
    prices = ScriptedPrices(synthetic_closes(dt.date(2026, 10, 5), 12))
    c = company(tmp_path, prices=prices)
    out = daily(c, calibration=True)
    assert out.exit_code == EXIT_OK, out.lines
    with c.db.session() as s:
        assert len(s.scalars(select(ScreenRow)).all()) == 1
        assert [a.ticker for a in s.scalars(select(AssessmentRow).order_by(AssessmentRow.id))] == ["KOSS", "MSFT",
                                                                                                    "TDUP"]
        assert [p.ticker for p in s.scalars(select(PredictionRow).order_by(PredictionRow.rank))] == ["KOSS", "MSFT",
                                                                                                    "TDUP"]
        assert s.scalars(select(BaselineRow)).one().tickers == ["KOSS", "MSFT", "SPY", "TDUP"]

    # the analyst's stored request rebuilds exactly what the provider received (replay, D38)
    with c.db.session() as s:
        call = s.scalars(select(LlmCallRow).where(LlmCallRow.agent == "news_analyst")).first()
        rebuilt = load_request(s, call.request_blobs)
    sent = [r for r in c.provider.requests if r.agent == "news_analyst"][0]
    assert canonical_json(rebuilt.head()) == canonical_json(sent.head()) and rebuilt.messages == sent.messages

    # eleven later mornings: Tuesday 2026-10-06 .. Tuesday 2026-10-20 (session 11 closes the 10-session horizon)
    day = dt.date(2026, 10, 6)
    for _ in range(11):
        c.clock.set(dt.datetime.combine(day, dt.time(8, 0), NY))
        m = measure(c)
        assert m.exit_code == EXIT_OK, m.lines
        day = CAL.next_trading_day(day)
    with c.db.session() as s:
        outcomes = s.scalars(select(OutcomeRow)).all()
        assert {o.status for o in outcomes} == {"measured"}
        assert len(outcomes) == (3 + 3 + 4) * 4                       # CEO, candidates, baseline x 4 horizons
        koss5 = s.scalars(select(OutcomeRow).where(OutcomeRow.subject_type == "prediction", OutcomeRow.ticker == "KOSS",
                                                   OutcomeRow.horizon == 5)).one()
        assert (koss5.entry_session, koss5.exit_session) == (dt.date(2026, 10, 5), dt.date(2026, 10, 12))
        assert koss5.ret == pytest.approx(1.02 ** 5 - 1) and koss5.excess == pytest.approx(1.02 ** 5 - 1.002 ** 5)
        spy_baseline = s.scalars(select(OutcomeRow).where(OutcomeRow.ticker == "SPY",
                                                          OutcomeRow.horizon == 5)).one()
        assert spy_baseline.excess == pytest.approx(0.0)

    c.clock.set(dt.datetime(2026, 10, 21, 8, 0, tzinfo=NY))
    w = report_weekly(c)
    text = w.report.read_text(encoding="utf-8")
    assert w.exit_code == EXIT_OK and w.report.name == "weekly-2026-W43.md"
    for part in ("# Haftalık karne", "Kohort c1", "Henüz hüküm yok", "Ana karşılaştırma (5 seans)", "CEO tahminleri",
                 "Rastgele kıyas grubu", "Analist kalibrasyonu", "Taramalar", "Maliyet", "| 3 / 3 |",
                 "### CEO tahminleri kanaate göre (5 seans)", "| 2 | 3 |", "### Fiyatlama durumuna göre (5 seans)",
                 "| katalizör yok | yukarı | 3 |", "| CEO tahmini, fiyatlama |"):
        assert part in text, part
    from company.departments.audit.scorecard import build
    with c.db.session() as s:
        (card,) = build(s, [1, 3, 5, 10], 5, 100, 0.95, 1)
    assert [(r["pricing_case"], r["direction"], r["n"]) for r in card.by_pricing_case] == [("no_catalyst", "up", 3)]
    assert [(r["pricing_case"], r["n"]) for r in card.picks_by_pricing_case] == [("no_catalyst", 3)]
    (row,) = card.by_conviction                                         # the fake CEO picks all three at conviction 2
    assert (row["conviction"], row["n"]) == (2, 3) and row["share_beat_spy"] == pytest.approx(2 / 3)
    assert row["mean_excess"] == pytest.approx(((1.02 ** 5) + (1.005 ** 5) + (0.99 ** 5)) / 3 - 1.002 ** 5)


def test_a_late_morning_after_the_screens_still_draws_the_baseline(tmp_path):
    holder = {}

    def screener(req):
        reply = screener_specialist(req)
        if reply.json is not None:                                    # the final answer: step 3 ends at 08:59:58
            holder["clock"].set(dt.datetime(2026, 10, 5, 8, 59, 58, tzinfo=NY))
        return reply

    c = company(tmp_path, scripts={**DRY_RUN_SCRIPTS, "screener_specialist": screener})
    holder["clock"] = c.clock
    out = daily(c, calibration=True)
    assert out.exit_code == EXIT_FAILED
    with c.db.session() as s:
        steps = {k: v.status for k, v in Runs.steps(s, out.run_id).items()}
        assert s.scalars(select(BaselineRow)).one().tickers
    assert steps[3] == "done" and steps[6] == "done" and steps[4] == "late" and steps[5] == "skipped"
    assert [r for r in c.provider.requests if r.agent == "ceo"] == []
    assert Board(c.db).latest(out.run_id, "decision.made").parsed().decision == "insufficient_input"
