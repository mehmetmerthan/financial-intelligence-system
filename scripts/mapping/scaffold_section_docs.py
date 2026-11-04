"""Create section documents (template 6.2) with the Phase 2 facts; never overwrites an existing doc.

Usage:
  .venv/Scripts/python scripts/mapping/scaffold_section_docs.py [--force <section_id>]

Writes docs/finviz/sections/<section_id>.md for every page-level section below, with items 1-4
(name/purpose, URL, rendering and fetchability, availability) and item 11 (fixture paths from
fixtures/finviz/manifest.json) filled; items 5-10 and 12 are left for Phases 4-5.
The raw_http vs rendered_dom numbers are read from logs/compare_raw_rendered.json and the
plain-HTTP results from logs/http_test_results.json (no manual transcription).
Existing files are skipped (so later hand edits are safe) unless --force names them.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

SECTIONS_DIR = common.DOCS_DIR / "sections"

# section_id: facts (hand-written from Phase 1-2 observations; see docs/history/finviz-progress.md / url-grammar.md)
S = {
    "home": dict(
        name="Home page", prio="P1", avail="free (some widgets' settings are Elite per pricing table)",
        purpose="What is the market doing right now (indices, breadth, top movers/signals, headlines, insider, futures)?",
        ui="Top bar → Home, or https://finviz.com/", url="`/`", params="none observed",
        alt="—",
        rendering="static_html + embedded JSON + xhr_json refresh",
        sources=["Tables (signals, patterns, headlines, insider, futures, forex, earnings release, economic releases) are in the server HTML.",
                 "Index mini charts: embedded `js-indices` (OHLCV arrays per index).",
                 "S&P 500 mini heatmap: embedded `map-data` (`perfDataSec.nodes`, 504 tickers); refresh `/api/map_perf?t=sec&st=d1`.",
                 "Market brief line: embedded `why-stock-moving-init-data`; refresh `/api/stocks-why-moving/$MARKET`.",
                 "Breadth/sentiment and index refresh: `/api/market_sentiment`, `/api/indices_data`, `/request_quote_full?t=` (bodies not captured).",
                 "Widget settings: `refresh-init`, `js-home-signal-settings`, `js-home-heatmap-settings`."],
        http="home", cmp="fixtures/finviz/home/home__raw_http__2026-10-05.html",
        interp="Almost everything numeric is already in the raw HTML; the canvas/SVG charts and the heatmap are drawn from the embedded JSON. The home page is live, and the two versions were fetched ~10 h apart, so value differences are expected.",
    ),
    "screener": dict(
        name="Stock screener (page mechanics)", prio="P1", avail="mixed (see docs/finviz/screener/)",
        purpose="Which stocks match a set of criteria, and what are their key numbers in one table?",
        ui="Top bar → Screener", url="`/screener?v={view}&f={filters}&ft={tab}&o={sort}&s={signal}&t={tickers}&r={row}`",
        params="see url-grammar.md §4", alt="—",
        rendering="static_html",
        sources=["Filter selects (`select[data-filter]`), sort/signal selects, result table and `#screener-total` are all in the server HTML.",
                 "Embedded JSON blocks (`screener-presets-data`, an unnamed settings block, `route-init-data` 2 keys) hold settings, not results.",
                 "Hovering a ticker shows a chart-preview popup (visual; `/api/stocks-why-moving/boxover/{T}`)."],
        http="screener", cmp="fixtures/finviz/screener.views/v111_default__raw_http__2026-10-05.html",
        interp="The raw HTML contains the full filter catalogue (89 selects / 5,607 options on the All tab) and the result rows: a plain GET is sufficient for screener data.",
    ),
    "quote.overview": dict(
        name="Quote page — Overview tab", prio="P1", avail="mixed",
        purpose="What does this company look like right now: price, key metrics, ratings, news, ownership, insiders, recent financials?",
        ui="Search box or any ticker link", url="`/stock?t={TICKER}&p=d`",
        params="`t` ticker; `p` chart period d|w|m; see url-grammar.md §3",
        alt="`/quote.ashx?t=` → 301 `/quote?t=` → 301 `/stock?t=` (plain HTTP); browser shows `&p=d`.",
        rendering="static_html + embedded JSON + xhr_json",
        sources=["Static HTML: header, snapshot table (84 label/value pairs), analyst ratings (incl. rows with class `hidden` revealed by 'Show Previous Ratings', no request), news (100 rows), insider table, profile, officers.",
                 "Embedded JSON: `fa-init-data-0` (EPS/Sales/Shares bar charts), `institutional-ownership-init-data-0` (Managers/Funds lists; toggle is client-side), `insider-init-data-0` (insider volume chart), `why-stock-moving-init-data-0`.",
                 "XHR: `/api/statement?t=&so=F&s={I|B|C}{A|Q}` (statements block), `/api/quote?...` (price chart, then polling), `/api/news/quote/{T}` and `/api/stocks-why-moving/{T}` (polling), `/api/set_cookie` (view settings)."],
        http="quote_overview", cmp="fixtures/finviz/quote.overview/msft__raw_http__2026-10-05.html",
        interp="Snapshot, ratings, news and insider rows are identical in raw and rendered HTML. Statements (0 → 31 rows), fundamental bar charts, price chart canvas and institutional holder links exist only after JavaScript.",
        avail_detail=["Statements: only the first 3 periods have visible values; later periods are covered by an 'Upgrade your Finviz experience' cell → elite_only (the JSON endpoint returns them; not usable, owner rule).",
                      "Chart 'Intraday' button opens an Elite upsell dialog → elite_only.",
                      "Compare tab → redirect to /elite → elite_only."],
    ),
    "quote.short_interest": dict(
        name="Quote page — Short Interest tab", prio="P1", avail="free",
        purpose="How much of the stock is sold short, and how has that changed over time?",
        ui="Quote page → Short Interest", url="`/stock?t={TICKER}&p=d&ty=si`", params="`ty=si`", alt="—",
        rendering="js_rendered from embedded JSON",
        sources=["`route-init-data` = list of 161 records (MSFT) = all rows of the UI table (162 rows incl. header)."],
        http="quote_short_interest", cmp="fixtures/finviz/quote.short_interest/msft__raw_http__2026-10-05.html",
        interp="The table and charts are built in the browser; the raw HTML holds the same records in `route-init-data`.",
    ),
    "quote.financials": dict(
        name="Quote page — Financials tab: Earnings sub-page", prio="P1", avail="mixed",
        purpose="How have EPS and revenue compared with estimates, and how did the stock react to earnings?",
        ui="Quote page → Financials (sub-nav: Dividends, Earnings, Revenue, Forecast)", url="`/stock?t={TICKER}&p=d&ty=ea`",
        params="`ty=ea`", alt="—",
        rendering="js_rendered from embedded JSON + xhr_json",
        sources=["`route-init-data`: earningsDate, earningsData (MSFT 111 quarters), earningsAnnualData (22), earningsRevisionsData (8,827), priceReactionData (12). MSFT raw page 2.0 MB.",
                 "Statements block: `/api/statement` (same as Overview).",
                 "Toggles EPS / GAAP EPS / Sales, Annual / Quarterly, YoY/QoQ growth and the 'Fiscal period' combobox (FY'23–FY'26, Q1'24–Q3'26 for TDUP) are client-side; settings saved via `/api/set_cookie?cookie=earningsSettings`."],
        http="quote_financials_earnings", cmp="fixtures/finviz/quote.financials/msft__raw_http__2026-10-05.html",
        interp="Nothing of the earnings tables is in the raw markup; it is all in the 2 MB embedded JSON, which holds far more history than the UI shows.",
        avail_detail=["Embedded JSON history beyond what the tables display is not usable (owner rule); visible extent to be measured in Phase 4.",
                      "Statements: first 3 periods visible, rest elite_only (as on Overview)."],
    ),
    "quote.revenue": dict(
        name="Quote page — Financials: Revenue breakdown", prio="P1", avail="free",
        purpose="Where does the revenue come from (segments, geography, products)?",
        ui="Quote page → Financials → Revenue", url="`/stock?t={TICKER}&p=d&ty=rv`", params="`ty=rv`", alt="—",
        rendering="js_rendered from embedded JSON", sources=["`route-init-data` (dict with 3 keys)."],
        http="quote_revenue", cmp="fixtures/finviz/quote.revenue/msft__raw_http__2026-10-05.html",
        interp="Tables are built in the browser from `route-init-data`.",
    ),
    "quote.dividends": dict(
        name="Quote page — Financials: Dividends", prio="P1", avail="free",
        purpose="What dividends does the company pay and how have they grown?",
        ui="Quote page → Financials → Dividends (also snapshot 'Dividend' links)", url="`/stock?t={TICKER}&p=d&ty=dv`", params="`ty=dv`", alt="—",
        rendering="js_rendered from embedded JSON",
        sources=["`route-init-data`: lastClose, dividendExDate, dividendEstimate, dividendTTM, dividendsData (MSFT 40 ex-dates = UI rows), dividendsAnnualData (16)."],
        http="quote_dividends", cmp="fixtures/finviz/quote.dividends/msft__raw_http__2026-10-05.html",
        interp="Tables are built in the browser from `route-init-data`.",
    ),
    "quote.forecast": dict(
        name="Quote page — Financials: Forecast / target price", prio="P1", avail="free",
        purpose="What do analysts expect (EPS/revenue estimates, price targets)?",
        ui="Quote page → Financials → Forecast (also snapshot 'Recom' / 'Target Price' links)", url="`/stock?t={TICKER}&p=d&ty=fc`", params="`ty=fc`", alt="—",
        rendering="js_rendered from embedded JSON",
        sources=["`route-init-data`: earningsData, earningsAnnualData, priceReactionData, recommendationsData (MSFT 98), targetPrice, targetPriceLow, targetPriceHigh, targetPriceAnalysts, lastClose, lastTime."],
        http="quote_forecast", cmp="fixtures/finviz/quote.forecast/msft__raw_http__2026-10-05.html",
        interp="Tables/charts are built in the browser from `route-init-data`; visible extent vs JSON extent to be measured in Phase 4.",
    ),
    "quote.options": dict(
        name="Quote page — Options tab (prices, volatility & Greeks)", prio="P1", avail="free",
        purpose="What option contracts exist and how are they priced (incl. implied volatility and Greeks)?",
        ui="Quote page → Options; view links Prices / Volatility & Greeks / Chain / List / 3D", url="`/stock?t={TICKER}&p=d&ty=oc|ocv&e={YYYY-MM-DD}[&ov=chain_date|list_date|chain_strike&s={strike}|plot]`",
        params="see url-grammar.md §3", alt="Client adds `&e={nearest expiry}` when `e` is missing.",
        rendering="js_rendered from embedded JSON + xhr_json",
        sources=["Default expiry: `route-init-data` (view, expiries, currentExpiry, ticker, options list, lastClose, lastTime).",
                 "Other expiries: `/api/options/{T}/expiries` + `/api/options/{T}?expiry=` when the expiry combobox changes; URL updated client-side (no document load).",
                 "Volatility & Greeks view (`ty=ocv`) is free (MSFT: 100 rows, IV/Delta/Gamma/Theta/Vega/Rho visible)."],
        http="quote_options", cmp="fixtures/finviz/quote.options/msft__raw_http__2026-10-05.html",
        interp="Raw HTML has no option rows; the chain is drawn from embedded JSON.",
        avail_detail=["JSON keys never shown in the Prices or Greeks views (ivPCP, lambda, averageVolume, lastSize, lastTime) are not usable (owner rule).",
                      "Export link `/export/options?...` — Elite per pricing table (unverified)."],
    ),
    "quote.filings": dict(
        name="Quote page — Latest Filings tab", prio="P1", avail="free",
        purpose="Which SEC filings has the company made recently?",
        ui="Quote page → Latest Filings", url="`/stock?t={TICKER}&p=d&ty=lf[&page={n}]`", params="`ty=lf`, `page` (30 rows per page)", alt="—",
        rendering="js_rendered from embedded JSON",
        sources=["`route-init-data`: formCategories (10), descriptions (form → text), availableForms (41), entries {items (30), page, pageSize, totalItemsCount, totalPages}.",
                 "Form-category combobox (11 options incl. 'View all') filters client-side (no request observed)."],
        http="quote_filings", cmp="fixtures/finviz/quote.filings/msft__raw_http__2026-10-05.html",
        interp="Rows are built in the browser from `route-init-data`.",
    ),
    "news.market": dict(
        name="News — Market News", prio="P1", avail="free",
        purpose="What are the latest market news headlines and blog posts?",
        ui="Top bar → News", url="`/news[?v={2|3|4|5|6}]`", params="`v`: 2 by source, 3 Stocks, 4 ETF, 5 Crypto, 6 Market Pulse", alt="—",
        rendering="static_html", sources=["News and Blogs tables (90 rows each) are in the server HTML."],
        http="news", cmp="fixtures/finviz/news.market/news__raw_http__2026-10-05.html",
        interp="All 180 rows are in the raw HTML.",
    ),
    "insider.latest": dict(
        name="Insider trading (Form 4)", prio="P1", avail="free",
        purpose="Which company insiders bought or sold shares recently?",
        ui="Top bar → Insider", url="`/insidertrading[?tc=&or=&tv=&o=&oc=]`", params="see url-grammar.md §5", alt="—",
        rendering="static_html", sources=["200 transaction rows in the server HTML."],
        http="insider_latest", cmp="fixtures/finviz/insider.latest/insidertrading__raw_http__2026-10-05.html",
        interp="All rows are in the raw HTML.",
    ),
    "insider.managers": dict(
        name="Insider — 13F managers", prio="P1", avail="free",
        purpose="Which institutional managers file 13F holdings, and what do they hold?",
        ui="Insider → Managers", url="`/insidertrading/managers[?sort=&page=]`", params="`sort=most_popular|-most_popular`, `page`", alt="—",
        rendering="js_rendered from embedded JSON",
        sources=["`route-init-data`: items (12 per page: filer, latestSummaries, topInvestments, slug), page, pageSize, totalItemsCount, totalPages."],
        http="insider_managers", cmp="fixtures/finviz/insider.managers/managers__raw_http__2026-10-05.html",
        interp="Cards are built in the browser from `route-init-data`.",
    ),
    "insider.funds": dict(
        name="Insider — N-PORT funds", prio="P1", avail="free",
        purpose="Which funds file N-PORT holdings, and what do they hold?",
        ui="Insider → Funds", url="`/insidertrading/funds[?sort=&page=]`", params="`sort`, `page`", alt="—",
        rendering="js_rendered from embedded JSON",
        sources=["`route-init-data` (same shape as managers)."],
        http="insider_funds", cmp="fixtures/finviz/insider.funds/funds__raw_http__2026-10-05.html",
        interp="Cards are built in the browser from `route-init-data`.",
    ),
    "groups": dict(
        name="Groups (sector / industry / country / capitalization)", prio="P1", avail="free",
        purpose="How are sectors, industries, countries and size groups performing and valued?",
        ui="Top bar → Groups", url="`/groups?g={group}[&sg={sector}]&v={view}&o={sort}&st=d1`", params="see url-grammar.md §5", alt="—",
        rendering="js_rendered from inline script (default view v=210)",
        sources=["Default view (v=210, performance chart): data passed to `window.FinvizInitGroupsPerformance([...])` in an inline script.",
                 "Table views (110/120/140/150/160): not yet captured (Phase 3)."],
        http="groups", cmp="fixtures/finviz/groups/groups_default__raw_http__2026-10-05.html",
        interp="Default page is a chart built in the browser; 85% of its numbers are present in the raw HTML inside the inline script.",
    ),
    "calendar.earnings_season_preview": dict(
        name="Calendar — Earnings season preview", prio="P1", avail="free",
        purpose="Which notable companies report earnings in the coming weeks?",
        ui="Top bar → Calendar", url="`/calendar/earnings/season-preview[?dateFrom=]`", params="`dateFrom`", alt="—",
        rendering="js_rendered from embedded JSON",
        sources=["`route-init-data`: initialDateFrom, entries (171), totalsPerDay, totalCount. Toggles Alphabetically/By Market Cap, Tiles/List."],
        http="calendar_season_preview", cmp="fixtures/finviz/calendar.earnings_season_preview/season_preview__raw_http__2026-10-05.html",
        interp="Tiles are built in the browser from `route-init-data`.",
    ),
    "calendar.earnings": dict(
        name="Calendar — Earnings", prio="P1", avail="free",
        purpose="Which companies report earnings on a given day?",
        ui="Calendar → Earnings", url="`/calendar/earnings?dateFrom={YYYY-MM-DD}`", params="`dateFrom` (week and day links)", alt="—",
        rendering="js_rendered from embedded JSON",
        sources=["`route-init-data`: initialDateFrom, initialSort, initialPage, entries. 2026-10-05 had no entries ('No results match your selected date')."],
        http="calendar_earnings", cmp="fixtures/finviz/calendar.earnings/earnings__raw_http__2026-10-05.html",
        interp="Empty day in both versions; a day with data is a Phase 3 target.",
    ),
    "calendar.dividends": dict(
        name="Calendar — Dividends", prio="P1", avail="free",
        purpose="Which stocks go ex-dividend on a given day?",
        ui="Calendar → Dividends", url="`/calendar/dividends?dateFrom={date}[&page=]`", params="`dateFrom`, `page`", alt="—",
        rendering="js_rendered from embedded JSON",
        sources=["`route-init-data`: initialDateFrom, initialSort, initialPage, entries."],
        http="calendar_dividends", cmp="fixtures/finviz/calendar.dividends/dividends__raw_http__2026-10-05.html",
        interp="Rows (14) exist only after JavaScript.",
    ),
    "calendar.economic": dict(
        name="Calendar — Economic", prio="P1", avail="free",
        purpose="Which economic releases are scheduled this week, with expected and prior values?",
        ui="Calendar → Economic", url="`/calendar/economic?dateFrom={date}`", params="`dateFrom`", alt="—",
        rendering="js_rendered from embedded JSON",
        sources=["`route-init-data`: initialDateFrom, entries (65)."],
        http="calendar_economic", cmp="fixtures/finviz/calendar.economic/economic__raw_http__2026-10-05.html",
        interp="Rows (69 incl. day headers) exist only after JavaScript; all their numbers are in the embedded JSON.",
    ),
    "maps": dict(
        name="Maps (heat maps)", prio="P2", avail="mixed (intraday maps Elite per pricing table)",
        purpose="Which parts of the market are up or down, at a glance?",
        ui="Top bar → Maps", url="`/map?t={type}&st={metric}[&view=matrix]`", params="see url-grammar.md §5", alt="—",
        rendering="js_rendered (canvas) + xhr_json",
        sources=["`/api/map_perf?t={type}&st={metric}` → {nodes: ticker → value} (sec_all: 5,903 tickers); `/api/maps/counts`."],
        http="maps", cmp="fixtures/finviz/maps/map_default__raw_http__2026-10-05.html",
        interp="The raw HTML contains no map data; tiles are drawn from the XHR response.",
    ),
    "futures": dict(
        name="Futures", prio="P2", avail="free",
        purpose="How are index, energy, metal, rate, currency and agricultural futures moving?",
        ui="Top bar → Futures", url="`/futures[?p=&t=&g=]`", params="see url-grammar.md §5", alt="Sub-pages /futures_performance, /futures_charts, /futures_maps",
        rendering="js_rendered from embedded JSON", sources=["`futures-init-data` (59 keys)."],
        http="futures", cmp="fixtures/finviz/futures/futures__raw_http__2026-10-05.html",
        interp="Tiles exist only after JavaScript.",
    ),
    "forex": dict(
        name="Forex", prio="P3", avail="free",
        purpose="How are major currency pairs moving?",
        ui="Top bar → Forex", url="`/forex[?p=&t=]`", params="see url-grammar.md §5", alt="/forex_performance, /forex_charts",
        rendering="js_rendered from embedded JSON", sources=["`forex-init-data` (13 keys)."],
        http="forex", cmp="fixtures/finviz/forex/forex__raw_http__2026-10-05.html", interp="Tiles exist only after JavaScript.",
    ),
    "crypto": dict(
        name="Crypto", prio="P3", avail="free",
        purpose="How are major cryptocurrencies moving?",
        ui="Top bar → Crypto", url="`/crypto[?p=&t=]`", params="see url-grammar.md §5", alt="/crypto_performance, /crypto_charts, /crypto_maps",
        rendering="js_rendered from embedded JSON", sources=["`crypto-init-data` (40 keys)."],
        http="crypto", cmp="fixtures/finviz/crypto/crypto__raw_http__2026-10-05.html", interp="Tiles exist only after JavaScript.",
    ),
}

TEMPLATE = """# {name}

## 1. Name, section_id, purpose
- **Name:** {name}
- **section_id:** `{sid}` · **priority:** {prio} · **availability:** {avail}
- **Question it answers:** {purpose}

## 2. How to reach it and URL pattern
- **UI path:** {ui}
- **URL pattern:** {url}
- **Parameters:** {params}
- **Redirects / alternate forms:** {alt}

## 3. Rendering and fetchability
- **Class:** `{rendering}`
- **Data sources:**
{sources}
- **Plain-HTTP test (Phase 2, one GET, desktop User-Agent, no cookies):** {http_line}
- **raw_http vs rendered_dom (same URL; `scripts/mapping/compare_raw_rendered.py`):**
{cmp_lines}
- **Interpretation:** {interp}

## 4. Availability
- {avail}
{avail_detail}

## 5. Structure
_Pending (Phase 4)._

## 6. Fields
_Pending (Phase 4/5): `Label | Key | Example (MSFT) | Example (small cap) | Type | Category | Açıklama (TR)`._

## 7. Pagination, sorting, limits, history length
_Pending (Phase 4/5)._

## 8. Visual elements
_Pending (Phase 5)._

## 9. Small cap vs large cap (and ETF)
_Pending (Phase 4/5)._

## 10. Parsing notes
_Pending (Phase 4/5)._

## 11. Fixture paths
{fixtures}

## 12. Open questions
_Pending._
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", default="")
    a = ap.parse_args()
    force = set(filter(None, a.force.split(",")))
    http = json.loads((common.ROOT / "logs" / "http_test_results.json").read_text(encoding="utf-8"))
    cmp_all = json.loads((common.ROOT / "logs" / "compare_raw_rendered.json").read_text(encoding="utf-8"))
    manifest = json.loads((common.FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8"))
    SECTIONS_DIR.mkdir(parents=True, exist_ok=True)
    written = []
    for sid, f in S.items():
        path = SECTIONS_DIR / f"{sid}.md"
        if path.exists() and sid not in force:
            continue
        h = http.get(f["http"], {})
        hops = " → ".join(f"{x['status']}" for x in h.get("hops", []))
        http_line = (f"status {h.get('status')} ({hops}), {h.get('bytes')} bytes, `{h.get('content_type')}`, "
                     f"fetched {h.get('fetched_at')}; fixture `{h.get('fixture')}`") if h else "not tested"
        c = cmp_all.get(f["cmp"], {})
        if c:
            kb = "; ".join(f"{k} {x[0]}/{x[1]}" for k, x in c["key_blocks_raw_rendered"].items() if x != [0, 0])
            cmp_lines = "\n".join([
                f"  - size raw/rendered: {c['bytes'][0]:,} / {c['bytes'][1]:,} chars",
                f"  - rows (`tr`) raw/rendered: {c['counts_raw_rendered']['tr'][0]} / {c['counts_raw_rendered']['tr'][1]}; key blocks raw/rendered: {kb or 'n/a'}",
                f"  - numeric tokens of the rendered text found in raw visible text: {c['share_in_raw_visible_text']}, anywhere in raw HTML incl. scripts: {c['share_in_raw_html_incl_scripts']}",
                f"  - embedded JSON in raw HTML: {', '.join(c['embedded_json_scripts']) or 'none'}",
                f"  - elements added by JavaScript (top): {', '.join(c['js_added_top'][:5]) or 'none'}",
            ])
        else:
            cmp_lines = "  - not compared"
        fx = sorted((v for v in manifest.values() if v["section_id"] == sid), key=lambda v: v["html"])
        fixtures = "\n".join(f"- `{v['html']}` [{v['kind']}]" + (f" + `{v['png']}`" if v.get("png") else "")
                             + (f" — state: {v['state']}" if v.get("state") else "") for v in fx) or "- none yet"
        text = TEMPLATE.format(
            sid=sid, name=f["name"], prio=f["prio"], avail=f["avail"], purpose=f["purpose"], ui=f["ui"],
            url=f["url"], params=f["params"], alt=f["alt"], rendering=f["rendering"],
            sources="\n".join(f"  - {s}" for s in f["sources"]), http_line=http_line, cmp_lines=cmp_lines,
            interp=f["interp"], avail_detail="\n".join(f"- {x}" for x in f.get("avail_detail", [])),
            fixtures=fixtures)
        path.write_text(text, encoding="utf-8")
        written.append(sid)
    print(f"written {len(written)}: {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
