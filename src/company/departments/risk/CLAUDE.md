# Risk department — notes for Claude Code

Docs: docs/departments/risk.md. Decision D55.

- Code only; independent of research, executive and audit (never import them). Services: `edgar` (the news reader's
  SEC client, shared so a refusal stops both), `bars` (Alpaca market data). No HTTP here.
- Shadow mode (`config/risk.yaml` `mode: shadow`): flags go to the board (`risk.assessed`) and the daily report, never
  to the CEO; nothing is vetoed. Switching to a veto changes what the CEO sees: a new cohort, its own commit.
- A source that does not answer is named per ticker (`missing`); never treat a missing source as "no risk".
- Rules are pure functions in `rules.py`; thresholds are rules of thumb in `config/risk.yaml`.
- Tests: `.venv/Scripts/python -m pytest tests/risk`.
