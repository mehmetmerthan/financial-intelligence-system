"""Shared helpers for the gateway tests. Offline by default: pages come from the masked fixtures in
fixtures/finviz/ through a fake transport; every file the gateway writes goes to tmp_path."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import pytest
from bs4 import BeautifulSoup

from company.services.finviz import FinvizGateway
from company.services.finviz.catalog import Catalog
from company.services.finviz.fetcher import mock_transport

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
    """Fake Finviz: quote pages from fixtures, screener pages built from the 130-column fixture."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.quote_override: dict[str, str] = {}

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
        if u.path == "/screener":
            ids = [int(x) for x in q["c"].split(",")]
            tickers = q["t"].split(",") if "t" in q else None
            return 200, subset_page(ids, tickers), None
        return 404, "", None


@pytest.fixture
def catalog() -> Catalog:
    return Catalog(ROOT)


@pytest.fixture
def site() -> FixtureSite:
    return FixtureSite()


@pytest.fixture
def make_gateway(tmp_path, site):
    """make_gateway(at=<capture datetime>, rules=[...]) -> offline FinvizGateway writing only to tmp_path."""
    def make(at: dt.datetime | None = None, rules: list[str] | None = None, responder=None) -> FinvizGateway:
        clock = Clock(at or captured(QUOTE_FIXTURES["MSFT"][0]))
        rules_path = None
        if rules is not None:
            rules_path = tmp_path / "rules.yaml"
            rules_path.write_text("required_filters: " + json.dumps(rules) + "\n", encoding="utf-8")
        gw = FinvizGateway(ROOT, data_dir=tmp_path / "data", rules_path=rules_path,
                           transport=mock_transport(responder or site), clock=clock, sleep=clock.sleep)
        gw.test_clock = clock
        return gw
    return make
