# Audit department — notes for Claude Code

Docs: docs/departments/audit.md. Spec: docs/versions/v0.md §6.

- Code only in v0; independent of research and executive (never import them).
- A code step always publishes its message with a status, also on failure (logged with the traceback); a Finviz block
  raises so the runtime stops the run.
- Prices only through `FinvizGateway.price_bars()`, closes only (D30, owner decision 2026-10-09): each pre-market
  run stores Prev Close as the close of the last completed session; pre-market Open/High/Low/Price/Volume are never
  stored. A missed morning run makes that close `missing_data`; never interpolate.
- With Alpaca keys (D47, branch 2026-10-16; `bars.py`): opens and missing closes come from Alpaca's daily bars, each
  value with its source; a stored value is never replaced; a close is lost only if neither source has it; open-based
  outcomes (`open_outcomes`) next to the close-to-close ones, which stay primary. Alpaca market data only, never its
  trading API.
- Outcomes are frozen once measured (`measured_at`); the memory brief relies on it (decision D34).
- Reports are Turkish (owner-facing); code and notes stay English.
- Tests: `.venv/Scripts/python -m pytest tests/audit tests/app`.
