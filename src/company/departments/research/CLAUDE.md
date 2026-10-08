# Research department — notes for Claude Code

Docs: docs/departments/research.md. Spec: docs/versions/v0.md §5.1–5.2.

- Never import another department (architecture test). Shared message contracts live in `company/core/contracts.py`;
  word limits in `company/core/limits.py`.
- Publish through `ctx.transaction("research")`: the message and its rows are committed together.
- Agents are config (`agents/*.yaml`) + prompt (`prompts/research/*.v<N>.md`) + contract. Changing a prompt means a new
  version file (a new cohort, decision D35); never edit a used version in place (preflight refuses it).
- Finviz only through `FinvizGateway` and `ctx.finviz_call(...)` (counts the run's page loads).
- Never swallow errors: return a recorded failure status or raise; blocks (`BlockedError`) always raise.
- Tests: `.venv/Scripts/python -m pytest tests/departments`.
