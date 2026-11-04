# CLAUDE.md — finviz-map

## Purpose
An AI trading company built in measured stages (docs/00-vision.md). Exists today: the finviz.com map (`catalog/`,
`docs/finviz/`), the Finviz gateway (`src/company/services/finviz/`, `FinvizGateway`), the only way to query Finviz,
and the v0 prediction lab (`src/company/`, `company` command).

## Current phase
**Cohort c1 ended on 2026-10-22 (D48): no new c1 predictions; no `run-daily` or `measure` on `main`. Its closes to 22
October came from Alpaca (`scripts/c1_alpaca_backfill.py`, 2026-10-22); one more pass after the close on 29 October
measures its last 47 outcomes. Finviz moved its screener on 2026-10-21 (repair on the branch).** Before: v0 measurement ran from 2026-10-13 (cohort
`55154a9d7325192f`; live forward measurement only, D44); the owner starts each run (`company run-daily --go`) with an
explicit go; decision meeting ~17–20 November 2026.
State, daily routine, missed-day behaviour, freeze and history: docs/handoff.md.** v0 spec + "Built" section:
docs/versions/v0.md; finished brief and approved plan: `docs/history/briefs/V0_BUILD_PROMPT.md`. Done before
(docs/03-roadmap.md): Finviz map, capability catalog, Finviz gateway, repository cleanup, foundation docs. v0 never
trades; no broker code.
Ideas for later: coverage-report.md → "Notes for later phases". Yearly upkeep: `config/finviz_market_calendar.yaml`
(NYSE holidays).
**Branch `feat/news-fulltext-alpaca` (owner decision 2026-10-16; worktree `../finvizz-map-news` with its own `.venv`):
full news texts for the analyst (D45, D46) and Alpaca daily open and close with open-based measures (D47). It starts a
new cohort; it goes live only after a dry run, a rehearsal and the switch, each with its own go. Until then c1 runs on
`main` unchanged.** Branch state: docs/handoff.md §11.

## Start of every session
1. Read docs/handoff.md first, then this file, the active brief (none; finished: `docs/history/briefs/`),
   docs/finviz/PROGRESS.md and the foundation docs in order: docs/00-vision → 01-architecture → 02-glossary →
   03-roadmap → versions/v0 → decisions/.
2. Check page loads: `.venv/Scripts/python scripts/mapping/reqlog.py --status` (mapping budget + gateway loads).

## Architecture rules (docs/01-architecture.md §7, enforced by tests; reasons: docs/decisions/0002)
- Departments never import each other (only typed messages on the board); only LLM provider adapters import SDKs.
- HTTP clients only in the test's allowlisted network modules: fetcher.py, llm/providers/* and, on the branch,
  services/news/browser.py (the only module that drives a browser), services/news/edgar.py and services/prices/alpaca.py
  (0002 D32, widened 2026-10-16). Alpaca is market data only: no trading endpoint or client (a test checks it).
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
- **Owner decision 2026-10-16 (D45): the one exception is news reading.** The article pages behind the headlines may be
  read with a real browser that does not announce itself as automation (undetected-chromedriver, `services/news/`);
  still never: solving a CAPTCHA, logging in, paywall tricks, archive copies. Pop-ups only through their own buttons;
  robots.txt not read; a site that shows a bot check or refuses the connection is skipped for the rest of the run;
  `browser.mode` headless (without its giveaways; the daily mode, owner 2026-10-17) or visible; a bot check only on a
  challenge page, a 401 / 403 / 429 or a short page, walls first (owner decisions 2026-10-16); a page read in the
  browser is a full article only from 1,400 characters (2026-10-17). Finviz-hosted article pages go through
  FinvizGateway (`news_article`, own per-run budget; the first 403 / 429 / CAPTCHA stops them for the New York day
  without the circuit breaker, and the run reports it).
  Requests that are not Finviz loads go to `logs/web_requests.log`.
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
- **Permanent owner rule (2026-10-14): write everything in English:** replies and chat with the owner, reports and
  documents, commit messages and code comments. The rule does not change the system's own outputs: the Turkish
  daily report (and the weekly report, both from `departments/audit/reports.py`) and the CEO's `rationale_tr` field
  are part of the frozen measurement and stay as they are.
- **Permanent owner rule (2026-10-09): live actions need the owner's explicit go.** The owner runs Claude Code with
  bypass permissions, so these rules are the only brake.
  - No go needed: offline work (code, tests, docs, commits) and reading local files.
  - Explicit owner go needed, every time: any LLM API call (calibration run, first normal run, any live model test);
    any Finviz page load outside a normal scheduled run (`company verify-prices`, a live `--dry-run`, ad-hoc gateway
    calls); any news page, SEC EDGAR or Alpaca request outside a normal run; anything irreversible (deleting data or
    the database, rewriting git history, pushing); changing a value or decision the owner set (config decisions,
    D-records).
  - Never run a live command to test wiring; test offline (fixtures) or with `--help`.
  - In code (0002 D41): `company run-daily` (also with `--dry-run`), `measure`, `verify-prices` and `rehearsal`
    refuse with exit code 2 and do nothing unless `--go` is given, so testing a refusal path without `--go` is always
    harmless. Never pass `--go` unless the owner has said go for that specific run; only the scheduled task carries
    it.
  - When a go is needed: stop, ask in one line, and wait.
- **Permanent owner rule (2026-10-09): chain tests and commit with `&&`, never `;`. Never commit while tests are red.**
- **Measurement freeze (owner, 2026-10-14, until the decision meeting):** no change to prompts, output schemas,
  configs, `config/finviz_rules.yaml` or model settings, because any such change starts a new cohort. Only operational
  bug fixes that leave the cohort key and every agent-visible input unchanged are allowed (docs/handoff.md §4).

## Tooling
- Python 3.10.3 venv in `.venv` (deps in `pyproject.toml`; `pip install -e ".[test]"`); run with `.venv/Scripts/python`.
  Tests: `.venv/Scripts/python -m pytest` (offline, default); `-m live` opt-in (at most 10 page loads). The branch adds
  trafilatura, selenium and undetected-chromedriver (exact versions) and needs Google Chrome for news reading; tests
  never start a real browser (`tests/conftest.py` gives every test a fake one).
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
  rules, errors, screen_log, cli, mcp_server) · `config/finviz_gateway.yaml`, `config/finviz_rules.yaml` (the
  firm's universe: required_filters + row_bounds, 0002 D43), `config/finviz_market_calendar.yaml` · `tests/finviz/` ·
  runtime data in `data/` (cache, gateway state/lock, debug, screen_log.jsonl) · docs: `docs/gateway/README.md`,
  `docs/decisions/`, `docs/how-to/`.
- v0 company: `src/company/` — `core/` (messages, contracts, board, department, agent, runtime, clock, config,
  limits), `llm/` (gateway, budget = daily fuse, pricing, replay, schema, settings, providers/{anthropic, fake,
  fake_responders}), `services/` (database, memory, prices), `departments/{research,executive,audit}/` (agents/*.yaml,
  CLAUDE.md), `app.py` (composition root), `cli.py` (`company` command) · `prompts/` (versioned agent prompts) ·
  `config/company.yaml`, `config/mandate.yaml`, `config/llm.yaml` · docs: `docs/departments/`,
  `docs/how-to/schedule-daily-run.md` · tests: `tests/{core,llm,audit,departments,app,e2e}/`,
  `tests/test_architecture_company.py`, helpers in `tests/support/` · runtime data in `data/` (company.db, dryrun.db,
  backups/, reports/, verify-prices-*.json) and `logs/company.log`.
- Branch additions (2026-10-16): `services/news/` (settings, select, extract, browser, edgar, reader; `config/news.yaml`),
  `services/prices/alpaca.py` (`config/prices.yaml`), `services/web_log.py`, `departments/audit/bars.py`,
  `services/finviz/parsers/article.py`, prompt `research/news_analyst.v4.md`; schema 4 (`news_items`, `news_articles`,
  `open_outcomes`, `corporate_actions`, price sources in `price_bars`); tests `tests/news/`, `tests/prices/`,
  stored pages in `tests/data/news_pages/`; `logs/web_requests.log`, `data/edgar/`; owner guide
  `docs/how-to/add-alpaca-keys.md`.
