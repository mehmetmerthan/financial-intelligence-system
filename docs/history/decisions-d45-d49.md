# Decisions D45-D49 in full (archived 2026-11-04)

> The text of D45-D49 (and the D32 widening) as recorded in `docs/decisions/0002-foundation-decisions.md`
> until 2026-11-04, with every parameter, survey finding and pipeline version. The decision log now holds a
> short form of each. Links in it are relative to `docs/decisions/`.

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
