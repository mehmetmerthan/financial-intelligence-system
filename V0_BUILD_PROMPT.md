# v0 Build — Task Brief

> Read this entire brief before acting. The specification is `docs/versions/v0.md`; this brief only adds how to build it.

## 1. Read first

1. `CLAUDE.md`
2. The "Start here" order in `docs/README.md`: `00-vision` → `01-architecture` → `02-glossary` → `03-roadmap` → `versions/v0.md` → `decisions/`
3. `docs/gateway/README.md` and the gateway's public API (`src/company/services/finviz/`)

`docs/versions/v0.md` is the source of truth. If you find a gap or a contradiction, do not invent a design: list it in your plan as a question.

## 2. Rules

- **No trading or broker code** of any kind. Add an architecture test that enforces this.
- **Finviz only through `FinvizGateway`** (in-process library). No new Finviz access paths.
- **No agent framework.** Our own small runtime as described in `01-architecture.md` §6.
- **LLM calls only through the LLM gateway;** provider SDKs only inside `llm/providers/`. Use the provider's structured-output or tool mechanism where available, validate with Pydantic, one repair attempt.
- **Code validates what agents return:** e.g. the CEO may only pick assessed tickers; counts and enums are checked; invalid output becomes a recorded failure, never a silent fix.
- **Tests are offline** (fake LLM, fixture-backed Finviz data). Live tests are opt-in and request-limited.
- **No silent errors** (existing rule). **No secrets in git:** `.env` stays ignored.
- Code, configs, prompts and docs in English; **owner-facing reports in Turkish**; talk to the owner in Turkish.
- Dependencies: add only what the spec needs (e.g. `anthropic`, `openai` for the OpenAI-compatible adapter, `sqlalchemy`). Justify each in the plan.

## 3. Plan first

Start in plan mode. The plan must cover the stages below, the files you will create, the dependencies, the database tables, and any questions about the spec. **Checkpoint: wait for the owner's approval.**

## 4. Build stages

Commit after each stage with all tests and checks green.

1. **Core and storage:** messages, board, department interface, runtime (in-process, synchronous), clock and calendar use, SQLAlchemy engine and repositories (SQLite), backups.
2. **LLM gateway:** profiles from `config/llm.yaml`; adapters `anthropic`, `openai_compatible`, `fake`; tool-use loop with a step limit; retries and timeouts; schema validation and repair; prompt caching; per-call logging to `llm_calls`; cost from the price table; daily and monthly budget guard.
3. **Audit (code):** `PriceSource` interface and the Finviz implementation; price capture; outcome measurement exactly as in `v0.md` §6 (entry at the next session open, session horizons, SPY excess, `missing_data`, `ticker_missing`, ±60% flag); random baseline; scorecard with a bootstrap interval.
4. **Agents:** config files, schemas and prompts for the screener specialist, news analyst and CEO; the research and executive departments; the memory brief (ticker history and track record). Prompts are product: state the mandate, the data conventions (percent points, nulls, what prices mean before the open), the stance on promotional news and pump-and-dump patterns, and the exact output schema.
5. **Runtime and CLI:** `company run-daily [--dry-run] [--force]`, `company measure`, `company report daily|weekly`, `company status`; run window and once-per-day logic with resume; Turkish daily and weekly reports in `data/reports/`.
6. **End-to-end and docs:** the offline end-to-end test of `v0.md` §13 (a full run plus simulated later sessions producing outcomes and a weekly scorecard); department pages in `docs/departments/`; `docs/how-to/schedule-daily-run.md` (Windows Task Scheduler, 15:05 Istanbul); a "Built" section in `v0.md`; `CLAUDE.md` current phase; clean-clone test.

## 5. Live steps (only with the owner)

- **Pre-market price columns** (`v0.md` §6.2): at most 3 live Finviz requests, only inside 07:00–09:15 New York time. If the build happens outside that window, provide a `company verify-prices` command, document it, and leave the item open.
- **Live dry run** (`v0.md` §13 item 4): only if `ANTHROPIC_API_KEY` is set and works, and only after the owner confirms. Otherwise stop and report that the code is ready and waiting for the key.

## 6. Done when

All stages are committed; offline tests, existing checks and the clean-clone test pass; the docs are updated. Final message to the owner in Turkish, at most 15 lines: what was built, how to run it, test results, the state of the two live steps, open questions.

## 7. Addendum: review notes from the architecture desk (2026-10-08)

> Recorded verbatim. Part of this brief; the owner decisions and the approved plan in §8 refine it.

1. Verified facts for config/llm.yaml (platform.claude.com docs, checked 2026-10-08)
- Model IDs: claude-fable-5-1, claude-opus-5-5, claude-sonnet-5-5, claude-haiku-5-5.
- Prices per MTok (input / output / 5-min cache write / cache read):
  Fable 5.1   10 / 50 / 12.50 / 0.25
  Opus 5.5     4 / 20 / 5.00  / 0.20
  Sonnet 5.5   2 / 10 / 2.50  / 0.10
  Haiku 5.5    0.10 / 0.50 / 0.125 / 0.01 (prompts up to 100k tokens)
  The price table must include cache write and cache read rates.
- Fable 5.1 and Opus 5.5: adaptive thinking is always on. Default effort: Fable high, Opus medium.
  Effort is set with output_config.effort. max_tokens is a hard limit on thinking + text.
- Current models use a tokenizer that yields ~30% more tokens than older heuristics; calibrate
  input estimates from actual usage stored in llm_calls.
- `fast` profile: replace claude-haiku-4-5-20251001 with claude-haiku-5-5 (unused in v0).

2. LLM gateway and budget
- Each profile sets `effort` and `max_tokens`. Record both in llm_calls, together with the output
  and thinking token counts reported in `usage`.
- Budget guard: before a call, reserve the worst case (estimated input + max_tokens x output price);
  after the call, settle with actual usage. Never start a call that could cross the daily cap.
- Keep effort constant within a run (changing it invalidates the prompt cache).
- The monthly cap follows the subscription billing cycle (config: billing_cycle_day), not the
  calendar month. API credits refresh and expire per billing cycle.
- v0 section 9's "$2-3 per run" did not account for thinking tokens; treat run cost as unknown.
  The first live run uses max_candidates: 5 to measure tokens per agent. Effort and max_candidates
  are then set from that data (owner approves). If too expensive, levers in this order: lower the
  news analyst's effort, then move the news analyst to the `strong` profile.

3. Measurement integrity
- [OWNER DECISION] Agents receive ticker-level history only: previous assessments and predictions
  of the same ticker and their outcomes as measured at decision time. In v0, no aggregate
  scorecard numbers go to the CEO and no screen-performance summary goes to the screener
  specialist. With ~60 predictions these are mostly noise and would change agent behaviour
  mid-experiment. Keep the memory-brief interface so this can be switched on later.
- Prompts, models and effort are frozen during the measurement period. Any change starts a new
  cohort; the scorecard reports per cohort (prompt version + model + effort).
- Bootstrap intervals resample by run day (cluster bootstrap), not by individual prediction:
  picks from the same day share market moves.
- The entry session is computed from the stored decision timestamp (first regular-session open
  strictly after it), never from the run date. Steps 3-5 do not start after the run window closes;
  a resumed run records status `late` for those steps and still runs the measurement steps.
- D25 (Fable vs Opus) is not part of the daily run. It is done later by replaying stored input
  snapshots with another model, with no Finviz requests. Therefore the stored snapshot must be the
  complete rendered input (system prompt version, full user content, memory brief), enough to
  reproduce the call exactly.

4. Doc fixes (small, in the same build)
- CLAUDE.md cites 0002 D31 and D32, but 0002 ends at D30. Add D31 (agents call the gateway
  in-process; MCP serves interactive and external clients) and D32 (HTTP-client allowlist:
  fetcher.py and llm/providers/*), and align the wording in 01-architecture section 7.
- v0 section 9 and 01-architecture section 6.4: update the model and price table as in point 1,
  and add a note on thinking tokens.
- 0002 D26, verified 2026-10-08: Max 5x includes a $100/month API credit, claimed by linking one
  Console organisation in claude.ai Settings > Billing (the link cannot be changed by the user).
  It refreshes and expires each billing cycle; when it runs out and there are no purchased
  credits or auto-reload, API requests stop.

Note (build, 2026-10-08): point 4's first item was already done in commit 722e77e (0002 has D31-D33;
01-architecture section 7 names the allowlist). Later desk review rounds replaced "calibrate input
estimates" (point 1) with a fixed conservative ratio; see section 8, Revision 2 item 7.

## 8. Approved build plan (owner and architecture desk, 2026-10-08)

> The plan approved after two architecture-desk review rounds. It includes the owner decisions and Revision 2. Where it differs from sections 1–7 of this brief or from `docs/versions/v0.md`, this plan wins; Stage 0 updates v0.md to match, and the deviations are listed again in the v0.md "Built" section.

### Revision 2 (architecture-desk plan review, 2026-10-08)
1. **Baseline:** drawn right after step 3. The step ids stay; the execution order becomes 0-1-2-3-6-4-5-7.
2. **Separate cutoffs:**
   - `analyst_cutoff` (09:00 NY) for steps 3 and 4; `decision_cutoff` (09:15) for the CEO.
   - Per-agent timeouts.
   - Retries only for transient errors (429, 5xx, connection). *(Superseded by item 11: the earlier clause "only if the retry can finish before the step's cutoff" no longer applies — cutoffs limit starts, deadlines limit ends.)*
3. **Calibration report:** latency per agent (p50/p95/max) and the projected step-4 duration for 15 candidates.
4. **Refusal risk:**
   - `reasoning` → `rationale`; every explanatory field has a length limit.
   - Prompts never ask the model to show its reasoning.
   - A fake-provider test of the refused path for each agent.
5. **Live acceptance:** the calibration run ($10, 5 candidates), then one normal run within $4 and 50 Finviz requests.
6. **Dropped:** `openai_compatible` and the `openai` dependency.
7. **Token estimate:** a fixed 2.5 chars/token; no calibration logic.
8. **Haiku:** no >100k tier logic; a raise if a tiered model's limit is exceeded.
9. **CEO horizon:** `horizon_sessions` fixed at 5.
10. **Technical notes:**
    - no sampling parameters;
    - enums compared case-insensitively;
    - output schemas have only required, non-nullable fields;
    - the final turn carries all `tool_result`s plus the closing text;
    - `thinking_tokens` is optional, and cost always comes from `output_tokens`.

Round 2 (approved):

11. **Cutoffs vs deadlines.**
    - **Cutoffs limit starts:** no call, first attempt or retry, starts after its step's cutoff (steps 3–4:
      `analyst_cutoff`; step 5: `decision_cutoff`).
    - **Deadlines limit ends:** per-call timeout = min(agent timeout, deadline − now). The deadline is
      `decision_cutoff` for steps 3–4 and target open − 60 s for step 5.
    - **Retries:** only 429, 5xx and connection errors.
12. **Length limits:** prompts state the nominal word and item limits; validators reject only above ceil(1.5 × nominal).
    Hard rules stay exact (0–5 picks, `max_candidates`, `horizon_sessions` = 5).
13. **Pre-market verification moves forward:** `price_bars()` and `company verify-prices` are built first in Stage 3. The
    owner-present check (≤ 3 loads, 07:00–09:15 NY) also covers what `prev_close` means before the open, and it runs
    before the rest of Stage 3 is written. If it contradicts G4, G4 is revised before `measure.py`. The result goes into
    v0 §6.2.
14. **Verdict banner:** counts the current cohort only.
15. **E2E late variant:** the fake clock passes `analyst_cutoff` after step 3 completes.
16. *(Superseded 2026-10-09 by item 21.)* **[Owner] Missed close.** If the bar for session S is missing but the bar for S+1 was captured, S+1's `prev_close` is
    used as the close of S for exits.
    - Such outcomes are flagged `close_from_next_prev_close`; their ±60% and split checks are "incomplete".
    - The open of S stays unrecoverable, so entries remain `missing_data`.
    - This is a deviation: it uses the reported close, not interpolation.
17. **`filelock`** is already a declared dependency (gateway lock); the run lock reuses it.

Round 3 notes (architecture desk, 2026-10-09):

18. **verify-prices:** SPY + MSFT (liquid large cap) + KOSS (thinly traded small cap); 1 screener page + quote pages of
    MSFT and KOSS (3 loads). Raw, uninterpreted output: the capture time in New York; per ticker Open, High, Low, Price,
    Prev Close, Change, Volume; from the quote pages the separately shown extended-hours fields and every displayed
    timestamp. The desk compares the values with official data for the 2026-10-08 session.
19. **Provisional until reviewed:** the prompts' data-convention line ("pre-open prices = the last completed session")
    and G4. If the fixture finding is confirmed, the owner decides the entry-price definition (D30) before
    `measure.py` is written.

Round 4 (architecture desk review of the verify-prices result, and owner decisions, 2026-10-09):

20. **Verification result** (v0 §6.2): before the open only Prev Close refers to the last completed session; Open,
    High, Low, Price and Volume are pre-market values, and a stock without pre-market trades repeats its last trade.
    The quote page's "Last Close" label is unreliable; its timestamp is reliable. G4 as written is invalid.
21. **[Owner] D30 revised: closes only.** Entry = the regular-session close of the first session after the decision;
    exit for horizon N = the close N sessions after the entry session; close to close for every group (CEO,
    candidates, baseline, SPY). Each pre-market run stores Prev Close as the close of `last_completed_session` for
    every tracked ticker and SPY; pre-market Open/High/Low/Price/Volume are never stored. A missed morning run makes
    that close `missing_data`. Item 16 is superseded. Flags: ±60% close-to-close between consecutive stored closes;
    the prev-close-jump check is dropped. "Built" notes that open-based results can be backfilled later (v0.5).
22. **Prompts' data convention** (edited in place in v1; no run has used them): before the open, Price, Change,
    Open/High/Low, Volume and Relative Volume reflect pre-market trading (often thin; without pre-market trades they
    repeat the last price); Prev Close is the last regular close; do not rely on the "Last Close" label; fields derived
    from price may reflect pre-market trading; for the screener specialist, volume and relative-volume filters reflect
    only pre-market activity before the open.
23. **[Owner] No budget-based self-limitation.** The billing-cycle cap is removed (Q1 revoked: `billing_cycle_day` is
    no longer required). The daily cap stays only as a fuse against runaway bugs; preflight refuses only if the fuse
    is below the worst case of a full normal day (`max_candidates` analysts + the screener's tool loop at its step
    limit + the CEO, at reservation values). The calibration run uses the same fuse. Cost levers are no longer
    defaults; after calibration `max_tokens` keeps truncation near zero and timeouts follow measured latency; effort
    stays at the profile default unless replay evidence (D38) shows a better setting. Reports and `company status`
    show spend for the run, today, the last 30 days and since start; an exhausted API credit is a recorded stop, and
    the Turkish report says plainly that it must be topped up in the Console.
24. **Time is the binding constraint:** the calibration report states clearly whether 15 candidates fit before
    `analyst_cutoff`; nothing changes before the owner decides.
25. **Process rules** (CLAUDE.md): every live action (LLM API call, Finviz load outside a normal scheduled run,
    anything irreversible, a change to an owner-set value) needs the owner's explicit go; tests and commits are
    chained with `&&`, never committed red.

### Context
- **Why:** v0 answers "can AI pick small stocks that beat random picks from the same screens?" (v0.md §1). Core, llm,
  database and departments do not exist yet (01-architecture §9).
- **Verified 2026-10-08** on the platform.claude.com pricing page: the addendum's prices are correct.
- **Desk spot check:**
  - Thinking is billed as output and counts toward `max_tokens`.
  - Fable 5.1 and Opus 5.5 reject forced `tool_choice`; `auto` and `none` work.
  - `output_config.format` works together with tools.
  - Effort is set with `output_config.effort`.
  - `usage.output_tokens_details.thinking_tokens` is not confirmed: it is recorded only when present.
- **Already done:** 0002 D31/D32/D33 exist, and `tests/finviz/test_architecture.py:20` already allowlists
  `src/company/llm/providers/*.py`. Stage 0 only re-checks the wording.

### Owner decisions (2026-10-08)
- **Q1** `billing_cycle_day` stays empty until the owner sets it. *(Revoked 2026-10-09, item 23: no billing-cycle cap; the value is no longer required.)*
  - A real run refuses to start while it is empty.
  - Cycle boundaries are UTC midnight; days 29–31 are clamped to the month end.
- **Q2** The baseline shares the picks' entry session. Implemented by drawing it right after step 3 (Revision 2.1), so
  it no longer depends on step 5.
- **Q3** No refusal fallbacks. A refusal is a recorded failure (`refused`). This is deliberate: an answer from a
  fallback model would break the cohort and the replay.
- **Q4** `--dry-run` writes to `data/dryrun.db` and `data/reports/dryrun/`.
  - It uses the fake LLM and live Finviz with a `dryrun:` caller prefix.
  - It never touches measurement data or the once-per-day slot.
- **Q5** `company run-daily --calibration` runs with a one-off $10 daily cap *(superseded 2026-10-09, item 23: the same daily fuse as every run)* and wide max_tokens: analyst 32k, CEO 32k,
  screener call 16k, `max_candidates` 5.
  - Afterwards max_tokens ≈ 1.5 × observed p95 and the cap returns to $4.
  - Timeouts ≈ 2 × p95 latency.
  - The owner approves effort and `max_candidates`.
  - The calibration run is its own cohort automatically.

### Findings that shape the design
- **Prices.** `track_prices` returns no open/high/low/prev close. Using `run_screen` instead would apply mandatory
  filters, write the screen log and hit the 100-ticker / 10-page limits.
  → Add a library-only `FinvizGateway.price_bars(tickers)`. It is not an MCP capability, and it is not a new access
  path: it reuses `track_prices`' 20-ticker chunking and `missing_tickers`, with columns [1,86,87,88,65,81,67], no
  rules and no screen log.
- **Calendar.** `MarketCalendar` (`services/finviz/normalize.py:301`) only has `session(at)`.
  → Session arithmetic goes there, as the only implementation. A missing year raises an error.
- **Screen log.** It has no id. → Link each screen through a unique `caller` (`research.screen:<run>:<attempt>:<n>`).
  v0 stores the full rows itself.
- **Offline Finviz.** `FixtureSite` + `make_gateway` already work: KOSS / MSFT / SPY / TDUP screener rows and quote
  pages, and `c=`/`t=` are honoured. → Move them to `tests/support/finviz_site.py` (conftest re-exports them).
- **Tool specs.** → Move `input_schema()` / `tool_description()` out of `mcp_server.py` (which imports `mcp`/`anyio`)
  into `services/finviz/tool_specs.py`. Agents get their own data-convention text.
- **Health.** `gw.fetcher.status()` costs nothing; `gw.health()` costs about 2 loads. Preflight uses both.
- **Repo gaps.**
  - `.gitignore` misses `data/`.
  - The architecture test also scans `tests/` for HTTP imports, so mock helpers live in the provider modules.
  - There is no `logging` and no `.env` loader yet.
  - The clean-clone test is manual (`docs/cleanup/inventory.md:86`).

### Decisions written into the docs (Stage 0)
1. **Models and prices:**
   - IDs and price rows with input / output / 5-min cache write / cache read. Haiku 5.5 is listed with its ≤100k prices;
     the higher tier is noted as unused.
   - `fast` → `claude-haiku-5-5` (unused).
   - Notes: thinking is billed as output and is capped by `max_tokens`; the tokenizer produces ~30% more tokens.
2. **Budget guard:**
   - Reserve before a call: estimated input × max(input, cache-write price) + `max_tokens` × output price. The input
     estimate is characters / 2.5, counting the system prompt, messages, tools and schema.
   - Settle after the call: input × input + cache_creation × cache write + cache_read × cache read + output × output.
   - A call starts only if its reservation fits under the daily cap (New York day) and the billing-cycle cap.
   - A call with no usage returned stays booked at its reservation.
   - The CEO's worst case is held back from step 3 on.
   - "Credit exhausted" → all LLM steps stop with `budget_reached`.
   - Spend in the same Console organisation outside this system is invisible to the guard.
3. **Run cost is unknown.** The calibration run (Q5) measures it. Levers if it is too expensive: lower the news analyst's
   effort, then move it to `strong`.
4. **All LLM parameters are fixed per run** in a config snapshot; a resume uses the snapshot.
5. **D34 [Owner] Ticker-level history only.**
   - Agents get earlier assessments and predictions of the same ticker, with outcomes where `measured_at <= now`.
   - The current run is excluded; open outcomes show as pending.
   - No scorecard or screen-performance summaries; those interfaces stay behind flags that are off.
6. **D35 Cohorts.** The key covers:
   - per agent: prompt version + file hash, model, effort, max_tokens, output-schema hash, tool-spec hash;
   - mandate hash, max_candidates, input limits and memory flags.

   Any change starts a new cohort; labels c1, c2… are derived. Editing a prompt without a version bump is a preflight
   error.
7. **D36 Budget:** reservation, billing cycle, calibration run, levers.
8. **D37 Measurement:**
   - Entry = the first regular-session open strictly after the subject's stored timestamp.
   - Cutoffs limit starts: 09:00 for screens and analysts, 09:15 for the CEO; work not started by then is `late`.
     Deadlines limit ends: 09:15 for steps 3–4, target open − 60 s for the CEO.
   - Owner decision: a lost exit close is taken from the next bar's `prev_close` (flag `close_from_next_prev_close`).
   - The baseline is drawn right after step 3.
   - Bootstrap by day cluster, on paired days only.
9. **D38 D25 by replay.** The news analyst and the CEO are replayed from stored requests (rendered system text including
   the mandate, every message, schema, parameters), with no Finviz requests. Screener replay is out of scope.
10. **D26 update.**
    - The credit is claimed by linking one Console organisation in claude.ai Settings > Billing; the user cannot change
      that link.
    - It refreshes and expires each billing cycle.
    - Requests stop when it runs out and there are no purchased credits or auto-reload.
11. **Q3** recorded as a decision.

### Gaps resolved with a proposal (approve with the plan)
- **G1** `PredictionSet.no_pick_reason` is always present: "" when there are picks, an explanation when there are none.
- **G2** Payload contracts (`CandidateList`, `Assessment`, `PredictionSet` …) live in `core/contracts.py`, so departments
  never import each other.
- **G3** The runtime owns an ordered step table from `company.yaml`, and each trigger message is always published with
  a status. `ctx.publish()` writes the message and the domain rows in one transaction.
- **G4** *(Superseded 2026-10-09, item 21: each pre-market run stores only Prev Close, as the close of the last completed session.)* Prices are captured only pre-market on a trading day. `last_completed_session(ts)` is the latest session whose
  close is ≤ ts (on Monday that is Friday).
- **G5** Target session = the first regular session opening after the run start.
  - A run claims the slot only when the New York date equals the target date; otherwise it runs measurement only.
  - `--force` only lifts the start-time refusal; the cutoffs still apply.
- **G6** Agent YAML may override the profile's `effort` / `max_tokens`.
- **G7** One backup per New York date, keep 14, WAL checkpoint first.
- **G8** Deviations recorded under "Built":
  - `run_steps`, `price_captures` and `blobs` tables; `core/contracts.py`; `price_bars()`;
  - `--calibration`; the 0-1-2-3-6-4-5-7 order; analyst/CEO cutoffs;
  - `rationale` instead of `reasoning`; `horizon_sessions` fixed at 5;
  - no `openai_compatible` adapter (v0 §12 / D24);
  - the exit close taken from the next bar's `prev_close` (owner decision; not interpolation).

### Dependencies (pyproject.toml)
- **Added:** `anthropic` 1.x (pinned to the current release at build time; D24) and `sqlalchemy>=2` (D28).
- **Not added:**
  - `openai`: no v0 agent uses another provider, per D24;
  - alembic: `create_all` + `PRAGMA user_version` instead;
  - numpy: the bootstrap is pure Python;
  - python-dotenv: a small `.env` reader instead (strips a BOM, never overrides set variables).
- **Other:** console script `company = "company.cli:main"`; version 0.3.0.

### Code layout (new)
```
src/company/
  core/       message.py, contracts.py, board.py, department.py, agent.py, runtime.py, clock.py, config.py
  llm/        gateway.py, budget.py, pricing.py, replay.py, schema.py, providers/{base.py, anthropic.py, fake.py}
  services/   finviz/ (+ tool_specs.py, + price_bars(), + calendar arithmetic) · database/{engine,tables,repositories}.py
              · memory/briefs.py · prices/{source,finviz_source}.py
  departments/ research/{department,tools,schemas}.py + agents/*.yaml + CLAUDE.md · executive/… · audit/{department,
              measure,scorecard,reports}.py + CLAUDE.md
  cli.py
prompts/research/{screener_specialist,news_analyst}.v1.md, prompts/executive/ceo.v1.md
config/{company,mandate,llm}.yaml · docs/departments/*.md · docs/how-to/schedule-daily-run.md
tests/support/finviz_site.py, tests/{core,llm,audit,departments,e2e}/, tests/test_architecture_company.py
```

### Configuration (initial values)
- **`llm.yaml`:**
  - provider `anthropic`: SDK `max_retries` 0; the gateway retries transient errors itself;
  - per-agent `timeout_s` before calibration: screener call 300, analyst 600, CEO 900;
  - profiles `deep` (fable-5-1, high, 16000), `strong` (opus-5-5, medium, 16000), `fast` (haiku-5-5, unused);
  - the CEO overrides `max_tokens` to 24000;
  - the `calibration` block (Q5);
  - prices (verified 2026-10-08; tiered rows carry `max_input_tokens`);
  - budget: daily 4, monthly 95, `billing_cycle_day` empty;
  - `chars_per_token` 2.5.
- **`company.yaml`:**
  - the ordered step table; enabled departments;
  - `run_start` 07:00, `analyst_cutoff` 09:00, `decision_cutoff` 09:15 (NY);
  - `max_candidates` 5 (the spec's 15 after calibration); `baseline_size` 5; horizons [1,3,5,10], primary 5;
  - screen limits (3 screens, 2 pages, ~15 columns); tool step limit 12;
  - `finviz_requests_per_run_cap` 50; memory flags; bootstrap (B 2000, seed); database URL and `data_dir`.
- **Preflight config check:** screener call + 3 × analyst + CEO worst case ≤ the daily cap (the smallest useful day).

### Database tables (SQLite, SQLAlchemy 2; timestamps timezone-aware, stored as UTC ISO)
| Table | Holds |
|---|---|
| `runs` | kind (daily/measure/dryrun), trading_date (partial unique for slot-claiming runs), times, status, cohort_key + key JSON, config snapshot, cost, Finviz requests (Σ `meta.requests_used` + failed via status delta), notes |
| `run_steps` | run, step id, status (pending/running/done/failed/skipped/late/blocked/budget_reached), times, note |
| `messages` | board: type, author, run, subject key (unique per run+type+subject), payload, time |
| `screens` | run, attempt, caller (unique), filters, signal, sort, columns, rationale, urls, total, all rows |
| `candidates` | run, ticker, reason, screen, status (assessed/failed/refused/truncated/late/budget_skipped) |
| `assessments` | unique (run, ticker); `Assessment` fields, input snapshot blob, llm_call, assessed_at |
| `decisions` | unique run; status, no_pick_reason, decided_at, llm_call |
| `predictions` | decision, `Prediction` fields, assessment |
| `baselines` | unique run; tickers = min(size, universe) from the sorted universe of the accepted attempt's screens, seed, universe size, drawn_at |
| `price_captures` | session, run, requested / returned tickers, failed chunks, session state, captured_at |
| `price_bars` | unique (ticker, session); OHLC, prev close, volume, capture |
| `outcomes` | unique (subject type, id, horizon); entry/exit session and price, return, SPY return, excess, status (pending/measured/missing_data/ticker_missing), flags (±60%, prev-close jump > 2%, check incomplete), measured_at (frozen once measured) |
| `llm_calls` | run, agent, attempt/step, provider, model, effort, max_tokens, timeout, prompt version+hash, input/output/cache-write/cache-read tokens, thinking tokens (nullable, when reported), input_chars, reserved/cost USD, cost_status, latency, status (ok/failed/invalid_output/refused/truncated/budget_blocked), stop_reason, request id, ordered blob refs |
| `blobs` | sha256 → text (system prompt, tools, schema, messages, input snapshots) |

**Outcome rules:**
- Entry needs the session-1 open, exit the session-N close, and SPY the same sessions.
- A bar counts as lost once the next session has opened without one.
- **Lost entry bar:** `missing_data`. The open cannot be recovered.
- **Lost exit bar (owner decision):** the exit close is S+1's `prev_close` once the S+1 bar is captured. The outcome is
  flagged `close_from_next_prev_close` and its ±60% and split checks are "incomplete". It is `missing_data` only when the
  S+1 bar is lost too. The same rule applies to SPY.
- `ticker_missing` only when the ticker's chunk succeeded but the ticker was not returned.
- A missing middle bar only marks the flag check "incomplete".

### Build stages (commit after each; offline pytest + the 4 mapping checks green)

#### Stage 0 — Spec alignment (docs only)
- **`V0_BUILD_PROMPT.md`:** append the addendum, the owner decisions and Revision 2; commit it. Point the `CLAUDE.md`
  active brief at it. Add `data/` to `.gitignore`.
- **v0.md:**
  - §3 effort; §4 step order, cutoffs, slot rules and calibration;
  - §5.1 and §5.3 inputs (D34), `rationale`, `horizon_sessions` = 5;
  - §6.1–6.4; §7 tables; §9 rewritten;
  - §12 no `openai_compatible` in v0; §13 item 4 = calibration run + one normal run; §14 wording.
- **01-architecture:** §6.4 (profiles with effort/max_tokens, haiku-5-5, adapter list, guard = daily + billing cycle +
  reservation); §7 check.
- **0002:** D24 note (OpenAI-compatible adapter deferred), D25, D26; D34–D38; Q3.

#### Stage 1 — Core and storage
- **Core:** contracts, board, department interface, `Clock`, config, `.env` reader.
- **`MarketCalendar` arithmetic:** is_trading_day, session open/close, first_open_after, nth_session_after,
  last_completed_session.
- **Database:** engine (`foreign_keys`, WAL), tables, repositories, backup.
- **Tests:** board order and persistence; transactional publish; calendar (holidays, early closes, DST 2026-11-01,
  Monday, after a holiday, missing year raises); round-trip with aware datetimes; backup per date.

#### Stage 2 — LLM gateway
- **`providers/base.py`:** `LLMRequest` / `LLMResponse` / `Usage`.
- **`providers/anthropic.py`:**
  - always `messages.stream(...).get_final_message()`;
  - `output_config` {effort, format};
  - never sends `thinking`, `temperature`, `top_p` or `top_k`;
  - `tool_choice` `auto`, or `none` on the final turn;
  - a cache breakpoint after the system prompt, plus top-level automatic `cache_control` in tool loops;
  - typed error chain; credit exhaustion → `ProviderBudgetExhausted`;
  - `refusal` → refused and `max_tokens` → truncated; both are final, with no repair;
  - SDK objects come from a helper the module exports for tests.
- **`providers/fake.py`:** scripted and rule-based modes; it can emit refusals and truncations, and records requests.
- **`gateway.py`:**
  - profile + override, frozen per run;
  - append-only tool loop with a step limit and step budget;
  - final turn = one user message with a `tool_result` for every `tool_use` of the last assistant turn, then the
    "return the result now" text, with `tool_choice: none`;
  - enum normalisation (case-insensitive), then Pydantic, then code validators; one repair only for complete
    responses;
  - cutoffs limit starts: no call or retry starts after its step's cutoff (steps 3–4 `analyst_cutoff`, step 5
    `decision_cutoff`);
  - deadlines limit ends: per-call timeout = min(agent timeout, deadline − now); the deadline is `decision_cutoff` for
    steps 3–4 and target open − 60 s for step 5;
  - retries only on transient errors (429, 5xx, connection);
  - `llm_calls` + blobs.
- **`schema.py`:** emits only required, non-nullable fields and strips unsupported keywords; Pydantic enforces the
  limits.
- **`pricing.py`:** the cost formula; raises if a tiered model exceeds `max_input_tokens`.
- **`budget.py`:** windows, reserve/settle, hold-back. **`replay.py`:** rebuilds a request from its blobs.
- **Tests:**
  - cost incl. cache rates; reservation vs either cap; unsettled calls stay booked;
  - billing-cycle clamp; the empty-day refusal;
  - step limit → final-turn shape; repair once; truncated/refused not repaired;
  - forbidden parameters never sent; schema has no optional or nullable fields;
  - case-insensitive enums; no start after the cutoff; timeout capped by the deadline; replay byte-identical.

#### Stage 3 — Audit (code)
- **3a, first:**
  - build `FinvizGateway.price_bars()` (tested on `FixtureSite`);
  - build a minimal `company verify-prices`: 1 screener page (SPY + 2) + 2 quote pages = 3 loads, 07:00–09:15 NY only;
  - **checkpoint:** run it with the owner present. It checks whether Open/High/Low/Price refer to the last completed
    session and what `prev_close` means before the open. Record the result in v0 §6.2 and revise G4 if needed.

  The rest of Stage 3 waits for this result.
- **Prices:** `PriceSource`; `FinvizPriceSource` over `price_bars()`, which writes `price_captures`; the capture-time
  guard follows the verified G4.
- **`measure.py`:**
  - the outcome rules above;
  - ±60% from each bar's own `prev_close` (open and close);
  - a prev-close jump over 2% flags a possible split.
- **Baseline draw** (called by the audit department right after step 3).
- **`scorecard.py`:**
  - per cohort and group (CEO, candidates, baseline, SPY) and per horizon: count, measured, mean/median return and
    excess, share > 0, share beating SPY, missing and flag counts;
  - paired-day comparisons with the day-cluster bootstrap (caveat: overlapping windows);
  - analyst calibration by confidence and news_verdict, split by direction;
  - screen statistics; cost per run and per prediction;
  - a "no verdict before 4 weeks / ~60 picks" banner, counting the current cohort only.
- **Tests:** every outcome status, incl. `close_from_next_prev_close`; a holiday in a horizon; a decision after
  09:30 → next session; bootstrap determinism and resampling by day.

#### Stage 4 — Agents
- **`research/tools.py` (screener tools):**
  - the 8 tools go through `gw.call`, and each run returns a `screen_id`;
  - limits (3 screens, 2 pages, ~15 columns, run Finviz cap) count across parallel calls;
  - `ValidationError` → `is_error`; `FetchError` → one error, then fail; `ParseError` / `BlockedError` /
    `CapExceededError` → the step fails (`blocked`);
  - only the accepted attempt's screens form the baseline universe.
- **Contracts and validators** (prompts state the nominal limits below; validators reject only above ceil(1.5 ×
  nominal); hard rules stay exact):
  - every output field is required;
  - screen `rationale` 1–2 sentences (≤ 50 words); candidate reason 1 sentence (≤ 25 words); candidates ≤ max, unique,
    each in its screen's rows;
  - analyst: ticker matches; `summary` ≤ 80 words; `catalyst` ≤ 30; evidence ≤ 5 items with `why` ≤ 25 words;
    `red_flags` / `thesis_breakers` ≤ 5 items of ≤ 20 words;
  - CEO: tickers ⊂ the day's successful assessments; unique tickers and ranks; 0–5 picks; `up`;
    `horizon_sessions` = 5; `thesis` ≤ 60 words, `invalidation` ≤ 40, `rejected_note` ≤ 30, `rationale_tr` ≤ 60;
    `no_pick_reason`.
- **`memory/briefs.py`** (D34).
- **Departments:**
  - research: step 3, then step 4 (prepared inputs, one cached page load per ticker; no new call after `analyst_cutoff`);
  - audit: steps 1, 2 and 6 (6 right after 3);
  - executive: step 5 (start ≤ `decision_cutoff`; fewer than 3 assessments → `insufficient_input`).
- **Prompts v1:**
  - mandate; data conventions (percent points, null, New York ISO times, pre-open prices = the last completed session);
  - stance on promotion / pump-and-dump; red flags; the exact schema with its length limits;
  - the screener tree in the screener's system prompt;
  - no request to show or explain step-by-step reasoning; stable text first; no dates in the system prompt.
- **Tests:**
  - config integrity; each validator rule;
  - executor limits and error policy;
  - the memory brief has no future or same-run outcomes;
  - required prompt phrases, and no "explain your reasoning" phrasing;
  - the refused path for each agent (fake provider) → the step outcome is recorded, the run continues as §10 says.

#### Stage 5 — Runtime and CLI
- **`core/runtime.py`** runs the ordered step table: 0 → 1 → 2 → 3 → 6 → 4 → 5 → 7.
- **Step 0 preflight:**
  - run lock (`filelock` on `data/company.lock`);
  - target session and slot rules (G5); start-time check;
  - prompt-hash check and cohort;
  - config check (smallest useful day ≤ cap); budget headroom (screener call + CEO hold-back + one analyst);
  - `billing_cycle_day` set (real runs);
  - `fetcher.status()` (breaker, daily cap), then `gw.health()`;
  - backup → `run.started`.
- **Cutoffs and deadlines:**
  - steps 3 and 4 start no call (incl. retries) after `analyst_cutoff` (09:00 NY); their calls end by
    `decision_cutoff`;
  - step 5 starts no call after `decision_cutoff` (09:15 NY); its calls end by target open − 60 s;
  - step 6 runs right after an accepted step 3 (code, milliseconds);
  - steps or candidates not started in time are marked `late`;
  - steps 1–2 always run.
- **Resume:**
  - retry pending, blocked, and running steps (running only when the lock is free);
  - never retry failed, late, budget_reached or done;
  - repeat step 1 while capture is still possible;
  - handlers are idempotent through the unique keys.
- **Failure policy (v0 §10):** blocked → stop with `blocked`; a failed candidate → the run continues; fewer than 3
  assessments → `insufficient_input`; price-capture gaps are reported.
- **Exit codes:** 0 = ok or not a trading day; 2 = refused (outside the start window); 1 = any failure, late, blocked or
  budget_reached.
- **`cli.py` commands:**
  - `run-daily [--dry-run] [--force] [--calibration]`;
  - `measure` (steps 1–2, claims no slot);
  - `report daily [DATE]` and `report weekly`;
  - `status`: last runs, spend today and this billing cycle, open measurements, current cohort, gateway counters;
  - `verify-prices` (built in Stage 3a, kept as is).
- **CLI plumbing:** UTF-8 stdout; root via `find_root()`; logging to `logs/company.log`.
- **`audit/reports.py` (Turkish Markdown in `data/reports/`):**
  - **daily-YYYY-MM-DD.md:** predictions with `rationale_tr`; candidates with verdicts; yesterday's measurements with
    `missing_data` / `ticker_missing` counts; failures (incl. refused / truncated / late); a decision after 09:30 is
    flagged; spend and tokens per agent (input, output, thinking when reported, cache write/read) and latency.
  - **Calibration runs add, per agent:** p50/p95/max latency and output tokens; the projected step-4 duration for 15
    candidates against the time available (run start → `analyst_cutoff`; ~55 min until 2026-11-01); suggested
    max_tokens (1.5 × p95) and timeouts (2 × p95); and the smallest useful day at $4 under those values.
  - **weekly-YYYY-Www.md:** the scorecard in plain language, per cohort.
- **Tests:**
  - slot and `--force` rules; weekend → measure; lock;
  - resume after a crash in step 4; late marking at each cutoff; baseline present when step 5 is late;
  - budget_reached and credit exhausted; blocked; exit codes;
  - report snapshots, incl. the calibration section.

#### Stage 6 — End-to-end and docs
- **E2E test (`tests/e2e/test_daily_run.py`):**
  - one fake time source for the runtime and the gateway, starting 2026-10-05 08:00 EDT (Monday pre-market): bars
    labelled 2026-10-02, entry 2026-10-05;
  - fake LLM + `FixtureSite`: screens → baseline (4 tickers, fewer than 5) → 3 candidates (KOSS / MSFT / TDUP) →
    assessments → predictions → the daily report;
  - a scripted `PriceSource` over 12 simulated sessions → outcomes for all horizons and the weekly scorecard;
  - one analyst request replayed byte-identically;
  - a second variant: the fake clock passes `analyst_cutoff` after step 3 completes → step 4 `late`, baseline still
    drawn, step 5 `insufficient_input`, exit code 1.
- **Architecture tests (`tests/test_architecture_company.py`):**
  - departments don't import each other;
  - only `src/company/llm/providers/*` imports `anthropic` (rule scoped to `src/`);
  - no broker/trading code: exact module-path parts `broker(s)` / `trading` / `orders` / `alpaca` and dependency names;
    no substring match, because `trading_date` exists;
  - every agent config resolves to an existing prompt, contract, profile, tools and inputs;
  - every department has `docs/departments/<name>.md` and a `CLAUDE.md`.

  The existing `tests/finviz/test_architecture.py` stays: network allowlist, `finviz.com` only in the fetcher.
- **Docs:**
  - `docs/departments/{research,executive,audit}.md`;
  - `docs/how-to/schedule-daily-run.md`: Task Scheduler at 15:05 Istanbul, "do not start a new instance", never
    `--force`, `.env`, exit codes, the DST change on 2026-11-01;
  - a v0 "Built" section with the G8 deviations;
  - `docs/README.md` index, 01-architecture §9, `03-roadmap.md` status, `CLAUDE.md` current phase and layout.
- **Clean-clone test** (procedure in `docs/cleanup/inventory.md:86`), recorded in "Built".
- **Last:** move the brief to `docs/history/briefs/`; final Turkish message (≤ 15 lines).

### Acceptance mapping
| Requirement | Satisfied by | Evidence |
|---|---|---|
| v0 §13.1 offline end-to-end (run + later sessions → outcomes + weekly scorecard) | Stage 6 E2E test | `pytest tests/e2e` green |
| v0 §13.2 architecture tests of 01-architecture §7 + no broker code | `tests/test_architecture_company.py` + existing `tests/finviz/test_architecture.py` | pytest green |
| v0 §13.3 existing tests and checks + clean clone | every stage; clean-clone test in Stage 6 | 210+ tests and the 4 checks green per commit; clean-clone record in "Built" |
| v0 §13.4 (revised) live: calibration run, then one normal run ≤ $4 and ≤ 50 Finviz requests, with a Turkish daily report | Live steps (owner present, key working) | `runs.cost` / `runs.finviz_requests`, the two daily reports, the calibration section |
| v0 §13.5 docs | Stage 6 docs | files exist; the docs-page architecture test |
| Brief §2: no trading code | architecture test | pytest |
| Brief §2: Finviz only via `FinvizGateway` | `price_bars()` inside the gateway; `finviz.com` test | pytest |
| Brief §2: no agent framework; dependencies justified | dependency list above | `pyproject.toml` review |
| Brief §2: LLM only via the gateway; SDK only in providers; structured output + Pydantic + one repair | Stage 2 + architecture test | Stage 2 tests |
| Brief §2: code validates agent output; invalid → recorded failure | Stage 4 validators + gateway | validator and refused-path tests |
| Brief §2: offline tests; live tests opt-in | fake provider, `FixtureSite` | default `pytest -m 'not live'` |
| Brief §2: no silent errors; no secrets in git | exit codes, report failure section; `.env` and `data/` ignored | Stage 5 tests; `git status` in the clean clone |
| Brief §2: English code / Turkish reports | prompts and code in English; `reports.py` in Turkish | report snapshot tests |
| Brief §4: stages 1–6 committed with green tests | stage commits | `git log` |
| Brief §5: pre-market columns (≤ 3 loads, inside the window), incl. `prev_close` | Stage 3a checkpoint, `company verify-prices` | result in v0 §6.2 before `measure.py` |
| Brief §6: final message (Turkish, ≤ 15 lines) | end of Stage 6 | the message |
| Addendum §1: models and prices | `config/llm.yaml`, pricing tests, docs | Stage 0 / Stage 2 |
| Addendum §2: effort/max_tokens per profile; reservation; effort constant per run; billing cycle; calibration | `budget.py`, run snapshot, `--calibration`, calibration report | Stage 2 and 5 tests; live steps |
| Addendum §3: ticker-level history; cohorts; cluster bootstrap; entry from timestamp + late steps; full request snapshot | D34–D38; `memory/briefs.py`; cohort key; `scorecard.py`; runtime cutoffs; blobs + `replay.py` | Stage 3–5 tests, E2E replay |
| Addendum §4: doc fixes (D31/D32 check, §6.4, v0 §9, D26) | Stage 0 | docs diff |

### Live steps (only with the owner)
- **Pre-market columns (Stage 3a checkpoint):** `company verify-prices` (≤ 3 loads, 07:00–09:15 NY = 14:00–16:15
  Istanbul until 2026-11-01). It also checks `prev_close`. The result goes into v0 §6.2 before `measure.py` is written.
- **Calibration run:** `run-daily --calibration`, with a working key and the owner's go, inside the window. Review the
  calibration section with the owner, then set max_tokens, timeouts, effort and `max_candidates`.
- **Normal run:** one normal run within $4 and 50 Finviz requests (§13.4). Without a key: stop and report that the code
  is ready.

### Verification
- **Per stage:** `.venv/Scripts/python -m pytest` plus `scripts/mapping/check_consistency.py`, `check_capabilities.py`,
  `verify_masking.py` and `check_fixtures.py`. Don't commit the timestamp-only `fixture-health.md` change.
- **On the owner's machine:** `company run-daily --dry-run --force` → `data/dryrun.db` and a Turkish report.
  Then `company status` and `company report weekly` against the E2E database.
- **At the end:** the clean-clone test, then the final Turkish summary.
