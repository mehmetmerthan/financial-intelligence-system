# Set up `.env` (owner guide)

`.env` in the project folder holds the keys and the contact address the firm needs. It is never committed (it is in
`.gitignore`); the template is `.env.example`. Never paste a key into a chat, a report or a commit message. The
company reads `.env` when it starts; keys are only sent to their own service and are never logged or printed.

```
ANTHROPIC_API_KEY=...
APCA_API_KEY_ID=...
APCA_API_SECRET_KEY=...
SEC_CONTACT_EMAIL=...
```

## Anthropic (required for live runs)

`ANTHROPIC_API_KEY` from the Claude Console (API keys). The models and prices are in `config/llm.yaml`. Dry runs
(`run-daily --dry-run`) use the fake LLM and need no key.

## Alpaca market data (opens, missing closes, cross-check; D47)

Only Alpaca's **market data** is used: nothing is traded and the trading API is never called (a test keeps it out).
Without the keys the company runs on Finviz closes only, without open-based measures.

1. Create a free account at alpaca.markets. The free "Basic" market-data plan is enough: 200 historical requests per
   minute and consolidated (SIP) data older than 15 minutes; a run makes one or two requests.
2. In the dashboard's API keys panel, generate a key pair and copy the **Key ID** and the **Secret Key** (the secret is
   shown once; generate a new pair if it is lost).
3. Put them in `.env` as `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY` (Alpaca's own standard names;
   `config/prices.yaml` lists them).

## SEC EDGAR contact (the news reader's fallback; D46)

EDGAR requires a User-Agent with a contact address. Put yours in `.env` as `SEC_CONTACT_EMAIL` (the variable
`config/news.yaml` `sec.contact_email_env` names). Without it the SEC fallback is off. The reader sends at most 2
requests a second (SEC allows 10); a refusal stops EDGAR for the rest of the run.

## Check without any request

```
.venv\Scripts\company.exe status
```

The last lines show `Alpaca daily bars: configured` and `SEC EDGAR fallback: on`. This reads only local files.

## If something is wrong

- The daily report says "**Alpaca hatası**" with `HTTP 401` or `403`: the Alpaca keys are wrong or were removed;
  generate a new pair and replace both lines. `HTTP 429`: too many requests (not expected); the run retries twice.
- To stop using Alpaca or the SEC fallback, delete its lines: the next run works without it.
- An Anthropic error that says the credit is exhausted stops every LLM step with `budget_reached`; top up the credit in
  the Console.
