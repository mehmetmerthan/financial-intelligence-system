# Status (2026-11-04)

Read this first in a new session, then `../CLAUDE.md`. It says where the project stands, how to run it, what is still
open and what comes next. History (the old handoff, the v0 build log, the mapping log) is in `history/`.

## 1. What exists

**Catalyst Capital** is an AI-agent firm that looks for US small caps likely to move on real news or catalysts
([00-vision.md](00-vision.md)). v0 is a prediction lab: it never trades.

- **Finviz gateway** (`src/company/services/finviz/`): the only door to free Finviz (library, `finviz` CLI, MCP
  server), with request spacing, cache, daily cap and circuit breaker. Reads the screener page Finviz introduced on
  2026-10-21 (D48).
- **The daily pipeline** (`company run-daily`), steps 0 → 1 → 2 → 3 → 6 → 4 → 5 → report:

| Step | What | Who | Code |
|---|---|---|---|
| 0 | Preflight: key, prompt-hash drift, fuse, Finviz breaker and health (2 loads), Chrome, backup | app | `app.py` `_preflight` |
| 1 | Prices: Finviz Prev Close (07:00–09:30 New York) and Alpaca daily bars (opens, missing closes, cross-check) | audit | `departments/audit/department.py`, `bars.py` |
| 2 | Measure outcomes (close-to-close and open-based) | audit | `departments/audit/measure.py` |
| 3 | Screens and up to 15 candidates (screener specialist, Opus 5.5; the candidate rule fills short lists) | research | `departments/research/` |
| 6 | Random baseline (5 tickers from the screens' rows) | audit | `departments/audit/department.py` |
| 4 | One assessment per candidate from code-prepared inputs and full news texts (news analyst, Fable 5.1) | research | `departments/research/`, `services/news/` |
| 5 | 0–5 long picks (CEO, Fable 5.1) | executive | `departments/executive/` |
| report | Turkish daily report and review file | audit | `departments/audit/reports.py`, `review.py` |

- **Measurement:** every pick, every assessed candidate, the random group and SPY at 1, 3, 5 and 10 sessions, close to
  close from the first session after the decision, plus open-based measures (D47); a bootstrap scorecard per cohort.
- **Tests:** 576 offline tests (`.venv/Scripts/python -m pytest`) and four mapping checks.

## 2. Where it stands

- **One repository, one branch (D50, 2026-11-04).** The former `finvizz-map` (main) and `finvizz-map-news` (worktree
  of `feat/news-fulltext-alpaca`) are merged into this folder. The production database `data/company.db` was migrated
  from schema 3 to 5 on 2026-11-04 (backup `data/backups/company-before-schema-5-20261104-183443.db`; every row kept).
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
- **The next cohort** (key `e163fe40127eccee`: screener prompt v3, analyst v4 with full news texts, CEO v3, the D49
  fixes) has not run live. Its rehearsals: `20261027-8d59b2` (15 candidates, $4.31, picks KALU, CNOB, INSE, no problems)
  and dry run `20261027-295b66` (completed). News reading in that rehearsal: 27 pages too short, 6 paywalls, 3 timeouts,
  2 bot checks.
- **No scheduled task exists.** Every live run is started by the owner.

## 3. Running it

| Command | What | Network |
|---|---|---|
| `company run-daily --go` | The daily run (`--dry-run`: fake LLM, `data/dryrun.db`; `--force`: start outside the window) | Finviz, news sites, Alpaca, SEC, Anthropic |
| `company measure --go` | Prices and measurement only | Finviz (in the window), Alpaca |
| `company rehearsal --go [--max-candidates N]` | Real models on today's data, `data/dryrun.db`, never measured | all |
| `company report daily [DATE]` / `report weekly` | Rewrite a report from the database | none |
| `company status [--dry-run]` | Runs, spend, open measurements, cohort, gateway, Alpaca and SEC configuration | none |

Run from the project folder with `.venv/Scripts/company.exe`. Commands that can make live requests refuse with exit
code 2 unless `--go` is given (D41); `--go` is the owner's go for that run. Exit codes: 0 done (or not a trading day);
1 a failure, late step, block or fuse stop; 2 refused. Review file of a daily run (no CLI yet, issue j):

```
.venv/Scripts/python -c "from pathlib import Path; from company.services.database.engine import Database; from company.departments.audit.review import write_review; db = Database.for_file(Path('data/company.db')); print(write_review(db, Path('data/reports'), 'RUN_ID')); db.dispose()"
```

**Window** (New York; Istanbul is New York + 8 h from 2026-11-02): 07:00 the start window and price capture open;
08:20 the latest start for a full 15-candidate day (a slow day needs about 21 minutes to the CEO); 08:45 no news page
opens after it; 09:00 `analyst_cutoff`; 09:15 `decision_cutoff`, the start window closes; 09:30 the open, price capture
closes. The usual start is 15:05 Istanbul (07:05 New York in winter).

**What to check in `data/reports/daily-YYYY-MM-DD.md` (Turkish):** the cohort key in the header; "Adımlar" all
`tamam`; "Fiyatlar ve ölçümler" requested = returned; "Sorunlar" = "Sorun yok"; "Veri kalitesi"; "Haber kapsamı"
(texts read, walls, Chrome restarts); the spend line. In the review file: every call's status and `stop_reason`.

**Missed mornings:** Finviz's Prev Close is only captured the next morning, but Alpaca fills a missing close up to 5
sessions later (D47), so a missed day costs that day's analysis, not its closes. A run that ends `blocked` is never
rerun without the owner (issue k).

## 4. Known issues (open)

- **(e)** The mandatory filters cannot be narrowed (Micro only, over $5, one industry); sector filters and signals work.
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
- **Measurement gaps (Phase 2 below):** entry at the next close skips the day-1 move; no costs or slippage; a
  `ticker_missing` or `missing_data` outcome drops out of the averages (survivorship bias); no exit rules.

## 5. Next steps

**Done on 2026-11-04:** `main` pushed to GitHub (by the owner); c1 closed (one `company measure --go`, Alpaca only:
128 closes filled, 76 cross-checked against Finviz without a difference, 47 outcomes finalised, none lost; backup
`data/backups/company-before-c1-closeout-20261104.db`).

**The plan** (approved 2026-11-04; each phase ships with tests, and anything live needs a go):

| Phase | Content |
|---|---|
| 2 Measurement and budget | A monthly LLM cap (~$100) in code; Alpaca as the primary price source (no capture window); open entry as the primary metric; costs and slippage; stop / target / time exits from daily bars; survivorship-safe outcomes; dead code removed; then the scheduled daily scan with a standing go |
| 3 News by API | Alpaca's news API (Benzinga, with article content) as the first text source; the browser reader off by default after a coverage probe |
| 4 Requests | `company ask "<requirements>"` and an MCP tool: the CEO turns the request into a validated brief, the firm runs on it, the answer is measured |
| 5 Risk department | Independent, code first: dilution (EDGAR S-1 / S-3 / 424B / 8-K), reverse splits, promotion, liquidity; a veto the CEO's validator enforces |
| 6 Lab | Point-in-time backtests and event studies on Alpaca bars and news, then the agents' added value on post-cutoff windows; output `config/playbook.yaml` (revises D44) |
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
  per run. The daily fuse is $60 (worst-case full day $43.05).
