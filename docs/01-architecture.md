# Architecture

> How the AI trading company is organised (people and responsibilities) and how that organisation maps onto code. Section 9 says what exists today. The current build target is `versions/v0.md`.

## 1. The company model (target organisation)

The system copies a well-run **trading firm**, not a software company. Every employee is an AI agent or a code service. Units can be added or removed without touching the others.

| Unit | Members | Produces | Notes |
|---|---|---|---|
| **Board** | The owner (human) | Mandate, capital and risk limits, approval of strategy changes, emergency stop | The only unit that can raise limits |
| **CEO office** | CEO agent; portfolio manager agent | Final investment decisions; ranking of positions and candidates | Hosts the investment committee |
| **Investment committee** | Bull advocate, bear advocate | One round of arguments and one round of replies | Bear advocate may run on a different model family to avoid shared blind spots |
| **Research** | Research director | Quality control of thesis files | Organised by question, not by data source |
| Research → Discovery desk | Discovery lead, screener specialist, catalyst hunter, pre-filter (code) | "What could we buy?" → candidate lists and thesis files | Only the screener specialist knows the screener in depth |
| Research → Position watch desk | Watch lead, position watchers (one per open position), trigger engine (code) | "Is what we hold still valid?" → red / yellow / green alerts | Watchers wake up on events; they do not run continuously |
| Research → Market pulse desk | Regime analyst, macro analyst, sector rotation meter (code) | "What is the market mood?" → regime report | |
| Research → Specialist pool | News analyst, SEC & fundamentals analyst, technical analyst, insider & institutional analyst, indicator calculator (code) | Answers to concrete questions from any desk | Matrix organisation: one specialist, many askers |
| **Risk** (independent) | Risk manager agent; risk engine and exposure meter (code) | Approval or veto, position size, stop level | Reports to the board too. Can only **reduce** risk |
| **Trading desk** | Trader agent; order system and position ledger (code) | Orders, fills, realistic ledger | Entry, stop and target are sent as one package |
| **Strategy** | Strategy lead, screen designer, backtest analyst; backtest engine and shadow mode (code) | Proposals: new screens, parameters | Produces **configuration, never code**. Owner approves |
| **Audit & learning** (independent) | Performance auditor, archivist; calibration meter (code) | Review of every closed decision, lessons, agent scorecards | Reports to the board too |
| **Operations** | Code only | Data layer, message board, memory service, scheduler, notifications, cost meter | |

## 2. Design principles

1. **Specialisation.** Each agent gets one narrow, clearly defined job — no less, no more.
2. **A layer must decide or check.** A layer that only passes information along is removed; every LLM layer loses some information and adds some error.
3. **Written reports, not chats.** Agents communicate through fixed-format messages on a shared board. No free conversations between agents (they loop, cost explodes, and they talk each other into shared mistakes).
4. **Separation of duties.** The one who proposes a position is never the one who approves it. Risk and audit are independent.
5. **Code for deterministic work, LLMs for judgment.** Fetching prices, computing indicators, sizing positions and sending orders are code. Reading news and weighing evidence are agent work.
6. **Hard rules live in code.** Limits such as "max X% of the portfolio per position" are enforced by code. No agent, including the CEO, can override them. The risk manager agent can only make things safer.
7. **Fast path for risk-reducing actions, full path for risk-increasing ones.** Closing a broken position or tightening a stop goes through risk in minutes; opening, adding, loosening a stop or rotating goes through the full chain.
8. **No agent writes production code.** In-system "developers" (Strategy) produce configuration that is backtested, shadow-tested and approved by the owner. The owner and Claude Code write the code.
9. **Hiring rule.** An agent stays on the staff only if it measurably improves results. Disabling it and seeing no difference means the role is not needed.
10. **Everything is traceable.** Each decision stores the data the agent saw at that time, the prompt version, the model, the reasoning and the outcome.
11. **Prepared inputs before tools.** When an agent always needs the same data, code prepares it (cheaper, deterministic, stored as the input snapshot); tools are only for agents whose choice of data matters (e.g. the screener specialist).

## 3. How a new position is decided (target flow)

1. Board mandate (goal, risk profile, limits).
2. Market pulse publishes the regime.
3. Discovery screens (screener specialist + catalyst calendar) → long list.
4. Pre-filter (code): liquidity, earnings date proximity, portfolio exposure → short list. *Elimination gate.*
5. Specialist pool analyses in parallel (news, filings, technicals, insiders).
6. Memory brief: our history with the ticker, similar setups, recorded lessons.
7. Thesis file: catalyst, entry/stop/target, conditions that break the thesis. *Elimination gate.*
8. Investment committee: bull and bear, one round each.
9. Portfolio manager compares with current positions.
10. CEO decides: buy, reject, or watch-list with a condition. *Elimination gate.*
11. Risk checks hard rules and sizes the position. *Elimination gate (veto).*
12. Trading desk sends entry, stop and target together.
13. A position watcher is assigned (from the moment the order is sent).
14. After the close, audit reviews and writes lessons to memory.

**During a position:** the trigger engine (code) watches price, volume, news and filings, and wakes the watcher, who classifies the event:
- **Red** — the thesis is clearly broken (e.g. FDA rejection, dilutive offering). Fast path: risk approves, the position is closed in minutes, the CEO and the owner are informed afterwards.
- **Yellow** — unclear. Deeper analysis, then a CEO decision: hold, reduce, exit.
- **Green** — noise; logged only.

**Rotation:** when the portfolio is full and discovery finds a clearly better candidate, the portfolio manager compares it with the weakest position. A minimum superiority threshold and a weekly rotation cap prevent churning. In the committee the bear advocate then argues for keeping the current position.

## 4. Loops

| Loop | Rhythm | What happens |
|---|---|---|
| Instant | On events (seconds–minutes) | Watchers check open positions and pending orders |
| Intraday | Every 30–60 minutes while the market is open | Regime update, light discovery, re-ranking |
| Daily | Before the open, after the close, overnight | Main decision round before the open; overnight reading of filings and reports |
| Weekly (sprint) | End of week | Retrospective: audit + strategy review results; proposals go to the owner |
| Monthly | End of month | Agent scorecards: who stays, which prompt or model changes |

Agile ideas apply to **improving the company** (retrospectives, sprint reviews), not to individual trade decisions, which follow a fixed process.

## 5. Memory

| Layer | Like a company's… | Holds | Written by → read by |
|---|---|---|---|
| Board | Whiteboard | Current state: open positions, active theses, pending proposals, today's regime | The owning unit → everyone |
| Decision archive | Minutes | Every decision with the data seen at that moment, reasoning, objections and outcome | System → memory service |
| Knowledge bank | Handbook of lessons | Setup statistics, screen performance, lessons, agent scorecards | Audit → everyone |
| Source archive | Library | Time-stamped news, filings, daily data snapshots | Data layer → analysts, backtests |

- Agents never read raw archives. Before a decision the memory service prepares a short **memory brief**: (1) our history with this ticker, (2) how similar setups ended, (3) recorded lessons.
- **No hindsight:** records store only what was known at decision time.
- **No over-learning:** a lesson becomes a rule only with enough supporting cases, and only with the owner's approval.
- **RAG later:** semantic search is needed only when large free-text archives exist (filing texts, news texts, lessons). It will be added inside the memory service (vector extension of the database), invisible to the rest of the system.

## 6. Technical architecture

### 6.1 Layers

```
departments/      business units (research, executive, audit, …) — agents + department logic
core/             company "constitution": Message, Board, Department, Agent, runtime, clock
llm/              the single LLM gateway + provider adapters
services/         finviz gateway, database, memory, prices, …
```

Allowed dependencies point downward only: departments → core, llm, services. **Departments never import each other.** They communicate only through the board.

### 6.2 Board and messages (plug and play)

- A message is a typed record (Pydantic model) with a type name, payload, author, run id and timestamp. Every message is persisted.
- Each department declares the message types it **subscribes to** and **publishes**:

```python
class Department:
    name: str
    subscribes_to: list[str]
    publishes: list[str]
    def handle(self, message: Message) -> list[Message]: ...
```

- The runtime delivers messages to subscribers (in-process and synchronous in v0, so runs are deterministic and testable).
- Adding a department = adding a folder and one config line. Disabling it = one config line.

### 6.3 Agents: config + prompt + schema

An agent contains **no LLM code**. A shared `Agent` base class loads the prompt, fills the template with the inputs that code prepared, calls the LLM gateway (with tools if allowed), validates the output against a schema and returns it.

```yaml
# departments/research/agents/news_analyst.yaml
name: news_analyst
department: research
role: Reads a candidate's data and news; judges whether the news is genuine and whether a move can continue
model_profile: deep
prompt: research/news_analyst.v1.md
inputs: [get_quote, get_news, get_analyst_ratings, get_insider]   # prepared by code, stored as the input snapshot
tools: []                                                          # same data every time, so no tools (§2, principle 11)
output_schema: Assessment
```

- Prompts live in `prompts/<department>/<agent>.v<N>.md`. The version is in the file name and is recorded with every output, so prompt changes are evaluated with data.

### 6.4 LLM gateway

- One entry point for every LLM call. Agents select a **profile**, never a provider:

```yaml
# config/llm.yaml (excerpt)
providers:
  anthropic: { type: anthropic, api_key_env: ANTHROPIC_API_KEY }
profiles:   # effort = how much the model thinks; max_tokens = hard limit on thinking + answer
  deep:   { provider: anthropic, model: claude-fable-5-1, effort: high,   max_tokens: 16000 }
  strong: { provider: anthropic, model: claude-opus-5-5,  effort: medium, max_tokens: 16000 }
  fast:   { provider: anthropic, model: claude-haiku-5-5 }   # unused in v0
```

- Adapters: `anthropic` and `fake` (recorded answers for tests). An `openai_compatible` adapter (OpenAI, Ollama, LM Studio, vLLM) is added when a second provider is needed; v0 uses one provider (`decisions/0002-foundation-decisions.md` D24).
- The gateway handles: tool-use loops with a step limit (append-only history), timeouts and retries for transient errors, schema validation with one repair attempt, prompt caching where supported, and **logging every call** (agent, model, effort, max_tokens, prompt version, tokens incl. cache, cost, latency, status) together with the complete rendered request, so a call can be replayed with another model (D38).
- **Thinking:** Fable 5.1 and Opus 5.5 always think. Thinking is billed as output tokens and counts toward `max_tokens`. The price table (input, output, cache write, cache read) is in `config/llm.yaml` and `versions/v0.md` §9.
- **Budget guard:** before each call it reserves the worst case (estimated input + `max_tokens` × output price) and settles with the actual usage afterwards. The only cap is a daily fuse against runaway bugs, set so it never cuts a normal run; there is no budget-based self-limitation (owner decision 2026-10-09, D36). When the fuse or the API credit runs out, no new analysis starts and the run records why.

### 6.5 Finviz gateway (exists)

- All Finviz access goes through `FinvizGateway` (`src/company/services/finviz/`). No other module may call Finviz.
- Agents never see URLs, codes or pages. They call capabilities (`get_quote`, `get_news`, …). Only the screener specialist uses the screener toolset (`list_filters` → `describe_filter` / `find_option` → `build_screen` → `run_screen`), which validates every code because Finviz silently ignores unknown codes.
- One map, many views: `catalog/` is the source of truth; role views and tool descriptions are generated from it.
- In-system agents call the gateway's Python library in-process. The MCP server is the access path for interactive and external AI clients (owner, Claude Desktop/Code) (`decisions/0002-foundation-decisions.md` D31).
- Finviz-hosted article pages are read through the gateway's library-only `news_article()` (not a capability), with their own block rule (D46).
- Details: `docs/gateway/README.md`, `docs/finviz/README.md`, `docs/decisions/0001-finviz-gateway.md`.

### 6.5a News reader and price sources (built 2026-10-16, branch; D45-D47)

- `services/news/`: the full text of each candidate's recent news, read by code for the news analyst (selection, a real browser, SEC exhibits, extraction and limits). Agents still never browse.
- `services/prices/alpaca.py`: Alpaca's daily bars (opens, closes Finviz missed, a cross-check, splits); market data only.
- Every request that is not a Finviz load goes to `logs/web_requests.log`.

### 6.6 Storage

- Accessed through repository interfaces (SQLAlchemy), selected by a database URL in config.
- v0 uses **SQLite** (`data/company.db`, outside git, with simple automatic backups). PostgreSQL with a vector extension replaces it when the memory service needs semantic search or several processes write at once. Changing databases is a config change plus a migration, not a rewrite.

### 6.7 Time

- All market logic runs on **America/New_York** time and the exchange calendar (`config/finviz_market_calendar.yaml`, maintained yearly). Stored timestamps are timezone-aware.
- The owner is in Istanbul (UTC+3, no daylight saving). The US switches between summer and winter time, so the Istanbul time of the US open moves between 16:30 and 17:30.

## 7. Architecture rules enforced by tests

- Departments do not import other departments.
- Only the LLM provider adapters import provider SDKs; they use the official SDKs (anthropic, openai).
- Only the network modules on the test's allowlist import an HTTP client (httpx, requests, selenium, …): `services/finviz/fetcher.py`, `llm/providers/*` and, since 2026-10-16, `services/news/browser.py` (the only module that drives a browser), `services/news/edgar.py` and `services/prices/alpaca.py` (D32 widened). `finviz.com` appears in no source file other than the Finviz fetcher.
- Every agent config points to an existing prompt file, schema and model profile; every tool and input it lists exists.
- Every department has a documentation page.
- No broker or trading code exists until a version adds the trading desk (v1). Alpaca is used for market data only; its trading API stays out (a test checks it).
- Tests run offline: fake LLM, recorded Finviz fixtures. Live tests are opt-in and request-limited.
- Scripts never swallow errors: every failure is logged, appears in the summary and ends with a non-zero exit code.

## 8. Documentation rules

- `CLAUDE.md` (short) is loaded automatically by Claude Code; it points here.
- A change is not finished until the related docs are updated.
- Important decisions get a record in `docs/decisions/` with the reason, so a later session does not "fix" a deliberate choice.
- Each version has a document in `docs/versions/` (plan, what was built, results, lessons).

## 9. What exists today

| Part | Status |
|---|---|
| Finviz map (`catalog/`, `docs/finviz/`) | done |
| Finviz gateway: library, CLI, MCP server, 13 v0 capabilities | done |
| core / llm / database / memory / prices / departments (research, executive, audit) | built in v0 (offline, 2026-10-09); live since 2026-10-13: daily runs measured in cohort `55154a9d7325192f` (`versions/v0.md` §15) |
| News reader (full news texts), Alpaca daily bars (market data), SEC EDGAR exhibits | built 2026-10-16 on branch `feat/news-fulltext-alpaca`, offline-tested; live with the next cohort (D45-D47) |
| Alpaca trading, FRED | not started |
