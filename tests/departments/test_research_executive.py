"""Research (steps 3-4) and executive (step 5) offline: fake LLM, fixture Finviz, real configs and prompts."""
from __future__ import annotations

import datetime as dt
import json

import pytest
import yaml
from sqlalchemy import select

from company.core.clock import NY
from company.core.contracts import CandidatesProposed, OutcomesMeasured
from company.core.message import Message
from company.llm.providers.fake import FakeReply
from company.llm.providers.fake_responders import DRY_RUN_SCRIPTS, DRY_SCREEN, news_analyst, screener_specialist
from company.llm.replay import load_request
from company.services.database.repositories import Blobs
from company.services.database.tables import (AssessmentRow, CandidateRow, DecisionRow, LlmCallRow, PredictionRow,
                                              ScreenRow)
from tests.support.company import World
from tests.support.finviz_site import ROOT

UNIVERSE = yaml.safe_load((ROOT / "config" / "finviz_rules.yaml").read_text(encoding="utf-8"))["required_filters"]


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close()


def start(world):
    msg = Message.new(OutcomesMeasured(status="done"), author="runtime", run_id=world.run_id,
                      created_at=world.clock.now())
    with world.ctx.transaction("runtime") as tx:
        world.board.publish(tx.session, msg)
    return msg


def step3(world):
    world.board.subscribers("outcomes.measured")[0].handle(start(world), world.ctx)
    return world.board.latest(world.run_id, "candidates.proposed")


def step4(world):
    proposed = world.board.latest(world.run_id, "candidates.proposed")
    world.board.subscribers("candidates.proposed")[0].handle(proposed, world.ctx)
    return world.board.latest(world.run_id, "assessments.completed").parsed()


def step5(world):
    world.board.subscribers("assessments.completed")[0].handle(
        world.board.latest(world.run_id, "assessments.completed"), world.ctx)
    return world.board.latest(world.run_id, "decision.made").parsed()


# ---------------------------------------------------------------------------------------------- step 3
def test_screens_are_stored_and_the_accepted_attempt_is_the_baseline_universe(world):
    p: CandidatesProposed = step3(world).parsed()
    assert p.status == "done" and p.attempt == 1
    assert [c.ticker for c in p.candidates] == ["KOSS", "MSFT", "TDUP"]          # SPY skipped by the fake
    assert p.universe == ["KOSS", "MSFT", "SPY", "TDUP"]
    with world.db.session() as s:
        (screen,) = s.scalars(select(ScreenRow)).all()
        assert screen.accepted and screen.filters == DRY_RUN_FILTERS and len(screen.rows) == 4
        assert all(code in screen.urls[0] for code in UNIVERSE)            # the mandatory filters were applied
        assert (screen.total, screen.rows_loaded, screen.rows_dropped, screen.rows_dropped_empty) == (4, 4, 0, 0)
        assert screen.caller == "research.screen:r1:1:1" and screen.rationale
        assert [c.ticker for c in s.scalars(select(CandidateRow))] == ["KOSS", "MSFT", "TDUP"]
    first = world.fake.requests[0]
    assert {t.name for t in first.tools} == {"list_filters", "describe_filter", "find_option", "list_signals",
                                              "list_columns", "build_screen", "run_screen", "run_preset_screen"}
    presets = next(t for t in first.tools if t.name == "run_preset_screen")
    assert "large_cap_gainers" not in presets.description + str(presets.input_schema)   # conflicts with the rules
    assert "Stock screener tree" in first.system and "Mandate" in first.system and first.effort == "medium"
    assert world.ctx.finviz_used() == 1


DRY_RUN_FILTERS = DRY_SCREEN["filters"]


def tool_script(*steps):
    """Screener replies: tool calls in order, then the fake's final answer."""
    queue = list(steps)

    def reply(req):
        if queue and req.tool_choice == "auto":
            item = queue.pop(0)
            return item(req) if callable(item) else FakeReply(tool_uses=item)
        return screener_specialist(req)
    return reply


def last_results(req):
    return [json.loads(b["content"]) | {"_error": b.get("is_error", False)}
            for b in req.messages[-1]["content"] if b.get("type") == "tool_result"]


def test_a_short_list_is_filled_by_code_from_usable_rows_in_screen_order(tmp_path):
    """The candidate rule (owner 2026-10-26). On the fixture day (2026-10-05) MSFT ("1 hour") and TDUP ("Sep-29") have
    a headline from the last 7 days, KOSS ("Aug-27") does not: target = min(limit, 2) = 2. The specialist proposes
    KOSS and leaves TDUP out with a reason; the code adds MSFT, the first usable row not proposed."""
    def short(req):
        reply = screener_specialist(req)
        if reply.json is None:
            return reply
        sid = reply.json["screens"][0]["screen_id"]
        return FakeReply(json={**reply.json, "candidates": [{"ticker": "KOSS", "reason": "on the screen",
                                                             "screen_id": sid}],
                               "left_out": [{"ticker": "TDUP", "screen_id": sid, "reason": "fell 40 % on an offering"}]})
    w = World(tmp_path, scripts={**DRY_RUN_SCRIPTS, "screener_specialist": short})
    try:
        p = step3(w).parsed()
        assert [(c.ticker, c.added_by_code) for c in p.candidates] == [("KOSS", False), ("MSFT", True)]
        assert p.note.endswith("is 2; the specialist proposed 1; the code added 1 (MSFT)")
        assert p.left_out == [{"ticker": "TDUP", "screen_id": p.candidates[0].screen_id,
                               "reason": "fell 40 % on an offering"}]
        with w.db.session() as s:
            msft = s.scalars(select(CandidateRow).where(CandidateRow.ticker == "MSFT")).one()
            assert msft.added_by_code and msft.reason.startswith(
                "Added by code (the specialist proposed 1 of 2): row 2 of screen 1, newest headline 1 hour")
    finally:
        w.close()


def test_tool_limits_and_errors_go_back_to_the_model(tmp_path):
    seen = []

    def check(req):
        seen.append(last_results(req))
        return FakeReply(tool_uses=[("run_screen", {"url": "https://example.invalid/never-built"})])

    w = World(tmp_path, scripts={**DRY_RUN_SCRIPTS, "screener_specialist": tool_script(
        [("build_screen", {"filters": ["cap_nonsense"]}),
         ("build_screen", {"columns": list(range(1, 17))})],
        check,
        lambda req: (seen.append(last_results(req)), FakeReply(tool_uses=[("run_preset_screen",
                                                                            {"name": "top_gainers"})]))[1])})
    try:
        p = step3(w).parsed()
        bad_filter, too_many_columns = seen[0]
        assert bad_filter["_error"] and bad_filter["problem"] and bad_filter.get("suggestions") is not None
        assert too_many_columns["_error"] and "at most 15 columns" in too_many_columns["problem"]
        assert seen[1][0]["_error"] and "URL returned by build_screen" in seen[1][0]["problem"]
        assert p.status == "done" and p.screens[0].kind == "preset" and p.screens[0].preset == "top_gainers"
    finally:
        w.close()


def test_a_refused_screener_step_is_recorded(tmp_path):
    w = World(tmp_path, scripts={**DRY_RUN_SCRIPTS,
                                 "screener_specialist": [FakeReply(text="", stop_reason="refusal")]})
    try:
        p = step3(w).parsed()
        assert p.status == "failed" and "refused" in p.note and p.candidates == []
    finally:
        w.close()


def test_screener_respects_the_analyst_cutoff(tmp_path):
    w = World(tmp_path, at=dt.datetime(2026, 10, 5, 9, 0, tzinfo=NY))
    try:
        assert step3(w).parsed().status == "late" and w.fake.requests == []
    finally:
        w.close()


# ---------------------------------------------------------------------------------------------- step 4
def test_each_candidate_gets_prepared_data_a_stored_snapshot_and_one_assessment(world):
    step3(world)
    done = step4(world)
    assert done.status == "done" and done.assessed == ["KOSS", "MSFT", "TDUP"]
    assert world.ctx.finviz_used() == 1 + 3                     # one shared quote page per candidate
    with world.db.session() as s:
        rows = s.scalars(select(AssessmentRow).order_by(AssessmentRow.id)).all()
        assert [r.ticker for r in rows] == ["KOSS", "MSFT", "TDUP"]
        snap = json.loads(Blobs.get(s, rows[0].input_blob))
        assert set(snap["data"]) == {"quote", "news", "analyst_ratings", "insider"}
        assert snap["history"] == {"ticker": "KOSS", "earlier_assessments": [], "earlier_picks": []}
        assert all("news_link" not in n for n in snap["data"]["news"]["news"])
        assert "finviz.com" not in json.dumps(snap["data"])                # agents never see page URLs
        call = s.get(LlmCallRow, rows[0].llm_call_id)
        assert (call.agent, call.subject, call.model, call.effort) == ("news_analyst", "KOSS", "claude-fable-5-1",
                                                                       "high")
        req = load_request(s, call.request_blobs)                          # the complete input, for replay (D38)
        assert "Candidate: KOSS" in req.messages[0]["content"][0]["text"] and "Mandate" in req.system


def test_a_refused_or_failed_candidate_does_not_stop_the_others(tmp_path, caplog):
    replies = {"KOSS": FakeReply(text="", stop_reason="refusal")}

    def analyst(req):
        t = req.messages[0]["content"][0]["text"].split("Candidate: ")[1].split(".")[0]
        return replies.get(t) or news_analyst(req)

    w = World(tmp_path, scripts={**DRY_RUN_SCRIPTS, "news_analyst": analyst})
    try:
        step3(w)
        done = step4(w)
        assert done.failed == ["KOSS"] and done.assessed == ["MSFT", "TDUP"] and done.status == "done"
        koss = [m.parsed() for m in w.board.messages(w.run_id, "assessment.completed") if m.subject == "KOSS"][0]
        assert koss.status == "refused"
        assert any("candidate KOSS: refused" in r.getMessage() for r in caplog.records)   # logged, not only stored
    finally:
        w.close()


def test_candidates_after_the_cutoff_are_late_and_budget_stops_new_analysis(tmp_path):
    w = World(tmp_path)
    try:
        step3(w)
        w.clock.set(dt.datetime(2026, 10, 5, 9, 0, tzinfo=NY))
        done = step4(w)
        assert done.status == "late" and done.late == ["KOSS", "MSFT", "TDUP"]
    finally:
        w.close()
    w = World(tmp_path / "b")
    try:
        step3(w)
        analyst = w.agents["news_analyst"].worst_case_usd(25_000)
        w.llm.budget.daily_fuse_usd = analyst + w.ctx.plan.ceo_hold_back_usd - 0.01        # the CEO's share is kept
        done = step4(w)
        assert done.status == "budget_reached" and done.budget_skipped == ["KOSS", "MSFT", "TDUP"]
        assert not [r for r in w.fake.requests if r.agent == "news_analyst"]
    finally:
        w.close()


def test_resume_never_assesses_a_candidate_twice(tmp_path):
    crash = {"on": True}

    def analyst(req):
        if crash["on"] and "Candidate: MSFT" in req.messages[0]["content"][0]["text"]:
            raise RuntimeError("process killed")                     # an interruption in the middle of step 4
        return news_analyst(req)

    w = World(tmp_path, scripts={**DRY_RUN_SCRIPTS, "news_analyst": analyst})
    try:
        step3(w)
        with pytest.raises(RuntimeError):
            step4(w)
        crash["on"] = False
        done = step4(w)                                              # the rerun resumes
        assert done.assessed == ["KOSS", "MSFT", "TDUP"]
        assert [r.messages[0]["content"][0]["text"].split(".")[0] for r in w.fake.requests
                if r.agent == "news_analyst"] == ["Candidate: KOSS", "Candidate: MSFT", "Candidate: MSFT",
                                                  "Candidate: TDUP"]
        with w.db.session() as s:
            assert len(s.scalars(select(AssessmentRow)).all()) == 3
            open_call = s.scalars(select(LlmCallRow).where(LlmCallRow.status == "running")).one()
            assert open_call.subject == "MSFT" and open_call.reserved_usd > 0    # the reservation stays booked
    finally:
        w.close()


# ---------------------------------------------------------------------------------------------- step 5
def test_ceo_picks_only_assessed_tickers_and_the_decision_time_is_stored(world):
    step3(world)
    step4(world)
    d = step5(world)
    assert d.status == "done" and d.decision == "made" and [p.ticker for p in d.predictions] == ["KOSS", "MSFT",
                                                                                                 "TDUP"]
    assert d.decided_at == world.clock.now()
    with world.db.session() as s:
        dec = s.scalars(select(DecisionRow)).one()
        picks = s.scalars(select(PredictionRow).order_by(PredictionRow.rank)).all()
        assert dec.status == "made" and [p.rank for p in picks] == [1, 2, 3] and picks[0].horizon_sessions == 5
        assert s.get(LlmCallRow, dec.llm_call_id).max_tokens == 24000           # the agent's override


def test_ceo_needs_three_assessments(tmp_path):
    def analyst(req):
        if "Candidate: KOSS" in req.messages[0]["content"][0]["text"]:
            return news_analyst(req)
        return FakeReply(text="not json")
    w = World(tmp_path, scripts={**DRY_RUN_SCRIPTS, "news_analyst": analyst})
    try:
        step3(w)
        step4(w)
        d = step5(w)
        assert (d.status, d.decision) == ("skipped", "insufficient_input")
        assert not [r for r in w.fake.requests if r.agent == "ceo"]
    finally:
        w.close()


def test_ceo_answers_are_repaired_once_then_recorded(tmp_path):
    bad = {"predictions": [{"ticker": "AAPL", "direction": "up", "conviction": 3, "horizon_sessions": 5, "rank": 1,
                            "thesis": "x", "invalidation": "y", "rationale_tr": "z"}],
           "rejected_note": "-", "no_pick_reason": ""}
    w = World(tmp_path, scripts={**DRY_RUN_SCRIPTS, "ceo": [FakeReply(json=bad), FakeReply(json=bad)]})
    try:
        step3(w)
        step4(w)
        d = step5(w)
        assert (d.status, d.decision) == ("failed", "failed") and "not one of today's" in d.note
        repair = w.fake.requests[-1]
        assert "failed these checks" in repair.messages[-1]["content"][0]["text"]
    finally:
        w.close()


def test_a_refused_ceo_call_is_a_recorded_failure(tmp_path):
    w = World(tmp_path, scripts={**DRY_RUN_SCRIPTS, "ceo": [FakeReply(text="", stop_reason="refusal")]})
    try:
        step3(w)
        step4(w)
        d = step5(w)
        assert (d.status, d.decision) == ("failed", "failed") and "refused" in d.note
    finally:
        w.close()


def test_the_ceo_sees_the_assessments_and_ticker_history_only(world):
    step3(world)
    step4(world)
    step5(world)
    req = [r for r in world.fake.requests if r.agent == "ceo"][0]
    text = req.messages[0]["content"][0]["text"]
    assert "Today's assessments" in text and "history with these tickers" in text
    assert "scorecard" not in text.lower() and req.effort == "high"


# ---------------------------------------------------------------------------------------------- data quality guards
def without_news_table(ticker):
    from bs4 import BeautifulSoup
    from tests.support.finviz_site import QUOTE_FIXTURES, html
    soup = BeautifulSoup(html(QUOTE_FIXTURES[ticker][0]), "lxml")
    soup.select_one("#news-table").decompose()
    return str(soup)


def test_one_page_without_news_is_just_no_news(tmp_path):
    from tests.support.finviz_site import FixtureSite
    site = FixtureSite()
    site.quote_override["KOSS"] = without_news_table("KOSS")
    w = World(tmp_path, site=site)
    try:
        step3(w)
        done = step4(w)
        assert done.status == "done" and done.assessed == ["KOSS", "MSFT", "TDUP"]
        assert done.news_table_missing == ["KOSS"] and done.quote_pages == 3 and done.parse_warnings == {}
        koss = [r for r in w.fake.requests if r.agent == "news_analyst"][0]
        assert "news_table_missing" in koss.messages[0]["content"][0]["text"]
    finally:
        w.close()


def test_most_pages_without_news_is_a_probable_layout_change_and_fails_the_step(tmp_path, caplog):
    from tests.support.finviz_site import FixtureSite
    site = FixtureSite()
    for t in ("KOSS", "MSFT", "TDUP"):
        site.quote_override[t] = without_news_table(t)
    w = World(tmp_path, site=site)
    try:
        step3(w)
        done = step4(w)
        assert done.status == "failed" and done.note.startswith("probable Finviz layout change: 3 of 3")
        assert done.assessed == ["KOSS", "MSFT"] and done.failed == ["TDUP"]
        assert len([r for r in w.fake.requests if r.agent == "news_analyst"]) == 2    # no spend on the third
        assert any("probable Finviz layout change" in r.getMessage() for r in caplog.records)
    finally:
        w.close()


# ---------------------------------------------------------------------------------------------- CEO rules (2026-10-10)
def test_the_rejected_note_is_stored_once_for_the_day(world):
    step3(world)
    step4(world)
    d = step5(world)
    assert d.status == "done" and d.rejected_note == "fake answer (dry run)."
    with world.db.session() as s:
        assert s.scalars(select(DecisionRow)).one().rejected_note == "fake answer (dry run)."


def test_a_pick_the_analyst_did_not_rate_up_is_repaired_once_then_recorded(tmp_path):
    def analyst(req):
        reply = news_analyst(req)
        if "Candidate: TDUP" in req.messages[0]["content"][0]["text"]:
            reply.json["direction"] = "down"
        return reply
    pick = {"ticker": "TDUP", "direction": "up", "conviction": 3, "horizon_sessions": 5, "rank": 1, "thesis": "x",
            "invalidation": "y", "rationale_tr": "z"}
    bad = {"predictions": [pick], "rejected_note": "", "no_pick_reason": ""}
    w = World(tmp_path, scripts={**DRY_RUN_SCRIPTS, "news_analyst": analyst,
                                 "ceo": [FakeReply(json=bad), FakeReply(json=bad)]})
    try:
        step3(w)
        step4(w)
        d = step5(w)
        assert (d.status, d.decision) == ("failed", "failed")
        assert "TDUP: the analyst rated it down; only candidates rated up can be picked (KOSS, MSFT)" in d.note
    finally:
        w.close()


# ---------------------------------------------------------------------------------------------- evidence (2026-10-10)
def test_evidence_that_quotes_no_input_headline_is_repaired_once_then_recorded(tmp_path):
    def analyst(req):
        reply = news_analyst(req)
        if "Candidate: TDUP" in req.messages[0]["content"][0]["text"]:
            reply.json["evidence"] = [{"headline": "ThredUp posts record backlog", "date": "2026-10-01",
                                       "source": "GlobeNewswire", "article": "", "quote": "", "why": "invented"}]
        return reply
    w = World(tmp_path, scripts={**DRY_RUN_SCRIPTS, "news_analyst": analyst})
    try:
        step3(w)
        done = step4(w)
        assert done.assessed == ["KOSS", "MSFT"] and done.failed == ["TDUP"]
        tdup = [r for r in w.fake.requests
                if r.agent == "news_analyst" and "TDUP" in r.messages[0]["content"][0]["text"]]
        assert len(tdup) == 2 and "no headline in the input reads 'ThredUp posts record backlog'" in \
            tdup[1].messages[-1]["content"][0]["text"]                     # the one repair, then a recorded failure
    finally:
        w.close()


def test_a_real_headline_with_its_date_is_accepted(tmp_path):
    def analyst(req):
        reply = news_analyst(req)
        if "Candidate: TDUP" in req.messages[0]["content"][0]["text"]:
            reply.json["evidence"] = [{"headline": "ThredUp Expands Into Live Shopping with Whatnot",
                                       "date": "2026-09-29", "source": "GlobeNewswire", "article": "", "quote": "",
                                       "why": "a new channel"}]
        return reply
    w = World(tmp_path, scripts={**DRY_RUN_SCRIPTS, "news_analyst": analyst})
    try:
        step3(w)
        assert step4(w).assessed == ["KOSS", "MSFT", "TDUP"]
    finally:
        w.close()
