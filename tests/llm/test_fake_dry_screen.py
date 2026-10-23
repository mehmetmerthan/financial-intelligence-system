"""The dry run's screen (the fake screener of `run-daily --dry-run`): the firm's universe alone by 3-month average volume,
so a dry run gets up to max_candidates stocks whose news pages are read. The relative-volume screen used until
2026-10-23 listed one stock at 07:05 New York."""
from __future__ import annotations

import json

from company.llm.providers.base import LLMRequest
from company.llm.providers.fake_responders import DRY_SCREEN, screener_specialist
from company.services.finviz import FinvizGateway
from tests.support.finviz_site import ROOT


def request(results: list[dict], max_candidates: int = 15) -> LLMRequest:
    messages = [{"role": "user", "content": [{"type": "text", "text": f"Propose at most {max_candidates} candidates."}]}]
    if results:
        messages.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"t{i}",
                                                      "content": json.dumps(r)} for i, r in enumerate(results)]})
    return LLMRequest(agent="screener_specialist", model="fake", system="S", messages=messages, max_tokens=100,
                      timeout_s=1.0)


def test_the_dry_run_screen_is_the_universe_by_average_volume():
    assert DRY_SCREEN["filters"] == [] and (DRY_SCREEN["sort"], DRY_SCREEN["descending"]) == ("averagevolume", True)
    url = FinvizGateway(ROOT).build_screen(**DRY_SCREEN).url
    assert "o=-averagevolume" in url and "sh_relvol" not in url
    first = screener_specialist(request([]))
    assert first.tool_uses == [("build_screen", DRY_SCREEN)]


def test_a_dry_run_gets_up_to_max_candidates_from_the_screen():
    rows = [{"ticker": "SPY"}] + [{"ticker": f"T{i:02d}"} for i in range(20)]
    reply = screener_specialist(request([{"url": "u"}, {"screen_id": 1, "rows": rows}]))
    picks = [c["ticker"] for c in reply.json["candidates"]]
    assert picks == [f"T{i:02d}" for i in range(15)]                        # SPY is never a candidate
