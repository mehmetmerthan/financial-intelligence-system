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

## Status

Steps 1 and 2 are built after the pre-market price check of [v0 §6.2](../versions/v0.md) (owner and architecture desk,
2026-10-08). Until then they publish `failed` with the note "not built yet". `FinvizGateway.price_bars()` and
`company verify-prices` exist.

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
  says plainly when the API credit ran out.
- Dry runs write to `data/reports/dryrun/`.

## Tables written

`baselines`; with steps 1–2: `price_captures`, `price_bars`, `outcomes`.

## Tests

`tests/audit/test_price_bars.py`, `tests/app/test_daily.py`.
