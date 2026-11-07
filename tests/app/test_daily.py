"""`company run-daily` and friends, offline: slot and start-time rules, preflight, cutoffs, resume, lock, failure
policy, exit codes and the Turkish daily report."""
from __future__ import annotations

import datetime as dt

import filelock
import pytest
from sqlalchemy import func, select

from company.app import EXIT_FAILED, EXIT_OK, EXIT_REFUSED, Company, daily, measure, prompt_hash_problems, status
from company.core.clock import NY, FakeClock
from company.llm.providers.base import ProviderBudgetExhausted
from company.llm.providers.fake import FakeProvider, FakeReply
from company.llm.providers.fake_responders import DRY_RUN_SCRIPTS, news_analyst
from company.services.database.repositories import Runs
from company.services.database.tables import (AssessmentRow, LlmCallRow, MessageRow, PriceBarRow, PriceCaptureRow,
                                              RunRow, ScreenRow)
from company.services.finviz import FinvizGateway
from company.services.finviz.fetcher import mock_transport
from company.services.prices.finviz_source import FinvizPriceSource
from tests.support.finviz_site import ROOT, FixtureSite, fixture_rules
from tests.support.prices import ScriptedPrices

MONDAY = dt.datetime(2026, 10, 5, 8, 0, tzinfo=NY)


def make(tmp_path, at=MONDAY, scripts=None, site=None, dry_run=False, provider="fake", prices=None, environ=None):
    clock = FakeClock(at)
    finviz = FinvizGateway(ROOT, data_dir=tmp_path / "finviz", rules_path=fixture_rules(tmp_path),
                           transport=mock_transport(site or FixtureSite()), clock=clock.time, sleep=clock.sleep)
    fake = FakeProvider(scripts if scripts is not None else dict(DRY_RUN_SCRIPTS)) if provider == "fake" else None
    c = Company.build(ROOT, data_dir=tmp_path / "data", dry_run=dry_run, clock=clock, finviz=finviz, provider=fake,
                      env_file=False, environ=environ or {})
    c.services["prices"] = prices if prices is not None else ScriptedPrices()
    return c


def steps(c, run_id):
    with c.db.session() as s:
        return {k: v.status for k, v in Runs.steps(s, run_id).items()}


def run_row(c, run_id):
    with c.db.session() as s:
        return s.get(RunRow, run_id)


# ---------------------------------------------------------------------------------------------- full runs
def test_calibration_run_claims_the_slot_freezes_parameters_and_writes_the_report(tmp_path):
    c = make(tmp_path)
    out = daily(c, calibration=True)
    assert out.exit_code == EXIT_OK, out.lines
    assert steps(c, out.run_id) == {0: "done", 1: "done", 2: "done", 3: "done", 6: "done", 4: "done", 5: "done", 8: "skipped", 9: "skipped"}
    r = run_row(c, out.run_id)
    assert r.slot and r.calibration and r.trading_date == dt.date(2026, 10, 5) and len(r.cohort_key) == 16
    assert {"mandate", "screen_rules", "screener_tree"} <= set(r.cohort)   # the universe and the tree (D35, D43)
    specs = r.config_snapshot["specs"]
    assert specs["news_analyst"]["max_tokens"] == 32000 and specs["ceo"]["max_tokens"] == 32000
    assert r.cohort["max_candidates"] == 5 and r.cost_usd > 0 and r.finviz_requests >= 5
    assert set(r.config_snapshot["packages"]) == {"anthropic", "pydantic", "sqlalchemy"}
    assert r.config_snapshot["packages"]["anthropic"] == "1.12.1"
    text = out.report.read_text(encoding="utf-8")
    for part in ("# Günlük rapor — 2026-10-05 seansı", "## Bugünün tahminleri", "## Adaylar ve değerlendirmeler",
                 "## Rastgele kıyas grubu", "## Harcama ve token", "## Kalibrasyon", "KOSS", "son 30 gün",
                 "**Zaman (bağlayıcı kısıt):** 15 aday", "**Tam günün en kötü durumu ile sigorta:**", "Ana ölçüt işlemdir",
                 "## Veri kalitesi", "Yüklenen quote sayfası: 3", "Paketler: anthropic 1.12.1",
                 "Maliyet sapması için en az 3 önceki çalıştırma gerekir",
                 "Seçilmeyen güçlü adaylar (CEO'nun notu, İngilizce): fake answer (dry run).",
                 "## Taramalar", "| 1.1 | — | 4 | 4 | 0 (0) | 4 | evet |",        # the dry-run screen: the universe
                 "| Güven | Fiyatlama |", "| 3 | katalizör yok |"):
        assert part in text, part
    assert "tavan" not in text and "fatura" not in text
    again = daily(c, calibration=True)
    assert again.exit_code == EXIT_OK and again.status == "already_done" and again.run_id == out.run_id


def test_a_dry_run_uses_its_own_database_and_prefix(tmp_path):
    c = make(tmp_path, dry_run=True, at=dt.datetime(2026, 10, 3, 12, 0, tzinfo=NY))     # any time, even Saturday
    out = daily(c)
    assert out.exit_code == EXIT_OK, out.lines
    assert c.paths.db_file.name == "dryrun.db" and "dryrun" in str(out.report)
    r = run_row(c, out.run_id)
    assert r.kind == "dryrun" and not r.slot and r.config_snapshot["specs"]["ceo"]["model"] == "fake"
    with c.db.session() as s:
        assert s.scalars(select(ScreenRow)).first().caller.startswith("dryrun:research.screen:")
        assert {row.cost_usd for row in s.scalars(select(LlmCallRow))} == {0.0}


def test_the_browser_check_is_no_problem_when_it_passes_and_named_when_it_fails(tmp_path, monkeypatch):
    """Dry run 20261026-65a080 listed the passed check under "Sorunlar"; a passed check writes no run note. When the
    driver of the installed Chrome cannot be had, the run goes on (owner 2026-10-26, D49) and the notes say why."""
    from company.services.news import browser
    from company.services.news.browser import BrowserUnavailable
    c = make(tmp_path, dry_run=True)
    out = daily(c)
    assert out.exit_code == EXIT_OK and not any("browser" in n for n in run_row(c, out.run_id).notes)

    def no_driver(settings, note=None):
        raise BrowserUnavailable("no ChromeDriver for Chrome 156: OSError: no network")
    monkeypatch.setattr(browser, "prepare_driver", no_driver)
    c2 = make(tmp_path / "second", dry_run=True)
    out2 = daily(c2)
    notes = run_row(c2, out2.run_id).notes
    assert out2.status == "completed_with_issues"
    assert {v for k, v in steps(c2, out2.run_id).items() if k not in (8, 9)} == {"done"}   # 8, 9: no Alpaca, SEC
    assert "the browser for news pages could not start: before the news reading: no ChromeDriver for Chrome 156: " \
           "OSError: no network" in notes


def test_a_dry_run_skips_the_money_checks(tmp_path):
    c = make(tmp_path, dry_run=True)
    c.settings.budget.daily_fuse_usd = 0.01              # would stop every real run (fuse below a full day)
    with c.db.session() as s:
        s.add(LlmCallRow(agent="x", provider="fake", model="fake", max_tokens=1, timeout_s=1, reserved_usd=0.0,
                         cost_usd=0.0, cost_status="settled", started_at=MONDAY))
    out = daily(c)
    assert out.exit_code == EXIT_OK, out.lines
    assert steps(c, out.run_id)[3] == "done" and steps(c, out.run_id)[5] == "done"


def test_a_normal_run_is_never_cut_by_the_fuse_and_a_too_low_fuse_is_refused_at_preflight(tmp_path):
    c = make(tmp_path)
    c.settings.budget.daily_fuse_usd = 5.0
    out = daily(c)
    assert out.exit_code == EXIT_FAILED and out.status == "preflight_failed"
    assert any("below the worst case of a full day" in line for line in out.lines)
    c.settings.budget.daily_fuse_usd = 60.0              # the configured fuse covers a full normal day
    retry = daily(c)                                     # nothing ran: the retry takes today's parameters
    assert retry.exit_code == EXIT_OK, retry.lines
    assert retry.run_id == out.run_id and not run_row(c, out.run_id).calibration


def test_the_monthly_cap_skips_the_llm_steps_when_a_minimal_day_no_longer_fits(tmp_path):
    c = make(tmp_path)
    c.settings.budget.monthly_cap_usd = 100.0
    with c.db.session() as s:                          # earlier this month (Oct 1, New York)
        s.add(LlmCallRow(agent="x", provider="anthropic", model="claude-fable-5-1", max_tokens=1, timeout_s=1,
                         reserved_usd=95.0, cost_usd=95.0, cost_status="settled",
                         started_at=dt.datetime(2026, 10, 1, 8, 0, tzinfo=NY)))
    out = daily(c)
    assert out.status == "completed_with_issues", out.lines
    st = steps(c, out.run_id)
    assert (st[1], st[2], st[3], st[4], st[5]) == ("done", "done", "budget_reached", "budget_reached", "budget_reached")
    notes = run_row(c, out.run_id).notes
    assert any(n.startswith("monthly cap: $95.00 of $100.00 is spent this month") for n in notes)
    assert "Aylık bütçe sınırı devreye girdi" in out.report.read_text(encoding="utf-8")
    with c.db.session() as s:
        assert s.scalar(select(func.count()).select_from(LlmCallRow).where(LlmCallRow.run_id == out.run_id)) == 0


def test_the_cap_counts_the_rehearsals_and_a_rehearsal_counts_the_daily_runs(tmp_path):
    """A rehearsal's real calls are in data/dryrun.db; the same key pays them, so the daily run's cap counts them (and
    a rehearsal's guard counts the daily runs). A dry run pays nothing and shares nothing."""
    from company.services.database.engine import Database
    rehearsals = Database.for_file(tmp_path / "data" / "dryrun.db")
    rehearsals.create_schema()
    with rehearsals.session() as s:
        s.add(LlmCallRow(agent="x", provider="anthropic", model="claude-fable-5-1", max_tokens=1, timeout_s=1,
                         reserved_usd=95.0, cost_usd=95.0, cost_status="settled",
                         started_at=dt.datetime(2026, 10, 1, 8, 0, tzinfo=NY)))
    rehearsals.dispose()
    c = make(tmp_path)
    c.settings.budget.monthly_cap_usd = 100.0
    assert c.budget_shared() == (tmp_path / "data" / "dryrun.db",)
    assert "this month $95.0000 of the $100.00 monthly cap" in "\n".join(status(c).lines)
    out = daily(c)
    assert out.status == "completed_with_issues", out.lines
    assert steps(c, out.run_id)[3] == "budget_reached"
    assert any(n.startswith("monthly cap: $95.00 of $100.00") for n in run_row(c, out.run_id).notes)
    r = Company.build(ROOT, data_dir=tmp_path / "data", rehearsal=True, clock=c.clock, finviz=c.finviz,
                      provider=FakeProvider({}), env_file=False, environ={})
    assert r.budget_shared() == (tmp_path / "data" / "company.db",)
    assert make(tmp_path / "dry", dry_run=True).budget_shared() == ()


def test_a_new_month_resets_the_cap(tmp_path):
    c = make(tmp_path)
    c.settings.budget.monthly_cap_usd = 100.0
    with c.db.session() as s:                          # September's spend does not count in October
        s.add(LlmCallRow(agent="x", provider="anthropic", model="claude-fable-5-1", max_tokens=1, timeout_s=1,
                         reserved_usd=95.0, cost_usd=95.0, cost_status="settled",
                         started_at=dt.datetime(2026, 9, 30, 8, 0, tzinfo=NY)))
    out = daily(c)
    assert out.exit_code == EXIT_OK, out.lines
    assert "bu ay $" in out.report.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------------------------- time rules
def test_start_window_and_force(tmp_path):
    assert daily(make(tmp_path / "a", at=MONDAY.replace(hour=6, minute=30))).exit_code == EXIT_REFUSED
    assert daily(make(tmp_path / "b", at=MONDAY.replace(hour=9, minute=20))).exit_code == EXIT_REFUSED
    c = make(tmp_path / "c", at=MONDAY.replace(hour=9, minute=20))
    out = daily(c, force=True, calibration=True)
    assert out.exit_code == EXIT_FAILED
    assert steps(c, out.run_id) == {0: "done", 1: "done", 2: "done", 3: "late", 6: "late", 4: "late", 5: "late", 8: "late", 9: "skipped"}


def test_weekends_only_measure_and_claim_no_slot(tmp_path):
    c = make(tmp_path, at=dt.datetime(2026, 10, 3, 8, 0, tzinfo=NY))
    out = daily(c, calibration=True)
    assert out.exit_code == EXIT_OK and "measurement only" in out.lines[0]
    r = run_row(c, out.run_id)
    assert r.kind == "measure" and not r.slot and set(steps(c, out.run_id)) == {0, 1, 2}


def test_measure_never_claims_the_slot(tmp_path):
    c = make(tmp_path)
    m = measure(c)
    assert m.exit_code == EXIT_OK and not run_row(c, m.run_id).slot
    assert daily(c, calibration=True).exit_code == EXIT_OK


def test_the_lock_refuses_a_second_process(tmp_path):
    c = make(tmp_path)
    c.paths.data_dir.mkdir(parents=True, exist_ok=True)
    with filelock.FileLock(str(c.paths.lock_file)):
        out = daily(c, calibration=True)
    assert out.exit_code == EXIT_REFUSED and "lock" in out.lines[0]


# ---------------------------------------------------------------------------------------------- resume and failures
def test_a_killed_run_resumes_unfinished_work_only(tmp_path):
    kill = {"on": True}

    def analyst(req):
        if kill["on"] and "Candidate: MSFT" in req.messages[0]["content"][0]["text"]:
            raise KeyboardInterrupt                      # the process dies in the middle of step 4
        return news_analyst(req)

    c = make(tmp_path, scripts={**DRY_RUN_SCRIPTS, "news_analyst": analyst})
    with pytest.raises(KeyboardInterrupt):
        daily(c, calibration=True)
    (row,) = [r for r in Runs_recent(c)]
    assert steps(c, row.id)[4] == "running"
    kill["on"] = False
    out = daily(c, calibration=True)
    assert out.exit_code == EXIT_OK and out.run_id == row.id
    analyst_calls = [r for r in c.provider.requests if r.agent == "news_analyst"]
    assert [r.messages[0]["content"][0]["text"].split(".")[0] for r in analyst_calls] == [
        "Candidate: KOSS", "Candidate: MSFT", "Candidate: MSFT", "Candidate: TDUP"]
    with c.db.session() as s:
        assert len(s.scalars(select(AssessmentRow)).all()) == 3


def Runs_recent(c):
    with c.db.session() as s:
        return Runs.recent(s, 5)


def test_credit_exhaustion_stops_every_llm_step(tmp_path):
    c = make(tmp_path, scripts={**DRY_RUN_SCRIPTS, "screener_specialist": [
        FakeReply(error=ProviderBudgetExhausted("402 billing_error: credit balance too low"))]})
    out = daily(c, calibration=True)
    assert out.exit_code == EXIT_FAILED
    assert steps(c, out.run_id) == {0: "done", 1: "done", 2: "done", 3: "budget_reached", 6: "budget_reached",
                                    4: "budget_reached", 5: "budget_reached", 8: "budget_reached",
                                    9: "skipped"}
    assert "API kredisi bitti" in out.report.read_text(encoding="utf-8")


def test_a_finviz_block_stops_the_run(tmp_path):
    site = FixtureSite()
    calls = {"n": 0}

    def blocking(url):
        calls["n"] += 1
        return (403, "forbidden", None) if calls["n"] > 2 else site(url)     # health passes, then a block

    c = make(tmp_path, site=blocking)
    out = daily(c, calibration=True)
    assert out.exit_code == EXIT_FAILED and out.status == "blocked"
    st = steps(c, out.run_id)
    assert st[3] == "blocked" and st[4] == "skipped" and st[5] == "skipped"


# a blocked run is not resumed in v0 (owner decision 2026-10-14; known issue (k) in docs/status.md)
def blocked_day(tmp_path):
    """A run blocked by Finviz in step 3 (the health check passes, then HTTP 403); afterwards Finviz answers again and
    the gateway's breaker (30 min) is closed. Returns the company, the run id and the transport call counter."""
    site, state = FixtureSite(), {"n": 0, "block": True}

    def blocking(url):
        state["n"] += 1
        return (403, "forbidden", None) if state["block"] and state["n"] > 2 else site(url)

    c = make(tmp_path, site=blocking)
    out = daily(c)
    assert out.exit_code == EXIT_FAILED and out.status == "blocked", out.lines
    state["block"] = False
    c.clock.advance(31 * 60)
    return c, out.run_id, state


def run_state(c, run_id):
    """Everything a resume would change: the run row, its steps and its board messages."""
    with c.db.session() as s:
        r = s.get(RunRow, run_id)
        st = {k: (v.status, v.note, v.started_at, v.ended_at) for k, v in Runs.steps(s, run_id).items()}
        messages = s.scalar(select(func.count()).select_from(MessageRow).where(MessageRow.run_id == run_id))
        return r.status, r.ended_at, list(r.notes), r.cost_usd, r.cohort_key, r.config_snapshot, st, messages


def test_a_blocked_run_is_refused_before_any_check_and_left_unchanged(tmp_path):
    c, run_id, state = blocked_day(tmp_path)
    before, loads, llm = run_state(c, run_id), state["n"], len(c.provider.requests)
    for force in (False, True):
        out = daily(c, force=force)
        assert out.exit_code == EXIT_FAILED and out.status == "refused_blocked" and out.run_id == run_id
        assert out.lines[0].startswith(
            f"the run {run_id} for 2026-10-05 is blocked: step 3 (screen) was blocked at 2026-10-05 08:00 New York "
            "(BlockedError: Finviz access blocked: HTTP 403"), out.lines
        assert out.lines[1].startswith("refused: v0 does not resume a blocked run (known issue (k)")
    assert run_state(c, run_id) == before                                     # status, steps, notes, messages
    assert state["n"] == loads and len(c.provider.requests) == llm            # no preflight, page load or LLM call


def test_a_run_left_running_with_a_blocked_step_is_refused_too(tmp_path):
    c, run_id, state = blocked_day(tmp_path)
    with c.db.session() as s:
        s.get(RunRow, run_id).status = "running"           # the process died after the block, before closing the run
    before, loads = run_state(c, run_id), state["n"]
    out = daily(c)
    assert out.exit_code == EXIT_FAILED and out.status == "refused_blocked" and "step 3 (screen)" in out.lines[0]
    assert run_state(c, run_id) == before and state["n"] == loads


def test_measure_still_saves_the_closes_on_a_blocked_day(tmp_path):
    c, run_id, state = blocked_day(tmp_path)
    before = run_state(c, run_id)
    c.services["prices"] = FinvizPriceSource(c.finviz)       # the real price source on the recorded pages
    m = measure(c)
    assert m.exit_code == EXIT_OK, m.lines
    assert steps(c, m.run_id)[1] == "done" and not run_row(c, m.run_id).slot
    with c.db.session() as s:
        (bar,) = s.scalars(select(PriceBarRow)).all()        # step 1 of the blocked run had no close for SPY
        capture = s.get(PriceCaptureRow, bar.capture_id)
        assert (bar.ticker, bar.session, capture.run_id) == ("SPY", dt.date(2026, 10, 2), m.run_id)
        assert bar.close > 0
    assert run_state(c, run_id) == before
    assert daily(c).status == "refused_blocked"              # measuring neither takes nor clears the day's slot


def test_preflight_needs_an_api_key(tmp_path):
    out = daily(make(tmp_path / "a", provider=None), calibration=True)
    assert out.status == "preflight_failed" and any("ANTHROPIC_API_KEY" in line for line in out.lines)


def test_no_llm_step_starts_without_budget_headroom(tmp_path):
    c = make(tmp_path)
    with c.db.session() as s:
        s.add(LlmCallRow(agent="x", provider="anthropic", model="claude-opus-5-5", max_tokens=1, timeout_s=1,
                         reserved_usd=44.0, cost_usd=44.0, cost_status="settled", started_at=MONDAY))   # a runaway
    out = daily(c, calibration=True)
    assert out.exit_code == EXIT_FAILED
    assert {k: v for k, v in steps(c, out.run_id).items() if k in (3, 4, 5)} == {3: "budget_reached",
                                                                               4: "budget_reached",
                                                                               5: "budget_reached"}


def test_a_prompt_edited_without_a_version_bump_is_refused(tmp_path):
    c = make(tmp_path)
    specs = c.specs(False)
    with c.db.session() as s:
        s.add(LlmCallRow(agent="ceo", provider="anthropic", model="m", max_tokens=1, timeout_s=1,
                         prompt_version=specs["ceo"].prompt_version, prompt_hash="0" * 64, started_at=MONDAY))
    assert prompt_hash_problems(c.db, specs) == [
        "prompts/ceo.v4.md changed since it was used; save it as a new version"]


def test_status_lists_runs_spend_and_cohort(tmp_path):
    c = make(tmp_path)
    daily(c, calibration=True)
    text = "\n".join(status(c).lines)
    assert "Last runs:" in text and "cohort c1" in text and "last 30 days" in text and "billing" not in text


def test_status_shows_the_sec_fallback_on_only_with_the_contact_in_env(tmp_path):
    """Owner 2026-10-27: the contact address is in .env (never in git) and is never printed."""
    off = "\n".join(status(make(tmp_path / "off")).lines)
    on = "\n".join(status(make(tmp_path / "on", environ={"SEC_CONTACT_EMAIL": "owner@example.com"})).lines)
    assert "SEC EDGAR fallback: off (.env SEC_CONTACT_EMAIL)" in off
    assert "SEC EDGAR fallback: on (.env SEC_CONTACT_EMAIL)" in on and "owner@example.com" not in on


# ---------------------------------------------------------------------------------------------- audit steps 1-2
def test_step_1_stores_prev_close_as_last_sessions_close_once(tmp_path):
    prices = ScriptedPrices({("SPY", dt.date(2026, 10, 2)): 769.64})
    c = make(tmp_path, prices=prices)
    out = daily(c, calibration=True)
    assert out.exit_code == EXIT_OK, out.lines
    assert prices.calls == [(["SPY"], dt.date(2026, 10, 2))]            # Monday pre-market -> Friday's close
    with c.db.session() as s:
        (bar,) = s.scalars(select(PriceBarRow)).all()
        assert (bar.ticker, bar.session, bar.close, bar.open, bar.volume) == ("SPY", dt.date(2026, 10, 2), 769.64,
                                                                           None, None)
    m = measure(c)                                                     # same morning: nothing left to capture
    assert m.exit_code == EXIT_OK and len(prices.calls) == 1


def test_step_1_captures_only_pre_market_and_reports_failed_chunks(tmp_path):
    c = make(tmp_path, at=MONDAY.replace(hour=10), prices=ScriptedPrices())
    m = measure(c)
    assert m.exit_code == EXIT_OK and steps(c, m.run_id)[1] == "skipped"
    c = make(tmp_path / "b", prices=ScriptedPrices(fail={"SPY"}))
    m = measure(c)
    assert m.exit_code == EXIT_FAILED and steps(c, m.run_id)[1] == "failed"
    assert any("price capture failed for SPY" in line for line in m.lines)


# ---------------------------------------------------------------------------------------------- owner decisions 2026-10-09
def test_a_changed_package_version_is_noted(tmp_path):
    c = make(tmp_path)
    first = daily(c, calibration=True)
    with c.db.session() as s:
        row = s.get(RunRow, first.run_id)
        row.config_snapshot = {**row.config_snapshot, "packages": {**row.config_snapshot["packages"],
                                                                   "anthropic": "1.0.0"}}
    c.clock.set(dt.datetime(2026, 10, 6, 8, 0, tzinfo=NY))
    second = daily(c, calibration=True)
    notes = run_row(c, second.run_id).notes
    assert any("anthropic 1.0.0 -> 1.12.1" in n for n in notes), notes


def test_cost_drift_flags_twice_the_median_of_previous_runs():
    from company.departments.audit.reports import cost_drift
    assert cost_drift(5.0, [1.0, 2.0, 1.5]).startswith("**Maliyet sapması:**")
    assert cost_drift(3.0, [1.0, 2.0, 1.5]) == ""                      # exactly 2 x median is not a drift
    assert cost_drift(9.0, [1.0, 1.0]) == ""                           # not enough history


def test_cost_drift_compares_runs_of_the_same_kind_that_paid(tmp_path):
    """Rehearsal 20261105-291152 was flagged against three $0 dry runs; a $0 failure is no cost baseline either."""
    from company.departments.audit.reports import daily_report
    c = make(tmp_path)
    out = daily(c, calibration=True)
    with c.db.session() as s:
        run = s.get(RunRow, out.run_id)
        for i, (kind, cost) in enumerate([("dryrun", 0.0), ("rehearsal", 0.0), ("daily", 0.0), ("measure", 0.0)] * 3):
            s.add(RunRow(id=f"old-{i}", kind=kind, trading_date=run.trading_date, status="completed",
                         started_at=run.started_at - dt.timedelta(days=i + 1), cost_usd=cost))
    assert "Maliyet sapması:" not in daily_report(c.db, out.run_id, c.calendar)
    with c.db.session() as s:
        for i in range(3):
            s.add(RunRow(id=f"paid-{i}", kind="daily", trading_date=run.trading_date, status="completed",
                         started_at=run.started_at - dt.timedelta(days=20 + i), cost_usd=run.cost_usd / 3))
    assert "Maliyet sapması:" in daily_report(c.db, out.run_id, c.calendar)


def test_a_daily_run_review_says_it_is_measured_and_not_a_rehearsal(tmp_path):
    from company.departments.audit.review import write_review
    c = make(tmp_path)
    out = daily(c, calibration=True)
    text = write_review(c.db, tmp_path / "reviews", out.run_id).read_text(encoding="utf-8")
    assert text.startswith(f"# Run review — run `{out.run_id}`")
    assert "cutoffs (New York): analysts 09:00:00, CEO 09:15:00; calibration: yes" in text
    assert "Measured and part of the scorecard: cohort key" in text and "owns the day slot" in text
    assert "Rehearsal" not in text and "Excluded from every scorecard" not in text and "API key check" not in text


def test_the_runs_chromedriver_log_is_named_in_the_run_notes(tmp_path, monkeypatch):
    """Owner 2026-10-27: the path of the run's ChromeDriver log in the run notes (information, not a problem)."""
    from company.services.news import browser
    from tests.support.news import FakeDriver, SyntheticWeb

    def chrome(settings, note=None, driver_log=None):
        driver_log.parent.mkdir(parents=True, exist_ok=True)
        driver_log.write_text("[1.0][INFO]: Starting ChromeDriver\n", encoding="utf-8")
        return FakeDriver(SyntheticWeb())
    monkeypatch.setattr(browser, "chrome_driver", chrome)
    c = make(tmp_path, dry_run=True)
    out = daily(c)
    notes = run_row(c, out.run_id).notes
    log_note = [n for n in notes if n.startswith("ChromeDriver log: ")]
    assert out.exit_code == EXIT_OK and len(log_note) == 1 and log_note[0].endswith(f"{out.run_id}.log")
    assert "chromedriver" in log_note[0] and "ChromeDriver log" not in out.report.read_text(encoding="utf-8")
