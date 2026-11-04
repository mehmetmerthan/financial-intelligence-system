# Schedule the daily run

`company run-daily` runs once per trading day before the US open (docs/versions/v0.md §4). On Windows, Task Scheduler
starts it every day at **15:05 Istanbul**. That is 08:05 New York in US summer time and 07:05 New York in US winter
time (from 2026-11-01); the start window 07:00–09:15 New York covers both, so the task never needs changing.

## Before the first scheduled run (once)

**Create the scheduled task only with the owner's standing go for the scheduled runs** (given on 2026-11-04, D52; the
task exists since then): the task runs every trading morning without asking, so the monthly cap
(`budget.monthly_cap_usd` in `config/llm.yaml`, $100) is what bounds its spend.

1. The package is installed in the project's virtual environment: `.venv\Scripts\python -m pip install -e ".[test]"`.
2. `.env` in the project folder holds `ANTHROPIC_API_KEY`, `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY` (Alpaca's
   bars give the trade outcomes, the primary measure) and `SEC_CONTACT_EMAIL` (never committed; `setup-env.md`).
3. `company status` shows this month's spend against the cap, Alpaca configured and the SEC fallback on.
4. Optional, each with its own go: a rehearsal of the current prompts (`company rehearsal --go`) or a dry run on a
   trading morning (`.venv\Scripts\company.exe run-daily --dry-run --force --go`: fake LLM, live Finviz and news
   pages, separate database `data\dryrun.db`, report in `data\reports\dryrun\`).

## With the full news texts and Alpaca (the next cohort, branch of 2026-10-16)

- **Chrome must be installed** (Google Chrome; 155 was installed on 2026-10-16). The news reader starts it in the
  mode `browser.mode` in `config/news.yaml` sets (`headless` by default; `visible` opens a Chrome window, so the
  computer must then be logged in, unlocked and awake during the run and the task set to "Run only when user is logged
  on"), once per run (up to 3 tries, each failure in the logs), with a fresh temporary profile and a ChromeDriver of
  the installed Chrome's major version, fetched once and kept in `%LOCALAPPDATA%\company-news\chromedriver`. The
  run's preflight reads the version of `chrome.exe` itself and fetches the driver of a new major (a Chrome that updated
  itself overnight), before any news page; if that fails, the run notes say why and the run continues without browser
  pages (Finviz-hosted copies are still read; exit code 1). Without Chrome
  the run still completes, every news page is recorded as "browser unavailable" and the report's "Sorunlar" names it
  (exit code 1).
- **The run takes longer:** reading adds a few seconds per page, at most 120 s per candidate, and nothing is opened
  after 08:45 New York (`analyst_cutoff` − 15 min). The 15:05 Istanbul start leaves well over an hour. The latest
  start for a full day is 08:20 New York (15:20 Istanbul until 31 October, 16:20 from 2 November): a 15-candidate
  day took about 14 minutes in rehearsal 20261027-8d59b2 and needs about 21 on a slow day (docs/status.md §3).
- **Alpaca keys** (opens, ranges, volumes and missing closes; without them there are no trade outcomes, the primary
  measure): `docs/how-to/setup-env.md`.
- **SEC EDGAR fallback** (optional): put your contact email in `.env` as `SEC_CONTACT_EMAIL=...` (never in git;
  `config/news.yaml` `sec.contact_email_env` names the variable); EDGAR requires it in the User-Agent. Without it
  this fallback is off; `company status` shows whether it is on.
- Every request that is not a Finviz load (news pages, EDGAR, Alpaca) is logged in
  `logs\web_requests.log`.

## Create the task

Open Task Scheduler → **Create Task…** (not "Basic Task", which hides the settings below):

| Tab | Setting |
|---|---|
| General | Name `catalyst-capital company run-daily`; "Run only when user is logged on" (or "whether user is logged on or not" with your password) |
| Triggers | New → Daily, start 15:05, recur every 1 day |
| Actions | New → Start a program. Program (with the quotes; the path has a space): `"C:\Projects\Finance\finance company\.venv\Scripts\company.exe"`. Arguments: `run-daily --go`. Start in (without quotes): `C:\Projects\Finance\finance company` |
| Settings | "If the task is already running, then the following rule applies": **Do not start a new instance**. "Stop the task if it runs longer than": 3 hours. "Run task as soon as possible after a scheduled start is missed": on (a late start inside the window still runs the day; after 09:30 New York it only captures prices and measures) |
| Conditions | Power: "Start the task only if the computer is on AC power" **off** (a laptop on battery still runs) |

The task was created on 2026-11-04 (D52) with the same settings from PowerShell:

```
$root = 'C:\Projects\Finance\finance company'
$action = New-ScheduledTaskAction -Execute ('"' + "$root\.venv\Scripts\company.exe" + '"') -Argument 'run-daily --go' -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Daily -At '15:05'
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 3) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName 'catalyst-capital company run-daily' -Action $action -Trigger $trigger -Settings $settings -Principal $principal
```

It runs only while the owner is logged on; a console window shows the run (closing it stops the run). Remove it with
`Unregister-ScheduledTask -TaskName 'catalyst-capital company run-daily'`.

**Never add `--force` or `--calibration` to the scheduled task.** `--force` exists for manual starts outside the
start window; `--calibration` stays available but is unused.

**The task's arguments include `--go`.** Every command that can make live requests (`run-daily`, `measure`,
`rehearsal`) refuses without it, with exit code 2 and nothing done (docs/decisions/0002-foundation-decisions.md
D41). Setting up the task is the owner's go for the scheduled runs; any other live run needs the owner's go for that run.

The command finds the project folder from its own installation, so "Start in" is only a convenience. A second process
is refused anyway (the run lock `data\company.lock`).

## What the exit codes mean

Task Scheduler shows the exit code as "Last Run Result".

| Code | Meaning | What to do |
|---|---|---|
| 0 (0x0) | Done, or not a trading day (then it only measured), or today's run was already done | Read the report |
| 1 (0x1) | Something failed, a step was late, Finviz blocked, the daily fuse tripped, the monthly cap was reached, or the API credit ran out; also every later start on a day whose run is blocked (refused, nothing done) | Read the report's "Sorunlar" section and `logs\company.log`. After a block, do not rerun; the owner decides (known issue (k) in docs/status.md) |
| 2 (0x2) | Refused: `--go` missing from the arguments, outside the start window (07:00–09:15 New York), or another run holds the lock | If `--go` is missing, fix the task's arguments; otherwise nothing, unless it repeats |

Rerunning the same day resumes unfinished steps; finished, failed and late steps are never repeated. A blocked run is
not resumed: `run-daily` refuses it with exit code 1 and leaves it unchanged, while `company measure --go` still saves
the prices (Alpaca at any time, D51; Finviz's Prev Close before 09:30 New York) (known issue (k) in docs/status.md). A start after
09:30 New York (for example after the PC was off) only captures prices and measures.

## Where to look

- `data\reports\daily-YYYY-MM-DD.md` — the Turkish daily report (predictions, candidates, measurements, problems,
  spend and tokens per agent).
- `.venv\Scripts\company.exe status` — last runs, spend (last run, today, last 30 days, since start), open
  measurements, cohort.
- `.venv\Scripts\company.exe report daily [YYYY-MM-DD]` — rewrite a day's report.
- `logs\company.log` — every step and every failure with its traceback.

## Yearly upkeep

Add the next year's NYSE holidays to `config/finviz_market_calendar.yaml` before the year starts. Without them every
run fails (the session arithmetic refuses to guess), and the tests remind you.
