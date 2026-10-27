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

**D36. A daily fuse, no budget-based self-limitation (owner decision 2026-10-09).** Before each LLM call the guard reserves the worst case (estimated input at a fixed, conservative 2.5 characters per token × the higher of the input and cache-write price, plus `max_tokens` × the output price) and settles with the actual usage afterwards. The only cap is a daily fuse against runaway bugs: preflight computes the worst case of a full normal day (`max_candidates` analysts and the CEO with one repair each, plus the screener's tool loop at its step limit) and refuses only if the fuse is below it, so the fuse never cuts a normal run; the calibration run uses the same fuse. There is no monthly or billing-cycle cap. Thinking tokens are billed as output, so the old estimate of $2–3 per run is void: the first live run is a calibration run (`max_candidates` 5, wide `max_tokens`) that measures tokens and latency per agent. Afterwards `max_tokens` keeps truncation near zero and timeouts follow the measured latency; effort stays at the profile default unless replay evidence (D38) shows a better setting. Cost levers are no longer defaults. Reports show the spend instead (run, today, last 30 days, since start). *(Replaces the 2026-10-08 version: daily cap $4, billing-cycle cap $95, levers.)* *(Fuse value: $45, approved by the owner 2026-10-09; raised to $60 by the owner on 2026-10-16 for the system on branch `feat/news-fulltext-alpaca`, because the full news texts (D46) raise the worst-case full day to $43.05. `main` keeps $45 until the switch.)*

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
shell companies, with a market cap of $50M–$2B, a price over $1 and an average volume over 200,000 shares.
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
started on 2026-10-13 (`55154a9d7325192f`).

## Full news texts and Alpaca prices (owner decision 2026-10-16; built on branch `feat/news-fulltext-alpaca`)

**D45. News pages are read with a real browser; the "no evasion" rule is lifted for news reading only.** The step-2
reading test of 2026-10-16 showed that an honest, non-browser client is refused by most sources (Finviz 403 on its own
article page, GlobeNewswire 403 on robots.txt, Business Wire dropped the connection; only PR Newswire answered). The
owner therefore allows a real browser that does not announce itself as automation (undetected-chromedriver driving the
installed Chrome, `src/company/services/news/browser.py`) for reading the article pages behind the headlines. Still
never: solving a CAPTCHA, logging in, paywall tricks (removing a wall, a reader view of a locked article, cookie
resets) or archive copies. A bot check that does not clear by itself, or a subscription or login wall, is recorded and
another free source is tried. Pop-ups are closed only through their own accept or close button, to reach an article that is
on the page. The rule applies to news reading alone: Finviz quote and screener pages keep the gateway's rules (one
request at a time, the circuit breaker, stop and ask the owner at a 403 / 429 / CAPTCHA). robots.txt is not read
(owner decision 2026-10-16; it was first read and respected per site): the reader opens only the article pages behind
the headlines, one at a time. Agents still never browse (D16): code reads the pages and the analyst receives the texts
(D33).
*Browser mode and bot checks (owner decisions 2026-10-16, after the site survey).* The site survey found that the
headless browser announced itself: its User-Agent said `HeadlessChrome` (undetected-chromedriver's own fix did not run)
and it reported an 800x600 screen inside a larger window; 12 of the 14 sites that refused it let the same Chrome in as
a visible window. The setting `browser.mode` is `headless` or `visible` (a window on the desktop at run time; part of
the cohort key). In headless mode the browser removes those giveaways before any page is opened: no "Headless" in the
User-Agent or in its client hints (Sec-CH-UA headers, navigator.userAgentData), a screen at least as large as the
window; it checks that this took and is not used otherwise. This is the D45 browser not announcing itself, not a trick
to pass a challenge: a challenge is still never solved. *Owner decision 2026-10-17: the fixed headless mode is the
daily mode.* In the re-check of 2026-10-16 (23:50-23:58 Istanbul) it got past the protection on 11 of the 14 sites
that had refused the old headless browser, the same as the visible window except for Reuters: Reuters lets only the
visible window in (DataDome's automatic device check cleared after 2.5 s there, while headless stayed at 401), and
Business Wire refuses both modes (403, Akamai), so its releases are reached through their Finviz-hosted copies; WSJ
refused both modes that night and shows a subscription wall anyway. A page counts as a bot check only when it is a
challenge page (a challenge title such as
"Just a moment...", "Attention Required", "Access Denied", "Are you a robot?"), answers 401, 403 or 429, or is a
short page (under 1,000 visible characters) that carries a protection vendor's script or tag; never on such a script
or tag alone, because ordinary pages carry them too (the survey's AP pages had Cloudflare's
`/cdn-cgi/challenge-platform` script, every Dow Jones page has DataDome's tag).

**D46. The news analyst receives the full text of each candidate's recent news (owner decision 2026-10-16).**
- *Which headlines:* every headline dated within the 7 days before the run, plus the catalyst story behind the
  `why_moving` line (matched to its headline by word similarity and time). Older headlines stay a plain headline list.
- *Selection, code only:* headlines that report the same event are grouped (TF-IDF cosine of the headline words with
  the IDF taken from the ticker's own page, a lower bar when two headlines carry the same figure, at most 72 hours
  apart); one text is read per event, preferring the company's own press release (a press-release wire source), then
  the link kind (a wire's own page, a free copy, a Finviz-hosted copy). Events are read in the order catalyst story,
  press releases, other news, newest first. *Owner decision 2026-10-25 (ITG in rehearsal 20261023-39ab74, whose
  results were grouped with the webcast notice of two days before and only the notice was read):* the catalyst
  headline is always read itself, never folded behind another one; a scheduling or conference notice never joins a
  headline with substance; inside an event the catalyst comes first, then the newest press release (other stories by
  link kind, then the newest), never just the oldest. Pipeline version `news-6`.
- *Limits (agent input limits, part of the cohort key; confirmed by the owner 2026-10-16):* at most 6 texts, each at
  most 12,000 characters after the boilerplate (safe harbour, about-the-company, contacts, wire end matter) is removed,
  48,000 characters (about 12,000 tokens) per candidate; the lowest-priority texts are trimmed first and dropped when
  too little would remain.
  Every headline not read in full stays in the list with its reason: same event, over the limit, no text found, or
  skipped (an AP earnings snapshot, owner decision 2026-10-27, D49).
- *Sources and fallbacks:* the headline's link (a Finviz-hosted copy through `FinvizGateway.news_article`, anything else
  in the browser; no site is skipped in advance, see *Walls*), then the other headlines of the same event (for example a
  Yahoo copy), then the issuing wire's own page via its site search (built, off until verified live), then the SEC
  exhibit (EX-99 of an 8-K, with the User-Agent SEC requires, "<name> <email>"; the address is in `.env` as
  `SEC_CONTACT_EMAIL`, the variable `config/news.yaml` `sec.contact_email_env` names, never in git; set by the owner
  2026-10-27; without it the source is off). The exhibit is read without EDGAR's filing wrapper and is a headline's
  text only when it is that release: filed within one business day of the headline and its own title matching the
  headline (owner 2026-10-27, D49). A company
  investor-relations page is not searched (no reliable source for its address). The outcome of every headline is
  stored (`news_items`), every text with its source URL (`news_articles`).
- *Per-run site stop (owner decision 2026-10-16):* a site that shows a bot check or refuses the connection is not
  opened again in that run. Its remaining links are recorded as `site_stopped` with the reason (which site, what it
  showed, for which ticker and when), and those headlines go straight to their fallbacks: the event's other links (a
  Finviz-hosted copy, a Yahoo or other free copy), then the SEC exhibit. The next run tries the site again. Chrome's
  own error page ("This site can't be reached", an `ERR_...` code such as ERR_HTTP2_PROTOCOL_ERROR) is recorded as
  `connection_error`, never read as a page (the live check of 2026-10-16 had recorded Business Wire's refused
  connection as `too_short`).
- *Finviz-hosted article pages are Finviz loads* with a budget of their own (`finviz_articles_per_run`, 30) and a
  reserve for the quote pages still to load, so they can never stop a run; the first 403 / 429 / CAPTCHA on an article
  page stops article pages for the New York day without opening the circuit breaker (`ArticleBlockedError`), and the
  run reports it. `finviz_requests_per_run_cap` is 80 on the branch (owner decision 2026-10-16: quote and screen
  pages need up to about 30, article pages up to 30, plus a margin); `main` keeps 50 until the switch.
- *Evidence:* an evidence item may cite an article (`article`) with a short exact `quote`; code checks that the quote
  appears in the stored text (this closes known issue c). Analyst prompt v4; the CEO is unchanged (v3).
- *Walls (owner decision 2026-10-16, replacing a list of subscription sites that were skipped without opening; the
  wall-phrase rule confirmed by the owner the same day):* every
  link is tried once, with no retry. A page that shows a subscription wall or a login wall is recorded as `paywall` or
  `login_wall` and not used; nothing is done to get past it (D45). The wall is detected in the page's visible text: a
  clear phrase ("subscribe to continue reading", "create a free account to continue") marks the page even when a teaser
  above it is long enough, so a teaser is never given as the full text; a softer phrase ("already a subscriber") only
  when the text is short. Wall phrases are checked before bot markers, so a walled page is a wall even when a
  protection vendor's tag sits on it (WSJ's wall had been recorded as a bot check). Clear phrases include Bloomberg's
  "Subscribe now for unlimited access" and Dow Jones's "Continue reading your article with a ... subscription" (owner
  decision 2026-10-16, after the survey had counted Bloomberg's 609-character teaser as an article), and its newer
  "Get unlimited access ... Claim This Offer" (owner decision 2026-10-17, after the re-check's 453-character teaser).
  *Teaser minimum (owner decision 2026-10-17):* a page read in the browser counts as a full article only from
  `extraction.min_article_chars` (1,400 characters after the boilerplate is removed); a shorter text is recorded as
  too short and the reader goes on to the fallback sources, so a teaser above a wall whose wording is not known is
  never given as the full text. The value lies between the longest teaser seen (1,153 characters: Barron's Advisor,
  above a registration form; then MarketWatch 804, Bloomberg 609 and 453) and the shortest real article (1,667: PR
  Newswire in Part C). Finviz-hosted copies and SEC exhibits are complete texts and keep `min_chars` (400). Every try is
  stored with its site and outcome (`news_items.attempts`), the run's coverage counts the outcomes per site, and the
  weekly report has a table of all tries per site, so the stored runs show which sites are really walled.
- *Time:* no page is opened after `analyst_cutoff` minus 15 minutes, and a candidate's reading stops after 120 s or
  10 page opens.
- *Cohort:* the analyst's prompt version and hash, its output-schema hash and input limits, and a new `news` part (the
  hash of the selection and extraction settings and the pipeline version) change, so this is a new cohort.

**D47. Alpaca is the price source for opens and missing closes; open-based measures next to the close-to-close ones
(owner decision 2026-10-16).** Alpaca's market data (free Basic plan: 200 historical requests per minute, SIP data
older than 15 minutes; keys `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY` in `.env`) gives daily bars. Alpaca's trading API
is not used (a test keeps it out). Finviz's Prev Close stays the primary close. Step 1 stores the open of every
tracked session (source `alpaca.sip.daily_bar`), fills a close Finviz did not capture before the measurement pass
finalises it, and cross-checks the closes both sources have (flag above 0.5 %). A close is lost only if neither source
has it (Alpaca answered without that bar, or 5 more sessions have opened). Final outcomes are never reopened. New
measures (`open_outcomes`), next to the unchanged close-to-close outcomes, which stay the primary measure: entry = the
open of the same entry session; horizon 0 = the day-1 move (open to close); horizon N = from that open to the
close-based exit, so 1 + open-based return = (1 + day-1 move) × (1 + close-to-close return). The same for CEO picks,
candidates, the random baseline and SPY; the daily report and the scorecard show both. Splits: Alpaca's corporate
actions (forward and reverse splits) are stored; a split whose ex-date falls after the entry session and on or before
the exit flags the close-to-close outcome (`split_in_window`, not adjusted, as before) and adjusts the open-based one
(`split_adjusted`). Dividends and other corporate actions are not adjusted (price returns). Alpaca's daily open and
close come from consolidated trades under its own trade-condition rules: close to, but not guaranteed to equal, the
official auction prices (hence the cross-check). Opens for cohort-c1 sessions may be added as extra data; no c1
outcome changes.

**D32 (widened 2026-10-16, with D45-D47).** The network allowlist adds `services/news/browser.py` (the only module
that imports selenium or undetected_chromedriver), `services/news/edgar.py` and `services/prices/alpaca.py`;
`finviz.com` still appears only in `fetcher.py`, and Finviz-hosted article pages go through FinvizGateway. Requests
that are not Finviz loads are logged in `logs/web_requests.log` (no page bodies, no keys).

**D48. Cohort c1 ends; Finviz's new screener page (owner decisions 2026-10-22).** On 2026-10-21 Finviz moved its
screener to `/screener/stocks` (ETFs to `/screener/etf`; the old address answers 302); that day's c1 run stopped at its
Finviz health check (`preflight_failed`; nothing else ran). No run had happened on 19 and 20 October, so c1, which takes
closes only from Finviz's Prev Close, lost the closes of 16 and 19 October.
- *Owner decision:* cohort c1 ends now: no new c1 predictions. `run-daily` and `measure` are not run on `main` until the
  Alpaca backfill has filled c1's missing closes; c1's existing picks, candidates, random group and SPY are then
  measured to completion with Alpaca closes (the source of D47).
- *Owner decision (confirming D46):* the 1,400-character minimum applies only to pages read in the browser;
  Finviz-hosted copies and SEC exhibits keep the 400 floor.
- *The repair (branch, operational; 10 page loads by the owner's go):* the new page draws its table in the browser from
  one JSON block; the gateway reads that block and formats each column as the page shows it
  (`catalog/screener/page_columns.json`, verified on rendered pages of 2026-10-22). 33 of the 130 columns are mapped:
  ids 0-25, 65-67, 81 and 86-88 (the default columns and the price capture's among them). The others, and therefore all
  17 presets (they use Rel Volume, column 64), are refused with a clear error until one wider rendered capture maps
  them (the table draws only the columns that fit on the screen). Tickers the stocks screener does not return (SPY)
  are asked once from the ETF screener. Masking rule `screener.page` (v3): a result row keeps only the columns the page
  shows. *2026-10-23 (owner's go, 2 page loads):* a wide rendered capture mapped 111 of the 113 stock columns, so the
  presets run again; 52W Range (computed by the page) and Candlestick (a number code) stay refused, and the 17
  ETF-only columns are not on the stocks page (docs/finviz/PROGRESS.md).
- *The renamed filter:* Finviz now names `ind_stocksonlyspac` ("Stocks only (ex-Funds & Shell Companies)")
  `industry_stocksexshell` ("Stocks Only (ex-Shell Companies)"). Its own redirect maps the old code to the new one, and
  the stocks screener lists no fund industries any more, so funds stay out. Counts on 2026-10-22 under the other three
  rules: 1,544 with the new filter, 1,562 without an industry filter, 19 shell companies; 1,562 - 19 = 1,543, so the
  filter keeps one stock more than "all stocks minus shell companies" (not identified; two counts agreed on reload). The
  branch's universe uses the new code, and the catalog's Industry filter was rebuilt from the new page (all codes now
  `industry_...`; the fund options are gone). The cohort key changes.
- *Owner decision (2026-10-23):* the filter verdict is accepted: `industry_stocksexshell` replaces `ind_stocksonlyspac`
  in the firm's universe, with the one stock the count does not explain left unexplained.
- *The backfill (carried out 2026-10-22 after the close, `scripts/c1_alpaca_backfill.py`):* every close an open c1
  outcome needs, over its whole window (entry to exit, the ticker and SPY, as a normal daily capture would have stored),
  comes from Alpaca's daily bar (SIP, raw) before c1's own measurement (`main`'s `measure()`) runs; existing values are
  never changed. A copy of `data/company.db` first; the real database only when the copy showed nothing but the
  expected closes and outcomes.

**D49. Deferred fixes for the next cohort, and two owner decisions (2026-10-26).** All on branch
`feat/news-fulltext-alpaca`; they change the cohort key (`e163fe40127eccee` after the SEC fix of 27 October,
`0b35aefd6ce8ca50` after that day's first changes, `690437c526bee0bf` after those of 26 October), which is expected
before the switch.
- *Owner decision:* cohort c1's subjects get no open-based outcomes; open-based measures (D47) start with the next
  cohort (`NO_OPEN_MEASURES` in `departments/audit/measure.py`). c1 keeps its close-to-close outcomes.
- *Owner decision:* when ChromeDriver or Chrome cannot start (or the driver of a new Chrome cannot be fetched), the run
  goes on with Finviz-hosted copies and the other sources, the run notes say why (since 2026-10-26 from the preflight,
  before any news page), and the run does not stop (exit code 1).
- *The candidate rule:* the screener proposed 2 of 6 usable rows on 2026-10-15 and 6 of 40+ in rehearsal
  20261023-39ab74 (limit 8). A usable row is a row of the run's screens whose newest headline (Finviz's News Time,
  a required column on every screen) is from the last 7 days (the reader's fresh window). Target = min(max_candidates,
  usable rows). When the specialist proposes fewer, the code adds the usable rows it did not propose, in screen order
  (screens by number, rows in their sort order), up to the target; each is marked as added by code
  (`candidates.added_by_code`, schema 5) in the review and the report, and the step note states the counts. The
  screener prompt (v3) asks it to fill the list from usable rows and to give a reason, in `left_out`, for every usable
  row it leaves out.
- *The $1 floor on the last close:* the row bound `prev_close >= 1` (MXCT passed on 2026-10-14 with a $0.96 close and
  a pre-market price over $1). `sh_price_o1` stays: Finviz has no lower price option, and without it the screens would
  fill with sub-$1 stocks that the bound then drops; a stock that closed at $1 or more but trades under $1 before the
  open therefore stays out.
- *Evidence rows:* a fully empty evidence row is dropped before the checks, without a paid repair, and noted; the
  validator holds the prompt's limit of 5 rows exactly (it allowed 8).
- *The daily report:* a day without a CEO decision names it, with the reason, in "Sorunlar" (never "Sorun yok").
- *The cohort key* also hashes `docs/finviz/screener-tree.stock.md`, the screener's reference text.
- *Owner decisions (2026-10-26, afternoon):* `sh_price_o1` stays next to the Prev Close >= $1 rule, as proposed; the
  screener specialist is not told that the code fills the candidate list. More than 5 non-empty evidence rows are cut
  to the first 5 with a note in the review and no repair call (instead of a repair).
- *The Yahoo fallback (owner 2026-10-26, after dry run 20261026-65a080: JBLU's catalyst, a Business Wire release,
  stayed unread once the site had shown a bot check):* when an event's own links give no text, the ticker's Yahoo
  Finance news page is opened in the browser, at most once per candidate and within the time and page-open limits;
  the link whose title matches one of the event's headlines (at least 0.6 both ways) is read as the event's text, and
  the try is recorded with its source (`via: yahoo_news`). Events are read catalyst first, then press releases, so
  those get the fallback first. `fallback_order: [event_members, yahoo_news, wire_search, sec_exhibit]`.
- *Grouping across days:* headlines of different calendar days (New York) are one event only when their titles are
  near-identical (cosine >= 0.8, the same story republished); the dry run grouped GPRO's 22 October filter launch
  with its 20 October TIME list item. Pipeline version `news-7`.
- *A broken browser connection (rehearsal 20261026-1d377b):* never fails a step. The page is an error, Chrome restarts
  at the next page (at most 2 restarts a run, then the browser is unavailable with the reason), and a reader failure
  leaves that candidate with its headlines without texts, noted in the run notes; a Finviz block still stops the run.
- *Same text (rehearsal 20261027-8d59b2, DEA):* two texts count as one only when most of both match (the overlap of
  8-word shingles measured on the longer text): DEA's brand-identity release was dropped as "the same as" a one-sentence
  dividend notice whose text was mostly the company's About section, which the release carries too. Pipeline `news-8`.
- *No Yahoo fallback when the failed link was its Yahoo copy* (the AP "Earnings Snapshot" pages rejected as too short):
  the news page would list the same link (about 7.5 s each in the rehearsal, no text). AP snapshots are no longer
  opened at all (below); the rule still holds for any other short Yahoo copy.
- *Retry after a browser restart (owner 2026-10-27; ChromeDriver died on Yahoo pages in rehearsal 20261026-1d377b and
  in the live reading test of 26 October):* a page on which the browser connection broke is opened once more on the
  restarted Chrome, within the restart cap (2 a run), the per-candidate time and page-open limits and the reading
  cutoff; the retry counts as a page open, and a failed retry keeps both reasons.
- *ChromeDriver's own log:* each run's ChromeDriver writes its log (level INFO, appended across restarts) to
  `logs/chromedriver/<run id>.log`, cut to its newest 5 MB after a crash and at the end; the path is a run note,
  which informs and is no problem (not under "Sorunlar", not `completed_with_issues`).
- *AP earnings snapshots are not opened (owner decision 2026-10-27; in the live reading test of that morning all six
  were too short and took about 53 of its 167 s):* a headline from Associated Press (also "Associated Press Finance")
  whose title contains "Earnings Snapshot" stays in the analyst's headline list with the outcome "skipped: AP earnings
  snapshot (short automated summary)", in no event; it uses no page open, no fallback and no reading time. Pipeline
  `news-9`.
- *SEC contact (owner decision 2026-10-27):* the SEC fallback reads its contact address from `.env`
  (`SEC_CONTACT_EMAIL`, in both project roots, never in git; `config/news.yaml` names only the variable,
  `sec.contact_email_env`); `company status` shows whether the fallback is on. It sends the User-Agent SEC requires
  ("<name> <email>") and at most 2 requests a second (SEC allows 10), at most 6 per headline. A refusal (HTTP 403, or
  429 for the rate limit) stops EDGAR for the rest of the run and is noted in the run notes.
- *SEC exhibits (owner go 2026-10-27; in that morning's live check DEA's and KALU's Q3 releases gave no text):*
  EDGAR serves an exhibit inside its SGML filing wrapper (`<DOCUMENT>`, `<TYPE>`, `<FILENAME>`, `<TEXT>`), in which
  the extractor finds nothing; only the document inside `<TEXT>` is kept (`edgar.unwrap`). The match guard
  (`edgar.release_match`): an exhibit is a headline's text only when it is that release. (1) Its filing date is within
  one business day of the headline's date (`sec.max_business_days_apart`; weekdays, a holiday counted as a business
  day, so the window is never wider than SEC's own); filings are looked up only in that window. (2) The release's own
  title matches the headline under the Yahoo fallback's rule and bar: the share of shared words, the smaller of both
  ways, at least 0.6 (`sec.min_title_similarity`, was 0.4 against the whole text). The title is found in the
  exhibit's first text lines, before the dateline or the first paragraph (at most 8, the "Exhibit 99.1" label left
  out); a title split over lines ("EASTERLY GOVERNMENT PROPERTIES" / "REPORTS THIRD QUARTER 2026 RESULTS") is the best
  run of 1-3 consecutive lines. The company's name in EDGAR's ticker list (and the ticker) is left out of both sides,
  since every release of the company carries it: otherwise a line holding only the name would match any short
  headline of the company. Every headline of the event is tried. Otherwise the outcome is `no_match` with the reason
  (the filing date, the title found and its score) and no text. Both rules are in the cohort key; pipeline `news-10`.
- *Crashes in the reports (owner go 2026-10-27; in that morning's live test ChromeDriver died on DEA's Yahoo copy,
  the retry read it, and the stored outcome showed only the success):* a page read on the restarted Chrome keeps the
  crash note next to the success in its stored outcome ("retried after a browser restart (first try: ...)"), so the
  review file shows it. The daily report ("Tarayıcı" line under "Haber kapsamı") and the review file (the run's news
  line) show, for every run, the Chrome starts, the restarts after a crash, the pages retried and the headlines whose
  text was lost to a crash (a fresh headline without text with a broken browser connection among its tries). The
  run's coverage now also sums the AP snapshots skipped (it showed 0). Reports only: the analyst's input and the
  cohort key are unchanged (`e163fe40127eccee`).
