# Finviz gateway

The gateway is the only way AI agents (and people) get Finviz data. It is a Python package,
`company.services.finviz` (`src/company/services/finviz/`), with one gate class, `FinvizGateway`. You can reach it
three ways:

| Path | For | Entry point |
|---|---|---|
| Python library | in-system agents (in-process, [0002 D31](../decisions/0002-foundation-decisions.md)) | `from company.services.finviz import FinvizGateway` |
| CLI | owner tests | `finviz ...` or `.venv/Scripts/python -m company.services.finviz.cli ...` |
| MCP server (stdio) | interactive and external AI clients (owner, Claude Desktop/Code) | `.venv/Scripts/python -m company.services.finviz.mcp_server` ([connect](../how-to/connect-finviz-mcp.md)) |

**Rule:** all Finviz access goes through `FinvizGateway`; no other module may call Finviz. An architecture test
enforces it: `finviz.com` appears only in `fetcher.py`, and only the network modules on its allowlist (`fetcher.py`,
the LLM provider adapters, and for news and prices `services/news/browser.py`, `services/news/edgar.py` and
`services/prices/alpaca.py`; 0002 D32) import an HTTP client. The mapping toolchain in `scripts/mapping/` is the
exception: it belongs to the closed mapping phase, and new page loads there need the owner's approval.

Contracts come from `catalog/capabilities.json`, which is generated from `config/capabilities.yaml`. Decisions are
recorded in [0001-finviz-gateway](../decisions/0001-finviz-gateway.md).

## v0 tools

| Tool (= capability id) | Kind | What it returns | Finviz requests |
|---|---|---|---|
| `get_quote(ticker)` | fixed | header (incl. `price_session`), snapshot (stock or ETF), profile | 1 (one page shared by the next three tools) |
| `get_news(ticker, limit, since_days)` | fixed | newest headlines (default 20, max 100, optional last N days) + "why is it moving" line (always) | 0–1 (same page) |
| `get_analyst_ratings(ticker, limit)` | fixed | latest rating rows (max 20) + consensus `recom`, `target_price` | 0–1 (same page) |
| `get_insider(ticker, limit)` | fixed | latest insider transactions (default 20, max 40) + `insider_own`, `insider_trans` | 0–1 (same page) |
| `track_prices(tickers)` | fixed | ticker, price, change_pct, volume + `missing_tickers` | ceil(n / 20), n ≤ 100 |
| `run_preset_screen(name, pages)` | fixed | rows of a named screen (17 presets) | pages (1–5) |
| `list_filters(tab, applies_to)` | screener | filter name, code prefix, description, option count; `meta.notes` names the hidden Elite-only filters | 0 |
| `describe_filter(code_prefix)` | screener | description + free options (label, code, semantics); an Elite-only filter is a `ValidationError` | 0 |
| `find_option(code_prefix, intent)` | screener | the option code matching e.g. `{operator: "<", value: 300, unit: "M$"}` | 0 |
| `list_signals()` | screener | signal names and codes | 0 |
| `list_columns(group)` | screener | custom-view columns (id, header, group, key) | 0 |
| `build_screen(filters, signal, sort, descending, view, columns, tickers)` | screener | validated screener URL | 0 |
| `run_screen(url, pages)` | screener | rows (chosen column keys) + total | pages (1–10) |

**Strict and lenient cells (owner decision 2026-10-09, [0002 D40](../decisions/0002-foundation-decisions.md)):** quote-snapshot cells that only go to an LLM fall back to their raw visible text (value `null`, raw text in `meta.parse_warnings`) instead of failing the page; price, prev close, change, volume, average and relative volume, market cap, float and shares outstanding stay strict. A quote page without a news table returns no news and a `news_table_missing` note.

Library only (not a tool, not in MCP): `price_bars(tickers)` returns open/high/low/price/prev close/volume for the v0 audit, 20 tickers per screener page, without mandatory filters or a screen-log entry; a failed chunk is reported in `failed_tickers` while the others load ([v0 §6.2](../versions/v0.md)).

Library only, for the news reader (branch 2026-10-16, [0002 D46](../decisions/0002-foundation-decisions.md)): `news_article(link)` reads a Finviz-hosted article page (`/news/<id>/<slug>`, the links `get_news` returns; `is_news_link(link)` tells them apart) and returns its visible title, byline and body blocks (parser `parsers/article.py`, catalog section `news.article`; nothing outside the article body is read). One counted page load, cached for a day; no retries; its own block rule (below).

The AI chooses the filters itself. The flow is: `list_filters`, then `describe_filter` or `find_option`, then
`build_screen`, then `run_screen`. Fixed tools take no Finviz codes.

## Outputs

- **Keys are catalog field keys** (for example `market_cap`, `earnings_date`), never Finviz labels or column ids.
- **One key holds one scalar** (owner decision 2026-10-07). Each two-value cell is split into keys that are
  declared as `computed` outputs in the capability catalog:
  - `"Jul 29 AMC"` → `earnings_date` 2026-07-29, `earnings_timing` after_close, `earnings_is_upcoming` false
  - `"553.72 -6.54%"` → `high_52w_price` 553.72, `high_52w_distance` -6.54
  - `"Yes / Yes"` → `optionable` true, `shortable` true
- **`price_session`** (`get_quote` header) is the US market session when the page was fetched. It comes from the
  fetch time in America/New_York and the exchange calendar `config/finviz_market_calendar.yaml` (weekends, NYSE
  holidays, 13:00 early closes):
  - `premarket` before 09:30;
  - `intraday` from 09:30 until 16:00;
  - `after_close` from 16:00;
  - `closed` on non-trading days.

  `price_label` is returned as printed, but it carries no information: the free page shows "Last Close" in every
  session (owner checks on 2026-10-07 at 08:50, 13:27 and 13:35 ET, and 14:58 ET in the final check). While the
  market is open, `price` is a live price delayed about 1 minute. Add each new year's holidays to the calendar before
  the year starts; a test fails when the current year is missing.
- **Analyst ratings** are split too: `"Hold → Buy"` → `rating_change_from` Hold, `rating_change_to` Buy;
  `"$550 → $610"` → `rating_price_target_from` 550, `rating_price_target_to` 610. A single value is the new or
  current one (`from` = null).
- **Numbers are plain numbers:**
  - percents are percent points (`0.92` means 0.92 %);
  - `K/M/B/T` suffixes and `$` are expanded (`3842.94B` → `3842940000000.0`);
  - the null tokens `-` and `—` become `null`.
- **Dates and times:** dates are ISO. Date-times are ISO with the America/New_York offset. Dates printed without a
  year get the nearest past year (prices, news), or the nearest year either way (earnings).
- **News:** Finviz prints the date only on the first headline of each day. The gateway carries it down to the
  following headlines, and "Today" is the America/New_York date when the page was fetched.
- **`meta` on every result:**
  - `capability`, `source_urls`, `fetched_at`, `from_cache`, `requests_used`
  - `sections` (catalog sections used)
  - `mandatory_filters_applied` and `total_results` (screens)
  - `notes`
- **Typed errors.** Each error has a `to_dict()` that an AI can read and act on:
  - `ValidationError`: `input`, `value`, `problem`, `suggestions` (the nearest valid values)
  - `BlockedError`: `reason`, `until`
  - `ParseError`: `problem`, `url`, `debug_path`
  - `CapExceededError`: `limit_name`, `limit`, `used`
  - `FetchError`: `problem`, `status`

## Python

```python
from company.services.finviz import FinvizGateway, ValidationError

gw = FinvizGateway()                                  # repo root found automatically (or CATALYST_ROOT)
q = gw.get_quote("MSFT")                              # pydantic model; q.to_dict() for JSON
q.snapshot.market_cap, q.snapshot.earnings_is_upcoming
news = gw.get_news("MSFT", limit=10, since_days=2)    # same page -> served from the cache, 0 requests
ratings = gw.get_analyst_ratings("MSFT")              # same page, 0 requests
insider = gw.get_insider("MSFT", limit=40)            # same page, 0 requests
opt = gw.find_option("cap", {"operator": "<", "value": 300, "unit": "M$"})      # -> cap_microunder
url = gw.build_screen(filters=[opt.code, "geo_usa"], columns=[1, 2, 6, 65]).url
rows = gw.run_screen(url, pages=1, caller="my-agent").rows
prices = gw.track_prices(["MSFT", "AAPL", "ZZZZQ"])  # prices.missing_tickers == ["ZZZZQ"]
gw.call("get_quote", {"ticker": "MSFT"})              # generic, contract-checked dispatch (MCP and CLI use it)
```

## CLI

```
finviz filters [--tab Technical] [--applies-to stock|etf|all]
finviz describe cap
finviz find cap --op "<" --value 300 --unit M$
finviz signals | finviz columns [--group "Valuation"]
finviz screen --filter cap_mega --filter geo_usa [--signal ta_topgainers] [--sort marketcap --desc] [--columns 1,2,65] [--pages 2] [--build-only]
finviz preset top_gainers [--pages 2]
finviz quote MSFT | finviz news MSFT [--limit 10] [--since-days 2] | finviz prices MSFT,AAPL,ZZZZQ
finviz ratings MSFT [--limit 5] | finviz insider MSFT [--limit 40]
finviz health          # ~2 requests: get_quote(MSFT) + one-page screen; exit 1 on any problem
```

Output is a readable table by default; add `--json` for the raw result. Exit codes: 0 ok, 1 error or health
problem, 2 invalid input. The `finviz` command lives in `.venv/Scripts`. If that folder is not on your PATH, use the
`python -m` form.

## Limits and safety (config/finviz_gateway.yaml)

- **One request at a time across processes.** A file lock (`data/gateway/fetch.lock`) serialises requests. There
  are at least 4 s between requests, counted from the last request of any source in `logs/requests.log`.
- **Cache.** Parsed results are cached per page URL in `data/cache/` for 3 minutes, which is about how often free
  Finviz pages refresh. The cache never holds raw HTML (owner decision 2026-10-07).
- **Retries.** Only network errors and HTTP 5xx are retried (twice, backoff 2 s then 6 s).
- **Blocking.** A 403, a 429 or a CAPTCHA raises `BlockedError` at once, with no retry. It also opens a circuit
  breaker that refuses Finviz requests for 30 minutes. Cached results are still served while the breaker is open.
- **Article pages (D46).** On a Finviz-hosted article page (`news_article`) a 403, a 429 or a CAPTCHA raises
  `ArticleBlockedError` instead: article pages stop for the rest of the America/New_York day (`articles_blocked` in
  `fetcher.status()`), the circuit breaker stays closed, so quote and screener pages and the run go on. The news reader
  then uses other sources and the run reports the block.
- **Caps:**
  - 500 requests per America/New_York day. Gateway loads do not count against the 400-load mapping budget.
  - per call: 100 tickers, 5 preset pages, 10 screen pages.
- **Request log.** Every request is appended to `logs/requests.log` with `source=gateway`.
- **Visible data only.** Parsers read only what the free UI shows (CLAUDE.md masking rule). If a page does not match
  the catalog, the gateway raises `ParseError` and returns no partial data. It masks the page with
  `scripts/mapping/mask_hidden_data.py` and saves it to `data/debug/`. `verify_masking.py` checks those files.
- **Validation.** Every filter, signal, sort, view and column is checked against the catalog before any request,
  because Finviz silently ignores unknown codes:
  - unknown codes are rejected, with suggestions;
  - Elite-only options and filters are rejected;
  - two options of one filter are rejected.
  - v0 executes only the custom view 151, whose rows map to column keys.
  - Since 2026-10-21 the screener is at `/screener/stocks` (ETFs at `/screener/etf`) and draws its table from a JSON
    block: the gateway reads each column from its key and formats it as the page shows it
    (`catalog/screener/page_columns.json`; 111 of the 113 stock columns mapped, so the presets run; 52W Range and
    Candlestick, which the page computes or codes, and the 17 ETF-only columns are refused);
    tickers the stocks page lacks (SPY) are asked once from the ETF screener (D48).
- **Mandatory filters and row bounds.** `config/finviz_rules.yaml` holds the firm's universe (owner decision
  2026-10-10, [0002 D43](../decisions/0002-foundation-decisions.md)), applied to every `run_screen` and
  `run_preset_screen`:
  - `required_filters` (`cap_smallunder`, `sh_price_o5` (D57), `sh_avgvol_o200`, `industry_stocksexshell`: Finviz's name since
    2026-10-21 for `ind_stocksonlyspac`, D48) is validated at
    startup and appended to every screen. If a caller passes another option of the same filter, that is an error
    (even a narrower option: a known v0 limitation). A preset that contradicts the rules (`large_cap_gainers`) is
    refused and is not offered in the tool description or input schema (agents and MCP).
  - `row_bounds` (`market_cap` >= 50,000,000; `prev_close` >= 5, the price floor on the last close: since 2026-10-26,
    D49, at $5 since 2026-11-05, D57) covers what no single free option expresses: the column is added to every screen, and rows outside the bound
    or without a value are dropped before they are returned or logged.
  - `required_columns` (`news_time` since 2026-10-26, D49): columns every screen returns (the research step's
    candidate rule reads the age of each row's newest headline).
    `meta.rows_loaded`, `meta.rows_dropped` and `meta.rows_dropped_empty` count them, and a note says so.
  - `price_bars()` and `track_prices` are not screens and are not limited.
- **Screen log.** Every executed screen is written to `data/screen_log.jsonl`. The `ScreenLogStore` interface lets a
  database replace it later. Each record holds:
  - caller, filters, signal, sort, columns
  - mandatory filters applied, URLs
  - total, returned tickers, pages, from_cache

## Tests

```
.venv/Scripts/python -m pytest                  # offline (default): fixtures through a fake transport
.venv/Scripts/python -m pytest -m live          # opt-in, at most 10 Finviz page loads
```

The offline tests cover:
- **Parsers:** the catalog examples are the oracle.
- **Normalisation:** value types and the two-value splits.
- **Screener tools:** validation and mandatory rules.
- **Contracts:** output keys, MCP schemas, no Finviz codes in fixed-tool descriptions.
- **Fetcher:** delay, cross-process lock, cache, retry, breaker, cap.
- **Architecture:** the network-module allowlist, `finviz.com` only in `fetcher.py`, and no `scripts/mapping` on the normal path.
- **Screen log, CLI and the MCP server over stdio.**
