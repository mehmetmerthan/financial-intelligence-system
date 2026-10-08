"""Validators: exact hard rules, nominal word limits rejected only above 1.5 x (owner decision 2026-10-08)."""
from __future__ import annotations

from company.core.contracts import Assessment, CandidateList, PredictionSet
from company.departments.executive.schemas import prediction_set_validator
from company.departments.research.schemas import assessment_validator, candidate_list_validator


def text(n):
    return " ".join(["word"] * n)


def assessment(**kw):
    base = dict(ticker="KOSS", direction="up", confidence=3, expected_move="small", news_verdict="genuine",
                catalyst="Earnings beat", evidence=[], red_flags=[], thesis_breakers=[], summary=text(80))
    return Assessment(**{**base, **kw})


def test_word_limits_tolerate_half_again_the_nominal_value():
    v = assessment_validator("KOSS")
    assert v(assessment(summary=text(120))) == []
    assert v(assessment(summary=text(121))) == ["summary has 121 words; keep it to about 80"]
    assert v(assessment(red_flags=[text(5)] * 8)) == []                # 5 items nominal -> 8 allowed
    assert "red_flags: 9 items" in v(assessment(red_flags=[text(5)] * 9))[0]
    assert "this assessment is for KOSS" in v(assessment(ticker="MSFT"))[0]


def test_candidate_list_rules_are_exact():
    executed = lambda: {7: {"KOSS", "MSFT"}, 8: {"TDUP"}}    # noqa: E731
    v = candidate_list_validator(executed, max_candidates=2)

    def cl(cands, screens=(7, 8)):
        return CandidateList(screens=[{"screen_id": s, "rationale": "fits"} for s in screens],
                             candidates=[{"ticker": t, "reason": "news", "screen_id": s} for t, s in cands])

    assert v(cl([("koss", 7), ("TDUP", 8)])) == []
    errors = v(cl([("KOSS", 7), ("KOSS", 7), ("TDUP", 7)], screens=(7, 9)))
    assert any("at most 2" in e for e in errors) and any("each ticker once" in e for e in errors)
    assert any("TDUP: not in the rows of screen 7" in e for e in errors)
    assert any("screen_id 9 was not run" in e for e in errors) and any("rationale for screen_id 8" in e for e in errors)


def test_prediction_set_rules():
    v = prediction_set_validator({"KOSS", "MSFT", "TDUP"})

    def pick(t, rank):
        return {"ticker": t, "direction": "up", "conviction": 3, "horizon_sessions": 5, "rank": rank,
                "thesis": "news", "invalidation": "falls", "rationale_tr": "haber", "rejected_note": "-"}

    assert v(PredictionSet(predictions=[pick("KOSS", 1), pick("MSFT", 2)], no_pick_reason="")) == []
    errors = v(PredictionSet(predictions=[pick("AAPL", 1), pick("KOSS", 3)], no_pick_reason=""))
    assert any("AAPL: not one of today's" in e for e in errors) and any("ranks" in e for e in errors)
    assert v(PredictionSet(predictions=[], no_pick_reason="")) == ["no_pick_reason: explain why there is no pick today"]
    assert v(PredictionSet(predictions=[], no_pick_reason="Nothing qualifies.")) == []
