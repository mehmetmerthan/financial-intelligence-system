# v0 build log (archived 2026-11-04)

> This was section 15 of `docs/versions/v0.md` until 2026-11-04: what was built, the deviations from the
> spec with their reasons, the live checks, the production runs of cohort c1 and the branch build of
> 2026-10-16. It is kept verbatim as history; links in it are relative to `docs/versions/`. Current state:
> `../status.md`.

## Built (2026-10-09)

Built offline in committed stages (finished brief, desk reviews and the approved plan:
`../history/briefs/V0_BUILD_PROMPT.md`). The live runs started on 2026-10-13, each with the owner's go
("Production runs" below).

### What exists

- **Core** (`src/company/core/`): typed messages and payload contracts, the board (persisted, synchronous delivery),
  departments that publish through transactions, agents (YAML config + versioned prompt + output contract), the step
  engine (ordered step table, cutoff gates, resume, failure policy), the clock with the calendar's session arithmetic,
  configuration and the nominal length limits.
- **LLM gateway** (`src/company/llm/`): the Anthropic adapter (official SDK, always streaming, `output_config` effort
  and structured output, no thinking or sampling parameters, `tool_choice` auto or none, prompt caching) and the fake
  adapter; the tool loop with a final turn, validation with one repair, transient retries, cutoffs and deadlines,
  every call in `llm_calls`, the complete request stored for replay (D38), the reservation guard with the daily fuse.
- **Storage** (`src/company/services/database/`): SQLite via SQLAlchemy, the tables of §7, one backup per New York date.
- **Departments:** research (screener specialist, news analyst), executive (CEO), audit (closes, outcomes, the random
  baseline, the scorecard, Turkish daily and weekly reports); the memory brief with ticker history only (D34).
- **Commands:** `company run-daily --go [--dry-run] [--force] [--calibration]`, `company measure --go`,
  `company report daily [DATE]`, `company report weekly`, `company status`, `company verify-prices --go`. The live
  commands refuse without `--go` (architecture desk 2026-10-09, D41; tests in `tests/app/test_go_guard.py`).
- **Tests:** offline unit tests per package, the end-to-end test of §13.1 (`tests/e2e/`), the architecture rules
  (`tests/test_architecture_company.py`, `tests/finviz/test_architecture.py`), all mapping checks.
- **Results (2026-10-09, commit 8b36e39):** 359 offline tests pass (4 live tests deselected); `check_consistency`,
  `check_capabilities`, `verify_masking` and `check_fixtures` pass. Clean-clone test: a local `git clone` (no `data/`,
  `logs/`, `.env`), run with the existing virtual environment pointed at the clone's `src/` (the dependency install was
  not repeated, to stay offline): 359 tests pass, the four checks and `build_docs` / `build_capabilities` exit 0, and
  `git status` shows only the timestamp line of `docs/finviz/fixture-health.md`.
- **Fresh environment (2026-10-09, clone of commit de09faf):** a new Python 3.10.3 virtual environment in a scratch
  folder, `pip install -e ".[test]"` from PyPI only (exit 0; it resolved newer releases than the development
  environment, e.g. anthropic 1.13.0, pydantic 2.14.0, pytest 9.1.1), then the offline tests: 359 pass. The scratch
  environment was deleted afterwards.
- **Live dry run (2026-10-09, owner's go; fake LLM, live Finviz, no API spend):** 8 page loads, all HTTP 200, no block;
  report `data/reports/dryrun/daily-2026-10-12.md`. Two candidates failed with gateway parse errors on page variants
  not in the fixtures: AACP (a SPAC) has no news table on its quote page, and ABR's `Dividend Est.` / `Dividend TTM`
  cells read `0.81 ( 27.98% )` (spaces inside the parentheses). Fixed by owner decision (D40): the format is known,
  LLM-only cells fall back to their raw text with a parse warning, a missing news table is "no news" with a layout
  guard; tests use the masked debug copies (`tests/data/gateway_pages/`).
- **Owner decisions 2026-10-09, also built:** a cost-drift line in the daily report (above 2 × the median of the
  previous 10 runs); `anthropic==1.12.1` pinned exactly, and the anthropic, pydantic and sqlalchemy versions are
  recorded in every run's config snapshot (a change is noted in the report); `--max-candidates` for dry runs only.
- **Second live dry run (2026-10-09, owner's go; `--max-candidates 15`, fake LLM, no API spend):** 18 page loads,
  all HTTP 200; 15 of 15 candidates assessed; no parse failure and 0 parse warnings; 3 of 15 quote pages without
  a news table (AACP, APMC, ARCI), below the layout guard. Clean clone of commit 0f7a85d: 369 tests pass.
- **`--go` guard (architecture desk 2026-10-09, D41):** see §11.
- **Prompt and mandate review (architecture desk and owner, 2026-10-10; the v1 prompts edited in place, no model had
  used them):** prompts hold no targets (D42; a test checks it); the mandate states the universe and no longer says how
  results are judged; the universe is enforced on every screen by mandatory filters and a market-cap row bound in the
  gateway (D43); the news analyst and the CEO judge whether a move can continue beyond the first session; recent news
  = 7 calendar days; anchors for confidence and conviction; the CEO picks only candidates rated `up` (validator) and
  avoids picks on the same catalyst; `rejected_note` is one field for the day (database schema version 2; a version-1
  database is refused, so `data/dryrun.db` from the dry runs must be moved aside before the next dry run); the screener
  prompt names the catalyst screens as concepts. Found on the way: the gateway's health screen used `cap_mega`, which
  would have conflicted with the mandatory market-cap filter and failed every preflight; it now sets no filter.
- **Desk follow-up (2026-10-10):** no silent drops: per screen, `screens` stores Finviz's total, the rows loaded, the
  rows dropped by the row bound (incl. rows without a market cap) and the rows left, and the daily report shows them
  in a "Taramalar" section; presets that contradict the rules (`large_cap_gainers`) are not offered in the tool
  description or input schema. **Known v0 limitation:** a screen cannot narrow a mandatory filter (e.g. Micro only,
  price over $5, one industry); sector filters and signals remain available. Revisit only if the first runs or weeks
  show that the screener specialist is hampered.
- **Third live dry run (2026-10-10, a Saturday, owner's go; fake LLM, no API spend):** `data/dryrun.db` (schema 1, the
  two earlier dry runs) was moved aside as `data/dryrun-v1.db`; there was no `data/company.db`. 8 page loads, all HTTP
  200: the preflight passed with the universe (health screen and quote); the dry-run screen (relative volume over 2,
  USA) inside the universe had a Finviz total of 52, 20 rows loaded, 1 dropped by the $50M bound (0 without a value),
  19 left; 5 of 5 candidates assessed, 0 parse warnings, 0 quote pages without a news table. On a Saturday the screen
  values reflect Friday's session, not pre-market trading. One more load (owner's go): `ind_stocksonlyspac` alone
  returned 5,291 rows, below the 5,615 of `ind_stocksonly` (2026-10-05), so Finviz applies it.
- **`company rehearsal` (owner request 2026-10-10):** a full live rehearsal with the real models before Monday, so
  the owner and the desk can review how the agents work. It runs steps 3, 6, 4 and 5 in `data/dryrun.db` (run kind
  `rehearsal`; steps 1-2 are published as skipped), with `max_candidates` 8 for that run only, gates and deadlines at
  now + 6 h, and on a non-trading day one extra line in every task message ("Rehearsal on a non-trading day: prices
  and volumes reflect the last regular session, not pre-market trading."). Before any page load or paid call it
  checks the API key and the models with the Models API (no tokens billed); the credit balance shows only on the first
  paid call, and a credit error stops the LLM steps as `budget_reached`. Output: the Turkish daily report and an
  English review (`review-<run>.md`: board messages, the screener's tool calls, screens and candidates, the analyst's
  input and assessment per candidate, the CEO's output in full, every call with tokens, cost and latency; API errors
  verbatim). Rehearsal runs are excluded from scorecards, cohorts, measurement, cost drift and memory briefs by their
  kind. Tests: `tests/app/test_rehearsal.py`.
- **Rehearsal 20261012-0ce3da (2026-10-10, owner's go, v1 prompts):** exit 0, 10 Finviz loads (all HTTP 200), 12 LLM
  calls, $1.13; 4 candidates (of 8 allowed), all assessed; picks ANGO and SVC (conviction 2). Review in
  `data/reports/rehearsal/`. Desk review: the mechanics are clean, the news analyst is strong, the screener is the weak
  link (a short list, every screen sorted by today's change).
- **After that review (desk, 2026-10-10):** the evidence `why_moving` cited by two assessments is in the input: the
  quote page's "why is the stock moving" line (free; time stamp and one-line text above the price; Finviz's summary,
  its sources are not shown). The review now shows it and the complete input JSON of every candidate, so every stated
  fact can be traced (RELL's "19% growth, 5x operating income, record backlog" come from that line; WS's debt/equity
  2.51 from `debt_eq`). Built: every evidence item must quote an input headline or the `why_moving` line with its date
  (validator, one repair; the 18 evidence items of the v1 rehearsal all pass it: the misattribution in RELL's `why`
  text is addressed by the v2 prompt, not by this check); the scorecard splits CEO picks by conviction; the
  `build_screen` tool lists the sort codes (they were not discoverable otherwise); prompts v2: the analyst and the CEO
  judge whether the news is under-reacted, over-reacted or fully priced and say which, the analyst states only facts
  from a headline title, the `why_moving` line or a data field, the screener fills the allowed list, varies the sort,
  does not add the universe filters and describes only what a row shows.
- **Rehearsal 20261012-72a5a6 (v2) and the desk's review (2026-10-11):** exit 0, 13 Finviz loads, 15 calls, $1.59;
  7 candidates, picks SVC and ANGO (conviction 3). Then built: a required `pricing_case` in the assessment
  (`under_reaction`, `over_reaction`, `fully_priced`, `no_catalyst`; analyst prompt v3), stored on `assessments`
  (schema version 3, an additive migration from version 2), shown in the daily report and the review, and split in the
  scorecard for assessments and CEO picks; CEO prompt v3 (the Turkish conviction words "avantaj yok", "zayıf", "hafif
  avantaj", "belirgin avantaj", "güçlü" in `rationale_tr`); `company rehearsal --max-candidates N`; `max_candidates`
  15 and no separate calibration run (owner decision). The screener prompt stays v2.
- **Rehearsal 20261012-fa7699 (v3, 2026-10-11, owner's go):** completed, 8 Finviz loads, 13 calls, $0.92; 3 candidates,
  pick SVC (conviction 3). It confirmed the `pricing_case` schema against the live API and the Turkish conviction
  words in `rationale_tr`. These are the prompt versions of the measurement cohort.

### Deviations from the spec as first written, with reasons

| Deviation | Reason |
|---|---|
| Closes only: entry = the close of the first session after the decision, exits close to close (D30 revised) | Before the open only Prev Close refers to a completed session (§6.2, verified 2026-10-09). **Open-based results can be backfilled later for the same predictions from a historical price source (Alpaca, v0.5).** |
| A daily fuse instead of the $4 daily and $95 monthly caps; no `billing_cycle_day` (D26, D36) | Owner decision 2026-10-09: no budget-based self-limitation |
| Steps run 0-1-2-3-6-4-5-7; cutoffs 09:00 (screens, analysts) and 09:15 (CEO) limit starts, deadlines limit ends | The baseline exists whenever screens do; an analyst overrun never costs the decision (desk review) |
| `rationale` instead of `reasoning`; word and item limits nominal, rejected only above 1.5 × | Refusal risk of reasoning fields; models count words imprecisely |
| `horizon_sessions` fixed at 5 | Measurement uses 1, 3, 5 and 10 sessions anyway |
| `rejected_note` once per day (on `decisions`), not per prediction; the CEO may pick only candidates rated `up` | Desk review 2026-10-10: one note per day; the CEO has no data to overrule the analyst's direction |
| The universe lives in `config/mandate.yaml` and `config/finviz_rules.yaml` (mandatory filters + a market-cap row bound in the gateway), not in prompts | D42, D43: a target change edits two files; every screen and the baseline universe stay consistent |
| No `openai_compatible` adapter (`providers/base.py` keeps the interface) | D24: one provider in v0 |
| Extra tables `run_steps`, `price_captures`, `blobs`; `decisions` next to `predictions` | Resume, honest gap bookkeeping, replay, the "no pick" reason |
| Message contracts in `core/contracts.py`; extra message `assessments.completed`; `decision.made` always published | Departments never import each other; the CEO needs the whole batch |
| Departments publish through `ctx.transaction()` instead of returning messages (01-architecture §6.2 sketch) | A message and its rows are committed together |
| Library-only `FinvizGateway.price_bars()` | `track_prices` has no Prev Close; `run_screen` would apply mandatory filters and log the capture as a screen |
| `--calibration` flag (available, unused: owner decision 2026-10-11) | Built to measure tokens and latency; the rehearsals measured them instead |
| Preflight uses `fetcher.status()` and `gw.health()` (about 2 page loads) | Step 0 "gateway health" before any LLM money is spent |
| A failed preflight can be retried the same day with that day's parameters; a blocked run is refused, not resumed (owner decision 2026-10-14) | Nothing ran yet; the steps after a block stay `skipped`, so a resume would end `completed` without the day's analysis (known issue (k) in `../handoff.md`) |
| `src/company/app.py` (composition root), `llm/settings.py`, `core/limits.py`, `tests/support/` | Layout additions not named in §12 |
| News texts come from the article pages behind the Finviz headlines and SEC exhibits, read with a real browser (D45, D46), not from Alpaca news (as §2 and the roadmap first planned) | The owner's decision 2026-10-16: Finviz stays the source of headlines and links; the texts are the issuer's own releases where possible |
| Alpaca daily bars give opens and missing closes (D47); Finviz's Prev Close stays the primary close and the close-to-close measure stays primary | Gap-free measurement and the day-1 move without changing the cohort-c1 rules; final outcomes are never reopened |
| `FinvizGateway.news_article()` (library only) with a day stop for article pages that never opens the circuit breaker | Article pages are Finviz loads, but a refusal on one must never stop a run (D46) |
| No company investor-relations page is searched as a fallback; the wire site search is built but off | No reliable source for IR addresses; the wire search pages are not yet verified live |

### Live steps

- **Pre-market price check (§6.2):** done 2026-10-09, 3 page loads; result above.
- **Rehearsals with the real models (2026-10-10 and 2026-10-11, owner's go):** `20261012-0ce3da` (v1 prompts),
  `20261012-72a5a6` (v2) and `20261012-fa7699` (v3); see above.
- **Calibration run:** dropped (owner decision 2026-10-11); `--calibration` stays available but unused.
- **First normal run:** 2026-10-13 (planned for 2026-10-12), `company run-daily --go` with the owner's go
  (`max_candidates` 15); it opened the main cohort ("Production runs" below).

### Production runs (the measurement)

The first normal run opened cohort `55154a9d7325192f` (label `c1`) in `data/company.db` (schema version 3). The
owner starts every run with an explicit go (`company run-daily --go`); the scheduled task is not created. Prompts and
models: screener specialist v2 (Opus 5.5), news analyst v3 and CEO v3 (Fable 5.1).

| Run | Trading date | New York time | Candidates (assessed) | Picks (conviction) | LLM calls | Cost | Finviz loads |
|---|---|---|---|---|---|---|---|
| `20261013-b333d0` | 2026-10-13 | 08:08–08:15 | 12 (12) | PRLD 3, DGXX 3, BETR 2 | 19 | $2.6989 | 19 |
| `20261014-97a253` | 2026-10-14 | 08:06–08:15 | 13 (13) | ENVX 3, TRDA 2 | 22 | $2.9286 | 20 |
| `20261015-213bff` | 2026-10-15 | 08:25–08:27 | 2 (2) | none: the CEO step needs 3 assessments (`insufficient_input`) | 9 | $0.5910 | 9 |

- The runs completed. On 2026-10-13 and 2026-10-14 one analyst output each failed validation and its one repair call
  fixed it (SEDG, GRML: an extra evidence row with an empty headline and date; known issue (a) in `../handoff.md` §6).
  On 2026-10-15 the screener proposed only 2 candidates from narrow screens, so there was no decision.
- After the first run: the review file of a daily run says it is measured, not a rehearsal (commit 9bb2b2c, an
  operational fix that leaves the cohort key and every agent input unchanged).
- Owner decisions 2026-10-14: v0 continues with live forward measurement only, with no historical backtest bench
  (D44); a measurement freeze until the decision meeting: no change to the prompts, output schemas, configs,
  `config/finviz_rules.yaml` or model settings, because any such change starts a new cohort (`../handoff.md` §4).
- The verdict needs at least 4 weeks and about 60 CEO picks in the cohort (§6.4). The 4-week mark is 2026-11-10; at
  the pace of the first two days, the 60th pick would be made around 2026-11-13. The scorecard counts picks made; a
  pick's 5-session outcome is measured on the morning of the 6th trading day after its decision. The decision meeting
  is planned for about 17–20 November 2026.

### Built 2026-10-16 (branch `feat/news-fulltext-alpaca`; live only with the next cohort)

Owner decision 2026-10-16 (decisions D45, D46, D47; D32 widened). Built in a separate worktree with its own virtual
environment; cohort c1 runs unchanged on `main` until the owner switches.

- **Full news texts (D45, D46):** `src/company/services/news/` (settings, `select.py`, `extract.py`, `browser.py`,
  `edgar.py`, `reader.py`) and `config/news.yaml`. Selection in code (the fresh 7-day headlines and the catalyst story
  behind `why_moving`; event grouping; the press release preferred; catalyst, releases, other news, newest first);
  reading with a real browser (undetected-chromedriver; pop-up buttons only; no robots.txt; bot checks recorded,
  never solved; no site skipped in advance: a page that shows a subscription or login wall is recorded per site and
  not used; a site that shows a bot check or refuses the connection is skipped for the rest of the run; Chrome's own
  error page is a connection error), Finviz-hosted copies through the new library-only
  `FinvizGateway.news_article()` (own per-run budget of 30, a reserve for the quote pages, no retries, a day stop after
  the first block without the circuit breaker), the other headlines of the event as fallbacks, the wire site search
  (built, off) and SEC 8-K exhibits (off until the contact email is set); extraction with trafilatura plus boilerplate
  removal; limits 6 texts, 12,000 characters each, 48,000 per candidate, 120 s and 10 page opens per candidate, nothing
  opened after `analyst_cutoff` − 15 min; an outcome for every headline.
- **Research step 4:** one analyst call per candidate with the texts (`articles`) and a `full_text` label on every
  fresh headline; texts and outcomes stored (`news_items`, `news_articles`) before the call and reused on a resume.
  Analyst prompt v4; `Evidence.article` and `Evidence.quote`, the quote checked against the stored text (closes known
  issue c). CEO unchanged (v3).
- **Alpaca (D47):** `src/company/services/prices/alpaca.py`, `config/prices.yaml`, `departments/audit/bars.py`: daily
  bars (SIP, raw), opens with their source, closes Finviz missed, the cross-check (flag above 0.5 %), splits from
  Alpaca's corporate actions; a close is lost only if neither source has it; open-based measures in `open_outcomes`
  (horizon 0 = the day-1 move, horizons 1, 3, 5, 10 from the open to the close-based exit); without keys the company
  runs as before.
- **Reports:** the daily report gains a "Haber kapsamı" section (fresh headlines, events, texts read, sources,
  failures by reason, reading time, the sites that showed a wall) and the Alpaca and open-based lines; the weekly
  scorecard gains the open-based table and a table of the outcome per news site over all runs; the review file shows
  every headline's outcome with the sources tried, the outcome per site and the complete texts.
- **Schema 4** (additive: five `price_bars` columns, four new tables; checked on a copy of the c1 database: every row
  kept, 44 closes labelled `finviz.prev_close`). New dependencies (exact): trafilatura 2.3.1, selenium 4.51.0,
  undetected-chromedriver 3.5.5 (GPL-3.0).
- **Tests:** offline tests for every part (fake driver, stored pages incl. the Finviz article fixture and a real PR
  Newswire release, grouping and selection, limits, fallback order, the Finviz budget and day stop, EDGAR, Alpaca bar
  parsing and close filling, the open-based measures, the migration, the quote check, the review and report lines) and
  a full offline run (fake LLM, fixture Finviz with Finviz-hosted articles, fake browser, fake Alpaca): 510 pass; the
  four checks pass.
- **Cohort key:** the news analyst's prompt version and hash (v4), output-schema hash and input limits change, and a
  `news` part is added: `fca8fcbca2c075e8` instead of `55154a9d7325192f`. The screener and CEO parts are unchanged.
- **Worst-case full day:** $43.05 (the analyst's planning input grows by the 48,000 characters of text); the owner
  raised the fuse to $60 for this system on 2026-10-16 (`main` keeps $45 until the switch).
- **Owner decisions of 2026-10-16, later the same day:** the fuse above, and no site is skipped in advance: the list
  of subscription sites skipped without opening is removed; every link is tried once, and a page that shows a
  subscription or login wall is recorded (`paywall` / `login_wall`, per site) and not used (D46 *Walls*).
- **Owner decisions of 2026-10-16, after the live check:** robots.txt is no longer read; the per-run site stop (a site
  that shows a bot check or refuses the connection is skipped for the rest of the run, each skip recorded with its
  reason, its headlines sent to their fallbacks, the site tried again the next run); Chrome's own error page is a
  `connection_error` (it had been read as a page, so Business Wire's refused connection came out as `too_short`);
  `finviz_requests_per_run_cap` 80 on the branch; confirmed: 6 texts, 12,000 characters per text, 48,000 per
  candidate and the wall-phrase rule. Pipeline version `news-3`.
- **Owner decisions of 2026-10-16, after the site survey:** a bot check only on a challenge page, a 401 / 403 / 429
  status or a short page with a vendor's script or tag (the survey had recorded AP's ordinary page, WSJ's wall and a
  MarketWatch live page as bot checks); wall phrases before bot markers; Bloomberg's and Dow Jones's subscribe prompts
  as clear wall phrases (Bloomberg's teaser had counted as an article); headless mode without its giveaways
  ("HeadlessChrome" in the User-Agent and client hints, the 800x600 screen), checked before any page; the setting
  `browser.mode` (`headless` | `visible`; in the cohort key). Regression tests from the survey's pages. Pipeline version `news-4`. The mask
  reads and checks the client hints on a local file page: `about:blank` is not a secure context, so the hints do not
  exist there (found by the re-check's pre-flight, which stopped before any site).
- **Owner decisions of 2026-10-17, after the re-check:** the fixed headless mode is the daily mode (the re-check
  matched the visible window except for Reuters, which lets only the visible window in; Business Wire refuses both
  modes and is read through Finviz-hosted copies); a page read in the browser counts as a full article only from 1,400
  characters (`extraction.min_article_chars`; the longest teaser seen was 1,153, the shortest real article 1,667);
  Bloomberg's newer banner ("Get unlimited access ... Claim This Offer") as clear wall phrases. Pipeline version
  `news-5`.
- **2026-10-22: cohort c1 ends; Finviz's new screener page (D48).** Owner decisions: c1 ends (no new predictions; its
  open outcomes are measured to completion with Alpaca closes after a backfill; no `run-daily` or `measure` on `main`
  until then); the 1,400-character minimum is for browser pages only. The screener repair on the branch: the page's
  JSON block is read and each column formatted as shown (33 of 130 columns mapped; the rest and the 17 presets refused
  until a wider capture); SPY from the ETF screener; masking rule `screener.page` (v3); the universe filter
  `industry_stocksexshell` (Finviz's new name for `ind_stocksonlyspac`; the Industry filter rebuilt from the new page).
- **2026-10-22 after the close: c1 Alpaca backfill (D48).** `scripts/c1_alpaca_backfill.py` stored 165 Alpaca closes
  (16-22 October, every ticker of c1's open outcomes and SPY) in `data/company.db` and ran c1's own measurement: 101
  outcomes measured, none `missing_data`; 47 remain (exits 27-29 October) for one more pass after 29 October. Alpaca
  matched the 76 stored Finviz closes within 0.5 % (72 identical).
- **2026-10-23: the screener's columns.** Owner: the filter verdict is accepted (D48). A wide rendered capture (2 page
  loads) mapped 111 of the 113 stock columns, so the 17 presets run again; 52W Range and Candlestick stay refused, and
  the 17 ETF-only columns are not on the stocks page. Masking v4. The cohort key is unchanged (`ebb0eb85dd747d91`).
- **2026-10-23 rehearsal `20261023-39ab74` and 2026-10-26 fixes.** The rehearsal ran end to end (6 candidates, 16
  calls, all valid, every evidence quote found, picks EAF and ITG, $1.66, 20 Finviz loads), but Chrome did not start:
  undetected-chromedriver fetches the newest stable ChromeDriver at every start (156 on 2026-10-23) while Chrome was
  155. The browser now uses a ChromeDriver of the installed Chrome's major version, kept per major in
  `%LOCALAPPDATA%\company-news\chromedriver`, and tries a start up to 3 times, logging each failure in full. The
  reader read ITG's webcast notice instead of its results (grouped as one event): a notice no longer joins news with
  substance, and the catalyst is read itself (owner decision, D46; `news-6`). A check of the six candidates' screen
  rows against their quote pages found no column mapping error (REAL's +9.7 % was a thin pre-market print). The dry
  run's fake screen is the universe by average volume (15 candidates). The schema-4 migration backs up the file first
  and labels closes by their capture. The cohort key was then `498097a531d551e4` (`news-6`). The run's preflight
  checks the installed Chrome (the version of `chrome.exe`) and fetches a driver of its major before any news page.
  Live checks 2026-10-26 (owner's go): ChromeDriver 155.0.8059.84 fetched once from Chrome for Testing; headless
  Chrome 155.0.8059.85 started at the first try in 4.0 s and opened a local page (mask took); one Finviz load of
  `/screener/stocks?v=111&s=n_upgrades` at 03:51 New York: 200, no redirect, the code kept, 0 rows of the whole market
  (the signal is applied, not ignored; no upgrades yet that morning).
- **2026-10-26: deferred fixes and owner decisions (D49).** The candidate rule (target = min(max_candidates, usable
  rows with a headline from the last 7 days); the code adds the usable rows the specialist did not propose, in screen
  order, marked as added by code; screener prompt v3 with `left_out` reasons; News Time on every screen; schema 5),
  the $1 floor on the last close (`prev_close >= 1`), empty evidence rows dropped without a repair (limit 5 exactly),
  "Sorunlar" names a day without a CEO decision, the screener tree in the cohort key. Owner: no open-based outcomes
  for c1; a browser that cannot start does not stop the run. Cohort key `494769f256d6a2ac`.
- **2026-10-26 dry run `20261026-65a080` and the afternoon fixes (D49).** The dry run (fake LLM, 15 candidates) was
  clean: Chrome started at the first try, 20 texts read (15 Finviz-hosted, 5 Yahoo in the browser), Business Wire
  showed a bot check and was stopped for the run, so JBLU's catalyst stayed unread; 35 Finviz loads. Fixes: the
  Yahoo news-page fallback, no grouping across days unless republished (GPRO), more than 5 evidence rows cut to 5
  without a repair, a passed browser check no longer listed under "Sorunlar". Pipeline `news-7`.
- **2026-10-26 rehearsal `20261026-1d377b` failed in step 4.** The screener proposed 15 (23 usable rows; the code
  added none); at the first browser page ChromeDriver's connection was reset during a page-load timeout (a urllib3
  `ProtocolError`), which the browser did not catch, so step 4 failed for all candidates and the CEO step was
  skipped ($0.19, 10 Finviz loads). Fixed: any exception during a page is an error page, a broken session drops the
  driver and Chrome restarts at the next page (at most 2 restarts a run), and a failing reader gives that candidate
  its headlines without texts instead of failing the step (a Finviz block still stops the run).
- **2026-10-26 rehearsal `20261027-8d59b2` (eager page loads, `01d0531`).** Clean: 15 candidates (the specialist 10,
  the code 5), every catalyst read, 28 texts (24 Finviz-hosted, 4 Yahoo in the browser; the Yahoo fallback rescued
  DEA's release after Business Wire's bot check), no page timeouts, no Chrome restarts, 24 calls valid at the first
  try, every evidence quote found, picks KALU, CNOB, INSE; $4.31, 13.8 min, 42 Finviz loads. Fixed after it:
  DEA's brand-identity release was counted as the same text as a short dividend notice (same text now needs most of
  both texts, `news-8`); no Yahoo fallback when the failed link was its own Yahoo copy. Latest safe start: 08:20 New
  York (15:20 / 16:20 Istanbul). The quote header's price caption could not be checked (no saved page).
- **2026-10-26 live reading test and 2026-10-27 fixes.** The test (8 tickers, the department's reader, no model):
  the Yahoo fallback was skipped for the AP snapshots (23 s saved against the rehearsal) and read JBLU's TrueBlue
  release; ChromeDriver died on DEA's Yahoo news page (Chrome restarted, but the brand-identity release stayed
  unread). Now a page whose browser connection broke is read once more on the restarted Chrome (within the restart
  cap and the time and page limits), and each run's ChromeDriver writes its own log to
  `logs/chromedriver/<run id>.log` (capped at 5 MB), named in the run notes.
- **2026-10-27 live reading test and owner decisions.** The test (the same 8 tickers): no crash (1 Chrome start, no
  restart, so no retry), no page timeout, 166.9 s, 9 Finviz loads (most article texts came from the gateway's cache);
  Chrome had updated itself from 155 to 156 overnight and the run used the matching driver. All six AP "Earnings
  Snapshot" pages were too short (about 53 s). Owner decisions: AP earnings snapshots are not opened (listed as
  "skipped: AP earnings snapshot (short automated summary)", `news-9`); the SEC contact is in `.env`
  (`SEC_CONTACT_EMAIL`, never in git), so the SEC fallback is on; a SEC refusal (403 or 429) stops EDGAR for the
  run. Cohort key `0b35aefd6ce8ca50`.
- **2026-10-27 SEC fix (owner go).** The same day's live check found that EDGAR's exhibits (DEA's and KALU's Q3
  releases) gave no text: EDGAR serves them inside its SGML filing wrapper. The reader now keeps only the document
  inside `<TEXT>`, and an exhibit is a headline's text only when it is that release: filed within one business day of
  the headline and its own title matching the headline (the Yahoo fallback's rule, 0.6 both ways, the company's name
  left out); otherwise `no_match` with the reason (D49). Tests use the two exhibits, trimmed
  (`tests/data/sec_exhibits/`). Pipeline `news-10`, cohort key `e163fe40127eccee`.
- **2026-10-27 dry run and crash reporting (owner go).** Dry run `20261027-295b66` (fake models, headless, 15
  candidates, `data/dryrun.db`): completed in 222 s, 15 assessed, the code added none; 20 texts (16 Finviz copies, 4
  Yahoo pages), 3 headlines left on bot checks (Business Wire, Barron's, WSJ), 1 AP snapshot skipped, one SEC lookup
  (no 8-K in the window: no text); 1 Chrome start, no crash; 34 Finviz loads, 1 EDGAR request. Then: a page read
  after a Chrome restart keeps the crash note in its stored outcome, and the daily report and the review file show
  the run's Chrome starts, restarts, retries and texts lost to a crash (D49). Cohort key unchanged.

### Open items for the owner

- Daily fuse: $45 approved by the owner 2026-10-09 (`budget.daily_fuse_usd`); $60 on the branch (owner, 2026-10-16),
  which takes effect at the switch.
- Scheduled task: not created yet; until then the owner starts each run with an explicit go
  (docs/how-to/schedule-daily-run.md, `../handoff.md` §7).
- API key: confirm that it belongs to the Console organisation linked to the Max plan (§14).
- For the next cohort (branch `feat/news-fulltext-alpaca`): the Alpaca keys (`APCA_API_KEY_ID`,
  `APCA_API_SECRET_KEY`; docs/how-to/add-alpaca-keys.md) and the SEC EDGAR contact (`SEC_CONTACT_EMAIL`, 2026-10-27)
  are in `.env`; confirm the remaining settings listed in `../handoff.md` §11, then the switch, with its own go
  (browser mode: headless, decided 2026-10-17).
