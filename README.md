# finviz-map

A map of the free, public finviz.com, a gateway that AI agents use to query Finviz, and v0 of an AI trading
company: a prediction lab that finds, judges, records and measures stock picks without trading
(`docs/versions/v0.md`).

- **Map:** a machine-readable catalog (`catalog/`) and human-readable docs (`docs/finviz/`). Together they cover pages,
  sections, fields, screener filters, URL grammar and the capability catalog. Everything comes from masked captures
  in `fixtures/finviz/`.
- **Finviz gateway:** `src/company/services/finviz/` (`FinvizGateway`) is the only module allowed to call Finviz.
  You can use it as a Python library, through the `finviz` CLI, or as an MCP server.
- **v0 prediction lab:** `src/company/` (`company` command): screener specialist, news analyst and CEO agents, the
  LLM gateway, SQLite storage, close-to-close measurement against random picks and SPY, Turkish reports. Live
  commands (model calls, Finviz page loads) run only with the owner's go (CLAUDE.md).

## Start here

1. [CLAUDE.md](CLAUDE.md): rules and the current phase. Read it first.
2. Foundation docs, in this order: [vision](docs/00-vision.md) → [architecture](docs/01-architecture.md) →
   [glossary](docs/02-glossary.md) → [roadmap](docs/03-roadmap.md) → [v0 spec](docs/versions/v0.md) →
   [decisions](docs/decisions/).
3. [docs/README.md](docs/README.md): index of all docs.
4. [docs/finviz/README.md](docs/finviz/README.md): entry point to the map.
5. [docs/gateway/README.md](docs/gateway/README.md): how to use the gateway.

## Setup

```
py -3.10 -m venv .venv
.venv/Scripts/python -m pip install -e ".[test]"
.venv/Scripts/python -m pytest              # offline tests (live tests: -m live, opt-in)
```

Copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY` for the live runs. `.env` is never committed.

```
.venv/Scripts/company.exe --help
.venv/Scripts/company.exe status
.venv/Scripts/company.exe run-daily --dry-run --force --go   # fake LLM, live Finviz: only with the owner's go
```

## Layout

| Path | Contents |
|---|---|
| `catalog/` | Machine-readable Finviz map (JSON) |
| `config/` | Sources for the map pipeline; gateway settings, rules and market calendar; `company.yaml`, `mandate.yaml`, `llm.yaml` for v0 |
| `docs/` | Documentation (index: `docs/README.md`) |
| `fixtures/finviz/` | Masked captured pages and `manifest.json` (test oracle) |
| `scripts/mapping/` | Frozen mapping toolchain and checks |
| `prompts/` | Versioned agent prompts |
| `src/company/services/finviz/` | Finviz gateway |
| `src/company/` | v0: core, llm, services (database, memory, prices), departments, app, cli |
| `tests/` | Tests (`finviz/`, `core/`, `llm/`, `audit/`, `departments/`, `app/`, `e2e/`) |

These stay on disk but are not in git: `.venv/`, `data/` (gateway cache, state, screen log, `company.db`,
`dryrun.db`, backups, reports), `logs/` (request and run logs) and `.playwright-mcp/`.
