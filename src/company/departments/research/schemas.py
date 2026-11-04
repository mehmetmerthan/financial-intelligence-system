"""Research validators: code checks what the screener specialist and the news analyst return.

Hard rules (counts, tickers, screen references, evidence that quotes an input headline, a quote that appears in the
cited article's text) are exact; word and item limits are nominal (core/limits.py).
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Callable

from company.core.contracts import Assessment, CandidateList
from company.core.limits import check_items, check_words

NOMINAL = {"screen_rationale": 50, "candidate_reason": 25, "catalyst": 30, "evidence_items": 5, "evidence_why": 25,
           "evidence_quote": 30, "flag_items": 5, "flag_words": 20, "summary": 80, "left_out_reason": 15}
# The prompt's "up to 5" evidence items (owner 2026-10-26): more rows are cut to the first 5 without a repair.
EVIDENCE_MAX = 5
EVIDENCE_FIELDS = ("headline", "date", "source", "article", "quote", "why")
_PUNCT = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'", "“": '"',
                        "”": '"', "„": '"', "″": '"', "–": "-", "—": "-", "‒": "-",
                        "‑": "-", "−": "-", " ": " ", " ": " ", " ": " "})
_INVISIBLE = re.compile("[­​‌‍⁠﻿]")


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
        left = [x.ticker.upper() for x in v.left_out]
        if len(left) != len(set(left)):
            errors.append("left_out: each ticker once")
        for x in v.left_out:
            rows = screens.get(x.screen_id)
            if rows is None:
                errors.append(f"left_out {x.ticker}: screen_id {x.screen_id} was not run in this session")
            elif x.ticker.upper() not in rows:
                errors.append(f"left_out {x.ticker}: not in the rows of screen {x.screen_id}")
            if x.ticker.upper() in tickers:
                errors.append(f"left_out {x.ticker}: also a candidate")
            check_words(errors, f"left_out {x.ticker} reason", x.reason, NOMINAL["left_out_reason"])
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


def input_articles(data: dict[str, Any]) -> dict[str, tuple[str, str, str]]:
    """Article id -> (date, headline, text) of every full text the analyst was given (D46)."""
    return {str(a.get("id")): (str(a.get("date") or ""), a.get("headline") or "", a.get("text") or "")
            for a in data.get("articles") or []}


def quote_norm(text: str) -> str:
    """A quote and an article compared after NFKC, typographic quotes and dashes, invisible characters, whitespace
    and case are normalised; nothing else is forgiven (the quote must be a contiguous passage)."""
    t = unicodedata.normalize("NFKC", str(text)).translate(_PUNCT)
    t = _INVISIBLE.sub("", t)
    return " ".join(t.split()).casefold()


def _strip_quote(q: str) -> str:
    """Surrounding quote marks, a leading ellipsis and trailing punctuation are not part of the passage."""
    q = q.strip()
    for opening, closing in (('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’")):
        if len(q) >= 2 and q.startswith(opening) and q.endswith(closing):
            q = q[1:-1].strip()
    return q.lstrip(".… ").rstrip(" .,;:…")


def assessment_validator(ticker: str, headlines: list[tuple[str, str]],
                         articles: dict[str, tuple[str, str, str]] | None = None):
    """`headlines`: input_headlines() of the analyst's input. Every evidence item must quote one of them, with the
    same date and the same title after whitespace and case normalisation (desk review 2026-10-10). An item that cites
    an article (D46) must use that article's headline and date, and its quote must appear in the article's stored
    text (quote_norm); this checks the facts behind the item, not only its title (known issue c)."""
    known = {(date, _norm(title)) for date, title in headlines}
    texts = {ref: (date, _norm(title), quote_norm(text)) for ref, (date, title, text) in (articles or {}).items()}

    def validate(a: Assessment) -> list[str]:
        # a fully empty evidence row (SEDG 2026-10-13, GRML 2026-10-14) is dropped here, not repaired at a cost; the
        # department notes how many (validate.dropped)
        blank = [e for e in a.evidence if not any(str(getattr(e, f)).strip() for f in EVIDENCE_FIELDS)]
        if blank:
            a.evidence = [e for e in a.evidence if any(str(getattr(e, f)).strip() for f in EVIDENCE_FIELDS)]
        validate.dropped = len(blank)
        validate.cut = max(0, len(a.evidence) - EVIDENCE_MAX)     # rows beyond the first 5: dropped, not repaired
        if validate.cut:
            a.evidence = a.evidence[:EVIDENCE_MAX]
        errors: list[str] = []
        if a.ticker.upper() != ticker.upper():
            errors.append(f"ticker: this assessment is for {ticker}, not {a.ticker}")
        for i, e in enumerate(a.evidence):
            ref = e.article.strip().upper()
            if (e.date.strip(), _norm(e.headline)) not in known:
                errors.append(f"evidence {i + 1}: no headline in the input reads {e.headline!r} on {e.date}; quote a "
                              "headline title or the why_moving line exactly, with the date it shows")
            if not ref:
                if e.quote.strip():
                    errors.append(f"evidence {i + 1}: a quote needs the id of the article it comes from (article)")
                continue
            if ref not in texts:
                errors.append(f"evidence {i + 1}: article {e.article!r} is not in the input; cite one of "
                              f"{sorted(texts) or 'none'} or leave article and quote empty")
                continue
            date, title, text = texts[ref]
            if (e.date.strip(), _norm(e.headline)) != (date, title):
                errors.append(f"evidence {i + 1}: article {ref} is the text of the headline on {date}; give that "
                              "headline and date")
            q = quote_norm(_strip_quote(e.quote))
            if not q:
                errors.append(f"evidence {i + 1}: an item that cites article {ref} quotes a short passage from it")
            elif q not in text:
                errors.append(f"evidence {i + 1}: the quote does not appear in article {ref}; copy a passage exactly, "
                              "without changing or leaving out words")
        check_words(errors, "catalyst", a.catalyst, NOMINAL["catalyst"])
        check_words(errors, "summary", a.summary, NOMINAL["summary"])
        for i, e in enumerate(a.evidence):
            check_words(errors, f"evidence {i + 1} why", e.why, NOMINAL["evidence_why"])
            if e.quote.strip():
                check_words(errors, f"evidence {i + 1} quote", e.quote, NOMINAL["evidence_quote"])
        for name in ("red_flags", "thesis_breakers"):
            items = getattr(a, name)
            check_items(errors, name, items, NOMINAL["flag_items"])
            for i, item in enumerate(items):
                check_words(errors, f"{name} {i + 1}", item, NOMINAL["flag_words"])
        return errors
    validate.dropped = validate.cut = 0
    return validate
