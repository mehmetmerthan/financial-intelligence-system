"""An offline company for tests: real configs and prompts, the fixture Finviz site, the fake LLM and one fake clock
shared by the runtime and the Finviz gateway."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from company.core.agent import Agent, AgentConfig, Prompt, agent_config_path
from company.core.board import Board
from company.core.clock import NY, FakeClock, load_calendar
from company.core.config import CompanyConfig, Mandate
from company.core.department import RunContext, RunPlan
from company.departments.executive.department import Executive
from company.departments.research.department import Research
from company.llm.budget import BudgetGuard
from company.llm.gateway import LLMGateway
from company.llm.providers.fake import FakeProvider
from company.llm.providers.fake_responders import DRY_RUN_SCRIPTS
from company.llm.settings import LLMSettings
from company.services.database.engine import Database
from company.services.database.repositories import Runs
from company.services.database.tables import RunRow
from company.services.finviz import FinvizGateway
from company.services.finviz.fetcher import mock_transport
from company.services.memory.briefs import MemoryService

from .finviz_site import ROOT, FixtureSite, fixture_rules

MONDAY_PREMARKET = dt.datetime(2026, 10, 5, 8, 0, tzinfo=NY)       # bars of Friday 2026-10-02, entry 2026-10-05
AGENTS = (("research", "screener_specialist"), ("research", "news_analyst"), ("executive", "ceo"))
TREE = ROOT / "docs" / "finviz" / "screener-tree.stock.md"


class World:
    def __init__(self, tmp_path: Path, scripts: dict | None = None, at: dt.datetime = MONDAY_PREMARKET,
                 daily_cap: float = 20.0, run_id: str = "r1", site: FixtureSite | None = None) -> None:
        self.clock = FakeClock(at)
        self.site = site or FixtureSite()
        self.finviz = FinvizGateway(ROOT, data_dir=tmp_path / "finviz", rules_path=fixture_rules(tmp_path),
                                    transport=mock_transport(self.site),
                                    clock=self.clock.time, sleep=self.clock.sleep)
        self.db = Database.for_file(tmp_path / "company.db")
        self.db.create_schema()
        self.calendar = load_calendar(ROOT)
        self.config = CompanyConfig.load(ROOT / "config" / "company.yaml")
        self.settings = LLMSettings.load(ROOT / "config" / "llm.yaml")
        self.fake = FakeProvider(scripts if scripts is not None else dict(DRY_RUN_SCRIPTS))
        self.llm = LLMGateway(providers={"anthropic": self.fake}, prices=self.settings.price_table(),
                              budget=BudgetGuard(self.db, daily_cap), db=self.db, clock=self.clock,
                              sleep=self.clock.sleep, chars_per_token=self.settings.chars_per_token)
        self.agents = {name: self.agent(dept, name) for dept, name in AGENTS}
        self.board = Board(self.db)
        self.board.register(Research())
        self.board.register(Executive())
        self.run_id = run_id
        self.ctx = self.context(run_id)

    def agent(self, dept: str, name: str) -> Agent:
        cfg = AgentConfig.load(agent_config_path(ROOT, dept, name))
        prompt = Prompt.load(ROOT, cfg.prompt)
        spec = self.settings.spec(name, cfg.model_profile, effort=cfg.effort, max_tokens=cfg.max_tokens,
                                  prompt_version=prompt.version, prompt_hash=prompt.sha256)
        refs = [("Stock screener tree", TREE.read_text(encoding="utf-8"))] if name == "screener_specialist" else []
        return Agent(cfg, prompt, spec, self.llm, refs)

    def context(self, run_id: str, max_candidates: int = 5) -> RunContext:
        day = self.calendar.first_open_after(self.clock.now())
        at = lambda t: dt.datetime.combine(day, t, NY)      # noqa: E731
        plan = RunPlan(target_session=day, open_at=self.calendar.session_open(day),
                       analyst_cutoff=at(self.config.run.analyst_cutoff),
                       decision_cutoff=at(self.config.run.decision_cutoff), max_candidates=max_candidates,
                       ceo_hold_back_usd=self.agents["ceo"].worst_case_usd(40_000),
                       analyst_reserve_usd=self.agents["news_analyst"].worst_case_usd(20_000))
        with self.db.session() as s:
            if s.get(RunRow, run_id) is None:
                Runs.create(s, id=run_id, kind="daily", trading_date=day, slot=True, started_at=self.clock.now())
        memory = MemoryService(self.db, self.config.memory)
        mandate = Mandate.load(ROOT / "config" / "mandate.yaml").text()
        return RunContext(run_id=run_id, clock=self.clock, calendar=self.calendar, db=self.db, board=self.board,
                          config=self.config, plan=plan,
                          services={"finviz": self.finviz, "agents": self.agents, "memory": memory,
                                    "mandate": mandate})

    def close(self) -> None:
        self.db.dispose()
