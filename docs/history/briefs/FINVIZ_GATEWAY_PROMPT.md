# Finviz Gateway — Task Brief

> Read this entire brief before acting. The Finviz map and the capability catalog are complete. This phase builds the **Finviz gateway**: the single layer through which AI agents query Finviz.

## 1. Context and owner decisions

- **Contract source:** `catalog/capabilities.json` (generated from `config/capabilities.yaml`). Every gateway method implements one capability; inputs, outputs, traps and limits come from there. Do not invent fields.
- **AI chooses the filters.** There is no fixed screen. A research agent builds its own screen with the screener toolset. Therefore the screener toolset is in v0 scope: set `v0: true` for `list_filters`, `describe_filter`, `find_option`, `list_signals`, `list_columns`, `build_screen`, `run_screen` in `config/capabilities.yaml` and regenerate.
- **Mandatory rules exist but are empty.** `config/finviz_rules.yaml` holds `required_filters: []` (filter codes added to every executed screen). Empty by default; validated against the catalog at startup; every screen result reports which mandatory filters were applied.
- **Every executed screen is logged** so we can later learn which screens produced good predictions.
- **One gate, three access paths:** a Python library (future agents), a CLI (owner tests), an MCP server (connect Claude to the gateway and talk to it in plain language).

## 2. Scope

**Build:** the v0 capabilities — screener toolset (7) plus `get_quote`, `get_news`, `track_prices`, `run_preset_screen`.

**Do not build:** other capabilities (they stay in the catalog), agents, LLM calls, databases, schedulers, trading. Do not change the map except the `v0` flags above.

## 3. Package layout

Use the Python version already configured in `pyproject.toml`. Code in English. Adjust names only with a reason written in the decision record.

```
src/company/services/finviz/
  __init__.py          # exports FinvizGateway, models, errors
  gateway.py           # FinvizGateway: the only public entry point, one method per capability
  catalog.py           # read-only loading of catalog/*.json; lookups and validation
  screener_tools.py    # list_filters, describe_filter, find_option, list_signals, list_columns, build_screen (no network)
  fetcher.py           # the only module that does HTTP
  parsers/screener.py  # result table + "#1 / N Total"
  parsers/quote.py     # header, snapshot, profile, news, why_moving
  normalize.py         # value conversion per catalog value_type
  models.py            # pydantic output models (field keys from the catalog)
  rules.py             # mandatory rules, Elite/visible-data guards
  screen_log.py        # ScreenLogStore interface + JSON Lines implementation
  cli.py               # `finviz` command
  mcp_server.py        # MCP server over FinvizGateway
config/finviz_gateway.yaml   # delays, cache TTLs, timeouts, caps, paths
config/finviz_rules.yaml     # required_filters: []
tests/finviz/
```

## 4. Requirements

### 4.1 Fetcher (the only HTTP code)
- `httpx`, normal desktop browser User-Agent, timeouts from config.
- **One request at a time across processes** (CLI and MCP server may run together): a file lock plus a minimum delay between requests (default 4 s, config).
- **Disk cache by URL** with TTLs from config (default 3 minutes; Finviz free pages refresh about every 3 minutes). This is how `get_quote` and `get_news` share one page load (`shares_request_with`). Every result says whether it came from cache.
- **Retries** only for network errors and 5xx, with backoff, limited count.
- **Block handling:** on 403, 429 or CAPTCHA, raise `BlockedError` immediately, no retry, and open a **circuit breaker**: the gateway refuses all requests for a cooldown (default 30 minutes, config) and says why.
- **Daily request cap** (default 500, config) and per-call page limits from the contracts, so a looping agent cannot hammer Finviz.
- Append every request to `logs/requests.log` with `source=gateway`.

### 4.2 Parsing and normalisation
- Parsers read **only data visible in the free UI** (the masking rule in CLAUDE.md). Never read embedded JSON beyond what the page displays.
- Convert values by `value_type`: K/M/B/T suffixes, percents, currency, null tokens (`-`, `—`), two-value cells as documented.
- `earnings_date`: return an ISO date, the timing (before open / after close when shown) and `earnings_is_upcoming` computed against today in America/New_York.
- News: propagate the date printed only on the first headline of each day; resolve "Today"; return timezone-aware datetimes (America/New_York).
- If the page structure does not match the catalog, raise `ParseError` (never return partial data silently) and save the page to `data/debug/` after masking it with the existing masking script.

### 4.3 Validation and rules
- Every filter, signal, sort, view, column code is validated against the catalog before any request. Unknown → error with the nearest valid options. Elite-only → error. Two options of one filter → error. Finviz ignores unknown codes silently, so nothing unvalidated is ever sent.
- `required_filters` are appended to every `run_screen` and `run_preset_screen`; a conflict with a caller's option of the same filter is an error.
- `track_prices` always returns `missing_tickers` (verified: Finviz drops unknown tickers silently).

### 4.4 Outputs
- Agent-facing outputs use **catalog field keys**, never Finviz labels or column ids.
- Every result carries `meta`: capability, source URL(s), fetched_at, from_cache, requests used.
- Errors are typed (`ValidationError` with input/value/problem/suggestions, `BlockedError`, `ParseError`, `CapExceededError`) and readable by an AI so it can correct itself.

### 4.5 Screen log
Every `run_screen` and `run_preset_screen` call is recorded: timestamp, optional `caller` id, filters, signal, sort, columns, mandatory filters applied, URL, total count, returned tickers, pages, from_cache. Store as JSON Lines in `data/screen_log.jsonl` behind the `ScreenLogStore` interface so a database can replace it later.

### 4.6 CLI
Entry point `finviz` (and `python -m company.services.finviz.cli`, which must work on Windows). Commands: `filters`, `describe <prefix>`, `find <prefix> --op --value --unit`, `signals`, `columns`, `screen --filter ... [--signal] [--sort] [--desc] [--columns] [--pages]`, `preset <name>`, `quote <TICKER>`, `news <TICKER>`, `prices <T1,T2,...>`, `health`. Readable tables by default, `--json` for raw output.

`health` uses about two requests: `get_quote(MSFT)` plus a one-page screen. It checks that every expected key is parsed and exits non-zero on any problem.

### 4.7 MCP server
- Official MCP Python SDK, stdio transport.
- One tool per v0 capability; tool names equal capability ids; input schemas from the contracts; descriptions from the agent-facing role text (no service traps, no Finviz codes for fixed tools).
- Expose `docs/finviz/screener-tree.stock.md` as an MCP resource so a model can read the filter overview.
- Add the server to the project `.mcp.json` next to the existing Playwright entry, using the project's virtual-environment Python. Document how to connect Claude Desktop and Claude Code (Windows paths included) in `docs/how-to/connect-finviz-mcp.md`.

## 5. Tests
- **Offline** (default): parsers run on the existing fixtures (MSFT, TDUP, KOSS, SPY). The catalog's example values are the test oracle: parsed values must equal the catalog examples.
- Screener tools: unknown code, Elite option, two options of one filter, required_filters merge and conflict, `find_option` exact match and nearest-options error.
- Contract tests: every output key of every v0 method exists in that capability's outputs; agent-facing descriptions of fixed tools contain no Finviz codes.
- Fetcher with a fake transport: delay, cross-process lock, cache hit, retry, `BlockedError` plus circuit breaker, daily cap.
- Architecture tests: only `fetcher.py` imports `httpx`; nothing outside the package calls Finviz URLs.
- **Live** tests are opt-in (`-m live`) and use at most 10 requests.

## 6. Documentation and bookkeeping
- `docs/gateway/README.md`: what the gateway is, the v0 tools, how to call it from Python, CLI and MCP, limits and safety rules.
- `docs/decisions/0001-finviz-gateway.md`: one gate; AI chooses filters; empty mandatory rules; screen log as JSON Lines now, database later; MCP as the AI access path.
- `CLAUDE.md`: add the rule "All Finviz access goes through FinvizGateway; no other module may call Finviz." Update "Current phase". Update `PROGRESS.md`.

## 7. Final live check (at most 15 requests)
Run `finviz health`, then one AI-style flow from the CLI: list filters → `find_option` for a market-cap intent → `build_screen` with 3–4 filters of your choice → `run_screen` (1 page) → `quote` and `news` for the first result (must cost one page load thanks to the cache) → `prices` for the first five results plus one fake ticker (must appear in `missing_tickers`).

## 8. Done when
- All offline tests pass; the existing consistency checks and `verify_masking.py` still pass.
- The live check succeeds within its request limit.
- Final message to the owner in Turkish, at most 15 lines: what was built, three commands to try, how to connect the MCP server, test results, live-check results, open questions.

Do not stop for approval unless something blocks you or a decision is genuinely ambiguous.
