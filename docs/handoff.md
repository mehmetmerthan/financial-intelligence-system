# Handoff (state on 2026-10-14; c1 ended 2026-10-22, see §2)

Read this first in a new session, then CLAUDE.md and the documents it lists. This file points to the sources; it does
not replace them.

## 1. Purpose and v0 scope

An AI trading company built in measured stages ([00-vision.md](00-vision.md)). v0 is a prediction lab that never
trades. Each trading-day morning, three agents run before the US open:

- a screener specialist (Opus 5.5) builds Finviz screens inside a fixed universe and proposes up to 15 candidates;
- a news analyst (Fable 5.1) assesses each candidate;
- a CEO (Fable 5.1) picks 0–5 long predictions.

Audit code measures every pick close to close against random picks from the same screens, all assessed candidates and
SPY. The question is whether the AI beats random picks from the same screens. Specification and "Built" log:
[versions/v0.md](versions/v0.md). Decisions: [decisions/0001](decisions/0001-finviz-gateway.md) (Finviz gateway) and
[decisions/0002](decisions/0002-foundation-decisions.md) (D1–D44).

## 2. Current state

- **Cohort c1 ended on 2026-10-22 (owner decision; D48 on the branch).** No new c1 predictions.
  - **Never run `run-daily` or `measure` on `main`.** Finviz moved its screener to `/screener/stocks` on 2026-10-21;
    `main`'s price capture still reads the old page, so a pass would lose c1's closes and mark the open outcomes that
    need them `missing_data` (final).
  - c1's closes of 16-22 October came from Alpaca on 2026-10-22 (run `20261022-4059d4`): 141 outcomes measured, 47
    pending (exits 27-29 October). The Alpaca backfill script (`scripts/c1_alpaca_backfill.py` on the branch) fills
    them after the close on 29 October, with a separate owner go.
  - The new system (full news texts, Alpaca prices, the screener repair) lives on branch `feat/news-fulltext-alpaca`,
    worktree `C:\Projects\Finance\finvizz-map-news`; its docs/handoff.md is the current handoff.
  - The rest of this file describes c1 as of 2026-10-14.
- **Measurement started 2026-10-13.** Cohort key **`55154a9d7325192f`** (label `c1`), in `data/company.db`
  (schema version 3).
- **Production runs so far** (`runs` with kind `daily` in `data/company.db`):

| Run | Date | Candidates | Picks (conviction) | Cost | Finviz loads |
|---|---|---|---|---|---|
| `20261013-b333d0` | 2026-10-13 | 12 | PRLD (3), DGXX (3), BETR (2) | $2.6989 | 19 |
| `20261014-97a253` | 2026-10-14 | 13 | ENVX (3), TRDA (2) | $2.9286 | 20 |

  Both runs completed. One invalid output each was repaired (known issue 6a). All 80 outcomes are `pending`.
- **When the scorecard is ready:** the verdict banner clears once a cohort covers at least 4 weeks *and* about 60 CEO
  picks (`VERDICT_WEEKS, VERDICT_PICKS = 4, 60`, [scorecard.py](../src/company/departments/audit/scorecard.py)).
- **Timeline to the decision meeting (~17–20 November 2026):**
  - The 4-week mark is 2026-11-10.
  - At the pace so far (5 picks in 2 runs), 60 picks would be reached around 2026-11-13. This is an estimate from two
    days.
  - A pick decided on day D has its 5-session outcome measured on the morning of the 6th trading day after D, when
    that close is captured.
  - No NYSE holiday falls before 2026-11-26 (Thanksgiving); 2026-11-27 is an early close
    ([finviz_market_calendar.yaml](../config/finviz_market_calendar.yaml)).
- **Not in git:** `data/` and `logs/`. Reports are in `data/reports/` (`daily-YYYY-MM-DD.md`, `review-<run>.md`).
  Rehearsals are in `data/dryrun.db` and `data/reports/rehearsal/`. The schema-1 dry runs of 2026-10-09/10 are in
  `data/dryrun-v1.db`, moved aside on 2026-10-10 with the owner's go.

## 3. Daily routine

**Command** (from the project folder, only after the owner's go for that run):

```
.venv/Scripts/company.exe run-daily --go
```

It prints the run id and the report path. Exit codes: 0 done (or not a trading-day morning, then measurement only);
1 a failure, late step, block or fuse stop, or a start on a day whose run is blocked (refused, nothing done; known
issue (k)); 2 refused (no `--go`, outside the start window, or the lock is held).
[how-to/schedule-daily-run.md](how-to/schedule-daily-run.md) has the full table. The scheduled task is not created;
the owner starts each run.

**Window** (config/company.yaml `run`, the audit capture window, the calendar):

| New York | What | Istanbul until Sat 2026-10-31 (EDT, NY + 7 h) | Istanbul from Mon 2026-11-02 (EST, NY + 8 h) |
|---|---|---|---|
| 07:00 | start window opens; price capture window opens | 14:00 | 15:00 |
| 09:00 | `analyst_cutoff`: no screener or analyst call starts after it | 16:00 | 17:00 |
| 09:15 | `decision_cutoff`: no CEO call starts after it; start window closes | 16:15 | 17:15 |
| 09:30 | regular open; price capture window closes | 16:30 | 17:30 |

The US clocks change on Sunday 2026-11-01; Istanbul stays on UTC+3. The usual start time of 15:05 Istanbul is
08:05 New York before the change and 07:05 after it. Both are inside the window. A run takes about 7–9 minutes
(2026-10-13: 08:08–08:15 New York).

**What to check**

- **In `data/reports/daily-YYYY-MM-DD.md` (Turkish):**
  - Header: status, the cohort key (must stay `55154a9d7325192f`), the package versions.
  - "Adımlar": all steps `tamam`.
  - "Fiyatlar ve ölçümler": capture requested = returned, nothing missing or failed.
  - "Sorunlar": should read "Sorun yok".
  - "Veri kalitesi": parse warnings and quote pages without a news table.
  - "Taramalar": Finviz total, loaded, dropped by the $50M bound, left.
  - Spend and the cost-drift line, which is active from the 4th run.
- **In the review file:** section 5 lists every call with its status and `stop_reason`. Look for `invalid_output` /
  `repair`, `max_tokens` (truncated) and `refusal`, and for API errors quoted verbatim.
- **Status:** `company status` shows spend (run, today, 30 days, since start) and open measurements.
- **A run that ends `blocked`:** do not rerun it; tell the owner first (known issue (k)).

**Review file for a daily run** (no Finviz load; no CLI command exists for it yet):

```
.venv/Scripts/python -c "from pathlib import Path; from company.services.database.engine import Database; from company.departments.audit.review import write_review; db = Database.for_file(Path('data/company.db')); print(write_review(db, Path('data/reports'), 'RUN_ID')); db.dispose()"
```

**Missed trading day** (checked in the code: [audit/department.py](../src/company/departments/audit/department.py)
`capture`, [audit/measure.py](../src/company/departments/audit/measure.py) `Closes.state`, `_outcome`;
[app.py](../src/company/app.py) `_daily`):

- **How closes are captured.** The close of session S is captured only by a run on the next trading day's morning,
  between 07:00 and 09:30 New York (`CAPTURE_WINDOW`). It is taken from Finviz's Prev Close, and only for
  `last_completed_session(now)`. Both `run-daily` and `measure` do this as step 1. There is no other source and no
  backfill path.
- **When a close is lost.** If no capture stored S's close by the regular open of the next trading day (09:30 New
  York), the close is `lost`. The next measurement pass then marks every outcome that needs it `missing_data`, which
  is final and never changed:
  - the ticker's close at its entry or exit session;
  - SPY's close at the entry or exit session of any outcome, in any group.

  A lost close inside a window, but not at its entry or exit, only adds the flag `closes_incomplete` (and can hide a
  ±60% move).
- **Late the same morning.** If the owner is late but it is still before 09:30 New York, `company measure --go`
  still captures the close; the analysis for that day is lost. After 09:15, `run-daily` refuses without `--force`;
  with `--force`, steps 3–5 become `late`. After 09:30 the capture is skipped, and `run-daily` only measures (it
  finalises the lost closes as `missing_data`).
- **Nothing can backfill a lost close in v0.** The v0.5 note on a historical price source (Alpaca, v0.md "Deviations")
  is the only planned way. It would need new code to insert closes before the next measurement pass, because final
  outcomes are not reopened.
- **Weekends and holidays** need no run: the Monday-morning run captures Friday's close. A missed Monday morning
  therefore loses Friday's close.

## 4. Rules

- **Go rule** (CLAUDE.md, D41): every LLM call, every Finviz page load outside a normal scheduled run, anything
  irreversible and any change to an owner-set value needs the owner's explicit go, every time.
  - `run-daily`, `measure`, `verify-prices` and `rehearsal` refuse without `--go`; never pass it without that go.
  - Test offline or with `--help`, never live.
- **Tests, then commit:** chain with `&&`, never `;`, and never commit while tests are red. Before each commit, run
  `.venv/Scripts/python -m pytest` and the four checks: `scripts/mapping/check_consistency.py`,
  `check_capabilities.py`, `verify_masking.py`, `check_fixtures.py`. Then restore the timestamp-only change to
  `docs/finviz/fixture-health.md` with `git checkout -- docs/finviz/fixture-health.md`.
- **Measurement freeze (owner, until the decision meeting):** nothing may change in the prompts, output schemas,
  configs, `config/finviz_rules.yaml` or the model settings, because any such change starts a new cohort.
  - **What the cohort key hashes** (`Company.cohort` in app.py): per agent the prompt version and file hash, model,
    effort, `max_tokens`, output-schema hash, tool-spec hash and input limits; the mandate text; the screen rules
    (`required_filters`, `row_bounds`); `max_candidates`; the memory flags.
  - **The tool-spec hash covers more than prompts:** it is derived from `docs/finviz/roles/*.md` and
    `catalog/capabilities.json` (presets) and `catalog/screener/sort_options.json` (sort codes). Running the mapping
    pipeline (`build_docs`, `build_capabilities`) can change it.
  - **Inputs the agents see but the key does not cover:** the screener tree `docs/finviz/screener-tree.stock.md`, the
    task-message texts in `departments/*/department.py`, the gateway parsers, the memory brief. Keep them frozen too.
  - **Allowed:** only operational bug fixes that leave the cohort key and every agent-visible input unchanged (for
    example the review-file header fix 9bb2b2c).
  - **Check after any change:** a new cohort label in `company status` or the report header means the freeze was
    broken.

## 5. Architecture map

**Step order** (config/company.yaml `steps`, run by [core/runtime.py](../src/company/core/runtime.py)): 0 → 1 → 2 → 3
→ 6 → 4 → 5, then the report.

| Step | What | Department | Code |
|---|---|---|---|
| 0 | Preflight: key, prompt-hash drift, fuse, Finviz breaker and health (2 loads), backup | app | `app.py` `_preflight` |
| 1 | Capture closes (Prev Close, 07:00–09:30) | audit | `departments/audit/department.py` |
| 2 | Measure outcomes | audit | `departments/audit/measure.py` |
| 3 | Screens and candidates | research | `departments/research/department.py`, `tools.py`, `schemas.py` |
| 6 | Random baseline from the screens' rows | audit | `departments/audit/department.py` |
| 4 | Assessments (one page load per candidate) | research | same files |
| 5 | Decision | executive | `departments/executive/department.py`, `schemas.py` |
| report | Turkish daily report, `run.completed` | audit | `departments/audit/reports.py` |

**Key files and what each owns**

- `src/company/app.py`: composition root, `daily`, `measure`, `rehearsal`, preflight, cohort key, status.
- `src/company/cli.py`: the `company` command.
- `src/company/core/`: board, messages, contracts (`contracts.py`: every message and agent output), runtime, clock and
  calendar arithmetic, config, length limits.
- `src/company/llm/`: the gateway (tool loop, validation and one repair, retries, cutoffs and deadlines), budget (daily
  fuse), pricing, replay, providers (`anthropic.py`, the only SDK user; `fake.py`, `fake_responders.py`).
- `src/company/services/finviz/`: the only Finviz access (`FinvizGateway`; `rules.py` applies `finviz_rules.yaml`;
  `tool_specs.py` builds the agents' tool descriptions).
- `src/company/services/database/`: tables, schema version 3, additive migration from version 2, backups.
- `src/company/services/memory/`: the ticker history (daily runs only).
- `src/company/services/prices/`: `price_bars()` capture.
- `src/company/departments/audit/`: `reports.py` (daily and weekly, Turkish), `review.py` (review file), `scorecard.py`.
- Agent configs: `src/company/departments/*/agents/*.yaml`. Prompts: `prompts/research/screener_specialist.v2.md`,
  `prompts/research/news_analyst.v3.md`, `prompts/executive/ceo.v3.md` (earlier versions kept).
- Configuration: `config/company.yaml` (steps, cutoffs, `max_candidates` 15), `config/mandate.yaml` (what the firm
  looks for, D42), `config/finviz_rules.yaml` (the universe, D43), `config/llm.yaml` (profiles, timeouts, prices,
  `daily_fuse_usd` 45), `.env` (API key; never read, print or commit it).
- Department docs: [departments/](departments/).

**CLI** (`.venv/Scripts/company.exe`, [cli.py](../src/company/cli.py)):

| Command | Flags |
|---|---|
| `run-daily` | `--go` (required); `--dry-run` (fake LLM, `data/dryrun.db`); `--force` (start outside the window; cutoffs still apply); `--calibration` (unused since 2026-10-11); `--max-candidates N` (dry runs only) |
| `measure` | `--go` (required); `--dry-run` |
| `report daily [DATE]` / `report weekly` | `--dry-run` |
| `status` | `--dry-run` |
| `verify-prices` | `--go` (required); `--json`; 3 page loads, 07:00–09:15 New York only |
| `rehearsal` | `--go` (required); `--max-candidates N` (default 8); real models, `data/dryrun.db`, never measured |

The `finviz` CLI and the MCP server (docs/how-to/connect-finviz-mcp.md) have no `--go`. The desk accepted that on
2026-10-10; the CLAUDE.md go rule still applies to them.

## 6. Known issues (deferred until after the measurement period unless noted)

- **(a) Blank evidence row (2026-10-13 SEDG, 2026-10-14 GRML).** The news analyst sometimes adds an extra evidence row
  with an empty headline and date. The evidence check rejects it, and the one repair call fixes it (about $0.14 each).
  The prompt asks for at most 5 rows, but the validator allows up to 8 (nominal limit × 1.5,
  [core/limits.py](../src/company/core/limits.py)).
- **(b) $1 floor on the pre-market price (2026-10-14 MXCT, previous close $0.96).** Finviz applies `sh_price_o1` to
  the pre-market price, so a stock whose last close is below $1 can pass. The CEO rejected MXCT itself. The same holds
  for the market-cap bounds (D43).
- **(c) Unchecked `why` text.** The evidence check verifies titles and dates, not the `why` text. The misattribution
  found in rehearsal 0ce3da (RELL) would pass it; only the v2+ prompt rule addresses it.
- **(d) Screener tree outside the cohort key.** `docs/finviz/screener-tree.stock.md` is part of the screener's input
  but not hashed in the cohort key (see the freeze above).
- **(e) Mandatory filters cannot be narrowed** (Micro only, price over $5, one industry). A known v0 limitation; sector
  filters and signals work. Revisit only if the specialist is hampered.
- **(f) One sort for every screen.** In rehearsal 72a5a6 the screener used relative volume for all three screens; the
  prompt asks it to vary the sort.
- **(g) Step 0 duration missing.** Step 0 (preflight) stores no start time, so the reports show no duration for it
  (about 5 s in practice).
- **(h) Outdated D36 text.** D36 still says "the first live run is a calibration run". This was superseded by the
  owner decision of 2026-10-11 (no separate calibration run; v0.md §4 and "Built").
- **(i) Overwritten dry-run report.** `data/reports/dryrun/daily-2026-10-12.md` was overwritten by each dry run for
  the same target session; the dry runs' data is in `data/dryrun-v1.db`.
- **(j) No CLI for the review of a daily run.** It is written with the one-line command in section 3.
- **(k) No resume of a blocked run (full resume deferred until after the measurement period; owner decision
  2026-10-14).**
  - **Why.** After a Finviz block (403, 429, CAPTCHA, or the gateway's daily cap) the runtime marks every later step
    `skipped`, and `skipped` steps are never retried (`NEVER_RETRIED` in
    [core/runtime.py](../src/company/core/runtime.py)). Reproduced offline on 2026-10-14:
    - A resume reran only the blocked step (the screener, paid again). It then ended `completed` with exit code 0 and
      no baseline, assessments or decision; the slot was used up.
    - A rerun while the breaker was open failed its preflight and overwrote `blocked` with `preflight_failed`. The
      next rerun crashed on a duplicate `run.started` message.
  - **What the code does now** (`_blocked_refusal` in [app.py](../src/company/app.py)). `run-daily` refuses a day
    whose run is `blocked`, or has a blocked step, before any check or page load:
    - exit code 1 and a message that names the blocked step and the time of the block (New York);
    - the run's status and steps stay unchanged.

    `company measure --go` still works that day: it saves the previous session's closes before 09:30 New York once
    the gateway's breaker (30 minutes) has closed. Tests in [tests/app/test_daily.py](../tests/app/test_daily.py):
    - `test_a_blocked_run_is_refused_before_any_check_and_left_unchanged`;
    - `test_a_run_left_running_with_a_blocked_step_is_refused_too`;
    - `test_measure_still_saves_the_closes_on_a_blocked_day`.
  - **Rule: if a run ends `blocked`, do not rerun it; tell the owner first.**

## 7. Pending owner items

- **`billing_cycle_day`.** There is no such key in `config/llm.yaml`. It was removed by the owner decision of
  2026-10-09 (no monthly or billing-cycle cap, D26/D36), so nothing needs setting unless the owner wants a
  billing-cycle cap back.
- **API-credit link.** D26: the Max 5x API credit is claimed by linking one Console organisation in claude.ai Settings
  > Billing. The key in `.env` works (Models API check and billed runs), but the repo does not record whether it
  belongs to the linked organisation. The owner should confirm.
- **Scheduled task.** Not created; the owner starts every run manually for now. Steps:
  [how-to/schedule-daily-run.md](how-to/schedule-daily-run.md), Arguments `run-daily --go`.
- **v0.5 note.** Once opening prices are available from a historical source, split the results into the day-1 move
  and the drift after it. v0 measures close to close from the close of the first session after the decision (D30).

## 8. New decision

**D44 (owner decision 2026-10-14):** v0 continues with live forward measurement only; there is no historical backtest
bench in v0. Recorded in [decisions/0002](decisions/0002-foundation-decisions.md).

## 9. Context that lives only in the conversation so far

- **Roles.**
  - The owner gives every go. Since 2026-10-14 everything Claude writes (replies, reports, documents, commit
    messages, code comments) is in English (CLAUDE.md); the system's Turkish outputs (daily report, `rationale_tr`)
    stay as they are.
  - Messages headed "Architecture desk" are reviews relayed by the owner (English). Their accepted points become
    commits, "Built" entries and D-records.
  - Every live run so far was started on the owner's explicit go, one run at a time.
- **Data files.** `data/dryrun-v1.db` holds the schema-1 dry runs. Its sha256 at the move was
  `cf398c702d0aa1202a7f134ce7b56c7cf4e5b9bdc347d364c0ebf6f1ecdaf6bf`.
- **Line endings.** Some files are CRLF and must stay so (`.gitattributes` `* -text`):
  - `CLAUDE.md`, `docs/gateway/README.md`, `docs/decisions/0001-finviz-gateway.md`;
  - `src/company/services/finviz/{gateway,screener_tools,catalog,models,normalize}.py`,
    `src/company/services/finviz/parsers/quote.py`;
  - `tests/finviz/{test_cli_mcp,test_screener_tools,test_gateway_offline}.py`.

  Edit them byte-preserving and compare against `git show HEAD:<file>` before committing.
- **Tooling on this machine (Windows, Git Bash).** Heredocs with `\n` inside Python strings break easily. Write
  scripts to the scratchpad with a file tool and run them with `.venv/Scripts/python`. `sed` output hides CRs.
- **Rehearsals and dry runs** are in `data/dryrun.db`, never in `data/company.db`. Rehearsal runs are also excluded
  from scorecards, cohorts, measurement and memory briefs by their run kind. Dry runs are excluded from memory briefs;
  the dry-run database's own scorecard includes them.
- **Cost and time observed.** About $0.18 and 20–48 s per analysis, $2.70–2.93 per production day, 19–20 Finviz
  loads per day. The worst-case full day with 15 candidates is $35.75, under the $45 fuse.

## 10. History

**Prompt versions** (files in `prompts/`, all kept; only versions no model had used were edited in place):

- **v1** (built 2026-10-09; edited in place on 2026-10-10 before any model used it):
  - no target definitions in prompts, they live in the mandate (D42);
  - "can the move continue beyond the first session";
  - recent news = 7 days;
  - confidence and conviction anchors;
  - the CEO picks only `up`-rated candidates and avoids correlated picks;
  - one `rejected_note` per day;
  - catalyst screens named as concepts.
- **v2** (after rehearsal 0ce3da, 2026-10-10):
  - the analyst and CEO judge under-reaction / over-reaction / fully priced;
  - the analyst states only facts from a headline title, the `why_moving` line or a data field;
  - the screener fills the allowed list, varies the sort, does not add the universe filters and describes only what a
    row shows.
- **v3** (after rehearsal 72a5a6, 2026-10-11): the analyst returns a required `pricing_case` enum (`under_reaction`,
  `over_reaction`, `fully_priced`, `no_catalyst`). The CEO's `rationale_tr` uses the Turkish conviction words
  "avantaj yok / zayıf / hafif avantaj / belirgin avantaj / güçlü". The screener prompt stayed v2.

**Live checks before measurement** (details in v0.md "Built"):

- **2026-10-09, `verify-prices`.** Before the open only Prev Close refers to the last session, so prices are closes
  only (D30). This run was started without the owner's go, which led to the `--go` guard (D41).
- **2026-10-09, two dry runs** (fake LLM). The first found page variants (a SPAC without a news table, a span inside
  a two-value cell), fixed with guards (D40); the second (15 candidates) ran clean.
- **2026-10-10, third dry run.** It confirmed the universe rules. A one-load check showed Finviz applies
  `ind_stocksonlyspac`.
- **Rehearsal `0ce3da` (v1, $1.13).**
  - Mechanics were clean, but the screener proposed only 4 candidates, every screen sorted by change.
  - The `why_moving` input was invisible in the review.
  - An analyst attributed figures to a headline whose title did not contain them.
- **Rehearsal `72a5a6` (v2, $1.59).** 7 candidates with factual reasons; the analyst classified the pricing case; the
  CEO followed the rules.
- **Rehearsal `fa7699` (v3, 3 candidates, $0.92).** It confirmed the `pricing_case` schema against the live API and
  the Turkish conviction words.

**Lessons so far**

- **Verify live data semantics before building on them.** Pre-market fields are not the last session.
- **Run every change against the real configuration offline.** The health check's own `cap_mega` would have failed
  every preflight under the new universe.
- **Make every code an agent needs discoverable through its tools** (sort codes), and keep target definitions out of
  prompts.
- **The review must show the complete input,** so every stated fact can be traced.
- **Cheap rehearsals with the real models ($1–2) found the prompt weaknesses** that offline tests cannot.
- **A code-level guard (`--go`) is safer than a rule alone.** A live command once ran without the owner's go.
