# Phase 1 verification report

Requested by the owner before Phase 2 (2026-10-05). Tables marked *(computed)* are generated from the
fixtures by `scripts/mapping/report_phase1_verification.py` (template:
`docs/finviz/phase1-verification.template.md`); re-run the script to refresh them.

Page loads used for this verification: 10 (screener tabs `ft=2,3,5,6`; nano-cap selection screen;
CLRO and KOSS quote pages; three Tickers-view screens for the analyst-coverage set difference).
The hover test needed no extra load (it ran on the `ft=2` page).

## 1. Screener filters

### 1.1 Filters per tab *(computed)*

| Tab | URL | Filters (`select[data-filter]`) | of which disabled (Elite only) | Option elements | Regular selectable options | Fixture |
|---|---|---|---|---|---|---|
| Descriptive | `(no ft)` | 22 | 1 | 848 | 803 | `fixtures/finviz/screener.views/v111_default__2026-10-05.html` |
| Fundamental | `ft=2` | 37 | 0 | 903 | 829 | `fixtures/finviz/screener.filters/fundamental_ft2__2026-10-05.html` |
| Technical | `ft=3` | 20 | 0 | 694 | 652 | `fixtures/finviz/screener.filters/technical_ft3__2026-10-05.html` |
| News | `ft=6` | 1 | 0 | 14 | 12 | `fixtures/finviz/screener.filters/news_ft6__2026-10-05.html` |
| ETF | `ft=5` | 27 | 19 | 3166 | 3129 | `fixtures/finviz/screener.filters/etf_ft5__2026-10-05.html` |
| All | `ft=4` | 89 | 2 | 5607 | 5425 | `fixtures/finviz/screener.filters/all_ft4__2026-10-05.html` |

### 1.2 Does the All tab duplicate the other tabs? Is 5,607 double-counted? *(computed)*

- Sum of filters over the five content tabs: **107**; distinct filter codes across them: **107**; filters present in more than one content tab: **0** → the five content tabs do not overlap.
- The All tab (`ft=4`) shows **89** filters. Every All-tab filter appears in exactly one content tab (yes).
- Filters on content tabs but **missing from the All tab: 18** — `etf_etftype`, `etf_sectortheme`, `etf_region`, `etf_bondtype`, `etf_bondmaturity`, `etf_quanttype`, `etf_commoditytype`, `etf_esgtype`, `etf_dividendtype`, `etf_structuretype`, `etf_active`, `etf_inverse`, `etf_growthvalue`, `etf_mktcap`, `etf_developed`, `etf_currency`, `etf_indexweight`, `etf_nav`. All are on the ETF tab, are `disabled` and have a single option labelled "Elite only".
- Option lists identical between a filter's content tab and the All tab: yes, for all 89 shared filters.
- **5,607 = option elements on the All tab only** (no tab is counted twice): 5607 = 87 "Any" + 87 "Custom (Elite only)" + 8 other "(Elite only)" options + 5425 regular selectable options.
- Other Elite-only options on the All tab: `sh_opt`: Short Sale Restricted (Elite only); `sh_opt`: Halted (Elite only); `ta_perf`: Intraday (Elite only); `ta_perf2`: Intraday (Elite only); `sh_trades`: Elite only; `etf_fundflows`: More (Elite only); `etf_return`: More (Elite only); `etf_aum`: Elite only.
- Duplicate option codes inside one filter (regular options): 0. (`sh_opt` has the value `restricted` twice, but both are Elite-only labels: "Short Sale Restricted (Elite only)", "Halted (Elite only)".)
- Complete filter universe (union of content tabs): **107 filters**, **5425 regular selectable options**; filters fully Elite-only: `sh_trades`, `ah_close`, `ah_change`, `etf_etftype`, `etf_sectortheme`, `etf_region`, `etf_bondtype`, `etf_bondmaturity`, `etf_quanttype`, `etf_commoditytype`, `etf_esgtype`, `etf_dividendtype`, `etf_structuretype`, `etf_active`, `etf_inverse`, `etf_growthvalue`, `etf_mktcap`, `etf_developed`, `etf_currency`, `etf_indexweight`, `etf_nav`, `etf_aum`.
- Unusual option: `sh_price` contains an option labelled "Custom TA" with value `add_tad_0_close::close:d` (not a plain code; meaning unverified).

**Conclusion.** The Phase 1 figure "89 filters, 5,607 options" was the All tab only. It contains no
double counting, but it **is not the full filter set**: the ETF tab has 18 more filters that the All tab
does not show (all disabled, "Elite only"). The complete set is 107 filters. 5,607 includes 87 "Any"
entries and 95 Elite-only labels, so it overstates the number of usable codes.

### 1.3 Ten filters with the most options *(computed, ranked by regular selectable options)*

| Rank | Filter code | Label | Tab | Regular options | Option elements |
|---|---|---|---|---|---|
| 1 | `etf_trackedindex` | Tracked Index | ETF | 2035 | 2037 |
| 2 | `etf_tags` | Tags | ETF | 537 | 539 |
| 3 | `etf_sponsor` | Sponsor | ETF | 437 | 439 |
| 4 | `subtheme` | Sub-theme | Descriptive | 268 | 270 |
| 5 | `ind` | Industry | Descriptive | 151 | 153 |
| 6 | `ta_perf2` | Performance 2 | Technical | 128 | 131 |
| 6 | `ta_perf` | Performance | Technical | 128 | 131 |
| 8 | `geo` | Country | Descriptive | 62 | 64 |
| 9 | `fa_epsrev` | Earnings & Revenue Surprise | Fundamental | 47 | 49 |
| 10 | `fa_netmargin` | Net Profit Margin | Fundamental | 40 | 42 |
| 10 | `fa_opermargin` | Operating Margin | Fundamental | 40 | 42 |
| 10 | `sh_price` | Price $ | Descriptive | 40 | 42 |
| 10 | `theme` | Theme | Descriptive | 40 | 42 |

13 rows shown because of a tie at rank 10 (40 regular options).

### 1.4 Options per filter — all 107 filters *(computed)*

"Option elements" counts every `<option>` (including "Any" and Elite-only labels); "Regular" are
the selectable codes a free user can put in `f=`.

| Filter code | Label | Tab | In All tab | Option elements | Regular | Elite-only labelled | Disabled |
|---|---|---|---|---|---|---|---|
| `exch` | Exchange | Descriptive | yes | 6 | 4 | 1 |  |
| `idx` | Index | Descriptive | yes | 6 | 4 | 1 |  |
| `sec` | Sector | Descriptive | yes | 13 | 11 | 1 |  |
| `ind` | Industry | Descriptive | yes | 153 | 151 | 1 |  |
| `geo` | Country | Descriptive | yes | 64 | 62 | 1 |  |
| `cap` | Market Cap. | Descriptive | yes | 16 | 14 | 1 |  |
| `fa_div` | Dividend Yield | Descriptive | yes | 16 | 14 | 1 |  |
| `sh_short` | Short Float | Descriptive | yes | 16 | 14 | 1 |  |
| `an_recom` | Analyst Recom. | Descriptive | yes | 11 | 9 | 1 |  |
| `sh_opt` | Option/Short | Descriptive | yes | 20 | 16 | 3 |  |
| `earningsdate` | Earnings Date | Descriptive | yes | 17 | 15 | 1 |  |
| `sh_avgvol` | Average Volume | Descriptive | yes | 20 | 18 | 1 |  |
| `sh_relvol` | Relative Volume | Descriptive | yes | 18 | 16 | 1 |  |
| `sh_curvol` | Current Volume | Descriptive | yes | 30 | 28 | 1 |  |
| `sh_trades` | Trades | Descriptive | yes | 1 | 0 | 1 | yes |
| `sh_price` | Price $ | Descriptive | yes | 42 | 40 | 1 |  |
| `targetprice` | Target Price | Descriptive | yes | 16 | 14 | 1 |  |
| `ipodate` | IPO Date | Descriptive | yes | 17 | 15 | 1 |  |
| `sh_outstanding` | Shares Outstanding | Descriptive | yes | 18 | 16 | 1 |  |
| `sh_float` | Float | Descriptive | yes | 36 | 34 | 1 |  |
| `theme` | Theme | Descriptive | yes | 42 | 40 | 1 |  |
| `subtheme` | Sub-theme | Descriptive | yes | 270 | 268 | 1 |  |
| `fa_pe` | P/E | Fundamental | yes | 25 | 23 | 1 |  |
| `fa_fpe` | Forward P/E | Fundamental | yes | 25 | 23 | 1 |  |
| `fa_peg` | PEG | Fundamental | yes | 10 | 8 | 1 |  |
| `fa_ps` | P/S | Fundamental | yes | 24 | 22 | 1 |  |
| `fa_pb` | P/B | Fundamental | yes | 24 | 22 | 1 |  |
| `fa_pc` | Price/Cash | Fundamental | yes | 28 | 26 | 1 |  |
| `fa_pfcf` | Price/Free Cash Flow | Fundamental | yes | 34 | 32 | 1 |  |
| `fa_evebitda` | EV/EBITDA | Fundamental | yes | 26 | 24 | 1 |  |
| `fa_evsales` | EV/Sales | Fundamental | yes | 26 | 24 | 1 |  |
| `fa_divgrowth` | Dividend Growth | Fundamental | yes | 32 | 30 | 1 |  |
| `fa_epsyoy` | EPS Growth This Year | Fundamental | yes | 18 | 16 | 1 |  |
| `fa_epsyoy1` | EPS Growth Next Year | Fundamental | yes | 18 | 16 | 1 |  |
| `fa_epsqoq` | EPS Growth Qtr Over Qtr | Fundamental | yes | 18 | 16 | 1 |  |
| `fa_epsyoyttm` | EPS Growth TTM | Fundamental | yes | 18 | 16 | 1 |  |
| `fa_eps3years` | EPS Growth Past 3 Years | Fundamental | yes | 18 | 16 | 1 |  |
| `fa_eps5years` | EPS Growth Past 5 Years | Fundamental | yes | 18 | 16 | 1 |  |
| `fa_estltgrowth` | EPS Growth Next 5 Years | Fundamental | yes | 18 | 16 | 1 |  |
| `fa_salesqoq` | Sales Growth Qtr Over Qtr | Fundamental | yes | 18 | 16 | 1 |  |
| `fa_salesyoyttm` | Sales Growth TTM | Fundamental | yes | 18 | 16 | 1 |  |
| `fa_sales3years` | Sales Growth Past 3 Years | Fundamental | yes | 18 | 16 | 1 |  |
| `fa_sales5years` | Sales Growth Past 5 Years | Fundamental | yes | 18 | 16 | 1 |  |
| `fa_epsrev` | Earnings & Revenue Surprise | Fundamental | yes | 49 | 47 | 1 |  |
| `fa_roa` | Return on Assets | Fundamental | yes | 26 | 24 | 1 |  |
| `fa_roe` | Return on Equity | Fundamental | yes | 26 | 24 | 1 |  |
| `fa_roi` | Return on Invested Capital | Fundamental | yes | 26 | 24 | 1 |  |
| `fa_curratio` | Current Ratio | Fundamental | yes | 14 | 12 | 1 |  |
| `fa_quickratio` | Quick Ratio | Fundamental | yes | 14 | 12 | 1 |  |
| `fa_ltdebteq` | LT Debt/Equity | Fundamental | yes | 24 | 22 | 1 |  |
| `fa_debteq` | Debt/Equity | Fundamental | yes | 24 | 22 | 1 |  |
| `fa_grossmargin` | Gross Margin | Fundamental | yes | 41 | 39 | 1 |  |
| `fa_opermargin` | Operating Margin | Fundamental | yes | 42 | 40 | 1 |  |
| `fa_netmargin` | Net Profit Margin | Fundamental | yes | 42 | 40 | 1 |  |
| `fa_payoutratio` | Payout Ratio | Fundamental | yes | 27 | 25 | 1 |  |
| `sh_insiderown` | Insider Ownership | Fundamental | yes | 14 | 12 | 1 |  |
| `sh_insidertrans` | Insider Transactions | Fundamental | yes | 34 | 32 | 1 |  |
| `sh_instown` | Institutional Ownership | Fundamental | yes | 22 | 20 | 1 |  |
| `sh_insttrans` | Institutional Transactions | Fundamental | yes | 26 | 24 | 1 |  |
| `ta_perf` | Performance | Technical | yes | 131 | 128 | 2 |  |
| `ta_perf2` | Performance 2 | Technical | yes | 131 | 128 | 2 |  |
| `ta_volatility` | Volatility | Technical | yes | 24 | 22 | 1 |  |
| `ta_rsi` | RSI (14) | Technical | yes | 14 | 12 | 1 |  |
| `ta_gap` | Gap | Technical | yes | 30 | 28 | 1 |  |
| `ta_sma20` | 20-Day Simple Moving Average | Technical | yes | 27 | 25 | 1 |  |
| `ta_sma50` | 50-Day Simple Moving Average | Technical | yes | 27 | 25 | 1 |  |
| `ta_sma200` | 200-Day Simple Moving Average | Technical | yes | 36 | 34 | 1 |  |
| `ta_change` | Change | Technical | yes | 28 | 26 | 1 |  |
| `ta_changeopen` | Change from Open | Technical | yes | 28 | 26 | 1 |  |
| `ta_highlow20d` | 20-Day High/Low | Technical | yes | 24 | 22 | 1 |  |
| `ta_highlow50d` | 50-Day High/Low | Technical | yes | 24 | 22 | 1 |  |
| `ta_highlow52w` | 52-Week High/Low | Technical | yes | 38 | 36 | 1 |  |
| `ta_alltime` | All-Time High/Low | Technical | yes | 38 | 36 | 1 |  |
| `ta_pattern` | Pattern | Technical | yes | 30 | 28 | 1 |  |
| `ta_candlestick` | Candlestick | Technical | yes | 13 | 11 | 1 |  |
| `ta_beta` | Beta | Technical | yes | 21 | 19 | 1 |  |
| `ta_averagetruerange` | Average True Range | Technical | yes | 26 | 24 | 1 |  |
| `ah_close` | After-Hours Close | Technical | yes | 2 | 0 | 1 |  |
| `ah_change` | After-Hours Change | Technical | yes | 2 | 0 | 1 |  |
| `news_date` | Latest News | News | yes | 14 | 12 | 1 |  |
| `etf_category` | Single Category | ETF | yes | 36 | 34 | 1 |  |
| `etf_assettype` | Asset Type | ETF | yes | 30 | 28 | 1 |  |
| `etf_etftype` | ETF Type | ETF | no | 1 | 0 | 1 | yes |
| `etf_sectortheme` | Sector/Theme | ETF | no | 1 | 0 | 1 | yes |
| `etf_region` | Region | ETF | no | 1 | 0 | 1 | yes |
| `etf_bondtype` | Bond Type | ETF | no | 1 | 0 | 1 | yes |
| `etf_bondmaturity` | Average Maturity | ETF | no | 1 | 0 | 1 | yes |
| `etf_quanttype` | Quant Type | ETF | no | 1 | 0 | 1 | yes |
| `etf_commoditytype` | Commodity Type | ETF | no | 1 | 0 | 1 | yes |
| `etf_esgtype` | ESG Type | ETF | no | 1 | 0 | 1 | yes |
| `etf_dividendtype` | Dividend Type | ETF | no | 1 | 0 | 1 | yes |
| `etf_structuretype` | Structure Type | ETF | no | 1 | 0 | 1 | yes |
| `etf_active` | Active/Passive | ETF | no | 1 | 0 | 1 | yes |
| `etf_inverse` | Inverse/Leveraged | ETF | no | 1 | 0 | 1 | yes |
| `etf_growthvalue` | Growth/Value | ETF | no | 1 | 0 | 1 | yes |
| `etf_mktcap` | Market Cap. (ETF) | ETF | no | 1 | 0 | 1 | yes |
| `etf_developed` | Developed/Emerging | ETF | no | 1 | 0 | 1 | yes |
| `etf_currency` | Currency | ETF | no | 1 | 0 | 1 | yes |
| `etf_indexweight` | Index Weighting | ETF | no | 1 | 0 | 1 | yes |
| `etf_sponsor` | Sponsor | ETF | yes | 439 | 437 | 1 |  |
| `etf_netexpense` | Net Expense Ratio | ETF | yes | 12 | 10 | 1 |  |
| `etf_fundflows` | Net Fund Flows | ETF | yes | 27 | 24 | 2 |  |
| `etf_return` | Annualized Return | ETF | yes | 27 | 24 | 2 |  |
| `etf_nav` | Net Asset Value% | ETF | no | 1 | 0 | 1 | yes |
| `etf_tags` | Tags | ETF | yes | 539 | 537 | 1 |  |
| `etf_aum` | AUM | ETF | yes | 1 | 0 | 1 | yes |
| `etf_trackedindex` | Tracked Index | ETF | yes | 2037 | 2035 | 1 |  |

## 2. Top-menu hover check

Method (page `https://finviz.com/screener?v=111&ft=2`, viewport 1440×900, Playwright MCP, logged out):
1. For each visible `div.navbar a` (14 items; a second hidden "Help" element is a responsive duplicate),
   move the mouse away, record every visible element (bounding box ≥ 2 px, not `display:none`,
   not `visibility:hidden`, opacity > 0) and every `[aria-expanded]` value.
2. Hover the item, wait 900 ms, record again, diff, and save a header screenshot
   (`fixtures/finviz/navigation/hover_<nn>_<label>__2026-10-05.png`).
3. Second pass: move the mouse to the item centre in 5 steps, wait 2.5 s, compare visible-element counts,
   and confirm with `document.elementFromPoint` that the cursor is over the item.

Result: **no submenu for any item.** All 14 items: 0 newly visible elements, no `aria-expanded` change;
second pass 1075 → 1075 visible elements for every item, cursor confirmed over each label.
Login and "Sign up free" buttons: 0 newly visible elements.

Positive control (proves the method detects hover content): hovering the first ticker link in the
screener table produced 16 newly visible elements (a chart-preview popup with an `<img>`), screenshot
`fixtures/finviz/navigation/hover_control_screener_ticker__2026-10-05.png`. This popup is a visual
element and will be documented in `visual-elements.md`.

## 3. Third sample ticker (nano cap)

Selection (details and reasoning in `PROGRESS.md`):
1. Screen `v=111&f=cap_nano,geo_usa,ind_stocksonlyspac,sh_opt_notoption,sh_price_o1&o=-averagevolume`
   → 322 results (all under $50M, not optionable).
2. First candidate CLRO (10.92M) was **rejected**: its quote page shows Recom 1.00, Target Price 4.00 and
   an analyst-ratings table. (Kept as fixture `quote.overview/clro__2026-10-05.html`: example of a nano cap
   with Option/Short = "No / No".)
3. Set difference in the Tickers view (`v=411`, all results on one page): base set 322 −
   (`an_recom_holdbetter` 227 ∪ `an_recom_holdworse` 30 = 228 rated) = **94 tickers without an analyst
   recommendation**.
4. Chosen: **KOSS** (Koss Corp, Consumer Electronics). Verified on its quote page
   (`quote.overview/koss__2026-10-05.html`): Market Cap 36.54M, Recom "-", Target Price "-",
   Option/Short "No / Yes", no analyst-ratings table, 14 of 84 snapshot fields are "-"
   (Index, Dividend Est., Dividend TTM, Payout, P/E, Forward P/E, PEG, EV/EBITDA, EPS next Y,
   EPS next Q, EPS this Y, EPS next 5Y, Recom, Target Price). The Options tab link is still shown.

## 4. Fixture source labels

Every fixture now carries a `kind` in `fixtures/finviz/manifest.json`:
- `rendered_dom` — live DOM serialised after JavaScript ran (MCP or Python Playwright). File name
  `<name>__<date>.html`. All fixtures captured so far are `rendered_dom`.
- `raw_http` — body of a plain HTTP response (httpx). File name `<name>__raw_http__<date>.html`.
  Created in Phase 2; the same page will then exist in both kinds and the differences will be written
  to the section documents.

## 5. Inventory → fixtures *(computed)*

| Inventory section_id | Fixture(s) | Note / reason when missing |
|---|---|---|
| `navigation (global)` | — | PNG only: `fixtures/finviz/navigation/hover_*__2026-10-05.png` (hover test, 15 files) — the menu itself is in every HTML fixture |
| `home` | `fixtures/finviz/home/home__2026-10-05.html` (html only) [rendered_dom] |  |
| `screener` | `fixtures/finviz/screener.views/v111_default__2026-10-05.html` (html only) [rendered_dom] | shell = default screener page |
| `screener.filters` | `fixtures/finviz/screener.filters/all_ft4__2026-10-05.html` (html only) [rendered_dom]<br>`fixtures/finviz/screener.filters/etf_ft5__2026-10-05.html` (+png) [rendered_dom]<br>`fixtures/finviz/screener.filters/fundamental_ft2__2026-10-05.html` (+png) [rendered_dom]<br>`fixtures/finviz/screener.filters/news_ft6__2026-10-05.html` (+png) [rendered_dom]<br>`fixtures/finviz/screener.filters/technical_ft3__2026-10-05.html` (+png) [rendered_dom] |  |
| `screener.signals` | `fixtures/finviz/screener.views/v111_default__2026-10-05.html` (html only) [rendered_dom] | `#signalSelect` inside the default screener page |
| `screener.sort` | `fixtures/finviz/screener.views/v111_default__2026-10-05.html` (html only) [rendered_dom] | `#orderSelect` / `#orderDirSelect` inside the default screener page |
| `screener.views` | `fixtures/finviz/screener.views/v111_default__2026-10-05.html` (html only) [rendered_dom]<br>`fixtures/finviz/screener.views/v111_nanocap_selection__2026-10-05.html` (+png) [rendered_dom]<br>`fixtures/finviz/screener.views/v131_smallcap_selection__2026-10-05.html` (html only) [rendered_dom]<br>`fixtures/finviz/screener.views/v411_nanocap_base__2026-10-05.html` (html only) [rendered_dom] | Phase 3: one capture per view with sample tickers |
| `screener.custom_columns` | — | Phase 3 target (`v=151`) — not captured yet |
| `screener.export_csv` | — | Not loaded: export endpoint, availability to be tested in Phase 2/3 (likely Elite) |
| `quote` | `fixtures/finviz/quote.overview/clro__2026-10-05.html` (+png) [rendered_dom]<br>`fixtures/finviz/quote.overview/koss__2026-10-05.html` (+png) [rendered_dom]<br>`fixtures/finviz/quote.overview/msft__2026-10-05.html` (+png) [rendered_dom] | shell = overview pages |
| `quote.overview` | `fixtures/finviz/quote.overview/clro__2026-10-05.html` (+png) [rendered_dom]<br>`fixtures/finviz/quote.overview/koss__2026-10-05.html` (+png) [rendered_dom]<br>`fixtures/finviz/quote.overview/msft__2026-10-05.html` (+png) [rendered_dom] |  |
| `quote.short_interest` | `fixtures/finviz/quote.short_interest/msft__2026-10-05.html` (+png) [rendered_dom] |  |
| `quote.financials` | `fixtures/finviz/quote.financials/msft__2026-10-05.html` (+png) [rendered_dom] |  |
| `quote.financials.statements` | `fixtures/finviz/quote.overview/msft__2026-10-05.html` (+png) [rendered_dom]<br>`fixtures/finviz/quote.financials/msft__2026-10-05.html` (+png) [rendered_dom] | default state only (Income Statement, Annual) inside these pages; other JS states are Phase 3 |
| `quote.revenue` | `fixtures/finviz/quote.revenue/msft__2026-10-05.html` (+png) [rendered_dom] |  |
| `quote.dividends` | `fixtures/finviz/quote.dividends/msft__2026-10-05.html` (+png) [rendered_dom] |  |
| `quote.forecast` | `fixtures/finviz/quote.forecast/msft__2026-10-05.html` (+png) [rendered_dom] |  |
| `quote.options` | `fixtures/finviz/quote.options/msft__2026-10-05.html` (+png) [rendered_dom] |  |
| `quote.options_volatility` | — | Phase 3 target (`ty=ocv`) — not captured yet |
| `quote.filings` | `fixtures/finviz/quote.filings/msft__2026-10-05.html` (+png) [rendered_dom] |  |
| `quote.compare` | `fixtures/finviz/pricing/elite_via_compare_redirect__2026-10-05.html` (+png) [rendered_dom] | the `ty=p` URL redirected to `/elite`; the fixture is the redirect target |
| `quote.chart_variant` | — | Phase 3 target (`ty=c`) — not captured yet |
| `quote.etf` | — | Phase 3 target (SPY, P2) — not captured yet |
| `news.market` | `fixtures/finviz/news.market/news__2026-10-05.html` (+png) [rendered_dom] |  |
| `news.by_source` | — | Phase 3 target (`v=2`) |
| `news.stocks` | — | Phase 3 target (`v=3`) |
| `news.etf` | — | Phase 3 target (`v=4`) |
| `news.crypto` | — | Phase 3 target (`v=5`) |
| `news.market_pulse` | — | Phase 3 target (`v=6`) |
| `news.article` | — | Phase 3 target (`/news/<id>/<slug>`) |
| `news.media_sources` | — | P3: not planned for capture (listed only); will be loaded only if budget allows |
| `insider.latest` | `fixtures/finviz/insider.latest/insidertrading__2026-10-05.html` (+png) [rendered_dom] |  |
| `insider.person` | — | Phase 3 target (`oc=`) |
| `insider.managers` | `fixtures/finviz/insider.managers/managers__2026-10-05.html` (+png) [rendered_dom] |  |
| `insider.manager_detail` | — | Phase 3 target |
| `insider.funds` | `fixtures/finviz/insider.funds/funds__2026-10-05.html` (+png) [rendered_dom] |  |
| `insider.fund_detail` | — | Phase 3 target |
| `groups` | `fixtures/finviz/groups/groups_default__2026-10-05.html` (+png) [rendered_dom] | default view `v=210` only; other views are Phase 3 |
| `calendar.earnings_season_preview` | `fixtures/finviz/calendar.earnings_season_preview/season_preview__2026-10-05.html` (+png) [rendered_dom] |  |
| `calendar.earnings` | `fixtures/finviz/calendar.earnings/earnings__2026-10-05.html` (+png) [rendered_dom] | captured day (2026-10-05) is empty; a day with data is a Phase 3 target |
| `calendar.dividends` | `fixtures/finviz/calendar.dividends/dividends__2026-10-05.html` (+png) [rendered_dom] |  |
| `calendar.economic` | `fixtures/finviz/calendar.economic/economic__2026-10-05.html` (+png) [rendered_dom] |  |
| `calendar.export` | — | Phase 3 target (availability check) |
| `maps` | `fixtures/finviz/maps/map_default__2026-10-05.html` (+png) [rendered_dom] |  |
| `maps.bubbles` | — | Phase 3 target (P2) |
| `futures` | `fixtures/finviz/futures/futures__2026-10-05.html` (+png) [rendered_dom] |  |
| `futures.performance / .charts / .maps` | — | `/futures_performance` is a Phase 3 target; `_charts`, `_maps` are visual pages, not planned |
| `market.index` | — | Phase 3 target (`/index/SPX`, P2) |
| `forex` | `fixtures/finviz/forex/forex__2026-10-05.html` (+png) [rendered_dom] |  |
| `crypto` | `fixtures/finviz/crypto/crypto__2026-10-05.html` (+png) [rendered_dom] |  |
| `portfolio` | `fixtures/finviz/portfolio/portfolio__2026-10-05.html` (+png) [rendered_dom] | redirect target `/register?poster=portfolio` |
| `charts` | — | Phase 3 target (availability check); the top-bar item has no URL (Elite dialog) |
| `pricing` | `fixtures/finviz/pricing/elite_via_compare_redirect__2026-10-05.html` (+png) [rendered_dom] | reached via the Compare redirect |
| `account` | — | P3: `/login`, `/register` not loaded (no login in this project); `/register?poster=portfolio` is in the portfolio fixture |
| `help` | — | Phase 3 target (`/knowledge-base`) |
| `api_and_exports` | — | Phase 3 target |
| `corporate` | — | P3: static corporate pages, not data pages — listed only, not planned for capture |
| `alerts` | — | no free URL exists (Elite feature per pricing table) — nothing to capture |
| `backtests` | — | no link found anywhere — nothing to capture |

## 6. MSFT Overview tab — all blocks *(computed from `fixtures/finviz/quote.overview/msft__2026-10-05.html`)*

Blocks in page order.

| # | Block | Locator in fixture | Content (measured from fixture) | Kind |
|---|---|---|---|---|
| 1 | Quote header | `.quote-header-wrapper` | Ticker, company name, last close, date/time, $ and % change, after-hours close and change; sector / industry / country / cap / exchange links (`.quote-header_category` → screener filters) | text |
| 2 | "Why is it moving" headline | `.js-why-stock-moving-root` | One dated headline; XHR `/api/stocks-why-moving/MSFT` | text |
| 3 | Quote tabs | `.quote-tabs_tab` | Overview, Compare, Short Interest, Financials, Options, Latest Filings | navigation |
| 4 | Interactive price chart | `#chart` (canvas, `.interactive-chart`) | Controls: Draw, Ideas, Candle - TA, Intraday, Daily, Weekly, Monthly, Full Chart; XHR `/api/quote?...` | visual |
| 5 | Peers / Held by links | `table.fullview-links` | Peers : GOOG AMZN ORCL CRM AAPL NOW ADBE SAP META PLTR \| Held by : VTI VOO IVV SPY VUG QQQ VGT XLK SPYM IVW Scroll to St… | links |
| 6 | Snapshot table | `table.snapshot-table2` | 14 rows × 6 label/value column pairs = 84 label/value pairs | table |
| 7 | Fundamental bar charts | `.quote_fundamental-charts` | 3 charts: GAAP EPS, Sales ($bln), Shares Outstanding (bln); years 2019–2026; values present in DOM; Annual/Quarterly toggle | visual + numbers |
| 8 | Video ad | `#IC_D_3x6_1` | advertising, not data | ad |
| 9 | Analyst ratings | `table.js-table-ratings` | 21 rows (incl. header): Date, Action, Analyst, Rating Change, Price Target Change; "Show Previous Ratings" expander | table |
| 10 | News | `#news-table` | 100 rows: date/time, headline link, source; XHR `/api/news/quote/MSFT` | table |
| 11 | StockTwits placeholder | `.quote_stocktwits` | empty container in the captured DOM | empty |
| 12 | Company description | `.quote_profile-bio` | 1016 characters of text | text |
| 13 | Institutional ownership | container with `<h4>Institutional Ownership</h4>` | Managers / Funds toggle; top 10 holders with % (links to `/insidertrading/managers/<slug>`) | table |
| 14 | Officers | `.quote_profile-officers` | 5 entries (title, name) | list |
| 15 | Financial statements (mini) | `#statements`, `table.statements-table-header`, `table.quote_statements-table` | Income Statement · Balance Sheet · Cash Flow; Data / YoY Growth / YoY Growth %; Annual / Quarterly. 31 rows; columns: Period, TTM, FY 2026, FY 2025, FY 2024, FY 2023, FY 2022, FY 2021, FY 2020. Free: TTM, FY 2026, FY 2025 values visible; FY 2024–FY 2020 headers visible but values covered by one "Upgrade your Finviz experience" cell (colspan 6, rowspan 30); per-row chart icon also Elite-locked | table (partly elite_only) |
| 16 | Insider trading volume chart | `.insider-trading-chart` | monthly insider volume chart (Oct → Oct) | visual |
| 17 | Insider trading table | `table.body-table` | 25 rows (incl. header): Insider Trading, Relationship, Date, Transaction, Cost, #Shares, Value ($), #Shares Total, SEC Form 4 | table |
| 18 | External links | bottom link row | open in yahoo, open in reuters, open in marketwatch, open in google, open in EDGAR | links |
| 19 | Elite upsell modal | `#modal-elite-ad` | advertising, not data | ad |

## 7. Request log *(computed)*

- `logs/requests.log`: **40 lines** = 1 header line + **39 page loads**.
- By source: {'mcp': 39}; by HTTP status: {'200': 39}.
- Repeated URLs: 0.
- Budget remaining: 361 / 400.

## 8. Corrections to Phase 1 documents

- `site-inventory.md`, row `screener.filters`: "89 filters, 5,607 options" → 107 filters (89 on the All
  tab + 18 ETF-tab-only filters that are entirely Elite-only); the Descriptive tab URL has no `ft`
  parameter (the value `ft=1` was not observed and is unverified). Updated.
- Nav hover result confirmed by a stricter test (section 2). No change.
- Third sample ticker KOSS added to `site-inventory.md`, `PROGRESS.md`, `config/capture_targets.yaml`.
