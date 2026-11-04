"""`company ask` offline (D54): the owner's request, read by every agent, run with the real model settings on the fake
provider and the fixture site, in the production database (run kind `ask`), measured like a daily run, outside the
daily scorecard, cohort and memory brief, and refused in the scheduled daily run's window."""
from __future__ import annotations

import datetime as dt

import filelock
import pytest
from sqlalchemy import select

from company.app import (ASK_DAY_NOTE, ASK_MAX_CHARS, EXIT_FAILED, EXIT_OK, EXIT_REFUSED, Company, ask, daily)
from company.core.clock import NY, FakeClock
from company.departments.audit.measure import subjects
from company.llm.providers.fake import FakeProvider
from company.llm.providers.fake_responders import DRY_RUN_SCRIPTS
from company.services.database.repositories import Runs, cohort_labels
from company.services.database.tables import PredictionRow, RunRow
from company.services.finviz import FinvizGateway
from company.services.finviz.fetcher import mock_transport
from tests.support.finviz_site import ROOT, FixtureSite, fixture_rules

MONDAY_EVENING = dt.datetime(2026, 10, 5, 18, 0, tzinfo=NY)        # after the close: allowed
REQUEST = "Biotech names under $10 with an FDA decision this week; nothing that needs a financing."


def make(tmp_path, at=MONDAY_EVENING, provider="fake"):
    clock = FakeClock(at)
    finviz = FinvizGateway(ROOT, data_dir=tmp_path / "finviz", rules_path=fixture_rules(tmp_path),
                           transport=mock_transport(FixtureSite()), clock=clock.time, sleep=clock.sleep)
    fake = FakeProvider(dict(DRY_RUN_SCRIPTS)) if provider == "fake" else None
    c = Company.build(ROOT, data_dir=tmp_path / "data", clock=clock, finviz=finviz, provider=fake, env_file=False,
                      environ={})
    return c, fake


def first_task(fake, agent):
    req = next(r for r in fake.requests if r.agent == agent)
    return req.messages[0]["content"][0]["text"]


def test_an_ask_runs_the_firm_on_the_request_in_the_production_database(tmp_path):
    c, fake = make(tmp_path)
    out = ask(c, f"  {REQUEST}\n  ")
    assert out.exit_code == EXIT_OK, out.lines
    assert c.paths.db_file.name == "company.db"
    with c.db.session() as s:
        (run,) = s.scalars(select(RunRow)).all()
        steps = {k: v.status for k, v in Runs.steps(s, run.id).items()}
        picks = list(s.scalars(select(PredictionRow).where(PredictionRow.run_id == run.id)))
    assert (run.kind, run.slot, run.cohort_key, run.status) == ("ask", False, "", "completed")
    assert run.config_snapshot["ask"]["request"] == REQUEST and run.config_snapshot["ask"]["max_candidates"] == 8
    assert steps == {0: "done", 1: "skipped", 2: "skipped", 3: "done", 6: "done", 4: "done", 5: "done", 8: "skipped"}
    for agent in ("screener_specialist", "news_analyst", "ceo"):
        task = first_task(fake, agent)
        assert f"The request: {REQUEST}" in task and "the trade plan still apply" in task, agent
    assert picks and any(line.startswith(f"  pick 1: {picks[0].ticker} up") for line in out.lines)
    folder = tmp_path / "data" / "reports" / "asks"
    assert sorted(p.name for p in folder.iterdir()) == [f"ask-{run.id}.md", f"review-{run.id}.md"]
    assert "istek: sahibin talebi" in (folder / f"ask-{run.id}.md").read_text(encoding="utf-8")
    review = (folder / f"review-{run.id}.md").read_text(encoding="utf-8")
    assert review.startswith(f"# Ask review — run `{run.id}`") and REQUEST in review


def test_an_ask_is_measured_but_stays_out_of_the_daily_cohort(tmp_path):
    c, _ = make(tmp_path)
    out = ask(c, REQUEST)
    with c.db.session() as s:
        kinds = {x.type for x in subjects(s) if x.run_id == out.run_id}
        assert kinds == {"prediction", "candidate", "baseline"}
        assert cohort_labels(s) == {}
    assert (tmp_path / "data" / "reports" / "asks").is_dir() and not (tmp_path / "data" / "reports" / "daily").exists()


def test_a_weekend_ask_says_the_prices_are_the_last_sessions(tmp_path):
    c, fake = make(tmp_path, at=dt.datetime(2026, 10, 10, 12, 0, tzinfo=NY))
    assert ask(c, REQUEST).exit_code == EXIT_OK
    assert first_task(fake, "ceo").startswith(ASK_DAY_NOTE + "\n\n")


@pytest.mark.parametrize("request_text, why", [("   ", "the request is empty"),
                                               ("x" * (ASK_MAX_CHARS + 1), "characters, at most")])
def test_an_empty_or_long_request_is_refused_before_anything(tmp_path, request_text, why):
    c, fake = make(tmp_path)
    out = ask(c, request_text)
    assert out.exit_code == EXIT_REFUSED and why in out.lines[0]
    assert fake.requests == [] and fake.access_checks == []
    with c.db.session() as s:
        assert s.scalars(select(RunRow)).all() == []


def test_an_ask_is_refused_in_the_scheduled_runs_window(tmp_path):
    """The task starts run-daily at 07:05 New York in winter; an ask holding the lock then would cost the day's run."""
    c, fake = make(tmp_path, at=dt.datetime(2026, 10, 5, 8, 0, tzinfo=NY))
    out = ask(c, REQUEST)
    assert out.exit_code == EXIT_REFUSED and "scheduled daily run's window (06:30-09:30" in out.lines[0]
    assert fake.requests == []
    late, _ = make(tmp_path / "late", at=dt.datetime(2026, 10, 5, 9, 30, tzinfo=NY))
    assert ask(late, REQUEST).exit_code == EXIT_OK


def test_an_ask_waits_for_no_one_and_takes_no_lock_held_by_a_run(tmp_path):
    c, fake = make(tmp_path)
    lock = filelock.FileLock(str(c.paths.lock_file), timeout=0)
    lock.acquire()
    try:
        out = ask(c, REQUEST)
    finally:
        lock.release()
    assert out.exit_code == EXIT_REFUSED and "holds the lock" in out.lines[0] and fake.requests == []


def test_an_ask_without_the_key_does_nothing_paid(tmp_path):
    c, _ = make(tmp_path, provider=None)
    out = ask(c, REQUEST)
    assert out.exit_code == EXIT_FAILED and "ANTHROPIC_API_KEY is not set" in out.lines[0]


def test_the_next_daily_run_measures_an_asks_picks(tmp_path):
    c, _ = make(tmp_path, at=dt.datetime(2026, 10, 2, 18, 0, tzinfo=NY))      # Friday evening
    out = ask(c, REQUEST)
    assert out.exit_code == EXIT_OK
    c.clock.set(dt.datetime(2026, 10, 5, 7, 5, tzinfo=NY))                       # Monday's scheduled run
    assert daily(c).exit_code == EXIT_OK
    with c.db.session() as s:
        kinds = {r.kind for r in s.scalars(select(RunRow))}
    assert kinds == {"ask", "daily"}
