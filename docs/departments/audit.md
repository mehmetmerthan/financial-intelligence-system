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

## Alpaca: opens, missing closes, the cross-check, open-based measures (branch 2026-10-16, D47)

- **Step 1, Alpaca part** (`bars.py`; only when `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY` are in `.env`): after the
  Finviz capture, also outside the pre-market window, one request (per 50 tickers) for the daily bars of every session
  an open subject needs, plus the last completed session for every tracked ticker and SPY. It stores each open
  (`price_bars.open`, `open_source` = `alpaca.sip.daily_bar`), fills a close Finviz did not capture (`close_source`),
  and next to a Finviz close stores Alpaca's (`alpaca_close`, `close_diff_pct`, `close_check` = `differs` above the
  0.5 % threshold of `config/prices.yaml`). A stored value is never replaced. Splits from Alpaca's corporate actions
  go to `corporate_actions`. Every request is recorded (`price_captures` with the Alpaca source, `logs/web_requests.log`);
  a failure is reported and the run continues.
- **Step 2 with Alpaca:** a close is lost only if neither source has it (Alpaca answered without the bar, or 5 more
  sessions have opened); a split inside an outcome's window flags it `split_in_window` (not adjusted). Then the
  open-based measures (`open_outcomes`): entry = the open of the same entry session; horizon 0 = the day-1 move (open to
  close); horizon N = from that open to the close-based exit. Split-adjusted (`split_adjusted`). Without Alpaca keys no
  open-based outcome is created and the v0 rules apply unchanged.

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
- With the branch of 2026-10-16: a "Haber kapsamı" section (news coverage: fresh headlines, events, texts read by
  source, same event, over the limit, failures by reason, reading time, page opens, Finviz loads, EDGAR requests;
  since 2026-10-27 a "Tarayıcı" line: Chrome starts, restarts after a crash, pages retried, texts lost to a crash), an
  Alpaca line under the prices (opens, filled closes, the cross-check and differing closes, splits, errors) and a table
  of the open-based measures taken in the run; the weekly scorecard shows the open-based measures by group and horizon
  next to the close-to-close ones; the review file shows each candidate's news reading and the complete texts, and
  the run's news line ends with the same browser counts (a page read after a Chrome restart shows the crash note).

## Tables written

`baselines`; with steps 1–2: `price_captures`, `price_bars`, `outcomes`; with Alpaca: `open_outcomes`,
`corporate_actions`.

## Tests

`tests/audit/test_price_bars.py`, `tests/audit/test_measure.py`, `tests/audit/test_alpaca_measures.py`,
`tests/prices/test_alpaca.py`, `tests/app/test_daily.py`, `tests/e2e/test_daily_run.py`.
