# CLAUDE.md — Catalyst Capital

## Purpose and current phase
An AI-agent firm that looks for US small caps likely to move sharply on real catalysts, built in measured stages
(docs/00-vision.md); it does not trade yet. **State, commands, open issues and the plan: docs/status.md.** Since
2026-11-04 (D50): one repository, one branch (`main`); cohort c1 has ended (D48); the measurement freeze is lifted.
Phase 2 (D51) is built: a $100 monthly LLM cap in code, prices no clock can lose, and the trade (open entry, exit rule,
costs) as the primary measure; the next live run opens cohort `78a0443ad95724e5`.

## Start of every session
1. Read docs/status.md, then this file. For depth: docs/00-vision → 01-architecture → 02-glossary → 03-roadmap →
   versions/v0 → decisions/ (0002: D1–D51).
2. Mapping page loads: `.venv/Scripts/python scripts/mapping/reqlog.py --status`.

## Architecture rules (docs/01-architecture.md §7, enforced by tests; reasons in docs/decisions/0002)
- Departments never import each other (typed messages on the board only); only LLM provider adapters import SDKs.
- HTTP clients only in the allowlisted modules: `services/finviz/fetcher.py`, `llm/providers/*`,
  `services/news/browser.py` (the only module that drives a browser), `services/news/edgar.py`,
  `services/prices/alpaca.py` (D32). Alpaca is market data only: no trading endpoint or client (a test checks it).
- Agent configs point to existing prompts, schemas, model profiles and tools; every department has a docs page.
- Tests run offline (fake LLM, recorded fixtures, a fake browser from `tests/conftest.py`); live tests are opt-in
  (`-m live`, at most 10 page loads).
- A change to anything an agent sees (prompts, output schemas, configs, `config/finviz_rules.yaml`, model settings,
  `docs/finviz/screener-tree.stock.md`, `docs/finviz/roles/*.md`, the catalog's presets and sort codes) starts a new
  cohort (D35). Make it deliberately, in its own commit, and say so. An edited prompt gets a new version file.

## Data-source rules
- **All Finviz access goes through FinvizGateway**; `finviz.com` appears only in `services/finviz/fetcher.py`. Agents
  call the gateway in-process; the MCP server serves interactive and external clients (D31). Exception: the closed
  mapping toolchain `scripts/mapping/`; any new page load there needs the owner's approval.
- Free, public Finviz only: no login, no account. Data a free user cannot see in the UI does not exist for us: never
  read, record or count it; fixtures mask it (`__ELITE_MASKED__`, `scripts/mapping/mask_hidden_data.py`) and
  `verify_masking.py` must pass. Never keep unmasked copies anywhere.
- One Finviz page load at a time, at least 4 s apart; the gateway adds a daily cap (500), a cache and a circuit
  breaker. No evasion (proxies, stealth, CAPTCHA solving). A CAPTCHA / 403 / 429 / unexpected 404: stop, record it in
  docs/finviz/README.md §7, ask the owner.
- The one exception is news reading (D45): article pages may be read with a real browser that does not announce
  itself; never solve a CAPTCHA, log in, bypass a paywall or use archive copies. Non-Finviz requests are logged in
  `logs/web_requests.log`.
- Truthfulness: every label, code and example comes from a captured fixture; unverifiable → `"status": "unverified"`;
  AI-written descriptions → `"description_source": "ai_unreviewed"`. Never paste full HTML into chat: save it to disk,
  analyse it with Python, print short summaries.

## Owner rules (permanent)
- **Live actions need the owner's explicit go, every time (2026-10-09).** Any LLM API call; any Finviz, news, SEC or
  Alpaca request outside a normal scheduled run; anything irreversible (deleting data or a database, rewriting git
  history, pushing); changing a value or decision the owner set. No go needed: offline work (code, tests, docs,
  commits) and reading local files. Never run a live command to test wiring: use fixtures or `--help`. `run-daily`,
  `measure` and `rehearsal` refuse without `--go` (D41); never pass `--go` without the owner's go for
  that run. When a go is needed: stop, ask in one line, and wait.
- **Scripts never swallow errors (2026-10-05):** every failed step is logged, appears in the end-of-run summary, and
  the script exits non-zero (also in Playwright snippets: no `.catch(() => {})`).
- **Tests, then commit (2026-10-09):** chain with `&&`, never `;`; never commit while tests are red. Before a commit:
  `.venv/Scripts/python -m pytest`; when the map, fixtures or catalog changed, also `scripts/mapping/`
  `check_consistency.py`, `check_capabilities.py`, `verify_masking.py`, `check_fixtures.py` (restore a timestamp-only
  change with `git checkout -- docs/finviz/fixture-health.md`).
- **English everywhere (2026-10-14):** replies, docs, commits, code comments. The system's Turkish outputs stay: the
  daily and weekly reports (`departments/audit/reports.py`), the CEO's `rationale_tr`, `aciklama_tr` fields and
  "Açıklama (TR)" columns.
- **Git:** one branch, `main`; push to `origin` only with the owner's go. `.gitattributes` `* -text` keeps files byte
  for byte: keep each file's line endings (many are CRLF, this one too; check `git ls-files --eol`). Git Bash
  `sed -i` turns CRLF into LF, so do not use it on CRLF files.

## Tooling
- Python 3.10.3 venv in `.venv` (`pip install -e ".[test]"`); run with `.venv/Scripts/python`. Google Chrome is needed
  for news reading. The project folder has a space in its path: quote it in shells and Task Scheduler.
- `.mcp.json`: Playwright MCP (mapping only; leave it unchanged) and `finviz` (the gateway's MCP server,
  docs/how-to/connect-finviz-mcp.md). MCP page loads: `browser_run_code_unsafe` with a 4 s wait before `page.goto`,
  then `.venv/Scripts/python scripts/mapping/reqlog.py --log <url> <status> mcp`.
- Layout: README.md; every doc: docs/README.md. Not in git: `.venv/`, `data/`, `logs/`; no test or check may depend on
  them.
