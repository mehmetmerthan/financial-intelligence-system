"""Research validators: code checks what the screener specialist and the news analyst return.

Hard rules (counts, tickers, screen references, evidence that quotes an input headline) are exact; word and item limits
are nominal (core/limits.py).
"""
from __future__ import annotations

from typing import Any, Callable

from company.core.contracts import Assessment, CandidateList
from company.core.limits import check_items, check_words

NOMINAL = {"screen_rationale": 50, "candidate_reason": 25, "catalyst": 30, "evidence_items": 5, "evidence_why": 25,
           "flag_items": 5, "flag_words": 20, "summary": 80}


def candidate_list_validator(executed: Callable[[], dict[int, set[str]]], max_candidates: int):
    """`executed()` -> {screen_id: tickers in its rows} for the screens run in this attempt."""
    def validate(v: CandidateList) -> list[str]:
        screens = executed()
        errors: list[str] = []
        noted = [s.screen_id for s in v.screens]
        for sid in sorted(set(noted) - set(screens)):
            errors.append(f"screens: screen_id {sid} was not run in this session")
        for sid in sorted(set(screens) - set(noted)):
            errors.append(f"screens: add a rationale for screen_id {sid}")
        if len(noted) != len(set(noted)):
            errors.append("screens: each screen_id once")
        for s in v.screens:
            check_words(errors, f"screen {s.screen_id} rationale", s.rationale, NOMINAL["screen_rationale"])
        if len(v.candidates) > max_candidates:
            errors.append(f"candidates: {len(v.candidates)} given; at most {max_candidates} allowed today")
        tickers = [c.ticker.upper() for c in v.candidates]
        if len(tickers) != len(set(tickers)):
            errors.append("candidates: each ticker once")
        for c in v.candidates:
            rows = screens.get(c.screen_id)
            if rows is None:
                errors.append(f"candidate {c.ticker}: screen_id {c.screen_id} was not run in this session")
            elif c.ticker.upper() not in rows:
                errors.append(f"candidate {c.ticker}: not in the rows of screen {c.screen_id}")
            check_words(errors, f"candidate {c.ticker} reason", c.reason, NOMINAL["candidate_reason"])
        return errors
    return validate


def _norm(text: str) -> str:
    return " ".join(str(text).split()).casefold()


def input_headlines(data: dict[str, Any]) -> list[tuple[str, str]]:
    """(date, title) of every headline the analyst was given, plus the why_moving line: what evidence may cite."""
    news = data.get("news") or {}
    out = [(str(n.get("news_datetime") or "")[:10], n.get("news_headline") or "") for n in news.get("news") or []]
    why = news.get("why_moving") or {}
    if why.get("why_moving_headline"):
        out.append((str(why.get("why_moving_datetime") or "")[:10], why["why_moving_headline"]))
    return out


def assessment_validator(ticker: str, headlines: list[tuple[str, str]]):
    """`headlines`: input_headlines() of the analyst's input. Every evidence item must quote one of them, with the
    same date and the same title after whitespace and case normalisation (desk review 2026-10-10)."""
    known = {(date, _norm(title)) for date, title in headlines}

    def validate(a: Assessment) -> list[str]:
        errors: list[str] = []
        if a.ticker.upper() != ticker.upper():
            errors.append(f"ticker: this assessment is for {ticker}, not {a.ticker}")
        for i, e in enumerate(a.evidence):
            if (e.date.strip(), _norm(e.headline)) not in known:
                errors.append(f"evidence {i + 1}: no headline in the input reads {e.headline!r} on {e.date}; quote a "
                              "headline title or the why_moving line exactly, with the date it shows")
        check_words(errors, "catalyst", a.catalyst, NOMINAL["catalyst"])
        check_words(errors, "summary", a.summary, NOMINAL["summary"])
        check_items(errors, "evidence", a.evidence, NOMINAL["evidence_items"])
        for i, e in enumerate(a.evidence):
            check_words(errors, f"evidence {i + 1} why", e.why, NOMINAL["evidence_why"])
        for name in ("red_flags", "thesis_breakers"):
            items = getattr(a, name)
            check_items(errors, name, items, NOMINAL["flag_items"])
            for i, item in enumerate(items):
                check_words(errors, f"{name} {i + 1}", item, NOMINAL["flag_words"])
        return errors
    return validate
