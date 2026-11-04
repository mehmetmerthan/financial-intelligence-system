# Coverage report

Status: **final** (Phase 7, 2026-10-05). Numbers in the generated blocks come from the catalog, the
fixtures and the validation outputs (`scripts/mapping/build_docs.py`); the rest is written by hand.

## 1. Summary
<!-- BEGIN GENERATED: coverage-summary -->
- Capture date 2026-10-05; page loads used **239 / 400** (http_test 29, mcp 46, script 164); no CAPTCHA/403/429.
- Inventory: 58 items, every one documented (`site-inventory.md` → documentation map); 25 section documents + `sections/other-pages.md` (13 pages).
- Fixtures: 131 rendered_dom, 42 raw_http (manifest), all masked (MASK_VERSION 2).
- Catalog: 50 field sections, **647 fields** (elite_only 24, free 623; 14 unverified), 513 distinct keys.
- Screener: 107 filters (85 with free options, 22 Elite only), 5425 free options (3650 list items, 1774 with structured meaning, 1 unparsed), 34 signals, 133 sort options, 18 views, 130 custom columns (111 linked to a quote-page field).
- Filter code validation (one load per filter): changed 85, unchanged 0, zero 0, error 0; baseline 11704; invalid codes are ignored (returns the unfiltered universe) (`screener/validation.md`).
- Last checks: `verify_masking.py` ok=164 failed=0 warn=0 (2026-10-06T14:06:21+03:00); `check_fixtures.py` ok=164 failed=0 (2026-10-05T21:36:53+03:00); `check_consistency.py` ok=8 failed=0 (2026-10-06T14:05:24+03:00).
<!-- END GENERATED: coverage-summary -->

## 2. What is mapped (fields per section)
<!-- BEGIN GENERATED: coverage-sections -->
| Section | Fields | Free | Elite only | Unverified | Samples without data |
|---|---|---|---|---|---|
| `calendar.dividends` | 6 | 6 | 0 | 0 | — |
| `calendar.earnings` | 14 | 14 | 0 | 4 | — |
| `calendar.economic` | 8 | 8 | 0 | 1 | — |
| `futures.performance` | 14 | 14 | 0 | 0 | — |
| `groups.custom` | 9 | 9 | 0 | 0 | — |
| `groups.financial` | 15 | 15 | 0 | 0 | — |
| `groups.overview` | 14 | 14 | 0 | 0 | — |
| `groups.performance` | 12 | 12 | 0 | 0 | — |
| `groups.valuation` | 15 | 15 | 0 | 0 | — |
| `home.earnings_release` | 2 | 2 | 0 | 0 | — |
| `home.economic_releases` | 8 | 8 | 0 | 0 | — |
| `home.forex_bonds` | 4 | 4 | 0 | 0 | — |
| `home.futures` | 4 | 4 | 0 | 0 | — |
| `home.latest_insider_trading` | 8 | 8 | 0 | 0 | — |
| `home.major_news` | 1 | 1 | 0 | 0 | — |
| `home.market_breadth` | 16 | 16 | 0 | 0 | — |
| `home.pattern_signals` | 2 | 2 | 0 | 0 | — |
| `home.signals` | 5 | 5 | 0 | 0 | — |
| `home.top_insider_trading` | 5 | 5 | 0 | 0 | — |
| `insider.latest` | 10 | 10 | 0 | 0 | — |
| `insider.manager_detail.summary` | 10 | 10 | 0 | 0 | — |
| `insider.manager_detail.top_changes` | 3 | 3 | 0 | 2 | — |
| `news.market` | 6 | 6 | 0 | 0 | — |
| `quote.dividends.annual` | 3 | 3 | 0 | 0 | TDUP, KOSS, SPY |
| `quote.dividends.history` | 3 | 3 | 0 | 0 | TDUP, KOSS |
| `quote.etf.holdings` | 3 | 3 | 0 | 0 | — |
| `quote.etf.snapshot` | 72 | 49 | 23 | 1 | — |
| `quote.filings` | 6 | 6 | 0 | 0 | — |
| `quote.financials.balance_sheet` | 39 | 39 | 0 | 0 | — |
| `quote.financials.cash_flow` | 37 | 37 | 0 | 0 | — |
| `quote.financials.earnings_estimates` | 12 | 12 | 0 | 0 | — |
| `quote.financials.income_statement` | 30 | 30 | 0 | 0 | — |
| `quote.financials.latest_revisions` | 5 | 5 | 0 | 0 | KOSS |
| `quote.financials.price_reaction` | 40 | 40 | 0 | 5 | — |
| `quote.forecast.estimates` | 12 | 12 | 0 | 0 | KOSS |
| `quote.options.by_strike` | 15 | 15 | 0 | 0 | — |
| `quote.options.chain_greeks` | 15 | 15 | 0 | 0 | — |
| `quote.options.chain_prices` | 15 | 15 | 0 | 0 | KOSS |
| `quote.options.list` | 10 | 10 | 0 | 0 | — |
| `quote.overview.analyst_ratings` | 5 | 5 | 0 | 0 | KOSS |
| `quote.overview.fundamental_charts` | 3 | 3 | 0 | 0 | — |
| `quote.overview.header` | 17 | 17 | 0 | 0 | — |
| `quote.overview.insider_trading` | 9 | 9 | 0 | 0 | — |
| `quote.overview.institutional_ownership` | 3 | 3 | 0 | 0 | — |
| `quote.overview.news` | 4 | 4 | 0 | 0 | — |
| `quote.overview.profile` | 3 | 3 | 0 | 0 | — |
| `quote.overview.snapshot` | 84 | 83 | 1 | 1 | — |
| `quote.overview.why_moving` | 2 | 2 | 0 | 0 | TDUP, KOSS |
| `quote.revenue` | 3 | 3 | 0 | 0 | — |
| `quote.short_interest` | 6 | 6 | 0 | 0 | — |
<!-- END GENERATED: coverage-sections -->

## 3. What is not mapped, and why
- **Card and picture pages** (13F managers list, N-PORT funds, earnings season preview, heat maps, bubble
  map, groups chart views, forex/crypto tiles): documented at structure level (section docs, item 5); no
  field blocks because there is no table, only cards or canvases.
- **Home extras**: Recent Quotes is printed but not extracted as a field block (breadth counts were added as
  `home.market_breadth` on 2026-10-06, offline from the existing fixture).
- **13F manager detail**: only the Top Buys table is extracted; Top Sells (same columns) and the list of
  individual managers are described in the doc.
- **P3 pages** (pricing, help, account, corporate, alerts, backtests): one paragraph each in
  `sections/other-pages.md`; corporate pages, account pages, alerts and backtests were not captured
  (no data, login or no URL).
- **Elite-only and login-only content** (section 4): only its existence and the observed redirect or lock
  are recorded, never its values.
- **Values a free user cannot see** (statement periods beyond the 3 most recent, JSON fields the UI does
  not print, extra calendar days): masked in fixtures, treated as non-existent (owner rule).

## 4. Elite-only and login-required items
<!-- BEGIN GENERATED: coverage-elite -->
- Fields (24, lock icon instead of the value): `quote.etf.snapshot:etf_fund_family`, `quote.etf.snapshot:etf_index_weighting`, `quote.etf.snapshot:etf_active_passive`, `quote.etf.snapshot:etf_inverse_leveraged`, `quote.etf.snapshot:etf_type`, `quote.etf.snapshot:etf_bond_type`, `quote.etf.snapshot:etf_average_maturity`, `quote.etf.snapshot:etf_commodity_type`, `quote.etf.snapshot:etf_quant_type`, `quote.etf.snapshot:etf_esg_type`, `quote.etf.snapshot:etf_dividend_type`, `quote.etf.snapshot:etf_structure_type`, `quote.etf.snapshot:etf_growth_value`, `quote.etf.snapshot:etf_market_cap_focus`, `quote.etf.snapshot:etf_sector_theme`, `quote.etf.snapshot:etf_region`, `quote.etf.snapshot:etf_return_10y`, `quote.etf.snapshot:etf_return_si`, `quote.etf.snapshot:etf_flows_pct_1y`, `quote.etf.snapshot:etf_flows_pct_3y`, `quote.etf.snapshot:etf_flows_pct_5y`, `quote.etf.snapshot:trades`, `quote.etf.snapshot:etf_nav_per_share`, `quote.overview.snapshot:trades`
- Screener filters without any free option (22): `sh_trades`, `ah_close`, `ah_change`, `etf_etftype`, `etf_sectortheme`, `etf_region`, `etf_bondtype`, `etf_bondmaturity`, `etf_quanttype`, `etf_commoditytype`, `etf_esgtype`, `etf_dividendtype`, `etf_structuretype`, `etf_active`, `etf_inverse`, `etf_growthvalue`, `etf_mktcap`, `etf_developed`, `etf_currency`, `etf_indexweight`, `etf_nav`, `etf_aum`
- Elite-only option placeholders: 26; every filter's custom range ("Custom (Elite only)").
- Screener: Stats view (Elite dialog), export (empty data for free users), more than 20 rows per page.
- Quote: statement periods beyond the 3 most recent, Compare tab (`ty=p`), interactive charts (`/charts`).
- Page `quote.compare` (elite_only): Free users are redirected to `/elite?utm_campaign=stock-compare-perf` (Phase 3 capture).
- Page `news.media_sources` (login_required): Linked from the News page; redirects free users to `/login` ("Log in to Finviz"). Source names are printed free in every news row (`news_source`, `news.market`).
- Page `calendar.export` (elite_only): `/export/calendar/economic?dateFrom=` redirects free users to `/elite?utm_campaign=calendar-export` (Phase 3).
- Page `portfolio` (login_required): Redirects to `/register?poster=portfolio`; `/save_to_portfolio?t=` is account-bound as well.
- Page `charts` (elite_only): `/charts?t=MSFT` redirects free users to `/elite` (Phase 3).
- Page `api_and_exports` (elite_only): Free users are redirected to `/elite?utm_campaign=api-and-exports` (Phase 3). Relevant for later phases.
- Page `alerts` (elite_only): No free URL found; the pricing table lists stock, price, screener, portfolio and calendar alerts as not included for free users.
- Page `backtests` (elite_only): No link to backtests in any captured page (navigation, footer, pricing table); recorded as not found.
<!-- END GENERATED: coverage-elite -->

## 5. Blocked pages
No CAPTCHA, 403 or 429 was met during the whole mapping (`logs/requests.log`). Pages that are closed to
free users answer with a redirect, not a block: Compare tab, `/charts`, `/api-and-exports` and calendar
exports → `/elite`; `/portfolio` → `/register`; `/media_sources` → `/login`. The screener export returns
an empty data list. `logo.finviz.com` answers 404 for tickers without a logo (static image, expected).

## 6. Unverified and inferred items
<!-- BEGIN GENERATED: coverage-unverified -->
- Fields with `status: unverified` (14): `calendar.earnings:cal_eps_surprise` (Empty ("—") in the sample (reports not yet out); format not observed); `calendar.earnings:cal_gaap_eps_surprise` (Empty in the sample; format not observed); `calendar.earnings:cal_revenue_surprise` (Empty in the sample; format not observed); `calendar.earnings:cal_1day_change` (Empty in the sample (future reports); exact window not stated); `calendar.economic:econ_alert` (Not clicked during mapping; whether it requires login is not verified); `insider.manager_detail.top_changes:f13_change_type` (Only "Share" observed; other values not seen); `insider.manager_detail.top_changes:f13_change_value` (Example "+86.15B"; whether this is shares or dollars is not stated in the table); `quote.etf.snapshot:trades` (Finviz tooltip is just "Trades"; meaning not verifiable without Elite; free use…); `quote.financials.price_reaction:pr_rsi` (Caption "RSI 50 SPY %"; which day the RSI refers to is not stated on the page); `quote.financials.price_reaction:pr_plus_1w_stock_pct` (Basis not stated on the page); `quote.financials.price_reaction:pr_minus_1w_stock_pct` (Basis not stated on the page); `quote.financials.price_reaction:pr_plus_1w_spy_pct` (Same windows as the stock % row); `quote.financials.price_reaction:pr_minus_1w_spy_pct` (Same windows as the stock % row); `quote.overview.snapshot:trades` (Finviz tooltip is just "Trades"; meaning not verifiable without Elite; free use…)
- Filter `applies_to` inferred (7): `sh_trades`, `theme`, `subtheme`, `ta_highlow20d`, `ta_pattern`, `ah_close`, `ah_change`
- Option semantics by basis: inferred 133, label 1376, label+code 263, label_typo_verified 2; unparsed: `sh_price_add_tad_0_close::close:d`
- Label/code anomalies reported by the parser: sh_opt_restricted: same code for 'Short Sale Restricted (Elite only)' and 'Halted (Elite only)'; sh_insidertrans_veryneg: label 'Very Negative (<20%)' corrected by an owner-verified override (< -20%); sh_insttrans_veryneg: label 'Very Negative (<20%)' corrected by an owner-verified override (< -20%)
- Filter validation not `changed` (0): none
- URL parameters with unconfirmed meaning: quote `ta=1`, `b=1|2`; groups `st=d1`; futures/forex `p=i5` (likely Elite); see `url-grammar.md`.
<!-- END GENERATED: coverage-unverified -->

## Pending usage decisions (kullanım kararı bekleyenler) — `free_visual`
Data shown to free users only visually (chart / heat map; % labels on tiles, details on hover).
Availability in catalog and docs: **`free_visual`** (owner decision 2026-10-05). Fixtures keep these
values masked. **Usage status: `deferred`** (owner decision 2026-10-05, after Phase 7): not used for now;
the decision to read them as numbers will be taken later.

| Visual element | Where (URL) | What it shows | Data source (masked in fixtures) | Numbers visible as text? | Numeric alternative already free |
|---|---|---|---|---|---|
| Price chart | quote pages `/stock?t=` (Daily/Weekly/Monthly links) | OHLC candles + volume (~1–2 years daily), earnings/dividend/rating markers, TA patterns | inline `var data`, `/api/quote` | no (canvas) | snapshot: Price, Prev Close, 52W range, Perf Week…10Y; screener Performance view |
| Index mini charts | home `/` | intraday S&P 500 / NASDAQ / DOW (+ Russell) curves | `js-indices` | last value and change printed | futures/forex tables on home |
| Heat maps | home mini map, `/map?t=…`, `/bubbles` | % change per stock as coloured tiles; % on large tiles; hover details | `map-data`, `/api/map_perf` | partly (labels on large tiles, hover) | screener `Change` column; groups |
| Insider trading volume chart | quote Overview | monthly insider buy/sale amounts (13 months) | `insider-init-data-0` | no | insider trading table (per transaction) |
| ETF fund flows chart | ETF quote page (SPY) | daily AUM and net flows | `route-init-data-fundflows-N` | no | screener ETF filters/views (Elite-limited) |
| Futures / forex / crypto sparklines | `/futures`, `/forex`, `/crypto` | intraday price curves per tile | `*-init-data` sparkline | no | tile last/change/high/low (text) |
| Target Price and Recommendations chart, Analyst Consensus | quote Forecast `ty=fc` | price-target range and buy/hold/sell counts over time | `recommendationsData` | partly | snapshot Target Price, Recom; analyst ratings table |
| Estimate Revisions chart | quote Earnings `ty=ea` | EPS estimate vs close price for the selected period (~14 months) | `earningsRevisionsData` | no (the "Latest Revisions" box next to it is text → `free`) | Latest Revisions box; estimate tables |
| Groups charts | `/groups` v=210/310/410/510 | performance bars, spectrum, charts, maps per group | inline `FinvizInitGroupsPerformance` | bar labels printed → kept where printed | groups table views (v=110–160) |
| Screener chart/map views, ticker hover chart | `/screener?v=211`, `v=711`, ticker hover | chart images / map tiles per result | images | no | other screener views |

## Notes for later phases
(Observations that matter for the future system; out of scope now, recorded so they are not lost.)

1. **Plain HTTP works (2026-10-05).** Every page type and the two internal JSON endpoints tested
   (`/api/statement`, `/api/options/{T}`) answered a single plain `httpx` GET (desktop User-Agent,
   no cookies) with 200 and no challenge. Cloudflare is in front (`cf-ray`, `cf-cache-status: DYNAMIC`).
   Rate limits were not probed and must not be assumed.
2. **Much of the data is embedded JSON, not table markup.** Quote sub-tabs (Short Interest, Earnings,
   Revenue, Dividends, Forecast, Options, Filings), calendars, 13F/N-PORT lists and futures/forex/crypto
   ship their data in `<script type="application/json" id="route-init-data">` (or `*-init-data`). A
   future fetcher could read that JSON from the raw HTML instead of rendering JavaScript — but only the
   parts the free UI actually displays are usable (owner rule).
3. **Embedded JSON and endpoints contain more than the UI shows.** Statements return 9 annual / 12
   quarterly periods while the free UI shows values for 3; the Earnings page JSON holds 111 quarters,
   22 years and 8,827 estimate revisions for MSFT. Under the owner rule this extra data does not exist
   for us; extraction must read values only from UI-visible cells/ranges.
4. **Hidden data is masked in fixtures.** Since 2026-10-05 every UI-hidden value in fixtures and saved
   API bodies is `__ELITE_MASKED__` (structure kept; `docs/finviz/masking-rules.md`). A future
   fetcher must apply the same visible-range rules: the server sends more than the free UI shows.
5. **UI settings are stored in cookies** (`/api/set_cookie?cookie=quoteStatementsTableSettings|earningsSettings`).
   Any automated browser session must start from a clean context or it may capture a non-default view.
6. **Open pages poll Finviz** (quote chart, news, why-moving every few minutes). Automated sessions
   should close pages right after capture.
7. **Snapshot table is on every quote tab** (168 cells in the raw HTML of all MSFT tabs), so any quote
   sub-page also yields the full snapshot.
8. **Unit changes with magnitude**: fundamental bar charts label sales as "Sales ($bln)" for MSFT and
   "Sales ($mln)" for TDUP.
9. **News-source reliability (owner interest):** `/media_sources` requires login (redirects to `/login`),
   so the source catalogue is not available to free users. Free alternative: every news row shows its
   source name (and the news page can be viewed by source, `/news?v=2`).
10. **Exports return empty data for free users:** `/api/v1/screener-export-csv` answers 200 with
   `{"status":"success","data":[]}`; other export URLs redirect to `/elite`.
11. **The browser 'load' event is not a usable readiness signal on Finviz** (it often does not fire
   within 30 s because of ad/analytics scripts); wait for the section's key element instead.

## Owner decisions on the open questions (2026-10-05, after Phase 7)
1. **free_visual data** (table above): not used for now; marked **`deferred`** — the decision will be
   taken later. They stay masked in fixtures and `free_visual` in catalog and docs.
2. **Inferred option meanings** (133 options, `basis: inferred` in `filters.json`, e.g. "Up 5%" read as
   ≥ 5 %): **accepted**; they stay marked `inferred`.
3. **Description review**: done by the owner (2026-10-06); corrections applied (Short Float, Price $,
   Shares Outstanding, EV/EBITDA "neden önemli"; one Gap definition for filter and column; Recom,
   Rel Volume; Earnings date note). `description_source: owner_reviewed` for the 107 filters and the keys
   of `quote_snapshot.yaml` and `screener_columns.yaml`; the other glossary files stay `ai_unreviewed`.
4. **Elite-locked labels** (23 ETF snapshot cells, "Trades", 22 Elite-only filters): **kept** in the
   catalog, marked `elite_only`.
5. **"Very Negative (<20%)"** in Insider / Institutional Transactions (owner request 2026-10-06): the
   label lacks a minus sign. Verified with two extra loads (Very Negative 206 < Negative 2343; 76 < 1814),
   so the semantics are `< -20 %` with `basis: label_typo_verified` and a note in `filters.json`.
6. **free_visual `usage_status: deferred`** is also recorded in `config/visual_elements.yaml`,
   `catalog/endpoints.json` and `catalog/screener/views.json` (Charts and Maps views).
