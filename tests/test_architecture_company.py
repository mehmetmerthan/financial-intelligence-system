"""Architecture rules of the company (docs/01-architecture.md §7; decisions D19, D21, D24).

The network allowlist and the finviz.com rule live in tests/finviz/test_architecture.py.
"""
from __future__ import annotations

import ast
import os
import re
from pathlib import Path

import pytest

from company.core.agent import AgentConfig
from company.core.board import Board
from company.core.config import CompanyConfig
from company.core.contracts import OUTPUT_SCHEMAS
from company.core.message import payload_model
from company.departments.audit.department import Audit
from company.departments.executive.department import Executive
from company.departments.research.department import Research
from company.departments.risk.department import Risk
from company.departments.risk.rules import RiskSettings
from company.llm.settings import LLMSettings
from company.services.finviz.catalog import Catalog
from tests.support.finviz_site import ROOT

SRC = ROOT / "src" / "company"
DEPTS = SRC / "departments"
PROVIDER_SDKS = {"anthropic", "openai"}
# "alpaca" left the list on 2026-10-16 (owner decision, D47): Alpaca is the market-data source for daily bars; its
# trading API stays out (test_alpaca_is_market_data_only).
BROKER_PARTS = {"broker", "brokers", "trading", "orders"}
ALPACA_TRADING = re.compile(r"/v2/(orders|positions|account|watchlists|options)\b|submit_order|TradingClient|"
                            r"live_trading|api\.alpaca\.markets/v2/(?!assets)", re.I)
TRADING_HOST = re.compile(r"(paper-)?api\.alpaca\.markets")
BROKER_MODULES = {"alpaca", "alpaca_trade_api", "ib_insync", "ibapi", "ccxt", "robin_stocks", "schwab",
                  "tda", "tdameritrade", "webull", "tastytrade", "ib_async"}


def py_files(base: Path) -> list[Path]:
    return [p for p in base.rglob("*.py") if "__pycache__" not in p.parts]


def imports(path: Path) -> list[tuple[str, int]]:
    """(module, relative level) of every import in the file, lazy ones included."""
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out += [(a.name, 0) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            out.append((node.module or "", node.level))
    return out


def department_names() -> list[str]:
    return sorted(p.name for p in DEPTS.iterdir() if (p / "__init__.py").exists())


def resolve(f: Path, module: str, level: int) -> str:
    """Absolute module name of an import in file `f` (relative imports resolved against its package)."""
    if level == 0:
        return module
    pkg = list(f.relative_to(ROOT / "src").parts[:-1])
    base = pkg[:len(pkg) - (level - 1)]
    return ".".join(base + ([module] if module else []))


def test_departments_never_import_each_other():
    bad = []
    for name in department_names():
        for f in py_files(DEPTS / name):
            for module, level in imports(f):
                target = resolve(f, module, level)
                if target.startswith("company.departments.") and target.split(".")[2] != name:
                    bad.append(f"{f.relative_to(ROOT)} imports {target}")
    assert bad == []


def test_the_import_rule_catches_relative_imports(tmp_path):
    f = DEPTS / "executive" / "department.py"
    assert resolve(f, "research.schemas", 2) == "company.departments.research.schemas"
    assert resolve(f, "schemas", 1) == "company.departments.executive.schemas"


def test_only_the_llm_provider_adapters_import_provider_sdks():
    bad = [f"{f.relative_to(ROOT)} imports {m}" for f in py_files(SRC) for m, level in imports(f)
           if level == 0 and m.split(".")[0] in PROVIDER_SDKS and f.parent != SRC / "llm" / "providers"]
    assert bad == []


def test_no_broker_or_trading_code_exists():
    paths = [p for p in SRC.rglob("*") if "__pycache__" not in p.parts]
    named = [str(p.relative_to(ROOT)) for p in paths if BROKER_PARTS & {part.lower() for part in
                                                                      p.relative_to(SRC).with_suffix("").parts}]
    assert named == []
    files = py_files(SRC) + py_files(ROOT / "scripts") + py_files(ROOT / "tests")
    used = [f"{f.relative_to(ROOT)}: {m}" for f in files for m, level in imports(f)
            if level == 0 and m.split(".")[0] in BROKER_MODULES]
    assert used == []
    deps = re.findall(r'^\s*"([A-Za-z0-9_.\-]+)', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), flags=re.M)
    assert not {d.lower().replace("-", "_") for d in deps} & BROKER_MODULES


def test_alpaca_is_market_data_only():
    """D47, D56: one module talks to Alpaca: its market-data host, and on the trading host only the read-only asset
    list (GET /v2/assets); no order, position, account, trading client or other path appears."""
    named = sorted(str(p.relative_to(ROOT)) for p in SRC.rglob("*.py") if "alpaca" in p.stem.lower())
    assert named == [str((SRC / "services" / "prices" / "alpaca.py").relative_to(ROOT))]
    texts = [(p, p.read_text(encoding="utf-8")) for p in [*SRC.rglob("*.py"), *(ROOT / "config").glob("*.yaml")]]
    assert [str(p.relative_to(ROOT)) for p, t in texts if ALPACA_TRADING.search(t)] == []
    prices = (ROOT / "config" / "prices.yaml").read_text(encoding="utf-8")
    assert re.search(r"^\s*base_url:\s*https://data\.alpaca\.markets\s*$", prices, re.M)
    host_lines = [(str(p.relative_to(ROOT)), line.strip()) for p, t in texts for line in t.splitlines()
                  if TRADING_HOST.search(line)]
    assert host_lines == [("config/prices.yaml".replace("/", os.sep), "assets_base_url: https://paper-api.alpaca.markets")]
    code = (SRC / "services" / "prices" / "alpaca.py").read_text(encoding="utf-8")
    assert re.findall(r'"(/v\d[^"]*)"', code) == ["/v2/assets", "/v1beta1/news", "/v2/stocks/bars",
                                                   "/v1/corporate-actions"]               # D62: news, market data
    assert code.count("self._assets_client") == 3            # created, used once (GET /v2/assets), closed


def test_every_agent_config_points_to_existing_parts():
    settings = LLMSettings.load(ROOT / "config" / "llm.yaml")
    catalog = Catalog(ROOT)
    configs = sorted(DEPTS.glob("*/agents/*.yaml"))
    assert len(configs) == 3
    for path in configs:
        cfg = AgentConfig.load(path)
        assert cfg.name == path.stem and cfg.department == path.parent.parent.name
        assert (ROOT / "prompts" / cfg.prompt).exists(), cfg.prompt
        assert cfg.output_schema in OUTPUT_SCHEMAS
        assert cfg.model_profile in settings.profiles
        assert set(cfg.tools) | set(cfg.inputs) <= set(catalog.v0_ids)


@pytest.mark.parametrize("name", department_names())
def test_every_department_has_a_docs_page_and_notes_for_claude(name):
    assert (ROOT / "docs" / "departments" / f"{name}.md").exists()
    assert (DEPTS / name / "CLAUDE.md").exists()


def test_the_step_table_matches_what_departments_declare():
    config = CompanyConfig.load(ROOT / "config" / "company.yaml")
    depts = {d.name: d for d in (Audit(), Research(), Executive(),
                                 Risk(RiskSettings.load(ROOT / "config" / "risk.yaml")))}
    assert set(config.departments) == set(depts) == set(department_names())
    for step in config.steps:
        d = depts[step.department]
        assert step.trigger in d.subscribes_to and step.emits in d.publishes, step.name
        payload_model(step.trigger), payload_model(step.emits)
    board = Board(None)                                   # registration rules apply to every department
    for d in depts.values():
        board.register(d)
