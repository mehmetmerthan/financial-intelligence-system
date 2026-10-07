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

**D17. The AI chooses the screen filters.** No fixed screen is imposed. `config/finviz_rules.yaml` holds mandatory filters (empty for now) so the owner can add safety rules later without code changes. Every executed screen is logged.

## Engineering

**D18. Python, no agent framework.** Our orchestration is small and must stay under our control; frameworks add abstraction without value at this size. Re-evaluate if real needs appear.

**D19. Plug and play by construction:** departments subscribe/publish typed messages and never import each other; agent = config + prompt + schema; all LLM calls go through one gateway with profile-based model selection; all Finviz calls through one gateway.

**D20. Code and repository files in English; Turkish only in owner-facing explanation fields and chat.** Concepts are mapped in the glossary.

**D21. Architecture rules are enforced by tests** (import boundaries, config integrity, docs presence), and tests run offline with a fake LLM and recorded fixtures.

**D22. One repository.** The map, the gateway and the agent system live together; the map's toolchain is kept frozen for re-mapping.

**D23. Runtime data stays out of git** (`data/`, `logs/`, caches). Records needed by checks are frozen into `docs/history/`. A clean-clone test proves nothing tracked depends on ignored files.

## LLM

**D24. Anthropic first, multi-provider ready.** One provider in v0 so results are attributable; adapters exist for OpenAI-compatible and local models.

**D25. Model per role, decided by measurement.** v0: Fable 5.1 for the news analyst and the CEO (hardest judgment), Opus 5.5 for the screener specialist (structured tool work). Each output records its model; Fable vs Opus is compared on the same candidates before deciding where the higher price is worth it.

**D26. Budget:** Claude Max 5x includes $100/month of API credits (claimed into a Console organisation; no auto-reload, so spending stops instead of overcharging). A daily spend cap lives in config; the owner may add funds if quality requires it.

**D27. No RAG and no NotebookLM in v0.** v0 data is structured and small; exact queries beat semantic search. RAG will be added inside the memory service when large text archives exist. NotebookLM integrations are unofficial and unstable, and would hide model, prompt and cost from our records.

## v0 specifics (see `../versions/v0.md`)

**D28. v0 storage is SQLite behind repository interfaces;** PostgreSQL (with vector search) when memory or concurrency needs it. *(Revises an earlier PostgreSQL-in-Docker plan: Docker adds setup on the owner's Windows machine and v0 data is small.)*

**D29. v0 runs on trading days between 07:00 and 09:15 New York time,** scheduled once at 15:05 Istanbul all year (08:05 New York in US summer time, 07:05 in US winter time). *(Revises an earlier 09:00 Istanbul plan: at 02:00 New York time most pre-market press releases are not yet published.)*

**D30. Prediction entry price is the first regular-session open after the decision,** never the price at decision time; measurement windows count trading sessions on the exchange calendar.

## Clarifications (owner, 2026-10-08)

**D31. In-system agents call `FinvizGateway` in-process; the MCP server is the access path for interactive and external AI clients (owner, Claude Desktop/Code).** In-process calls are fast, testable offline, need no separate process and connect directly to the cost and record-keeping system. *(Clarifies `0001-finviz-gateway.md` decision 5.)*

**D32. Network access is an allowlist.** Only the network modules listed in `tests/finviz/test_architecture.py` may import an HTTP client (httpx, requests, …): today `services/finviz/fetcher.py` and `llm/providers/*`. `finviz.com` still appears only in `fetcher.py`. LLM provider adapters use the official SDKs (anthropic, openai). *(Replaces the earlier test rule "only `fetcher.py` imports an HTTP client", which would have blocked the LLM adapters.)*

**D33. When an agent always needs the same data, code prepares it;** tools are only for agents whose choice of data matters (e.g. the screener specialist). Prepared inputs are cheaper, deterministic and stored as the input snapshot. v0's news analyst therefore has no tools (`../versions/v0.md` §5.2).
