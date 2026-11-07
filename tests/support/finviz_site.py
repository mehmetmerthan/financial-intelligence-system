"""Offline Finviz for tests: masked fixtures served through a fake transport (FixtureSite) and a fake clock.

Shared by the gateway tests (tests/finviz) and the company tests (audit, departments, end-to-end)."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import yaml
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "fixtures" / "finviz"
MANIFEST = json.loads((FIX / "manifest.json").read_text(encoding="utf-8"))
NY = dt.timezone(dt.timedelta(hours=-4))  # EDT on the capture date (2026-10-05)

QUOTE_FIXTURES = {  # name -> (fixture, catalog example field)
    "MSFT": ("quote.overview/msft__2026-10-05.html", "example_large"),
    "TDUP": ("quote.overview/tdup__2026-10-05.html", "example_small"),
    "KOSS": ("quote.overview/koss__2026-10-05.html", "example_nano"),
    "SPY": ("quote.etf/spy__2026-10-05.html", "example_etf"),
}
RAW_MSFT = "quote.overview/msft__raw_http__2026-10-05.html"


def fixture_rules(tmp_path: Path) -> Path:
    """The company tests' screen rules: the real mandatory filters (config/finviz_rules.yaml), so every screen URL
    carries them and a conflicting screen fails as it would live, but no row bounds: the fixture rows KOSS ($36.5M
    market cap) and SPY (none) fall outside the market-cap floor, and the fixture site ignores Finviz filters anyway.
    The bounds are tested in tests/finviz/test_universe_rules.py."""
    real = yaml.safe_load((ROOT / "config" / "finviz_rules.yaml").read_text(encoding="utf-8"))
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "fixture_rules.yaml"
    path.write_text(yaml.safe_dump({"required_filters": real["required_filters"],
                                    "required_columns": real.get("required_columns") or []}), encoding="utf-8")
    return path
ALL_COLUMNS = "screener.custom_columns/all_columns_samples__2026-10-05.html"


def entry(rel: str) -> dict:
    return next(e for e in MANIFEST.values() if e["html"] == f"fixtures/finviz/{rel}")


def html(rel: str) -> str:
    return (FIX / rel).read_text(encoding="utf-8")


def captured(rel: str) -> dt.datetime:
    return dt.datetime.fromisoformat(entry(rel)["captured_at"])


ALL_COLUMNS_ORDER = [int(x) for x in parse_qs(urlparse(entry(ALL_COLUMNS)["url"]).query)["c"][0].split(",")]


def subset_page(ids: list[int], tickers: list[str] | None = None) -> str:
    """The 130-column fixture reduced (and reordered) to `ids`, optionally to rows of `tickers` only."""
    soup = BeautifulSoup(html(ALL_COLUMNS), "lxml")
    pos = [ALL_COLUMNS_ORDER.index(i) for i in ids]
    table = soup.select_one("table.screener_table")
    for tr in table.find_all("tr"):
        cells = tr.find_all(["th", "td"], recursive=False)
        keep = [cells[p] for p in pos]
        for c in cells:
            c.extract()
        for c in keep:
            tr.append(c)
    if tickers is not None:
        t_idx = ids.index(1) if 1 in ids else None
        n = 0
        for tr in table.find_all("tr")[1:]:
            tick = tr.find_all("td", recursive=False)[t_idx].select_one("a.tab-link").get_text(strip=True)
            if tick in tickers:
                n += 1
            else:
                tr.decompose()
        soup.select_one("#screener-total").string = f"#1 / {n} Total"
    return str(soup)


class Clock:
    def __init__(self, start: dt.datetime) -> None:
        self.t = start.timestamp()
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.t += s


class FixtureSite:
    """Fake Finviz: quote pages from fixtures, screener pages built from the 130-column fixture, and a Finviz-hosted
    article page (news.article layout, D46) for every /news/ link in the fixture quote pages' news tables."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.quote_override: dict[str, str] = {}
        self.article_status: dict[str, int] = {}        # path -> forced status (e.g. 403 for a block)
        self.insider_page: str | None = None              # /insidertrading override (default: the fixture)

    def __call__(self, url: str):
        self.calls.append(url)
        u = urlparse(url)
        q = {k: unquote(v[0]) for k, v in parse_qs(u.query).items()}
        if u.path == "/stock":
            t = q["t"]
            if t in self.quote_override:
                return 200, self.quote_override[t], None
            if t in QUOTE_FIXTURES:
                return 200, html(QUOTE_FIXTURES[t][0]), None
            return 404, "not found", None
        if u.path == "/insidertrading":           # the insider book's page (D63): the captured "Latest" page
            if self.insider_page is not None:
                return 200, self.insider_page, None
            return 200, (ROOT / "fixtures" / "finviz" / "insider.latest" / "insidertrading__2026-10-05.html").read_text(
                encoding="utf-8"), None
        if u.path in ("/screener", "/screener/stocks", "/screener/etf"):   # the old page's layout (table)
            ids = [int(x) for x in q["c"].split(",")]
            tickers = q["t"].split(",") if "t" in q else None
            return 200, subset_page(ids, tickers), None
        if u.path.startswith("/news/"):
            if u.path in self.article_status:
                return self.article_status[u.path], "blocked", None
            from .news import finviz_article_html, fixture_headlines, release_paragraphs
            found = fixture_headlines().get(u.path)
            if found is None:
                return 404, "not found", None
            return 200, finviz_article_html(found[0], release_paragraphs(found[0])), None
        return 404, "", None
