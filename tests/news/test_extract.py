"""Article text from stored pages (D46): the generic extractor on a real press-release page, the Finviz article parser
on the existing fixture, boilerplate removal, and the no-text classes (subscription wall, bot check, wrong page)."""
from __future__ import annotations

from company.services.finviz.parsers.article import parse_article_page
from company.services.news import NewsSettings
from company.services.news.extract import (cap_text, extract_html, from_blocks, headline_overlap, shingle_overlap,
                                           trim_boilerplate)
from tests.support.finviz_site import FIX, ROOT
from tests.support.news import article_html

CFG = NewsSettings.load(ROOT / "config" / "news.yaml").extraction
PAGES = ROOT / "tests" / "data" / "news_pages"
PRN_HEADLINE = "NextPlat Provides Statement on U.S. Tariff Impact on its E-Commerce Development Program"


def test_a_real_press_release_page_gives_its_text_without_the_boilerplate():
    html = (PAGES / "prnewswire_nextplat__2025-04-11.html").read_text(encoding="utf-8")
    ex = extract_html(html, "https://www.prnewswire.com/news-releases/x.html", PRN_HEADLINE, CFG)
    assert ex.status == "ok", ex.note
    assert ex.title.startswith("NextPlat Provides Statement on U.S. Tariff Impact")
    assert ex.text.startswith("The Company Expects the Continued Sale of OPKO-Branded Products in China")
    assert "/PRNewswire/ -- NextPlat Corp (NASDAQ: NXPL, NXPLW)" in ex.text
    for gone in ("Forward-Looking Statements", "Certain statements in this release", "Michael Glickman",
                 "917-397-2272", "SOURCE NextPlat", "About NextPlat Corp", "connect with us on Facebook"):
        assert gone not in ex.text, gone
    assert set(ex.removed) >= {"about_company", "forward_looking", "contacts", "end_matter"}
    assert ex.chars_extracted > ex.chars_trimmed > 1500


def test_the_finviz_article_fixture_is_parsed_from_its_own_layout():
    html = (FIX / "news.article" / "sample__2026-10-05.html").read_text(encoding="utf-8")
    data = parse_article_page(html)
    assert data["title"] == "Our Favorite Mag 7 Stocks to Buy Right Now"
    assert data["byline"] == "By Tracey Ryniec | October 02, 2026, 12:59 PM"
    assert len(data["blocks"]) >= 10 and data["blocks"][0].startswith("(0:45) - Should You Be Investing")
    ex = from_blocks(data["blocks"], data["title"], data["byline"], data["title"], CFG)
    assert ex.status == "ok"
    # the page's own chrome (Elite upsell, "Latest News" table, ticker badges) is outside the article body
    for chrome in ("Finviz Elite", "Latest News", "Mentioned In This Article", "Meta Platforms Inc"):
        assert chrome not in ex.text, chrome


def test_a_subscription_wall_and_a_bot_check_are_named():
    wall = article_html("Big Deal Announced", ["Subscribe to continue reading. Already a subscriber? Sign in."])
    assert extract_html(wall, "https://example.com/a", "Big Deal Announced", CFG).status == "paywall"
    login = article_html("Big Deal Announced", ["Please sign in to read this story."])
    assert extract_html(login, "https://example.com/l", "Big Deal Announced", CFG).status == "login_wall"
    bot = ("<html><head><title>Just a moment...</title></head><body><div id='cf-chl-widget'>Checking your browser"
           "</div><p>Please complete the captcha.</p></body></html>")
    assert extract_html(bot, "https://example.com/b", "Big Deal Announced", CFG).status == "bot_check"


def test_a_long_teaser_above_a_clear_wall_is_not_given_as_the_text():
    """Owner decision 2026-10-16: a page that shows a wall is not used, even when the teaser is long enough."""
    teaser = [f"Big Deal Announced: paragraph {i} of the opening, with the terms of the agreement, the parties and "
              f"what the companies expect from it over the next several years of the contract." for i in range(6)]
    page = article_html("Big Deal Announced", teaser + ["This article is for subscribers only."])
    ex = extract_html(page, "https://example.com/t", "Big Deal Announced", CFG)
    assert ex.status == "paywall" and "teaser, not used" in ex.note and ex.chars_trimmed >= CFG.min_chars


def test_a_free_page_with_a_subscribe_box_or_a_wall_in_a_script_is_read():
    body = [f"Big Deal Announced: paragraph {i}, with the terms of the agreement, the parties and what the companies "
            f"expect from it over the next several years of the contract." for i in range(6)]
    boxed = article_html("Big Deal Announced", body, extra_body="<aside><p>Get our newsletter. Subscribe now. "
                         "Already a subscriber? Manage your account.</p></aside>")
    assert extract_html(boxed, "https://example.com/f", "Big Deal Announced", CFG).status == "ok"
    scripted = article_html("Big Deal Announced", body, extra_body="<script>var wall = {msg: 'Subscribe to continue "
                            "reading'};</script><template><p>This article is for subscribers only.</p></template>")
    assert extract_html(scripted, "https://example.com/s", "Big Deal Announced", CFG).status == "ok"


def test_a_page_about_something_else_is_the_wrong_page():
    other = article_html("Markets wrap", ["Stocks rose broadly on Thursday as investors weighed new inflation data "
                                          "from the Labor Department and comments from several central bankers. " * 4])
    ex = extract_html(other, "https://example.com/c", "QumulusAI Signs $240.9 Million in New Contracts", CFG)
    assert ex.status == "wrong_page"


def test_tables_after_the_safe_harbour_are_kept_and_an_about_drug_section_too():
    text = "\n".join(["Example Biotech Reports Third Quarter Results",
                      "Revenue rose 40% to 12.1 million dollars in the quarter as product sales grew.",
                      "About EX-101",
                      "EX-101 is an oral peptide in a Phase 2 trial for short bowel syndrome.",
                      "About Example Biotech",
                      "Example Biotech, Inc. (Nasdaq: EXBT) is a clinical-stage company based in Boston.",
                      "Forward-Looking Statements",
                      "This press release contains forward-looking statements about future results.",
                      "CONDENSED CONSOLIDATED BALANCE SHEETS",
                      "Cash | 45.2 | 50.1",
                      "Investor Contact:", "John Smith", "ir@example.com"])
    out, removed = trim_boilerplate(text)
    assert "EX-101 is an oral peptide" in out and "Cash | 45.2 | 50.1" in out
    assert "clinical-stage company based in Boston" not in out and "forward-looking statements about" not in out
    assert "John Smith" not in out
    assert removed == ["about_company", "forward_looking", "contacts"]


def test_caps_and_same_text():
    text = "\n".join(f"Paragraph {i} " + "word " * 40 for i in range(20))
    cut, truncated = cap_text(text, 1000)
    assert truncated and len(cut) <= 1000 and cut.endswith("word")
    assert cap_text("short", 1000) == ("short", False)
    a = "The company signed a three year contract worth twelve million dollars with a large hospital network today."
    assert shingle_overlap(a, "Breaking: " + a) > 0.9 and shingle_overlap(a, "Unrelated text about weather " * 5) == 0
    assert headline_overlap("QumulusAI Signs $240.9 Million Contracts", "qumulusai signs contracts worth 240.9") == 1.0
