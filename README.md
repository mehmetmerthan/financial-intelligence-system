# Catalyst Capital

A small "firm" of AI agents that looks for US small-cap stocks moving on real news, decides which ones it would buy,
and then measures, with no excuses, whether those decisions would have made money.

**Status: a finished experiment (December 2026).** The software works; the trading idea did not. After two months of
runs, a backtest of 2020–2026 and an independent audit, no version of the strategy made money after costs, so the
daily run is stopped (decision D66). The project never placed a trade, real or simulated at a broker: every position
is a row in a database. Nothing here is investment advice.

The repository stays public as a worked example of three things:

- an agent system organised like a company, with typed messages, a budget and a model layer that can be swapped;
- a custom [MCP](https://modelcontextprotocol.io) server that turns a website (Finviz) into a native tool for an AI;
- a measurement discipline strict enough to say "this does not work" and show why.

## The result

Every number is a mean return per trade after assumed trading costs, unless it says otherwise.

| Question | Answer |
|---|---|
| Does buying a small cap that opens 5 % or more above its last close make money? | No: −0.73 % per trade (11,805 trades, 2024–2026). It loses before costs too (−0.19 %). |
| What does a random stock of the same universe do? | −0.26 % per trade. |
| Do the agents pick better than that? | No. Replayed on 527 gaps of July–October 2026 (after the models' training data), the CEO's 78 picks lost 2.06 % per trade. Against the average stock of the same day they are −0.1 % (−2.5 to +2.8 %): an average stock. |
| Can the agents recognise a bad stock? | Yes, the one skill found: the 43 stocks rated `down` fell 26 % on average in five sessions. Only 6 of them could be borrowed, so it is a warning, not a short strategy. |
| Do the code-only risk flags (share sales, delisting notices, reverse splits) work? | Yes: flagged gaps lost about 1.5 points more than unflagged gaps of the same day (1,051 flagged gaps). |
| Insider buying, held 60 sessions? | +0.5 % (2020–2023) and +0.9 % (2024–2026) over the average stock of the same days; both intervals include zero. Not a confirmed signal. |
| Other short-term rules on daily bars (fading gaps, pullbacks, ETF dips; 2020–2026)? | None passed the fixed test. |

What it cost: about $130 of model spend for every run, rehearsal and experiment, under a $100 monthly cap that the
code enforces.

The full record is in [docs/decisions/0002-foundation-decisions.md](docs/decisions/0002-foundation-decisions.md)
(D1–D66: what was decided, why, and what the data said) and [docs/status.md](docs/status.md).

## How it works

```mermaid
flowchart LR
    F["Finviz gateway<br/>library, CLI, MCP server"] --> S
    subgraph Research
        S["Screener specialist<br/>LLM: builds and runs screens"]
        N["News analyst<br/>LLM: reads the full news texts"]
    end
    S --> R["Risk<br/>code: SEC filings, liquidity, veto"]
    R --> N
    N --> C["CEO<br/>LLM: 0 to 5 picks"]
    C --> A["Audit<br/>code: prices, outcomes, random baseline, reports"]
    A --> D[("SQLite")]
```

One morning run (`company run-daily`) goes through these steps in a fixed order:

1. **Preflight:** key, budget, the Finviz circuit breaker, a database backup.
2. **Audit** captures prices and measures every earlier decision that has come due.
3. **Research, screener specialist (LLM):** builds Finviz screens with the gateway's tools and proposes up to 15
   candidates.
4. **Audit** draws a random baseline from the same screens: the agents must beat it, not zero.
5. **Risk (code):** checks every candidate for share sales, delisting notices, reverse splits and thin trading; a
   vetoed candidate goes no further.
6. **Research, news analyst (LLM):** one assessment per candidate from code-prepared data and the full text of its
   recent news.
7. **Executive, CEO (LLM):** zero to five picks, each with a reason and a condition that would prove it wrong.
8. **Audit** writes the daily report.

Each decision is then measured as a trade: bought at the next open, sold at a −10 % stop, a +20 % target or the close
five sessions later, minus assumed costs, next to the random baseline and SPY.

### Design choices worth a look

- **Departments never import each other.** They exchange typed, persisted messages on a board (`src/company/core/`).
  A test fails the build if one department imports another.
- **Agents choose a model profile, never a provider.** One LLM gateway (`src/company/llm/`) handles tool loops,
  schema validation with one repair attempt, retries, timeouts and cost. Moving an agent to another model is one line
  in [config/llm.yaml](config/llm.yaml); another vendor is one adapter in `src/company/llm/providers/`. Today there
  are two adapters: Anthropic, and a fake one that the tests use.
- **The budget is code, not a promise.** Every call reserves its worst-case cost first; a call that does not fit the
  daily fuse or the monthly cap is not made.
- **Results are never mixed.** Anything an agent sees (prompt, schema, model, tool, rule) is hashed into a cohort
  key. A change starts a new cohort, and prompts are versioned files (`prompts/`).
- **One door to the data source.** `FinvizGateway` is the only code that may call Finviz: one request at a time, at
  least 4 s apart, a daily cap, a cache and a circuit breaker. The same gateway is a Python library, a CLI
  (`finviz`) and an MCP server with 13 tools, so an agent in the pipeline and an interactive assistant get the same
  data under the same limits.
- **Everything is traceable.** Each decision stores the inputs the agent saw, the prompt version, the model, the
  answer and its cost.
- **The Lab** (`src/company/lab/`) tests an idea on years of daily bars before any model is paid to act on it.

What it is not: a swarm of free agents. The workflow is a fixed table of steps; three roles use a model, and Risk
and Audit are plain code because their job is to be right, not creative.

## Quick start

Developed on Windows with Python 3.10. The tests run offline: no keys, no network.

```
py -3.10 -m venv .venv
.venv/Scripts/python -m pip install -e ".[test]"
.venv/Scripts/python -m pytest
```

```
.venv/Scripts/company.exe --help      # run-daily, measure, report, status, rehearsal, ask, lab
.venv/Scripts/finviz.exe --help       # the gateway's CLI
```

Live commands make real requests and cost money, so they refuse to run without `--go`. They need a `.env` (copy
[.env.example](.env.example), see [docs/how-to/setup-env.md](docs/how-to/setup-env.md)) with an Anthropic key and
Alpaca market-data keys, and Google Chrome for the news reader. `data/` and `logs/` are created on the first run and
are not in git.

To use the Finviz tools from an MCP client, see
[docs/how-to/connect-finviz-mcp.md](docs/how-to/connect-finviz-mcp.md); [.mcp.json](.mcp.json) holds an absolute path
that you must change to your own.

## Layout

| Path | Contents |
|---|---|
| `src/company/core/` | Agents, departments, the message board, the runtime, limits |
| `src/company/llm/` | The LLM gateway, the budget, pricing, provider adapters |
| `src/company/departments/` | `research`, `executive`, `risk`, `audit` |
| `src/company/services/` | `finviz` (gateway, CLI, MCP server), `news`, `prices`, `database`, `memory` |
| `src/company/lab/` | Event studies on historical daily bars |
| `prompts/`, `config/` | Versioned prompts; agent, model, mandate, measurement and risk settings |
| `catalog/`, `docs/finviz/` | A machine-readable map of free Finviz and its documentation |
| `fixtures/`, `tests/` | Captured pages used as the test oracle; 704 offline tests |
| `docs/` | Vision, architecture, glossary, decisions, how-to guides (index: [docs/README.md](docs/README.md)) |
| `scripts/mapping/` | The frozen toolchain that built the Finviz map, and its checks |

## Known limits

Found by the audit and left as they are (details in D66):

- The news reader's boilerplate trimmer can drop the financial tables of a long press release.
- A class-share ticker such as `BRK-A` makes Alpaca reject a whole batch of symbols, and the step still reports
  success.
- The tests pin the mechanics of a trade (entry, exits, costs, delisted names, splits) but not the statistics on
  top: the confidence intervals, the pass and fail verdicts and the weekly scorecard.
- The Lab's insider study still compares with a random day of the whole period instead of the same day.
- The live sample is tiny: 12 measured picks.

## Data sources and responsible use

- This project is not affiliated with Finviz, Alpaca, the SEC or Anthropic.
- It reads only free, public Finviz pages, without a login, slowly and under a daily cap. Data that a free visitor
  cannot see is masked in every fixture (`__ELITE_MASKED__`).
- The captured pages in `fixtures/` and `tests/data/` exist only as test inputs and belong to their owners.
- If you run it live, read each service's terms first and keep the limits. Do not use it to resell anyone's data.

## Contributing

Issues and pull requests are welcome, most of all for the known limits above.

- Read [CLAUDE.md](CLAUDE.md): it holds the architecture and data-source rules, and tests enforce most of them.
- Tests stay offline and must pass before a commit.
- A change to anything an agent sees starts a new cohort: make it in its own commit and say so.
- Many files use CRLF line endings and `.gitattributes` keeps every file byte for byte: do not convert them.

## How it was built

The code, the tests and the documents were written with an AI coding assistant (Claude Code) under one developer's
direction. [CLAUDE.md](CLAUDE.md) is the rulebook that work followed, and the decision log records each choice and
its evidence, including the ones that turned out wrong.
