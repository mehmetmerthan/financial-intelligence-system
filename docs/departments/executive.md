# Executive department

The executive department is the CEO's office: it turns the day's assessments into predictions. Code:
`src/company/departments/executive/`. Spec: [v0 §5.3](../versions/v0.md).

| Step | Trigger → output | What happens |
|---|---|---|
| 5 Decide | `assessments.completed` → `decision.made` | The CEO reads all successful assessments and picks 0–5 long predictions |

**Rule:** the executive department never imports another department; it reads the `assessment.completed` messages
from the board.

## Agent

| Agent | Config | Prompt | Profile | Output |
|---|---|---|---|---|
| CEO | `agents/ceo.yaml` (`max_tokens: 24000` override) | `prompts/executive/ceo.v4.md` (v3 in cohort c1; v4: the trade plan's open entry, D51) | `deep` (Fable 5.1, effort high) | `PredictionSet` |

- **Input:** the day's assessments, the mandate, and each ticker's history (earlier assessments and picks and their
  outcomes as measured at decision time). No aggregate scorecard numbers in v0
  ([D34](../decisions/0002-foundation-decisions.md)).
- **Output:** 0–5 predictions — ticker, `direction` `up` (long only), `conviction` 1–5 (fixed anchors, as the
  analyst's confidence), `horizon_sessions` 5 (fixed in v0), `rank` 1..n, `thesis`, `invalidation`, `rationale_tr`
  (Turkish, for the owner) — plus one `rejected_note` for the day and `no_pick_reason` (`""` when there are picks).
- **Validation** (`schemas.py`): only today's successfully assessed tickers that the analyst rated `up` (the CEO has
  no data beyond the assessments, so it cannot overrule the direction), each once, ranks without gaps, at most 5, a
  reason when there is no pick; word limits nominal (rejected above 1.5 ×). One repair, then a recorded failure.
- **What the CEO weighs (v2):** whether the market has priced the news correctly (under-reaction, over-reaction or
  fully priced; each thesis says which), because the firm enters at the next session's close, and picks that rest on
  different catalysts (correlated picks are one bet). `rationale_tr` names the conviction with fixed Turkish words
  (1 "avantaj yok" … 5 "güçlü"; v3). The scorecard splits its picks by conviction and by the analyst's pricing case;
  no minimum conviction is enforced (owner decision 2026-10-10).
- **Fewer than 3 successful assessments:** the step is `skipped` with decision `insufficient_input` (v0 §10).
- **Times:** no call starts after `decision_cutoff` (09:15 New York); the call ends by the open − 60 s. The decision
  time is stored; the entry session is the first regular open strictly after it
  ([D37](../decisions/0002-foundation-decisions.md)).
- **Refusals** are recorded failures; no fallback model answers instead ([D39](../decisions/0002-foundation-decisions.md)).

## Tables written

`decisions` (status, `rejected_note`, `no_pick_reason`, decision time, LLM call), `predictions`.

## Tests

`tests/departments/test_research_executive.py`, `tests/departments/test_validators.py`.
