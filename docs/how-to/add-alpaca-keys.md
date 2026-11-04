# Add the Alpaca keys (owner guide)

Alpaca gives the company the daily open of every session, fills a close that Finviz did not capture, and cross-checks
Finviz's closes (decision D47). Only Alpaca's **market data** is used: nothing is traded and the trading API is never
called (a test keeps it out). Without the keys the company runs as before, on Finviz closes only.

## 1. Get the keys

1. Create a free account at alpaca.markets (the free "Basic" market-data plan is enough: 200 historical requests per
   minute and consolidated (SIP) data older than 15 minutes; the company makes one or two requests per run).
2. In the Alpaca dashboard, open the API keys panel and generate a key pair. Copy the **Key ID** and the **Secret
   Key**. The secret is shown only once; generate a new pair if you lose it.

## 2. Put them in `.env`

Open `.env` in the project folder (the same file that holds `ANTHROPIC_API_KEY`) and add two lines:

```
APCA_API_KEY_ID=your-key-id
APCA_API_SECRET_KEY=your-secret-key
```

- The names must be exactly these (they are also Alpaca's own standard names; `config/prices.yaml` lists them).
- `.env` is never committed (it is in `.gitignore`). Never paste the keys into a chat, a report or a commit message.
- The company reads `.env` when it starts; the keys are only sent to Alpaca's market-data host as Alpaca's
  authentication headers and never logged or printed.

## 3. Check without any request

```
.venv\Scripts\company.exe status
```

The last lines show `Alpaca daily bars: configured`. This reads only local files; nothing is sent to Alpaca.

The first real request happens in the next run's step 1 (or a `company measure --go`), which needs your go like any
run. Its daily report shows an "Alpaca günlük çubukları" line: how many opens were stored, how many closes were filled
for Finviz gaps, how many closes were compared and which differ by more than 0.5 %.

## If something is wrong

- The report says "**Alpaca hatası**" with `HTTP 401` or `403`: the keys are wrong or were removed; generate a new
  pair and replace both lines.
- `HTTP 429`: too many requests (not expected at one or two per run); the run retries twice and reports it.
- To stop using Alpaca, delete the two lines: the next run works as before (Finviz closes only, no open-based measures).
