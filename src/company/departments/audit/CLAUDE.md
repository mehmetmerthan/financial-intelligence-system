# Audit department — notes for Claude Code

Docs: docs/departments/audit.md. Spec: docs/versions/v0.md §6.

- Code only in v0; independent of research and executive (never import them).
- A code step always publishes its message with a status, also on failure (logged with the traceback); a Finviz block
  raises so the runtime stops the run.
- Prices only through `FinvizGateway.price_bars()`, closes only (D30, owner decision 2026-10-09): each pre-market
  run stores Prev Close as the close of the last completed session; pre-market Open/High/Low/Price/Volume are never
  stored. A missed morning run makes that close `missing_data`; never interpolate.
- Outcomes are frozen once measured (`measured_at`); the memory brief relies on it (decision D34).
- Reports are Turkish (owner-facing); code and notes stay English.
- Tests: `.venv/Scripts/python -m pytest tests/audit tests/app`.
