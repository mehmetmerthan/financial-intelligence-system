# Research department

Research finds and judges candidates. In v0 it has two agents: the **screener specialist** (discovery desk) and the
**news analyst** (specialist pool), and one code-only step, the insider book's scan (D63). Code:
`src/company/departments/research/`. Spec: [v0 §5.1–5.2](../versions/v0.md).

| Step | Trigger → output | What happens |
|---|---|---|
| 3 Screen | `outcomes.measured` → `candidates.proposed` | The screener specialist builds and runs 1–3 screens with the screener toolset, then proposes up to `max_candidates` tickers with a one-sentence reason each |
| 4 Assess | `candidates.proposed` → `assessment.completed` (one per candidate), then `assessments.completed` | Code prepares each candidate's data; the news analyst writes one fixed-format assessment |
| 9 Scan insiders (D63) | `prices.captured` → `insiders.scanned` | Code only: one Finviz page of the latest insider buys; the new buys of directors and officers in the Lab's universe become the insider book's paper positions (`insider_scan.py`) |

**Rule:** research never imports another department ([0002 D19](../decisions/0002-foundation-decisions.md)); it reads
and publishes typed messages on the board. Its messages and the domain rows behind them are written in one
transaction.

## Agents

| Agent | Config | Prompt | Profile | Output |
|---|---|---|---|---|
| Screener specialist | `agents/screener_specialist.yaml` | `prompts/research/screener_specialist.v3.md` (v2 in cohort c1; v3 fills the list from usable rows, D49) | `strong` (Opus 5.5, effort medium) | `CandidateList` |
| News analyst | `agents/news_analyst.yaml` | `prompts/research/news_analyst.v5.md` (v3 in cohort c1; v4 with the full texts, D46; v5: the trade plan's open entry, D51) | `deep` (Fable 5.1, effort high) | `Assessment` |

Output contracts live in `src/company/core/contracts.py` (every field required). Validators in `schemas.py`: the
hard rules are exact (count, tickers, screen references); word and item limits are nominal and rejected only above
1.5 × the nominal value (`src/company/core/limits.py`).

## Step 3: screens and candidates

- **Input:** the mandate and the stock screener tree, both in the stable, cached system prompt. No summary of
  earlier screens' performance in v0 ([D34](../decisions/0002-foundation-decisions.md)). What the firm looks for is in the mandate, never in the prompt
  ([D42](../decisions/0002-foundation-decisions.md)).
- **Universe:** the gateway applies it to every screen: mandatory filters plus the market-cap floor
  (`config/finviz_rules.yaml`, [D43](../decisions/0002-foundation-decisions.md)). The specialist never sets those filters; another option of one of them is
  refused. The prompt names the catalyst screens that work before the open (earnings since yesterday's close, major
  news, upgrades, insider buying, unusual pre-market movers) as concepts; the specialist finds the codes with its tools.
- **Tools** (`tools.py`): `list_filters`, `describe_filter`, `find_option`, `list_signals`, `list_columns`,
  `build_screen`, `run_screen`, `run_preset_screen`, all through `FinvizGateway.call()`.
- **Limits** (`config/company.yaml`): 3 screens per attempt, 2 pages each, 15 columns per custom screen, the run's
  Finviz page-load cap; a call beyond a limit gets an error result and is not made.
- **Error policy:** a `ValidationError` goes back to the model with `problem` and `suggestions`; a `FetchError` once,
  then the step fails; a `ParseError`, a block or the daily cap stops the step at once.
- **Every executed screen is stored** (`screens`) with its filters, rows and caller key
  (`research.screen:<run>:<attempt>:<n>`, the link to the gateway's screen log), and with Finviz's total, the rows
  loaded, the rows dropped by the row bound (incl. those without a value) and the rows left; the daily report shows
  these counts. The accepted attempt's screens are the random-baseline universe. Presets that contradict the screen
  rules are not offered to the specialist.
- **Budget:** the screener's step budget is the money left after one CEO call and three analyst calls (worst case).
  When the next turn would not fit, or at the tool-step limit (12), one final turn asks for the answer without tools.
- **Times:** no call starts after `analyst_cutoff` (09:00 New York); calls end by `decision_cutoff`.

## Step 4: assessments

- **Inputs prepared by code** ([D33](../decisions/0002-foundation-decisions.md)): `get_quote`, `get_news` (20),
  `get_analyst_ratings` (10), `get_insider` (10) — one shared page load. Page URLs and news links are removed (agents
  never browse, D16). Plus the memory brief: the firm's earlier assessments and picks of this ticker and their
  outcomes as measured at decision time (D34).
- **The exact input is stored** with the assessment (`assessments.input_blob`) and the complete rendered request with
  the call (`llm_calls.request_blobs`), so it can be replayed with another model (D38).
- **Per candidate:** `assessed`, `failed` (data error, invalid output after one repair), `refused`, `truncated`,
  `late` (after the cutoff), `budget_skipped` or `vetoed` (D60: the Risk step, run just before, matched a veto rule;
  no analyst call and no page load, so the CEO never sees it). A failure never stops the other candidates; after a
  cutoff or the budget limit no new candidate starts. A rerun never assesses a candidate twice.
- **Budget:** the CEO's worst case is held back, so the analysts cannot use up the CEO's share.
- **What the analyst judges (v3):** whether the market has priced the news correctly: the required `pricing_case`
  is `under_reaction`, `over_reaction`, `fully_priced` or `no_catalyst` (no identifiable news), explained in one line
  of the summary, because the firm enters at the next session's close; recent news means
  the last 7 calendar days; confidence has fixed anchors (1 = no edge … 5 = strong, well-supported view). It states
  only facts from a headline title, the `why_moving` line or a data field.
- **Evidence (exact rule):** every evidence item quotes a headline title or the `why_moving` line of the input with
  its date (case and whitespace aside); otherwise the output is invalid and gets the one repair. With the full texts
  (v4, D46) an item may also cite an article (`article`, e.g. `A1`) with a short `quote`: the item must then use that
  article's headline and date, and the quote must appear in the stored text (typographic quote marks, dashes, spacing
  and case aside; a changed or shortened passage fails).

## Step 4 with full news texts (decisions D45 and D46; from the cohort after c1)

- **The news reader** (`src/company/services/news/`, `config/news.yaml`) runs per candidate after its quote page loads
  (`get_news` now loads every headline on the page). It reads the full text of every headline dated within the 7 days
  before the run and of the catalyst story behind `why_moving`, one text per event (headlines reporting the same
  event are grouped; the company's own press release is preferred); order: the catalyst story, press releases, other
  news, newest first. Finviz-hosted copies come through `FinvizGateway.news_article()` (counted Finviz loads with a
  budget of their own and a reserve for the quote pages still to load; the first block stops them for the day without
  stopping the run); every other page is opened in a real browser (undetected-chromedriver). No site is skipped in
  advance (owner decision 2026-10-16): every link is tried once; a bot check, a subscription wall or a login wall is
  recorded with its site and the next source tried: the other headlines of the event, the issuing wire's site search
  (off until verified), the SEC 8-K exhibit (with the contact email in `.env`; only when it is the headline's own
  release: filed within one business day and its title matching the headline). A page that shows a clear wall
  phrase is not used even when a teaser above the wall is long enough. robots.txt is not read. A site that shows a
  bot check or refuses the connection (Chrome's own error page counts as a connection error) is skipped for the rest
  of the run: its other links are recorded as `site_stopped` with the reason and go straight to their fallbacks; the
  next run tries the site again (owner decisions 2026-10-16). A bot check is only a challenge page, a 401 / 403 / 429
  status or a short page with a protection vendor's script or tag (ordinary pages carry those scripts too); wall
  phrases are checked first. `browser.mode`: `headless` (without its giveaways: no "HeadlessChrome" in the User-Agent
  or client hints, a real screen size; the daily mode, owner decision 2026-10-17) or `visible` (a window on the
  desktop at run time). A page read in the browser counts as a full article only from 1,400 characters
  (`extraction.min_article_chars`); a shorter one is too short and the fallbacks are tried (Finviz-hosted copies and
  SEC exhibits keep 400).
- **Limits** (agent `input_limits`, part of the cohort key): `news_texts` 6, `news_text_chars` 12,000 (after
  boilerplate removal), `news_total_chars` 48,000 per candidate. Operational limits (`config/news.yaml` `limits`): 10
  page opens and 120 s per candidate; nothing is opened after `analyst_cutoff` − 15 min.
- **What the analyst receives:** `articles` (id, headline, date, source, site, role, text, what was removed, whether it
  was cut) and, on every fresh headline, `full_text`: "read in full: A1", "same event as A1", "not read: over the limit
  (reason)", "no text found (reason)" or "skipped: AP earnings snapshot (short automated summary)" (never opened,
  owner 2026-10-27). Older headlines stay a plain list up to the `get_news` limit (20).
- **Stored before the analyst call** (and reused when a resumed run reaches the candidate again): `news_items` (every
  listed headline's outcome and each source tried, with its time) and `news_articles` (each text with its source URL).
  `assessments.completed` carries the run's coverage (fresh headlines, events, texts read, sources, failures by
  reason, page opens, Finviz loads, EDGAR requests, reading time).
- **Data quality (D40):** cells the gateway kept as raw text reach the analyst as `parse_warnings`; a page without a
  news table is "no news". When more than half of the run's quote pages (and at least 3) have no news table, the
  step fails as a probable Finviz layout change and no further candidate is assessed. `assessments.completed`
  carries the counts.

## Tables written

`screens`, `candidates`, `assessments`, `blobs` (input snapshots), `llm_calls` (through the LLM gateway); with the
news reader `news_items` and `news_articles`.

## Tests

`tests/departments/test_research_executive.py`, `tests/departments/test_validators.py`,
`tests/departments/test_agent_configs.py`, `tests/departments/test_memory.py`,
`tests/departments/test_news_in_research.py`; the news reader in `tests/news/` (selection, extraction, browser, EDGAR,
reader) and `tests/finviz/test_news_article.py`.

## Step 9: the insider book's scan (D63)

`insider_scan.py`, code only; no agent sees it. It runs before the screens, triggered by step 1, so a screener failure
does not stop it. The steps:
- one Finviz page load of the latest insider buys (`/insidertrading?tc=1`, 200 rows, `FinvizGateway.insider_buys`);
- keep the rows with transaction `Buy` by a director or an officer (`core/insider_book.py`; a pure 10 % owner is left
  out), filed on or after the previous session's date and before the target session, traded at most 30 days before
  filing;
- check the Lab's pre-open universe from Alpaca's bars: the firm's $5 floor, a 200,000 20-session average volume and
  at most $100 million average dollar volume;
- record one paper position per ticker in `insider_signals`, entered at the target session's open; a ticker with a
  position in the last 5 sessions gets none.

The Audit measures the positions (step 2, 60 sessions). Without Alpaca keys the step is skipped; `ask` and rehearsals
do not run it. `config/insider_book.yaml` `enabled: false` turns it off.
