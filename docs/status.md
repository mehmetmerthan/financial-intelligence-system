# Status (2026-12-01)

**The project is shelved (D66, 2026-12-01).** An independent audit confirmed that no version of the trading idea
makes money after costs. It also corrected two claims made below: the insider lead is not a confirmed signal, and
the agents' picks are an average stock. The scheduled daily run is disabled and no cohort runs. Sections 1 to 6
describe the system as it stood on 2026-11-07 and are kept as the record; where they disagree with D66
([decisions](decisions/0002-foundation-decisions.md)), D66 holds.

Read this first in a new session, then `../CLAUDE.md`. It says where the project stands, how to run it, what is still
open and what comes next. History (the old handoff, the v0 build log, the mapping log) is in `history/`.

## 1. What exists

**Catalyst Capital** is an AI-agent firm that looks for US small caps likely to move on real news or catalysts
([00-vision.md](00-vision.md)). v0 is a prediction lab: it never trades.

- **Finviz gateway** (`src/company/services/finviz/`): the only door to free Finviz (library, `finviz` CLI, MCP
  server), with request spacing, cache, daily cap and circuit breaker. Reads the screener page Finviz introduced on
  2026-10-21 (D48).
- **The daily pipeline** (`company run-daily`), steps 0 → 1 → 2 → 9 → 3 → 6 → 8 → 4 → 5 → report:

| Step | What | Who | Code |
|---|---|---|---|
| 0 | Preflight: key, prompt-hash drift, daily fuse and monthly cap, Finviz breaker and health (2 loads), Chrome, backup | app | `app.py` `_preflight` |
| 1 | Prices: Finviz Prev Close (07:00–09:30 New York) and Alpaca daily bars (open, high, low, volume, missing closes, cross-check) | audit | `departments/audit/department.py`, `bars.py` |
| 2 | Measure outcomes: trade outcomes (primary), close-to-close, open-based; the insider book's positions (D63) | audit | `departments/audit/trades.py`, `exits.py`, `measure.py`, `insider_book.py` |
| 9 | The insider book (D63, code only): one Finviz page of the latest insider buys; directors' and officers' new purchases in the Lab's universe become paper positions held 60 sessions | research | `departments/research/insider_scan.py` |
| 3 | Screens and up to 15 candidates (screener specialist, Opus 5.5; the candidate rule fills short lists) | research | `departments/research/` |
| 6 | Random baseline (5 tickers from the screens' rows) | audit | `departments/audit/department.py` |
| 8 | Risk check of every candidate and baseline name; the veto (D60), with contract news (D64) | risk | `departments/risk/` |
| 4 | One assessment per candidate the veto did not remove, from code-prepared inputs and full news texts (news analyst, Fable 5.1) | research | `departments/research/`, `services/news/` |
| 5 | 0–5 long picks (CEO, Fable 5.1) | executive | `departments/executive/` |
| report | Turkish daily report and review file | audit | `departments/audit/reports.py`, `review.py` |

- **Measurement (D51):** the primary measure is the *trade*: every pick, every assessed candidate and the random group
  as a long trade from the open of the first session after the decision, sold at the trade plan's stop (−10 %) or
  target (+20 %), else at the close 5 sessions after the entry session, after assumed costs, with no survivorship bias
  (`config/measurement.yaml`; two more rules are shown next to it). Close-to-close and open-based measures at 1, 3, 5
  and 10 sessions are kept as secondary tables; a bootstrap scorecard per cohort.
- **Budget (D51):** a $100 monthly cap on LLM spend in code (`config/llm.yaml`), next to the $60 daily fuse.
- **Tests:** 704 offline tests (`.venv/Scripts/python -m pytest`) and four mapping checks.
- **Requests (D54):** `company ask "<request>" --go` runs the firm on the owner's words, measured like a daily run.
- **The Lab (D56), first results 2026-11-05:** after costs, buying small caps the day after a +10 % move (or a
  +10 % gap, or a −10 % drop) on 3 × volume lost 1.8–2.3 % per trade under the primary rule (2024–2026, about 19,000
  trades, holdout agrees); a random universe day −0.65 %; below $5 is the worst bucket (gainers −3 %). Inside the $5
  floor (D57) the movers lose 0.5–0.9 % per trade and a random day 0.23 %; before costs the movers are about flat.
  The agents must beat these base rates, not zero. Details: `data/reports/lab/study-2026-11-05-floor5.md` (the $1
  run: `study-2026-11-05.md`), D56, D57.
- **Exit rules and the firm's own trade (D58, 2026-11-06):**
  - **The trade:** a gap of 5 % or more bought at that day's open loses 0.7 % per trade under the primary rule (10 %
    gaps: −1.2 % on the holdout). The random open loses 0.26 %.
  - **The exit rule stays:** none of a fixed grid of 14 exit rules beats the primary rule on the holdout.
  - **Gaps fade** in the days after the open, and the 10 % stop cuts that tail.
  - Details: `data/reports/lab/exits-2026-11-06-floor5.md`.
- **Earnings and dilution (D59, 2026-11-07)**, from 456,545 SEC filings of 5,345 symbols:
  - **Earnings gaps** bought at their open break even at best (−0.06 % per trade, −0.61 % on the holdout); gaps
    without earnings lose 1.19 %. No condition holds up, so no playbook.
  - **The Risk veto works on the firm's trade:** vetoed gaps lose 2.45 % per trade and clean ones 0.48 %, in both
    periods; the veto removes 8–10 % of the gaps and raises the average trade by 0.17 %.
  - Details: `data/reports/lab/earnings-2026-11-07-floor5.md`, `dilution-2026-11-07-floor5.md`.
- **Insider buying (D61, 2026-11-07)**, from SEC's Form 4 data sets 2023q4–2026q3 (27,426 buys by directors and
  officers):
  - **No edge at the firm's horizon:** buying at the open after a buy was filed loses 0.14 % per trade (bigger buys
    and clusters of 3 buyers come out near zero), a little better than a random open, with no interval that excludes
    zero.
  - **No filter for the gaps:** gaps after a recent insider buy did worse before the holdout and better on it.
  - **A lead, not a rule:** held 60 sessions, buys beat a random open by about 1.6–1.8 % (exploratory, outside the
    mandate's 5-session trade).
  - Details: `data/reports/lab/insiders-2026-11-07-floor5.md`.
- **News, the agents' replay and an out-of-sample period (D62, 2026-11-07):**
  - **News does not lift gaps:** gaps with fresh news lose about as much as the others; no kind of news pays.
    Contract or partnership news loses 2.25 % per trade more than other news gaps on 2024-2026 and 1.80 % more out of
    sample on 2020-2023, so the Risk department now vetoes it (D64).
  - **The agents replayed** on 567 gaps of July-October 2026, after their models' training data ($91.18):
    - the CEO's picks lost 2.06 % per trade, +0.62 % against all gaps (not significant), with all gaps at −2.68 %;
    - without the 10 % stop the picks beat all gaps by 4.3 % (exploratory): they avoid many crashes, but they do not
      make money.
  - **Insider buys held 60 sessions, out of sample:** +3.0 % against a random open on 2020-2023, in six of seven
    years 2020-2026. They are the insider book (D63).
  - Details: `data/reports/lab/catalysts-*.md`, `replay-2026-11-07.md`, `insiders-lab-2020-2026-11-07-floor5.md`.
- **Short-term strategies on 2020-2026 (D65, 2026-11-07):** none passes the fixed test.
  - Shorting small caps that gap up 10 % at the open: −0.20 % and −0.36 % per trade after costs and borrow; worse in
    the names a broker can lend.
  - Buying pullbacks in rising small caps: −0.15 % and −0.21 % (the costs exceed the edge).
  - Buying dips in SPY, QQQ and IWM: +0.42 % per trade on 2024-2026, +0.02 % on 2020-2023.
  - Details: `data/reports/lab/swing-2026-11-07-floor5.md`.
- **Universe (D43, D57):** US stocks without funds or shells, market cap $50M–$2B, price over $5 (also at the last
  close), average volume over 200,000 shares (`config/finviz_rules.yaml`, `config/mandate.yaml`).
- **Risk department (D55, D60):** step 8, code only, before the assessments: SEC offerings and 8-K items 3.02 / 3.01,
  reverse splits and dollar volume for every candidate and baseline name. Since 2026-11-07 its veto is on: a vetoed
  candidate is not assessed, so the CEO never sees or picks it (the Lab's evidence: D59). Since D64 a candidate with
  fresh contract news is vetoed too.
- **The insider book (D63):** step 9 records paper positions in the new insider buys of directors and officers each
  morning; step 2 measures them over 60 sessions; the daily report's section "İçeriden alım defteri". Nothing is
  traded. It was built as the only signal with an edge in two independent periods; D66 withdraws that claim (against
  the average stock of the same days the lead is +0.5 % and +0.9 %, and neither interval excludes zero).

## 2. Where it stands

- **One repository, one branch (D50, 2026-11-04).** The former `finvizz-map` (main) and `finvizz-map-news` (worktree
  of `feat/news-fulltext-alpaca`) are merged into this folder. The production database `data/company.db` was migrated
  from schema 3 to 5 and then to 6 (trade outcomes) on 2026-11-04 (backups `company-before-schema-5-20261104-183443.db`
  and `company-before-schema-6-20261104-213942.db` in `data/backups/`; every row kept).
  The rehearsal database is `data/dryrun.db`; the pre-c1 rehearsals are in `data/archive/main/`.
- **Cohort c1 (`55154a9d7325192f`) ended on 2026-10-22 (D48)** when Finviz moved its screener. It produced 3 daily
  runs, 5 CEO picks on 2 days and $6.22 of LLM spend. Final (all 188 outcomes measured on 2026-11-04; close to close,
  no costs):

| Group | n | 5 sessions: mean / median | 10 sessions: mean / median | Up after 10 |
|---|---|---|---|---|
| CEO picks (BETR, DGXX, PRLD, ENVX, TRDA) | 5 | +4.9 % / +2.2 % | +34.7 % / +9.0 % | 4 of 5 |
| All assessed candidates | 27 | −1.8 % / −1.2 % | +7.2 % / +0.2 % | 14 of 27 |
| Random baseline | 15 | −7.1 % / −6.9 % | +2.9 % / +3.1 % | 8 of 15 |

  SPY averaged −0.4 % over the 10-session windows. BETR (+132 %) and ENVX (+44 %) carry the CEO's 10-session mean.
  Five picks from two days, made by the old prompts, are no evidence either way.
- **The current cohort is `78b34c716db21b1c` (D64):** cohort `fe14bfd982c713cb` with the Risk veto (D60) and its
  contract-news rule on. Its first run is the scheduled run of Monday 2026-11-09. Key `210a1b1fd2287d4f` (the veto
  without the news rule) never ran. Cohort `fe14bfd982c713cb` ran on 2026-11-05 and 11-06 (7 picks, still measured to
  their end); the shadow checks of both runs would have vetoed no pick.
- **Cohort `fe14bfd982c713cb`** (screener prompt v3, analyst v5, CEO v4, the mandate's trade plan, the $5 price
  floor of D57, the D49 fixes); the first scheduled run (2026-11-05) opened it. Key
  `78a0443ad95724e5` (the same with the $1 floor, rehearsed below) never ran in production. The prompts differ from the
  rehearsed ones (analyst v4, CEO v3, key `e163fe40127eccee`)
  only in the sentences about the entry and the measurement (D51). Rehearsal of the new prompts: `20261105-291152`
  (2026-11-04 at 15:18 New York, 8 candidates, every answer valid, $2.16, no pick: all 8 reported earnings after that
  day's close; 11 of 14 texts read, 1 bot check, 1 paywall). Earlier key: rehearsal `20261027-8d59b2` (15 candidates,
  $4.31, picks KALU, CNOB, INSE) and dry run `20261027-295b66`.
- **The daily run is scheduled (D52):** Task Scheduler task `catalyst-capital company run-daily`, every day at 15:05
  Istanbul, `run-daily --go`, under the owner's standing go (`how-to/schedule-daily-run.md`); first run 2026-11-05. The
  PC must be on and the owner logged on. **Disabled on 2026-12-01 (D66)**; its last run was that day's.

## 3. Running it

| Command | What | Network |
|---|---|---|
| `company run-daily --go` | The daily run (`--dry-run`: fake LLM, `data/dryrun.db`; `--force`: start outside the window) | Finviz, news sites, Alpaca, SEC, Anthropic |
| `company measure --go` | Prices and measurement only; any time of day (Alpaca reads sessions settled 4 h after the close) | Finviz (07:00–09:30 only), Alpaca |
| `company rehearsal --go [--max-candidates N]` | Real models on today's data, `data/dryrun.db`, never measured | all |
| `company lab fetch --go` / `company lab study [--min-price USD]` | The Lab (D56, `lab.md`): Alpaca's asset list and daily bars into `data/lab.db`; event studies of the firm's trade, report in `data/reports/lab/` | Alpaca (fetch only) |
| `company lab exits [--holdout-from DATE] [--min-price USD]` | The exit-rule study (D58, `lab.md`): gaps bought at their own open under a fixed grid of exit rules, each against the primary rule | none |
| `company lab filings --go [--since DATE]` | The Lab's SEC filings (`lab.md`): every symbol's 8-K (items, acceptance time), 10-Q / 10-K and offering filings into `data/lab.db`; resumable | SEC EDGAR |
| `company lab earnings [--holdout-from DATE] [--min-price USD]` | The earnings study (`lab.md`): earnings reactions bought at their open, with controls and conditions known at the open | none |
| `company lab dilution [--holdout-from DATE] [--min-price USD]` | The Risk veto's study (`lab.md`): the firm's trade split by the Risk rules' flags at its open | none |
| `company lab form4 --go` | SEC's quarterly insider data sets (`lab.md`) into `data/lab/form345/`, their Form 4 purchases into `data/lab.db`; resumable | SEC |
| `company lab insiders [--holdout-from DATE] [--min-price USD] [--db NAME]` | The insider study (`lab.md`, D61): the firm's trade after directors' and officers' purchases, and gaps with and without a recent buy | none |
| `company lab news --go [--since DATE] [--db NAME]` | The gap stocks' Alpaca news of the 7 days before each gap session's open (`lab.md`, D62); resumable | Alpaca |
| `company lab catalysts [--holdout-from DATE] [--min-price USD] [--db NAME]` | The catalyst study (`lab.md`, D62): gaps with fresh, stale or no news, by kind of news | none |
| `company lab replay --go [--per-day N] [--cap-usd USD] [--threads N]` / `lab replay-report` | The analyst and the CEO replayed on gaps after their training data (`lab.md`, D62); its own ledger and cap | SEC, Anthropic |
| `company lab swing-data --go` / `lab swing` | Today's lending flags and the ETFs' bars; the short-term strategies on 2020-2026 (`lab.md`, D65) | Alpaca / none |
| `--db lab-2020.db` | Another Lab database for an earlier period (2020-2024, D62), with `lab fetch`, `form4`, `news`, `insiders`, `catalysts` | — |
| `company ask "<request>" --go [--max-candidates N]` | The firm on your request (D54, `how-to/ask-the-firm.md`): production database, measured, outside the daily scorecard; refused 06:30–09:30 New York on trading days | all |
| `company report daily [DATE]` / `report weekly` | Rewrite a report from the database | none |
| `company status [--dry-run]` | Runs, spend (this month against the cap), open measurements, cohort, gateway, Alpaca and SEC configuration | none |

Run from the project folder with `.venv/Scripts/company.exe`. Commands that can make live requests refuse with exit
code 2 unless `--go` is given (D41); `--go` is the owner's go for that run. Exit codes: 0 done (or not a trading day);
1 a failure, late step, block, fuse or cap stop; 2 refused. Review file of a daily run (no CLI yet, issue j):

```
.venv/Scripts/python -c "from pathlib import Path; from company.services.database.engine import Database; from company.departments.audit.review import write_review; db = Database.for_file(Path('data/company.db')); print(write_review(db, Path('data/reports'), 'RUN_ID')); db.dispose()"
```

**Window** (New York; Istanbul is New York + 8 h from 2026-11-02): 07:00 the start window and price capture open;
08:20 the latest start for a full 15-candidate day (a slow day needs about 21 minutes to the CEO); 08:45 no news page
opens after it; 09:00 `analyst_cutoff`; 09:15 `decision_cutoff`, the start window closes; 09:30 the open, price capture
closes. The usual start is 15:05 Istanbul (07:05 New York in winter).

**What to check in `data/reports/daily-YYYY-MM-DD.md` (Turkish):** the cohort key in the header; "Adımlar" all
`tamam`; "Fiyatlar ve ölçümler" requested = returned, and its "İşlem sonuçları" table (the trades that ended);
"Sorunlar" = "Sorun yok"; "Veri kalitesi"; "Haber kapsamı" (texts read, walls, Chrome restarts); the spend line (this
month against the cap). In the review file: every call's status and `stop_reason`. The weekly scorecard (`company report
weekly`) leads with the primary trade rule, net of costs.

**Missed mornings:** Finviz's Prev Close is only captured the next morning, but Alpaca fills every missing value at
any later time (D51), so a missed day costs that day's analysis, never its prices. A run that ends `blocked` is never
rerun without the owner (issue k).

## 4. Known issues (open)

- **(e)** The mandatory filters cannot be narrowed (Micro only, over $10, one industry); sector filters and signals work.
- **(f)** The screener tends to use one sort for every screen; the prompt asks it to vary.
- **(g)** Step 0 stores no start time, so reports show no duration for it (about 5 s).
- **(j)** No CLI for a daily run's review file (the one-liner in §3).
- **(k)** No resume of a blocked run: after a Finviz block every later step is `skipped` and never retried; `run-daily`
  refuses a blocked day (exit 1) and `measure --go` still saves closes (`_blocked_refusal` in `app.py`).
- **(l)** Finviz-hosted article pages: the reader stops using them after two parse failures in a run.
- **(m)** The wire-site search is built but off (`sources.wire_search.enabled: false`).
- **(n)** Alpaca's open and close are bar values, not guaranteed to equal the official auction prices (closes are
  cross-checked against Finviz; opens have no second source).
- **(o)** Splits can arrive late in Alpaca's corporate actions; dividends are not adjusted.
- **(p)** Event grouping is a word-and-time heuristic; a commentary piece usually forms its own event.
- **(q)** The candidate rule reads Finviz's News Time as displayed; a new display form counts as not fresh.
- **(r)** The Yahoo fallback depends on Yahoo's news page listing the headline.
- **(s)** Trading costs are assumed buckets (`config/measurement.yaml`), not measured fills; exits from daily bars
  cannot tell the order of high and low (both levels in one bar count as the stop) and fill touched levels at their
  price. The Lab (Phase 6) or paper trading can calibrate both.
- **(u)** The memory brief the analyst reads still shows close-to-close outcomes (changing it is a new cohort).
- **(v)** The Lab's survivorship coverage is partial: Alpaca's asset list holds only part of the delisted names (190
  symbols stop trading inside 2024–2026), so its base rates are, if anything, too kind.
- **(w)** At about $5.2 per daily run, the $100 monthly cap fits a month of about 19 trading days. In longer months
  (December 2026: 22) the last days run without LLM steps: the preflight stops them once a minimal day no longer fits
  (`app.py`). Raising the cap is the owner's decision; a cheaper analyst first pass or fewer candidates is a new cohort.

## 5. Next steps

**Done on 2026-11-04:** `main` pushed to GitHub (by the owner); c1 closed (one `company measure --go`, Alpaca only:
128 closes filled, 76 cross-checked against Finviz without a difference, 47 outcomes finalised, none lost; backup
`data/backups/company-before-c1-closeout-20261104.db`). Phase 2 built (D51): the monthly cap, prices no clock can
lose, trade outcomes as the primary measure, the agents told the trade plan (new cohort `78a0443ad95724e5`),
`verify-prices` removed. Then, under the owner's standing go (D52): Finviz's quote page of 2026-11-04 repaired (new
industry link, analyst ratings in a new table, a health check that tolerates a few of Finviz's blanks); the monthly
cap counts rehearsal spend; rehearsal `20261105-291152` of the new prompts; the scheduled task created.

**Done on 2026-11-05:** the Lab (D56) built and run, with Alpaca's read-only asset list for delisted names; the
price floor raised from $1 to $5 on the owner's go (D57, new cohort `fe14bfd982c713cb`), the Lab rerun at $5.

**Done on 2026-11-06:**
- **Second scheduled run** (`20261106-4e4410`, 15:05–15:20 Istanbul): 4 picks (ETON, LASR, PANL, TSSI), $5.23.
- **The exit-rule study (D58):** the exit rule stays. The firm's own trade, the gap bought at its open, is the agents'
  bar.
- **Finviz health warning:** the warning about empty `insider_own` / `insider_trans` concerns MSFT's page. The
  candidates' quote pages carry both values.

**Done on 2026-11-07:**
- **The Lab's SEC filings:** `company lab filings --go` (SEC only, 5,405 requests, none refused): 456,545 filings.
- **The earnings study and the dilution study (D59):** no edge in earnings gaps, so no playbook; the Risk veto
  confirmed on the firm's trade.
- **The Risk veto on (D60):** step 8 before step 4, vetoed candidates not assessed; new cohort `210a1b1fd2287d4f` from
  Monday's run.
- **The insider study (D61):** `company lab form4 --go` (SEC only, 16 requests, none refused), then `company lab
  insiders`: no edge at the firm's horizon, so nothing changes for the agents.
- **On the owner's go for budget and historical tests (D62-D64):**
  - live: Alpaca news (2,579 requests); 2020-2024 bars (1,136); SEC data sets (16) and press releases (409
    requests); one Finviz page (the insider page probe); the replay's Anthropic calls ($92.04 with a first attempt);
  - the catalyst study and the replay: no edge, and contract news goes into the Risk veto, as a new cohort
    `78b34c716db21b1c`;
  - the insider lead holds out of sample: the insider book is built (step 9, schema 7);
  - short-term strategies (D65): `lab swing-data --go` (3 Alpaca requests), then `lab swing`: none passes.

**The plan** (approved 2026-11-04; the owner's standing go of D52 covers the phases one after another, each with tests;
deleting data, trading, raising the budget and the other D52 exceptions still need the owner's go):

| Phase | Content |
|---|---|
| 2 Measurement and budget | **Done (D51, D52)**: the monthly cap, Alpaca filling every price at any time, the trade (open entry, stop / target / time exits, costs, no survivorship bias) as the primary measure, the agents told the trade plan, the scheduled daily scan |
| 3 News by API | **Closed (D53)**: the coverage probe showed Alpaca's news content is a short AI summary (fiscal.ai) or empty (Benzinga); 6 of 18 headlines matched, none with a full text. The browser reader and its fallbacks stay |
| 4 Requests | **Built (D54)**: `company ask "<request>" --go`, every agent reads the request, the mandate's limits stay, the answer is measured. Left: an MCP tool and an "asks" section in the weekly scorecard |
| 5 Risk department | **Built in shadow mode (D55)**: dilution (S-1 / S-3 / F-1 / F-3 / 424B, 8-K 3.02), delisting notices (8-K 3.01), reverse splits, dollar volume. The Lab confirmed the veto (D59); **the veto is on (D60)**: vetoed candidates are not assessed; contract news vetoed too (D64). Left: promotion signals |
| 6 Lab | **Step 1 built (D56)**: the universe with delisted symbols (Alpaca's read-only asset list), daily bars, four price-and-volume setups measured as the firm's trade; the exit-rule study (D58: the primary rule stays); SEC filings, the earnings and dilution studies (D59: no edge in earnings gaps, the Risk veto confirmed); the insider study (D61: no edge at the firm's horizon); news gaps, the agents' replay and the 2020-2023 period (D62: no edge; contract news vetoed; insider buys held 60 sessions confirmed, the insider book D63); short-term strategies on 2020-2026 (D65: none passes). Left: the insider book's weekly scorecard, a second replay window on sessions after the models' training data |
| 7 Discovery and the CEO | Playbook scanners next to the LLM screener; one bounded CEO follow-up round; horizons 1/3/5/10 |
| later | Alpaca paper trading with a risk engine and a realism ledger, only after positive expectancy after costs |

**Other owner items:** whether the Anthropic key belongs to the Console organisation linked to the Max plan (D26);
yearly upkeep of `config/finviz_market_calendar.yaml` (NYSE holidays).

## 6. Working notes

- **Line endings:** `.gitattributes` `* -text` keeps every file byte for byte; about 330 tracked files are CRLF (among
  them `CLAUDE.md`, most of `src/company/services/finviz/`, `docs/gateway/README.md`). Keep each file's endings and
  check with `git ls-files --eol` before a commit.
- **Windows tooling:** write scripts to the scratchpad and run them with `.venv/Scripts/python`; heredocs with `\n`
  inside Python strings break easily; `sed` output hides CRs, and Git Bash `sed -i` rewrites CRLF files as LF.
- **Data not in git:** `data/` (databases, backups, reports, caches, EDGAR ticker map) and `logs/` (`requests.log` is
  read by the gateway for its spacing and daily cap; `web_requests.log`; `chromedriver/`).
- **Cost and time observed:** about $0.18–0.29 and 36–50 s per assessment; $2.70–4.31 per full day; 20–42 Finviz loads
  per run. The daily fuse is $60 (worst-case full day $43.05); the monthly cap is $100 (about 21 trading days at
  $3–4.50).
- **Previews:** render a report only inside pytest or with fakes; `Company.build` outside pytest starts the real
  Chrome news reader (on 2026-11-04 a preview script made 10 live page loads that way; they are in
  `logs/web_requests.log`).
