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
            "promot", "pump-and-dump"]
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
    for phrase in REQUIRED:
        assert phrase in text.lower(), f"{name} prompt lacks {phrase!r}"
    assert not FORBIDDEN.search(text)
    assert not re.search(r"\b20\d\d-\d\d-\d\d\b", text)            # no dates in the cached system text


def test_output_schemas_are_valid_structured_output_schemas():
    for model in OUTPUT_SCHEMAS.values():
        api_schema(model)                                          # raises on optional or nullable fields
