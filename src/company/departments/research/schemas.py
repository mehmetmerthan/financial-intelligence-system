"""Research validators: code checks what the screener specialist and the news analyst return.

Hard rules (counts, tickers, screen references) are exact; word and item limits are nominal (core/limits.py).
"""
from __future__ import annotations

from typing import Callable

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


def assessment_validator(ticker: str):
    def validate(a: Assessment) -> list[str]:
        errors: list[str] = []
        if a.ticker.upper() != ticker.upper():
            errors.append(f"ticker: this assessment is for {ticker}, not {a.ticker}")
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
