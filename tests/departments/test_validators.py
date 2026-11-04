"""Validators: exact hard rules, nominal word limits rejected only above 1.5 x (owner decision 2026-10-08)."""
from __future__ import annotations

from company.core.contracts import Assessment, CandidateList, PredictionSet
from company.departments.executive.schemas import prediction_set_validator
from company.departments.research.schemas import (assessment_validator, candidate_list_validator, input_articles,
                                                  input_headlines)


def text(n):
    return " ".join(["word"] * n)


def assessment(**kw):
    base = dict(ticker="KOSS", direction="up", confidence=3, expected_move="small", news_verdict="genuine",
                pricing_case="under_reaction",
                catalyst="Earnings beat", evidence=[], red_flags=[], thesis_breakers=[], summary=text(80))
    return Assessment(**{**base, **kw})


def test_word_limits_tolerate_half_again_the_nominal_value():
    v = assessment_validator("KOSS", [])
    assert v(assessment(summary=text(120))) == []
    assert v(assessment(summary=text(121))) == ["summary has 121 words; keep it to about 80"]
    assert v(assessment(red_flags=[text(5)] * 8)) == []                # 5 items nominal -> 8 allowed
    assert "red_flags: 9 items" in v(assessment(red_flags=[text(5)] * 9))[0]
    assert "this assessment is for KOSS" in v(assessment(ticker="MSFT"))[0]


def test_candidate_list_rules_are_exact():
    executed = lambda: {7: {"KOSS", "MSFT"}, 8: {"TDUP"}}    # noqa: E731
    v = candidate_list_validator(executed, max_candidates=2)

    def cl(cands, screens=(7, 8), left=()):
        return CandidateList(screens=[{"screen_id": s, "rationale": "fits"} for s in screens],
                             candidates=[{"ticker": t, "reason": "news", "screen_id": s} for t, s in cands],
                             left_out=[{"ticker": t, "screen_id": s, "reason": "down 60 % on an offering"}
                                       for t, s in left])

    assert v(cl([("koss", 7), ("TDUP", 8)])) == []
    assert v(cl([("KOSS", 7)], left=[("MSFT", 7)])) == []                     # a usable row left out, with a reason
    errors = v(cl([("KOSS", 7)], left=[("KOSS", 7), ("TDUP", 7), ("MSFT", 9), ("MSFT", 9)]))
    assert "left_out KOSS: also a candidate" in errors and "left_out TDUP: not in the rows of screen 7" in errors
    assert "left_out MSFT: screen_id 9 was not run in this session" in errors and "left_out: each ticker once" in errors
    errors = v(cl([("KOSS", 7), ("KOSS", 7), ("TDUP", 7)], screens=(7, 9)))
    assert any("at most 2" in e for e in errors) and any("each ticker once" in e for e in errors)
    assert any("TDUP: not in the rows of screen 7" in e for e in errors)
    assert any("screen_id 9 was not run" in e for e in errors) and any("rationale for screen_id 8" in e for e in errors)


def test_prediction_set_rules():
    v = prediction_set_validator({"KOSS": "up", "MSFT": "up", "TDUP": "down", "ABC": "unclear"})

    def pick(t, rank):
        return {"ticker": t, "direction": "up", "conviction": 3, "horizon_sessions": 5, "rank": rank,
                "thesis": "news", "invalidation": "falls", "rationale_tr": "haber"}

    def ps(picks, rejected_note="", no_pick_reason=""):
        return PredictionSet(predictions=picks, rejected_note=rejected_note, no_pick_reason=no_pick_reason)

    assert v(ps([pick("KOSS", 1), pick("MSFT", 2)], rejected_note="TDUP: rated down.")) == []
    errors = v(ps([pick("AAPL", 1), pick("KOSS", 3)]))
    assert any("AAPL: not one of today's" in e for e in errors) and any("ranks" in e for e in errors)
    assert v(ps([])) == ["no_pick_reason: explain why there is no pick today"]
    assert v(ps([], no_pick_reason="Nothing qualifies.")) == []


def test_the_ceo_can_pick_only_candidates_the_analyst_rated_up():
    v = prediction_set_validator({"KOSS": "up", "TDUP": "down", "ABC": "unclear"})
    pick = {"direction": "up", "conviction": 3, "horizon_sessions": 5, "thesis": "x", "invalidation": "y",
            "rationale_tr": "z"}
    errors = v(PredictionSet(predictions=[{**pick, "ticker": "tdup", "rank": 1}, {**pick, "ticker": "ABC", "rank": 2}],
                             rejected_note="", no_pick_reason=""))
    assert errors == ["prediction TDUP: the analyst rated it down; only candidates rated up can be picked (KOSS)",
                      "prediction ABC: the analyst rated it unclear; only candidates rated up can be picked (KOSS)"]


def test_the_rejected_note_is_one_field_for_the_day_with_a_nominal_limit():
    v = prediction_set_validator({"KOSS": "up"})
    pick = {"ticker": "KOSS", "direction": "up", "conviction": 3, "horizon_sessions": 5, "rank": 1, "thesis": "x",
            "invalidation": "y", "rationale_tr": "z"}
    assert v(PredictionSet(predictions=[pick], rejected_note=" ".join(["w"] * 60), no_pick_reason="")) == []
    (error,) = v(PredictionSet(predictions=[pick], rejected_note=" ".join(["w"] * 61), no_pick_reason=""))
    assert error.startswith("rejected_note")


# ---------------------------------------------------------------------------------------------- evidence (2026-10-10)
DATA = {"news": {"news": [{"news_datetime": "2026-10-07T16:05:00-04:00", "news_source": "GlobeNewswire",
                           "news_headline": "Richardson Electronics Reports Strong First Quarter Results"},
                          {"news_datetime": None, "news_source": "X", "news_headline": "Undated"}],
                 "why_moving": {"why_moving_datetime": "2026-10-10T04:02:00-04:00",
                                "why_moving_headline": "Richardson Electronics posts strong Q1 with 19% growth"}}}


def evidence(headline, date, source="GlobeNewswire", article="", quote=""):
    return {"headline": headline, "date": date, "source": source, "article": article, "quote": quote,
            "why": "it matters"}


def test_evidence_must_quote_an_input_headline_or_the_why_moving_line():
    v = assessment_validator("RELL", input_headlines(DATA))
    ok = [evidence("richardson  electronics reports STRONG first quarter results ", "2026-10-07"),
          evidence("Richardson Electronics posts strong Q1 with 19% growth", "2026-10-10", "why_moving")]
    assert v(assessment(ticker="RELL", evidence=ok)) == []                 # whitespace and case are normalised
    bad = [evidence("Richardson Electronics Reports Strong First Quarter Results", "2026-10-08"),    # wrong date
           evidence("Richardson posts 5x operating income and record backlog", "2026-10-10"),        # not a title
           evidence("Undated", "2026-10-07")]
    errors = v(assessment(ticker="RELL", evidence=bad))
    assert [e.split(":")[0] for e in errors] == ["evidence 1", "evidence 2", "evidence 3"]
    assert "quote a headline title or the why_moving line exactly, with the date it shows" in errors[0]


ARTICLE_TEXT = ("ELK GROVE VILLAGE, Ill., Oct. 7, 2026 -- Richardson Electronics reported net sales of $52.9 million, "
                "up 19% from the prior year.\nThe order backlog reached a record $70.4 million at quarter end.")
DATA2 = {**DATA, "articles": [{"id": "A1", "headline": "Richardson Electronics Reports Strong First Quarter Results",
                               "date": "2026-10-07", "source": "GlobeNewswire", "text": ARTICLE_TEXT}]}
TITLE = "Richardson Electronics Reports Strong First Quarter Results"


def test_an_article_quote_must_appear_in_its_stored_text():
    """D46 (and known issue c): a fact quoted from an article is checked against the text the analyst received."""
    v = assessment_validator("RELL", input_headlines(DATA2), input_articles(DATA2))
    ok = [evidence(TITLE, "2026-10-07", article="A1",
                   quote="“reported net sales of $52.9 million,  up 19% from the prior year”"),
          evidence(TITLE, "2026-10-07", article="a1", quote="...The order backlog reached a record $70.4 million."),
          evidence("Richardson Electronics posts strong Q1 with 19% growth", "2026-10-10", "why_moving")]
    assert v(assessment(ticker="RELL", evidence=ok)) == []             # quote marks, spacing, ellipses forgiven
    bad = [evidence(TITLE, "2026-10-07", article="A1", quote="net sales of $52.9 million, up 25% from the prior year"),
           evidence(TITLE, "2026-10-07", article="A2", quote="net sales of $52.9 million"),
           evidence("Richardson Electronics posts strong Q1 with 19% growth", "2026-10-10", "why_moving",
                    article="A1", quote="net sales of $52.9 million"),
           evidence(TITLE, "2026-10-07", quote="net sales of $52.9 million"),
           evidence(TITLE, "2026-10-07", article="A1", quote="")]
    errors = v(assessment(ticker="RELL", evidence=bad))
    assert "evidence 1: the quote does not appear in article A1" in errors[0]
    assert errors[1].startswith("evidence 2: article 'A2' is not in the input")
    assert errors[2].startswith("evidence 3: article A1 is the text of the headline on 2026-10-07")
    assert errors[3].startswith("evidence 4: a quote needs the id of the article")
    assert errors[4].startswith("evidence 5: an item that cites article A1 quotes a short passage")
    long_quote = " ".join(["word"] * 50)
    errs = v(assessment(ticker="RELL", evidence=[evidence(TITLE, "2026-10-07", article="A1", quote=long_quote)]))
    assert any("quote" in e and "words" in e for e in errs)            # nominal 30 words, rejected above 45


def test_the_input_headlines_include_the_why_moving_line_only_when_present():
    assert input_headlines(DATA)[-1] == ("2026-10-10", "Richardson Electronics posts strong Q1 with 19% growth")
    assert input_headlines({"news": {"news": [], "why_moving": None}}) == []


def test_the_pricing_case_is_a_required_enum():
    import pytest
    from pydantic import ValidationError
    for case in ("under_reaction", "over_reaction", "fully_priced", "no_catalyst"):
        assert assessment(pricing_case=case).pricing_case == case
    with pytest.raises(ValidationError):
        assessment(pricing_case="partially_priced")
    data = assessment().model_dump()
    del data["pricing_case"]
    with pytest.raises(ValidationError):
        Assessment(**data)
    from company.llm.schema import api_schema
    schema = api_schema(Assessment)
    assert "pricing_case" in schema["required"]
    assert schema["properties"]["pricing_case"]["enum"] == ["under_reaction", "over_reaction", "fully_priced",
                                                            "no_catalyst"]
