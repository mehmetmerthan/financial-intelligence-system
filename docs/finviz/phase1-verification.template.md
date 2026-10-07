# Phase 1 verification report

Requested by the owner before Phase 2 (2026-10-05). Tables marked *(computed)* are generated from the
fixtures by `scripts/mapping/report_phase1_verification.py` (template:
`docs/finviz/phase1-verification.template.md`); re-run the script to refresh them.

Page loads used for this verification: 10 (screener tabs `ft=2,3,5,6`; nano-cap selection screen;
CLRO and KOSS quote pages; three Tickers-view screens for the analyst-coverage set difference).
The hover test needed no extra load (it ran on the `ft=2` page).

## 1. Screener filters

### 1.1 Filters per tab *(computed)*

{{SCREENER_TABS}}

### 1.2 Does the All tab duplicate the other tabs? Is 5,607 double-counted? *(computed)*

{{SCREENER_TOTALS}}

**Conclusion.** The Phase 1 figure "89 filters, 5,607 options" was the All tab only. It contains no
double counting, but it **is not the full filter set**: the ETF tab has 18 more filters that the All tab
does not show (all disabled, "Elite only"). The complete set is 107 filters. 5,607 includes 87 "Any"
entries and 95 Elite-only labels, so it overstates the number of usable codes.

### 1.3 Ten filters with the most options *(computed, ranked by regular selectable options)*

{{SCREENER_TOP10}}

### 1.4 Options per filter — all 107 filters *(computed)*

"Option elements" counts every `<option>` (including "Any" and Elite-only labels); "Regular" are
the selectable codes a free user can put in `f=`.

{{SCREENER_PER_FILTER}}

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

{{INVENTORY_FIXTURES}}

## 6. MSFT Overview tab — all blocks *(computed from `fixtures/finviz/quote.overview/msft__2026-10-05.html`)*

Blocks in page order.

{{MSFT_OVERVIEW_BLOCKS}}

## 7. Request log *(computed)*

{{REQUEST_LOG}}

## 8. Corrections to Phase 1 documents

- `site-inventory.md`, row `screener.filters`: "89 filters, 5,607 options" → 107 filters (89 on the All
  tab + 18 ETF-tab-only filters that are entirely Elite-only); the Descriptive tab URL has no `ft`
  parameter (the value `ft=1` was not observed and is unverified). Updated.
- Nav hover result confirmed by a stricter test (section 2). No change.
- Third sample ticker KOSS added to `site-inventory.md`, `PROGRESS.md`, `config/capture_targets.yaml`.
