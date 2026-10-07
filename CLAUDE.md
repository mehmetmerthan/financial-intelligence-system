# CLAUDE.md — finviz-map

## Purpose
An AI trading company built in measured stages (docs/00-vision.md). Exists today: the finviz.com map (`catalog/`,
`docs/finviz/`) and the Finviz gateway (`src/company/services/finviz/`, `FinvizGateway`), the only way to query Finviz.

## Current phase
**Foundation docs done (2026-10-08); next: build v0 (docs/versions/v0.md).** Done before (docs/03-roadmap.md): Finviz
map, capability catalog, Finviz gateway (library + CLI + MCP server, 13 v0 capabilities), repository cleanup. Until the
v0 build starts, agents, LLM calls, databases and schedulers stay out of scope; v0 never trades. Ideas for later:
coverage-report.md → "Notes for later phases". Yearly upkeep: `config/finviz_market_calendar.yaml` (NYSE holidays).

## Start of every session
1. Read this file, the active brief (none yet; finished: `docs/history/briefs/`), docs/finviz/PROGRESS.md and the
   foundation docs in order: docs/00-vision → 01-architecture → 02-glossary → 03-roadmap → versions/v0 → decisions/.
2. Check page loads: `.venv/Scripts/python scripts/mapping/reqlog.py --status` (mapping budget + gateway loads).

## Architecture rules (docs/01-architecture.md §7, enforced by tests; reasons: docs/decisions/0002)
- Departments never import each other (only typed messages on the board); only LLM provider adapters import SDKs.
- HTTP clients only in the test's allowlisted network modules: today fetcher.py and llm/providers/* (0002 D32).
- Agent configs point to existing prompt files, schemas, model profiles and tools; every department has a docs page.
- Tests run offline (fake LLM, recorded Finviz fixtures); live tests are opt-in and request-limited.

## Ground rules (summary; the briefs in `docs/history/briefs/` are authoritative)
- **All Finviz access goes through FinvizGateway; no other module may call Finviz.** `finviz.com` appears only in
  `src/company/services/finviz/fetcher.py`. In-system agents call the gateway in-process; MCP serves interactive and
  external AI clients (0002 D31). Exception: the closed mapping toolchain `scripts/mapping/` (capture_pages, http_test,
  validate_screener_codes, probe_screener) - any new page load there needs the owner's approval.
- Free, public Finviz only. No login, no account. Availability values: `free`, `free_visual` (shown only as chart/map;
  numeric use needs an owner decision), `elite_only`, `login_required`.
- One page load at a time; >= 4 s between loads (`MIN_DELAY_SECONDS` in `scripts/mapping/common.py`).
- Budget: 400 page loads total for mapping (MCP + scripts + HTTP tests). Every load is logged in `logs/requests.log`
  (timestamp, URL, status, source = mcp | script | http_test | gateway; not in git). The 239 mapping loads are frozen in
  `docs/history/mapping-requests.log` (in git); `common.read_log()` merges both. Owner decision 2026-10-07: gateway
  loads (`source=gateway`) are not in the 400 budget; the gateway has its own daily cap (500 per America/New_York day,
  `config/finviz_gateway.yaml`), 4 s delay, file lock, 3-minute parsed-result cache and a circuit breaker (403 / 429 /
  CAPTCHA → 30 min).
- Cache by URL: never reload a URL whose capture already exists (mapping fixtures; the gateway caches parsed results).
- No evasion (proxies, stealth, CAPTCHA solving). CAPTCHA / 403 / 429 / unexpected 404 → stop, record in PROGRESS.md,
  ask the owner.
- Never paste full HTML into chat; save to disk, analyze with Python, print short summaries.
- **Permanent owner rule (2026-10-05): scripts never swallow errors silently.** Every failed step is logged, appears in
  the end-of-run summary, and the script exits with a non-zero code (this also applies to Playwright MCP snippets: no
  `.catch(() => {})`).
- Truthfulness: every label/code/example comes from a captured fixture. Unverifiable → `"status": "unverified"`.
  AI-written descriptions → `"description_source": "ai_unreviewed"`.
- Owner rule (2026-10-05): data a free user cannot see in the UI does not exist for us, even if a JSON/XHR endpoint
  returns it. Note it as a finding, never record its values as examples, never count it as usable; mark those fields
  `elite_only`.
- **Permanent owner rule (2026-10-05): parsers and scripts must not read any data that the free UI does not display;
  data outside the visible range is treated as non-existent.** Such values are replaced by `__ELITE_MASKED__` in every
  fixture and saved API body (keys and array lengths kept) by `scripts/mapping/mask_hidden_data.py`;
  `scripts/mapping/verify_masking.py` must pass. Never keep unmasked copies anywhere (incl. `.playwright-mcp/`,
  scratchpad, browser cache). The gateway caches parsed visible values only (no HTML); a page that fails to parse is
  masked before it is saved to `data/debug/`.
- Repo files in English, except `aciklama_tr` fields / "Açıklama (TR)" columns (Turkish).
- Chat with the owner in Turkish.

## Tooling
- Python 3.10.3 venv in `.venv` (deps in `pyproject.toml`; `pip install -e ".[test]"`); run with `.venv/Scripts/python`.
  Tests: `.venv/Scripts/python -m pytest` (offline, default); `-m live` opt-in (at most 10 page loads).
- `.mcp.json`: Playwright MCP (leave unchanged) + `finviz` (gateway MCP server, docs/how-to/connect-finviz-mcp.md).
- MCP page loads: navigate via `browser_run_code_unsafe` with a 4 s wait before `page.goto`,
  then log with `.venv/Scripts/python scripts/mapping/reqlog.py --log <url> <status> mcp`.

## Layout
- Root: README.md, CLAUDE.md, `.env.example` (copy to `.env`, never committed), .mcp.json, pyproject.toml.
- Git: local only, never push. `.gitattributes` `* -text` keeps files byte-for-byte; keep each file's line endings. Not
  in git (stay on disk): `.venv/`, `data/`, `logs/`, `.playwright-mcp/`, caches. No test or check may depend on them;
  checks read the frozen mapping logs in `docs/history/` (mapping-requests.log, mapping-script-runs.log,
  mapping-mcp-network.txt).
- `docs/`: README.md (index) · 00-vision, 01-architecture, 02-glossary, 03-roadmap · versions/ · decisions/ · finviz/ ·
  gateway/ · how-to/ · history/ (briefs/, cleanup.md, frozen logs) · cleanup/inventory.md.
- `config/`: capture_targets, field_blocks, glossary/*.yaml (field keys, types, EN/TR texts), screener_filters (filter
  texts, applies_to evidence), section_docs + visual_elements (doc narratives), capabilities + roles + site_tree
  (capability catalog → build_capabilities, check_capabilities).
- Pipeline (offline): extract_screener_catalog → extract_fields → build_docs → build_capabilities → check_consistency.
- `scripts/mapping/`: frozen mapping toolchain (pipeline above, helpers and checks; usage at the top of each file); with
  page loads: capture_pages, http_test, validate_screener_codes.
- Fixtures: `fixtures/finviz/<section_id>/<name>__<YYYY-MM-DD>.html|.png`; `kind` in manifest.json: `rendered_dom` |
  `raw_http`. Masking rules: docs/finviz/masking-rules.md.
- `catalog/` (index, screener/, sections/, capabilities, role_views, screener_tree, site_tree) · `docs/finviz/` (README
  = entry point; PROGRESS; capabilities, roles/, screener-tree.*, site-tree; map docs).
- Gateway: `src/company/services/finviz/` (gateway, catalog, screener_tools, fetcher, parsers/, normalize, models,
  rules, errors, screen_log, cli, mcp_server) · `config/finviz_gateway.yaml`, `config/finviz_rules.yaml`
  (required_filters), `config/finviz_market_calendar.yaml` · `tests/finviz/` · runtime data in `data/` (cache, gateway
  state/lock, debug, screen_log.jsonl) · docs: `docs/gateway/README.md`, `docs/decisions/`, `docs/how-to/`.
