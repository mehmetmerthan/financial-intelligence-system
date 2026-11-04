# Vision

> Read this first. It explains what the project is for and what it is not. Finance terms are explained in `02-glossary.md`.

## 1. What we are building

An **AI trading company**: a team of AI agents organised like a real firm (a board, a CEO, departments with analysts, an independent risk department and an independent audit function) that researches US stocks and, in later versions, trades them autonomously through a broker API.

The project is built in small, measured steps. Each version must prove its value with data before the next one adds money, people (agents) or complexity.

## 2. Goal

Find small US stocks that are likely to make **large moves within days to weeks**, mostly because of **real news and catalysts**, and capture those moves with **tightly controlled risk**.

- The owner's first direction is **high risk / high return**. Lower-risk profiles (medium, low) are planned as later options.
- "Controlled risk" does not mean the stocks are safe. It means exposure is limited by hard rules: small fixed risk per position, position limits, loss limits, fast exits when a thesis breaks.

## 3. Core hypothesis

1. Large short-term moves in small stocks are usually triggered by a **catalyst**: an earnings surprise, an FDA decision, a large contract, an acquisition, a cluster of insider buying, a short squeeze. Technical data mostly tells *when*; news tells *what*.
2. **Small companies react more strongly** to the same news. A $50M contract is noise for a mega cap and life-changing for a $100M company. The same is true on the way down.
3. An LLM that reads the news **together with the company's data** can separate genuine developments from promotional noise, and can judge whether the market has fully priced the news.
4. "Ahead of the market" realistically means two things:
   - **Dated events** whose date is known in advance (earnings, FDA decisions), researched before they happen.
   - **Post-news drift**: important news is often not fully priced on the first day. We do not try to beat algorithms to the headline.

## 4. What we avoid

- **Seeking manipulable stocks.** In pump-and-dump schemes the money goes to the promoters and the losses to late buyers, including bots that react to the promotion. The system's job is to recognise these and stay out.
- **Speed contests** (intraday, high-frequency). LLMs win by understanding, not by speed.
- **Short selling** in early versions (unlimited loss, borrowing costs).

## 5. Time horizon

**Swing trading:** positions are held about 2–15 trading days. The default measurement window is 5 trading sessions. Intraday trading may become a separate "desk" much later, if ever.

## 6. Success is measured, not felt

- The main trading metric is **expectancy** (average result per trade), not the hit rate. A strategy can lose on more than half of its trades and still make money if winners are clearly larger than losers.
- Every result is compared with **baselines**: random picks from the same screens, all analysed candidates, and the market (SPY). If the agents cannot beat random picks, the profit came from the market, not from the system.
- **No verdict without enough samples:** v0 needs at least 4 weeks and about 60 CEO predictions; trading versions need 50–100 closed trades.
- Paper trading overstates results for small, thinly traded stocks. A realism layer (spread and slippage penalties, size limited by average volume) is mandatory before paper results are trusted.

## 7. Stage gates

| Stage | What happens | Money at risk |
|---|---|---|
| v0 | Predictions only: find, judge, record, measure | none |
| v1 | Paper trading through Alpaca with a risk engine and a realism layer | none (simulated) |
| later | Small real money | small |
| later | Scale up, risk profiles | owner decides |

Moving to the next stage always requires the **owner's approval based on measured results**.

## 8. Principles

- **The owner is a software developer, not a finance expert.** Documents explain finance in plain language; the glossary is part of the product.
- **Free or cheap first; pay when it measurably helps** (Finviz Elite, paid market data, stronger models).
- **Respect data sources:** polite request rates, only data visible to a free user is used, no evasion of limits (see `docs/finviz/`). The one exception, decided by the owner on 2026-10-16 (decision D45): the article pages behind the headlines are read with a real browser that does not announce itself as automation; still never a solved CAPTCHA, a login, a paywall trick or an archive copy.
- **Everything is recorded:** what the agents saw, what they decided, why, and what happened afterwards.
- **Not financial advice.** Tax and legal questions are checked with a professional before real money is used.

## 9. Data sources

| Source | Role | Status |
|---|---|---|
| Finviz (free, via the Finviz gateway) | Discovery: screener, quote data, news headlines and links, analyst ratings, insider tables | in use |
| Article pages behind the headlines (press-release wires, Finviz-hosted copies, free copies such as Yahoo) | The full text of each candidate's recent news, read by code (decisions D45, D46) | built 2026-10-16; live with the next cohort |
| Anthropic (Claude API) | The agents' language models | v0 |
| Alpaca | Market data: every session's open, high, low and volume, closes Finviz missed, a cross-check of closes (D47, D51); the prices of the trade outcomes; its news API was probed and is not used for texts (summaries only, D53); later paper and live trading | prices: built 2026-10-16; news API: not used (D53); trading: v1 |
| SEC EDGAR | Official filings: press releases filed as 8-K exhibits (a fallback news source, D46); planned: offerings and 8-K events for the Risk department (dilution), Form 4 insider trades | exhibits: built 2026-10-16 (contact email set 2026-10-27); the rest planned |
| FRED | Macro data (rates, inflation, employment) | later |
| Finviz Elite (official export) | More filters, real-time data, longer history | later, if the free version proves the idea |
