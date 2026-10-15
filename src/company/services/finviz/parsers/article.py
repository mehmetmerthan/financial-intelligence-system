"""Finviz-hosted article page (/news/<id>/<slug>, catalog section news.article; decision D46).

Reads only what the page displays (owner rule 2026-10-05): the title (h1.title), the byline line (author and time) and
the article body (div.text-justify inside div.news-content) as text blocks: headings, paragraphs, list items, quotes
and table rows. Ads, ticker badges, "Mentioned In This Article" and "Latest News" sit outside the body and are never
read. A page without that layout raises ParseError (the gateway saves a masked debug copy).
"""
from __future__ import annotations

from bs4 import BeautifulSoup

from ..errors import ParseError

BLOCKS = ("p", "h2", "h3", "h4", "li", "blockquote", "tr", "pre")


def _text(el) -> str:
    return " ".join(el.get_text(" ", strip=True).split())


def parse_article_page(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    root = soup.select_one("div.news-content")
    if root is None:
        raise ParseError("article page: no div.news-content block")
    body = root.select_one("div.text-justify")
    if body is None:
        raise ParseError("article page: no article body (div.text-justify)")
    for t in body(["script", "style", "noscript", "iframe"]):
        t.decompose()
    title_el = root.select_one("h1.title") or root.find("h1")
    byline_el = root.select_one("div.news-publish-info div.grow") or root.select_one("div.news-publish-info")
    blocks: list[str] = []
    for el in body.find_all(BLOCKS):
        outer = el.find_parent(BLOCKS)
        if outer is not None and any(p is body for p in outer.parents):
            continue                            # nested inside another block of the body: the outer one has it
        if el.name == "tr":
            cells = [_text(c) for c in el.find_all(["td", "th"])]
            line = " | ".join(c for c in cells if c)
        else:
            line = _text(el)
        if line:
            blocks.append(line)
    if not blocks:
        whole = _text(body)
        if whole:
            blocks = [whole]
    return {"title": _text(title_el) if title_el else "", "byline": _text(byline_el) if byline_el else "",
            "blocks": blocks}
