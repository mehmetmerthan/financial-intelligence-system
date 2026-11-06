# Risk department — notes for Claude Code

Docs: docs/departments/risk.md. Decisions D55, D59, D60.

- Code only; independent of research, executive and audit (never import them). Services: `edgar` (the news reader's
  SEC client, shared so a refusal stops both), `bars` (Alpaca market data). No HTTP here.
- Veto mode (`config/risk.yaml` `mode: veto`, D60): step 8 runs before step 4, and step 4 does not assess a vetoed
  candidate (research reads `risk.assessed` from the board), so the CEO never sees or picks it. `shadow` only flags.
  The mode and every rule are in the cohort key in veto mode: a change is a new cohort, its own commit.
- A source that does not answer is named per ticker (`missing`); never treat a missing source as "no risk".
- Rules are pure functions in `rules.py`; thresholds are rules of thumb in `config/risk.yaml`.
- Tests: `.venv/Scripts/python -m pytest tests/risk`.
