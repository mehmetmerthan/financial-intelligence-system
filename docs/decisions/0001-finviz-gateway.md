# 0001 — Finviz gateway

- Status: accepted
- Date: 2026-10-07
- Brief: `docs/history/briefs/FINVIZ_GATEWAY_PROMPT.md`

## Context

The Finviz map (`catalog/`, `docs/finviz/`) and the capability catalog (`catalog/capabilities.json`) are complete.
AI agents now need to query Finviz. They must not browse pages, must stay within the free UI, and must not hammer
the site.

## Decisions

1. **One gate.** All Finviz access goes through `FinvizGateway` (`src/company/services/finviz/`), which has one
   method per v0 capability. `fetcher.py` is the only module that does HTTP. No other module may call Finviz, and
   `tests/finviz/test_architecture.py` enforces this. The mapping toolchain (`scripts/mapping/`) belongs to the
   closed mapping phase and keeps its own budget. Any new page load there needs the owner's approval.
   *Widened by 0002-D32:* the test now holds an allowlist of network modules (`fetcher.py` and later the LLM
   provider adapters); `fetcher.py` stays the only module that calls Finviz.

2. **The AI chooses the filters.** There is no fixed screen. The screener toolset is in v0 (`v0: true` for
   `list_filters`, `describe_filter`, `find_option`, `list_signals`, `list_columns`, `build_screen`, `run_screen`).
   Every code is validated against the catalog before any request, because Finviz ignores unknown codes silently.

3. **Mandatory rules exist but are empty.** `config/finviz_rules.yaml` holds `required_filters: []`. *(Changed
   2026-10-10: the file holds the firm's universe, mandatory filters plus a row bound; 0002 D43.)*
   - The list is validated at startup: unknown codes, Elite-only codes and two options of one filter are errors.
   - The filters are appended to every `run_screen` and `run_preset_screen`.
   - A caller's other option of the same filter is an error.
   - Every screen result reports the filters in `meta.mandatory_filters_applied`.

4. **The screen log is JSON Lines now and a database later.** Every executed screen is appended to
   `data/screen_log.jsonl` through the `ScreenLogStore` interface. A database store can implement the same
   interface.

5. **MCP is the AI access path.** The official MCP Python SDK serves the gateway over stdio:
   - one tool per v0 capability, named by its capability id;
   - input schemas come from the contracts;
   - descriptions come from the generated role cards.

   The library and the CLI use the same gateway object.

   *Clarified by 0002-D31:* in-system agents call `FinvizGateway` in-process; the MCP server is the access path for
   interactive and external AI clients (owner, Claude Desktop/Code).

6. **Budget split** (owner, 2026-10-07). Gateway loads (`source=gateway` in `logs/requests.log`) do **not** count
   against the 400-load mapping budget. The gateway has its own daily cap: 500 per America/New_York day, set in
   `config/finviz_gateway.yaml`.
   - `scripts/mapping/common.loads_used()` counts only mapping sources.
   - `reqlog.py --status` shows gateway loads separately.
   - `check_fixtures.py` ignores gateway rows.

7. **One key = one meaning = one scalar** (owner, 2026-10-07). Every two-value cell is split into flat keys, for
   example:
   - `earnings_date` (ISO), `earnings_timing`, `earnings_is_upcoming`;
   - `high_52w_price` + `high_52w_distance`;
   - `optionable` + `shortable`;
   - `dividend_est` + `dividend_yield`.

   How the split works:
   - A part the catalog already names reuses that key. `same_as` points at the screener column with that key, for
     example `high_52w_distance` = column 57.
   - The derived keys are declared as `computed` outputs in `config/capabilities.yaml`, with the source cell
     reference (`from`), `part`, `value_type` and a description.
   - The catalog sections (what the page shows) are unchanged.
   - `check_capabilities.py` validates the computed entries (check 8, with negative tests). The contract test
     accepts computed keys.

   Related changes:
   - Role cards and MCP descriptions list the split keys instead of the composite ones.
   - The raw-format traps of `get_quote` moved to `service_traps`.
   - `run_screen` splits the columns "Earnings" (68) and "52W Range" (134) when they are chosen.
   - `index_membership` stays a list of index names (catalog type `text_list`).

8. **Cache parsed results, not raw HTML** (owner, 2026-10-07). A quote page is loaded once and parsed into all of
   its blocks (header, snapshot, profile, news, why_moving). The cache (`data/cache/`, 3-minute TTL) holds that
   visible-only result per page URL, so `get_quote` and `get_news` share one load (`shares_request_with`).
   Consequences:
   - No runtime masking is needed.
   - Raw HTML reaches disk only when a page fails to parse. It is then masked with the existing
     `scripts/mapping/mask_hidden_data.py` (new `mask_page`, with no counterpart, so conservative rules apply) and
     written to `data/debug/` with a `.meta.json` sidecar.
   - The masking module is imported lazily on that error path only, so the normal request path does not depend on
     `scripts/mapping`. A test checks that this module is never loaded on the normal path.
   - `verify_masking.py` also checks `data/debug/`.

9. **Visible data only.** Parsers read DOM cells only (ported from the extractor that produced the catalog). The
   one exception is "why is it moving": in raw HTML its data sits only in an init-data script. The parser reads
   exactly the three keys the page displays (ticker, headline, dateTime). It turns them into the displayed text
   ("Oct 02, 1:30 PM", with no seconds) before converting.

10. **`price_session` from the fetch time** (owner, 2026-10-07, closing round). This replaces a first, label-based
    version from the same day. The owner's live checks (08:50, 13:27 and 13:35 ET) showed that the free page prints
    "Last Close" in every session. At 13:27 MSFT showed 528.89 with prev_close 529.3, so the price was live. The label
    carries no information.
    - `price_session` is a computed value with `attach_to: quote.overview.header` and `part: fetch_session`. It is
      derived from the page's fetch time in America/New_York and `config/finviz_market_calendar.yaml`:
      - `premarket` before 09:30;
      - `intraday` from 09:30 to 16:00 (13:00 on early-close days);
      - `after_close` afterwards;
      - `closed` on weekends and NYSE holidays.
    - `price_label` is still returned as printed.
    - **Calendar choice:** a holiday list in config, not a library. It adds no dependency (`exchange_calendars`
      brings pandas), is deterministic in tests and is reviewed once a year. The dates for 2026–2027 were computed
      from the NYSE rules and matched the official NYSE list on 2026-10-07; check each new year against nyse.com.
      - `tests/finviz/test_market_calendar.py` fails when the current year is missing.
      - The gateway adds a meta note when it falls back to weekends only.
    - Agent-facing trap: "While the market is open (price_session intraday) price is a live price delayed about 1
      minute; price_label is not reliable."
    - `check_capabilities.py` check 8 accepts either `from` (source cells) or `attach_to` (an output section), and
      its negative test covers a wrong `attach_to`.

11. **`get_news` limit and since_days** (owner, 2026-10-07):
    - `limit` defaults to 20, maximum 100.
    - `since_days` keeps the headlines of the last N × 24 h before the fetch.
    - The page is loaded once and trimmed afterwards.
    - `why_moving` is always returned, and `meta.notes` reports "n of 100 headlines".

12. **`get_analyst_ratings` and `get_insider` in v0** (owner, 2026-10-07). Both read the same page as `get_quote`
    (`shares_request_with`), so they cost no extra request when the page is cached.
    - Each has an optional `limit`: 1–20 for ratings, default 20 for insider transactions (maximum 40).
    - All 20 rating rows are returned, including the 10 behind the free "Show Previous Ratings" link, which are in
      the page.
    - "Hold → Buy" and "$550 → $610" are split into `rating_change_from/to` and `rating_price_target_from/to`
      (one key = one scalar).
    - The two blocks are **isolated**. A structure error there is stored with the cached page result, together with a
      masked debug copy, and fails only `get_analyst_ratings` or `get_insider`. `get_quote` and `get_news` keep
      working.
    - A missing table (uncovered stock, ETF) gives an empty list and a note.

13. **Elite-only filters are reported.** `list_filters` names the hidden filters in `meta.notes` ("Elite only, not
    available: After-Hours Close, After-Hours Change"). `describe_filter` on such a filter raises a `ValidationError`
    that says it is Elite only.

## Other choices (brief: "adjust names only with a reason")

- **Extra module `errors.py`.** The fetcher, parsers, rules and gateway all raise the typed errors, so the errors
  live in a module with no dependencies. The brief's layout lists no place for them.
- **v0 executes view 151 only.** The contract defines `run_screen` rows as custom columns. Header labels are not
  unique ("Dividend" is column 14 and column 75), so cells are mapped by position against the requested column
  ids. Other views get a `ValidationError` that points to `list_columns`. The ticker column (1) is always added,
  because the screen log and `missing_tickers` need it.
- **Cache hits are served while the circuit breaker is open.** The breaker refuses Finviz requests; a cached
  result costs no request.
- **Small additions to the contracts:**
  - `describe_filter` returns `options[{label, code, semantics}]`, which is the `options_*` schema.
  - `run_preset_screen` reports the total in `meta.total_results`.
  - `find_option` also accepts `{label: ...}` for list filters (the contract's trap says "match them by label").
- **Year inference for dates printed without a year:**
  - earnings: the year nearest to today (the last or the next report);
  - price, news and why-moving times: the latest date that is not after the fetch date;
  - after-hours quotes take the date of the main quote, and pre-market quotes take the fetch date.

## Consequences

- Adding a capability means four steps:
  1. a contract in `config/capabilities.yaml`;
  2. a parser for its page;
  3. a gateway method;
  4. a v0 flag, followed by `build_capabilities.py` and `check_consistency.py`.
- The tests guard the contracts. They pass only if every output key exists in the capability's outputs and every
  parsed fixture value equals the catalog example.
