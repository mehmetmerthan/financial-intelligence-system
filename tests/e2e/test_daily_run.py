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


def shadow_risk() -> list:
    """The default departments with the Risk step in shadow mode: the synthetic bars trade about $1,000-500,000 a day,
    so in veto mode (D60) the thin-liquidity rule would remove KOSS and TDUP."""
    from company.departments.audit.department import Audit
    from company.departments.executive.department import Executive
    from company.departments.research.department import Research
    from company.departments.risk.department import Risk
    from company.departments.risk.rules import RiskSettings
    shadow = RiskSettings.load(ROOT / "config" / "risk.yaml").model_copy(update={"mode": "shadow"})
    return [Audit(), Research(), Executive(), Risk(shadow)]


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
    # without Alpaca there are no trade outcomes: the cohort's primary measure is close to close (D51)
    for part in ("# Haftalık karne", "Kohort c1", "Henüz hüküm yok", "Ana karşılaştırma (5 seans, kapanıştan kapanışa)",
                 "CEO tahminleri", "Rastgele kıyas grubu", "Analist kalibrasyonu", "Taramalar", "Maliyet", "| 3 / 3 |",
                 "### CEO tahminleri kanaate göre (5 seans, kapanıştan kapanışa)", "| 2 | 3 |",
                 "### Fiyatlama durumuna göre (5 seans, kapanıştan kapanışa)",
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


def synthetic_bars(first: dt.date, sessions: int, differ: dict | None = None, base: dt.date = dt.date(2026, 10, 5)) -> dict:
    """Alpaca's daily bars for the synthetic closes (the same close as Finviz on every session, counted from `base`):
    each session opens 1 % below its close (a +1 % day-1 move); `differ` {(ticker, date): factor} moves Alpaca's close
    away from Finviz's for the cross-check."""
    out, d, k = {}, first, 0
    while d < base:
        d, k = CAL.next_trading_day(d), k - 1
    d = first
    for n in range(sessions):
        for t, move in DAILY_MOVE.items():
            close = START[t] * (1 + move) ** (k + n)
            out[(t, d)] = (close / 1.01, close * (differ or {}).get((t, d), 1.0))
        d = CAL.next_trading_day(d)
    return out


def test_news_texts_and_alpaca_open_and_close_through_a_full_day_and_eleven_mornings(tmp_path):
    """D46 and D47 end to end, offline: the analysts read texts (fake browser and the fixture site's Finviz-hosted
    articles), the review shows them, the report has the coverage and Alpaca lines; Alpaca fills a close Finviz missed,
    flags a close that differs, and the open-based measures come out next to the close-to-close ones."""
    from company.departments.audit.review import write_review
    from company.services.database.tables import NewsArticleRow, OpenOutcomeRow, PriceBarRow, TradeOutcomeRow
    from tests.support.alpaca import FakeAlpaca, alpaca_client

    finviz_closes = synthetic_closes(dt.date(2026, 10, 5), 12)
    del finviz_closes[("TDUP", dt.date(2026, 10, 7))]                  # Finviz misses one close: Alpaca fills it
    clock = FakeClock(MONDAY)
    finviz = FinvizGateway(ROOT, data_dir=tmp_path / "finviz", rules_path=fixture_rules(tmp_path),
                           transport=mock_transport(FixtureSite()), clock=clock.time, sleep=clock.sleep)
    fake = FakeAlpaca(synthetic_bars(dt.date(2026, 10, 2), 14, {("MSFT", dt.date(2026, 10, 6)): 1.01}))
    c = Company.build(ROOT, data_dir=tmp_path / "data", clock=clock, finviz=finviz,
                      provider=FakeProvider(dict(DRY_RUN_SCRIPTS)), env_file=False, environ={},
                      bars=alpaca_client(fake, clock.now), departments=shadow_risk())   # the thin names stay in
    c.services["prices"] = ScriptedPrices(finviz_closes)
    out = daily(c, calibration=True)
    assert out.exit_code == EXIT_OK, out.lines
    with c.db.session() as s:
        arts = list(s.scalars(select(NewsArticleRow)))
    assert arts and {a.method for a in arts} <= {"gateway", "browser"}
    review = write_review(c.db, tmp_path / "reviews", out.run_id).read_text(encoding="utf-8")
    assert "#### News reading (full texts)" in review and f"##### {arts[0].ref} — " in review
    assert arts[0].text.splitlines()[0] in review and "| Article | Quote |" in review
    assert "Outcome per site tried (no site is skipped in advance; a wall is recorded): " in review
    assert ", texts lost to a crash: none." in review and "; Chrome starts " in review      # the run's browser
    report = out.report.read_text(encoding="utf-8")
    assert "## Haber kapsamı" in report and "Taze başlık" in report and "Okuma süresi" in report
    assert "- Tarayıcı: Chrome başlatma " in report and "metni kaybolan başlık: yok." in report
    assert "- Alpaca günlük çubukları" in report

    day = dt.date(2026, 10, 6)
    for _ in range(11):
        c.clock.set(dt.datetime.combine(day, dt.time(8, 0), NY))
        m = measure(c)
        assert m.exit_code == EXIT_OK, m.lines
        day = CAL.next_trading_day(day)
    with c.db.session() as s:
        closes = list(s.scalars(select(OutcomeRow)))
        opens = list(s.scalars(select(OpenOutcomeRow)))
        tdup = s.scalars(select(PriceBarRow).where(PriceBarRow.ticker == "TDUP",
                                                   PriceBarRow.session == dt.date(2026, 10, 7))).one()
        msft = s.scalars(select(PriceBarRow).where(PriceBarRow.ticker == "MSFT",
                                                   PriceBarRow.session == dt.date(2026, 10, 6))).one()
        koss5 = s.scalars(select(OpenOutcomeRow).where(OpenOutcomeRow.subject_type == "prediction",
                                                       OpenOutcomeRow.ticker == "KOSS",
                                                       OpenOutcomeRow.horizon == 5)).one()
        koss0 = s.scalars(select(OpenOutcomeRow).where(OpenOutcomeRow.subject_type == "prediction",
                                                       OpenOutcomeRow.ticker == "KOSS",
                                                       OpenOutcomeRow.horizon == 0)).one()
        trades = list(s.scalars(select(TradeOutcomeRow)))
        koss_trade = s.scalars(select(TradeOutcomeRow).where(TradeOutcomeRow.subject_type == "prediction",
                                                             TradeOutcomeRow.ticker == "KOSS",
                                                             TradeOutcomeRow.rule == "stop10_target20_5")).one()
    assert {o.status for o in closes} == {"measured"} and len(closes) == (3 + 3 + 4) * 4
    assert {o.status for o in opens} == {"measured"} and len(opens) == (3 + 3 + 4) * 5   # day 1 and 4 horizons
    assert tdup.close_source == "alpaca.sip.daily_bar"                  # filled, so TDUP's outcomes are measured
    assert msft.close_check == "differs" and msft.close_diff_pct == pytest.approx(1.0)
    assert koss0.ret == pytest.approx(0.01) and koss0.excess == pytest.approx(0.0)
    assert koss5.ret == pytest.approx(1.01 * 1.02 ** 5 - 1)
    assert koss5.excess == pytest.approx(1.01 * (1.02 ** 5 - 1.002 ** 5))
    # D51: every subject under every rule of config/measurement.yaml; KOSS rises 2 % a day, never to its +20 % target
    assert {o.status for o in trades} == {"measured"} and len(trades) == (3 + 3 + 4) * 3
    assert (koss_trade.exit_reason, koss_trade.exit_at) == ("time", dt.date(2026, 10, 12))
    assert koss_trade.gross_ret == pytest.approx(koss5.ret)                 # the open-based return to the same close
    assert koss_trade.cost == pytest.approx(2 * (0.50 + 0.50) / 100)        # under $5; about $3,000 traded on Friday
    assert koss_trade.ret == pytest.approx(koss5.ret - koss_trade.cost)
    c.clock.set(dt.datetime(2026, 10, 21, 8, 0, tzinfo=NY))
    weekly = report_weekly(c).report.read_text(encoding="utf-8")
    assert "### Açılış bazlı ölçüler (ek ölçü, D47)" in weekly and "| 1. gün |" in weekly
    assert "### Ana karşılaştırma (işlem kuralı stop10_target20_5, net)" in weekly
    assert "### İşlem kuralları (net, maliyet düşülmüş)" in weekly and "| stop10_target20_5 (ana) |" in weekly
    assert "## Haber siteleri: gözlenen sonuç (tüm çalıştırmalar)" in weekly and "| Site | Deneme |" in weekly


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


def test_the_risk_veto_keeps_vetoed_candidates_from_the_analyst_and_the_ceo(tmp_path):
    """D60 end to end, offline: step 8 runs before step 4; a candidate a veto rule matches (here KOSS and TDUP, about
    $3,000 and $1,000 traded on Friday: thin liquidity) is recorded `vetoed`, gets no analyst call and cannot be
    picked; the report shows the veto."""
    from tests.support.alpaca import FakeAlpaca, alpaca_client

    clock = FakeClock(MONDAY)
    finviz = FinvizGateway(ROOT, data_dir=tmp_path / "finviz", rules_path=fixture_rules(tmp_path),
                           transport=mock_transport(FixtureSite()), clock=clock.time, sleep=clock.sleep)
    c = Company.build(ROOT, data_dir=tmp_path / "data", clock=clock, finviz=finviz,
                      provider=FakeProvider(dict(DRY_RUN_SCRIPTS)), env_file=False, environ={},
                      bars=alpaca_client(FakeAlpaca(synthetic_bars(dt.date(2026, 10, 2), 3)), clock.now))
    c.services["prices"] = ScriptedPrices(synthetic_closes(dt.date(2026, 10, 5), 1))
    out = daily(c, calibration=True)
    board = Board(c.db)
    results = {m.subject: m.parsed() for m in board.messages(out.run_id, "assessment.completed")}
    assert {t: r.status for t, r in results.items()} == {"KOSS": "vetoed", "MSFT": "assessed", "TDUP": "vetoed"}
    assert results["KOSS"].note.startswith("vetoed by the Risk rules: thin_liquidity: average dollar volume $")
    summary = board.latest(out.run_id, "assessments.completed").parsed()
    assert (summary.assessed, summary.vetoed) == (["MSFT"], ["KOSS", "TDUP"])
    assert len([r for r in c.provider.requests if r.agent == "news_analyst"]) == 1
    with c.db.session() as s:
        steps = Runs.steps(s, out.run_id)
        assert steps[8].status == "done" and steps[8].started_at <= steps[4].started_at
        assert [a.ticker for a in s.scalars(select(AssessmentRow))] == ["MSFT"]
    assert board.latest(out.run_id, "decision.made").parsed().decision == "insufficient_input"
    report = out.report.read_text(encoding="utf-8")
    assert "## Risk kontrolü (veto modu)" in report and "veto edilen aday 2;" in report
    assert "| KOSS |" in report and "risk vetosu" in report
