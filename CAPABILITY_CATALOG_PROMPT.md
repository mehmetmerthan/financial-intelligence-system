# Capability Catalog — Task Brief

> Read this entire brief before acting. The Finviz mapping phase is complete; this brief starts the next, small phase.

## 1. Context and owner decisions

The Finviz map (`catalog/`, `docs/finviz/`) is complete and is the single source of truth. The owner has decided how AI agents will use Finviz:

1. **Agents never browse pages.** Pages are showcases and repeat the same data (home "Top Gainers" = a screener signal, home insider list = the Insider page). Agents ask for **data by question**, not by page.
2. **One gate.** All Finviz access will later go through a single Finviz service (code). It is **not** built in this phase.
3. **Two kinds of tools:**
   - **Fixed tools** (most agents): e.g. `get_quote(ticker)`, `get_news(ticker)`. They accept no Finviz codes; the agent needs no Finviz knowledge, only the tool description.
   - **Screener toolset** (one role only, the *screener specialist*): works step by step — sees filter names, asks for the options of the filters it chose, gets every code validated against the catalog (Finviz silently ignores unknown codes).
4. **One map, many views.** Role-specific views are generated from the catalog by script. No hand-maintained second map.

This phase turns the map into a **capability catalog**: what each tool takes, returns, where the data comes from and what it costs.

## 2. Scope

**In scope:** capability definitions, role views, screener tree, whole-site tree, generator and check scripts, docs.

**Out of scope:** the Finviz service or any HTTP/client code, implementations of the screener tools, agents, LLM code, MCP servers. **No page loads** (budget stays 238/400). If you believe a load is necessary, stop and ask.

## 3. Rules

- Name capabilities by the question or data, never by page (`get_market_overview`, not `get_home_page`).
- Every output field is a reference `<section_id>:<key>` that exists in the catalog. Do not invent fields.
- Outputs contain only `availability: free` fields. `free_visual` (deferred) and `elite_only` fields are listed separately as excluded.
- One page load may serve several capabilities (e.g. the quote Overview page holds snapshot, news, analyst ratings, insider). Record this as `shares_request_with` so the future service can cache.
- Keep prompt-facing files short: no option lists in trees; options are only reachable through `describe_filter`.
- Hand-edited sources live in `config/`; everything in `catalog/` and the new docs is generated. Scripts are deterministic and never swallow errors (existing rule).
- Communicate with the owner in Turkish.

## 4. Deliverables

### 4.1 Capabilities
Source `config/capabilities.yaml` → generated `catalog/capabilities.json` and `docs/finviz/capabilities.md`.

Each capability:
- `id`, `kind` (`fixed` | `screener`), `purpose` (one sentence), `answers` (the question it answers)
- `inputs`: name, type, required, validation (e.g. ticker format, allowed enum values)
- `outputs`: field references; shape (`record` | `list`, max rows)
- `sources`: section ids, URL pattern (from `url-grammar.md`), rendering (`static_html` | `embedded_json` | `xhr_json`)
- `requests_per_call`, `shares_request_with`
- `freshness` (how often the data changes, from the map), `limits` (rows, history length)
- `traps` (e.g. earnings date has no year; null tokens; unit conventions)
- `excluded_fields` (elite_only / free_visual)
- `v0`: true | false

Minimum set (merge or split if the catalog suggests a clearer grouping; justify in the doc):

| id | kind | v0 |
|---|---|---|
| `get_quote` (header, snapshot, profile; includes earnings date) | fixed | true |
| `get_news` (ticker news) | fixed | true |
| `get_analyst_ratings` | fixed | false |
| `get_insider` (one ticker) | fixed | false |
| `get_insider_market` (all tickers) | fixed | false |
| `get_filings` | fixed | false |
| `get_financials` (statement, period) | fixed | false |
| `get_short_interest` | fixed | false |
| `get_options` (expiry) | fixed | false |
| `get_market_news` | fixed | false |
| `get_market_overview` (home signals, futures, breadth) | fixed | false |
| `get_groups` (grouping, view) | fixed | false |
| `get_calendar` (earnings, dividends, economic) | fixed | false |
| `track_prices` (many tickers via screener `t=`; price, change, volume) | fixed | true |
| `run_preset_screen` (named screen from config) | fixed | true |
| `list_filters`, `describe_filter`, `find_option`, `list_signals`, `list_columns`, `build_screen`, `run_screen` | screener | false |

For the screener toolset, define contracts only: `find_option` takes a filter and an intent like `{operator: "<", value: 300, unit: "M$"}` and returns the matching code using option `semantics`; `build_screen` validates every code and returns the URL or a precise error.

### 4.2 Role views
Source `config/roles.yaml` → generated `catalog/role_views.json` and `docs/finviz/roles.md`. Roles (placeholders for future departments): `screener_specialist`, `news_analyst`, `fundamental_technical_analyst`, `insider_analyst`, `market_pulse`, `audit`. For each role: capabilities it may call and the prompt-facing files it receives.

### 4.3 Screener tree (for the screener specialist)
Generated `catalog/screener_tree.json` and two text renderings:
- `docs/finviz/screener-tree.stock.md` — default view: filters that apply to stocks and have free options (expected ~77), grouped by tab; each line: name, code prefix, one-line description, option count. Plus signals (name, code), views, column groups.
- `docs/finviz/screener-tree.full.md` — all 107 filters with elite and ETF markers.

### 4.4 Site tree (the floor plan)
Generated `catalog/site_tree.json` and `docs/finviz/site-tree.md`: the whole site as a hierarchy (area → section → block), each node with a one-line purpose, data category, availability, and the capability that serves it (`→ get_news`). Every free section is served by at least one capability or marked `not_served` with a reason (deferred, P3, etc.).

### 4.5 Scripts and checks
- `scripts/mapping/build_capabilities.py` generates everything above.
- `scripts/mapping/check_capabilities.py`, added to the consistency checks:
  - every output reference exists in the catalog and is `free`
  - every role capability exists
  - every free inventory section is served or explicitly `not_served`
  - screener tree counts match the catalog
  - approximate token size (characters / 4) of each prompt-facing file; target under 4,000 tokens for `screener-tree.stock.md` (shorten wording, not structure, if over)
  - a deliberate-error negative test proves the checks catch problems

### 4.6 Bookkeeping
Link the new files from `docs/finviz/README.md`; update `PROGRESS.md` and the "Current phase" line in `CLAUDE.md`.

## 5. Done when
- All deliverables exist and are generated by the scripts; a second run produces identical output.
- All checks pass, including the existing consistency checks and `verify_masking.py`.
- Final message to the owner in Turkish, at most 15 lines: number of capabilities (and which are v0), token sizes of the prompt-facing files, sections marked `not_served`, open questions.

Do not stop for approval unless something blocks you or a decision is genuinely ambiguous.
