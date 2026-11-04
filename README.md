# Catalyst Capital

An AI-agent firm that looks for US small caps likely to move sharply on real news or catalysts, organised like a
trading firm (research, an executive CEO, an independent audit) and built in measured stages
([vision](docs/00-vision.md)). Today it is a prediction lab: it finds, judges, records and measures stock picks
against random picks from the same screens and SPY, and never trades.

- **Finviz gateway** (`src/company/services/finviz/`, `FinvizGateway`): the only module allowed to call Finviz; a
  Python library, the `finviz` CLI and an MCP server. It rests on a complete map of free finviz.com (`catalog/`,
  `docs/finviz/`), built from masked captures in `fixtures/finviz/`.
- **The firm** (`src/company/`, `company` command): screener specialist, news analyst and CEO agents; the LLM gateway;
  the news reader (full article texts, SEC exhibits) and Alpaca market data; SQLite storage; measurement and Turkish
  reports. Live commands (model calls, page loads) run only with the owner's go (`--go`, CLAUDE.md).

## Start here

1. [docs/status.md](docs/status.md): where the project stands, how to run it, what comes next.
2. [CLAUDE.md](CLAUDE.md): the rules.
3. Foundation docs: [vision](docs/00-vision.md) → [architecture](docs/01-architecture.md) →
   [glossary](docs/02-glossary.md) → [roadmap](docs/03-roadmap.md) → [v0 spec](docs/versions/v0.md) →
   [decisions](docs/decisions/). Index of all docs: [docs/README.md](docs/README.md).

## Setup

```
py -3.10 -m venv .venv
.venv/Scripts/python -m pip install -e ".[test]"
.venv/Scripts/python -m pytest              # offline tests (live tests: -m live, opt-in)
```

Copy `.env.example` to `.env` and fill it in ([docs/how-to/setup-env.md](docs/how-to/setup-env.md)). `.env` is never
committed. Google Chrome is needed for the news reader.

```
.venv/Scripts/company.exe --help
.venv/Scripts/company.exe status
.venv/Scripts/company.exe run-daily --dry-run --force --go   # fake LLM, live pages: only with the owner's go
```

## Layout

| Path | Contents |
|---|---|
| `src/company/` | The firm: `core/`, `llm/`, `services/` (finviz, news, prices, database, memory), `departments/` (research, executive, audit), `app.py`, `cli.py` |
| `prompts/` | Versioned agent prompts |
| `config/` | `company.yaml`, `mandate.yaml`, `llm.yaml`, `news.yaml`, `prices.yaml`, `measurement.yaml`; the gateway's settings, universe rules and market calendar; sources of the Finviz map |
| `catalog/` | Machine-readable Finviz map (JSON) |
| `docs/` | Documentation (index: `docs/README.md`) |
| `fixtures/finviz/` | Masked captured pages and `manifest.json` (the test oracle) |
| `scripts/mapping/` | Frozen mapping toolchain and its checks |
| `tests/` | Offline tests (`finviz/`, `core/`, `llm/`, `audit/`, `departments/`, `app/`, `news/`, `prices/`, `e2e/`) |

Not in git (they stay on disk): `.venv/`, `data/` (databases, backups, reports, caches) and `logs/`.
