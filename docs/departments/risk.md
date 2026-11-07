# Risk department

Risk is independent and code only (decisions D55, D59, D60). It checks every candidate and every random-baseline
ticker for the events that most often end a small-cap move: new shares for sale, a delisting notice, a recent reverse
split and thin trading. Code: `src/company/departments/risk/`. Settings: `config/risk.yaml`.

| Step | Trigger → output | What happens |
|---|---|---|
| 8 Risk check (veto) | `candidates.proposed` → `risk.assessed` | Flags per ticker from SEC filings, Alpaca's reverse splits and Alpaca's dollar volume |

Step 8 runs after step 6 (the baseline) and before step 4 (the assessments). In veto mode (D60) step 4 does not
assess a candidate a veto rule matched, so the CEO never sees or picks it.

## Flags

| Code | Source | Veto (would remove the name) | Warning |
|---|---|---|---|
| `offering` | SEC: S-1, F-1, S-3, F-3 (and amendments, ASR), 424B1–5, 424B7 | S-1, F-1 or a 424B prospectus filed in the last 10 days | any of the forms in the last 30 days (a shelf S-3 alone) |
| `unregistered_sale` | SEC: 8-K item 3.02 (private placement, convertible, warrants) | filed in the last 30 days | — |
| `delisting_notice` | SEC: 8-K item 3.01 | — | filed in the last 90 days |
| `reverse_split` | Alpaca corporate actions | ex-date in the last 90 days or announced | ex-date in the last 365 days |
| `thin_liquidity` | Alpaca daily bars: average close × volume of the last 20 sessions | below $300,000 | below $1,000,000 |
| `contract_news` | Alpaca news since the previous session's close, its kind by the Lab's fixed patterns (D64) | the fresh news is of the kind `contract` | — |

The thresholds are rules of thumb for US small caps, set before any data was read (D55). The Lab tested them on
2024–2026 (D59, `company lab dilution`, `docs/lab.md`): gaps of 5 % or more that a veto rule matched lost 2.45 % per
trade after costs, clean gaps 0.48 %, in both periods; the veto raises the average gap trade by about 0.17 %.

The headline rule (D64, `headlines.py`) applies the Lab's patterns. A gap's fresh news is of the first kind that
matches, in the order offering, deal, FDA or clinical, earnings, analyst, contract, so a release with results and an
agreement is earnings, not contract. Contract news lost 2.25 % per trade more than the other fresh gaps on 2024-2026
and 1.80 % more on 2020-2023, out of sample (D62). `headlines.veto_kinds` in `config/risk.yaml` names the vetoed
kinds; without it the rule is off and the cohort key leaves it out.

## Veto mode (D60) and shadow mode

- **`mode: veto`** (since 2026-11-07):
  - the flags go to the board (`risk.assessed`: one `RiskCheck` per ticker with its flags, `would_veto`, the sources
    that answered and the ones that did not);
  - step 4 reads that message and records a vetoed candidate as `vetoed`, with no analyst call, so the CEO's input
    and validator never hold it;
  - baseline names are only flagged;
  - the mode and the rules are in the cohort key, so changing them is a new cohort (D35);
  - the daily report's section is "Risk kontrolü (veto modu)".
- **`mode: shadow`:** the same checks with nothing removed (the report says "gölge mod").
- **When the step does not finish** (an error, no source), nothing is vetoed in that run and the report says so. A
  source that does not answer for one ticker leaves that ticker without its flags; the report names it.
- **Measurement:** vetoed candidates are not assessed, so they are not measured live. The Lab is the veto's evidence.

## Data and requests

- SEC: the company's recent-filings list (`Edgar.filings` in `services/news/edgar.py`), one request per ticker plus the
  ticker map once a day, through the news reader's EDGAR client (the contact email in `.env`; one SEC refusal stops
  both for the run). Logged in `logs/web_requests.log`.
- Alpaca: one corporate-actions request (reverse splits) and one daily-bars request for all tickers.
- A source that does not answer is named per ticker (`missing`) and in the report; a missing source never counts as
  "no risk". Without the SEC contact and the Alpaca keys the step is `skipped`.

Tests: `tests/risk/`.
