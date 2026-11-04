# Ask the firm (`company ask`)

The firm can run on your own request, besides the scheduled daily scan (decision D54). The screener, the news analyst
and the CEO read your words in their task message and work as on a normal day. The firm's mandate still sets the
limits:
- the small-cap universe of `config/finviz_rules.yaml`;
- long picks only;
- at most 5 picks;
- the trade plan of `config/mandate.yaml`.

A request that conflicts with these limits is served only where it fits them.

```
.venv\Scripts\company.exe ask "Biotech names under $10 with an FDA decision this week; nothing that needs a financing" --go
```

- **Cost:** about $2–4 for 8 candidates, the default. `--max-candidates N` changes it for one request. The spend
  counts toward the $100 monthly cap and the daily fuse, like any run.
- **Time:** about 5–15 minutes. Run it from the project folder.
- **When:** any time, except 06:30–09:30 New York on trading days (14:30–17:30 Istanbul in winter). In that window the
  scheduled daily run needs the run lock, so the ask is refused. If another run holds the lock, it is refused too.
- **Output:** the picks are printed (ticker, conviction, the CEO's Turkish rationale). The Turkish report and a review
  of every hand-off are written to `data\reports\asks\` as `ask-<run>.md` and `review-<run>.md`.
- **Measurement:** each pick, assessed candidate and random-baseline name is a trade from the next session's open
  under the trade plan, measured by the next daily runs (or `company measure --go`). Asks are kept out of the daily
  scorecard, the cohort and the analysts' memory brief, so they never mix with the daily scan's evidence.
- **Exit codes:**
  - 0: done;
  - 1: a failure or a budget stop;
  - 2: refused (no `--go`, an empty or too long request (over 1,500 characters), the daily run's window, or the
    lock).
