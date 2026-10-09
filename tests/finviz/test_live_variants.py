"""Page variants seen live on 2026-10-09 (masked gateway debug copies in tests/data/gateway_pages/; owner decision
2026-10-09): a quote page without a news table, a two-value cell with spaces inside the parentheses, and the guard
that keeps code-relevant fields strict while LLM-only cells fall back to their raw visible text."""
from __future__ import annotations

import json
import re
import sys

import pytest

from company.services.finviz import FinvizGateway
from company.services.finviz.errors import ParseError
from company.services.finviz.fetcher import mock_transport
from tests.support.finviz_site import QUOTE_FIXTURES, ROOT, Clock, FixtureSite, captured

PAGES = ROOT / "tests" / "data" / "gateway_pages"


def page(name: str) -> str:
    return (PAGES / f"{name}__2026-10-09.html").read_text(encoding="utf-8")


def gateway(tmp_path, overrides: dict[str, str]) -> FinvizGateway:
    site = FixtureSite()
    site.quote_override.update(overrides)
    clock = Clock(captured(QUOTE_FIXTURES["MSFT"][0]))
    return FinvizGateway(ROOT, data_dir=tmp_path / "data", transport=mock_transport(site), clock=clock,
                         sleep=clock.sleep)


def test_the_committed_copies_stay_masked():
    sys.path.insert(0, str(ROOT / "scripts" / "mapping"))
    import mask_hidden_data as M
    for name in ("aacp", "abr"):
        meta = json.loads((PAGES / f"{name}__2026-10-09.meta.json").read_text(encoding="utf-8"))
        text = page(name)
        assert M.mask_page(text, meta["section_id"], meta["url"]) == text, name


def test_a_page_without_a_news_table_has_no_news_and_says_so(tmp_path):
    gw = gateway(tmp_path, {"AACP": page("aacp")})
    news = gw.get_news("AACP")
    assert news.news == [] and any(n.startswith("news_table_missing") for n in news.meta.notes)
    assert gw.get_quote("AACP").header.ticker == "AACP"                # the rest of the page still parses


def test_spaces_inside_the_parentheses_are_a_known_format(tmp_path):
    q = gateway(tmp_path, {"ABR": page("abr")}).get_quote("ABR")
    snap = q.snapshot.model_dump()
    assert q.meta.parse_warnings == []
    assert 0.81 in snap.values() and 27.98 in snap.values()


def test_an_unknown_format_in_an_llm_only_cell_keeps_its_raw_text(tmp_path):
    html = page("abr").replace('<b>0.81 (<span class="color-text is-positive">27.98%</span>)</b>', "<b>0.81 / 27.98%</b>")
    assert html != page("abr")
    q = gateway(tmp_path, {"ABR": html}).get_quote("ABR")
    (w,) = q.meta.parse_warnings
    assert w["field"] == "dividend_est" and w["raw"] == "0.81 / 27.98%" and "two-value cell" in w["problem"]
    assert q.snapshot.model_dump()["prev_close"] is not None           # the page did not fail


def test_fields_code_computes_with_stay_strict(tmp_path):
    html, n = re.subn(r"(>Prev Close</div></td><td[^>]*><div class=\"snapshot-td-content\"><b>)3\.09(</b>)",
                      r"\g<1>3.09 x\g<2>", page("abr"), count=1)
    assert n == 1
    with pytest.raises(ParseError, match="prev_close"):
        gateway(tmp_path, {"ABR": html}).get_quote("ABR")
