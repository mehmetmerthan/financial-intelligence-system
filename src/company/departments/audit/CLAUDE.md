# Audit department — notes for Claude Code

Docs: docs/departments/audit.md. Spec: docs/versions/v0.md §6.

- Code only in v0; independent of research and executive (never import them).
- A code step always publishes its message with a status, also on failure (logged with the traceback); a Finviz block
  raises so the runtime stops the run.
- Prices only through `FinvizGateway.price_bars()`, closes only (D30, owner decision 2026-10-09): each pre-market
  run stores Prev Close as the close of the last completed session; pre-market Open/High/Low/Price/Volume are never
  stored. Without Alpaca keys a missed morning run makes that close `missing_data`; never interpolate.
- With Alpaca keys (D47, D51; `bars.py`): opens, highs, lows, volumes and missing closes come from Alpaca's daily
  bars of settled sessions, each value with its source; a stored value is never replaced; a value is lost only when
  Alpaca answered without it (never by time alone); open-based outcomes (`open_outcomes`) next to the close-to-close
  ones. Alpaca market data only, never its trading API.
- The primary measure is the trade (D51; `trades.py`, `exits.py`, `config/measurement.yaml`): open entry, exit rule,
  assumed costs, no survivorship bias. The scorecard uses the primary rule (close to close for c1). The memory brief
  still reads the close-to-close outcomes (changing it would change what agents see: a new cohort).
- Outcomes are frozen once measured (`measured_at`); the memory brief relies on it (decision D34).
- Reports are Turkish (owner-facing); code and notes stay English.
- Preview a report only inside pytest (or with fakes): `Company.build` outside pytest starts the real news browser.
- Tests: `.venv/Scripts/python -m pytest tests/audit tests/app`.
