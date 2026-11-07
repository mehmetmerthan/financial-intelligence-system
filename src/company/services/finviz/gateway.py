"""FinvizGateway: the only public entry point to Finviz (one method per v0 capability).

Library, CLI (cli.py) and MCP server (mcp_server.py) all go through this class. Contracts come from
catalog/capabilities.json; outputs use catalog field keys (two-value cells as their computed single-value keys).
"""
from __future__ import annotations

import datetime as dt
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import yaml

from .catalog import Catalog, find_root, nearest
from .errors import FetchError, ParseError, ValidationError
from .fetcher import Fetcher, FetcherSettings, FetchResult
from .models import (AnalystRatingsResult, BuildScreenResult, DescribeFilterResult, FindOptionResult, InsiderResult,
                     ListColumnsResult, ListFiltersResult, ListSignalsResult, Meta, Models, NewsResult,
                     PresetScreenResult, PriceBarsResult, QuoteResult, Result, ScreenResult, TrackPricesResult)
from .normalize import Context, MarketCalendar, convert, expand_cell, news_datetimes, normalize_record
from .parsers.article import parse_article_page
from .parsers.insider import INSIDER_MARKET, parse_insider_page
from .parsers.quote import HEADER, INSIDER, NEWS, PROFILE, RATINGS, STOCK, WHY, parse_quote_page
from .parsers.screener import parse_screener_page
from .rules import Rules, save_debug_page
from .screen_log import JsonlScreenLogStore, ScreenLogEntry, ScreenLogStore
from .screener_tools import ScreenerTools, normalize_tickers

QUOTE_PARSER = "quote_page.v3"        # cache entries are keyed by parser id + URL (v3: news_table_missing)
SCREENER_PARSER = "screener_page.v1"
ARTICLE_PARSER = "news_article.v1"    # Finviz-hosted article pages (D46)
INSIDER_PARSER = "insider_page.v1"    # the insider page, buys only (the insider book, D63)
INSIDER_BUYS_PATH = "/insidertrading?tc=1"
ROWS_PER_PAGE = 20                    # catalog/screener/views.json rows_per_page_free
TICKERS_PER_REQUEST = 20
PRICE_BAR_COLUMNS = (1, 86, 87, 88, 65, 81, 66, 67)   # ticker, open, high, low, price, prev close, change, volume
COLUMN_REF = "screener.custom_column"
# Finviz itself shows "-" for a few of MSFT's snapshot fields at times (Insider Own and Insider Trans on 2026-11-04,
# rehearsal 20261105-0b9ac8); a parser that broke empties many fields at once or raises. Up to this many empty fields
# are warnings (the run continues and notes them), more are problems (the run stops).
HEALTH_EMPTY_TOLERANCE = 3
HEALTH_CORE_HEADER = ("ticker", "company", "price", "price_session", "price_datetime", "change_pct", "sector", "industry",
                      "country", "exchange")
ROW_BLOCKS = {"get_analyst_ratings": (RATINGS, "analyst_ratings"), "get_insider": (INSIDER, "insider_trading")}
# Quote snapshot keys that code computes with stay strict (owner decision 2026-10-09); every other snapshot cell only
# goes to an LLM as input, so an unknown format there becomes a parse warning with the raw visible text.
STRICT_SNAPSHOT_KEYS = frozenset({"price", "prev_close", "change_pct", "volume", "avg_volume", "rel_volume",
                                  "market_cap", "shares_float", "shares_outstanding"})
NEWS_TABLE_MISSING = "news_table_missing: the quote page shows no news table"


@dataclass
class GatewayConfig:
    root: Path
    fetcher: FetcherSettings
    ttl: dict[str, float]
    debug_dir: Path
    screen_log: Path
    rules: Path
    market_calendar: Path


def load_config(root: Path, config_path: Path | None = None, data_dir: Path | None = None) -> GatewayConfig:
    """config/finviz_gateway.yaml -> settings. `data_dir` (tests) redirects every written file into one folder."""
    raw = yaml.safe_load((config_path or root / "config" / "finviz_gateway.yaml").read_text(encoding="utf-8"))
    paths = raw["paths"]

    def p(rel: str) -> Path:
        q = Path(rel)
        return q if q.is_absolute() else root / q

    def d(name: str, default_rel: str) -> Path:
        return Path(data_dir) / name if data_dir else p(default_rel)

    fs = FetcherSettings(
        request_log=d("requests.log", paths["request_log"]), state_path=d("gateway/state.json", paths["state"]),
        lock_path=d("gateway/fetch.lock", paths["lock"]), cache_dir=d("cache", raw["cache"]["dir"]),
        base_url=raw["base_url"], user_agent=raw["user_agent"], timezone=raw["timezone"],
        connect_timeout=raw["timeouts"]["connect_seconds"], read_timeout=raw["timeouts"]["read_seconds"],
        min_delay=raw["min_delay_seconds"], lock_timeout=raw["lock_timeout_seconds"],
        retries=raw["retries"]["max"], backoff=list(raw["retries"]["backoff_seconds"]),
        cooldown_minutes=raw["circuit_breaker"]["cooldown_minutes"], daily_cap=raw["daily_request_cap"],
        max_redirects=raw["max_redirects"])
    ttl = dict(raw["cache"]["ttl_seconds"])
    return GatewayConfig(root=root, fetcher=fs, ttl=ttl, debug_dir=d("debug", paths["debug_dir"]),
                         screen_log=d("screen_log.jsonl", paths["screen_log"]), rules=p(paths["rules"]),
                         market_calendar=p(paths["market_calendar"]))


class FinvizGateway:
    def __init__(self, root: Path | str | None = None, *, config_path: Path | None = None, data_dir: Path | None = None,
                 rules_path: Path | None = None, transport=None, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep, screen_log: ScreenLogStore | None = None,
                 today: Callable[[], dt.date] | None = None) -> None:
        self.root = Path(root) if root else find_root()
        self.catalog = Catalog(self.root)
        self.config = load_config(self.root, config_path, data_dir)
        self.fetcher = Fetcher(self.config.fetcher, transport=transport, clock=clock, sleep=sleep)
        self.rules = Rules(self.catalog, rules_path or self.config.rules)   # validated at startup
        self.tools = ScreenerTools(self.catalog, self.rules, self.fetcher.base_url)
        self.models = Models(self.catalog)
        self.screen_log = screen_log or JsonlScreenLogStore(self.config.screen_log)
        self.calendar = MarketCalendar.load(self.config.market_calendar)   # price_session
        self._today = today or (lambda: self.fetcher.now().date())

    # ================================================================== screener toolset (no network)
    def list_filters(self, tab: str | None = None, applies_to: str = "stock") -> ListFiltersResult:
        rows, notes = self.tools.list_filters(tab, applies_to)
        return ListFiltersResult(meta=Meta(capability="list_filters", notes=notes), rows=rows)

    def describe_filter(self, code_prefix: str) -> DescribeFilterResult:
        d, notes = self.tools.describe_filter(code_prefix)
        return DescribeFilterResult(meta=Meta(capability="describe_filter", notes=notes), **d)

    def find_option(self, code_prefix: str, intent: dict) -> FindOptionResult:
        return FindOptionResult(meta=Meta(capability="find_option"), **self.tools.find_option(code_prefix, intent))

    def list_signals(self) -> ListSignalsResult:
        return ListSignalsResult(meta=Meta(capability="list_signals"), rows=self.tools.list_signals())

    def list_columns(self, group: str | None = None) -> ListColumnsResult:
        return ListColumnsResult(meta=Meta(capability="list_columns"), rows=self.tools.list_columns(group))

    def build_screen(self, filters: Any = None, signal: str | None = None, sort: str | None = None,
                     descending: bool = False, view: Any = "151", columns: Any = None, tickers: Any = None) -> BuildScreenResult:
        b = self.tools.build_screen(filters, signal, sort, descending, view, columns, tickers)
        return BuildScreenResult(meta=Meta(capability="build_screen", notes=b["notes"],
                                           mandatory_filters_applied=b["mandatory_filters"] or None), url=b["url"])

    # ================================================================== screens (network)
    def run_screen(self, url: str, pages: int = 1, caller: str | None = None) -> ScreenResult:
        pages = self._int_input("run_screen", "pages", pages)
        built = self.tools.build_screen(**self.tools.parse_screen_url(url))     # re-validated, never trusted
        parts = built["parts"]
        merged, applied = self.rules.merge(parts["filters"])
        final = self.tools.build_screen(**{**parts, "filters": merged,
                                           "columns": self.rules.with_bound_columns(parts["columns"])})
        ids = final["parts"]["columns"]
        results, total, raw_rows = self._screen_pages(final["url"], ids, pages, "run_screen")
        ctx = self._ctx(results[0])
        model = self.models.columns_row(tuple(ids), "run_screen")
        kept, counts, notes = self.rules.apply_bounds([self._row(cells, ids, "run_screen", ctx) for cells in raw_rows])
        rows = [model(**r).model_dump() for r in kept]
        self._log_screen("run_screen", caller, None, parts, applied, results, total, rows)
        return ScreenResult(meta=self._meta("run_screen", results, notes, mandatory_filters_applied=applied,
                                            total_results=total, **counts), rows=rows, total=total)

    def run_preset_screen(self, name: str, pages: int = 1, caller: str | None = None) -> PresetScreenResult:
        names = [p["name"] for p in self.catalog.capability("run_preset_screen").get("presets") or []]
        if name not in names:
            raise ValidationError("name", name, "unknown preset screen", nearest(name, names))
        pages = self._int_input("run_preset_screen", "pages", pages)
        parts = self.tools.parse_screen_url(self.catalog.preset(name)["url"])
        merged, applied = self.rules.merge(parts["filters"])
        final = self.tools.build_screen(**{**parts, "filters": merged,
                                           "columns": self.rules.with_bound_columns(parts["columns"])})
        ids = final["parts"]["columns"]
        results, total, raw_rows = self._screen_pages(final["url"], ids, pages, "run_preset_screen")
        ctx = self._ctx(results[0])
        model = self.models.columns_row(tuple(ids), "run_preset_screen")
        kept, counts, notes = self.rules.apply_bounds([self._row(cells, ids, "run_preset_screen", ctx)
                                                       for cells in raw_rows])
        rows = [model(**r) for r in kept]
        self._log_screen("run_preset_screen", caller, name, final["parts"] | {"filters": parts["filters"]}, applied,
                         results, total, [r.model_dump() for r in rows])
        return PresetScreenResult(meta=self._meta("run_preset_screen", results, notes,
                                                  mandatory_filters_applied=applied, total_results=total, **counts),
                                  rows=rows)

    def track_prices(self, tickers: Any) -> TrackPricesResult:
        tick = normalize_tickers(tickers)
        ids = [int(r.split(":", 1)[1]) for r in self.catalog.capability("track_prices")["outputs"]["fields"]]
        results, rows = [], []
        model = self.models.columns_row(tuple(ids), "track_prices")
        for i in range(0, len(tick), TICKERS_PER_REQUEST):
            b = self.tools.build_screen(tickers=tick[i:i + TICKERS_PER_REQUEST], columns=ids)
            res, _total, raw_rows = self._screen_pages(b["url"], b["parts"]["columns"], 1, "track_prices")
            results += res
            ctx = self._ctx(res[0])
            rows += [model(**self._row(cells, b["parts"]["columns"], "track_prices", ctx)) for cells in raw_rows]
        returned = {r.ticker for r in rows}
        missing = [t for t in tick if t not in returned]
        if missing:                                  # ETFs (SPY) are on the ETF screener since 2026-10-21
            res, extra = self._etf_rows(missing, ids, "track_prices", "track_prices", model)
            results += res
            rows += extra
            returned |= {r.ticker for r in extra}
            missing = [t for t in missing if t not in returned]
        notes = [f"Finviz returned no row for {', '.join(missing)} (unknown or delisted tickers are dropped silently)"] if missing else []
        return TrackPricesResult(meta=self._meta("track_prices", results, notes=notes), rows=rows, missing_tickers=missing)

    def price_bars(self, tickers: Any) -> PriceBarsResult:
        """Library-only (not a capability, not in MCP): open/high/low/price/prev close/change/volume per ticker for v0
        audit, track_prices-style: 20 tickers per screener page, no mandatory filters, no screen-log entry.

        A chunk whose request fails is reported in failed_tickers/errors and the other chunks still load; a block
        or the daily cap still raises (BlockedError, CapExceededError)."""
        tick = normalize_tickers(tickers)
        model = self.models.columns_row(PRICE_BAR_COLUMNS, "run_screen")
        results, rows, failed, errors = [], [], [], []
        for i in range(0, len(tick), TICKERS_PER_REQUEST):
            chunk = tick[i:i + TICKERS_PER_REQUEST]
            b = self.tools.build_screen(tickers=chunk, columns=list(PRICE_BAR_COLUMNS))
            try:
                res, _total, raw_rows = self._screen_pages(b["url"], b["parts"]["columns"], 1, "price_bars",
                                                          parse_as="run_screen")
            except (FetchError, ParseError) as e:
                failed += chunk
                errors.append(f"{', '.join(chunk)}: {type(e).__name__}: {e}")
                continue
            results += res
            ctx = self._ctx(res[0])
            rows += [model(**self._row(cells, b["parts"]["columns"], "run_screen", ctx)) for cells in raw_rows]
        returned = {r.ticker for r in rows}
        missing = [t for t in tick if t not in returned and t not in failed]
        if missing:                                  # ETFs (SPY) are on the ETF screener since 2026-10-21
            try:
                res, extra = self._etf_rows(missing, list(PRICE_BAR_COLUMNS), "price_bars", "run_screen", model)
                results += res
                rows += extra
                returned |= {r.ticker for r in extra}
            except (FetchError, ParseError) as e:
                failed += missing
                errors.append(f"{', '.join(missing)} (ETF screener): {type(e).__name__}: {e}")
            missing = [t for t in tick if t not in returned and t not in failed]
        notes = [f"Finviz returned no row for {', '.join(missing)}"] if missing else []
        return PriceBarsResult(meta=self._meta("price_bars", results, notes=notes + errors), rows=rows,
                               missing_tickers=missing, failed_tickers=failed, errors=errors)

    def _etf_rows(self, tickers: list[str], ids: list[int], capability: str, parse_as: str, model: Any
                  ) -> tuple[list[FetchResult], list]:
        """Tickers the stocks screener did not return, asked once from the ETF screener (/screener/etf, the same page
        and columns; since 2026-10-21 the stocks screener lists stocks only, so SPY is there)."""
        results, rows = [], []
        for i in range(0, len(tickers), TICKERS_PER_REQUEST):
            b = self.tools.build_screen(tickers=tickers[i:i + TICKERS_PER_REQUEST], columns=ids)
            url = b["url"].replace("/screener/stocks?", "/screener/etf?", 1)
            res, _total, raw_rows = self._screen_pages(url, b["parts"]["columns"], 1, capability, parse_as=parse_as)
            results += res
            ctx = self._ctx(res[0])
            rows += [model(**self._row(cells, b["parts"]["columns"], parse_as, ctx)) for cells in raw_rows]
        return results, rows

    # ================================================================== quote page (network, shared)
    def get_quote(self, ticker: str) -> QuoteResult:
        r = self._quote_page(ticker, "get_quote")
        raw, ctx = r.data, self._ctx(r)
        sid = raw["snapshot_section"]
        notes: list[str] = []
        warnings: list[dict[str, str]] = []
        header = self._record(raw["header"], HEADER, "get_quote", ctx)
        header.update(self._attached("get_quote", HEADER, r, notes))
        snapshot = self._record(raw["snapshot"], sid, "get_quote", ctx, warnings)
        profile = self._record(raw["profile"], PROFILE, "get_quote", ctx) if raw.get("profile") else None
        M = self.models
        return QuoteResult(meta=self._meta("get_quote", [r], notes=notes, parse_warnings=warnings,
                                           sections=[HEADER, sid] + ([PROFILE] if profile else [])),
                           header=M.record(HEADER, "get_quote")(**header), snapshot=M.record(sid, "get_quote")(**snapshot),
                           profile=M.record(PROFILE, "get_quote")(**profile) if profile else None)

    def get_news(self, ticker: str, limit: int | None = 20, since_days: int | None = None) -> NewsResult:
        """Newest headlines (limit, default 20) of the last `since_days` days; why_moving is always returned.
        One page load; the list is trimmed afterwards."""
        limit = self._int_input("get_news", "limit", limit)
        since_days = self._int_input("get_news", "since_days", since_days)
        r = self._quote_page(ticker, "get_news")
        raw, ctx = r.data, self._ctx(r)
        news = self._news(raw["news"], ctx)
        total = len(news)
        if since_days:
            cutoff = ctx.fetched_at - dt.timedelta(days=since_days)
            news = [n for n in news if n["news_datetime"] >= cutoff]
        news = news[:limit]
        why = self._record(raw["why_moving"], WHY, "get_news", ctx) if raw.get("why_moving") else None
        item, why_model = self.models.record(NEWS, "get_news"), self.models.record(WHY, "get_news")
        notes = [f"{len(news)} of {total} headlines on the page (limit {limit}"
                 + (f", since_days {since_days}" if since_days else "") + ")"]
        if raw.get("news_table_missing"):
            notes.append(NEWS_TABLE_MISSING)
        return NewsResult(meta=self._meta("get_news", [r], notes=notes, sections=[NEWS] + ([WHY] if why else [])),
                          news=[item(**n) for n in news], why_moving=why_model(**why) if why else None)

    def get_analyst_ratings(self, ticker: str, limit: int | None = 20) -> AnalystRatingsResult:
        """Latest analyst rating rows (same page as get_quote: no extra request) + consensus recom / target price."""
        rows, snapshot, r, notes, warnings = self._row_block("get_analyst_ratings", ticker, limit)
        return AnalystRatingsResult(meta=self._meta("get_analyst_ratings", [r], notes=notes, parse_warnings=warnings,
                                                    sections=[RATINGS, STOCK]),
                                    analyst_ratings=rows, snapshot=snapshot)

    def get_insider(self, ticker: str, limit: int | None = 20) -> InsiderResult:
        """Latest insider transactions (same page as get_quote: no extra request) + insider ownership / transactions."""
        rows, snapshot, r, notes, warnings = self._row_block("get_insider", ticker, limit)
        return InsiderResult(meta=self._meta("get_insider", [r], notes=notes, parse_warnings=warnings,
                                             sections=[INSIDER, STOCK]),
                             insider_trading=rows, snapshot=snapshot)

    # ================================================================== Finviz-hosted articles (library only, D46)
    def is_news_link(self, link: str) -> bool:
        """True for a Finviz-hosted article link as get_news lists it (/news/<id>/<slug>)."""
        return self.fetcher.is_news_link(link)

    def news_article(self, link: str) -> dict:
        """The visible text of a Finviz-hosted article page: one page load, logged and capped like every Finviz load.

        Not a capability: the news reader (services/news) calls it so agents never browse (D16). Article pages have
        their own block rule: a 403 / 429 / CAPTCHA stops them for the New York day (ArticleBlockedError) and never
        opens the circuit breaker, so they cannot stop a run. Parsed results are cached for a day (an article does not
        change); a page that fails to parse gets a masked debug copy like any other."""
        if not self.fetcher.is_news_link(link):
            raise ValidationError("link", link, "not a Finviz-hosted news article link (/news/<id>/...)")

        def parse(text: str, final_url: str, fetched_at: dt.datetime) -> dict:
            try:
                return parse_article_page(text)
            except ParseError as e:
                raise self._debug(e, text, final_url, "news_article") from None

        r = self.fetcher.get(link, parse, ARTICLE_PARSER, self.config.ttl.get("article", 86400), note="news_article",
                             kind="article")
        return {"url": r.url, "fetched_at": r.fetched_at.isoformat(), "from_cache": r.from_cache,
                "requests_used": r.requests_used, **r.data}

    # ================================================================== the insider page (library only, D63)
    def insider_buys(self) -> dict:
        """The latest insider purchases across all tickers (`/insidertrading?tc=1`, 200 rows, newest first): one page
        load, logged, capped and cached like every Finviz load. Not a capability: the insider book (D63) calls it in
        code, so no agent's tools change. -> {url, fetched_at, from_cache, requests_used, rows: [normalized]}."""
        def parse(text: str, final_url: str, fetched_at: dt.datetime) -> dict:
            try:
                return parse_insider_page(text, self.catalog)
            except ParseError as e:
                raise self._debug(e, text, final_url, "insider_buys") from None

        r = self.fetcher.get(INSIDER_BUYS_PATH, parse, INSIDER_PARSER, self.config.ttl.get("insider", 1800),
                             note="insider_buys")
        ctx = self._ctx(r)
        vt = self._value_types(INSIDER_MARKET)
        rows = [normalize_record(x, INSIDER_MARKET, vt, {}, ctx) for x in r.data["rows"]]
        return {"url": r.url, "fetched_at": r.fetched_at.astimezone(self.fetcher.tz).isoformat(),
                "from_cache": r.from_cache, "requests_used": r.requests_used, "rows": rows}

    # ================================================================== dispatch and health
    def call(self, capability: str, arguments: dict | None = None, caller: str | None = None) -> Result:
        """Run a v0 capability by id with contract-checked arguments (MCP server, CLI)."""
        if capability not in self.catalog.v0_ids:
            raise ValidationError("capability", capability, "not a v0 capability", nearest(capability, self.catalog.v0_ids))
        args = dict(arguments or {})
        spec = {i["name"]: i for i in self.catalog.capability(capability)["inputs"]}
        extra = sorted(set(args) - set(spec))
        if extra:
            raise ValidationError(extra[0], args[extra[0]], f"not an input of {capability}", sorted(spec))
        missing = [n for n, i in spec.items() if i.get("required") and args.get(n) in (None, "", [])]
        if missing:
            raise ValidationError(missing[0], None, f"required input of {capability} is missing")
        if capability in ("run_screen", "run_preset_screen"):
            args["caller"] = caller
        return getattr(self, capability)(**args)

    def health(self) -> dict:
        """About two requests: get_quote(MSFT) + one-page screen. Every expected key must parse.

        The screen sets no filter of its own, so it can never conflict with the mandatory filters
        (config/finviz_rules.yaml): it returns the first page of the configured universe."""
        problems: list[str] = []
        warnings: list[str] = []
        empty: list[str] = []
        used = 0
        q = self.get_quote("MSFT")
        used += q.meta.requests_used
        header, snap = q.header.model_dump(), q.snapshot.model_dump()
        problems += [f"get_quote header.{k} is empty" for k in HEALTH_CORE_HEADER if header.get(k) in (None, "")]
        sid = q.meta.sections[1]
        for f in self.catalog.free_fields(sid):
            ex = f.get("example_large")
            if ex in (None, "", "-", "- -"):
                continue
            for k, _ in self.catalog.output_names("get_quote", f"{sid}:{f['key']}", f["key"], f["value_type"]):
                if k not in snap:
                    problems.append(f"get_quote snapshot.{k} missing")
                elif snap[k] is None:
                    empty.append(f"get_quote snapshot.{k} is empty (catalog example {ex!r})")
        (problems if len(empty) > HEALTH_EMPTY_TOLERANCE else warnings).extend(empty)
        n = self.get_news("MSFT", limit=100)
        used += n.meta.requests_used
        ratings, insider = self.get_analyst_ratings("MSFT"), self.get_insider("MSFT")  # same page: 0 requests
        used += ratings.meta.requests_used + insider.meta.requests_used
        if not ratings.analyst_ratings or not insider.insider_trading:
            problems.append(f"MSFT ratings rows {len(ratings.analyst_ratings)}, insider rows {len(insider.insider_trading)}")
        if not n.news:
            problems.append("get_news returned no headline")
        problems += [f"get_news row {i} misses {k}" for i, r in enumerate(n.news)
                     for k, v in r.model_dump().items() if v in (None, "") and k != "news_source"]
        s = self.run_screen(self.build_screen().url, pages=1, caller="health")
        used += s.meta.requests_used
        if s.total <= 0 or not s.rows:
            problems.append(f"run_screen returned total {s.total} and {len(s.rows)} rows")
        problems += [f"run_screen row {i} has no ticker" for i, r in enumerate(s.rows) if not r.get("ticker")]
        return {"ok": not problems, "problems": problems, "warnings": warnings, "requests_used": used,
                "checked": {"quote_keys": len(header) + len(snap), "news_rows": len(n.news),
                            "rating_rows": len(ratings.analyst_ratings), "insider_rows": len(insider.insider_trading),
                            "screen_rows": len(s.rows), "screen_total": s.total}, "fetcher": self.fetcher.status()}

    # ================================================================== internals
    def _ctx(self, r: FetchResult) -> Context:
        tz = self.fetcher.tz
        return Context(fetched_at=r.fetched_at.astimezone(tz), today=self._today(), base_url=self.fetcher.base_url, tz=tz)

    def _meta(self, capability: str, results: list[FetchResult], notes: list[str] | None = None, **kw) -> Meta:
        kw.setdefault("parse_warnings", [])
        return Meta(capability=capability, source_urls=[r.url for r in results],
                    fetched_at=min((r.fetched_at for r in results), default=None),
                    from_cache=bool(results) and all(r.from_cache for r in results),
                    requests_used=sum(r.requests_used for r in results),
                    notes=[n for r in results for n in r.notes] + list(notes or []), **kw)

    def _value_types(self, section_id: str) -> dict[str, str]:
        return {f["key"]: f["value_type"] for f in self.catalog.sections[section_id]["fields"]}

    def _record(self, raw: dict, section_id: str, capability: str, ctx: Context,
                warnings: list[dict[str, str]] | None = None) -> dict:
        lenient = (lambda key: key not in STRICT_SNAPSHOT_KEYS) if warnings is not None else None
        return normalize_record(raw, section_id, self._value_types(section_id), self.catalog.splits(capability), ctx,
                                lenient=lenient, warnings=warnings)

    def _attached(self, capability: str, section_id: str, r: FetchResult, notes: list[str]) -> dict:
        """Computed values that come from no cell (attach_to): price_session from the fetch time + market calendar."""
        out = {}
        for name, d in self.catalog.attached(capability, section_id):
            if d.get("part") != "fetch_session":
                raise ParseError(f"{name}: no rule for part {d.get('part')!r}")
            out[name], note = self.calendar.session(r.fetched_at)
            if note:
                notes.append(note)
        return out

    def _row_block(self, capability: str, ticker: str, limit: Any) -> tuple[list, Any, FetchResult, list[str],
                                                                            list[dict[str, str]]]:
        """Rows of an isolated quote-page block (ratings, insider) + the capability's snapshot fields."""
        section_id, block = ROW_BLOCKS[capability]
        limit = self._int_input(capability, "limit", limit)
        r = self._quote_page(ticker, capability)
        raw, ctx = r.data, self._ctx(r)
        b = raw[block]
        if b.get("error"):
            raise ParseError(b["error"], r.url, capability, b.get("debug_path"))
        model = self.models.record(section_id, capability)
        rows = [model(**self._record(x, section_id, capability, ctx)) for x in b["rows"][:limit]]
        notes = [f"the page shows no {block.replace('_', ' ')} table"] if b.get("absent") else \
            [f"{len(rows)} of {len(b['rows'])} rows on the page (limit {limit})"]
        keys = [ref.split(":", 1)[1] for ref in self.catalog.output_refs(capability, STOCK)]
        snap = {k: None for k in keys}
        warnings: list[dict[str, str]] = []
        if raw["snapshot_section"] == STOCK:
            snap = self._record({k: raw["snapshot"].get(k) for k in keys}, STOCK, capability, ctx, warnings)
        else:
            notes.append(f"ETF page: {', '.join(keys)} are not in its snapshot")
        return rows, self.models.record(STOCK, capability)(**snap), r, notes, warnings

    def _news(self, rows: list[dict], ctx: Context) -> list[dict]:
        vt = self._value_types(NEWS)
        stamps = news_datetimes([r["news_datetime"] for r in rows], ctx)
        return [{"news_datetime": d, **{k: convert(vt[k], r[k], k, ctx) for k in ("news_headline", "news_source", "news_link")}}
                for d, r in zip(stamps, rows)]

    def _row(self, cells: list[str], ids: list[int], capability: str, ctx: Context) -> dict:
        splits = self.catalog.splits(capability)
        out: dict[str, Any] = {}
        for cid, cell in zip(ids, cells):
            col = self.catalog.columns[cid]
            pairs = expand_cell(col["key"], cell, splits.get(f"{COLUMN_REF}:{cid}", []),
                                lambda: convert(col["value_type"], cell, col["key"], ctx), ctx)
            for k, v in pairs:
                if k in out:
                    raise ParseError(f"column value {k} appears twice in one row")
                out[k] = v
        return out

    def _int_input(self, capability: str, name: str, value: Any) -> int | None:
        """Integer input checked against the contract range; None when it is optional and has no default."""
        spec = next(i for i in self.catalog.capability(capability)["inputs"] if i["name"] == name)
        if value in (None, ""):
            value = spec.get("default")
            if value is None:
                return None
        try:
            n = int(value)
        except (TypeError, ValueError):
            raise ValidationError(name, value, "must be an integer") from None
        m = re.fullmatch(r"(\d+)-(\d+)", str(spec.get("validation") or ""))
        if m and not int(m[1]) <= n <= int(m[2]):
            raise ValidationError(name, value, f"must be between {m[1]} and {m[2]} (contract limit)", [int(m[1]), int(m[2])])
        return n

    def _debug(self, e: ParseError, text: str, url: str, capability: str) -> ParseError:
        """Save a masked copy of the page that failed to parse; never an unmasked one."""
        try:
            path = save_debug_page(self.root, self.config.debug_dir, text, url, e.problem, capability)
        except Exception as ex:  # reported inside the ParseError, not swallowed
            return e.with_context(url=url, capability=capability, debug_note=f"debug copy not saved: {type(ex).__name__}: {ex}")
        return e.with_context(url=url, capability=capability, debug_path=str(path))

    def _quote_page(self, ticker: str, capability: str) -> FetchResult:
        t = normalize_tickers([ticker], "ticker")[0]
        template = self.catalog.capability("get_quote")["sources"]["requests"][0]["url"]
        url = template.replace("{ticker}", t)

        def parse(text: str, final_url: str, fetched_at: dt.datetime) -> dict:
            try:
                raw = parse_quote_page(text, self.catalog)
                if raw["ticker"] != t:
                    raise ParseError(f"page is for {raw['ticker']!r}, {t!r} was asked")
                probe = FetchResult(raw, final_url, fetched_at, False, 0)   # same conversions as the callers
                ctx = self._ctx(probe)
                for sid, rec in ((HEADER, raw["header"]), (raw["snapshot_section"], raw["snapshot"]),
                                 (PROFILE, raw["profile"]), (WHY, raw["why_moving"])):
                    if rec:   # snapshot cells that only go to an LLM are lenient here too; strict keys raise
                        self._record(rec, sid, "get_quote" if sid != WHY else "get_news", ctx,
                                     [] if sid == raw["snapshot_section"] else None)
                self._news(raw["news"], ctx)
            except ParseError as e:
                raise self._debug(e, text, final_url, capability) from None
            failed = []
            for cap, (sid, block) in ROW_BLOCKS.items():  # isolated blocks: an error fails only their capability
                b = raw[block]
                if not b.get("error"):
                    try:
                        for row in b["rows"]:
                            self._record(row, sid, cap, ctx)
                    except ParseError as e:
                        b.update(rows=[], error=e.problem)
                if b.get("error"):
                    failed.append(b)
            if failed:
                err = self._debug(ParseError("; ".join(b["error"] for b in failed)), text, final_url, capability)
                for b in failed:
                    b["debug_path"] = err.debug_path
                    if not err.debug_path:
                        b["error"] = err.problem
            return raw

        try:
            return self.fetcher.get(url, parse, QUOTE_PARSER, self.config.ttl.get("quote", self.config.ttl["default"]),
                                    note=capability)
        except FetchError as e:
            if e.status == 404:
                raise ValidationError("ticker", t, "not found on Finviz (HTTP 404)") from None
            raise

    def _screen_pages(self, url: str, ids: list[int], pages: int, capability: str,
                      parse_as: str | None = None) -> tuple[list[FetchResult], int, list]:
        headers = [self.catalog.columns[c]["header_label"] for c in ids]
        results, rows, total = [], [], 0
        for page in range(pages):
            page_url = url + (f"&r={1 + ROWS_PER_PAGE * page}" if page else "")

            def parse(text: str, final_url: str, fetched_at: dt.datetime) -> dict:
                try:
                    data = parse_screener_page(text, headers, ids, self.catalog.page_columns)
                    ctx = self._ctx(FetchResult(data, final_url, fetched_at, False, 0))
                    for cells in data["rows"]:
                        self._row(cells, ids, parse_as or capability, ctx)
                except ParseError as e:
                    raise self._debug(e, text, final_url, capability) from None
                return data

            r = self.fetcher.get(page_url, parse, SCREENER_PARSER,
                                 self.config.ttl.get("screener", self.config.ttl["default"]), note=capability)
            results.append(r)
            total = r.data["total"]
            rows += r.data["rows"]
            if len(rows) >= total or not r.data["rows"]:
                break
        return results, total, rows

    def _log_screen(self, capability: str, caller: str | None, preset: str | None, parts: dict, applied: list[str],
                    results: list[FetchResult], total: int, rows: list[dict]) -> None:
        self.screen_log.append(ScreenLogEntry(
            timestamp=self.fetcher.now(), caller=caller, capability=capability, preset=preset,
            filters=list(parts.get("filters") or []), signal=parts.get("signal"), sort=parts.get("sort"),
            descending=bool(parts.get("descending")), view=str(parts.get("view") or "151"),
            columns=list(parts.get("columns") or []), mandatory_filters_applied=applied, urls=[r.url for r in results],
            total=total, returned_tickers=[r["ticker"] for r in rows if r.get("ticker")], pages=len(results),
            from_cache=all(r.from_cache for r in results)))
