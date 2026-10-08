# Executive department — notes for Claude Code

Docs: docs/departments/executive.md. Spec: docs/versions/v0.md §5.3.

- Never import another department (architecture test); read assessments from the board (`assessment.completed`).
- The CEO picks only today's successfully assessed tickers, long only, 0-5 picks; code validates every answer and a
  second invalid answer is a recorded failure, never a silent fix.
- The decision time is stored; the entry session comes from it (decision D37).
- A prompt change is a new version file (decision D35). No refusal fallback model (decision D39).
- Tests: `.venv/Scripts/python -m pytest tests/departments`.
