"""Composition root: builds the company for one command and runs it (docs/versions/v0.md §4, §11).

`daily()` is `company run-daily`: run lock, target session and once-per-day slot, start-time check, preflight
(credentials, billing day, prompt hashes, cohort, budget plan, Finviz breaker and health, backup), the step engine,
the daily report and `run.completed`. `measure()` runs steps 1-2 only and never claims a slot. `rehearsal()` is
`company rehearsal`: the screener, analysts and CEO with the real models, for review, in the dry-run database. All
parameters an LLM call depends on are frozen in the run's config snapshot, so a resumed run uses exactly the same ones.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.metadata
import json
import logging
import os
import time
import uuid
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Mapping

import filelock
import yaml
from sqlalchemy import func, select

from company.core.agent import Agent, AgentConfig, Prompt, agent_config_path
from company.core.board import Board
from company.core.clock import NY, Clock, SystemClock, load_calendar, ny_date
from company.core.config import CompanyConfig, Mandate, Paths, StepConfig, read_env_file
from company.core.contracts import OutcomesMeasured, PricesCaptured, RunCompleted, RunStarted
from company.core.department import Department, RunContext, RunPlan
from company.core.runtime import PROBLEMS, Runtime
from company.llm.budget import BudgetGuard, day_window, full_day_worst_case, month_window
from company.llm.gateway import CallSpec, LLMGateway
from company.llm.providers.base import Provider, ProviderError, canonical_json
from company.llm.schema import api_schema
from company.llm.settings import LLMSettings
from company.services.database.engine import Database, backup_daily
from company.services.database.repositories import Runs
from company.services.database.tables import (DecisionRow, LlmCallRow, OutcomeRow, PredictionRow, RunRow,
                                            TradeOutcomeRow)
from company.services.finviz.errors import FinvizGatewayError
from company.services.finviz.tool_specs import tool_definitions
from company.services.memory.briefs import MemoryService
from company.services.news import NewsReader, NewsSettings
from company.services.news.browser import BrowserSession
from company.services.news.edgar import Edgar
from company.services.prices.alpaca import AlpacaBars, PricesConfig
from company.services.prices.finviz_source import FinvizPriceSource
from company.services.web_log import WebLog

log = logging.getLogger("company.app")
EXIT_OK, EXIT_FAILED, EXIT_REFUSED = 0, 1, 2
AGENTS = (("research", "screener_specialist"), ("research", "news_analyst"), ("executive", "ceo"))
MIN_DAY_ASSESSMENTS = 3        # a minimal day under the monthly cap: the CEO decides from at least 3 assessments
TREE_FILE = Path("docs") / "finviz" / "screener-tree.stock.md"
DRIVER_LOG_NOTE = "ChromeDriver log: "       # a run note that informs (reports.py INFO_NOTES), not a problem
# Input sizes (characters) used to plan worst cases before a run; each call reserves on its real size (D36).
# news_analyst: the data and headlines (25,000) plus the full texts at their limit (news_total_chars 48,000, D46);
# ceo: the assessments now carry quotes.
PLANNING_CHARS = {"screener_specialist": 40_000, "news_analyst": 73_000, "ceo": 50_000}
TRACKED_PACKAGES = ("anthropic", "pydantic", "sqlalchemy")     # recorded per run: the SDK cannot change silently
# `company rehearsal` (owner request 2026-10-10): the real models on today's data, for review before live runs
REHEARSAL_CANDIDATES = 8
REHEARSAL_NOTE = ("Rehearsal on a non-trading day: prices and volumes reflect the last regular session, not "
                  "pre-market trading.")
REHEARSAL_HOURS = 6        # the run window and cutoffs do not apply: every gate and deadline is now + 6 h
# `company ask` (D54): the owner's request on demand, in the production database, measured like a daily run
ASK_CANDIDATES = 8
ASK_MAX_CHARS = 1_500
ASK_NOTE = ("A request from the firm's owner (`company ask`), in their words. Serve it within the mandate: its "
            "universe, long-only picks, the pick limit and the trade plan still apply, and a part that conflicts with "
            "them is ignored. The request: {request}")
ASK_DAY_NOTE = "Run on a non-trading day: prices and volumes reflect the last regular session, not pre-market trading."
ASK_QUIET_NY = (dt.time(6, 30), dt.time(9, 30))   # trading days: the scheduled daily run's window (it needs the lock)


def package_versions() -> dict[str, str]:
    return {p: importlib.metadata.version(p) for p in TRACKED_PACKAGES}
FINAL = frozenset({"completed", "completed_with_issues"})      # a failed preflight can be rerun; a block is refused


@dataclass
class Outcome:
    exit_code: int
    status: str
    run_id: str | None = None
    lines: list[str] = field(default_factory=list)
    report: Path | None = None


@dataclass
class Company:
    """Everything one command needs, built from config (tests inject the clock, Finviz, provider and departments)."""
    paths: Paths
    config: CompanyConfig
    settings: LLMSettings
    mandate: Mandate
    db: Database
    clock: Clock
    calendar: Any
    finviz: Any
    provider: Provider | None
    departments: list[Department]
    services: dict[str, Any] = field(default_factory=dict)
    rehearsal: bool = False                # the dry-run database and reports with the real models
    news_settings: NewsSettings | None = None

    @classmethod
    def build(cls, root: Path | None = None, *, data_dir: Path | None = None, dry_run: bool = False,
              rehearsal: bool = False, clock: Clock | None = None, finviz: Any = None,
              provider: Provider | None = None, departments: list[Department] | None = None,
              env_file: Path | None | bool = True, environ: Mapping[str, str] | None = None,
              news: Any = None, bars: Any = None) -> "Company":
        paths = Paths.default(root, data_dir, dryrun=dry_run or rehearsal)
        if env_file is True:
            read_env_file(paths.env_file)
        elif env_file:
            read_env_file(Path(env_file))
        env = environ if environ is not None else os.environ
        config = CompanyConfig.load(paths.root / "config" / "company.yaml")
        settings = LLMSettings.load(paths.root / "config" / "llm.yaml")
        mandate = Mandate.load(paths.root / "config" / "mandate.yaml")
        news_settings = NewsSettings.load(paths.root / "config" / "news.yaml")
        prices_config = PricesConfig.load(paths.root / "config" / "prices.yaml")
        from company.departments.audit.trades import TradeSettings          # the audit's own settings (D51)
        trades = TradeSettings.load(paths.root / "config" / "measurement.yaml")
        if bad := sorted({r.horizon for r in trades.rules} - set(config.horizons)):
            raise ValueError(f"config/measurement.yaml: rule horizons {bad} are not in config/company.yaml horizons "
                             f"{config.horizons} (their bars would never be fetched)")
        plan_problem = trade_plan_mismatch(mandate, trades)
        if plan_problem:
            raise ValueError(plan_problem)
        db = (Database(config.database_url) if config.database_url and not paths.dryrun
              else Database.for_file(paths.db_file))
        db.create_schema()
        clk = clock or SystemClock()
        if finviz is None:
            from company.services.finviz import FinvizGateway
            finviz = FinvizGateway(paths.root)
        if provider is None:
            provider = _provider(settings, dry_run, env)
        if departments is None:
            departments = default_departments(paths, config)
        web_log = WebLog(paths.logs_dir / Path(news_settings.paths.web_log).name)
        if news is None:                   # D46: the article pages behind the headlines, read by code
            edgar = Edgar.from_env(news_settings.sec, env, paths.data_dir / Path(news_settings.paths.edgar_cache).name,
                                   web_log)
            news = NewsReader(news_settings, finviz, BrowserSession(news_settings.browser, web_log,
                                                                    driver_log_dir=paths.logs_dir / "chromedriver"),
                              edgar, now=clk.now)
        else:
            edgar = getattr(news, "edgar", None)
        if bars is None:                   # D47: Alpaca's daily bars, only when its keys are in .env
            bars = AlpacaBars.from_env(prices_config.alpaca, env, web_log=web_log)
        prefix = "rehearsal:" if rehearsal else "dryrun:" if dry_run else ""
        from company.core.insider_book import InsiderBookSettings     # D63, code only (not in the cohort key)
        insider_book = InsiderBookSettings.load(paths.root / "config" / "insider_book.yaml")
        rules_cfg = yaml.safe_load((paths.root / "config" / "finviz_rules.yaml").read_text(encoding="utf-8")) or {}
        insider_floor = ((rules_cfg.get("row_bounds") or {}).get("prev_close") or {}).get("min")   # the firm's floor
        services = {"caller_prefix": prefix + "research.screen", "news": news, "bars": bars,
                    "prices_config": prices_config, "trades": trades, "insider_book": insider_book,
                    "insider_floor": insider_floor,
                    "edgar": edgar}                # shared with the Risk department (D55): one refusal stops both
        return cls(paths, config, settings, mandate, db, clk, load_calendar(paths.root), finviz,
                   provider, departments, services, rehearsal, news_settings)

    # ------------------------------------------------------------------ agents, specs, cohort
    def agent_parts(self) -> dict[str, tuple[AgentConfig, Prompt]]:
        out = {}
        for dept, name in AGENTS:
            cfg = AgentConfig.load(agent_config_path(self.paths.root, dept, name))
            out[name] = (cfg, Prompt.load(self.paths.root, cfg.prompt))
        return out

    def specs(self, calibration: bool) -> dict[str, CallSpec]:
        return {name: self.settings.spec(name, cfg.model_profile, effort=cfg.effort, max_tokens=cfg.max_tokens,
                                         prompt_version=p.version, prompt_hash=p.sha256, calibration=calibration,
                                         dry_run=self.paths.dryrun and not self.rehearsal)
                for name, (cfg, p) in self.agent_parts().items()}

    def cohort(self, specs: dict[str, CallSpec], calibration: bool) -> tuple[str, dict[str, Any]]:
        """Decision D35: everything that changes what an agent sees or how it answers."""
        parts = self.agent_parts()
        agents = {}
        for name, (cfg, prompt) in parts.items():
            s = specs[name]
            tools = (tool_definitions(self.finviz.catalog, self.paths.root, cfg.tools, self.finviz.rules)
                     if cfg.tools else [])
            agents[name] = {"prompt_version": prompt.version, "prompt_hash": prompt.sha256, "model": s.model,
                            "effort": s.effort, "max_tokens": s.max_tokens,
                            "output_schema": _sha(canonical_json(api_schema(cfg.output_model))),
                            "tool_specs": _sha(canonical_json(tools)), "input_limits": cfg.input_limits}
        rules = self.finviz.rules                       # the universe every screen gets (D43)
        key_json = {"agents": agents, "mandate": _sha(self.mandate.text()),
                    # the screener's reference text (known issue d, owner 2026-10-26)
                    "screener_tree": _sha((self.paths.root / TREE_FILE).read_text(encoding="utf-8")),
                    "screen_rules": _sha(canonical_json({"required_filters": rules.required,
                                                         "row_bounds": rules.row_bounds,
                                                         "required_columns": rules.required_columns})),
                    "max_candidates": self.max_candidates(self.config, calibration),
                    "memory": self.config.memory.model_dump()}
        if self.news_settings is not None:              # D46: how the full texts are chosen and cleaned
            key_json["news"] = self.news_settings.cohort_part()
        if "risk" in self.config.departments:           # D60: in veto mode the rules decide what the agents see
            from company.departments.risk.rules import RiskSettings
            risk = RiskSettings.load(self.paths.root / "config" / "risk.yaml")
            if risk.mode == "veto":
                part = risk.model_dump(mode="json")
                if part.get("headlines") is None:      # D64: unset, the key stays as it was before the rule existed
                    part.pop("headlines", None)
                key_json["risk"] = part
        return _sha(canonical_json(key_json))[:16], key_json

    def budget_shared(self) -> tuple[Path, ...]:
        """The other database whose LLM calls the same API key pays: a daily run's limits count the rehearsals
        (data/dryrun.db), a rehearsal's the daily runs (data/company.db); a dry run pays nothing (D51)."""
        if self.rehearsal:
            return (self.paths.data_dir / "company.db",) if not self.config.database_url else ()
        return () if self.paths.dryrun else (self.paths.data_dir / "dryrun.db",)

    def budget_guard(self) -> BudgetGuard:
        return BudgetGuard(self.db, self.settings.budget.daily_fuse_usd, self.settings.budget.monthly_cap_usd,
                           shared=self.budget_shared())

    def llm_gateway(self, calibration: bool) -> LLMGateway:
        guard = self.budget_guard()
        return LLMGateway(providers={name: self.provider for name in self.settings.providers},
                          prices=self.settings.price_table(), budget=guard, db=self.db, clock=self.clock,
                          chars_per_token=self.settings.chars_per_token,
                          max_attempts=self.settings.retries.max_attempts, backoff_s=self.settings.retries.backoff_s,
                          sleep=getattr(self.clock, "sleep", time.sleep))

    def agents(self, specs: dict[str, CallSpec], gateway: LLMGateway) -> dict[str, Agent]:
        tree = (self.paths.root / TREE_FILE).read_text(encoding="utf-8")
        out = {}
        for name, (cfg, prompt) in self.agent_parts().items():
            refs = [("Stock screener tree", tree)] if name == "screener_specialist" else []
            out[name] = Agent(cfg, prompt, specs[name], gateway, refs)
        return out

    @staticmethod
    def max_candidates(config: CompanyConfig, calibration: bool) -> int:
        return config.calibration_max_candidates if calibration else config.max_candidates

    def plan(self, target: dt.date, config: CompanyConfig, agents: dict[str, Agent] | None,
             calibration: bool) -> RunPlan:
        at = lambda t: dt.datetime.combine(target, t, NY)      # noqa: E731
        worst = (lambda name: agents[name].worst_case_usd(PLANNING_CHARS[name])) if agents else (lambda name: 0.0)
        return RunPlan(target_session=target, open_at=self.calendar.session_open(target),
                       analyst_cutoff=at(config.run.analyst_cutoff), decision_cutoff=at(config.run.decision_cutoff),
                       max_candidates=self.max_candidates(config, calibration), calibration=calibration,
                       ceo_hold_back_usd=worst("ceo"), analyst_reserve_usd=worst("news_analyst"),
                       finviz_cap=config.finviz_requests_per_run_cap)

    def board(self) -> Board:
        board = Board(self.db)
        for d in self.departments:
            if d.name in self.config.departments:
                board.register(d)
        return board

    def context(self, run_id: str, config: CompanyConfig, plan: RunPlan | None, agents: dict[str, Agent],
                board: Board) -> RunContext:
        services = {"finviz": self.finviz, "agents": agents, "memory": MemoryService(self.db, config.memory),
                    "mandate": self.mandate.text(), "prices": FinvizPriceSource(self.finviz), **self.services}
        return RunContext(run_id=run_id, clock=self.clock, calendar=self.calendar, db=self.db, board=board,
                          config=config, services=services, plan=plan)


def trade_plan_mismatch(mandate: Mandate, trades: Any) -> str:
    """The agents read the mandate's trade plan; the scorecard uses the primary rule: they must agree (D51)."""
    plan = mandate.trade_plan
    if plan is None:
        return ""
    rule = next(r for r in trades.rules if r.name == trades.primary_rule)
    if (rule.horizon, rule.stop_pct, rule.target_pct) != (mandate.horizon_sessions, plan.stop_pct, plan.target_pct):
        return (f"config/mandate.yaml trade_plan (horizon {mandate.horizon_sessions}, stop {plan.stop_pct}, target "
                f"{plan.target_pct}) differs from config/measurement.yaml primary_rule {rule.name} (horizon "
                f"{rule.horizon}, stop {rule.stop_pct}, target {rule.target_pct}); change both together")
    return ""


def default_departments(paths: Paths, config: CompanyConfig) -> list[Department]:
    from company.departments.audit.department import Audit
    from company.departments.executive.department import Executive
    from company.departments.research.department import Research
    out: list[Department] = [Audit(), Research(), Executive()]
    if "risk" in config.departments:                       # D55: code only; veto mode since D60
        from company.departments.risk.department import Risk
        from company.departments.risk.rules import RiskSettings
        out.append(Risk(RiskSettings.load(paths.root / "config" / "risk.yaml")))
    return out


def _provider(settings: LLMSettings, dry_run: bool, environ: Mapping[str, str]) -> Provider | None:
    if dry_run:
        from company.llm.providers.fake import FakeProvider
        from company.llm.providers.fake_responders import DRY_RUN_SCRIPTS
        return FakeProvider(dict(DRY_RUN_SCRIPTS))
    p = settings.providers["anthropic"]
    key = environ.get(p.api_key_env, "")
    if not key:
        return None                                        # preflight refuses a real run without a key
    from company.llm.providers.anthropic import AnthropicProvider
    return AnthropicProvider(key, max_retries=p.max_retries)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ============================================================================ commands
def daily(company: Company, *, force: bool = False, calibration: bool = False) -> Outcome:
    lock = filelock.FileLock(str(company.paths.lock_file), timeout=0)
    company.paths.data_dir.mkdir(parents=True, exist_ok=True)
    try:
        lock.acquire()
    except filelock.Timeout:
        return Outcome(EXIT_REFUSED, "refused", lines=["another company run holds the lock; refused"])
    try:
        return _daily(company, force=force, calibration=calibration)
    finally:
        lock.release()


def _daily(company: Company, *, force: bool, calibration: bool) -> Outcome:
    now, cal, cfg = company.clock.now(), company.calendar, company.config
    target = cal.first_open_after(now)
    today = ny_date(now)
    dry = company.paths.dryrun
    if not dry and not (cal.is_trading_day(today) and target == today):
        out = measure(company)
        out.lines.insert(0, f"{today} is not a trading-day morning (next session {target}); measurement only")
        return out
    t = now.astimezone(NY).time()
    if not dry and not force and not (cfg.run.start <= t < cfg.run.decision_cutoff):
        return Outcome(EXIT_REFUSED, "refused", lines=[
            f"run-daily starts between {cfg.run.start} and {cfg.run.decision_cutoff} New York time "
            f"(now {t:%H:%M}); refused (docs/versions/v0.md §4)"])
    with company.db.session() as s:
        holder = None if dry else Runs.slot_holder(s, target)
        if holder is not None and holder.status in FINAL:
            return Outcome(EXIT_OK, "already_done", holder.id, [f"the run for {target} is done ({holder.status})"])
        refused = _blocked_refusal(s, holder, cfg.steps) if holder is not None else None
        if refused is not None:
            return refused
        retry_preflight = holder is not None and holder.status == "preflight_failed"
        if retry_preflight:
            _refresh(holder, company, calibration)          # nothing ran yet: take today's parameters
        run_id = holder.id if holder else _new_run(s, company, target, dry, calibration)
        resumed = holder is not None and not retry_preflight
        snapshot = Runs.get(s, run_id).config_snapshot
    calibration = snapshot["calibration"]                # a resumed run keeps its frozen parameters
    run_config = CompanyConfig.model_validate(snapshot["company"])
    specs = {n: CallSpec(**d) for n, d in snapshot["specs"].items()}
    gateway = company.llm_gateway(calibration)
    agents = company.agents(specs, gateway)
    ctx = company.context(run_id, run_config, company.plan(target, run_config, agents, calibration), agents,
                          company.board())
    problems, llm_stop = _preflight(company, ctx, specs, gateway, calibration, resumed)
    if problems:
        with company.db.session() as s:
            Runs.set_step(s, run_id, 0, "failed", company.clock.now(), "; ".join(problems)[:2000])
        return _close(company, ctx, "preflight_failed", problems, report=False)
    statuses = Runtime(run_config.steps).run(ctx, llm_stop=llm_stop)
    return _finish(company, ctx, statuses)


def _blocked_refusal(s: Any, holder: RunRow, steps: list[StepConfig]) -> Outcome | None:
    """A blocked run is not resumed in v0 (owner decision 2026-10-14; known issue (k) in docs/status.md): the steps
    after a block stay `skipped`, so a resume would end `completed` without the day's analysis. run-daily refuses
    before any check or page load and leaves the run's status and steps as they are; `measure` still works."""
    rows = Runs.steps(s, holder.id)
    blocked = [rows[st.id] for st in steps if st.id in rows and rows[st.id].status == "blocked"]
    if holder.status != "blocked" and not blocked:
        return None
    names = {st.id: st.name for st in steps}
    if blocked:
        row = blocked[0]
        at = row.ended_at or row.started_at or holder.ended_at
        when = f"{at.astimezone(NY):%Y-%m-%d %H:%M} New York" if at else "an unknown time"
        what = f"step {row.step} ({names[row.step]}) was blocked at {when} ({row.note[:300]})"
    else:
        what = "no step is marked blocked"
    lines = [f"the run {holder.id} for {holder.trading_date} is blocked: {what}",
             "refused: v0 does not resume a blocked run (known issue (k), docs/status.md §4); its status and steps "
             "are unchanged and nothing was done",
             "do not rerun it until the owner has decided; `company measure --go` still saves the previous session's "
             "closes before 09:30 New York once Finviz allows requests again"]
    log.warning("run-daily refused: %s", lines[0])
    return Outcome(EXIT_FAILED, "refused_blocked", holder.id, lines)


def measure(company: Company) -> Outcome:
    """Steps 1-2 only (price capture and outcome measurement); never claims a slot, never calls an LLM."""
    now = company.clock.now()
    target = company.calendar.first_open_after(now)
    with company.db.session() as s:
        run_id = _new_run(s, company, target, company.paths.dryrun, False, kind="measure", slot=False)
    ctx = company.context(run_id, company.config, company.plan(target, company.config, None, False), {},
                          company.board())
    with ctx.transaction("runtime") as tx:
        tx.publish(RunStarted(kind="measure", target_session=target, slot=False, cohort_key=""))
        Runs.set_step(tx.session, run_id, 0, "done", now, "measurement only")
    statuses = Runtime([s for s in company.config.steps if s.id in (1, 2)]).run(ctx)
    return _finish(company, ctx, statuses, report=False)


def _frozen(company: Company, calibration: bool) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """(cohort key, cohort JSON, config snapshot): everything an LLM call of this run depends on."""
    specs = company.specs(calibration)
    key, key_json = company.cohort(specs, calibration)
    snapshot = {"calibration": calibration, "specs": {n: asdict(sp) for n, sp in specs.items()},
                "packages": package_versions(), "daily_fuse_usd": company.settings.budget.daily_fuse_usd,
                "company": company.config.model_dump(mode="json")}
    return key, key_json, snapshot


def _new_run(s: Any, company: Company, target: dt.date, dry: bool, calibration: bool, kind: str = "daily",
             slot: bool = True) -> str:
    key, key_json, snapshot = _frozen(company, calibration)
    run_id = f"{target:%Y%m%d}-{uuid.uuid4().hex[:6]}"
    Runs.create(s, id=run_id, kind="dryrun" if dry else kind, trading_date=target,
                slot=slot and not dry and kind == "daily", started_at=company.clock.now(), calibration=calibration,
                cohort_key=key if kind == "daily" else "", cohort=key_json if kind == "daily" else {},
                config_snapshot=snapshot)
    return run_id


def _refresh(row: Any, company: Company, calibration: bool) -> None:
    row.cohort_key, row.cohort, row.config_snapshot = _frozen(company, calibration)
    row.calibration, row.status = calibration, "running"


def _preflight(company: Company, ctx: RunContext, specs: dict[str, CallSpec], gateway: LLMGateway,
               calibration: bool, resumed: bool) -> tuple[list[str], str | None]:
    """-> (problems that stop the run, status for all LLM steps when they cannot run)."""
    problems: list[str] = []
    llm_stop: str | None = None
    dry = company.paths.dryrun and not company.rehearsal      # a rehearsal pays: key and fuse checks apply
    if not dry:
        if company.provider is None:
            problems.append(f"{company.settings.providers['anthropic'].api_key_env} is not set (.env); refused")
    current = {n: p.sha256 for n, (_c, p) in company.agent_parts().items()}
    problems += prompt_hash_problems(company.db, specs, current)
    _note_package_changes(company, ctx.run_id)
    agents = ctx.service("agents")
    plan = ctx.plan
    if not dry:                                          # the fuse (D36); a dry run uses the free fake model
        full_day = worst_full_day(agents, plan.max_candidates, ctx.config.tool_step_limit)
        fuse = company.settings.budget.daily_fuse_usd
        if full_day > fuse:
            problems.append(f"config: budget.daily_fuse_usd ${fuse:.2f} is below the worst case of a full day "
                            f"${full_day:.2f} ({plan.max_candidates} analysts and the CEO with one repair each, the "
                            f"screener loop at {ctx.config.tool_step_limit} steps); raise the fuse so it can never "
                            "cut a normal run")
        now = company.clock.now()
        others = gateway.budget.booked(*day_window(now)) - gateway.budget.booked(*day_window(now), run_id=ctx.run_id)
        if not problems and fuse - others < full_day:
            llm_stop = "budget_reached"
            with company.db.session() as s:
                Runs.add_note(s, ctx.run_id, f"daily fuse: other calls already booked ${others:.2f} today, so a full "
                                             f"day (${full_day:.2f}) no longer fits under ${fuse:.2f}; no LLM step runs")
        cap = company.settings.budget.monthly_cap_usd
        if not problems and llm_stop is None and cap is not None:          # the monthly budget (D51)
            month = month_window(now)
            spent = gateway.budget.booked(*month) - gateway.budget.booked(*month, run_id=ctx.run_id)
            minimal = worst_full_day(agents, MIN_DAY_ASSESSMENTS, ctx.config.tool_step_limit)
            if cap - spent < minimal:
                llm_stop = "budget_reached"
                with company.db.session() as s:
                    Runs.add_note(s, ctx.run_id, f"monthly cap: ${spent:.2f} of ${cap:.2f} is spent this month, and a "
                                                 f"minimal day (the screener, {MIN_DAY_ASSESSMENTS} analysts and the CEO "
                                                 f"at worst case) may cost ${minimal:.2f}; no LLM step runs")
    status = company.finviz.fetcher.status()
    if status["breaker_open"]:
        problems.append(f"Finviz circuit breaker open until {status['breaker_until']} ({status['breaker_reason']})")
    elif status["requests_today"] + plan.finviz_cap > status["daily_cap"]:
        problems.append(f"Finviz daily cap: {status['requests_today']} of {status['daily_cap']} used today")
    if problems:
        return problems, llm_stop
    try:
        health = ctx.finviz_call(company.finviz.health)
    except FinvizGatewayError as e:
        return [f"Finviz health check: {type(e).__name__}: {e}"], llm_stop
    if not health["ok"]:
        return [f"Finviz health check failed: {health['problems']}"], llm_stop
    if health.get("warnings"):                           # a few empty MSFT fields: Finviz shows no value
        with company.db.session() as s:
            Runs.add_note(s, ctx.run_id, "Finviz health check, the run continues: " + "; ".join(health["warnings"]))
    browser = getattr(ctx.services.get("news"), "browser", None)
    if browser is not None:                              # a driver for the installed Chrome, before any news page
        ready = browser.prepare()                        # a failure: the browser is off with its reason, which the
        log.info("browser before the news reading: %s", ready)      # end of the run writes into the run notes
    if not company.paths.dryrun:
        path, _ = backup_daily(company.db, company.paths.backups_dir, ny_date(company.clock.now()),
                               company.config.backups.keep)
        log.info("backup %s", path)
    if not resumed:
        with company.db.session() as s:
            row = Runs.get(s, ctx.run_id)
        with ctx.transaction("runtime") as tx:
            tx.publish(RunStarted(kind=row.kind, target_session=plan.target_session, slot=row.slot,
                                  cohort_key=row.cohort_key, calibration=calibration))
    with company.db.session() as s:
        Runs.set_step(s, ctx.run_id, 0, "done", company.clock.now(), "preflight passed")
    return [], llm_stop


def _note_package_changes(company: Company, run_id: str) -> None:
    """A run note when anthropic, pydantic or sqlalchemy differ from the previous run (visible in the report)."""
    with company.db.session() as s:
        row = Runs.get(s, run_id)
        prev = s.scalars(select(RunRow).where(RunRow.kind.in_(("daily", "dryrun")), RunRow.id != run_id,
                                              RunRow.started_at < row.started_at)
                         .order_by(RunRow.started_at.desc())).first()
        now, before = row.config_snapshot.get("packages", {}), (prev.config_snapshot.get("packages", {}) if prev
                                                                else {})
        changed = [f"{k} {before[k]} -> {v}" for k, v in sorted(now.items()) if k in before and before[k] != v]
        if changed:
            Runs.add_note(s, run_id, "package versions changed since the previous run: " + ", ".join(changed))


def worst_full_day(agents: dict[str, Agent], max_candidates: int, tool_step_limit: int) -> float:
    w = {n: agents[n].worst_case_usd(PLANNING_CHARS[n]) for n in PLANNING_CHARS}
    return full_day_worst_case(w["screener_specialist"], w["news_analyst"], w["ceo"], max_candidates, tool_step_limit)


def prompt_hash_problems(db: Database, specs: dict[str, CallSpec],
                         current: dict[str, str] | None = None) -> list[str]:
    """A prompt file edited without a version bump would hide a change inside an old version (D35)."""
    out = [f"prompts/{specs[n].prompt_version}.md changed during this run; rerun after restoring it"
           for n, h in (current or {}).items() if n in specs and specs[n].prompt_hash != h]
    with db.session() as s:
        for spec in specs.values():
            seen = set(s.scalars(select(LlmCallRow.prompt_hash).where(LlmCallRow.prompt_version == spec.prompt_version,
                                                                      LlmCallRow.provider != "fake").distinct()))
            if seen - {spec.prompt_hash, ""}:
                out.append(f"prompts/{spec.prompt_version}.md changed since it was used; save it as a new version")
    return out


def _finish(company: Company, ctx: RunContext, statuses: dict[int, str], report: bool = True,
            reports_dir: Path | None = None, report_name: str | None = None) -> Outcome:
    problems = [f"step {sid}: {st}" for sid, st in sorted(statuses.items()) if st in PROBLEMS]
    problems += _candidate_failures(ctx)
    _note_driver_log(company, ctx)
    status = "blocked" if "blocked" in statuses.values() else ("completed_with_issues" if problems else "completed")
    return _close(company, ctx, status, problems, statuses, report, reports_dir, report_name)


def _candidate_failures(ctx: RunContext) -> list[str]:
    out = []
    for m in ctx.board.messages(ctx.run_id, "assessment.completed"):
        p = m.parsed()
        if p.status in ("failed", "refused", "truncated"):
            out.append(f"candidate {p.ticker}: {p.status} ({p.note[:200]})")
    for m in ctx.board.messages(ctx.run_id, "prices.captured"):
        p = m.parsed()
        if p.failed:
            out.append(f"price capture failed for {', '.join(p.failed)}")
        if p.alpaca.status == "failed" or p.alpaca.errors:             # D47: a gap Alpaca should have filled
            out.append(f"alpaca: {p.alpaca.status}: {'; '.join(p.alpaca.errors)[:300]}")
    if ctx.board.latest(ctx.run_id, "assessments.completed") is not None:   # D46: news reading problems to see
        finviz = ctx.services.get("finviz")
        state = finviz.fetcher.status() if finviz is not None else {}
        if state.get("articles_blocked"):
            out.append(f"Finviz article pages are stopped for today ({state.get('articles_blocked_reason')}): the "
                       "news reader used other sources")
        reader = ctx.services.get("news")
        browser = getattr(reader, "browser", None)
        if browser is not None and browser.unavailable:
            out.append(f"the browser for news pages could not start: {browser.unavailable[:900]}")
    return out


def _note_driver_log(company: Company, ctx: RunContext) -> None:
    """The run's ChromeDriver log in the run notes: information for the next crash, not a problem (owner 2026-10-27;
    the report's "Sorunlar" leaves it out, and it does not make the run completed_with_issues)."""
    path = getattr(getattr(ctx.services.get("news"), "browser", None), "driver_log", None)
    if path is not None and path.exists():
        with company.db.session() as s:
            Runs.add_note(s, ctx.run_id, f"{DRIVER_LOG_NOTE}{path}")


def _close(company: Company, ctx: RunContext, status: str, problems: list[str],
           statuses: dict[int, str] | None = None, report: bool = True, reports_dir: Path | None = None,
           report_name: str | None = None) -> Outcome:
    now = company.clock.now()
    with company.db.session() as s:
        row = Runs.get(s, ctx.run_id)
        row.status, row.ended_at = status, now
        row.cost_usd = float(s.scalar(select(func.coalesce(func.sum(func.coalesce(
            LlmCallRow.cost_usd, LlmCallRow.reserved_usd)), 0.0)).where(LlmCallRow.run_id == ctx.run_id)))
        for p in problems:
            if p not in row.notes:
                row.notes = [*row.notes, p]
    path = None
    if report:
        from company.departments.audit.reports import write_daily
        path = write_daily(company.db, reports_dir or company.paths.reports_dir, ctx.run_id, company.calendar,
                           prices=company.settings.price_table().prices,
                           chars_per_token=company.settings.chars_per_token,
                           fuse_usd=company.settings.budget.daily_fuse_usd, name=report_name,
                           monthly_cap_usd=company.settings.budget.monthly_cap_usd,
                           budget_shared=company.budget_shared())
    if statuses is not None and ctx.board.latest(ctx.run_id, "run.completed") is None:
        with ctx.transaction("runtime") as tx:
            tx.publish(RunCompleted(status=status, steps={str(k): v for k, v in statuses.items()},
                                    notes=problems[:50]))
    code = EXIT_OK if status == "completed" else EXIT_FAILED
    lines = [f"run {ctx.run_id}: {status}"] + [f"  {p}" for p in problems]
    if path:
        lines.append(f"report: {path}")
    return Outcome(code, status, ctx.run_id, lines, path)


def rehearsal(company: Company, max_candidates: int = REHEARSAL_CANDIDATES) -> Outcome:
    """`company rehearsal`: the full pipeline with the real models, for review (owner request 2026-10-10).

    Writes only to the dry-run database (run kind `rehearsal`): no slot, no run window or cutoffs, no price capture or
    measurement, never in a scorecard, cohort or memory brief; the daily fuse applies. A zero-cost check of the API key
    and the models comes before any page load or paid call. Output: the daily report and a review of every hand-off,
    tool call, input, output and LLM call in data/reports/rehearsal/."""
    if not company.rehearsal:
        raise ValueError("a rehearsal needs Company.build(rehearsal=True): the dry-run database with the real models")
    lock = filelock.FileLock(str(company.paths.lock_file), timeout=0)
    company.paths.data_dir.mkdir(parents=True, exist_ok=True)
    try:
        lock.acquire()
    except filelock.Timeout:
        return Outcome(EXIT_REFUSED, "refused", lines=["another company run holds the lock; refused"])
    try:
        return _rehearsal(company, max_candidates)
    finally:
        lock.release()


def _rehearsal(company: Company, max_candidates: int) -> Outcome:
    note = "" if company.calendar.is_trading_day(ny_date(company.clock.now())) else REHEARSAL_NOTE
    return _adhoc(company, "rehearsal", max_candidates, note, company.paths.data_dir / "reports" / "rehearsal",
                  "daily-{run_id}.md", {})


def ask(company: Company, request: str, max_candidates: int = ASK_CANDIDATES) -> Outcome:
    """`company ask "<request>"` (D54): the screener, the analysts and the CEO with the real models on the owner's
    request, which every agent reads in its task message (ASK_NOTE); the mandate's limits still apply.

    Production database, run kind `ask`: no slot, no run window or cutoffs, no price capture; never in the daily
    scorecard, cohort or memory brief; its picks, assessed candidates and baseline are measured like a daily run's
    (trade outcomes from the next open). Refused on trading days in ASK_QUIET_NY (the scheduled daily run needs the
    lock then). Output: the report and the review in data/reports/asks/ and the picks."""
    if company.paths.dryrun or company.rehearsal:
        raise ValueError("an ask runs in the production database: Company.build() without dry_run or rehearsal")
    text = " ".join(request.split())
    if not text:
        return Outcome(EXIT_REFUSED, "refused", lines=["the request is empty; nothing was done"])
    if len(text) > ASK_MAX_CHARS:
        return Outcome(EXIT_REFUSED, "refused", lines=[
            f"the request has {len(text)} characters, at most {ASK_MAX_CHARS}; nothing was done"])
    now = company.clock.now()
    ny = now.astimezone(NY)
    trading = company.calendar.is_trading_day(ny.date())
    if trading and ASK_QUIET_NY[0] <= ny.time() < ASK_QUIET_NY[1]:
        return Outcome(EXIT_REFUSED, "refused", lines=[
            f"{ny:%H:%M} New York is in the scheduled daily run's window ({ASK_QUIET_NY[0]:%H:%M}-"
            f"{ASK_QUIET_NY[1]:%H:%M} on trading days); ask again after it; nothing was done"])
    note = "\n\n".join(n for n in ("" if trading else ASK_DAY_NOTE, ASK_NOTE.format(request=text)) if n)
    lock = filelock.FileLock(str(company.paths.lock_file), timeout=0)
    company.paths.data_dir.mkdir(parents=True, exist_ok=True)
    try:
        lock.acquire()
    except filelock.Timeout:
        return Outcome(EXIT_REFUSED, "refused", lines=["another company run holds the lock; refused"])
    try:
        out = _adhoc(company, "ask", max_candidates, note, company.paths.reports_dir / "asks", "ask-{run_id}.md",
                     {"request": text})
    finally:
        lock.release()
    if out.run_id:
        out.lines[1:1] = _pick_lines(company, out.run_id)
    return out


def _pick_lines(company: Company, run_id: str) -> list[str]:
    with company.db.session() as s:
        d = s.scalars(select(DecisionRow).where(DecisionRow.run_id == run_id)).first()
        if d is None:
            return ["  no decision was made"]
        picks = list(s.scalars(select(PredictionRow).where(PredictionRow.decision_id == d.id)
                               .order_by(PredictionRow.rank)))
    if not picks:
        return [f"  no pick: {d.no_pick_reason or d.status}"]
    return [f"  pick {p.rank}: {p.ticker} {p.direction}, conviction {p.conviction}, {p.horizon_sessions} sessions: "
            f"{p.rationale_tr}" for p in picks]


def _adhoc(company: Company, kind: str, max_candidates: int, note: str, out_dir: Path, name: str,
           extra: dict[str, Any]) -> Outcome:
    """A rehearsal or an ask: the full pipeline with the real models outside the daily slot, gates and deadlines at
    now + REHEARSAL_HOURS, no price capture or measurement step."""
    from company.departments.audit.review import write_review
    key_env = company.settings.providers["anthropic"].api_key_env
    if company.provider is None:
        return Outcome(EXIT_FAILED, "key_check_failed", lines=[f"{key_env} is not set (.env); nothing was done"])
    company.config = company.config.model_copy(update={"max_candidates": max_candidates})
    models = sorted({sp.model for sp in company.specs(False).values()})
    try:
        access = company.provider.check_access(models)
    except ProviderError as e:
        return Outcome(EXIT_FAILED, "key_check_failed", lines=[
            "API key check failed (zero cost; no page load and no paid call was made):", f"  {e}"])
    now = company.clock.now()
    target = company.calendar.first_open_after(now)
    far = now + dt.timedelta(hours=REHEARSAL_HOURS)
    with company.db.session() as s:
        run_id = _new_run(s, company, target, False, False, kind=kind, slot=False)
        row = Runs.get(s, run_id)
        row.config_snapshot = {**row.config_snapshot, kind: {
            "max_candidates": max_candidates, "task_note": note, "key_check": access,
            "gates_and_deadlines": far.astimezone(NY).isoformat(), **extra}}
        snapshot = row.config_snapshot
    specs = {n: CallSpec(**d) for n, d in snapshot["specs"].items()}
    gateway = company.llm_gateway(False)
    agents = company.agents(specs, gateway)
    plan = replace(company.plan(target, company.config, agents, False), analyst_cutoff=far, decision_cutoff=far,
                   deadline_override=far, task_note=note)
    ctx = company.context(run_id, company.config, plan, agents, company.board())
    problems, llm_stop = _preflight(company, ctx, specs, gateway, False, False)
    if problems:
        with company.db.session() as s:
            Runs.set_step(s, run_id, 0, "failed", company.clock.now(), "; ".join(problems)[:2000])
        out = _close(company, ctx, "preflight_failed", problems, report=False)
    else:
        with ctx.transaction("runtime") as tx:              # no price capture or measurement step (the daily run
            tx.publish(PricesCaptured(status="skipped", note=f"{kind}: no price capture"))     # measures an ask)
            tx.publish(OutcomesMeasured(status="skipped", note=f"{kind}: no outcome measurement"))
            Runs.set_step(tx.session, run_id, 1, "skipped", now, f"{kind}: no price capture")
            Runs.set_step(tx.session, run_id, 2, "skipped", now, f"{kind}: no outcome measurement")
        # no price capture or measurement (steps 1, 2) and no insider book (step 9, D63: the daily run keeps it)
        statuses = Runtime([st for st in company.config.steps if st.id not in (1, 2, 9)]).run(ctx, llm_stop=llm_stop)
        out = _finish(company, ctx, statuses, reports_dir=out_dir, report_name=name.format(run_id=run_id))
    review = write_review(company.db, out_dir, run_id)
    out.lines.insert(1, "  API key check (zero cost): " + "; ".join(access))
    out.lines.append(f"review: {review}")
    return out


def report_daily(company: Company, day: dt.date | None = None) -> Outcome:
    from company.departments.audit.reports import write_daily
    with company.db.session() as s:
        q = select(RunRow).where(RunRow.kind.in_(("daily", "dryrun")))
        if day is not None:
            q = q.where(RunRow.trading_date == day)
        run = s.scalars(q.order_by(RunRow.started_at.desc())).first()
    if run is None:
        return Outcome(EXIT_FAILED, "no_run", lines=[f"no daily run{f' for {day}' if day else ''} in {company.db.url}"])
    path = write_daily(company.db, company.paths.reports_dir, run.id, company.calendar,
                       prices=company.settings.price_table().prices, chars_per_token=company.settings.chars_per_token,
                       fuse_usd=company.settings.budget.daily_fuse_usd,
                       monthly_cap_usd=company.settings.budget.monthly_cap_usd,
                       budget_shared=company.budget_shared())
    return Outcome(EXIT_OK, "written", run.id, [str(path)], path)


def status(company: Company) -> Outcome:
    from company.services.database.repositories import cohort_labels
    now = company.clock.now()
    guard = company.budget_guard()
    lines = ["Last runs:"]
    with company.db.session() as s:
        labels = cohort_labels(s)
        for r in Runs.recent(s, 10):
            lines.append(f"  {r.id}  {r.kind:<7} {r.trading_date}  {r.status:<22} ${r.cost_usd:.4f}  "
                         f"finviz {r.finviz_requests}  cohort {labels.get(r.cohort_key, '-')}")
        open_outcomes = s.scalar(select(func.count()).select_from(OutcomeRow).where(OutcomeRow.status == "pending"))
        open_trades = s.scalar(select(func.count()).select_from(TradeOutcomeRow)
                               .where(TradeOutcomeRow.status == "pending"))
        latest = s.scalars(select(RunRow).where(RunRow.kind == "daily").order_by(RunRow.started_at.desc())).first()
        latest_any = s.scalars(select(RunRow).order_by(RunRow.started_at.desc())).first()
    if len(lines) == 1:
        lines.append("  (none)")
    spend = guard.spend(now, latest_any.id if latest_any else None)
    cap = guard.monthly_cap_usd
    lines += [f"Spend: last run ${spend.get('run', 0.0):.4f}, today ${spend['today']:.4f}, this month "
              f"${spend['month']:.4f}" + (f" of the ${cap:.2f} monthly cap" if cap else " (no monthly cap)") +
              f", last 30 days ${spend['last_30_days']:.4f}, since start ${spend['since_start']:.4f} (daily fuse "
              f"${guard.daily_fuse_usd:.2f} against runaway bugs)",
              f"Open measurements: {open_outcomes} close-to-close, {open_trades} trade outcomes (D51)",
              f"Current cohort: {labels.get(latest.cohort_key, '-') if latest else '-'}"
              f"{f' ({latest.cohort_key})' if latest else ''}",
              f"Finviz gateway: {company.finviz.fetcher.status()}"]
    news, prices_config = company.news_settings, company.services.get("prices_config")
    if prices_config is not None:
        alp = prices_config.alpaca
        lines.append(f"Alpaca daily bars: {'configured' if company.services.get('bars') is not None else 'not configured'}"
                     f" (.env {alp.key_id_env} and {alp.secret_env})")
    if news is not None:
        edgar = getattr(company.services.get("news"), "edgar", None)
        lines.append(f"SEC EDGAR fallback: {'on' if edgar is not None and edgar.enabled else 'off'}"
                     f" (.env {news.sec.contact_email_env})")
    return Outcome(EXIT_OK, "ok", lines=lines)


def report_weekly(company: Company) -> Outcome:
    from company.departments.audit.reports import write_weekly
    cfg, b = company.config, company.config.bootstrap
    path = write_weekly(company.db, company.paths.reports_dir, company.clock.now(), list(cfg.horizons),
                        cfg.primary_horizon, b.resamples, b.level, b.seed,
                        company.services["trades"].primary_rule)
    return Outcome(EXIT_OK, "written", lines=[str(path)], report=path)
