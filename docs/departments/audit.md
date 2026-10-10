# Audit department

Audit is independent and, in v0, code only: it captures prices, measures outcomes, draws the random baseline and
writes the reports. Code: `src/company/departments/audit/`. Spec: [v0 §6](../versions/v0.md).

| Step | Trigger → output | What happens |
|---|---|---|
| 1 Capture prices | `run.started` → `prices.captured` | Bars of the last completed session for every tracked ticker and SPY |
| 2 Measure outcomes | `prices.captured` → `outcomes.measured` | Outcomes whose windows have closed |
| 6 Random baseline | `candidates.proposed` → `baseline.drawn` | `baseline_size` tickers drawn uniformly from the accepted screens' rows |

Step 6 runs right after step 3, so the baseline exists whenever screens do and shares the picks' entry session
([D37](../decisions/0002-foundation-decisions.md)).

**Rule:** a code step always publishes its message with a status, also when it fails (the error is logged with its
traceback and stored in the message), so a gap in price capture or measurement never stops the day's analysis. A
Finviz block is the exception: the runtime stops the run.

## Prices and outcomes (closes only, D30)

- **Step 1** runs only pre-market on a trading day (07:00–09:30 New York); otherwise it is `skipped`. It stores
  Finviz's **Prev Close as the close of the last completed session** (`price_bars.close`) for SPY and for every open
  subject whose window (entry session to its last exit) contains that session; pre-market Open/High/Low/Price/Volume
  are never stored (verified 2026-10-09, v0 §6.2). Every capture is recorded (`price_captures`: requested, returned,
  failed chunks). A failed chunk makes the step `failed`; the run continues.
- **Step 2** measures every subject close to close: entry = the close of the first session after the subject's
  timestamp, exit = the close N sessions later (N = 1, 3, 5, 10), SPY over the same sessions. Statuses: `measured`,
  `pending`, `missing_data` (a needed close was not captured the next morning; never interpolated) and
  `ticker_missing` (a capture that worked did not return the ticker). Flags: `move_over_60pct` between consecutive
  stored closes, `closes_incomplete`. A final outcome never changes (`measured_at`).

## Random baseline

- Universe: the deduplicated tickers of all rows returned by the accepted screens.
- Draw: `min(baseline_size, universe)` tickers from the sorted universe; the seed is derived from the run id and stored
  (`baselines`), so the draw can be repeated exactly.

## Reports (`reports.py`, Turkish)

- `data/reports/daily-YYYY-MM-DD.md`: steps, today's predictions with `rationale_tr`, candidates and verdicts, the
  baseline, price capture and measurements (`missing_data`, `ticker_missing` counts), problems, spend and tokens per
  agent (thinking when the API reports it, cache write/read), latency. Calibration runs add latency and output-token
  percentiles, suggested `max_tokens` (1.5 × the largest output, so truncation stays near zero) and timeouts (2 × p95
  latency), the projected step-4 time and whether 15 candidates fit before `analyst_cutoff` (time is the binding
  constraint), and the worst-case full day
  against the daily fuse. Every report shows the spend of the run, today, the last 30 days and since the start, and
  says plainly when the API credit ran out. A "Taramalar" section lists every screen with Finviz's total, the rows
  loaded, dropped by the row bound (empty values included) and left. A "Veri kalitesi" section counts parse warnings
  and quote pages without a news table; the candidates table shows each assessment's pricing case; a cost-drift line flags a run that costs more than 2 × the median of the
  previous 10 runs (at least 3 needed); the header lists the anthropic, pydantic and sqlalchemy versions of the run.
- Dry runs write to `data/reports/dryrun/`. A rehearsal (`company rehearsal`) writes its daily report and a review
  (`review.py`: hand-offs, tool calls, inputs, outputs and every LLM call) to `data/reports/rehearsal/`.

## Tables written

`baselines`; with steps 1–2: `price_captures`, `price_bars`, `outcomes`.

## Tests

`tests/audit/test_price_bars.py`, `tests/app/test_daily.py`.
