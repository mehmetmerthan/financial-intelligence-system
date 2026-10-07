# Finviz Site Mapping — Task Brief

> Read this entire brief before taking any action. This is the only task in this repository right now.

## 1. Context

This repository starts empty. Its sole purpose in this phase is to produce a **complete, accurate, machine-readable and human-readable map of finviz.com**: every page, section, table, field, filter, URL parameter and visual element.

Why: in later phases we will build an AI-agent-based stock research system that uses Finviz as its primary data source. Those agents will receive this map as their reference for *what exists on Finviz, where it is, what it looks like, and how to request it*. The code that fetches and parses Finviz will also be written from this map. The map must therefore be exhaustive, precise and verifiable — never guessed.

Our situation:
- We use the **free, public** version of Finviz. No account, no login.
- We may buy Finviz Elite later. Anything visible but locked for free users must be recorded and marked `elite_only`.
- The project owner is a software developer, not a finance expert.

## 2. Scope

**In scope:** discovering, capturing, extracting and documenting Finviz; writing small mapping scripts (capture, extraction, validation).

**Out of scope — do not do any of this, even partially:** trading logic, AI agents, LLM integration, databases, production scrapers or clients, APIs, dashboards. Do not design the future system. If you notice something that will matter later, write it in `docs/finviz/coverage-report.md` under "Notes for later phases" and move on.

The lists in this brief are a **minimum, not a limit**. If Finviz has something this brief does not anticipate, map it.

## 3. Ground rules

### Crawling etiquette (mandatory)
- One page load at a time. Never parallel.
- Minimum **4 seconds** between page loads (constant `MIN_DELAY_SECONDS` in scripts).
- Budget: at most **400 page loads** for the whole task, including MCP browsing. Log every load in `logs/requests.log` (timestamp, URL, HTTP status, source = `mcp` | `script` | `http_test`).
- Never load a URL again if a capture of it already exists (cache by URL).
- No evasion: no proxies, no IP rotation, no stealth plugins, no CAPTCHA solving, no login. A normal desktop browser User-Agent is fine.
- If you hit a CAPTCHA, 403, 429, or a 404 on a page that should exist: stop, record it in `PROGRESS.md`, and ask the owner how to proceed.

### Context and token hygiene
- Never paste full page HTML into the conversation. Save pages to disk and analyze them with Python scripts (BeautifulSoup/lxml); print only concise summaries.
- Use the **Playwright MCP** (call it by name) for interactive exploration: navigation, clicking tabs, accessibility snapshots, inspecting network requests. Use **Python Playwright scripts** for bulk capture.

### Truthfulness
- Every field name, option, code and example value must come from a captured page. Do not rely on prior knowledge of Finviz.
- If something cannot be verified, mark it `"status": "unverified"` with a note. Never invent.
- Descriptions you write are AI-written: mark them `"description_source": "ai_unreviewed"`.

### Resumability
- This is a long task. Keep `docs/finviz/PROGRESS.md` current: checklist per phase, what is done, what is next, decisions made, sample tickers chosen, page loads used so far.
- At the start of every session, read `CLAUDE.md`, this brief and `PROGRESS.md` before doing anything else.

### Language
- All repository files in English, **except** `aciklama_tr` fields and "Açıklama (TR)" columns: short, plain-language Turkish explanations for the owner.
- Communicate with the owner in chat **in Turkish**.

## 4. Sample tickers

- **Large cap:** `MSFT`.
- **Small cap:** pick one using the screener: US-listed common stock, market cap below $300M, price above $1, average volume above 200K, at least one news item in the last 7 days. Prefer one that also shows short interest and options data. Record the ticker and the reason in `PROGRESS.md`.
- **ETF:** `SPY` — only to document how an ETF quote page differs (priority P2).

Record the capture date for all examples. Empty or missing data for the small cap (no analyst ratings, no options, many "-" values) is a finding: document it, because our target stocks are small caps.

## 5. Conventions

### 5.1 Data categories
Every field gets exactly one category:

| category | meaning |
|---|---|
| `snapshot` | company profile and key metrics (valuation, profitability, ownership, technical metrics shown as numbers) |
| `price_history` | historical prices and volume |
| `news` | news headlines and articles |
| `analyst_ratings` | upgrades, downgrades, price targets |
| `insider_trading` | transactions by company insiders |
| `financial_statements` | income statement, balance sheet, cash flow, etc. |
| `short_interest` | short interest, short float and their history |
| `options` | option chains and related metrics |
| `sec_filings` | SEC filing lists |
| `sector_group_performance` | sector, industry and other group aggregates |
| `calendar` | earnings, economic, dividend and other event calendars |
| `market_overview` | indices, futures, market-wide breadth and movers |
| `other` | anything else (explain in `notes`) |

### 5.2 Value types
`integer`, `decimal`, `percent`, `currency`, `number_with_suffix` (K/M/B/T), `date`, `datetime`, `time`, `range` (e.g. `344.79 - 555.45`), `change_arrow` (e.g. `$550 → $610`), `text`, `text_list`, `enum` (list every observed value), `boolean`, `url`, `ticker`, `ticker_list`.

Also record the null token (e.g. `-`) and any formatting traps: colors meaning up/down, parentheses for negatives, footnote markers, abbreviations.

### 5.3 Field record (catalog JSON)
```json
{
  "section_id": "quote.overview.snapshot",
  "label": "Market Cap",
  "key": "market_cap",
  "example_large": "3842.94B",
  "example_small": "<real value captured from the small-cap page>",
  "value_type": "number_with_suffix",
  "unit": "USD",
  "null_token": "-",
  "data_category": "snapshot",
  "availability": "free",
  "also_available_in": ["screener.custom_column:<id>"],
  "description_en": "Total market value of the company's shares.",
  "aciklama_tr": "Şirketin borsadaki toplam değeri.",
  "description_source": "ai_unreviewed",
  "status": "verified",
  "notes": ""
}
```
- `key`: a stable snake_case English key you propose; unique within its section.
- `availability`: `free` | `elite_only` | `login_required`.
- `also_available_in`: every other place where the same data appears (a screener column ID, another page or tab). **This is essential**: it tells future agents the cheapest place to get each piece of data.
- `description_en` and `aciklama_tr`: under 20 words each.

### 5.4 Section IDs
Dotted, lowercase ids, used in file names: `home`, `screener`, `quote.overview.snapshot`, `quote.overview.analyst_ratings`, `quote.financials.income_statement`, `news.market`, `groups.sector.performance`, etc.

## 6. Deliverables

### 6.1 Repository layout
```
.
├── CLAUDE.md
├── FINVIZ_MAPPING_PROMPT.md          # this brief (keep it)
├── pyproject.toml
├── .mcp.json                          # may exist (Playwright MCP config) — do not edit
├── config/
│   └── capture_targets.yaml           # every URL/state to capture, derived from the inventory
├── scripts/mapping/
│   ├── capture_pages.py               # polite bulk capture → fixtures (HTML + screenshot)
│   ├── extract_fields.py              # fixtures → catalog/sections/*.json
│   ├── extract_screener_catalog.py    # screener fixtures → catalog/screener/*.json
│   └── validate_screener_codes.py     # sampled check that filter codes take effect
├── fixtures/finviz/<section_id>/<name>__<YYYY-MM-DD>.html (+ .png)
├── catalog/                           # machine-readable map
│   ├── index.json                     # list of sections, files, counts, capture date
│   ├── screener/                      # filters, signals, sort_options, views, columns (.json)
│   └── sections/<section_id>.json     # field records (section 5.3)
├── logs/requests.log
└── docs/finviz/
    ├── README.md                      # entry point (see Phase 5)
    ├── PROGRESS.md
    ├── site-inventory.md
    ├── url-grammar.md
    ├── data-categories.md
    ├── screener/                      # filters.md, signals.md, views-and-columns.md
    ├── sections/<section_id>.md
    ├── visual-elements.md
    └── coverage-report.md
```

### 6.2 Section document template (`docs/finviz/sections/<section_id>.md`)
1. Name, section_id, one-sentence purpose (what question does this section answer?).
2. How to reach it (UI path) and URL pattern; every URL parameter with its observed values; redirects and alternate URL forms (e.g. `/quote.ashx?t=` vs `/stock?t=`).
3. Rendering and fetchability: `static_html` | `js_rendered` | `xhr_json`. If data arrives from an internal JSON/XHR endpoint, record the endpoint, its parameters and the response shape. Result of the plain-HTTP fetch test (Phase 2).
4. Availability: free / elite_only / login_required, and what exactly is locked.
5. Structure: the blocks and tables on the page, with row and column counts.
6. Fields table: `Label | Key | Example (MSFT) | Example (small cap) | Type | Category | Açıklama (TR)`.
7. Pagination, sorting, limits, history length (how many news items, how many years of financials, etc.).
8. Visual elements (charts, maps, images): what they show, image URL pattern if any, where the same data is available as numbers, status `not_used`. We will **not** parse or analyze images in this project phase; only document them.
9. Differences between small cap and large cap; ETF differences where relevant.
10. Parsing notes: stable selectors, quirks, formatting traps.
11. Fixture paths.
12. Open questions.

## 7. Workflow

### Phase 0 — Setup
- Confirm the Playwright MCP tools are available in this session. If not, stop and tell the owner (in Turkish) how to add it, then restart Claude Code:
  - macOS/Linux/WSL: `claude mcp add --scope project playwright -- npx -y @playwright/mcp@latest`
  - Native Windows: `npx` must be wrapped with `cmd /c`. Create `.mcp.json` in the repo root with `{"mcpServers": {"playwright": {"command": "cmd", "args": ["/c", "npx", "-y", "@playwright/mcp@latest"]}}}`.
- Create a minimal Python project (Python 3.10.3). Dependencies: `playwright`, `beautifulsoup4`, `lxml`, `pyyaml`, `httpx`. Run `playwright install chromium`.
- Create `CLAUDE.md` (under 60 lines): purpose of the repo, "current phase = Finviz mapping only", a summary of the ground rules, pointers to this brief and `PROGRESS.md`.
- Create `docs/finviz/PROGRESS.md` with a checklist of all phases.

### Phase 1 — Site inventory (Playwright MCP)
- Open the home page and enumerate the entire navigation: every top-level menu, every dropdown/submenu item, header and footer links.
- For each area, enumerate its sub-pages, tabs, views and URL variants.
- Open the quote page for `MSFT` and enumerate every tab and every block on each tab.
- Choose the small-cap sample ticker (section 4).
- Assign priorities:
  - **P1 — map in depth:** quote page (all tabs), screener, home page, news, insider trading, groups, calendar(s).
  - **P2 — map in depth if budget allows:** maps, futures / market overview pages, ETF quote page differences.
  - **P3 — shallow (one paragraph + URL):** forex, crypto, portfolio, backtests, alerts, pricing/account pages, anything requiring login.
- Output `docs/finviz/site-inventory.md` (table: section_id, name, URL pattern, parent, priority, availability, notes) and `config/capture_targets.yaml`.
- **CHECKPOINT: stop. Present a short Turkish summary of the inventory and the planned number of page loads to the owner. Wait for approval before Phase 2.**

### Phase 2 — Rendering and network analysis
- For one representative URL of each page type, use the Playwright MCP to list the network requests made during load and during interactions (e.g. switching the financials period, selecting an options expiration). If data arrives as JSON, record endpoint, parameters and response shape (keys plus a short excerpt only).
- For each page type, make **one** plain HTTP GET from Python (`httpx`, normal desktop browser User-Agent). Record status code and whether the key data is present in the raw response. One attempt only; if blocked, record it and continue.
- Record results in each section document and in `url-grammar.md`.

### Phase 3 — Capture (script)
- `scripts/mapping/capture_pages.py`: reads `capture_targets.yaml`; loads each target with Python Playwright (headless Chromium); waits for content; saves full HTML and a full-page screenshot to `fixtures/finviz/<section_id>/<name>__<YYYY-MM-DD>.html|.png`; enforces delay, budget and cache; logs every request.
- For tabs or modes that change without changing the URL (JS-driven), capture each state (click, then save) and document how the state is selected.

### Phase 4 — Extraction (scripts)
- `scripts/mapping/extract_fields.py`: fixtures → `catalog/sections/<section_id>.json`. Extract labels and example values **programmatically** from the fixtures; then add keys, types, categories, availability, cross-references and descriptions.
- `scripts/mapping/extract_screener_catalog.py`: screener fixtures → `catalog/screener/*.json`. It must be re-runnable on future fixtures so that site changes can be detected by diff (sorted, stable output).

### Phase 5 — Documentation
- Section documents (template 6.2), screener documents (section 8), `url-grammar.md` (every URL parameter across the site), `data-categories.md`, `visual-elements.md`.
- `docs/finviz/README.md`, the entry point, must contain:
  1. Purpose of the map and the capture date.
  2. How to read it: files, conventions, value types, null tokens.
  3. **Coverage matrix:** data_category × sections where it is available. For each category mark the **cheapest bulk source** (many tickers in one page, e.g. a screener view) and the **deepest per-ticker source**.
  4. **"How an AI agent should use this map":** a short procedure — question → data category → coverage matrix → section document → field keys → URL pattern.
  5. Known limitations.

### Phase 6 — Validation
- `scripts/mapping/validate_screener_codes.py`: for each screener filter, test exactly **one** option: load the screener with only that filter and compare the total result count to the unfiltered total. Report filters whose count did not change (the code may be silently ignored). Respect the delay and the page budget; if the remaining budget is insufficient, ask the owner first.
- Consistency checks: every field in the docs exists in the catalog JSON and vice versa; every inventory item is mapped or explicitly marked skipped with a reason; every `also_available_in` reference points to something that exists.

### Phase 7 — Coverage report and handoff
- `docs/finviz/coverage-report.md`: what is mapped (counts per section), what is not and why, elite_only items, blocked pages, unverified items, notes for later phases, open questions for the owner.
- Final message to the owner in Turkish: a 10–15 line summary.

## 8. Screener requirements
- **Filters:** every filter on every filter tab (Descriptive, Fundamental, Technical, any others such as News or ETF, and "All"): tab, label, URL code prefix, every option with its exact label and full code, whether a custom range input exists and its syntax, availability.
- **Signals:** every signal with label and code.
- **Sort options:** every option and the ascending/descending syntax.
- **Views:** every view with its code and its columns, with example values from the `MSFT` row and the small-cap row (use a ticker parameter if one exists).
- **Custom view columns:** the complete list of selectable columns with their numeric IDs, each cross-referenced to the matching quote-page field (`also_available_in` in both directions).
- **URL grammar:** every parameter observed (filters, signal, order, view, columns, tickers, pagination, etc.), how multiple filters combine, rows per page and pagination step, the total-count text and how to parse it.
- Mark any filter, view or option that is elite_only.

## 9. Quote page requirements
- Every tab (e.g. Overview, Short Interest, Financials, Options, Latest Filings, and any others found) for `MSFT` and the small cap; `SPY` differences at P2.
- **Overview:** the full snapshot table (every field), company description/profile, analyst ratings table, news table, insider trading table, and every other block present (peers, ETF holders, etc.).
- **Financials:** every statement type, every period mode (annual, quarterly, TTM), every row label (line item) with example values, how many periods are shown, how the mode is switched.
- **Options:** how expirations are selected, all chain columns, calls vs puts layout.
- **Short Interest:** columns and how much history is shown.
- **Latest Filings:** columns, form types observed, link format.
- **Charts:** document as visual elements (template 6.2, item 8).

## 10. Definition of done
- [ ] Every inventory item is mapped (P1/P2), documented shallowly (P3), or marked skipped with a reason.
- [ ] Every quote-page tab is mapped with real examples for both sample tickers.
- [ ] Screener: 100% of filters with all options and codes; signals; sort options; views with columns; custom columns with IDs; URL grammar.
- [ ] Every field record has key, examples, type, category, availability, EN/TR descriptions and status.
- [ ] README contains the coverage matrix and "How an AI agent should use this map".
- [ ] Mapping scripts are re-runnable and documented (usage notes at the top of each file).
- [ ] A fixture exists for every captured page or state.
- [ ] Request log is complete and the page budget was respected.
- [ ] `coverage-report.md` is complete and `PROGRESS.md` shows every phase done.