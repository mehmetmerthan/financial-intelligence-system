# Finviz map — entry point

## 1. Purpose and capture date
A complete, machine-readable (`catalog/`) and human-readable (`docs/finviz/`) map of the **free, public**
finviz.com: pages, sections, tables, fields, screener filters, URL parameters and visual elements. It is the
reference for later research agents: it says *where* each piece of data lives, *how* to request it, *what it
looks like*, and *whether a free user may use it*.

- Capture date: **2026-10-05** (examples are real values from that day's fixtures; Finviz showed
  "Sun Oct 04, 5:45 PM ET" for the first captures and live Monday data for later ones).
- Samples: MSFT (large cap), TDUP (small cap), KOSS (nano cap, no options, no analyst coverage), SPY (ETF).
- The screener page was captured again on 2026-10-22/23 after Finviz moved it to `/screener/stocks` (§7).
- No login was used. Data a free user cannot see in the UI is treated as non-existent (owner rule): it is
  masked in fixtures and never used as an example.

## 2. How to read the map

### Files
| Path | What it holds |
|---|---|
| `catalog/index.json` | list of section files, field counts, capture date |
| `catalog/sections/<section_id>.json` | field records (brief §5.3) for one block of a page |
| `catalog/screener/filters.json` | 107 filters with every option code, `applies_to`, EN/TR descriptions and per-option `semantics` |
| `catalog/screener/{signals,sort_options,views,columns,url}.json` | signals, sort codes, views with columns and examples, 130 custom columns (with keys and cross-references), screener URL grammar |
| `catalog/endpoints.json`, `catalog/url_params.json` | internal JSON endpoints (with locked parts) and every observed URL parameter |
| `docs/finviz/sections/<doc>.md` | one document per page (template 6.2): URL, rendering, availability, structure, fields, limits, visuals, small-cap differences, parsing notes, fixtures, open questions |
| `docs/finviz/screener/*.md` | filters (by tab, with option summaries), signals and sort options, views and columns |
| `docs/finviz/url-grammar.md` | URL parameters across the site |
| `docs/finviz/data-categories.md`, `visual-elements.md` | category definitions and counts; charts/maps/images |
| `docs/finviz/site-inventory.md` | every page/section found, priority, availability and where it is documented |
| `docs/finviz/coverage-report.md` | what is mapped, what is not and why, pending owner decisions |
| `fixtures/finviz/` | captured pages (`rendered_dom` after JavaScript, `raw_http` plain GET) with screenshots; hidden data masked |
| `config/` | inputs of the scripts: capture targets, field blocks, glossary, screener filter texts, doc narratives |

### Field record conventions
- `section_id`: dotted page/block id (`quote.overview.snapshot`). `key`: stable snake_case id, unique in its
  section; **the same key in two sections means the same data** (`also_available_in` lists them).
- Examples: `example_large` (MSFT), `example_small` (TDUP), `example_nano` (KOSS), `example_etf` (SPY),
  `example` (single page). `null` = the sample has no such cell (empty state documented per section).
- `availability`: `free` · `free_visual` (only drawn as chart/map; numeric use needs an owner decision) ·
  `elite_only` (lock icon or redirect to `/elite`) · `login_required`.
- `status`: `verified` (label, example and meaning checked against a fixture) or `unverified` (note says why).
- `description_en` / `aciklama_tr`: `description_source: owner_reviewed` for the screener filters, the quote
  header/snapshot/ETF-snapshot glossary and the screener-only columns (owner review 2026-10-06); the other
  glossary files stay `ai_unreviewed`. `finviz_tooltip` holds Finviz's own hover text where the page has one.
- `also_available_in`: every other place with the same data (`<section_id>:<key>` or
  `screener.custom_column:<id>`), including fields that hold the same data in another shape (`xref_keys`,
  e.g. "EPS past 3/5Y" ↔ screener columns 142 and 19).

### Value types and null tokens
`integer`, `decimal`, `percent`, `currency` ($-prefixed), `number_with_suffix` (K/M/B/T), `date`, `datetime`,
`time`, `range` ("349.20 - 553.72"), `change_arrow` ("$550 → $610"), `text`, `text_list`, `enum`,
`boolean` (Yes/No), `url`, `ticker`, `ticker_list`. Cells with two values ("3.90 (0.75%)", "10.20% 10.20%",
"Yes / Yes") are `text` with the format in `notes`.

Null tokens: `-` in snapshot, screener and most tables; `—` in financial statements, estimates, dividends and
calendars; empty cell where the notes say so. Statement money values are **millions of USD**; statement
margins/returns are printed without "%". Option "Change %" has a space before "%".

### Screener option semantics
Each option of a patterned filter has `semantics` = `{operator, value | min/max, unit}` plus `measure`,
`period` or `name` where needed, and `basis` (`label`, `label+code`, `inferred` - accepted by the owner,
`label_typo_verified` - Finviz label typo corrected after a load test). List filters (sector,
industry, country, exchange, index, themes, ETF lists, patterns, candlesticks) carry label + code only.
Details: `screener/filters.md`.

## 3. Coverage matrix
Fields per data category in the catalog, the cheapest way to get the data for **many tickers at once** and the
deepest source **per ticker**. "Screener columns" = custom-view columns whose key belongs to the category.

<!-- BEGIN GENERATED: coverage-matrix -->
| Category | Fields | Sections (catalog) | Screener columns | Cheapest bulk source | Deepest per-ticker source |
|---|---|---|---|---|---|
| `snapshot` | 176 | `quote.dividends.annual`, `quote.dividends.history`, `quote.etf.snapshot`, `quote.overview.header`, `quote.overview.institutional_ownership`, `quote.overview.profile`, `quote.overview.snapshot` | 118 | screener Custom view `v=151&c=<ids>` (130 columns, 20 rows per page; filters narrow the universe) | quote Overview snapshot `quote.overview.snapshot` (84 fields) + header + profile |
| `price_history` | 39 | `quote.financials.price_reaction` | 0 | screener Performance view `v=141` (performance windows, no daily history as numbers) | `quote.financials.price_reaction` around earnings; daily candles only in the chart (free_visual) |
| `news` | 13 | `home.major_news`, `news.market`, `quote.overview.news`, `quote.overview.why_moving` | 4 | `/news` (90 news + 90 blog rows, market-wide); screener News view `v=321` | `quote.overview.news` (100 rows for MSFT) |
| `analyst_ratings` | 36 | `quote.financials.earnings_estimates`, `quote.financials.latest_revisions`, `quote.forecast.estimates`, `quote.overview.analyst_ratings`, `quote.overview.snapshot` | 2 | screener columns Recom (62), Target Price (69); filters `an_recom`, `targetprice` | `quote.overview.analyst_ratings` + estimate tables (`quote.financials.earnings_estimates`) |
| `insider_trading` | 32 | `home.latest_insider_trading`, `home.top_insider_trading`, `insider.latest`, `quote.overview.insider_trading` | 0 | `/insidertrading` (200 rows, all tickers; buys/sales/top presets) | `quote.overview.insider_trading`; insider history `/insidertrading?oc=<id>` |
| `financial_statements` | 112 | `quote.financials.balance_sheet`, `quote.financials.cash_flow`, `quote.financials.income_statement`, `quote.overview.fundamental_charts`, `quote.revenue` | 0 | none for statements; screener columns give TTM metrics (Income, Sales, margins, EPS) | `quote.financials.*` statements (3 most recent periods free) + `quote.revenue` |
| `short_interest` | 10 | `groups.overview`, `quote.overview.snapshot`, `quote.short_interest` | 3 | screener columns Short Float (30), Short Ratio (31), Short Interest (84) | `quote.short_interest` (full twice-monthly history, 161 reports for MSFT) |
| `options` | 55 | `quote.options.by_strike`, `quote.options.chain_greeks`, `quote.options.chain_prices`, `quote.options.list` | 0 | none (the screener only filters optionable stocks, `sh_opt`) | `quote.options.*` (chain per expiry, list, by strike, Greeks) |
| `sec_filings` | 6 | `quote.filings` | 0 | none | `quote.filings` (30 per page, full history paginated) |
| `sector_group_performance` | 59 | `groups.custom`, `groups.financial`, `groups.overview`, `groups.performance`, `groups.valuation` | 0 | `/groups` table views (all groups of a grouping in one page) | `/groups?g=industry&sg=<sector>` for the industries of one sector |
| `calendar` | 42 | `calendar.dividends`, `calendar.earnings`, `calendar.economic`, `home.earnings_release`, `home.economic_releases`, `quote.dividends.history`, `quote.etf.snapshot`, `quote.financials.price_reaction`, `quote.overview.snapshot` | 2 | `/calendar/earnings`, `/calendar/dividends`, `/calendar/economic`; screener Earnings Date filter | quote snapshot Earnings and Dividend Ex-Date; `quote.dividends.history` |
| `market_overview` | 44 | `futures.performance`, `home.forex_bonds`, `home.futures`, `home.market_breadth`, `home.pattern_signals`, `home.signals` | 0 | home page tables; `/futures_performance` | — |
| `other` | 23 | `calendar.economic`, `futures.performance`, `groups.custom`, `groups.financial`, `groups.overview`, `groups.performance`, `groups.valuation`, `insider.manager_detail.summary`, `insider.manager_detail.top_changes`, `quote.etf.holdings` | 1 | — | `quote.etf.holdings`, `insider.manager_detail.*` |
<!-- END GENERATED: coverage-matrix -->

## 4. How an AI agent should use this map
> Since the capability catalog phase, agents do **not** use pages or this procedure directly: they call the
> capabilities in [capabilities.md](capabilities.md) (fixed tools by question; the screener toolset for the
> screener specialist only), through the Finviz gateway (`FinvizGateway`: Python library, `finviz` CLI, MCP server;
> see [../gateway/README.md](../gateway/README.md)). The steps below remain the method used to design
> capabilities and to audit them.

1. **Question → data category.** Decide which category answers it (`data-categories.md`; e.g. "is short
   interest rising?" → `short_interest`).
2. **Category → source.** Look up the category in the coverage matrix above: many tickers → *cheapest bulk
   source* (usually a screener view with filters); one ticker in depth → *deepest per-ticker source*.
3. **Source → section document.** Open `sections/<doc>.md` (or `screener/*.md`): URL pattern, rendering
   (static HTML vs JavaScript vs internal JSON), availability, limits (rows per page, history length) and
   parsing notes.
4. **Section → field keys.** Pick the field keys in item 6 of the document or in
   `catalog/sections/<section_id>.json`; check `availability` (use only `free`), `value_type`, `unit`,
   `null_token` and `notes`. Use `also_available_in` to find a cheaper page with the same key.
5. **Keys → URL.** Build the request from the URL pattern (`url-grammar.md`; screener codes from
   `catalog/screener/filters.json`, column ids from `columns.json`). Respect the site: one request at a
   time, a few seconds apart, 20 screener rows per page for free users.
6. **Check the result** against the documented example format and null token; if the page no longer
   matches (labels changed, block missing), re-run the mapping scripts on a fresh capture and diff the catalog.

## 5. Known limitations
- One capture day (2026-10-05). Values change daily; labels and codes are what the map guarantees.
- Free view only: Elite-locked cells, statement periods beyond the 3 most recent, custom filter ranges,
  exports, intraday maps and the Compare tab are not mapped beyond their existence.
- `free_visual` data (price chart, heat maps, sparklines, insider and fund-flow charts) is documented but not
  read as numbers: `usage_status: deferred` (owner decision; `coverage-report.md`).
- Card-style pages (13F managers, N-PORT funds, earnings season preview), maps and forex/crypto tiles are
  documented at structure level only (no field blocks).
- Some meanings are inferred, not stated by the site (`status: unverified`, or option `basis: inferred`);
  they are listed in the section documents (item 12) and in `screener/filters.md`.
- Screener filter codes: one option per filter was loaded once (Phase 6); all 85 testable filters changed
  the result count (unknown codes are silently ignored by Finviz, so a dead code would have shown up).
  The 22 Elite-only filters could not be tested (`screener/validation.md`).

## 6. Capability catalog (agent-facing views of this map)
Generated by `scripts/mapping/build_capabilities.py` from `config/capabilities.yaml`, `config/roles.yaml` and
`config/site_tree.yaml`; checked by `scripts/mapping/check_capabilities.py` (part of `check_consistency.py`).

| File | What it holds |
|---|---|
| [capabilities.md](capabilities.md) · `catalog/capabilities.json` | every capability: inputs, output field references (free only), sources, requests per call, shared requests, freshness, limits, traps, excluded fields, v0 |
| [roles.md](roles.md) · `catalog/role_views.json` | roles, the capabilities each may call, prompt files and their token sizes |
| [roles/](roles/) | one prompt card per role (no Finviz codes except for the screener specialist) |
| [screener-tree.stock.md](screener-tree.stock.md), [screener-tree.full.md](screener-tree.full.md) · `catalog/screener_tree.json` | filter names and codes for the screener specialist (options only via `describe_filter`) |
| [site-tree.md](site-tree.md) · `catalog/site_tree.json` | the whole site as area → section → block with the capability that serves each node, or why not |

## 7. Page budget and incidents
- **Mapping budget:** 400 page loads for mapping work (MCP, scripts, HTTP tests); 252 used on 2026-11-04
  (`.venv/Scripts/python scripts/mapping/reqlog.py --status`). Every new mapping load needs the owner's approval.
  Gateway loads are not in this budget; the gateway has its own daily cap (500, `config/finviz_gateway.yaml`).
- **Stop rule:** a CAPTCHA, 403, 429 or unexpected 404 stops the work. Record it below (date, URL, what was seen) and
  ask the owner.
- **Incidents:**
  - 2026-10-21: Finviz moved its screener to `/screener/stocks` (ETFs: `/screener/etf`; `/screener` answers 302) and
    draws the table from a JSON block; `ind_stocksonlyspac` became `industry_stocksexshell`. Repaired on 2026-10-22/23
    (decision D48): `catalog/screener/page_columns.json`, fixtures of 2026-10-22/23, masking rule `screener.page`.
  - 2026-11-04: the quote page's header links to `/screener/stocks` and writes the industry filter `industry_` (was
    `ind_`, as the screener already did since 2026-10-21); the gateway's health check failed with a ParseError
    (rehearsal 20261105-1d98a4, one load of MSFT). The same page moved the analyst ratings into a server-rendered
    island (`ssr-island-analyst-ratings-*`, table `styled-table-new`): the firm's initial as a badge in the analyst
    cell, a new column "Implied Upside" (not in the catalog, not read), dates as `Oct 29, 2026`; the old parser found no
    table and reported "no ratings" for every stock. It also showed "-" for MSFT's Insider Own and Insider Trans, which
    failed the health check (rehearsal 20261105-0b9ac8, one more load of MSFT and one screen). Repaired the same day:
    `parsers/quote.py` reads both header prefixes and both ratings layouts; the health check counts up to 3 empty MSFT
    fields as warnings (run notes) and more as problems. Fixture `quote.overview/msft__raw_http__2026-11-04.html`
    (the gateway's masked debug copy, manifest state `page_2026-11-04`); no catalog change.
- The phase log of the mapping, catalog and gateway work (to 2026-10-23) is in `../history/finviz-progress.md`.

