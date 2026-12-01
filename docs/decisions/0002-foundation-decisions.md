# 0002 — Foundation decisions

> Decisions made by the owner in the design discussions (October 2026) that shaped the project. Each has a reason, so later sessions do not reverse a deliberate choice by accident. Finviz-gateway details are in `0001-finviz-gateway.md`.

## Product

**D1. Swing horizon (2–15 trading days), not intraday.**
LLMs add value by understanding news and context, not by speed. Intraday needs paid real-time data and sub-second decisions.

**D2. Target: small stocks moving on real news. Not "manipulable" stocks.**
Pump-and-dump profits go to promoters. The system must detect promotion and stay out.

**D3. Staged, measured growth.** v0 predicts only; then paper trading with a realism layer; then small real money. Every gate needs measured results and owner approval. Start with a small core staff and add agents only when they measurably help (hiring rule).

**D4. Long only in early versions.** Short selling has unlimited loss and borrowing costs.

**D5. Success metrics:** expectancy and excess return against baselines (random picks from the same screens, all analysed candidates, SPY), with minimum sample sizes. Hit rate alone is not a success metric.

## Data

**D6. Finviz is the discovery source; it is not the only source.** It cannot place orders, has no free price history as numbers and gives headlines, not article texts. Alpaca (trading, prices, news), SEC EDGAR and FRED come later.

**D7. Free Finviz first, Elite later through its official export.** Scraping only what a free user sees, politely (one request at a time, delays, daily cap, circuit breaker, no evasion). Data hidden from free users is treated as non-existent and masked in fixtures.

**D8. News-first funnel order: screen with Finviz, then read the candidates' news.** Reading all market news first is costly and noisy. A ticker-tagged news path may be added in v0.5 and compared with data.

**D9. Dated-event (earnings, FDA) strategy is a later module.** v0 only records the earnings date so the data can show whether a dedicated module is worth building.

**D10. Images (charts, heat maps) are not analysed.** The same data is available as numbers; Finviz already turns chart patterns into filter labels. Marked `free_visual`, usage deferred.

## Organisation

**D11. The system is modelled on a trading firm** with a board, CEO, departments, desks, an independent risk unit with veto and an independent audit unit (`../01-architecture.md`).

**D12. Research is split by question, not by data source:** discovery, position watch, market pulse, plus a shared specialist pool (matrix organisation).

**D13. Agents communicate through written, fixed-format messages on a shared board,** never through free conversation. Committee debates are limited to one argument round and one reply round.

**D14. Hard risk rules are code.** No agent can override them; the risk agent can only reduce risk. Risk-reducing actions take a fast path, risk-increasing ones the full path.

**D15. No in-system agent writes production code.** Strategy produces configuration that is backtested, shadow-tested and approved by the owner.

**D16. Agents never browse Finviz pages.** They ask for data through capabilities; only the screener specialist uses the step-by-step screener toolset.

**D17. The AI chooses the screen filters.** No fixed screen is imposed. `config/finviz_rules.yaml` holds mandatory filters (empty for now) so the owner can add safety rules later without code changes. Every executed screen is logged. *(2026-10-10: the mandatory filters now hold the firm's universe, D43; the AI still chooses its screens inside it.)*

## Engineering

**D18. Python, no agent framework.** Our orchestration is small and must stay under our control; frameworks add abstraction without value at this size. Re-evaluate if real needs appear.

**D19. Plug and play by construction:** departments subscribe/publish typed messages and never import each other; agent = config + prompt + schema; all LLM calls go through one gateway with profile-based model selection; all Finviz calls through one gateway.

**D20. Code and repository files in English; Turkish only in owner-facing explanation fields and chat.** Concepts are mapped in the glossary.

**D21. Architecture rules are enforced by tests** (import boundaries, config integrity, docs presence), and tests run offline with a fake LLM and recorded fixtures.

**D22. One repository.** The map, the gateway and the agent system live together; the map's toolchain is kept frozen for re-mapping.

**D23. Runtime data stays out of git** (`data/`, `logs/`, caches). Records needed by checks are frozen into `docs/history/`. A clean-clone test proves nothing tracked depends on ignored files.

## LLM

**D24. Anthropic first, multi-provider ready.** One provider in v0 so results are attributable. The LLM gateway's provider interface (`llm/providers/base.py`) keeps other providers pluggable; the OpenAI-compatible adapter (OpenAI, local models) is built when a second provider is actually needed. *(Revised 2026-10-08: v0 builds no OpenAI-compatible adapter, because no v0 agent uses it and an offline test could not prove real compatibility.)*

**D25. Model per role, decided by measurement.** v0: Fable 5.1 for the news analyst and the CEO (hardest judgment), Opus 5.5 for the screener specialist (structured tool work). Each output records its model. Fable vs Opus is compared on the same inputs before deciding where the higher price is worth it: not inside the daily run, but later by replaying the stored requests of the news analyst and the CEO with the other model (D38).

**D26. Budget.** Claude Max 5x includes a $100/month API credit, claimed by linking one Console organisation in claude.ai Settings > Billing (the user cannot change that link afterwards). The credit refreshes and expires each billing cycle; when it runs out and there are no purchased credits or auto-reload, API requests stop. A daily cap and a cap per billing cycle live in config (D36); the owner may add funds if quality requires it. Spend in the same Console organisation outside this system is invisible to the budget guard. *(Verified 2026-10-08.)* *Owner decision 2026-10-09: no budget-based self-limitation — quality comes first and the owner adds credit when needed; there is no monthly or billing-cycle cap, only a daily fuse against runaway bugs (D36). An exhausted credit is a recorded stop.*

**D27. No RAG and no NotebookLM in v0.** v0 data is structured and small; exact queries beat semantic search. RAG will be added inside the memory service when large text archives exist. NotebookLM integrations are unofficial and unstable, and would hide model, prompt and cost from our records.

## v0 specifics (see `../versions/v0.md`)

**D28. v0 storage is SQLite behind repository interfaces;** PostgreSQL (with vector search) when memory or concurrency needs it. *(Revises an earlier PostgreSQL-in-Docker plan: Docker adds setup on the owner's Windows machine and v0 data is small.)*

**D29. v0 runs on trading days between 07:00 and 09:15 New York time,** scheduled once at 15:05 Istanbul all year (08:05 New York in US summer time, 07:05 in US winter time). *(Revises an earlier 09:00 Istanbul plan: at 02:00 New York time most pre-market press releases are not yet published.)*

**D30. Prediction entry price is the regular-session close of the first session after the decision; returns are close to close.** Exit for horizon N is the close N sessions after the entry session; all groups (CEO, candidates, baseline, SPY) use the same rule; never the price at decision time; sessions come from the exchange calendar. *(Revised by the owner 2026-10-09 after the pre-market check (v0 §6.2): before the open only Prev Close refers to a completed session, so the next morning's Prev Close is each session's close. The earlier rule — entry at the first open after the decision — is replaced. Open-based results can be backfilled later from a historical price source, v0.5.)*

## Clarifications (owner, 2026-10-08)

**D31. In-system agents call `FinvizGateway` in-process; the MCP server is the access path for interactive and external AI clients (owner, Claude Desktop/Code).** In-process calls are fast, testable offline, need no separate process and connect directly to the cost and record-keeping system. *(Clarifies `0001-finviz-gateway.md` decision 5.)*

**D32. Network access is an allowlist.** Only the network modules listed in `tests/finviz/test_architecture.py` may import an HTTP client (httpx, requests, …): today `services/finviz/fetcher.py` and `llm/providers/*`. `finviz.com` still appears only in `fetcher.py`. LLM provider adapters use the official SDKs (anthropic, openai). *(Replaces the earlier test rule "only `fetcher.py` imports an HTTP client", which would have blocked the LLM adapters. Widened 2026-10-16 for news reading and prices: see "D32 (widened 2026-10-16)" after D47.)*

**D33. When an agent always needs the same data, code prepares it;** tools are only for agents whose choice of data matters (e.g. the screener specialist). Prepared inputs are cheaper, deterministic and stored as the input snapshot. v0's news analyst therefore has no tools (`../versions/v0.md` §5.2).

## v0 measurement and budget (owner and architecture desk, 2026-10-08)

**D34. Agents receive ticker-level history only (owner decision).** In v0 the memory brief holds our earlier assessments and predictions of the same ticker and their outcomes as measured at decision time; open outcomes show as pending and the current run is excluded. No aggregate scorecard numbers go to the CEO and no screen-performance summary goes to the screener specialist. With about 60 predictions such numbers are mostly noise and would change the agents' behaviour in the middle of the experiment. The memory-brief interface keeps both behind config flags that are off, so they can be switched on later (which starts a new cohort, D35).

**D35. Frozen setup and cohorts.** Prompts, models and effort stay frozen during the measurement period. Every run stores a cohort key: per agent the prompt version and file hash, model, effort, max_tokens, output-schema hash and tool-spec hash; plus the mandate hash, `max_candidates`, the input limits and the memory flags. Any change starts a new cohort, and the scorecard reports per cohort. Editing a prompt file without bumping its version is refused at preflight, so a change can never hide inside an old version number.

**D36. A daily fuse, no budget-based self-limitation (owner decision 2026-10-09; the "no self-limitation" part is replaced by D51's monthly cap).** Before each LLM call the guard reserves the worst case (estimated input at a fixed, conservative 2.5 characters per token × the higher of the input and cache-write price, plus `max_tokens` × the output price) and settles with the actual usage afterwards. The only cap is a daily fuse against runaway bugs: preflight computes the worst case of a full normal day (`max_candidates` analysts and the CEO with one repair each, plus the screener's tool loop at its step limit) and refuses only if the fuse is below it, so the fuse never cuts a normal run; the calibration run uses the same fuse. There is no monthly or billing-cycle cap (a monthly cap is planned, D50). Thinking tokens are billed as output; the rehearsals of 2026-10-10 measured tokens and latency per agent, so no separate calibration run was made (owner decision 2026-10-11). `max_tokens` keeps truncation near zero and timeouts follow the measured latency; effort stays at the profile default unless replay evidence (D38) shows a better setting. Cost levers are no longer defaults. Reports show the spend instead (run, today, last 30 days, since start). *(Replaces the 2026-10-08 version: daily cap $4, billing-cycle cap $95, levers.)* *(Fuse value: $45, approved by the owner 2026-10-09; raised to $60 by the owner on 2026-10-16, because the full news texts (D46) raise the worst-case full day to $43.05; in force on `main` since the merge of 2026-11-04.)*

**D37. Measurement timing and gaps.** The entry session is the first regular session that opens strictly after the subject's stored timestamp, never derived from the run date; prices are closes (D30). Cutoffs limit starts (screens and analysts: 09:00 New York; CEO: 09:15) and deadlines limit ends (09:15 for analysts, the open − 60 s for the CEO), so an analyst overrun never costs the day's decision; work not started in time is `late`. The random baseline is drawn right after the screens, so it exists whenever screens do. Intervals use a bootstrap that resamples run days, because picks from the same day share market moves. A session's close comes only from the next morning's Prev Close; a missed morning run makes that close `missing_data` (never interpolated). A close-to-close move beyond ±60% between consecutive stored closes is flagged for review. *(Revised 2026-10-09: the rule that took a missed exit close from the next bar's prev close is superseded.)*

**D38. Fable vs Opus by replay.** Each LLM call stores its complete rendered request (system text including the mandate, every message incl. the memory brief, tools, output schema and parameters) as content-addressed blobs. D25's comparison replays the news analyst's and the CEO's stored requests with another model, with no Finviz requests. Screener replay is out of scope: it depends on live tool results.

**D39. No refusal fallback.** If a model refuses a request (`stop_reason: refusal`), the call is a recorded failure; no fallback model answers instead. An answer from another model would break the cohort (D35) and the replay (D38). This deliberately departs from the SDK's default advice to enable fallbacks.

**D40. Strict where code computes, lenient where only an LLM reads (owner decision 2026-10-09).** The live dry run
found page variants not in the fixtures. Quote-snapshot cells that only go to an LLM as input fall back to the raw text
a free user sees (the value is null, the raw text is in `meta.parse_warnings`) instead of failing the page; the keys
code computes with (price, prev close, change, volume, average and relative volume, market cap, float, shares
outstanding, and everything `price_bars()`, measurement, screen filters and validators use) stay strict and raise. A
quote page without a news table means no news (`news_table_missing` note); when more than half of a run's quote pages,
and at least 3, lack the table, the research step fails as a probable Finviz layout change before more is spent. The
daily report counts parse warnings and missing news tables per run. The two-value format `0.81 ( 27.98% )` (a coloured
span inside the parentheses) is a known format. Tests use the masked gateway debug copies, no new page loads.

**D41. Live commands run only with `--go` (architecture desk, 2026-10-09).** Every `company` command that can make live
requests (`run-daily` with or without `--dry-run`, `measure` and `verify-prices`) refuses with exit code 2 unless `--go`
is given. The check comes first: before any network call, database write, `.env` read, log file or run lock, so a
refusal is always harmless and a refusal path is tested by leaving `--go` out. `--go` stands for the owner's go for that
specific run; an agent never passes it without one (CLAUDE.md approval rule). The scheduled task carries it, because the
owner sets the task up (docs/how-to/schedule-daily-run.md). `report` and `status` only read local data and take no
`--go`. Built with it: the unused hidden `--anytime` switch of `verify-prices`, which lifted its time window, is
removed. Reason: the approval rule alone did not stop a live `verify-prices` (3 page loads) that ran without the owner's
go while the wiring was being tested on 2026-10-09.

**D42. Prompts say how agents work; the mandate says what the firm looks for (owner decision 2026-10-10).** Prompts
contain only how each agent works and the firm's fixed principles: the stance on promotion and the red-flag lists, the
data conventions and the output format. What the firm looks for (company size, price range, liquidity, risk profile,
horizon) lives only in `config/mandate.yaml` and in the screen rules of `config/finviz_rules.yaml` (D43); the prompts
refer to the mandate instead. Changing the target later, for example to a medium-risk profile, means editing those two
files; a mandate change starts a new cohort (D35). The output schema still fixes `horizon_sessions` at 5, so a
different horizon would also need that schema and `primary_horizon` in `config/company.yaml`. The mandate no longer
says how results are judged: a screener specialist that knows the random baseline is drawn from its own screen rows
could make its screens broad and weaken the baseline; the CEO's prompt explains how picks are judged. A test keeps
target definitions and filter or signal codes out of the prompts.

**D43. The universe is enforced on every screen (owner decision 2026-10-10).** US-listed stocks only, without funds or
shell companies, with a market cap of $50M–$2B, a price over $1 ($5 since D57) and an average volume over
200,000 shares.
`config/finviz_rules.yaml` holds the mandatory filters `cap_smallunder`, `sh_price_o1`, `sh_avgvol_o200` and
`ind_stocksonlyspac` (free catalog options; Finviz renamed it `industry_stocksexshell` on 2026-10-21, D48) and the
row bound `market_cap >= 50,000,000` (since 2026-10-26, D49, also `prev_close >= 1`: the $1 floor on the last close;
and the required column News Time on every screen). Finviz offers Micro
($50M–$300M) and Small ($300M–$2B) only as separate options, custom ranges are Elite-only, and a screen takes one option
per filter, so the floor is enforced in code: the gateway adds the bounded column to every executed screen and drops
rows below the bound, or without a value, before returning or logging them. Nothing is dropped silently: each
result's meta counts the rows loaded, dropped and dropped for lack of a value (Finviz's total still includes them),
the `screens` table stores the counts, and the daily report shows them per screen. The rules apply to `run_screen` and `run_preset_screen` for every caller (agents, MCP,
CLI), so every screen, and therefore the baseline universe, is consistent from day to day; `price_bars()` and
`track_prices` are not screens and keep tracking known tickers. Consequences: a screen cannot set another option of a
mandatory filter, even a narrower one (Micro, over $5, an industry), a known v0 limitation (sector filters and
signals remain); presets run inside the universe, and a preset that contradicts the rules (`large_cap_gainers`, its
own `cap_largeover`) is refused and is not offered in the tool description or input schema (agents and MCP); the
gateway's health screen sets no filter of its own.
Before the open, price and market cap reflect pre-market trading (v0 §6.2), so those bounds use pre-market values;
average volume is the historical average. `ind_stocksonlyspac` was chosen over `ind_stocksonly` because the mandate
avoids shell companies (the SPAC AACP came up in the first dry run). Finviz applies the code: alone it returned
5,291 rows on 2026-10-10 (owner's go, 1 page load), against 5,615 for `ind_stocksonly` on 2026-10-05; an ignored code
returns the unfiltered universe (about 11,700). The screen rules are part of the cohort key (D35).

**D44. Live forward measurement only in v0 (owner decision 2026-10-14).** v0 continues with live forward measurement:
each trading-day morning's predictions are measured on the closes that follow. There is no historical backtest bench
in v0. The question of v0 (does the AI beat random picks from the same screens) is answered from the live cohort that
started on 2026-10-13 (`55154a9d7325192f`). *(c1 ended on 2026-10-22 with 5 picks (D48); the backtest Lab of D50
will revise this decision with its own record.)*

## Full news texts and Alpaca prices (owner decisions 2026-10-16 to 2026-10-27)

The full text of D45-D49 as decided, with every parameter, survey finding and pipeline version, is kept in
`../history/decisions-d45-d49.md`. The parameters themselves live in `config/news.yaml`, `config/prices.yaml` and
`config/finviz_rules.yaml`; the department pages describe the behaviour.

**D45. News pages may be read with a real browser; the "no evasion" rule is lifted for news reading only (owner
2026-10-16).** An honest, non-browser client was refused by most news sources, so code reads the article pages behind
the headlines with the installed Chrome driven by undetected-chromedriver (`services/news/browser.py`), headless with
its automation giveaways removed (owner 2026-10-17). Still never: solving a CAPTCHA, logging in, paywall tricks or
archive copies; pop-ups only through their own buttons; robots.txt is not read. A page is a bot check only when it is
a challenge page, answers 401 / 403 / 429, or is short with a protection vendor's script (walls are checked first); a
site that shows one or refuses the connection is skipped for the rest of the run. Finviz quote and screener pages keep
the gateway's rules, and agents still never browse (D16). *(Reviewed in D53: Alpaca's news API gives summaries, not
full texts; the browser reader stays.)*

**D46. The news analyst receives the full text of each candidate's recent news (owner 2026-10-16).** Every headline of
the 7 days before the run, plus the catalyst story behind `why_moving`. Headlines of one event are grouped (word
similarity and time; across days only when republished) and one text is read per event, the catalyst first, then the
company's own release. At most 6 texts, 12,000 characters each, 48,000 per candidate (cohort-key input limits). Sources
in order: the headline's link (Finviz-hosted copies through `FinvizGateway.news_article`, with their own budget per
run), the event's other links, the ticker's Yahoo news page, the SEC 8-K exhibit (only the headline's own release; the
contact address in `.env`). Subscription and login walls are recorded and never bypassed; a page read in the browser
counts as an article only from 1,400 characters (Finviz copies and SEC exhibits: 400); AP earnings snapshots are not
opened. No page opens after `analyst_cutoff` minus 15 minutes; at most 120 s and 10 page opens per candidate. Every
try and text is stored (`news_items`, `news_articles`). An evidence item may quote an article, and code checks the
quote against the stored text. *Reason:* from headlines alone the analyst could only guess what the news said (known
issue c, the RELL misattribution); the text lets it judge.

**D47. Alpaca's daily bars give opens, missing closes and a cross-check; open-based measures (owner 2026-10-16).**
Alpaca's market data only (free plan, keys in `.env`; a test keeps its trading API out). Finviz's Prev Close stays the
primary close. Alpaca fills a close Finviz missed (a close is lost only when neither source has it within 5 sessions),
cross-checks the closes both have (flag above 0.5 %), stores every session's open and the corporate actions (a split
in the window flags the close-to-close outcome and adjusts the open-based one). New `open_outcomes` next to the
close-to-close ones for every group: horizon 0 = the day-1 move (open to close), horizon N = from the entry session's
open to the close-based exit. *Reason:* the close-to-close entry misses the day-1 move, and Finviz has no free price
history. *D50 plans Alpaca as the primary price source.*

**D32 (widened 2026-10-16, with D45-D47).** The network allowlist adds `services/news/browser.py` (the only module
that imports selenium or undetected_chromedriver), `services/news/edgar.py` and `services/prices/alpaca.py`;
`finviz.com` still appears only in `fetcher.py`, and Finviz-hosted article pages go through FinvizGateway. Requests
that are not Finviz loads are logged in `logs/web_requests.log` (no page bodies, no keys).

**D48. Cohort c1 ends; Finviz's new screener page (owner 2026-10-22 and 2026-10-23).** On 2026-10-21 Finviz moved its
screener to `/screener/stocks` (a JSON block draws the table); that day's c1 run stopped at its health check, and c1
had already lost two closes on days without a run. c1 ends: no new c1 predictions; its open outcomes are measured with
Alpaca closes (a one-off backfill on 2026-10-22; the last 47 were finalised by `company measure --go` on 2026-11-04,
none lost; the backfill script is retired, git history keeps it). The gateway
now reads the new page's JSON block (`catalog/screener/page_columns.json`: 111 of 113 stock columns; the presets run;
SPY from the ETF screener). The universe filter `ind_stocksonlyspac` is now `industry_stocksexshell` (verdict accepted
2026-10-23). The cohort key changes.

**D49. Fixes for the cohort after c1 (owner 2026-10-26 and 2026-10-27).** c1's subjects get no open-based outcomes. A
browser that cannot start never stops the run (the notes say why). *The candidate rule:* when the screener proposes
fewer than min(`max_candidates`, usable rows), where a usable row has a headline from the last 7 days, code adds the
usable rows it left out, in screen order, marked `added_by_code` (schema 5). The row bound `prev_close >= 1` next to
`sh_price_o1`. Empty evidence rows are dropped without a repair, more than 5 are cut to 5. A day without a decision is
named in the report's "Sorunlar". The cohort key also hashes `docs/finviz/screener-tree.stock.md`. Reader fixes: the
Yahoo fallback, a retry after a browser restart, ChromeDriver's own log per run, the same-text rule, SEC exhibits
without EDGAR's wrapper and only for the headline's own release (pipeline `news-10`); the reports show Chrome's starts,
restarts and texts lost to a crash. Cohort key after these: `e163fe40127eccee`.

## One repository and the direction after v0 (owner, 2026-11-04)

**D50. One folder, one branch, the freeze lifted, a monthly budget, and on-demand requests.**
- *Consolidation:* `feat/news-fulltext-alpaca` is merged into `main`, the only branch. The main folder and its worktree
  are one repository at `C:\Projects\Finance\finance company`; the project is named `catalyst-capital` (the import
  package `company` and the `company` / `finviz` commands keep their names). The untracked data of both folders was
  merged (production `company.db` kept, migrated to schema 5 with a backup; the rest in `data/archive/main/`). The 145
  fixture screenshots are removed from the tree (no test or runtime code read them; git history keeps them). `main` is
  pushed to GitHub only with the owner's go.
- *The measurement freeze is lifted.* c1 has ended and the next cohort had not started. D35 stays: every change to an
  agent-visible input starts a new, labelled cohort, and the scorecard reports per cohort.
- *Budget:* about $100 a month for LLM calls, free data only. A monthly cap enforced in code comes before the daily run
  is scheduled; from then on the scheduled run carries a standing go. Until it is built, D36's daily fuse is the only
  limit.
- *Requests:* the owner can ask the firm on demand (a `company ask` command and an MCP tool) as well as receive the
  scheduled daily scan; every answer is measured like a daily run.
- *Plan* (`../status.md`): measurement that matches the goal (open entry, costs, exit rules, no survivorship bias),
  Alpaca as the primary price and news source, the request intake, an independent Risk department, a backtest Lab
  (which will revise D44), then the Discovery restructure. Each phase ships with tests; anything live keeps the go
  rule (D41).

**D51. Phase 2: a monthly budget, prices no clock can lose, and the trade as the primary measure (2026-11-04).**
Built under the owner's go for Phase 2; nothing here needed a live request except the c1 close-out.
- *Monthly cap:* `budget.monthly_cap_usd: 100` (per New York calendar month) in `config/llm.yaml`. Every LLM call of
  daily runs, rehearsals and requests counts; a call that does not fit is not made, and the analysts keep the CEO's
  share free, so a day at the cap ends with fewer assessments. Preflight skips the LLM steps when what is left this
  month cannot pay for a minimal day (the screener loop, 3 analysts and the CEO at worst case). The daily fuse of D36
  stays as the guard against runaway bugs. *Reason:* the owner's budget (D50) must hold without anyone watching.
- *Prices:* with Alpaca, a close or open is lost only when Alpaca answered without that bar (for a close, also after
  Finviz's next morning); time alone never loses a value, so an outage or a late run leaves outcomes pending instead of
  `missing_data`. Alpaca is asked only for sessions that closed at least 4 hours ago. It also stores each session's
  high, low and volume. Finviz's Prev Close stays the first close (it is the official close); Alpaca fills every gap
  and cross-checks the rest. *Reason:* the c1 close-out needed a manual backup because a failed Alpaca pass would have
  finalised 47 outcomes as `missing_data`; a measure must not depend on when it runs. `company verify-prices` is removed
  (the daily cross-check does its job).
- *The primary measure is the trade* (`trade_outcomes`, schema 6; `config/measurement.yaml`): each prediction,
  assessed candidate and baseline ticker is a long trade from the open of its entry session, sold at the rule's stop or
  target or at the close `horizon` sessions after the entry session, minus an assumed round-trip cost (half spread by
  price plus slippage by the previous session's dollar volume, per side; rules of thumb, labelled as assumptions).
  Daily bars only: a gap through a level fills at the open; both levels in one bar count as the stop. A name without
  bars at the end exits at its last close and stays in the averages (no survivorship bias); no bar on the entry session
  is `no_entry` (counted, outside the averages). Rules: `time_5`, `stop10_target20_5` (primary), `stop15_target30_10`.
  The weekly scorecard's main comparison, its paired test and its breakdowns use the primary rule, net of costs; close
  to close and the open-based measures stay as secondary tables, and c1 keeps close to close (no trade outcomes, D49).
  *Reason:* the goal is profit from moves a reader can trade; the old entry at the next close skipped the day-1 move,
  ignored costs and dropped delisted names.
- *The agents judge that trade:* the mandate has a `trade_plan` (stop 10 %, target 20 %, horizon 5) that must equal the
  primary rule (checked at start), and every agent reads it. New prompt versions `ceo.v4` and `news_analyst.v5`
  change only the sentences about the entry and the measurement. This starts the cohort `78a0443ad95724e5` (replacing
  the never-run `e163fe40127eccee`). The memory brief still shows close-to-close outcomes.
- *Still open in Phase 2:* the scheduled daily run with a standing go (the owner decides), and a rehearsal of the new
  prompts with the real models (needs a go). *(Both done on 2026-11-04, D52.)*

**D52. The owner's standing go: the scheduled daily run and the development (2026-11-04).** The owner: "you can go
ahead and develop and run the system as you wish; I give my approval."
- *The scheduled run:* the Task Scheduler task `catalyst-capital company run-daily` starts `run-daily --go` every day
  at 15:05 Istanbul (07:05 New York in winter, 08:05 in summer); creating it was the owner's go for every scheduled
  run. The monthly cap (D51) and the daily fuse (D36) bound its spend; a non-trading day only measures.
- *The development:* the phases of D50 go ahead one after another without a check-in before each; each ships with
  tests and the owner hears what changed. The live steps that work needs are covered: rehearsals, `measure` and dry
  runs, a probe of a new data source, normal (fast-forward) pushes of `main`, inside the monthly cap and the
  data-source rules (free Finviz only, no evasion, the stop rule for blocks).
- *Still the owner's explicit go:* deleting data or a database, rewriting git history or a force push, raising the
  budget or changing another value or decision the owner set, any trading (paper or live), a new paid service or
  account.
- *Before the task was created:* rehearsal `20261105-291152` ran the new prompts (analyst v5, CEO v4) with the real
  models: 8 candidates, all answers valid, $2.16; no pick, because all 8 reported earnings after that day's close
  (the analysts: the entry open would be a bet on an unseen report). Two earlier attempts stopped in preflight on
  Finviz's quote page of 2026-11-04 (new industry link, ratings island, MSFT's insider fields blank), repaired the same
  day (`docs/finviz/README.md` §7). The monthly cap now counts rehearsal spend too (it is in `data/dryrun.db`).

**D53. Alpaca's news API is not a full-text source; the browser reader stays (Phase 3, 2026-11-04).** The coverage
probe (D52; 8 requests to `/v1beta1/news` with `include_content`, logged in `logs/web_requests.log`) on the 8
candidates of rehearsal `20261105-291152`, 2026-10-28 to 2026-11-04: 16 articles for 18 fresh Finviz headlines; 14 from
fiscal.ai, whose `content` is an AI-written summary of the release (median 433 characters, at most 766), and 2 from
Benzinga without content; 6 of the 18 headlines matched by title (the Yahoo rule, similarity 0.6), none with a full
text. In the same run the reader read 11 of 14 fresh headlines in full (Finviz copies, free copies, an SEC exhibit).
- *Decision:* the text sources stay as they are (Finviz-hosted copies, the browser, the Yahoo copy, the SEC exhibit);
  the browser stays on. No Alpaca news code is built for the analyst.
- *Later use:* Alpaca's headlines can flag events Finviz's page did not list (on NAVI two Benzinga items "files shelf
  prospectus for offering"); the Risk department (Phase 5) may read them as signals, with SEC filings as the source of
  record.
- *Reason:* the analyst's edge rests on the full texts (D46); another model's summary is a weaker input that no one
  has checked, and it would replace texts the reader already gets.

**D54. `company ask`: the firm on the owner's request (Phase 4, 2026-11-04).** `company ask "<request>" --go`
(`how-to/ask-the-firm.md`) runs the screener, the analysts and the CEO with the real models; every agent reads the
request in its task message (`ASK_NOTE` in `app.py`), and the mandate's universe, long-only picks, pick limit (5) and
trade plan still apply. The run (kind `ask`) is in the production database, outside the daily slot, scorecard, cohort
and memory brief; its picks, candidates and baseline are measured like a daily run's (trade outcomes from the next
open). It shares the rehearsal's path (`_adhoc`: no run window or cutoffs, no price capture step) and is refused
06:30–09:30 New York on trading days, so it never takes the scheduled run's lock. Requests of 1 to 1,500 characters.
- *Simpler than planned:* no separate intake call turning the request into a validated brief, and no new prompt. The
  agents read the owner's words, and the code limits they already enforce stay the only hard bounds. *Reason:* a
  brief schema would add an agent and a prompt to maintain and would not change what the code can enforce (the
  screener cannot narrow the mandatory filters, known issue (e)). Horizons other than the trade plan's 5 sessions
  wait for Phase 7.
- *Left for later:* an MCP tool (`ask_firm`, `run_status`, `get_report`) so the request can come from a Claude chat,
  and an "asks" section in the weekly scorecard.

**D55. The Risk department, in shadow mode first (Phase 5, 2026-11-04).** A fourth department, independent and code
only (`departments/risk/`, `config/risk.yaml`, `docs/departments/risk.md`), step 8 on `candidates.proposed`. For every
candidate and random-baseline ticker it reads the SEC's recent-filings list (`Edgar.filings`: offerings S-1, S-3, F-1,
F-3 and their amendments, 424B prospectuses; 8-K items 3.02 and 3.01), Alpaca's reverse splits and the average dollar
volume of the last 20 sessions, and publishes `risk.assessed`: each flag (veto or warning, with its evidence), whether a
veto rule matched, and every source that did not answer (never read as "no risk").
- *Shadow mode:* the step runs after the CEO's decision; nothing reaches the CEO and nothing is vetoed, so the cohort
  key stays `78a0443ad95724e5`. The daily report shows the flags ("Risk kontrolü (gölge mod)").
- *Switching the veto on* (the CEO's input and validator, a new cohort) waits for evidence: the measured trades of the
  names a veto would have removed against the rest. *Reason:* the thresholds are rules of thumb; dilution is the
  common small-cap killer, but a veto that removes winners would cost money, and shadow mode measures it for free.
- *Live check (D52) before the first scheduled run:* the department's code on a scratch database for the 13 tickers of
  rehearsal `20261105-291152`: 14 SEC and 2 Alpaca requests, every source answered; flags: VIR 8-K item 3.02 (a veto),
  NAVI S-3ASR (a warning), TKNO two 424B5 filed 14–15 days before (warnings).

**D56. The Lab, and Alpaca's read-only asset list (Phase 6, owner go 2026-11-05).** Revises D44 (no backtests) and
widens D47 by one request.
- *The asset list:* to study the past without survivorship bias the universe must include delisted symbols, and only
  Alpaca's trading API lists them. The owner allowed one read-only request: GET `/v2/assets` (active and inactive US
  equities) on the host the keys belong to (`assets_base_url`, the paper-trading host; the live host answered 401).
  `services/prices/alpaca.py` stays the only Alpaca module; the architecture test allows the trading host only on that
  config line and the paths `/v2/assets`, `/v2/stocks/bars` and `/v1/corporate-actions` only; orders, positions,
  account and trading clients stay forbidden.
- *The Lab* (`src/company/lab/`, `docs/lab.md`, `data/lab.db`; not a department, never in a run): `company lab fetch
  --go` (Alpaca only, resumable) and `company lab study` (offline). Step 1 is code only: four setups fixed in advance
  (gainer, gap-up and loser on 3 × volume, and a baseline sample), the firm's trade measured with the Audit's own exit
  and cost functions, delisted names kept, a day-clustered bootstrap, in-sample and holdout periods.
- *Next steps:* news-driven setups (SEC filings, the Risk department's flags) and the agents' added value on windows
  after the models' training cutoff, inside the monthly cap; the results go into `config/playbook.yaml` and the
  scanners of Phase 7.
- *Reason:* live forward measurement gives about one decision a day; the Lab gives base rates on years of history
  within minutes, so the agents can be judged against what the setup alone would have earned.
- *First results (2026-11-05;* `data/reports/lab/study-2026-11-05.md`*):*
  - **Data:** bars 2024-01-02 to 2026-11-03, 990 Alpaca requests, 22,090 symbols asked, 5,508 with bars, 1.5 million
    universe days.
  - **Primary rule (stop 10 %, target 20 %, 5 sessions), mean net per trade:** gainers on 3 × volume −1.87 % (9,361
    trades; 95 % interval −2.25 to −1.48 %); gap-ups −2.26 %; losers −1.81 %; the baseline sample −0.65 %.
  - **Holdout:** the in-sample and holdout periods agree.
  - **Exits:** about half of the movers' trades hit the stop.
  - **By entry price:** below $5 is the worst bucket (gainers −3.03 %, baseline −1.92 %, assumed cost 1.7–2.0 %).
    From $5 the averages are near zero to slightly negative (gainers $5–20 −0.66 %, ≥ $20 −0.39 %). Gross of costs,
    sub-$5 gainers still lose about 1.4 % in 5 sessions.
  - **Robustness:** trimming the top and bottom 1 % does not change the sign.
  - **Survivorship:** coverage is partial. Only 190 symbols stop trading inside the period, so the missing delisted
    names would make these numbers worse, not better.
  - *Meaning:* buying small caps that moved on volume at the next open loses money on average after costs. The firm's
    agents must pick the minority that keeps going, and their picks are judged against these base rates (about −2 %
    per trade), not against zero. A higher price floor removes the worst bucket; that is an owner decision (D43
    set the $1 floor; the owner raised it to $5 the same day, D57).

**D57. The price floor is $5 (owner decision 2026-11-05).** Revises the $1 floor of D43 and D49.
- *The change:* in `config/finviz_rules.yaml` the mandatory filter `sh_price_o5` (Price Over $5) replaces
  `sh_price_o1`, and the row bound on the last close is `prev_close >= 5`; `config/mandate.yaml` says "a share price
  over $5 (also at the last close)". The prompts still name "a price under $1" among the red flags. It cannot occur
  inside the universe, and leaving them unchanged avoids new prompt versions.
- *Cohort:* the mandate and the screen rules are what the agents see, so this starts a new cohort, key
  `fe14bfd982c713cb`. It replaces `78a0443ad95724e5`, which no production run used, and the first scheduled run
  (2026-11-05, 15:05 Istanbul) opens it.
- *The Lab follows the firm:* `lab study` reads the floor from the last-close bound of the rules file (`--min-price`
  sets another one). Reports are named `study-<date>-floor<price>.md`.
- *Base rates at $5 (2026-11-05,* `data/reports/lab/study-2026-11-05-floor5.md`*):*
  - **Primary rule, mean net per trade:** gainers on 3 × volume −0.51 % (4,405 trades; 95 % interval −1.00 to
    0.00 %); gap-ups −0.86 %; losers −0.86 % (interval −1.38 to −0.36 %); the baseline sample −0.23 % (27,714
    trades; −0.46 to −0.04 %).
  - **Costs:** the assumed cost is about 0.5 % a round trip, so the movers are about flat before costs.
  - **Holdout:** the holdout agrees (gainers −0.65 %).
  - **Smaller universe:** the floor removes a quarter of the universe days and more than half of the movers' events.
- *Reason:* below $5 was the worst bucket (gainers −3.0 % per trade after costs, about −1.4 % before them), with
  about twice the assumed costs. The bar the agents must beat moves from about −2 % to about −0.5 % per trade for
  movers, so whatever they add shows more clearly. The cost: fewer candidates per day.

**D58. The exit rule stays; the firm's base rate is the gap bought at its own open (2026-11-06).**
- *Question:* BKSY, a pick of the first day of cohort `fe14bfd982c713cb`, hit the −10 % stop inside its entry session
  and closed above its entry. Would another exit (a stop checked on closes only, a wider stop, no stop, a shorter or
  longer hold) suit the firm's trade better?
- *The study:* `company lab exits` (`src/company/lab/exit_grid.py`, report `data/reports/lab/exits-<date>-floor<price>.md`).
  - **Setups:** the firm buys a pre-market mover at the open of the same session, so the setups are bought at the
    open of their signal session: `gap_up_open5` and `gap_up_open10` (the open 5 % / 10 % or more over the previous
    close) and `baseline_open`. Their universe and costs use only what was known before that open.
  - **Rules:** a grid of 14 exit rules fixed before the data was read. Each is compared with the primary rule on the
    same trades; the best one before the holdout (2025-07-01) is checked on the holdout.
  - **Audit:** `Rule.stop_on_close` was added to Audit's exits; it is off by default, so production is unchanged.
- *Results (2026-11-06,* `data/reports/lab/exits-2026-11-06-floor5.md`*; 2024-01 to 2026-11; 11,805, 3,089 and
  27,785 trades):*
  - **The firm's trade under its primary rule:** gaps of 5 % or more lose 0.73 % per trade after costs (95 % interval
    −1.20 to −0.31 %; holdout −0.89 %). Gaps of 10 % or more lose 0.67 % (holdout −1.16 %), and the random open loses
    0.26 %. The assumed costs are about 0.5 %, so before costs the gaps lose about 0.2 %.
  - **No rule beats the primary rule on the holdout for the gaps.**
    - The best rule before the holdout (15 % stop, 30 % target, 10 sessions) adds +0.14 % on the holdout for 5 % gaps
      (interval −0.45 to +0.79 %) and −0.05 % for 10 % gaps.
    - The 10 % stop checked on closes, with the 20 % target, adds +0.06 % and +0.42 %. Both intervals include zero.
  - **Gaps fade.** Held without a stop, 10 % gaps lose 1.1 % by the entry session's close, 2.2 % after 5 sessions and
    3.6 % after 10. The 10 % stop cuts that tail. Selling a name that later recovers, as BKSY did, is the price of it.
  - **The random open:** its two 10-session rules beat the primary rule on the holdout (+0.27 % and +0.29 %, intervals
    just above zero). Random small caps drift up a little over longer holds. That is not the firm's trade, and 2 of
    39 holdout comparisons is about what chance gives.
- *Decision:* the primary rule `stop10_target20_5` and the mandate's trade plan stay; no new cohort.
- *Meaning:*
  - **The bar for the agents' picks** is the gap bought at its open: about −0.7 % per trade (−1.2 % on the holdout for
    10 % gaps), rather than the next-day setups of D56 and D57.
  - **Where an edge must come from:** choosing which gaps continue. The exit cannot make the setup pay.
  - **Next:** the earnings gaps alone (from EDGAR 8-K item 2.02 dates), then the agents' replays.

**D59. Earnings gaps hold no edge; the Risk veto does (2026-11-07).**
- *Question:* step 1 of the owner's path (2026-11-07, "follow the path you suggested"): which earnings reactions
  continue, and does anything about them hold up on a later period? Then, from the same SEC filings: would the Risk
  department's veto (D55, shadow mode) have helped the firm's trade?
- *Data:* `company lab filings --go` (live, SEC EDGAR only, 5,405 requests, none refused or failed): 456,545 filings of
  5,345 symbols since 2023-12-01; 163 symbols are not in EDGAR's current ticker list (delisted or renamed).
- *The earnings study* (`company lab earnings`, `src/company/lab/earnings.py`, report
  `data/reports/lab/earnings-2026-11-07-floor5.md`): 42,884 releases (8-K item 2.02), 36,475 with a reaction session;
  13,405 of them in the universe, bought at the reaction session's open under the primary rule, after costs.
  - **Earnings gaps break even at best:** a gap up of 5 % or more −0.06 % per trade (before 2025-07-01 +0.45 %, holdout
    −0.61 %, interval −1.17 to −0.07 %); 10 % or more −0.35 % (holdout −1.08 %); gaps down −0.37 %; every reaction
    −0.24 %.
  - **Gaps without earnings are worse:** gaps up of 5 % or more of US filers away from any release −1.19 % (before
    −1.29 %, holdout −1.09 %, both intervals below zero). The difference to earnings gaps, computed after the report
    and not one of its fixed tests, is +1.73 % before (+0.50 to +3.18 %) and +0.55 % on the holdout (−0.44 to +1.60 %):
    not confirmed.
  - **No condition is confirmed.** One of 26 cells is above zero in both periods (an earnings gap after a 20-session
    rise of 15 % or more: +0.78 % and +0.25 %, holdout interval −1.54 to +1.87 %, 336 trades), about what chance gives.
- *The dilution study* (`company lab dilution`, `src/company/lab/dilution.py`, report
  `data/reports/lab/dilution-2026-11-07-floor5.md`): the Risk department's own rule functions with `config/risk.yaml`
  unchanged, applied at each gap's open to the filings accepted before 09:30 and the reverse splits before that day.
  The test was fixed before the data was read.
  - **The firm's trade by Risk group** (gaps of 5 % or more): veto −2.45 % per trade (1,061 trades; before −2.57 %,
    holdout −2.36 %), warnings only −1.24 % (947), clean −0.48 % (9,811).
  - **The test passes:** vetoed minus clean −2.34 % before (−3.48 to −1.05 %) and −1.64 % on the holdout (−2.68 to
    −0.48 %). The veto removes 8–10 % of the gap trades and raises the average trade by +0.17 % in both periods
    (intervals +0.07 to +0.27 % and +0.05 to +0.27 %).
  - **By flag:** a reverse split within 90 days −3.62 % (198 trades), an 8-K item 3.02 within 30 days −2.98 % (539),
    an offering filed within 10 days −1.97 % (486). An offering form filed 11–30 days before (a warning) does as badly,
    −1.96 % (903); the thresholds stay as they are, because moving them after seeing this would fit the data.
  - **Elsewhere:** 10 % gaps point the same way (−2.70 % and −1.55 %, holdout interval including zero); on random days
    the flags hardly matter (−0.49 % and −0.13 %). The flags mark the gaps that fail.
- *Decision:*
  - **No playbook from the earnings study:** nothing about earnings gaps holds up, so the agents' prompts stay.
  - **The Risk veto goes on** (D60): a vetoed candidate is no longer assessed or picked. It is a new cohort, made in
    its own commit.
- *Meaning:* clean gaps still lose about 0.5 % per trade, so the veto removes the worst names and the agents still
  have to find the gaps that continue. Whether they can is what the live cohort and, with a budget, the replays
  measure.

**D60. The Risk veto is on; a new cohort (2026-11-07).**
- *Why:* the dilution study (D59) confirmed the veto on the firm's trade by a test fixed before the data was read. The
  owner's path (2026-11-07) gives the agents what holds up, as a new cohort.
- *What changes:*
  - **Mode:** `config/risk.yaml` `mode: veto`; the rules and thresholds stay as set in D55.
  - **Order:** step 8 (Risk) runs right after step 6 (the baseline) and before step 4, so the order is
    0 → 1 → 2 → 3 → 6 → 8 → 4 → 5 → report.
  - **Step 4:** it reads the run's `risk.assessed`. A candidate a veto rule matched is recorded `vetoed`, with the
    flags in its note, and gets no analyst call and no page load. The CEO's input holds only assessed candidates, and
    its validator accepts only those, so a vetoed name cannot be picked. Baseline names are only flagged; the random
    group still stands for the screens' rows.
  - **Fail open:** when the Risk step did not finish, nothing is vetoed in that run and the daily report says so. A
    source that does not answer for one ticker leaves that ticker without its flags; it is named in the report.
  - **Cohort key:** in veto mode it includes the mode and every rule of `config/risk.yaml`, so a later change to them
    is a new cohort; shadow mode leaves the key as it was.
  - **The daily report** shows "Risk kontrolü (veto modu)"; a vetoed candidate's status is "risk vetosu".
- *The new cohort:* `210a1b1fd2287d4f`, from the next trading-day run (Monday 2026-11-09). Cohort `fe14bfd982c713cb`
  ends after 2 runs and 7 picks (2026-11-05 and 11-06), which are still measured to their end. The shadow checks of
  those 2 runs would have vetoed no pick (2 non-picked names, UMAC and WEST, for an 8-K item 3.02).
- *Cost:* fewer assessments on days with vetoed candidates, a little less LLM spend. Vetoed names are not measured
  live, because only assessed candidates are; the Lab is the veto's evidence.
- *Not changed:* the prompts, the schemas, the mandate and the CEO's code.

**D61. Insider buying holds no edge for the firm's trade (2026-11-07).**
- *Question:* the owner's next step (2026-11-07, "apply the necessary update and test it"): has the firm's trade done
  well after a company's directors or officers bought its stock, on its own or as a filter on the gaps?
- *Data:* `company lab form4 --go` (live, SEC only; 16 requests with the probe, none refused). These are SEC's
  quarterly Insider Transactions Data Sets for 2023q4 to 2026q3: 12 quarters, filings from 2023-10-01 to 2026-09-29.
  - They hold 37,337 Form 4 filings with a purchase, and 27,426 buys after the module's rules (10b5-1 plans, 10 %
    owners alone and purchases traded over 30 days before the filing are left out).
  - SEC lists 2026q2 and 2026q3 under a new folder (`/files/datastandardsinnovation/`), so the fetch tries both.
- *The study* (`company lab insiders`, `src/company/lab/insiders.py`, report
  `data/reports/lab/insiders-2026-11-07-floor5.md`):
  - **The trade:** bought at the open of the first session after the Form 4's filing date, the firm's trade.
  - **Fixed before the data was read:** the definitions, the setups and the tests.
  - **No insider setup is confirmed:**
    - any buy: −0.14 % per trade (before −0.18 %, holdout −0.10 %, 3,181 trades);
    - buys of $100,000 or more: −0.22 % before, +0.09 % on the holdout;
    - 3 or more buyers in 30 days: −0.26 % before, +0.37 % on the holdout (interval −0.59 to +1.33 %).
    Against a random open they do +0.03 to +0.59 % better, and every interval includes zero.
  - **The gap test fails:** gaps of 5 % or more with a buy in the 30 days before lost 2.31 % per trade before (without
    a buy: 0.44 %) and 0.25 % on the holdout (without: 0.86 %). The sign flips.
  - **No condition of `ins_buy` is above zero in both periods.**
  - **Exploratory, added after the tests were read** (the report's section 6):
    - held 60 sessions, any buy beat a random open by +1.57 % before (+0.04 to +3.16 %) and +1.84 % on the holdout
      (+0.03 to +3.58 %);
    - held 20 sessions, the sign flips (−0.94 % and +1.98 %).
    This is the slow insider effect the literature describes. It was chosen after the fact, and its intervals are too
    narrow for overlapping trades, so it is a lead, not a rule.
- *Decision:*
  - **Nothing changes for the agents:** no new candidate source, no prompt change, and the cohort stays
    `210a1b1fd2287d4f`. The analyst keeps seeing each candidate's latest 10 insider rows from Finviz, as before.
  - **A three-month trade is outside the mandate**, which trades 5 sessions. Whether to test it on its own is the
    owner's call; it would need quarters not yet seen (2026q4 is published in early 2027).
- *Meaning:* of the event studies so far (price and volume, exit rules, earnings, dilution, insider buying), only the
  dilution veto, a signal of what to avoid, held up. A positive edge must come from the agents' reading of the news,
  which the live cohort measures.

**D62. News-driven gaps hold no edge; the agents replayed on gaps they cannot know; the insider lead holds out of
sample (2026-11-07).**
- *Question:* the owner's go of 2026-11-07 ("don't worry about the budget ... if you can verify it against historical
  data, please do"). It asks three things:
  - Do gaps with fresh news, or any kind of news, pay on the firm's trade?
  - Do the firm's own agents pick better than the gaps they choose from, on sessions their models cannot know?
  - Does D61's 60-session insider lead hold on years no test had read?
- *Data* (live; every request logged):
  - **News:** `company lab news --go` (Alpaca's market-data host only; the news path is new in
    `services/prices/alpaca.py` and the architecture test lists it). It fetched 30,088 items of the gap stocks of all
    685 gap sessions of 2024-2026 (997 requests) and 44,646 items for 2020-2024 (1,582 requests), none failed,
    almost all from Benzinga.
  - **An earlier period** in its own database, `data/lab-2020.db` (`--db`), so the studies so far are untouched:
    - `lab fetch --go` brought 4.7 million bars of 2020-01 to 2024-03 (1,136 Alpaca requests);
    - `lab form4 --go --first-quarter 2019q4` added 16 new SEC downloads.
  - **The replay's press releases:** `Edgar.exhibit` fetched one filing's EX-99 (149 releases); the news reader's
    lookup now uses it, unchanged.
- *The catalyst study* (`company lab catalysts`, `src/company/lab/catalysts.py`; groups, kinds and tests fixed before
  the data was read):
  - **Fresh news does not lift the gaps:**
    - gaps with news after the previous close lost 0.01 % per trade before 2025-07-01 and 0.88 % on the holdout;
    - gaps without news in 7 days lost 0.95 % and 0.71 %;
    - fresh minus none: +0.93 % and −0.17 %, not confirmed. On 2020-2023 fresh gaps lost 0.42 %, those without news
      0.18 %.
  - **No kind of news pays:** every kind is below zero on the holdout.
  - **Contract news loses** (seen on 2024-2026 after the tests were read, then tested out of sample). Fresh gaps
    whose news is of the kind `contract` (contracts, awards, orders, partnerships, collaborations, agreements,
    licences) did worse than the other fresh gaps:
    - −2.25 % per trade on 2024-2026 (−3.83 to −0.48 %);
    - −1.80 % on 2020-2023 (−3.28 to −0.31 %), the out-of-sample test passed (D64).
    `deal` lost on 2024-2026 but not on 2020-2023 (+0.90 %): not an avoid rule.
- *The replay* (`company lab replay --go`, `src/company/lab/replay.py`, report `data/reports/lab/replay-2026-11-07.md`;
  the tests were fixed before any call):
  - **The setup:**
    - sessions 2026-07-01 to 2026-10-27, after the models' training data (asked, Fable 5.1 and Opus 5.5 named no
      event of July-October 2026);
    - up to 8 gaps per session in a fixed pseudo-random order, 567 events;
    - the news analyst (prompt v5) and the CEO (prompt v4) with the live models and validators;
    - inputs only from what was known before each open: the bars, Alpaca's headlines, SEC press releases and Form 4
      purchases. There were no fundamentals, ratings or Finviz pages, so the input was thinner than live.
  - **Calls and spend:** 565 assessments (2 failed the quote check) and 79 CEO sessions with 86 picks. They cost
    $91.18 in the replay's own ledger (`data/lab/replay/company.db`), which the production cap does not read. A first
    attempt stopped after 5 calls ($0.86): parallel calls collided on the shared request blob, and `Blobs.put` now
    inserts with ON CONFLICT DO NOTHING.
  - **The results under the primary rule:**
    - the replayed gaps lost 2.68 % per trade (527 trades);
    - the analyst's `up` ratings lost 2.59 % (+0.08 % against all gaps);
    - the CEO's picks lost 2.06 % (78 trades), +0.62 % against all gaps (−1.49 to +2.72 %);
    - neither test passes. Only one rating was up with confidence 4-5, and a test now needs 30 trades on 10 sessions.
  - **Exploratory** (chosen after the tests): held 5 sessions without stop or target, the CEO's picks lost 1.01 %
    against all gaps' 5.33 %, +4.33 % (+1.41 to +7.29 %), and the analyst's `up` +2.97 %. The agents avoid many of
    the gaps that crash. The 10 % stop cuts those crashes for every gap, so under the firm's rule the advantage is
    gone, and the picks still lose.
  - **By kind of news:** the analyst rated 72 % of earnings gaps and 81 % of analyst-action gaps up, kinds that lose
    on average, and 5 of 13 contract gaps.
- *The insider lead out of sample* (`company lab insiders --db lab-2020.db`; D61's section 6 rule; the month-resampled
  interval was added before the data was read). On 2020-2023, held 60 sessions, against a random open of the same
  universe:
  - any buy: +3.01 % (months resampled: +0.14 to +5.45 %);
  - $100,000 or more: +3.33 % (+0.06 to +6.54 %);
  - 3 or more buyers in 30 days: +6.81 % (+0.91 to +11.90 %).
  By year the edge was +0.8, −0.2, +3.0, +3.1, +1.1, +1.5, +2.6 % (2020-2026): positive in six of seven years. The
  return itself follows the market: in 2021 the buys lost 3.1 % while random opens lost 2.9 %. At 5 and 20 sessions
  there is nothing, as on 2024-2026.
- *Decision:*
  - **No playbook from the news study;** the contract veto goes into the Risk rules (D64).
  - **The agents stay as they are and are measured live.** The replay found no edge in their picks under the firm's
    rule, and a hint that they avoid crashes.
  - **The insider book is built (D63),** a code-only paper book; nothing is traded.

**D63. The insider book: paper positions in insider buys, held 60 sessions (2026-11-07).**
- *Why:* the only signal with a positive edge in two independent periods (D61, D62). It is a relative edge of about
  1.5-3 % per 60 sessions over a random small cap, not the firm's 5-session catalyst trade. The firm records and
  measures; it does not trade.
- *What:*
  - **Step 9** (Research, code only), triggered by step 1 so that the screener does not gate it:
    - one Finviz page load of the latest insider buys (`/insidertrading?tc=1`, `FinvizGateway.insider_buys`, a
      library call, not an agent's tool). A live probe on 2026-11-07 parsed 200 buys filed 11-03 to 11-06;
    - the open-market purchases by directors or officers (`core/insider_book.py` `is_insider`) filed since the
      previous session's date, traded at most 30 days before filing;
    - in the Lab's pre-open universe: the firm's $5 floor, a 200,000 20-session average volume and at most $100
      million a day, from Alpaca's bars;
    - each becomes a position entered at the session's open, one per ticker, with a 5-session cooldown;
    - without Alpaca keys the step is skipped; `ask` and rehearsals do not run it.
  - **Step 2** (Audit, `departments/audit/insider_book.py`) measures the positions as the Lab did:
    - the entry open and the close 60 sessions later;
    - splits on the entry basis, and a delisted name at its last close;
    - the Audit's assumed round-trip cost.
    A failure there is logged and noted; it never stops the measurement of the firm's picks.
  - **Storage and report:** schema 7, table `insider_signals` (created after a backup); the daily report's section
    "İçeriden alım defteri"; `config/insider_book.yaml` (`enabled: false` turns it off).
- *Not in the cohort key:* no agent sees it. The Lab's 10b5-1 exclusion is not applied, because Finviz's page does not
  show the flag (about 5 % of the Lab's purchase filings).
- *The yardstick:* the Lab's 60-session numbers. The weekly scorecard does not show the book yet.

**D64. The Risk department vetoes candidates with fresh contract news; a new cohort (2026-11-07).**
- *Evidence:* D62. Fresh gaps of the kind `contract` lost 2.25 % per trade more than the other fresh gaps on 2024-2026
  and 1.80 % more out of sample on 2020-2023, both intervals below zero. The analyst rated 5 of 13 such gaps up in the
  replay.
- *What:*
  - `config/risk.yaml` `headlines: {veto_kinds: [contract]}`;
  - step 8 reads the candidates' Alpaca news since the previous session's close (one request);
  - the kind comes from the Lab's fixed patterns, now in `departments/risk/headlines.py`, shared with
    `lab/catalysts.py`;
  - a contract kind is a veto flag `contract_news`.
- *Cohort:* the rule is part of the cohort key: **`78b34c716db21b1c`**, from Monday 2026-11-09's run. It replaces
  `210a1b1fd2287d4f`, which had no run. Unset, the key leaves the field out, so the earlier keys are unchanged.

**D65. Short-term strategies on 2020-2026: none passes (2026-11-07).**
- *Question:* the owner's brief of 2026-11-07: trades of one day to a week, a system that makes money, tested on
  history first; strategy and technology open.
- *The test* (`company lab swing`, `src/company/lab/swing.py`; setups, rules, costs and the pass test fixed in its
  docstring before the data was read). Small caps are the Lab's universe with the $5 floor; 2020-2023 from
  `data/lab-2020.db`, 2024 onwards from `data/lab.db`:
  - **fade (short):** a small cap that opens 10 % or more above its previous close, sold short at that open;
    primary rule: a 20 % buy stop, else bought back at the close 5 sessions later; a borrow of 20 % a year;
  - **pullback (long):** a small cap above its 100-session average with a 2-session RSI below 10, bought at the next
    open; primary rule: sold at the first close above its 5-session average, at most 5 sessions;
  - **etf_dip (long):** the same signal on SPY, QQQ and IWM above their 200-session average, at most 10 sessions;
  - **the pass test:** the mean net return per trade above 0 with the lower end of its 95 % interval above 0, both on
    2020-2023 and on 2024 onwards; the holdout's mean above 0; 5 of the 7 years above 0.
- *Data* (live, Alpaca only, `company lab swing-data --go`, 3 requests): today's asset list with its lending flags
  (5,337 symbols easy to borrow) and the three ETFs' daily bars since 2019, in `data/lab.db`.
- *Results* (`data/reports/lab/swing-2026-11-07-floor5.md`):
  - **fade:** −0.20 % per trade on 2020-2023 and −0.36 % on 2024 onwards, 2 of 7 years above 0. Before costs the gaps
    fade by 0.5 to 1.6 %; the costs (about 0.5 %), the borrow and the stop take it. In the names Alpaca lends today
    the fade loses 0.90 % and 1.41 %: the gaps that fall most are the ones that cannot be borrowed.
  - **pullback:** −0.15 % and −0.21 %, 1 of 7 years above 0; before costs +0.31 % and +0.25 %, against 0.45 % of
    costs.
  - **etf_dip:** +0.02 % on 2020-2023 (80 trades) and +0.42 % on 2024 onwards (+0.11 to +0.69 %), 5 of 7 years above
    0: not passed (the first period). The assumed cost (0.26 %) is far above an ETF's real spread; before costs
    +0.28 % and +0.68 %.
- *Decision:* no short-term strategy from daily price patterns; the daily run is unchanged. Not yet tested: intraday
  data (minute bars) of the gaps' first hours, the one short-term area daily bars cannot show.

**D66. The trading idea is shelved after an independent audit; the software stays (2026-12-01).**
- *Why:* on 2026-11-30 the owner asked for an independent audit of the whole project and of the conclusion that it
  does not make money. The audit was read-only. It rebuilt the Lab's event-study engine without the project's code
  and got the same numbers: 11,805 gaps of 5 % at −0.73 % per trade (−0.19 % before costs), 3,089 gaps of 10 % at
  −0.67 %, the random open at −0.26 %, the Risk veto (D59), the contract-news result (D62), the replay (D62) and the
  short-term strategies (D65). Lab closes match Finviz's closes (74 of 77 within 0.05 %).
- *Corrections to the record:*
  - **The insider lead (D61-D63) is not a confirmed signal.** The Lab compared insider buys with a random open drawn
    evenly over the whole period. Insiders buy after the market falls (485 buys in March 2020, when the whole
    universe rose 23 % in the next 60 sessions), so most of the lead is the date, not the stock. Against the average
    universe stock of the same days the 60-session lead is +0.5 % (−0.7 to +1.7 %) on 2020-2023 and +0.9 % (−0.2 to
    +2.0 %) on 2024-2026, with negative medians. `lab/insiders.py` (`long_hold_section`) still makes the pooled
    comparison.
  - **The agents' picks are an average stock.** In the replay the picks lost 2.06 % per trade under the primary
    rule; against the average universe stock of the same day they are −0.1 % at 5 sessions (−2.5 to +2.8 %). Among
    names a broker can lend, `up` and `unclear` ratings did the same (−1.5 %).
  - **The 10 % stop was tested on all gaps (D58), not on the picks.** On the 90 measured picks (78 replayed, 12
    live) it costs about 1.8 % per trade (+0.1 to +3.7 %).
  - **The one skill found is recognising a bad stock:** the 43 `down` ratings of the replay fell 26 % in 5 sessions;
    only 6 of them were easy to borrow. The Risk veto holds too (vetoed gaps 1.5 % below clean gaps of the same
    day).
  - **The entry ignores what the agents wrote.** The decision is made at about 07:10 New York and the trade is
    entered at the 09:30 open whatever happens between; the CEO's `invalidation` text is never checked.
  - **The live evidence is small.** The LLM steps ran on 3 of the 15 trading days after 2026-11-09, because the
    Anthropic credit was empty (the replay's $91.18 sits in its own ledger, outside the monthly cap); 12 picks were
    measured.
- *Defects found and not fixed:*
  - `services/news/extract.py` (`trim_boilerplate`) drops the financial tables of a long release after an "About" or
    "Forward-looking statements" heading (12 of 45 long releases lost 40 % or more of their text).
  - A class-share symbol ("BRK-A") makes Alpaca reject a batch of 50 symbols; step 9 then records what is left and
    reports `done` (2026-11-17: 1 position instead of about 15). The price capture has the same path.
  - `services/news/select.py`: a headline published after the run's start is never read in full (not triggered yet).
  - The tests pin the trade's mechanics; they do not pin the bootstrap intervals, the pass and confirm verdicts, the
    holdout boundary or the weekly scorecard's comparison (a reviewer planted 74 bugs; the tests caught 38). No real
    bug was found behind those gaps.
- *Decision (owner, 2026-12-01):* the trading idea (catalyst small caps bought at the open and held a few sessions)
  is shelved. The scheduled task `catalyst-capital company run-daily` is disabled, not deleted; no cohort runs and
  the insider book records nothing more. The repository stays public as a finished experiment: the Finviz gateway
  and its MCP server, the agent pipeline, the measurement code and the Lab. A stock-information product was
  considered and not started: it would need licensed data and paying users, and neither is tested.
