"""Article text from a page (decision D46): a generic extractor (trafilatura), then press-release boilerplate removed.

Removed (the owner's list): forward-looking statements / safe harbour, "About <the company>" descriptions, media and
investor contacts, and end matter (wire "SOURCE" lines, "View original content", "###", "For more information visit").
A boilerplate section runs from its heading to the next heading that starts real content again (financial tables such
as "Condensed Consolidated Balance Sheets"), so tables after the safe-harbour text are kept. An "About ..." section is
removed only when its first paragraph describes a company (an "About <drug>" or "About the trial" section is kept).

Quality: a text shorter than `min_chars` after trimming is no text; a page that does not contain at least
`headline_overlap_min` of the headline's words is the wrong page (a dead link redirected to a home page).

Order (owner decisions 2026-10-16, after the site survey): wall phrases are checked first, so a walled page is a wall
even when a protection vendor's tag sits on it (DataDome's tag is on every Dow Jones page). A short text is a bot check
only when the page shows a challenge's words, or is a short page (under `SHORT_PAGE_CHARS` visible characters) that
carries a vendor's script or tag: never on such a script or tag alone, because ordinary pages carry them too
(Cloudflare's /cdn-cgi/challenge-platform script, DataDome's tag, HUMAN's script, Google's reCAPTCHA).

Walls (owner decision 2026-10-16): no site is skipped in advance; a page is opened once, and one that shows a
subscription or login wall is recorded as such and not used, never a trick to get past it (D45). Wall phrases are
looked for in the page's visible text (scripts, styles and templates left out). A clear phrase ("subscribe to continue
reading") marks the page even when the teaser above the wall is long enough, so a teaser is never given as the full
text; a softer one ("already a subscriber") only when the text is short, so a free page with a subscribe box is read.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from bs4 import BeautifulSoup

from .select import tokens
from .settings import Extraction

# A page with less visible text than this is short. Site survey 2026-10-16: its 19 challenge and block pages showed
# 3 to 757 visible characters (Cloudflare's "Attention Required!" the most), its shortest ordinary page 1,820.
SHORT_PAGE_CHARS = 1_000
# A challenge page's words, in its visible text
BOT_TEXT = ("verify you are human", "verifying you are human", "are you a robot", "unusual traffic",
            "checking your browser", "checking if the site connection is secure", "access to this page has been denied",
            "you don't have permission to access", "please enable js and disable any ad blocker", "press & hold",
            "press and hold", "why have i been blocked", "you have been blocked", "incapsula incident id",
            "pardon our interruption", "complete the security check")
# Protection vendors' scripts and tags (Cloudflare, HUMAN/PerimeterX, DataDome, Imperva, Akamai): they count only on a
# short page, since ordinary pages carry them too
BOT_HTML = ("cf-chl", "challenge-platform", "px-captcha", "captcha-delivery", "perimeterx", "datadome",
            "_incapsula_resource", "errors.edgesuite.net")
# wall -> (clear phrases: a wall whatever the text length, softer phrases: a wall only when the text is short)
WALL_MARKERS = {
    "paywall": (("subscribe to continue reading", "subscribe to read the full", "subscribe to read this",
                 "subscribe to unlock", "subscription required", "this article is for subscribers",
                 "for subscribers only", "available to subscribers only", "exclusively for subscribers",
                 "to continue reading this article", "continue reading with a subscription", "unlock this article",
                 "premium members only", "this content is for premium",
                 # Bloomberg and Dow Jones (WSJ, Barron's) prompts below a teaser (site survey 2026-10-16)
                 "subscribe now for unlimited access", "subscribe for unlimited access", "subscribe to get unlimited access",
                 "subscribe to keep reading", "subscribe now to keep reading", "keep reading with a subscription",
                 "continue reading your article with a", "to read the full story, subscribe",
                 # Bloomberg's banner in the re-check of 2026-10-16 ("Get unlimited access for just $1,99 your first
                 # month ... Claim This Offer")
                 "get unlimited access", "claim this offer", "unlock the global benchmark for business news"),
                ("subscribe to continue", "subscribe to read", "already a subscriber", "to continue reading",
                 "start your free trial", "become a member to", "premium article", "subscribe now")),
    "login_wall": (("sign in to continue reading", "sign in to read the full", "sign in to read this",
                    "log in to continue reading", "log in to read the full", "login to continue reading",
                    "create a free account to continue", "create a free account to read",
                    "register to continue reading", "register for free to continue", "sign up to continue reading",
                    "sign up to read the full"),
                   ("sign in to continue", "log in to continue", "sign in to read", "log in to read", "please log in",
                    "please sign in", "create a free account", "register for free")),
}

HEADING_WORDS = 12
FORWARD_LOOKING = re.compile(r"^(cautionary\s+(note|statement|language)|(special\s+note\s+(regarding|about)\s+)?"
                             r"forward[\s-]+looking\s+(statements?|information)|safe\s+harbou?r)", re.I)
ABOUT = re.compile(r"^about\s+(?!the\s+(offering|transaction|acquisition|merger|agreement|deal|trial|study|data|"
                   r"results|program)\b)\S", re.I)
CONTACTS = re.compile(r"^(((media|investors?|press|ir|public)\b[\w\s&/,-]{0,40}\b(contacts?|relations|inquiries|"
                      r"enquiries))|contacts?|for\s+(more|further)\s+information)\b[^.]{0,60}:?$", re.I)
DISCLAIMER = re.compile(r"^(disclaimer|important\s+(information|notice)|use\s+of\s+non[\s-]?gaap|non[\s-]?gaap\s+"
                        r"financial\s+measures?)\b", re.I)
FORWARD_LOOKING_PARAGRAPH = re.compile(
    r"^(certain\s+statements\s+(in|contained\s+in)\s+this|this\s+(press\s+)?(release|announcement|communication)\s+"
    r"(contains|includes|may\s+contain)\s+(certain\s+)?forward|statements\s+in\s+this\s+(press\s+)?release\s+that\s+are"
    r"\s+not|except\s+for\s+(the\s+)?historical|the\s+statements\s+in\s+this)", re.I)
END_LINE = re.compile(r"^(source:?\s|view\s+original\s+content|view\s+source\s+version|logo\s*[-:]|photo\s*[-:]|"
                      r"multimedia\s*:|for\s+more\s+information(\s+about|\s+on|,)?.{0,80}\b(visit|www\.)|"
                      r"connect\s+with\s+us\b|follow\s+us\s+on\b)", re.I)
END_OF_RELEASE = re.compile(r"^(#{3,}|-\s*#{3,}\s*-|-30-)\s*$")
RESUME = re.compile(r"(condensed|consolidated|balance\s+sheets?|statements?\s+of\s+(operations|income|cash\s+flows?|"
                    r"comprehensive)|reconciliation|selected\s+financial|financial\s+(highlights|results|data|summary)|"
                    r"key\s+(metrics|figures)|segment\s+(information|results))", re.I)
COMPANY_DESCRIPTION = re.compile(r"\b(company|companies|corporation|headquartered|based\s+in|founded|employees|"
                                 r"provider\s+of|leading\s+provider|global\s+leader|leader\s+in|platform\s+company|"
                                 r"(nasdaq|nyse|otc\w*|tsx\w*|amex|cboe)\s*(american\s*)?:)", re.I)


@dataclass
class Extracted:
    title: str = ""
    published: str = ""
    text: str = ""
    chars_extracted: int = 0
    chars_trimmed: int = 0
    removed: list[str] = field(default_factory=list)
    status: str = "ok"                   # ok | no_text | too_short | bot_check | paywall | login_wall | wrong_page
    note: str = ""


def _is_heading(block: str) -> bool:
    words = block.split()
    return 0 < len(words) <= HEADING_WORDS and (not block.rstrip().endswith((".", "!", "?")) or block.endswith(":"))


def trim_boilerplate(text: str) -> tuple[str, list[str]]:
    """-> (text without boilerplate sections and end matter, names of the removed sections in order)."""
    blocks = [" ".join(line.split()) for line in text.splitlines()]
    blocks = [b for b in blocks if b]
    out: list[str] = []
    removed: list[str] = []
    section: str | None = None
    for i, b in enumerate(blocks):
        if END_OF_RELEASE.match(b):
            if any(not END_LINE.match(x) for x in blocks[i + 1:]):
                removed.append("end_of_release")
            break
        if END_LINE.match(b):
            if "end_matter" not in removed:
                removed.append("end_matter")
            continue
        if _is_heading(b):
            kind = None
            if FORWARD_LOOKING.match(b):
                kind = "forward_looking"
            elif CONTACTS.match(b):
                kind = "contacts"
            elif DISCLAIMER.match(b):
                kind = "disclaimer"
            elif ABOUT.match(b):
                nxt = blocks[i + 1] if i + 1 < len(blocks) else ""
                kind = "about_company" if COMPANY_DESCRIPTION.search(nxt[:300]) else None
            if kind:
                section = kind
                removed.append(kind)
                continue
            if section and RESUME.search(b):
                section = None
        if section:
            continue
        if FORWARD_LOOKING_PARAGRAPH.match(b):
            section = "forward_looking"
            removed.append("forward_looking")
            continue
        out.append(b)
    return "\n".join(out), removed


def headline_overlap(headline: str, text: str) -> float:
    words = set(tokens(headline))
    if not words:
        return 1.0
    have = set(tokens(text))
    return len(words & have) / len(words)


def visible_text(page: str) -> str:
    """The page's text as a reader sees it, lower case: scripts, styles, templates and noscript left out."""
    if not page:
        return ""
    soup = BeautifulSoup(page[:3_000_000], "lxml")
    for tag in soup(["script", "style", "template", "noscript"]):
        tag.decompose()
    return " ".join(soup.get_text(" ").split()).lower()


def wall(visible: str, short: bool) -> tuple[str, str]:
    """-> (paywall | login_wall | "", the phrase found); clear phrases of both walls first, then (only when the text
    is `short`) the softer ones."""
    for strength in ((0, 1) if short else (0,)):
        for name, phrases in WALL_MARKERS.items():
            found = [m for m in phrases[strength] if m in visible]
            if found:
                return name, found[0]
    return "", ""


def bot_sign(page: str, visible: str) -> str:
    """The first sign that the page is a challenge or block page: a challenge's words in the visible text, or a
    vendor's script or tag on a short page; "" for none."""
    shown = next((m for m in BOT_TEXT if m in visible), "")
    if shown or len(visible) >= SHORT_PAGE_CHARS:
        return shown
    low = page[:400_000].lower()
    return next((m for m in BOT_HTML if m in low), "")


def teaser_check(ex: Extracted, cfg: Extraction) -> Extracted:
    """A page read in the browser (owner decision 2026-10-17): a text below `min_article_chars` never counts as a full
    article - it may be a teaser above a wall whose wording is not known - so it is too short and the reader goes on
    to the fallback sources. Finviz-hosted copies and SEC exhibits are complete texts and are not checked here."""
    if ex.status == "ok" and ex.chars_trimmed < cfg.min_article_chars:
        ex.status = "too_short"
        ex.note = (f"{ex.chars_trimmed} characters: below the {cfg.min_article_chars}-character minimum for a full "
                   "article read in the browser")
    return ex


def finish(raw: str, title: str, published: str, headline: str, cfg: Extraction, page: str = "") -> Extracted:
    text, removed = trim_boilerplate(raw)
    ex = Extracted(title=title or "", published=published or "", text=text, chars_extracted=len(raw),
                   chars_trimmed=len(text), removed=removed)
    short = len(text) < cfg.min_chars
    visible = visible_text(page)
    walled, phrase = wall(visible, short)                # a wall first: vendors' tags sit on walled pages too
    sign = bot_sign(page, visible) if short and not walled else ""
    if walled:
        ex.status = walled
        ex.note = (f"{phrase!r} on the page" + ("" if short else
                   f"; {len(text)} characters shown above the wall (a teaser, not used)"))[:200]
    elif sign:
        ex.status, ex.note = "bot_check", f"{sign!r} on the page"[:120]
    elif short:
        ex.status = "no_text" if not raw.strip() else "too_short"
        ex.note = f"{len(text)} characters after trimming"
    elif headline_overlap(headline, f"{title}\n{text}") < cfg.headline_overlap_min:
        ex.status = "wrong_page"
        ex.note = f"the page shares {headline_overlap(headline, title + chr(10) + text):.0%} of the headline's words"
    return ex


def extract_html(html: str, url: str, headline: str, cfg: Extraction) -> Extracted:
    """Main text of an article page with the generic extractor, then `finish`."""
    from trafilatura import bare_extraction           # imported here: only reading needs it
    try:
        doc = bare_extraction(html, url=url or None, with_metadata=True, include_comments=False, include_tables=True,
                              favor_precision=True)
    except Exception as e:                            # recorded with the page outcome, never swallowed
        return Extracted(status="no_text", note=f"extractor error: {type(e).__name__}: {e}"[:200])
    raw = (getattr(doc, "text", None) or "") if doc is not None else ""
    title = (getattr(doc, "title", None) or "") if doc is not None else ""
    date = (getattr(doc, "date", None) or "") if doc is not None else ""
    return finish(raw, title, date, headline, cfg, page=html)


def from_blocks(blocks: list[str], title: str, published: str, headline: str, cfg: Extraction) -> Extracted:
    """For text a parser already isolated (a Finviz-hosted article, an SEC exhibit)."""
    return finish("\n".join(blocks), title, published, headline, cfg)


def cap_text(text: str, limit: int) -> tuple[str, bool]:
    """At most `limit` characters, cut at a paragraph (else a sentence) boundary; -> (text, truncated)."""
    if len(text) <= limit:
        return text, False
    head = text[:limit]
    cut = head.rfind("\n")
    if cut < limit * 0.5:
        cut = max(head.rfind(". "), head.rfind("? "), head.rfind("! "))
        cut = cut + 1 if cut >= limit * 0.5 else limit
    return head[:cut].rstrip(), True


def shingle_overlap(a: str, b: str, n: int = 8, base: str = "shorter") -> float:
    """Share of the shorter text's n-word shingles that also occur in the other (same text from two sites); with
    base="longer", the share of the longer text's, so that two texts count as one only when most of both match."""
    def shingles(t: str) -> set[tuple[str, ...]]:
        w = re.findall(r"\w+", t.lower())
        return {tuple(w[i:i + n]) for i in range(max(0, len(w) - n + 1))}
    sa, sb = shingles(a), shingles(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / (max(len(sa), len(sb)) if base == "longer" else min(len(sa), len(sb)))
