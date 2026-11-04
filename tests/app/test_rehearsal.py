"""`company rehearsal` offline (owner request 2026-10-10): the full pipeline with the real model settings on the fake
provider and the fixture site, written to the dry-run database, excluded from scorecards, cohorts and memory, with
the zero-cost key check first and a review of every hand-off, input, output and call."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from company.app import EXIT_FAILED, EXIT_OK, REHEARSAL_NOTE, Company, rehearsal
from company.core.clock import NY, FakeClock
from company.departments.audit.scorecard import build
from company.llm.providers.base import ProviderBudgetExhausted, ProviderUnavailable
from company.llm.providers.fake import FakeProvider, FakeReply
from company.llm.providers.fake_responders import DRY_RUN_SCRIPTS
from company.services.database.repositories import Runs, cohort_labels
from company.services.database.tables import AssessmentRow, RunRow
from company.services.finviz import FinvizGateway
from company.services.finviz.fetcher import mock_transport
from tests.support.finviz_site import ROOT, FixtureSite, fixture_rules

SATURDAY = dt.datetime(2026, 10, 10, 6, 0, tzinfo=NY)
MODELS = ["claude-fable-5-1", "claude-opus-5-5"]
CREDIT = ("400 invalid_request_error: Your credit balance is too low to access the Anthropic API. Please go to Plans "
          "& Billing to upgrade or purchase credits.")


def make(tmp_path, at=SATURDAY, scripts=None, provider="fake"):
    clock = FakeClock(at)
    site = FixtureSite()
    finviz = FinvizGateway(ROOT, data_dir=tmp_path / "finviz", rules_path=fixture_rules(tmp_path),
                           transport=mock_transport(site), clock=clock.time, sleep=clock.sleep)
    fake = FakeProvider(scripts if scripts is not None else dict(DRY_RUN_SCRIPTS)) if provider == "fake" else None
    c = Company.build(ROOT, data_dir=tmp_path / "data", rehearsal=True, clock=clock, finviz=finviz, provider=fake,
                      env_file=False, environ={})
    return c, fake, site


def first_task(fake, agent):
    req = next(r for r in fake.requests if r.agent == agent)
    return req.messages[0]["content"][0]["text"]


def only_run(c):
    with c.db.session() as s:
        (row,) = s.scalars(select(RunRow)).all()
        return row


def test_a_rehearsal_runs_every_agent_with_the_real_models_and_writes_the_review(tmp_path):
    c, fake, site = make(tmp_path)
    out = rehearsal(c)
    assert out.exit_code == EXIT_OK, out.lines
    assert fake.access_checks == [MODELS] and "API key check (zero cost): claude-fable-5-1: fake provider" in out.lines[1]
    assert c.paths.db_file.name == "dryrun.db" and not (tmp_path / "data" / "company.db").exists()
    run = only_run(c)
    assert (run.kind, run.slot, run.cohort_key, run.status) == ("rehearsal", False, "", "completed")
    assert run.config_snapshot["rehearsal"]["max_candidates"] == 8
    assert {d["model"] for d in run.config_snapshot["specs"].values()} == set(MODELS)      # real models, not "fake"
    with c.db.session() as s:
        assert {k: v.status for k, v in Runs.steps(s, run.id).items()} == {
            0: "done", 1: "skipped", 2: "skipped", 3: "done", 6: "done", 4: "done", 5: "done", 8: "skipped"}
    for agent in ("screener_specialist", "news_analyst", "ceo"):
        assert first_task(fake, agent).startswith(REHEARSAL_NOTE + "\n\n"), agent
    assert "at most 8 candidates" in first_task(fake, "screener_specialist")
    assert not [u for u in site.calls if "p=d" not in u and "screener" not in u]            # quote pages and screens

    folder = tmp_path / "data" / "reports" / "rehearsal"
    assert sorted(p.name for p in folder.iterdir()) == [f"daily-{run.id}.md", f"review-{run.id}.md"]
    daily_text = (folder / f"daily-{run.id}.md").read_text(encoding="utf-8")
    assert "prova: gerçek modeller" in daily_text
    assert "Bu çalıştırmada fiyat yakalanmadı." in daily_text and "Alpaca:" not in daily_text   # the step is skipped
    text = (folder / f"review-{run.id}.md").read_text(encoding="utf-8")
    heads = ["## 1. Board messages", "## 2. Screener specialist", "## 3. Candidates", "## 4. CEO", "## 5. LLM calls"]
    assert [text.index(h) for h in heads] == sorted(text.index(h) for h in heads)
    for part in ("`run.started`", "`candidates.proposed`", "`decision.made`", "`build_screen`", "`run_screen`",
                 "screen_id", "| 1.1 |", "### KOSS — assessed", "### TDUP — assessed", "Headlines (", "| Date | Source |",
                 "Analyst ratings (", "Insider rows (", "#### Assessment", "- Direction **up**",
                 "rejected_note: fake answer (dry run).", "The CEO's final answer", "**all**",
                 f"Task-message note: {REHEARSAL_NOTE}", "claude-opus-5-5",
                 "Why is it moving (Finviz's one-line note", "— Microsoft expands Foundry with GPT-6.1 Sol GA",
                 "none on the page.", "<details><summary>Complete input as the analyst received it (JSON)</summary>",
                 '"debt_eq"', '"why_moving_headline"', "pricing case **no_catalyst**"):
        assert part in text, part


def test_rehearsals_stay_out_of_scorecards_cohorts_and_memory(tmp_path):
    c, fake, _ = make(tmp_path)
    assert rehearsal(c).exit_code == EXIT_OK
    c.clock.set(SATURDAY + dt.timedelta(hours=1))
    assert rehearsal(c).exit_code == EXIT_OK
    with c.db.session() as s:
        assert cohort_labels(s) == {} and build(s, [1, 3, 5, 10], 5, 100, 0.95, 1) == []
        assert {r.kind for r in s.scalars(select(RunRow))} == {"rehearsal"}
        assert len(s.scalars(select(AssessmentRow)).all()) == 6
    second = [r for r in fake.requests if r.agent == "news_analyst"][3]                   # KOSS, second rehearsal
    task = second.messages[0]["content"][0]["text"]
    assert "Candidate: KOSS" in task and '"earlier_assessments": []' in task and '"earlier_picks": []' in task


def test_the_run_window_and_the_cutoffs_do_not_apply(tmp_path):
    c, fake, _ = make(tmp_path, at=dt.datetime(2026, 10, 5, 11, 0, tzinfo=NY))   # a trading day, after every cutoff
    out = rehearsal(c)
    assert out.exit_code == EXIT_OK, out.lines
    assert [r.agent for r in fake.requests].count("news_analyst") == 3 and fake.requests[-1].agent == "ceo"
    assert "Rehearsal on a non-trading day" not in first_task(fake, "screener_specialist")   # only when true


def test_a_failed_key_check_stops_before_any_page_load_or_paid_call(tmp_path):
    c, fake, site = make(tmp_path)
    fake.access_error = ProviderUnavailable("401 authentication_error: invalid x-api-key", status=401,
                                            kind="authentication_error")
    out = rehearsal(c)
    assert (out.exit_code, out.status) == (EXIT_FAILED, "key_check_failed")
    assert "401 authentication_error: invalid x-api-key" in "\n".join(out.lines)
    assert fake.requests == [] and site.calls == []
    with c.db.session() as s:
        assert s.scalars(select(RunRow)).all() == []


def test_without_an_api_key_nothing_is_done(tmp_path):
    c, _, site = make(tmp_path, provider=None)
    out = rehearsal(c)
    assert (out.exit_code, out.status) == (EXIT_FAILED, "key_check_failed") and "ANTHROPIC_API_KEY" in out.lines[0]
    assert site.calls == []


def test_an_exhausted_credit_stops_the_run_and_is_quoted_verbatim(tmp_path):
    error = ProviderBudgetExhausted(CREDIT, status=400, kind="credit_exhausted")
    c, fake, _ = make(tmp_path, scripts={**DRY_RUN_SCRIPTS, "screener_specialist": [FakeReply(error=error)]})
    out = rehearsal(c)
    assert out.exit_code == EXIT_FAILED
    run = only_run(c)
    with c.db.session() as s:
        steps = {k: v.status for k, v in Runs.steps(s, run.id).items()}
    assert steps[3] == steps[4] == steps[5] == "budget_reached"
    assert [r.agent for r in fake.requests] == ["screener_specialist"]                     # nothing else was paid
    text = (tmp_path / "data" / "reports" / "rehearsal" / f"review-{run.id}.md").read_text(encoding="utf-8")
    assert "API errors (verbatim):" in text and CREDIT in text


def test_the_daily_fuse_applies(tmp_path):
    c, fake, _ = make(tmp_path)
    c.settings.budget.daily_fuse_usd = 1.0
    out = rehearsal(c)
    assert out.status == "preflight_failed" and "below the worst case of a full day" in "\n".join(out.lines)
    assert fake.requests == []
    assert any(p.name.startswith("review-") for p in (tmp_path / "data" / "reports" / "rehearsal").iterdir())


def test_the_real_fuse_covers_a_rehearsal_day_with_eight_candidates(tmp_path):
    from company.app import worst_full_day
    c, _, _ = make(tmp_path)
    agents = c.agents(c.specs(False), c.llm_gateway(False))
    assert worst_full_day(agents, 8, c.config.tool_step_limit) <= c.settings.budget.daily_fuse_usd


def test_the_rehearsal_size_can_be_set_for_one_run(tmp_path):
    c, fake, _ = make(tmp_path)
    out = rehearsal(c, max_candidates=3)
    assert out.exit_code == EXIT_OK and only_run(c).config_snapshot["rehearsal"]["max_candidates"] == 3
    assert "at most 3 candidates" in first_task(fake, "screener_specialist")
