"""Evidence rows (owner 2026-10-26, known issue a): a fully empty row is dropped without a paid repair, and more than
5 non-empty rows are cut to the first 5 without a repair (owner decision of the same afternoon)."""
from __future__ import annotations

import json

from company.core.contracts import Assessment, Evidence
from company.departments.research.schemas import EVIDENCE_MAX, assessment_validator
from company.llm.gateway import parse_output

HEADLINES = [(f"2026-10-1{i}", f"Acme signs contract number {i}") for i in range(7)]
BLANK = {"headline": "", "date": "", "source": "", "article": "", "quote": "", "why": ""}


def row(i: int) -> dict:
    date, title = HEADLINES[i]
    return {"headline": title, "date": date, "source": "Business Wire", "article": "", "quote": "",
            "why": "A signed contract adds revenue."}


def answer(evidence: list[dict]) -> dict:
    return {"ticker": "ACME", "direction": "up", "confidence": 3, "expected_move": "small", "news_verdict": "genuine",
            "pricing_case": "under_reaction", "catalyst": "A signed contract.", "evidence": evidence,
            "red_flags": [], "thesis_breakers": ["the contract is cancelled"], "summary": "A contract; under-reaction."}


def test_a_fully_empty_row_is_dropped_without_a_repair():
    """SEDG 2026-10-13 and GRML 2026-10-14: five good rows and a sixth blank one cost a repair call each."""
    v = assessment_validator("ACME", HEADLINES)
    value, errors = parse_output(json.dumps(answer([row(i) for i in range(5)] + [BLANK])), Assessment, [v])
    assert errors == [] and len(value.evidence) == 5 and v.dropped == 1
    value, errors = parse_output(json.dumps(answer([row(0), BLANK, BLANK])), Assessment, [v])
    assert errors == [] and len(value.evidence) == 1 and v.dropped == 2           # counted per answer


def test_more_than_five_real_rows_are_cut_to_the_first_five_without_a_repair():
    v = assessment_validator("ACME", HEADLINES)
    a = Assessment(**{**answer([]), "evidence": [Evidence(**row(i)) for i in range(EVIDENCE_MAX + 2)]})
    assert v(a) == [] and [e.headline for e in a.evidence] == [row(i)["headline"] for i in range(5)]
    assert (v.cut, v.dropped) == (2, 0)
    value, errors = parse_output(json.dumps(answer([row(i) for i in range(6)] + [BLANK])), Assessment, [v])
    assert errors == [] and len(value.evidence) == 5 and (v.cut, v.dropped) == (1, 1)
    half = Assessment(**{**answer([]), "evidence": [Evidence(**{**BLANK, "why": "only a reason"})]})
    assert any("no headline in the input" in e for e in v(half)) and v.dropped == 0   # not fully empty: checked
