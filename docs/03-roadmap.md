# Roadmap

> The order in which the target organisation (`01-architecture.md`) is built. Each step must earn the next one with measured results; the owner approves every gate. Later steps are intentionally rough and will be re-planned with the data from earlier ones.

## Done

| Phase | Result |
|---|---|
| Finviz mapping | Complete map of free finviz.com (`catalog/`, `docs/finviz/`) |
| Capability catalog | 28 capability contracts, role views, site and screener trees |
| Finviz gateway | One gate to Finviz: library, CLI, MCP server; 13 capabilities live and tested |
| Repository cleanup | Git, clean layout, frozen mapping logs, clean-clone test |
| v0 build | Agents, LLM gateway, storage, audit, daily run and reports (offline, 2026-10-09); three live rehearsals; the first normal run on 2026-10-13 (`history/v0-build-log.md`) |

## v0 — Prediction lab (built offline 2026-10-09)

**Status:** cohort c1 (`55154a9d7325192f`) ran from 2026-10-13 and ended on 2026-10-22 when Finviz moved its screener
(D48): 5 CEO picks, too few for a verdict. The branch below is on `main` since 2026-11-04 (D50); the next live run opens
a new cohort. The measurement freeze is lifted (D50). State, routine and the detailed plan: `status.md`.

**Question:** can AI, reading news and company data, pick small stocks that rise in the following days better than random picks from the same screens?

- Agents: screener specialist, news analyst, CEO. Audit is code.
- Daily run before the US open; predictions only, no trading.
- Measurement against random picks, all analysed candidates and SPY; weekly scorecard.
- Spec: `versions/v0.md`.

**Gate to v1:** at least 4 weeks and about 60 CEO predictions; the owner reviews the scorecard. The CEO's picks should beat the random baseline and SPY on average excess return of the primary trade rule, net of costs (D51), and confidence should be calibrated. If not, improve prompts, screens or data before adding complexity.

**Built ahead (owner decision 2026-10-16; decisions D45-D47; on `main` since 2026-11-04):** full news texts for the analyst and Alpaca daily open and close with open-based measures; rehearsed on 2026-10-26/27. Details: `history/v0-build-log.md` "Built 2026-10-16".

**Built 2026-11-04 (D51):** measurement that matches the goal (the trade from the next open, with exits and costs, as
the primary measure; no survivorship bias), prices no clock can lose, and a $100 monthly budget cap.

**Scheduled since 2026-11-04 (D52):** the daily scan, under the owner's standing go.

**Built 2026-11-04:** on-demand requests (`company ask`, D54) and an independent Risk department in shadow mode (D55), its veto on since 2026-11-07 (D60).

**Next (D50, `status.md` §5):** a backtest Lab (revises D44), then the Discovery restructure. These pull parts of v0.5,
v1 (risk, realism) and v3 (strategy, backtests) forward because live forward measurement alone produced too little
evidence (5 picks in 3 weeks).

## v0.5 — Sharper inputs (only what v0's data asks for)

Candidates, chosen by what v0 shows to be weak:
- **News-first path:** ticker-tagged news feed → same filters ("reverse funnel"); tag each prediction with its path and compare.
- **Full news text** instead of headlines only: built 2026-10-16 (branch) from the article pages behind the Finviz headlines and SEC exhibits (D45, D46). Alpaca is not a news source.
- **Earnings-date analysis:** v0 records the earnings date; if predictions near earnings behave differently, add a dedicated catalyst module.
- **Filings:** SEC 8-K and offering filings to catch dilution early (`get_filings`). Press-release exhibits of 8-Ks are already read as a news fallback (D46).
- **Price history from Alpaca** for gap-free measurement: built 2026-10-16 (branch) as daily bars: the open of every session, closes Finviz missed, a cross-check, the day-1 move and open-based measures (D47).

## v1 — Paper trading

- Alpaca paper account; trading desk (order system, bracket orders with entry, stop and target).
- **Risk department:** risk engine with hard limits in code, position sizing from stop distance, exposure limits, daily/weekly loss limits; risk manager agent that can only reduce risk.
- **Realism ledger:** spread and slippage penalties, order size capped at a small share of average daily volume. Decisions use this ledger, not the broker's paper P&L.
- **Position watch desk:** trigger engine + watchers; red/yellow/green with fast and full paths.
- Long only.

**Gate:** 50–100 closed paper trades with positive expectancy on the realism ledger, acceptable drawdown, beating the random baseline.

## v2 — The full decision chain

- Investment committee (bull and bear advocates), portfolio manager, rotation rules.
- Full memory brief (ticker history, similar setups, lessons).
- Market pulse desk (regime, sector rotation, breadth; FRED macro).
- Specialist pool expansion: SEC & fundamentals, insider & institutional, technical analyst.

## v3 — The learning company

- Strategy department: screen designer, backtest engine, shadow mode; proposals approved by the owner.
- Weekly retrospectives, monthly agent scorecards (hiring rule).
- Source archive and RAG inside the memory service.

## Later

- Small real money (owner decision after paper results).
- Risk profiles: high / medium / low.
- Finviz Elite, paid market data, other LLM providers — when measured value justifies the cost.
