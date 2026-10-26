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
            else "free" if "yahoo" in link else "other")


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


def test_the_same_deal_from_several_outlets_is_one_event_and_the_catalyst_is_read_itself():
    plan = plan_reading(OPK, WHY, at(15, 8, 45), RUN, S, kind)
    assert [h.position for h in plan.fresh] == [0, 1, 2, 3, 4]          # 2026-10-01 is older than 7 days
    first = plan.events[0]
    assert first.role == "catalyst" and plan.catalyst is not None and first.members[0] == plan.catalyst
    assert {m.position for m in first.members[:2]} == {0, 1}            # the AP story and the release: one event
    if plan.catalyst.position != 0:                                      # then the release, before other copies
        assert first.members[1].source == "PR Newswire"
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


# ITG's page in rehearsal 20261023-39ab74 (times New York): the results were grouped with the webcast notice of two days
# before, and only the notice was read
ITG = [Headline(0, at(22, 16, 30), "ITG, Inc. Announces Preliminary Third Quarter 2026 Results", "GlobeNewswire",
                "https://finviz.com/news/406950/itg-inc-announces-preliminary-third-quarter-2026-results"),
       Headline(1, at(20, 9, 0), "ITG, Inc. Schedules Third Quarter 2026 Earnings Webcast", "GlobeNewswire",
                "https://finviz.com/news/404624/itg-inc-schedules-third-quarter-2026-earnings-webcast"),
       Headline(2, dt.datetime(2026, 8, 12, 16, 5, tzinfo=NY), "ITG, Inc. Reports Second Quarter 2026 Results",
                "GlobeNewswire", "https://finviz.com/news/381375/itg-inc-reports-second-quarter-2026-results"),
       Headline(3, dt.datetime(2026, 7, 27, 14, 59, tzinfo=NY), "ITG draws bullish initiations from Bank of America "
                "and UBS", "Proactive", "https://finance.yahoo.com/markets/stocks/articles/itg-draws-bullish"),
       Headline(4, dt.datetime(2026, 7, 22, 14, 43, tzinfo=NY), "ITG, Inc. Schedules Second Quarter 2026 Earnings "
                "Webcast", "GlobeNewswire", "https://finviz.com/news/371214/itg-inc-schedules-second-quarter"),
       Headline(5, dt.datetime(2026, 7, 2, 16, 50, tzinfo=NY), "ITG, Inc. Announces Closing of Initial Public "
                "Offering", "GlobeNewswire", "https://finviz.com/news/365789/itg-inc-announces-closing"),
       Headline(6, dt.datetime(2026, 7, 1, 15, 22, tzinfo=NY), "ITG Raises $312.2 Million After IPO Prices Below Range",
                "GuruFocus.com", "https://finance.yahoo.com/markets/stocks/articles/itg-raises-312-2-mil")]
ITG_WHY = ("ITG, Inc. announces preliminary third-quarter 2026 results, reporting revenue and Adjusted EBITDA above its "
           "prior outlook.")


def test_the_itg_results_are_read_and_never_folded_into_the_webcast_notice():
    plan = plan_reading(ITG, ITG_WHY, at(22, 16, 38), dt.datetime(2026, 10, 23, 9, 2, tzinfo=NY), S, kind)
    assert plan.catalyst is not None and plan.catalyst.position == 0
    assert [(e.role, [m.position for m in e.members]) for e in plan.events] == [("catalyst", [0]),
                                                                                ("press_release", [1])]
    assert len(group(ITG[:2], Vectors([h.title for h in ITG]), S)) == 2   # without the catalyst too


def test_a_notice_is_never_the_news_it_announces():
    pairs = [("PONY AI Inc. to Report Third Quarter 2026 Financial Results on November 18, 2026",
              "PONY AI Inc. Reports Third Quarter 2026 Financial Results"),
             ("OPKO Health to Present at the Stifel Healthcare Conference",
              "OPKO Health Presents New Data at the Stifel Healthcare Conference"),
             ("Acme Corp to Host Third Quarter 2026 Earnings Conference Call", "Acme Corp Third Quarter 2026 Results")]
    for notice, news in pairs:
        a, b = Headline(0, at(15, 8), notice, "GlobeNewswire", ""), Headline(1, at(15, 16), news, "GlobeNewswire", "")
        assert len(group([a, b], Vectors([notice, news]), S)) == 2, notice
    two = [Headline(0, at(14, 8), "Acme Corp to Host Third Quarter 2026 Earnings Call", "GlobeNewswire", ""),
           Headline(1, at(14, 9), "Acme Corp Will Host Third Quarter 2026 Earnings Call", "Business Wire", "")]
    assert len(group(two, Vectors([h.title for h in two]), S)) == 1         # two notices of one call stay one event


def test_inside_an_event_the_catalyst_then_the_newest_release_is_read_never_just_the_oldest():
    old = Headline(0, at(15, 8), "QumulusAI Signs $240.9 Million in New AI Inference Customer Contracts",
                   "Business Wire", "https://www.businesswire.com/news/1")
    new = Headline(1, at(15, 16), "QumulusAI Signs $240.9 Million in AI Inference Customer Contracts, Updated",
                   "Business Wire", "https://www.businesswire.com/news/2")
    later = dt.datetime(2026, 10, 16, 8, 0, tzinfo=NY)
    plan = plan_reading([old, new], "", None, later, S, kind)
    assert [m.position for m in plan.events[0].members] == [1, 0]                # no catalyst: the newest release
    plan = plan_reading([old, new], old.title, at(15, 8, 30), later, S, kind)
    assert plan.catalyst == old and [m.position for m in plan.events[0].members] == [0, 1]   # the catalyst first


def test_headlines_of_different_days_are_one_event_only_when_republished():
    """Dry run 20261026-65a080: GPRO's 22 October filter launch (the catalyst) was grouped with its 20 October TIME
    list item. Other days: only the same story republished (near-identical titles) is one event (owner 2026-10-26)."""
    gpro = [Headline(0, at(22, 9, 0), "GoPro Launches Close-Up Filters That Add Cinematic Depth of Field to MISSION 1 "
                     "and MISSION 1 PRO Cameras", "PR Newswire", "/news/406552/gopro-launches-close-up-filters"),
            Headline(3, at(20, 9, 0), "GoPro MISSION 1 PRO ILS Named to TIME's List of the Best Inventions of 2026",
                     "PR Newswire", "/news/404636/gopro-mission-1-pro-ils-named-to-times-list")]
    assert len(group(gpro, Vectors([h.title for h in gpro]), S)) == 2
    again = [Headline(0, at(22, 9, 0), "Acme Signs $240.9 Million Contract With Federal Agency", "Business Wire", ""),
             Headline(1, at(21, 16, 0), "Acme Signs $240.9 Million Contract With Federal Agency", "Business Wire", "")]
    assert len(group(again, Vectors([h.title for h in again]), S)) == 1         # republished: one event
    same_day = [Headline(0, at(15, 8), "QumulusAI Puts $71.9 Million Blackwell Agreement into Production",
                         "Business Wire", ""),
                Headline(1, at(15, 9), "QumulusAI's $71.9M GPU deal goes live", "InvestorsHub", "")]
    assert len(group(same_day, Vectors([h.title for h in same_day]), S)) == 1   # one day: the usual similarity


def test_headlines_far_apart_in_time_are_never_one_event():
    a = Headline(0, at(15), "OPKO Health Reports Third Quarter Results", "GlobeNewswire", "")
    b = Headline(1, at(1), "OPKO Health Reports Third Quarter Results", "GlobeNewswire", "")
    vec = Vectors([a.title, b.title])
    assert len(group([a, b], vec, S)) == 2
