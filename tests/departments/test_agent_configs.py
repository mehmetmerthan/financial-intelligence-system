"""Agent configs, prompts and contracts fit together (docs/01-architecture.md §7) and the prompts follow the rules."""
from __future__ import annotations

import re

import pytest

from company.core.agent import AgentConfig, Prompt, agent_config_path
from company.core.contracts import OUTPUT_SCHEMAS
from company.llm.schema import api_schema
from company.llm.settings import LLMSettings
from company.services.finviz.catalog import Catalog
from tests.support.company import AGENTS
from tests.support.finviz_site import ROOT

SETTINGS = LLMSettings.load(ROOT / "config" / "llm.yaml")
CATALOG = Catalog(ROOT)
REQUIRED = ["percent points", "null", "before the 09:30 open", "pre-market trading", "regular-session close",
            "promot", "pump-and-dump", "mandate"]
# Review of the v1 prompts by the architecture desk (2026-10-10): what each prompt must say.
REQUIRED_BY_AGENT = {
    "screener_specialist": ["mandatory filters", "earnings reported after yesterday's close or before today's open",
                            "major news", "analyst upgrades", "insider buying", "unusual pre-market movers",
                            "only the first pages of each screen are loaded", "sort order"],
    "news_analyst": ["the key judgment", "beyond that session", "priced in", "drift", "7 calendar days",
                     "`no_recent_news`", "10b5-1", "short float", "initiation", "1 = no edge (normally with `unclear`)",
                     "4 = clear edge", "5 = strong, well-supported view"],
    "ceo": ["the key judgment", "beyond that session", "pick only candidates the analyst rated `up`",
            "same catalyst or theme", "one bet", "1 = no edge", "4 = clear edge", "`rejected_note`: once for the day"],
}
# Separation of concerns (0002 D42): what the firm looks for lives in config/mandate.yaml and config/finviz_rules.yaml,
# never in a prompt; prompts name screen concepts, never filter or signal codes.
TARGETS = re.compile(r"\$\d[\d.,]*\s*(m|b|bn|mln|million|billion)\b|\bfive (trading )?sessions\b|\bnext five\b|"
                     r"\bsmall[- ](cap|compan|us)|\bus-listed\b|\betfs? or funds\b|"
                     r"average (daily )?volume (over|above)", re.I)
FORBIDDEN = re.compile(r"step[- ]by[- ]step|chain of thought|explain your reasoning|show your (work|reasoning)|"
                       r"think (out loud|aloud)", re.I)


@pytest.mark.parametrize("dept,name", AGENTS)
def test_agent_config_points_to_existing_parts(dept, name):
    cfg = AgentConfig.load(agent_config_path(ROOT, dept, name))
    assert (cfg.name, cfg.department) == (name, dept)
    assert cfg.model_profile in SETTINGS.profiles and cfg.output_schema in OUTPUT_SCHEMAS
    assert (ROOT / "prompts" / cfg.prompt).exists() and Prompt.load(ROOT, cfg.prompt).version.endswith(".v1")
    assert set(cfg.tools + cfg.inputs) <= set(CATALOG.v0_ids)
    assert set(cfg.input_limits) <= set(cfg.inputs)


@pytest.mark.parametrize("dept,name", AGENTS)
def test_prompts_state_the_conventions_and_never_ask_for_reasoning(dept, name):
    text = Prompt.load(ROOT, AgentConfig.load(agent_config_path(ROOT, dept, name)).prompt).text
    flat = " ".join(text.lower().split())                          # phrases may wrap across lines
    for phrase in REQUIRED + REQUIRED_BY_AGENT[name]:
        assert phrase in flat, f"{name} prompt lacks {phrase!r}"
    assert not FORBIDDEN.search(text)
    assert not re.search(r"\b20\d\d-\d\d-\d\d\b", text)            # no dates in the cached system text


@pytest.mark.parametrize("dept,name", AGENTS)
def test_prompts_hold_no_targets_and_no_screen_codes(dept, name):
    text = Prompt.load(ROOT, AgentConfig.load(agent_config_path(ROOT, dept, name)).prompt).text
    assert not TARGETS.search(text), TARGETS.search(text)
    codes = set(CATALOG.free_codes()) | set(CATALOG.signal_by_code)
    assert not codes & set(re.findall(r"[a-z0-9_]+", text.lower()))


def test_output_schemas_are_valid_structured_output_schemas():
    for model in OUTPUT_SCHEMAS.values():
        api_schema(model)                                          # raises on optional or nullable fields
