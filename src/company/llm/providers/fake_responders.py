"""Rule-based fake answers for the three v0 agents: offline tests and `company run-daily --dry-run`.

They read the request the way an agent would (tool results, the candidate's data, the day's assessments) and return
valid outputs, so a whole run can execute without a model. Every answer is plainly labelled as fake.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .base import LLMRequest
from .fake import FakeReply

# The dry run's one screen: the firm's universe alone (the mandatory filters are added at run time), by 3-month average
# volume, so a dry run gets up to max_candidates liquid stocks and reads their news pages. Today's volume is near zero
# before the open; the relative-volume screen used until 2026-10-23 listed one stock at 07:05 New York.
DRY_SCREEN = {"filters": [], "sort": "averagevolume", "descending": True, "columns": [1, 2, 6, 65, 66, 67]}
LABEL = "fake answer (dry run)"


def _tool_results(req: LLMRequest) -> list[dict[str, Any]]:
    out = []
    for m in req.messages:
        if m["role"] == "user" and isinstance(m["content"], list):
            out += [json.loads(b["content"]) for b in m["content"] if b.get("type") == "tool_result"]
    return out


def _max_candidates(req: LLMRequest) -> int:
    m = re.search(r"at most (\d+) candidates", req.messages[0]["content"][0]["text"])
    return int(m.group(1)) if m else 5


def screener_specialist(req: LLMRequest) -> FakeReply:
    results = _tool_results(req)
    if req.tool_choice == "auto" and not results:
        return FakeReply(tool_uses=[("build_screen", DRY_SCREEN)])
    if req.tool_choice == "auto" and "url" in results[-1] and "screen_id" not in results[-1]:
        return FakeReply(tool_uses=[("run_screen", {"url": results[-1]["url"]})])
    screens = [r for r in results if "screen_id" in r]
    picks = []
    for s in screens:
        for row in s.get("rows", []):
            t = row.get("ticker")
            if t and t != "SPY" and t not in [p["ticker"] for p in picks]:
                picks.append({"ticker": t, "reason": f"{LABEL}: listed by the screen.", "screen_id": s["screen_id"]})
    return FakeReply(json={"screens": [{"screen_id": s["screen_id"], "rationale": f"{LABEL}."} for s in screens],
                           "candidates": picks[:_max_candidates(req)], "left_out": []})


def _analyst_data(text: str) -> dict[str, Any]:
    m = re.search(r"```json\n(.*?)\n```", text, re.S)
    try:
        return json.loads(m.group(1)) if m else {}
    except ValueError:
        return {}


def news_analyst(req: LLMRequest) -> FakeReply:
    text = req.messages[0]["content"][0]["text"]
    ticker = re.search(r"Candidate: ([A-Z0-9.\-]+)\.", text).group(1)
    evidence = []
    articles = _analyst_data(text).get("articles") or []
    if articles:                                  # cite the first full text with an exact quote (D46)
        a = articles[0]
        evidence.append({"headline": a["headline"], "date": a["date"], "source": a.get("source") or "",
                         "article": a["id"], "quote": " ".join(a["text"].split()[:12]),
                         "why": f"{LABEL}: quoted from the article text."})
    return FakeReply(json={
        "ticker": ticker, "direction": "up", "confidence": 3, "expected_move": "small",
        "news_verdict": "no_recent_news", "pricing_case": "no_catalyst", "catalyst": f"{LABEL}: none identified",
        "evidence": evidence,
        "red_flags": [f"{LABEL}: not a real assessment"], "thesis_breakers": ["the price falls"],
        "summary": f"{LABEL}; no model was called."})


def ceo(req: LLMRequest) -> FakeReply:
    text = req.messages[0]["content"][0]["text"]
    assessments = json.loads(text.split("```json\n", 1)[1].split("\n```", 1)[0])
    ups = [a for a in assessments if a["direction"] == "up"][:3]
    picks = [{"ticker": a["ticker"], "direction": "up", "conviction": 2, "horizon_sessions": 5, "rank": i + 1,
              "thesis": f"{LABEL}.", "invalidation": "the price falls", "rationale_tr": "Deneme cevabı (dry run)."}
             for i, a in enumerate(ups)]
    return FakeReply(json={"predictions": picks, "rejected_note": f"{LABEL}.",
                           "no_pick_reason": "" if picks else f"{LABEL}: nothing to pick"})


DRY_RUN_SCRIPTS = {"screener_specialist": screener_specialist, "news_analyst": news_analyst, "ceo": ceo}
