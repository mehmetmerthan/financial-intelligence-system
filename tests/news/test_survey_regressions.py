"""Pages the site survey of 2026-10-16 misread (owner decisions the same day): a bot check only on a challenge page,
a 401 / 403 / 429 status or a short page; wall phrases before bot markers; Bloomberg's subscribe prompt is a wall.

Only what the checks look at is kept from the survey's pages: titles, the protection vendors' script and tag lines and
the subscribe prompts as the sites showed them. Site keys and session identifiers are replaced by "x"; the article text
is neutral filler of the survey's length."""
from __future__ import annotations

import datetime as dt

from company.core.clock import NY
from company.services.news import InputLimits, NewsReader, NewsSettings
from company.services.news.browser import BrowserSession
from company.services.news.extract import SHORT_PAGE_CHARS, extract_html, visible_text
from tests.support.finviz_site import ROOT
from tests.support.news import FakeDriver, FakePage, SyntheticWeb, article_html, offline_browser, release_paragraphs

SETTINGS = NewsSettings.load(ROOT / "config" / "news.yaml")
CFG = SETTINGS.extraction

# AP News, a normal page (survey, visible window): Cloudflare's script and HUMAN's script sit on it
AP_TITLE = "Business: US & International Top Business News | AP News"
AP_SCRIPTS = ('<script src="/cdn-cgi/challenge-platform/scripts/precursor/main.js"></script>'
              '<script async="" type="text/javascript" src="//client.px-cloud.net/x/main.min.js"></script>')
# Dow Jones (WSJ, MarketWatch): DataDome's tag is on every page
DATADOME_TAG = '<script async="" src="https://js.datadome.co/tags.js"></script>'
WSJ_TITLE = "Your ‘Cheap’ ETF Costs More Than You Think"
WSJ_WALL = "Continue reading your article with a WSJ subscription Subscribe Now Already a subscriber? Sign In"
# Bloomberg: Google's reCAPTCHA script on the page, the subscribe prompt below a teaser
RECAPTCHA = '<script async="" src="https://www.gstatic.com/recaptcha/releases/x/recaptcha__en.js"></script>'
BLOOMBERG_TITLE = "S&P 500 Holds Steady as Fed Rate Hold Expectations Rise After Warsh Remarks"
BLOOMBERG_WALL = ("Subscribe now for unlimited access to Bloomberg.com and the Bloomberg app Global news that uncovers a "
                  "new tomorrow. Cancel anytime. Claim This Offer")
# ... and its new wording in the re-check of 2026-10-16 (headless), above a 453-character teaser
BLOOMBERG_WALL_RECHECK = ("Get unlimited access for just $1,99 your first month Unlock the global benchmark for business "
                          "news. Claim This Offer")
# Reuters (survey, all three modes): DataDome's challenge page, answered with 401
REUTERS_CHALLENGE = ('<html lang="en"><head><title>reuters.com</title></head><body style="margin:0">'
                     "<script data-cfasync=\"false\">var dd={'rt':'c','cid':'x','hsh':'x','t':'fe','s':0,'e':'x',"
                     "'host':'geo.captcha-delivery.com','cookie':'x'}</script>"
                     '<script data-cfasync="false" src="https://ct.captcha-delivery.com/c.js"></script>'
                     '<iframe src="https://geo.captcha-delivery.com/captcha/?initialCid=x"></iframe></body></html>')
# Business Wire (survey, visible window): Akamai's block page, answered with 403
BW_UNAVAILABLE = ("<html><head><title>Page Unavailable</title></head><body><h1>Page Unavailable</h1><p>Please be "
                  "advised that this page is unavailable.</p></body></html>")


def filler(chars: int) -> str:
    """Neutral sentences, `chars` characters long (cut at a word), in place of an article's text."""
    sentence = ("The fund's costs fell a little over the decade while its assets grew several times over, and the "
                "managers kept most of the savings for themselves rather than passing them on to investors. ")
    text = (sentence * (chars // len(sentence) + 2))[:chars]
    return text.rsplit(" ", 1)[0] + "."


def menu(items: int = 30) -> str:
    """A site's navigation (visible text the extractor leaves out), as long as a real page's menus."""
    return "<nav><ul>" + "".join(f"<li>Markets section {i}: latest news, data and analysis for investors</li>"
                                 for i in range(items)) + "</ul></nav>"


def session(pages):
    t = {"now": 0.0, "sleeps": []}

    def sleep(s):
        t["sleeps"].append(s)
        t["now"] += s
    driver = FakeDriver(lambda url: pages.get(url, FakePage("<html></html>", "Not found", status=404)))
    return BrowserSession(SETTINGS.browser, factory=lambda s: driver, clock=lambda: t["now"], sleep=sleep), t


def test_a_normal_page_carrying_cloudflare_and_human_scripts_is_read_not_a_bot_check():
    url = "https://apnews.com/hub/business"
    s, t = session({url: FakePage(article_html(AP_TITLE, [filler(1500)], extra_body=AP_SCRIPTS), AP_TITLE)})
    page = s.open(url)
    assert page.status == "ok" and page.http_status == 200 and 1.0 not in t["sleeps"]   # no wait for a challenge


def test_challenge_and_block_pages_are_still_bot_checks():
    reuters = "https://www.reuters.com/business/x-2026-10-16/"
    bw = "https://www.businesswire.com/news/home/20261016061704/en/"
    cases = {reuters: (FakePage(REUTERS_CHALLENGE, "reuters.com", status=401), "HTTP 401"),
             bw: (FakePage(BW_UNAVAILABLE, "Page Unavailable", status=403), "HTTP 403"),
             "https://a.example.com/1": (FakePage("<html><head><title>Just a moment...</title></head><body>Checking..."
                                                  "</body></html>", "Just a moment..."), "challenge page: Just a moment"),
             "https://b.example.com/2": (FakePage(REUTERS_CHALLENGE, "reuters.com"),        # no status to go by
                                         "short page with 'captcha-delivery'")}
    s, _ = session({url: page for url, (page, _) in cases.items()})
    for url, (_, reason) in cases.items():
        page = s.open(url)
        assert page.status == "bot_check" and reason in page.note, (url, page.note)
    headline = "Bank customers report access denied errors after an update"     # a challenge word, but a news title
    s2, _ = session({"https://c.example.com/3": FakePage(article_html(headline, [filler(1500)]), headline)})
    assert s2.open("https://c.example.com/3").status == "ok"


def test_a_big_page_whose_text_comes_after_its_scripts_is_not_a_short_page():
    """Barron's article (survey): a 945 KB page that starts with scripts (DataDome's tag among them); its text comes
    after the first 400,000 characters, where only the vendors' tags are looked for."""
    url, title = "https://www.barrons.com/advisor/articles/x", "Week's Best: Stocks You Can't Refuse in Trump Accounts"
    scripts = DATADOME_TAG + "<script>" + "var x = 1;" * 45_000 + "</script>"
    html = article_html(title, [filler(1500)]).replace("<head>", "<head>" + scripts, 1)
    assert html.find("<p>") > 400_000
    s, _ = session({url: FakePage(html, title)})
    assert s.open(url).status == "ok"


def test_the_wsj_wall_is_a_wall_not_a_bot_check():
    html = article_html(WSJ_TITLE, [filler(382)], extra_body=DATADOME_TAG + f"<div>{WSJ_WALL}</div>")
    ex = extract_html(html, "https://www.wsj.com/finance/investing/x", WSJ_TITLE, CFG)
    assert ex.status == "paywall" and "continue reading your article with a" in ex.note


def test_bloombergs_teaser_above_the_subscribe_prompt_is_a_wall_never_an_article():
    html = article_html(BLOOMBERG_TITLE, [filler(609)], extra_body=RECAPTCHA + f"<div>{BLOOMBERG_WALL}</div>")
    ex = extract_html(html, "https://www.bloomberg.com/news/articles/2026-10-16/x", BLOOMBERG_TITLE, CFG)
    assert ex.status == "paywall" and "subscribe now for unlimited access" in ex.note and "teaser" in ex.note


def test_bloombergs_new_banner_wording_is_a_wall_too():
    """The re-check (2026-10-16): Bloomberg's banner read "Get unlimited access ... Claim This Offer", and its
    453-character teaser had counted as an article."""
    title = "S&P 500 Suffers Worst Week Since June as AI Fears Hit Chipmakers"
    html = article_html(title, [filler(453)], extra_body=RECAPTCHA + f"<div>{BLOOMBERG_WALL_RECHECK}</div>")
    ex = extract_html(html, "https://www.bloomberg.com/news/articles/2026-10-16/x", title, CFG)
    assert ex.status == "paywall" and "get unlimited access" in ex.note


def test_a_live_page_with_little_text_and_datadomes_tag_is_too_short_not_a_bot_check():
    """MarketWatch's live coverage (survey): 31 characters of article text, nearly 1,900 visible characters of menus."""
    title = "Stock Market Today: Dow, S&P 500 and Nasdaq sink to session lows"
    html = article_html(title, ["Follow all the action in markets."], extra_body=DATADOME_TAG + menu())
    assert len(visible_text(html)) >= SHORT_PAGE_CHARS
    ex = extract_html(html, "https://www.marketwatch.com/livecoverage/x", title, CFG)
    assert ex.status == "too_short", (ex.status, ex.note)


def test_datadomes_challenge_page_through_the_extractor_is_a_bot_check():
    ex = extract_html(REUTERS_CHALLENGE, "https://www.reuters.com/business/x-2026-10-16/", "Wall St futures mixed", CFG)
    assert ex.status == "bot_check" and "captcha-delivery" in ex.note


def test_a_site_whose_ordinary_pages_carry_vendor_scripts_is_read_and_never_stopped():
    """With the per-run site stop, a false bot check would also have skipped the site's other links for the run."""
    first, second = "Stocks Slide as Chipmakers Extend Slump", "Oil Prices Surge as Supply Worries Grow"
    links = {first: "https://apnews.com/article/stocks-slide-1", second: "https://apnews.com/article/oil-prices-2"}
    web = SyntheticWeb({link: FakePage(article_html(h, release_paragraphs(h), extra_body=AP_SCRIPTS + menu()), h)
                        for h, link in links.items()})
    run = dt.datetime(2026, 10, 15, 8, 25, tzinfo=NY)
    news = {"news": [{"news_datetime": dt.datetime(2026, 10, 15, 7, 0, tzinfo=NY).isoformat(), "news_headline": first,
                      "news_source": "Associated Press Finance", "news_link": links[first]},
                     {"news_datetime": dt.datetime(2026, 10, 14, 7, 0, tzinfo=NY).isoformat(), "news_headline": second,
                      "news_source": "Associated Press Finance", "news_link": links[second]}]}
    reader = NewsReader(SETTINGS, None, offline_browser(web, SETTINGS), None, now=lambda: run)
    pack = reader.read("run1", "OPK", news, run, run + dt.timedelta(minutes=20), InputLimits(), lambda fn, *a: fn(*a),
                       lambda: 100)
    assert [i.status for i in pack.items] == ["read", "read"] and pack.notes == []
    assert pack.coverage()["sites"] == {"apnews.com": {"read": 2}}
