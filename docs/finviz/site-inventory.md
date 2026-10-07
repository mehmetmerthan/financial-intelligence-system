# Finviz site inventory

Capture date: 2026-10-05 (local, UTC+3; Finviz header showed "Sun OCT 04, 5:45 PM ET, Markets Closed").
Source: Playwright MCP exploration (Phase 1: 29 page loads; Phase 1 verification: 10 more). Every URL/parameter below was observed
in a captured page (link `href`, `<select>` option value, redirect chain or address bar), unless the
notes say **unverified**.

Legend
- **priority**: P1 map in depth · P2 map in depth if budget allows · P3 shallow (one paragraph + URL)
- **availability**: `free` · `elite_only` · `login_required` · `mixed` (free page with locked parts)
- **fixture**: ✔ (n) = n rendered_dom fixtures (incl. JS states) in `fixtures/finviz/<section_id>/` after Phase 3 (2026-10-05); — = not captured (P3 listed only, or no URL)

## Global navigation (observed on every page)

| Area | Label | href |
|---|---|---|
| Top bar | Home | `/` |
| Top bar | Screener | `/screener` |
| Top bar | Maps | `/map` |
| Top bar | Charts | `javascript:window.openEliteFeaturesDialog?.('multi-charts', event)` (Elite dialog, no URL) |
| Top bar | News | `/news` |
| Top bar | Groups | `/groups` |
| Top bar | Insider | `/insidertrading` |
| Top bar | Futures | `/futures` |
| Top bar | Forex | `/forex` |
| Top bar | Crypto | `/crypto` |
| Top bar | Portfolio | `/portfolio` |
| Top bar | Calendar | `/calendar/earnings/season-preview` |
| Top bar | Pricing | `/elite` |
| Top bar | Help | `/knowledge-base` |
| Header | Login / Sign up free | `/login`, `/register` |
| Header | Search box | "Search ticker, company or profile" (input, no URL) |
| Footer | Affiliate, Advertise, API and Exports, Careers, Contact, Blog, Help, Privacy, Follow us on X | `/affiliate`, `/advertise`, `/api-and-exports`, `/careers`, `/contact`, `/blog`, `/knowledge-base`, `/privacy`, `https://x.com/finviz_com` |
| Footer | Export All Screener Data (CSV) | `/api/v1/screener-export-csv` |

No dropdown submenus appear on hover for a logged-out user. Verified twice (Phase 1 link diff; then a
visible-element diff with 900 ms and 2.5 s waits, `aria-expanded` check and per-item screenshots in
`fixtures/finviz/navigation/`, plus a positive control that does detect the screener ticker-preview
popup). Details: `phase1-verification.md` §2.
Footer text: "Stock quotes delayed by 1 minute. Futures and options delayed by 15 minutes."

## Inventory

| section_id | name | URL pattern | parent | priority | availability | fixture | notes |
|---|---|---|---|---|---|---|---|
| `home` | Home page | `/` | — | P1 | free | ✔ (1) | Blocks: market brief, S&P 500/NASDAQ/DOW intraday charts, breadth bars (Advancing/Declining, New High/Low, SMA50, SMA200, bull/bear sentiment), signal table (Top Gainers … Insider Selling), S&P 500 1-day mini heatmap, pattern signals table, Headlines, Major News, Recent Quotes, economic releases, Earnings Release, Latest/Top Insider Trading, Futures, Forex & Bonds. XHR: `/api/market_sentiment`, `/api/indices_data`, `/api/map_perf?t=sec&st=d1`, `/api/stocks-why-moving/$MARKET`, `/request_quote_full?t=` |
| `screener` | Stock screener (shell) | `/screener?v=<view>&f=<filters>&ft=<tab>&o=<order>&s=<signal>&t=<tickers>&r=<row>` | — | P1 | mixed | ✔ | 20 rows/page (`r=1,21,41…`); total text `#1 / 11702 Total` in `#screener-total`; filters combine with commas (`f=cap_microunder,sh_price_o1`, verified via UI) |
| `screener.filters` | Screener filters (tabs Descriptive = no `ft`, Fundamental `ft=2`, Technical `ft=3`, All `ft=4`, ETF `ft=5`, News `ft=6`) | `/screener?v=111[&ft=<n>]` | screener | P1 | mixed | ✔ (5) | **107 filters** in total: Descriptive 22, Fundamental 37, Technical 20, News 1, ETF 27 (no overlap). The All tab shows 89 of them (5,607 `<option>` elements incl. 87 "Any" and 95 Elite-only labels; 5,425 regular codes); the other 18 are ETF-tab-only, disabled, "Elite only". Every filter's custom range is "Custom (Elite only)". Fully Elite-only filters: 22. `ft=1` not observed (unverified). See `phase1-verification.md` |
| `screener.signals` | Screener signals | `s=<code>` (e.g. `s=ta_topgainers`, `s=n_majornews`) | screener | P1 | free | ✔ | 34 options in `#signalSelect` (incl. "None") |
| `screener.sort` | Screener sort options | `o=<code>` / `o=-<code>` | screener | P1 | free | ✔ | 133 options in `#orderSelect`; descending = `-` prefix (`#orderDirSelect`) |
| `screener.views` | Screener views | `v=111` Overview, `121` Valuation, `161` Financial, `131` Ownership, `141` Performance, `171` Technical, `181` ETF, `191` ETF Perf, `151` Custom, `211` Charts, `411` Tickers, `311` Basic, `351` TA, `321` News, `341` Snapshot, `711` Maps; also seen `v=110` ("Filters" button), `v=340`, `v=320` (links) | screener | P1 | mixed | ✔ (22) | Capture each view with `t=MSFT,TDUP,SPY` |
| `screener.custom_columns` | Custom view column list | `v=151&c=<ids>` | screener.views | P1 | free (unverified) | ✔ (1) | Column picker IDs to be extracted from the `v=151` capture; `c=` parameter **unverified** |
| `screener.export_csv` | Screener export | `/api/v1/screener-export-csv` | screener | P3 | elite_only | ✔ (1) | Footer link. Phase 3 (owner request): no redirect; a free user gets `{"status":"success","data":[]}` (HTTP 200, no rows) → export is not available to free users. |
| `quote` | Stock quote page (shell) | `/stock?t=<TICKER>&p=d[&ty=<tab>]` | — | P1 | mixed | ✔ | `/quote.ashx?t=MSFT` → redirect → `/quote?t=MSFT` → redirect → `/stock?t=MSFT` (redirect status codes not recorded yet; Phase 2), client then shows `&p=d`. Chart period `p=d\|w\|m` (Daily/Weekly/Monthly links); `ta=1` appears in tab links |
| `quote.overview` | Quote — Overview tab | `/stock?t=<T>&p=d` | quote | P1 | mixed | ✔ (22) | Blocks: header (price, after-hours), "why moving" line, price chart (canvas), snapshot table, EPS/Sales/Shares bar charts (Annual/Quarterly), analyst ratings (+ "Show Previous Ratings"), news, company description, institutional ownership (Managers/Funds), mini financial statements (Income Statement / Balance Sheet / Cash Flow), insider trading volume chart, insider trading table, Peers / Held by links. XHR: `/api/quote?...` (chart), `/api/statement?t=MSFT&so=F&s=IA`, `/api/news/quote/MSFT`, `/api/stocks-why-moving/MSFT` |
| `quote.short_interest` | Quote — Short Interest tab | `&ty=si` | quote | P1 | free | ✔ (3) | Table 162 rows: Settlement Date, Short Interest, Shares Float, Avg. Daily Volume, Short Float, Short Ratio |
| `quote.financials` | Quote — Financials tab → Earnings sub-page | `&ty=ea` | quote | P1 | mixed | ✔ (3) | Sub-nav: Dividends `ty=dv`, Earnings `ty=ea`, Revenue `ty=rv`, Forecast `ty=fc`. EPS/Sales estimate tables (Q1'25…Q4'27), earnings reaction table (38 rows: Report Date, -3…+3 days, ±1 week), statements (Income Statement / Balance Sheet / Cash Flow; Annual/Quarterly), toggles EPS/GAAP EPS, YoY/QoQ growth. Free = 3 years of statements (pricing table) |
| `quote.financials.statements` | Financial statements (JS) | XHR `/api/statement?t=<T>&so=F&s=<code>` | quote.financials | P1 | mixed | — | Statement × period switched by JS; `s=IA` observed (others to be recorded in Phase 2) |
| `quote.revenue` | Quote — Revenue breakdown | `&ty=rv` | quote.financials | P1 | free | ✔ (3) | Tables by segment (15 rows), geography (3), product (4); 2016–2026; toggles YoY/Share % |
| `quote.dividends` | Quote — Dividends | `&ty=dv` | quote.financials | P1 | free | ✔ (3) | Dividends per share FY 2015–2030 (estimates), ex-date history (40 rows: Ex-date, Amount, Special) |
| `quote.forecast` | Quote — Forecast / target price | `&ty=fc` | quote.financials | P1 | free | ✔ (3) | EPS / GAAP EPS / Revenue estimate tables (quarterly) |
| `quote.options` | Quote — Options tab | `&ty=oc&e=<YYYY-MM-DD>[&ov=chain_date\|list_date\|plot\|chain_strike&s=<strike>]` | quote | P1 | free | ✔ (6) | Calls \| Strike \| Puts layout, 58 rows; expiry combobox (25 dates for MSFT); XHR `/api/options/MSFT/expiries`, `/api/options/MSFT?expiry=2026-10-05`; export link `/export/options?t=&e=&s=` |
| `quote.options_volatility` | Quote — Options Volatility & Greeks | `&ty=ocv&e=<date>` | quote.options | P1 | free | ✔ (1) | Link "Volatility & Greeks" Free (Phase 2: IV/Delta/Gamma/Theta/Vega/Rho visible). |
| `quote.filings` | Quote — Latest Filings tab | `&ty=lf[&page=<n>]` | quote | P1 | free | ✔ (3) | 30 rows/page (pages 0–63 for MSFT): Filing Date, Report Date, Form, Description, Filing/Document links to sec.gov. Form-category combobox with 11 options. Export link `/export/latest-filings?t=` |
| `quote.compare` | Quote — Compare tab | `&ty=p` | quote | P1 | elite_only | ✔ (redirect) | Free users are redirected to `/elite?utm_campaign=stock-compare-perf` |
| `quote.chart_variant` | Quote with `ty=c` | `/stock?t=<T>&ty=c&p=d&b=1` | quote | P2 | free | ✔ (1) | Seen in screener Charts-view links; meaning unverified `ty=c&b=1` renders the normal Overview page (title "Stock Price and Quote"; Phase 3). |
| `quote.etf` | ETF quote page differences (SPY) | `/stock?t=SPY&p=d` | quote | P2 | unverified | ✔ (2) | |
| `news.market` | News — Market News (by time) | `/news` | — | P1 | free | ✔ (1) | Two tables: News (90 rows), Blogs (90 rows); static HTML |
| `news.by_source` | News — view by source | `/news?v=2` | news.market | P1 | free | ✔ (1) | |
| `news.stocks` | News — Stocks News | `/news?v=3` | news.market | P1 | free | ✔ (1) | |
| `news.etf` | News — ETF News | `/news?v=4` | news.market | P1 | free | ✔ (1) | |
| `news.crypto` | News — Crypto News | `/news?v=5` | news.market | P1 | free | ✔ (1) | |
| `news.market_pulse` | News — Market Pulse | `/news?v=6` | news.market | P1 | free | ✔ (1) | |
| `news.article` | Finviz-hosted article | `/news/<id>/<slug>` | news | P1 | free (unverified) | ✔ (1) | Linked from quote news (e.g. `/news/398358/...`) |
| `news.media_sources` | Media sources | `/media_sources` | news | P3 (owner: important later for news-source reliability) | login_required | ✔ (1) | Linked from the News page. Phase 3: redirects free users to `/login` ("Log in to Finviz"). Source names are shown free in every news row. |
| `insider.latest` | Insider trading (Form 4) | `/insidertrading?tc=<7\|1\|2>&or=<-10\|10>&tv=<min $>&o=<order>` | — | P1 | free | ✔ (3) | Table 200 rows: Ticker, Owner, Relationship, Date, Transaction, Cost, #Shares, Value ($), #Shares Total, SEC Form 4. Presets: Latest (`tc=7`), Top Insider (`or=-10&tv=100000&tc=7&o=-transactionValue`), Top 10% Owner (`or=10&tv=1000000…`); select All/Buy/Sale = `tc=7/1/2` |
| `insider.person` | Insider (owner) detail | `/insidertrading?oc=<owner id>&tc=7` | insider.latest | P1 | free (unverified) | ✔ (1) | |
| `insider.managers` | 13F managers list | `/insidertrading/managers?sort=most_popular\|-most_popular&page=<n>` | insider | P1 | free | ✔ (1) | Card list (no table), quarterly sparkline |
| `insider.manager_detail` | 13F manager detail | `/insidertrading/managers/<slug>-<id>` | insider.managers | P1 | unverified | ✔ (1) | |
| `insider.funds` | N-PORT funds list | `/insidertrading/funds?sort=…&page=<n>` | insider | P1 | free | ✔ (1) | Card list |
| `insider.fund_detail` | N-PORT fund detail | `/insidertrading/funds/<slug>-S<id>` | insider.funds | P1 | unverified | ✔ (1) | |
| `groups` | Groups (sector/industry/country/cap aggregates) | `/groups?g=<sector\|industry\|country\|capitalization>[&sg=<sector>]&v=<view>&o=<order>&st=d1` | — | P1 | free | ✔ (12) | Views: 110 Overview, 120 Valuation, 160 Financial, 140 Performance, 150 Custom, 210 Performance Chart (default), 310 Spectrum, 410 Charts, 510 Maps. 15 group options, 42 order options |
| `calendar.earnings_season_preview` | Earnings season preview | `/calendar/earnings/season-preview?dateFrom=<date>` | calendar | P1 | free | ✔ (1) | Toggles Alphabetically/By Market Cap, Tiles/List |
| `calendar.earnings` | Earnings calendar | `/calendar/earnings?dateFrom=<YYYY-MM-DD>` | calendar | P1 | free | ✔ (3) | Week links (Last/This/Next week, +3 weeks), day links; 2026-10-05 showed "No results match your selected date." |
| `calendar.dividends` | Dividends calendar | `/calendar/dividends?dateFrom=<date>&page=<n>` | calendar | P1 | free | ✔ (1) | Table: Ticker, Company, Ex-Date, Amount, Special, Dividend Est., Yield |
| `calendar.economic` | Economic calendar | `/calendar/economic?dateFrom=<date>` | calendar | P1 | free | ✔ (1) | One table per day: Release, Impact, For, Actual, Expected, Prior, Alerts |
| `calendar.export` | Calendar export | `/export/calendar/<dividends\|economic>?dateFrom=` | calendar | P3 | elite_only | ✔ (1) | `/export/calendar/economic?dateFrom=` redirects free users to `/elite?utm_campaign=calendar-export` (Phase 3). |
| `maps` | Heat maps | `/map?t=<sec\|sec_dji\|sec_ndx\|sec_rut\|sec_all\|cap\|geo\|etf\|crypto\|futures\|themes>&st=<metric>[&view=matrix]` | — | P2 | mixed | ✔ (2) | Canvas (default S&P 500); 65 colour metrics in menu; XHR `/api/maps/counts`, `/api/map_perf?t=sec&st=d1` (home). Intraday maps Elite (pricing table) |
| `maps.bubbles` | Bubble map | `/bubbles?idx=sp500` | maps | P2 | unverified | ✔ (1) | |
| `futures` | Futures prices | `/futures?p=<NO\|i5\|h\|d\|d1\|w\|m>[&t=<contract>]` | market_overview | P2 | free | ✔ (2) | Tiles with mini charts; contracts e.g. ES, NQ, YM, ER2, CL, NG … |
| `futures.performance` / `.charts` / `.maps` | Futures sub-pages | `/futures_performance`, `/futures_charts`, `/futures_maps` | futures | P2 | unverified | ✔ (1) | |
| `market.index` | Index page | `/index/<SPX\|COMP\|DJI>` | market_overview | P2 | free | ✔ (1) | Linked from home charts; captured once (`/index/SPX`) |
| `forex` | Forex | `/forex?p=<i5\|h\|d\|w\|m>` | — | P3 | free | ✔ (1) | 10 pairs incl. BTC/USD |
| `crypto` | Crypto | `/crypto?p=…[&t=<pair>]`, `/crypto_performance`, `/crypto_charts`, `/crypto_maps` | — | P3 | free | ✔ (1) | 20+ coins |
| `portfolio` | Portfolio | `/portfolio` | — | P3 | login_required | ✔ (1) | Redirects to `/register?poster=portfolio`; `/save_to_portfolio?t=` also account-bound |
| `charts` | Interactive charts | `/charts?t=<T>&p=<i30\|d>&r=range_<MM-DD-YYYY>x<MM-DD-YYYY>&l=1h1v` | — | P3 | elite_only | ✔ (1) | `/charts?t=MSFT` redirects free users to `/elite` (Phase 3). Links on the Earnings sub-page |
| `pricing` | Pricing / Elite | `/elite`, `/subscription` | — | P3 | free | ✔ (1) | Free vs Elite comparison table (34 rows) |
| `account` | Login / register | `/login`, `/register[?poster=…]`, `/register-email` | — | P3 | free | — | No login will be performed |
| `help` | Help / knowledge base | `/knowledge-base`, `/help/guided-tour` | — | P3 | free | ✔ (1) | |
| `api_and_exports` | API and Exports info page | `/api-and-exports` | — | P3 | elite_only | ✔ (1) | Relevant for later phases Free users are redirected to `/elite?utm_campaign=api-and-exports` (Phase 3). |
| `corporate` | Corporate/static pages | `/affiliate`, `/advertise`, `/careers`, `/contact`, `/blog[/…]`, `/privacy` | — | P3 | free | — | Not data pages; listed only |
| `alerts` | Alerts | — | — | P3 | elite_only | — | No free URL found; pricing table: "Stock, price, screener, portfolio & calendar alerts: Not Included" for free |
| `backtests` | Backtests | — | — | P3 | not found | — | No link to backtests found in any captured page (navigation, footer, pricing table) |

## Documentation map
Where each inventory item is documented (generated by `scripts/mapping/build_docs.py` from `config/section_docs.yaml`; Phase 6 checks that every item appears).

<!-- BEGIN GENERATED: doc-map -->
| section_id | Documented in |
|---|---|
| `home` | `sections/home.md` |
| `screener` | `sections/screener.md` |
| `screener.filters` | `screener/filters.md` |
| `screener.signals` | `screener/signals.md` |
| `screener.sort` | `screener/signals.md` |
| `screener.views` | `screener/views-and-columns.md` |
| `screener.custom_columns` | `screener/views-and-columns.md` |
| `screener.export_csv` | `sections/screener.md` |
| `quote` | `sections/quote.overview.md` |
| `quote.overview` | `sections/quote.overview.md` |
| `quote.short_interest` | `sections/quote.short_interest.md` |
| `quote.financials` | `sections/quote.financials.md` |
| `quote.financials.statements` | `sections/quote.financials.md` |
| `quote.revenue` | `sections/quote.revenue.md` |
| `quote.dividends` | `sections/quote.dividends.md` |
| `quote.forecast` | `sections/quote.forecast.md` |
| `quote.options` | `sections/quote.options.md` |
| `quote.options_volatility` | `sections/quote.options.md` |
| `quote.filings` | `sections/quote.filings.md` |
| `quote.compare` | `sections/other-pages.md` (elite_only) |
| `quote.chart_variant` | `sections/quote.overview.md` |
| `quote.etf` | `sections/quote.etf.md` |
| `news.market` | `sections/news.market.md` |
| `news.by_source` | `sections/news.market.md` |
| `news.stocks` | `sections/news.market.md` |
| `news.etf` | `sections/news.market.md` |
| `news.crypto` | `sections/news.market.md` |
| `news.market_pulse` | `sections/news.market.md` |
| `news.article` | `sections/news.market.md` |
| `news.media_sources` | `sections/other-pages.md` (login_required) |
| `insider.latest` | `sections/insider.latest.md` |
| `insider.person` | `sections/insider.latest.md` |
| `insider.managers` | `sections/insider.managers.md` |
| `insider.manager_detail` | `sections/insider.manager_detail.md` |
| `insider.funds` | `sections/insider.funds.md` |
| `insider.fund_detail` | `sections/insider.funds.md` |
| `groups` | `sections/groups.md` |
| `calendar.earnings_season_preview` | `sections/calendar.earnings_season_preview.md` |
| `calendar.earnings` | `sections/calendar.earnings.md` |
| `calendar.dividends` | `sections/calendar.dividends.md` |
| `calendar.economic` | `sections/calendar.economic.md` |
| `calendar.export` | `sections/other-pages.md` (elite_only) |
| `maps` | `sections/maps.md` |
| `maps.bubbles` | `sections/maps.md` |
| `futures` | `sections/futures.md` |
| `futures.performance` | `sections/futures.md` |
| `market.index` | `sections/other-pages.md` (free) |
| `forex` | `sections/forex.md` |
| `crypto` | `sections/crypto.md` |
| `portfolio` | `sections/other-pages.md` (login_required) |
| `charts` | `sections/other-pages.md` (elite_only) |
| `pricing` | `sections/other-pages.md` (free) |
| `account` | `sections/other-pages.md` (free) |
| `help` | `sections/other-pages.md` (free) |
| `api_and_exports` | `sections/other-pages.md` (elite_only) |
| `corporate` | `sections/other-pages.md` (free) |
| `alerts` | `sections/other-pages.md` (elite_only) |
| `backtests` | `sections/other-pages.md` (elite_only) |
<!-- END GENERATED: doc-map -->

## Sample tickers
- Large cap: `MSFT`
- Small cap: `TDUP` — chosen from screener
  `v=131&f=cap_microunder,geo_usa,ind_stocksonlyspac,news_date_prevdays7,sh_avgvol_o200,sh_opt_optionshort,sh_price_o1&o=-marketcap`
  (110 results). TDUP row: Market Cap 285.00M, Price 2.17, Avg Volume 2.40M, Short Float 20.44%,
  Short Ratio 8.87, optionable and shortable, news within 7 days.
- Nano cap (third sample, added at the owner's request): `KOSS` — market cap 36.54M (< $50M),
  not optionable (Option/Short "No / Yes"), no analyst recommendation (Recom "-", Target Price "-",
  no ratings table). Selection method and rejected candidate (CLRO) in `PROGRESS.md`.
- ETF: `SPY` (P2)

## Free vs Elite (from `/elite` comparison table, captured 2026-10-05)
Market/quote data delayed (free) vs real-time; financial statements 3 years vs 8 years; ETF data
"Limited" vs full; screener filters "Basic" vs "Advanced"; items per page 20 rows / 36 charts /
10 snapshots vs 100 / 120 / 50; auto-refresh 3 min vs 10 s; interactive charts, multi-layout charts,
peers/held-by/correlation, intraday maps, compare, alerts and export (Excel/CSV): not included for free.
