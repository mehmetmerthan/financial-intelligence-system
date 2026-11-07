# The Lab: event studies (Phase 6, D56)

The Lab answers one question before any agent is involved: **how has the firm's trade done after simple events in small
caps?** The trade is the same one the Audit measures: buy at the next session's open, then the rules of
`config/measurement.yaml` with their assumed costs. The answers are the base rates the screener, the analysts and the
CEO must beat. The Lab is not a department and never takes part in a run. Code: `src/company/lab/`. Data:
`data/lab.db`.

```
.venv\Scripts\company.exe lab fetch --go [--start 2024-01-01] [--end YYYY-MM-DD]
.venv\Scripts\company.exe lab study [--holdout-from 2025-07-01] [--min-price USD]
.venv\Scripts\company.exe lab exits [--holdout-from 2025-07-01] [--min-price USD]
.venv\Scripts\company.exe lab filings --go [--since 2023-12-01]
.venv\Scripts\company.exe lab earnings [--holdout-from 2025-07-01] [--min-price USD]
.venv\Scripts\company.exe lab dilution [--holdout-from 2025-07-01] [--min-price USD]
.venv\Scripts\company.exe lab form4 --go
.venv\Scripts\company.exe lab insiders [--holdout-from 2025-07-01] [--min-price USD] [--db lab-2020.db]
.venv\Scripts\company.exe lab news --go [--since DATE] [--db lab-2020.db]
.venv\Scripts\company.exe lab catalysts [--holdout-from 2025-07-01] [--min-price USD] [--db lab-2020.db]
.venv\Scripts\company.exe lab replay --go [--per-day 8] [--cap-usd 300] [--threads 6]
.venv\Scripts\company.exe lab replay-report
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

## `lab exits` (offline): which exit rule suits the firm's trade (D58)

`lab exits` writes `data/reports/lab/exits-<date>-floor<price>.md`. It writes no trades file: there are about 600,000.
Code: `src/company/lab/exit_grid.py`.

**The trade is the firm's own.** The firm decides before the open and buys at that session's open, so these setups
are bought at the open of their signal session (`OPEN_SETUPS` in `study.py`):

| Setup | Signal at session t's open |
|---|---|
| `gap_up_open5` | open at least +5 % over the previous close |
| `gap_up_open10` | open at least +10 % over the previous close (the agents' picks open 10–20 % up after earnings) |
| `baseline_open` | the same fixed 1-in-40 sample of universe days, bought at their open |

**What is known before the open:**
- the universe uses the previous close against the floor and the 20-session averages;
- the cost uses the previous session's dollar volume;
- a split inside the window still excludes the event.

**The rules:** 14, fixed before the data was read (`GRID`):
- hold 0 (the entry session's close), 1, 3, 5 or 10 sessions;
- the primary rule;
- 10, 15 and 20 % stops, with and without the 20 % target;
- the 10 % stop checked on closes only (`Rule.stop_on_close`: the trade leaves at the close of the first session
  that closes at or below it);
- the 10-session rule of `config/measurement.yaml`.

**The comparison:**
- every rule against the primary rule on the same trades: the mean of the per-trade differences, with a 95 % interval
  from a bootstrap over entry days;
- before and from the holdout day;
- the best rule before the holdout, checked on the holdout. Only a holdout interval above zero would support a change.

**First results** (2026-11-06, D58):
- *The firm's trade:* gaps bought at their open lose about 0.7 % per trade under the primary rule.
- *The exit rule:* no rule beats the primary rule on the holdout.
- *Gaps fade:* the losses grow with the holding time when there is no stop.

## `lab filings --go`: the symbols' SEC filings

`lab filings` is live, but talks to SEC EDGAR only, through `services/news/edgar.py`. It needs the contact address in
`.env` (`SEC_CONTACT_EMAIL`), keeps to 2 requests a second and logs every request in `logs/web_requests.log`.
Code: `src/company/lab/filings.py`. It stores, in `data/lab.db`:
- **`filings`:** per symbol with bars, every 8-K (with its item numbers and EDGAR's acceptance time, in New York time),
  10-Q, 10-K, S-1, S-3, F-1, F-3 and 424B filing since `--since`, amendments included. The submissions JSON gives the
  recent filings, and its older pages are read while they reach back past `--since`.
- **`filings_fetched`:** per symbol, when it was done, its CIK, or that EDGAR's current ticker list does not hold it
  (delisted or renamed symbols: their filings cannot be found by ticker).

It is resumable: done symbols are skipped, failed ones retried, and share classes of one CIK are fetched once. A 403
or 429 from the SEC stops it (exit 1).

## `lab earnings` (offline): earnings reactions bought at their open

`lab earnings` writes `data/reports/lab/earnings-<date>-floor<price>.md`. Code: `src/company/lab/earnings.py`. It
measures the pool the firm's screens draw from: stocks reacting to an earnings release (Finviz's "earnings yesterday
after the close" and "today before the open").

**The release and its session:**
- a release is an 8-K (not an amendment) with item 2.02, "Results of Operations";
- its acceptance time dates it, and the 8-K's report date must be the same day, otherwise it is left out (filed late);
- accepted before 09:30 on a session day: the reaction session is that day (`before_open`). Accepted after 16:00 or on
  a day without a session: the next session (`after_close`). Accepted between 09:30 and 16:00: left out, because the
  reaction began before any open;
- every exclusion is counted in the report.

**Setups** (`study.EARNINGS_SETUPS`), fixed before the data was read, all bought at the reaction session's open with the
pre-open universe and costs of `lab exits`:

| Setup | Event |
|---|---|
| `earn_all` | every reaction session |
| `earn_gap_up5` / `earn_gap_up10` | a reaction opening 5 % / 10 % or more above the previous close |
| `earn_gap_down5` | a reaction opening 5 % or more below it |
| `gap_up5_no_earn` | a gap up of 5 % or more of a US filer (it files 10-Q / 10-K) at least 3 sessions from any release |
| `gap_up5_unlisted` | a gap up of 5 % or more of a symbol EDGAR no longer lists (its releases are unknown) |
| `baseline_open` | the fixed sample of universe days |

**Conditions** for `earn_gap_up5` and `earn_gap_down5`, also fixed before the data was read, all known at the open:
- the gap's size;
- the return over the 20 sessions before (the "depressed base" the agents cite);
- SPY above or below its 50-session average;
- the entry price;
- the release's timing.

Each cell is shown before and from the holdout day. With about 30 cells, one in 20 can look good by chance, so only a
cell above zero in both periods with a holdout interval above zero counts as confirmed.

**Limits:**
- the 8-K's acceptance can trail the press release;
- delisted names have no releases here (see `gap_up5_unlisted`);
- the costs are assumptions.

**First results** (2026-11-07, D59; 42,884 releases, 13,405 reactions in the universe):
- *Earnings gaps break even at best:* gaps up of 5 % or more −0.06 % per trade, −0.61 % on the holdout.
- *Gaps without earnings are worse:* −1.19 % per trade, in both periods.
- *No condition is confirmed:* one of 26 cells is above zero in both periods, about what chance gives.

## `lab dilution` (offline): would the Risk veto have helped?

`lab dilution` writes `data/reports/lab/dilution-<date>-floor<price>.md`. Code: `src/company/lab/dilution.py`. It
splits the firm's trade (the open setups of `lab exits`) by what the Risk department (D55) would have said at the
open.

**The flags:**
- the Risk department's own rule functions (`departments/risk/rules.py`) with `config/risk.yaml` as it is;
- applied to the symbol's filings accepted before 09:30 New York on the signal day, and to its reverse splits with
  an ex-date on or before that day;
- each trade falls in one group: `veto`, `warn` (warnings only), `clean`, or `unknown` (the symbol is not in EDGAR's
  ticker list, so its filings are unknown).

**Not tested:**
- thin liquidity (the universe's floors leave almost no name under $1 million a day);
- reverse splits announced for a later ex-date (the data has no announcement dates);
- the warning forms S-3ASR / F-3ASR (`lab filings` does not keep them).

**The test** was fixed before the data was read. The veto is confirmed when the veto group's mean is below the clean
group's both before and from the holdout day, with the holdout interval of the difference below zero. The intervals
resample whole entry days, and the report also shows how much the veto changes the average trade.

**First results** (2026-11-07, D59; gaps of 5 % or more):
- *The groups:* vetoed names lose 2.45 % per trade, names with warnings only 1.24 %, clean names 0.48 %.
- *The test passes:* vetoed minus clean is −2.34 % before and −1.64 % on the holdout (interval −2.68 to −0.48 %).
- *What the veto does:* it removes 8–10 % of the gaps and raises the average trade by +0.17 % in both periods.
- *Decision:* the veto goes on (D60).

## `lab form4 --go` and `lab insiders` (offline): the firm's trade after insiders bought (D61)

`lab form4 --go` is live and calls the SEC only. It downloads SEC's quarterly Insider Transactions Data Sets (the
XML part of every Form 3, 4 and 5 as tab-separated tables, about 8–14 MB a quarter) from 2023q4 into
`data/lab/form345/`. It stores their Form 4 purchases and the purchases' owners in `data/lab.db`.
- *Resumable:* a stored quarter is skipped, and a downloaded file is parsed again without a request.
- *The latest quarter not yet published* (HTTP 404) is noted, not a failure.
- *SEC's two folders:* SEC lists 2026q2 onward under `/files/datastandardsinnovation/` and the older quarters under
  `/files/structureddata/`; the fetch tries both.
- *A refusal* (HTTP 403 / 429) stops the fetch, exit 1.

`lab insiders` writes `data/reports/lab/insiders-<date>-floor<price>.md`. Code: `src/company/lab/insiders.py`.

**A buy:**
- a Form 4 (not an amendment) with an open-market purchase (code P) by a director or an officer;
- traded at most 30 days before the filing, and not under a Rule 10b5-1 plan;
- its value is shares × price.

**When it is known:** a buy is new on the first session after its filing date. A Form 4 counts as filed on the day it
was submitted by 22:00, so one dated before a session was public at its open.

**Which symbol:** by the issuer's CIK. Symbols not in EDGAR's ticker list are matched by the filing's trading symbol.

**Setups:**
- `ins_buy`: any buy;
- `ins_buy_100k`: $100,000 or more;
- `ins_cluster3`: 3 or more buyers in 30 days.

Each is bought at its open as the firm trades, at most once per symbol in 5 sessions. The controls are
`baseline_open` and `gap_up_open5`.

**The tests,** fixed before the data was read:
- an insider setup is confirmed when it is above zero in both periods with a holdout interval above zero;
- the gap test: gaps with a buy in the 30 days before against those without.

**First results** (2026-11-07, D61; 27,426 buys, 3,181 `ins_buy` trades):
- *No insider setup is confirmed:* any buy −0.14 % per trade, $100,000 or more −0.07 %, 3 buyers +0.04 %. Each is a
  little better than a random open, but no interval excludes zero.
- *The gap test fails:* gaps after a recent buy did worse before the holdout and better on it.
- *Exploratory* (section 6, chosen after the tests): held 60 sessions, buys beat a random open by about 1.6–1.8 %, a
  lead for a slower trade outside the mandate.
- *Decision:* nothing changes for the agents.
- *Out of sample* (D62, `--db lab-2020.db`): held 60 sessions, buys beat a random open by 3.01 % on 2020-2023, in six
  of seven years 2020-2026. That is the base of the insider book (D63).

## `lab news --go`: the gap stocks' headlines (D62)

`lab news --go` is live and calls Alpaca's market-data host only (GET `/v1beta1/news`). For every session with gaps
of 5 % or more at the open in the pre-open universe, it stores the news items tagged with those stocks from the 7
days before the open: the headline, the creation time, the source, Alpaca's summary or content (often empty, D53),
the URL and every tagged symbol. It is resumable by session; a failed request leaves its session for the next run.
Code: `src/company/lab/news.py`.

## `lab catalysts` (offline): gaps with and without news (D62)

`lab catalysts` writes `data/reports/lab/catalysts-<date>-floor<price>.md`. Code: `src/company/lab/catalysts.py`.

**The groups,** from the items known at the open:
- `fresh`: at least one item created between the previous session's 16:00 close and the 09:30 open;
- `stale`: none fresh, at least one in the 7 days before;
- `none`: no item in the 7 days;
- `unknown`: the session's news was not fetched.

**The kind of news** of a fresh gap is the first match, in this order, of fixed headline patterns: `offering`,
`deal`, `fda_clinical`, `earnings`, `analyst`, `contract`; else `other`.

**The tests,** fixed before the data was read:
- the news filter: fresh minus none above zero in both periods, with a holdout interval above zero;
- each kind: its gaps' mean net above zero in both periods, with a holdout interval above zero.

## `lab replay --go`: the agents on past gaps they cannot know (D62)

`lab replay --go` is live: SEC EDGAR for the press releases and Anthropic for the calls. It costs API money, which
goes into its own ledger, `data/lab/replay/company.db`, and stops at `--cap-usd` (default $300). The production
database and its monthly cap are not touched. `lab replay-report` writes the report again offline. Code:
`src/company/lab/replay.py`.

- **The window:** sessions from 2026-07-01 to 2026-10-27, after the models' training data. Opus 5.5's ends in June
  2026; asked on 2026-11-07, Fable 5.1 and Opus 5.5 named no event of July to October 2026.
- **The candidates:** up to 8 gaps of 5 % or more per session, in a fixed pseudo-random order.
- **The agents:** the news analyst (prompt v5) and the CEO (prompt v4), with the live models, settings and
  validators.
- **The analyst's input** has the live structure, built from what was known before the open:
  - the quote from the daily bars;
  - Alpaca's headlines of the 7 days before;
  - the 8-K / 6-K press releases (EX-99) accepted in those days;
  - the full texts within the live limits;
  - directors' and officers' purchases of the 90 days before.
  Fundamentals, float, short interest, ratings and Finviz's other news sources are missing, and the input says so.
- **The tests,** fixed before any call:
  - the CEO's picks minus all replayed gaps above zero, with the interval above zero (the agents add value);
  - the picks' mean net above zero, with the interval above zero (profitable after costs);
  - the same two for the analyst's `up` ratings with confidence 4–5.

**First results** (2026-11-07, D62):
- *The catalyst study:* fresh news does not lift the gaps (fresh −0.01 % per trade before 2025-07-01, −0.88 % on the
  holdout; no news −0.95 % and −0.71 %), and no kind of news pays. Contract news loses against the other fresh gaps
  (−2.25 % on 2024-2026, −1.80 % out of sample on 2020-2023): the Risk veto of D64.
- *The replay:* 565 assessments and 79 CEO sessions ($91.18 in the replay's ledger). The replayed gaps lost 2.68 % per
  trade, the CEO's picks 2.06 % (+0.62 % against all gaps, interval −1.49 to +2.72 %): no test passes. Held 5
  sessions without stop or target, the picks did 4.33 % better than all gaps (exploratory): the agents avoid many
  crashes, which the 10 % stop also cuts.

## An earlier period: `--db lab-2020.db` (D62)

`lab fetch`, `lab form4`, `lab news`, `lab insiders` and `lab catalysts` take `--db` for another Lab database under
`data/`. `data/lab-2020.db` holds 2020-01 to 2024-03 (4.7 million bars, the insider data sets from 2019q4, the gap
stocks' news). It was built to test leads from 2024-2026 on years no test had read; the symbols' CIKs come from
`data/lab.db`. Results (D62):
- *Insider buys held 60 sessions* beat a random open by 3.01 % (months resampled: +0.14 to +5.45 %), the base of the
  insider book (D63);
- *contract news* lost 1.80 % per trade against the other fresh gaps (−3.28 to −0.31 %).

## `lab swing` (offline) and `lab swing-data --go`: short-term strategies (D65)

`lab swing` writes `data/reports/lab/swing-<date>-floor<price>.md`. Code: `src/company/lab/swing.py`, whose
docstring holds the setups, rules, costs and pass test, fixed before the data was read. It reads `data/lab-2020.db`
for 2020-2023 and `data/lab.db` for 2024 onwards:
- **fade** (short): small caps opening 10 % or more up, sold short at that open; a 20 % buy stop or 5 sessions, and
  an assumed borrow of 20 % a year;
- **pullback** (long): small caps above their 100-session average with a 2-session RSI below 10, bought at the next
  open, sold at the first close above the 5-session average (at most 5 sessions);
- **etf_dip** (long): the same on SPY, QQQ and IWM above their 200-session average (at most 10 sessions).

`lab swing-data --go` (Alpaca only, 3 requests) stores today's asset list with its lending flags (`borrow`) and the
three ETFs' daily bars since 2019 (`etf_bars`) in `data/lab.db`.

**First results** (2026-11-07, D65): none passes. The fade loses 0.20 % and 0.36 % per trade after costs and borrow
(before costs the gaps fade by 0.5 to 1.6 %), and more in the names Alpaca lends today. The pullback loses 0.15 % and
0.21 % (before costs +0.3 %). The ETF dips made +0.42 % per trade on 2024 onwards but +0.02 % on 2020-2023.
