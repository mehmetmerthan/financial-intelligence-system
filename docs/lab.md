# The Lab: event studies (Phase 6, D56)

The Lab answers one question before any agent is involved: **how has the firm's trade done after simple events in small
caps?** The trade is the same one the Audit measures: buy at the next session's open, then the rules of
`config/measurement.yaml` with their assumed costs. The answers are the base rates the screener, the analysts and the
CEO must beat. The Lab is not a department and never takes part in a run. Code: `src/company/lab/`. Data:
`data/lab.db`.

```
.venv\Scripts\company.exe lab fetch --go [--start 2024-01-01] [--end YYYY-MM-DD]
.venv\Scripts\company.exe lab study [--holdout-from 2025-07-01] [--min-price USD]
```

## `lab fetch --go`

`lab fetch` is live, but uses Alpaca only, free on the Basic plan, with every request logged in
`logs/web_requests.log`.
- **Universe:** Alpaca's asset list, active and inactive (delisted or renamed) symbols. It comes from the read-only
  GET `/v2/assets` on the paper-trading host the keys belong to; that is the only path used on that host (D56).
- **Bars:** the raw daily bars and splits of every eligible symbol and SPY.
- **Eligible symbols:** US equities on NYSE, NASDAQ or NYSE American with plain 1–5 letter symbols. Excluded by name:
  funds, trusts, warrants, rights, units, notes, preferreds and SPACs.
- **Resumable:** symbols are fetched in chunks of 200. A chunk counts as done only when every request in it answered;
  a rerun skips done chunks and repeats the rest.

## `lab study` (offline)

`lab study` writes `data/reports/lab/study-<date>-floor<price>.md` and every trade to `trades-<date>-floor<price>.csv`
(the first run, at $1, wrote `study-2026-11-05.md`).

**Universe per day,** computed from the bars only:
- close of at least the firm's price floor: the last-close bound of `config/finviz_rules.yaml`, $5 since D57
  (`--min-price` sets another one; the first run used $1);
- 20-session average volume of at least 200,000 shares (the screen rules);
- 20-session average dollar volume of at most $100 million. This stands in for "small cap", because the market-cap
  history is not in the data.

**Setups,** fixed before the data was read:

| Setup | Event on session t |
|---|---|
| `gainer_rvol` | close at least +10 % over the previous close, on at least 3 × the average volume |
| `gap_up_rvol` | open at least +10 % over the previous close, on at least 3 × the average volume |
| `loser_rvol` | close at least −10 %, on at least 3 × the average volume |
| `baseline` | a fixed 1-in-40 sample of all universe days (the unconditional rate) |

**The trade:**
- Entry at the open of the session after t.
- Exits and costs from the Audit's `first_exit` and `round_trip_cost`. The dollar volume for the cost is session t's.
- SPY over the same holding period.
- A symbol whose bars end early leaves at its last close, so delisted names stay in the results.
- No bar on the entry session counts as `no_entry`.
- An event whose window touches a split ex-date is left out and counted (the prices are raw).

**Statistics** per setup, rule and period (all; before `--holdout-from`; from it):
- mean and median net return;
- win rate;
- mean return over SPY;
- average cost and how the trades exited;
- a 95 % interval of the mean, from a bootstrap that resamples whole entry days.

**First results** (2026-11-05): see D56 and D57 in `decisions/0002-foundation-decisions.md`.
- *At a $1 floor:* every price-and-volume setup loses after costs, by about 2 % per trade under the primary rule, and
  the sub-$5 names lose most.
- *At the firm's $5 floor:* the movers lose 0.5–0.9 % per trade and a random universe day 0.23 %. Before costs the
  movers are about flat.

**Limits:**
- The costs are assumptions.
- Daily bars cannot order a day's high and low, so both levels in one bar count as the stop.
- There is no news and no market cap in the data.
- Symbols reused by a later company share one series.
