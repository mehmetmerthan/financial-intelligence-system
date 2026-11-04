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
VERSIONS = {"screener_specialist": 3, "news_analyst": 5, "ceo": 4}     # news_analyst v4: full texts (D46, 2026-10-16)
# news_analyst v5 and ceo v4 (2026-11-04, D51): the entry is the next session's open, under the mandate's trade plan
# screener_specialist v3 (2026-10-26): fill the list from usable rows, a reason for each one left out
NEWS_LIMITS = {"news_texts", "news_text_chars", "news_total_chars"}    # the full-text limits (D46), not capabilities
# Desk reviews of the prompts (v1 2026-10-10; v2 and v3 after the rehearsals): what each prompt must say.
PRICED = ["the key judgment", "the firm buys at the open of the next regular session",
          "a pre-market move is already in the entry price, the regular session's reaction is not",
          "judge whether the news is priced correctly at that entry",
          "under-reaction: the news is bigger than the move so far, or not yet understood; this favours continuation",
          "over-reaction: the move is bigger than the news warrants; this can favour a reversal",
          "fully priced: the move matches the news; there is no edge"]
REQUIRED_BY_AGENT = {
    "screener_specialist": ["mandatory filters", "earnings reported after yesterday's close or before today's open",
                            "major news", "analyst upgrades", "insider buying", "unusual pre-market movers",
                            "only the first pages of each screen are loaded", "sort order",
                            "fill the list up to the number of candidates the task message allows with usable rows",
                            "for every usable row you leave out, give that reason in `left_out`",
                            "a usable row is a row of your screens whose newest headline is from the last 7 days",
                            "the news analyst reads the news and the ceo does the final filtering",
                            "do not sort every screen by today's change", "relative volume",
                            "the universe filters (market cap, price, average volume, stocks only) are applied to "
                            "every screen automatically", "do not add them yourself",
                            "a candidate's reason describes what its row shows",
                            "never claim that a catalyst is positive or real"],
    "news_analyst": PRICED + ["the case is no catalyst",
                              "`pricing_case`: `under_reaction`, `over_reaction`, `fully_priced` or `no_catalyst`",
                              "one line that explains the `pricing_case`", "7 calendar days", "`no_recent_news`",
                              "10b5-1", "short float", "initiation", "1 = no edge (normally with `unclear`)",
                              "4 = clear edge", "5 = strong, well-supported view",
                              "never fill in details from memory",
                              "state only facts that appear in an article text, a headline title, the `why_moving` "
                              "line or a data field",
                              "a summary written by finviz, not an independent source",
                              # v4 (D46): the full texts and the quote rule
                              "`articles` holds one text per news event", "never guess what a cut or missing part said",
                              "a short `quote` copied exactly from that text",
                              "code checks every quote against the stored text",
                              "a press release states the company's own claims"],
    "ceo": PRICED + ["each `thesis` states which case applies", "the analyst's `pricing_case`",
                     "measured as the trade in the mandate's trade plan", "after trading costs",
                     "a pick that touches the stop is sold at a loss even if it recovers later",
                     'describe the conviction with exactly these turkish words: 1 "avantaj yok", 2 "zayıf", 3 "hafif '
                     'avantaj", 4 "belirgin avantaj", 5 "güçlü"', "pick only candidates the analyst rated `up`",
                     "same catalyst or theme", "one bet", "1 = no edge", "4 = clear edge",
                     "`rejected_note`: once for the day", "a summary, not an independent source"],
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
    version = VERSIONS[name]
    assert (ROOT / "prompts" / cfg.prompt).exists() and Prompt.load(ROOT, cfg.prompt).version.endswith(f".v{version}")
    for earlier in range(1, version):                    # earlier versions stay as the rehearsals saw them
        assert (ROOT / "prompts" / cfg.prompt.replace(f".v{version}.md", f".v{earlier}.md")).exists()
    assert set(cfg.tools + cfg.inputs) <= set(CATALOG.v0_ids)
    assert set(cfg.input_limits) <= set(cfg.inputs) | NEWS_LIMITS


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
