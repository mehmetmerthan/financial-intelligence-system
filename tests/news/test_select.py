"""Which headlines are read in full (D46): the fresh window, the catalyst story behind why_moving, event grouping, the
press release preferred inside an event, and the reading order."""
from __future__ import annotations

import datetime as dt

from company.core.clock import NY
from company.services.news import NewsSettings
from company.services.news.select import Headline, Vectors, group, match_why_moving, plan_reading, tokens
from tests.support.finviz_site import ROOT

S = NewsSettings.load(ROOT / "config" / "news.yaml").selection
RUN = dt.datetime(2026, 10, 15, 8, 25, tzinfo=NY)


def at(day, hour=7, minute=30):
    return dt.datetime(2026, 10, day, hour, minute, tzinfo=NY)


def kind(link):
    return ("finviz" if link.startswith("/news/") else "wire" if "prnewswire" in link or "globenewswire" in link
            else "free" if "yahoo" in link else "paywalled" if "barrons" in link else "other")


# The OPK morning of 2026-10-15 (headlines as Finviz listed them), plus coverage of the same deal elsewhere
OPK = [Headline(0, at(15, 7, 30), "Labcorp Enters into Agreement with OPKO Health to Acquire Select Assets of "
                "BioReference Health", "PR Newswire", "/news/402897/labcorp-enters-into-agreement"),
       Headline(1, at(15, 8, 5), "OPKO Health shares jump after Labcorp agrees to buy BioReference assets",
                "Associated Press Finance", "https://finance.yahoo.com/news/opko-health-shares-jump.html"),
       Headline(2, at(15, 8, 10), "Why OPKO Health Stock Is Skyrocketing Today", "Motley Fool",
                "https://www.fool.com/investing/2026/10/15/why-opko-health-stock"),
       Headline(3, at(14, 16, 5), "OPKO Health to Present at the Stifel Healthcare Conference", "GlobeNewswire",
                "/news/402500/opko-health-to-present"),
       Headline(4, at(9, 9, 0), "OPKO Health Announces Pricing of 125 Million Notes Offering", "GlobeNewswire",
                "/news/400000/opko-health-announces-pricing"),
       Headline(5, at(1, 9, 0), "OPKO Health Reports Second Quarter Results", "GlobeNewswire",
                "/news/390000/opko-health-reports-q2")]
WHY = "OPKO Health shares are surging after Labcorp agreed to buy select BioReference assets for $722 million"


def test_tokens_drop_generic_words_and_keep_figures():
    assert tokens("OPKO Health Announces Pricing of $125 Million Notes Offering") == ["opko", "health", "pricing",
                                                                                   "125", "notes", "offering"]
    assert "71.9" in tokens("QumulusAI Puts $71.9 Million Blackwell Agreement into Production")


def test_the_why_moving_line_finds_its_headline():
    vec = Vectors([h.title for h in OPK] + [WHY])
    best, note = match_why_moving(OPK, WHY, at(15, 8, 45), vec, S)
    # the AP story about the deal is the closest wording; it shares an event with the release (read first, below)
    assert best is not None and best.position in (0, 1) and f"matched headline {best.position}" in note
    none, note = match_why_moving(OPK, "Stocks rise as the Fed holds rates", at(15, 8, 45), vec, S)
    assert none is None and "matched no headline" in note


def test_the_same_deal_from_several_outlets_is_one_event_and_the_release_is_read_first():
    plan = plan_reading(OPK, WHY, at(15, 8, 45), RUN, S, kind)
    assert [h.position for h in plan.fresh] == [0, 1, 2, 3, 4]          # 2026-10-01 is older than 7 days
    first = plan.events[0]
    assert first.role == "catalyst" and [m.position for m in first.members][:2] == [0, 1]
    assert first.members[0].source == "PR Newswire"                      # the press release before the AP copy
    roles = [e.role for e in plan.events]
    assert roles[0] == "catalyst" and roles.index("press_release") < roles.index("other")
    # press releases newest first: the conference notice (10-14) before the notes offering (10-09)
    releases = [e.members[0].position for e in plan.events if e.role == "press_release"]
    assert releases == [3, 4]


def test_different_releases_of_one_company_stay_separate_events():
    vec = Vectors([h.title for h in OPK])
    groups = group(OPK[3:6], vec, S)
    assert len(groups) == 3                               # the company name alone never joins two releases


def test_a_shared_figure_lowers_the_bar_for_the_same_event():
    a = Headline(0, at(15), "QumulusAI Puts $71.9 Million Blackwell Agreement into Production", "Business Wire", "")
    b = Headline(1, at(15, 9), "QumulusAI's $71.9M GPU deal goes live", "InvestorsHub", "")
    c = Headline(2, at(15, 9), "QumulusAI Signs $240.9 Million in New AI Inference Customer Contracts", "Business Wire",
                 "")
    vec = Vectors([h.title for h in (a, b, c)])
    groups = group([a, b, c], vec, S)
    assert sorted(len(g) for g in groups) == [1, 2]       # the 71.9 stories together, the 240.9 contract apart


def test_headlines_far_apart_in_time_are_never_one_event():
    a = Headline(0, at(15), "OPKO Health Reports Third Quarter Results", "GlobeNewswire", "")
    b = Headline(1, at(1), "OPKO Health Reports Third Quarter Results", "GlobeNewswire", "")
    vec = Vectors([a.title, b.title])
    assert len(group([a, b], vec, S)) == 2
