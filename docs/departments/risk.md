# Risk department

Risk is independent and code only (decision D55). It checks every candidate and every random-baseline ticker for the
events that most often end a small-cap move: new shares for sale, a delisting notice, a recent reverse split and thin
trading. Code: `src/company/departments/risk/`. Settings: `config/risk.yaml`.

| Step | Trigger → output | What happens |
|---|---|---|
| 8 Risk check (shadow) | `candidates.proposed` → `risk.assessed` | Flags per ticker from SEC filings, Alpaca's reverse splits and Alpaca's dollar volume |

Step 8 runs after the CEO's decision: in shadow mode nothing it finds reaches the CEO, so it cannot delay or change a
pick.

## Flags

| Code | Source | Veto (would remove the name) | Warning |
|---|---|---|---|
| `offering` | SEC: S-1, F-1, S-3, F-3 (and amendments, ASR), 424B1–5, 424B7 | S-1, F-1 or a 424B prospectus filed in the last 10 days | any of the forms in the last 30 days (a shelf S-3 alone) |
| `unregistered_sale` | SEC: 8-K item 3.02 (private placement, convertible, warrants) | filed in the last 30 days | — |
| `delisting_notice` | SEC: 8-K item 3.01 | — | filed in the last 90 days |
| `reverse_split` | Alpaca corporate actions | ex-date in the last 90 days or announced | ex-date in the last 365 days |
| `thin_liquidity` | Alpaca daily bars: average close × volume of the last 20 sessions | below $300,000 | below $1,000,000 |

The thresholds are rules of thumb for US small caps, not measured values; the measurement below is how they get tested.

## Shadow mode, and how the veto gets switched on

`mode: shadow` (the only mode built): the flags go to the board (`risk.assessed`, one `RiskCheck` per ticker with its
flags, `would_veto`, the sources that answered and the ones that did not) and to the daily report's section "Risk
kontrolü (gölge mod)". Nothing is removed. Candidates and baseline names are measured as trades either way, so the
names a veto would have removed can be compared with the rest. The veto is switched on only when that comparison
shows it helps; it then goes into the CEO's input and validator, which is a new cohort (D35).

## Data and requests

- SEC: the company's recent-filings list (`Edgar.filings` in `services/news/edgar.py`), one request per ticker plus the
  ticker map once a day, through the news reader's EDGAR client (the contact email in `.env`; one SEC refusal stops
  both for the run). Logged in `logs/web_requests.log`.
- Alpaca: one corporate-actions request (reverse splits) and one daily-bars request for all tickers.
- A source that does not answer is named per ticker (`missing`) and in the report; a missing source never counts as
  "no risk". Without the SEC contact and the Alpaca keys the step is `skipped`.

Tests: `tests/risk/`.
