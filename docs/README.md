# Documentation index

Start with [`status.md`](status.md) (current state, how to run it, open issues, the plan), then
[`../CLAUDE.md`](../CLAUDE.md). Several docs are generated: by `scripts/mapping/build_docs.py`, by
`build_capabilities.py` and by the checks. Edit their sources in `config/`, not the generated `.md` files.

## Start here (foundation docs)

| # | Doc | What it is |
|---|---|---|
| 0 | [status.md](status.md) | Current state, results so far, commands and routine, known issues, next steps |
| 1 | [00-vision.md](00-vision.md) | Purpose, core hypothesis, what we avoid, stage gates |
| 2 | [01-architecture.md](01-architecture.md) | Company model, design principles, memory, technical architecture, architecture rules |
| 3 | [02-glossary.md](02-glossary.md) | Company concepts ↔ code names, finance terms (with Turkish) |
| 4 | [03-roadmap.md](03-roadmap.md) | Done, v0, what comes next, v0.5, v1, v2, v3 |
| 5 | [versions/v0.md](versions/v0.md) | v0 specification (the prediction lab) |
| 6 | [decisions/](decisions/) | Decision records: [0001 Finviz gateway](decisions/0001-finviz-gateway.md), [0002 foundation decisions](decisions/0002-foundation-decisions.md) (D1-D66; D50: one repository, freeze lifted, budget, requests; D66: the trading idea shelved after an independent audit) |

## The company (v0)

| Doc | What it is |
|---|---|
| [departments/research.md](departments/research.md) | Research: screener specialist (step 3) and news analyst (step 4) |
| [departments/executive.md](departments/executive.md) | Executive: the CEO's decision (step 5) |
| [departments/audit.md](departments/audit.md) | Audit: prices, outcomes, random baseline, reports |
| [departments/risk.md](departments/risk.md) | Risk: dilution, delisting, reverse-split, liquidity and contract-news flags; vetoed candidates are not assessed (step 8, D55, D60, D64) |
| [how-to/schedule-daily-run.md](how-to/schedule-daily-run.md) | Windows Task Scheduler for `company run-daily` (15:05 Istanbul), exit codes |
| [how-to/setup-env.md](how-to/setup-env.md) | Owner guide: `.env` (Anthropic key, Alpaca market-data keys, SEC contact) |
| [how-to/ask-the-firm.md](how-to/ask-the-firm.md) | `company ask "<request>" --go`: the firm on your request (D54) |
| [lab.md](lab.md) | The Lab: `company lab fetch --go` and `company lab study`, event studies of the firm's trade (D56) |

## Finviz map (`finviz/`)

| Doc | What it is |
|---|---|
| [finviz/README.md](finviz/README.md) | **Entry point to the map**: how to read it, coverage matrix, agent procedure, page budget and incidents |
| [finviz/site-inventory.md](finviz/site-inventory.md) | Every page and area of finviz.com, with the documentation map |
| [finviz/site-tree.md](finviz/site-tree.md) | Site tree (floor plan) |
| [finviz/url-grammar.md](finviz/url-grammar.md) | URL paths and parameters |
| [finviz/data-categories.md](finviz/data-categories.md) | Data categories of the fields |
| [finviz/visual-elements.md](finviz/visual-elements.md) | Charts, maps and other visual elements (`free_visual`) |
| [finviz/masking-rules.md](finviz/masking-rules.md) | Masking of data the free UI does not show |
| [finviz/capabilities.md](finviz/capabilities.md) | Capability catalog |
| [finviz/roles.md](finviz/roles.md) | Role views (per-role files in `finviz/roles/`) |
| [finviz/screener-tree.stock.md](finviz/screener-tree.stock.md), [finviz/screener-tree.full.md](finviz/screener-tree.full.md) | Screener filter trees (stocks / all filters) |
| [finviz/coverage-report.md](finviz/coverage-report.md) | Coverage, owner decisions, notes for later phases |
| [finviz/phase1-verification.md](finviz/phase1-verification.md) | Phase 1 verification report (generated from its `.template.md`) |
| [finviz/fixture-health.md](finviz/fixture-health.md), [finviz/consistency-report.md](finviz/consistency-report.md) | Reports written by `check_fixtures.py` / `check_consistency.py` |

**Screener (`finviz/screener/`):** [filters](finviz/screener/filters.md) ·
[signals and sort options](finviz/screener/signals.md) · [views and columns](finviz/screener/views-and-columns.md) ·
[filter code validation](finviz/screener/validation.md)

**Sections (`finviz/sections/`):** [calendar.dividends](finviz/sections/calendar.dividends.md) · [calendar.earnings](finviz/sections/calendar.earnings.md) · [calendar.earnings_season_preview](finviz/sections/calendar.earnings_season_preview.md) · [calendar.economic](finviz/sections/calendar.economic.md) · [crypto](finviz/sections/crypto.md) · [forex](finviz/sections/forex.md) · [futures](finviz/sections/futures.md) · [groups](finviz/sections/groups.md) · [home](finviz/sections/home.md) · [insider.funds](finviz/sections/insider.funds.md) · [insider.latest](finviz/sections/insider.latest.md) · [insider.manager_detail](finviz/sections/insider.manager_detail.md) · [insider.managers](finviz/sections/insider.managers.md) · [maps](finviz/sections/maps.md) · [news.market](finviz/sections/news.market.md) · [other-pages](finviz/sections/other-pages.md) · [quote.dividends](finviz/sections/quote.dividends.md) · [quote.etf](finviz/sections/quote.etf.md) · [quote.filings](finviz/sections/quote.filings.md) · [quote.financials](finviz/sections/quote.financials.md) · [quote.forecast](finviz/sections/quote.forecast.md) · [quote.options](finviz/sections/quote.options.md) · [quote.overview](finviz/sections/quote.overview.md) · [quote.revenue](finviz/sections/quote.revenue.md) · [quote.short_interest](finviz/sections/quote.short_interest.md) · [screener](finviz/sections/screener.md)

**Roles (`finviz/roles/`):** [audit](finviz/roles/audit.md) · [fundamental_technical_analyst](finviz/roles/fundamental_technical_analyst.md) · [insider_analyst](finviz/roles/insider_analyst.md) · [market_pulse](finviz/roles/market_pulse.md) · [news_analyst](finviz/roles/news_analyst.md) · [screener_specialist](finviz/roles/screener_specialist.md)

## Finviz gateway

| Doc | What it is |
|---|---|
| [gateway/README.md](gateway/README.md) | How to use the gateway: library, CLI, MCP server, limits, cache, logs |
| [decisions/0001-finviz-gateway.md](decisions/0001-finviz-gateway.md) | Design decisions (ADR) |
| [how-to/connect-finviz-mcp.md](how-to/connect-finviz-mcp.md) | Connecting the `finviz` MCP server to Claude |

## History and housekeeping

| Doc | What it is |
|---|---|
| [history/handoff-2026-10-27.md](history/handoff-2026-10-27.md) | The full handoff as of 2026-10-27 (c1 routine, branch plan, prompt history, lessons) |
| [history/v0-build-log.md](history/v0-build-log.md) | v0 "Built" log: what was built, deviations, live checks, c1 production runs, the branch build of 2026-10-16 |
| [history/decisions-d45-d49.md](history/decisions-d45-d49.md) | D45-D49 in full, with every parameter and survey finding |
| [history/finviz-progress.md](history/finviz-progress.md) | Phase log of the mapping, capability catalog and gateway (to 2026-10-23) |
| [history/briefs/](history/briefs/) | Finished task briefs: [mapping](history/briefs/FINVIZ_MAPPING_PROMPT.md), [capability catalog](history/briefs/CAPABILITY_CATALOG_PROMPT.md), [gateway](history/briefs/FINVIZ_GATEWAY_PROMPT.md), [repository cleanup](history/briefs/REPO_CLEANUP_PROMPT.md), [v0 build](history/briefs/V0_BUILD_PROMPT.md) (incl. the desk reviews and the approved plan) |
| [history/cleanup.md](history/cleanup.md), [history/cleanup-inventory.md](history/cleanup-inventory.md) | Repository cleanup record and the inventory made before it (2026-10-08) |
| [history/mapping-requests.log](history/mapping-requests.log), [history/mapping-script-runs.log](history/mapping-script-runs.log), [history/mapping-mcp-network.txt](history/mapping-mcp-network.txt) | Frozen mapping-phase logs (in git), read by the mapping scripts and checks |
