# Masking rules (UI-hidden data)

Owner rule (2026-10-05, permanent): **parsers and scripts must not read any data that the free UI
does not display; data outside the visible range is treated as non-existent.**

Implementation: `scripts/mapping/mask_hidden_data.py` (MASK_VERSION 4) replaces every hidden leaf
value with `"__ELITE_MASKED__"` in all fixtures (rendered_dom and raw_http) and saved API bodies
(`fixtures/finviz/api/*.json`), keeping dict keys and list lengths. It runs automatically on every
new fixture (`import_mcp_capture.py`, `http_test.py`, `capture_pages.py`). `scripts/mapping/verify_masking.py`
(Phase 6 check) must PASS; it also fails on any unmasked copy (`.playwright-mcp/`, scratchpad, files
missing from the manifest). Unmasked copies were deleted on 2026-10-05 and the MCP browser cache,
cookies and finviz.com storage were cleared.

## Method
- **Allow-list per data block.** Each JSON block (embedded `<script type="application/json">`, inline
  `var data = {...}` / `FinvizInitGroupsPerformance([...])`, or API body) is matched to a rule. A leaf
  is kept only if the rule says the free UI shows it; everything else is masked. A block without a
  rule is masked completely (reported as WARN by the verifier; none on 2026-10-05).
- **Visible ranges are measured, not assumed:** from the DOM of the same rendered page (rendered_dom
  fixture), of the rendered page with the same URL (raw_http fixture), or of the `counterpart`
  fixture recorded for an API body. No counterpart → range-dependent parts are masked.
- **Conservative:** if per-value visibility cannot be shown, the value is masked. Consequences:
  charts/maps (drawn on canvas/SVG, numbers not shown as text) are masked; raw_http fixtures fetched
  hours after their rendered counterpart lose live values that changed in between.
- Evidence came from the captured pages and from `scripts/mapping/visibility_probe.py` (share of a
  JSON key's values found in the rendered page; values are never printed).

## Rules (block → kept; everything else masked)

| Rule | Where | Kept (shown in free UI) | Masked (hidden / not shown) | Evidence |
|---|---|---|---|---|
| config.* | home settings blocks, screener presets, screener `route-init-data` | everything (UI settings, not market data) | — | contents are layout/settings |
| screener.page (v4) | the screener page's unnamed JSON block (since 2026-10-21 `/screener/stocks` and `/screener/etf`; before, a settings-only block) | settings, filters, presets; in `data/rows/i/text|numbers` the keys of the columns the page shows: on a rendered page the keys its column headers name (`data-column-id`), else on v=151 the URL's `c=` columns (via `catalog/screener/page_columns.json`), else `selectedColumns`; the ticker | every other row field (prevClose when not chosen, website, security type, order); without a rendered page, a column not yet mapped | the rendered pages of 2026-10-22 and 2026-10-23 show exactly the `c=` columns, and their headers name every one |
| quote.short_interest | `route-init-data` (ty=si) | records 0..N-1, N = data rows of the UI table (MSFT 161 = all) | records beyond N | 161 records = 161 table rows |
| quote.dividends | `route-init-data` (ty=dv) | lastClose, dividendExDate, dividendEstimate, dividendTTM; dividendsData Ticker/Exdate/Ordinary/Special (40 = 40 rows); annual Ticker/FiscalPeriod/Amount; Yield/Payout only if the value is on the page | annual `Estimate` flag; Yield/Payout values not displayed | probe: Yield 15/16, Payout 12/16 displayed |
| quote.revenue | `route-init-data` (ty=rv) | unit, fiscal_year, value | report_end_date, source_filing_url | probe 0/11 for both |
| quote.filings | `route-init-data` (ty=lf) | item description/document/filing/accessionNumber/filingDate/form/reportDate/URLs; form-category labels (combobox); page/pageSize/totalPages | `interactive`, `totalItemsCount`, `availableForms`, category `id`/`forms`, form descriptions not on the page | probe 0/30, 0/1; combobox labels seen in UI |
| quote.options / api.options_chain | `route-init-data` (ty=oc/ocv), `/api/options/{T}?expiry=` | ticker (= "Contract Name" in List view), exDate, strike, openInterest, bid, ask, lastClose, lastChange, lastVolume (= "Volume", 56/56 rows), lastTime (= "Last Trade" in the free List view, v2), iv, delta, gamma, theta, vega, rho (free Greeks view), type | averageVolume, lastSize, ivPCP, lambda (shown in no free view: Prices, Greeks, List) | column headers; Volume column = lastVolume |
| quote.earnings | `route-init-data` (ty=ea, fc) | earningsDate; earningsData records whose fiscal quarter is a column of the page's estimate table (12), keys ticker/fiscalPeriod/earningsDate/eps*/sales*; annual records only for years shown in an annual table; priceReactionData records whose report date is on the page: ticker/reportDate/fiscalPeriod/rsi and reactions price/priceDiff/spyPriceDiff; fc: targetPrice/Low/High/Analysts, lastClose | earningsData outside the 12 displayed quarters (99 of 111 for MSFT); fiscalEndDate; all earningsAnnualData in captures without an annual table; **all earningsRevisionsData (8,827)**; **all recommendationsData (98)**; reaction dates, prevPrice, chart start/end | quarter header Q1 '25…Q4 '27; probe: report dates 12/12 |
| api.statement | `/api/statement?t=&so=F&s=` bodies | Period and Period End Date for the H columns shown (8); other rows for the V value columns shown (3); currency | periods ≥ V for values (FY/quarters locked by the "Upgrade" cell); 9th annual / 9th–12th quarterly period labels | counterpart statements table: 8 headers, 3 value cells per row |
| quote.fa_charts | `fa-init-data-0` | points whose label is printed in the EPS/Sales/Shares chart box (8 of 9) | the 9th point; the series of the view (annual/quarterly) not shown in that capture | chart labels 2019–2026 |
| quote.institutional | `institutional-ownership-init-data-0` | records whose holder name is on the page (Managers list; Funds list only in the Funds state) | the other list | toggle is client-side |
| quote.insider_chart | `insider-init-data-0` | month `date` | buy/sale aggregates and counts (chart bars only) | visual element |
| why_moving | `why-stock-moving-init-data(-0)` | ticker, headline, dateTime | id, summary, source, sentiment, catalyst, instrument, bulletPointsList, ratings | probe: summary/source not on page |
| chart.inline / api.quote_chart | `var data = {...}` on quote pages, `/api/quote` bodies | version, ticker, timeframe, instrument, flags | OHLCV arrays (MSFT 521 bars), last*/after* scalars, chartEvents, patterns | canvas chart; visible window not measurable |
| home.js_indices | `js-indices` | ticker, timeframe, version; lastClose/perfDayPct/perfDayUsd if printed | OHLCV arrays and other scalars | canvas mini charts |
| home.map_data / api.map_perf / api.maps_counts | heatmap data | type/subtype/version; counts only if printed | every node value (tile colours/labels on canvas) | canvas |
| tiles | futures/forex/crypto `*-init-data` | label, ticker; last/change/changeUsd/high/low if printed | prevClose, sparkline (300 points), sparklineDateChanges | tile text |
| calendar.dividends / calendar.earnings | `route-init-data` | items whose ticker is a cell of the page table: ticker/company/exdate/ordinary/special/yield/boxover (dividends); page/pageSize/totalPages | other days' items (JSON holds 50, UI shows the selected day), totalItemsCount | table rows |
| calendar.economic | `route-init-data` | entries whose event name is on the page: date/event/reference/actual/forecast/previous/importance | calendarId, category, referenceDate, teforecast, isHigherPositive, hasNoDetail, alert, allDay, nonEmptinessScore | 65 entries = rows |
| calendar.season_preview | `route-init-data` | entries whose ticker is linked on the page (135 of 171): date/ticker/company/boxover | collapsed entries, estimates, prices, totalsPerDay, totalCount | ticker links |
| insider.lists | managers/funds `route-init-data` | items whose filer/series name is on the page: name, slug; top investment ticker/% /value and latest summary date/value only if printed | other summary metrics (counts, turnover, holding time …), other fields | card text |
| groups.performance | inline `FinvizInitGroupsPerformance([...])` | ticker, label, group, screenerUrl; perf values only if printed | perf values not printed | chart labels |
| etf.fundflows | `route-init-data-fundflows-N` (ETF quote page) | — | all (773 daily date/aum/flow records drawn as a chart) | canvas chart |
| news.article_content | `news-content-init-data` | newsUrl if printed/linked | rest | — |
| futures.performance | `futures-perf-init-data` | ticker, label, group; last/perf values only if printed | values not printed | — |
| config.ticker_flag | `ticker-flag-init-data` | everything (empty settings block) | — | — |
| api.news_quote | `/api/news/quote/{T}` | html fragment (same rows as the news table) | timestamp | — |
| api.options_expiries | `/api/options/{T}/expiries` | all (= expiry combobox) | — | combobox |

## Masked ≠ elite_only: availability classes used in catalog and docs (owner decision 2026-10-05)
Masking in fixtures is conservative. In the catalog and the documents, masked data is classified as:
- `elite_only` — the free UI locks it (statement values beyond the 3 visible periods, chart
  Intraday, Compare tab, exports, `/charts`, API/exports page, custom filter ranges, …).
- **`free_visual`** — shown to free users only visually: drawn in a chart or heat map, with % labels
  on map tiles and details on hover. Reading it as numbers needs a separate decision (listed in
  `coverage-report.md` → "Pending usage decisions"). Fixtures keep it masked.
  Blocks: price chart (`var data` / `/api/quote`), home index mini charts (`js-indices`), heat maps
  (`map-data`, `/api/map_perf`, bubbles), insider volume chart (`insider-init-data-0`), ETF fund flows
  (`route-init-data-fundflows-N`), futures/forex/crypto sparklines, Forecast "Target Price and
  Recommendations" chart (`recommendationsData`), Earnings "Estimate Revisions" chart
  (`earningsRevisionsData` for the selected period).
- `free` — shown as text; values are read from the DOM (e.g. "Latest Revisions" on the Earnings page
  are printed as text although their JSON source is masked).
- not usable (no availability; the field is not catalogued) — JSON fields never shown in any form
  (e.g. options `ivPCP`, `lambda`, `averageVolume`, `lastSize`; why-moving `summary`; filings
  `interactive`), and records outside the range the free UI can show.

## Not masked because not hidden
- DOM content: locked statement periods are not in the DOM at all (one "Upgrade" cell replaces them;
  verifier checks ≤ 3 value cells per row). Analyst-rating rows with class `hidden` are revealed by
  the free "Show Previous Ratings" link, so they are visible data.
- Hover pop-up data (`data-boxover-*` attributes) is shown on hover to free users.

## Version history
- v1 (2026-10-05): initial rules; all fixtures up to Phase 2.
- v2 (2026-10-05, Phase 3): the free options List view shows "Last Trade" → `lastTime` is kept from v2 on.
  Fixtures masked under v1 keep `lastTime` masked (masking is irreversible; over-masking is allowed).
  Rules added for 4 blocks first seen in Phase 3 (they had been fully masked by default).
- v3 (2026-10-22): the screener page's new JSON block holds the result rows; rule `screener.page` keeps only the
  shown columns (it replaces `config.screener_settings`, which kept the whole block).
- v4 (2026-10-23): on a rendered screener page, `screener.page` keeps the row keys its own column headers name, so the
  wide column capture keeps every shown column before it is mapped. Fixtures masked under v3 keep what v3 masked.

## Open points
- Annual earnings records are masked wherever no annual table was captured.
