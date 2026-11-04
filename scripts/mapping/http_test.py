"""Phase 2 plain-HTTP fetch test: one httpx GET per page type, saved as a `raw_http` fixture.

Usage:
  .venv/Scripts/python scripts/mapping/http_test.py [--only <name,...>] [--dry-run]

What it does (one attempt per target, no retries):
  - GET with a normal desktop browser User-Agent, no cookies, no JavaScript.
  - Follows redirects; every hop is a separate HTTP request and is logged separately
    in logs/requests.log (source = http_test).
  - Saves the final body to fixtures/finviz/<section_id>/<name>__raw_http__<date>.html and records
    it in fixtures/finviz/manifest.json with kind = "raw_http" (owner rule 2026-10-05).
  - API targets (kind "api") are NOT saved (their bodies can contain values the UI locks for free
    users); only status, content type, size and the JSON top-level shape are reported.
  - Enforces MIN_DELAY_SECONDS between requests, the 400-load budget and cache-by-URL
    (a target whose raw_http fixture already exists is skipped).
  - Stops immediately on 403, 429 or a CAPTCHA/challenge page and prints what happened.
Results are written to logs/http_test_results.json (merged with earlier runs).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import import_mcp_capture as imc  # noqa: E402
import mask_hidden_data  # noqa: E402

RESULTS = common.ROOT / "logs" / "http_test_results.json"
HEADERS = {
    "User-Agent": common.USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# (page_type, section_id, name, url, kind) — url = the URL of the existing rendered_dom fixture
TARGETS = [
    ("home", "home", "home", "https://finviz.com/", "page"),
    ("screener", "screener.views", "v111_default", "https://finviz.com/screener", "page"),
    ("screener_filters_all", "screener.filters", "all_ft4", "https://finviz.com/screener?v=111&ft=4", "page"),
    ("quote_redirect", "quote.overview", "msft_quote_ashx", "https://finviz.com/quote.ashx?t=MSFT", "page"),
    ("quote_overview", "quote.overview", "msft", "https://finviz.com/stock?t=MSFT&p=d", "page"),
    ("quote_short_interest", "quote.short_interest", "msft", "https://finviz.com/stock?t=MSFT&p=d&ty=si", "page"),
    ("quote_financials_earnings", "quote.financials", "msft", "https://finviz.com/stock?t=MSFT&p=d&ty=ea", "page"),
    ("quote_revenue", "quote.revenue", "msft", "https://finviz.com/stock?t=MSFT&p=d&ty=rv", "page"),
    ("quote_dividends", "quote.dividends", "msft", "https://finviz.com/stock?t=MSFT&p=d&ty=dv", "page"),
    ("quote_forecast", "quote.forecast", "msft", "https://finviz.com/stock?t=MSFT&p=d&ty=fc", "page"),
    ("quote_options", "quote.options", "msft", "https://finviz.com/stock?t=MSFT&p=d&ty=oc", "page"),
    ("quote_filings", "quote.filings", "msft", "https://finviz.com/stock?t=MSFT&p=d&ty=lf", "page"),
    ("news", "news.market", "news", "https://finviz.com/news", "page"),
    ("insider_latest", "insider.latest", "insidertrading", "https://finviz.com/insidertrading", "page"),
    ("insider_managers", "insider.managers", "managers", "https://finviz.com/insidertrading/managers", "page"),
    ("insider_funds", "insider.funds", "funds", "https://finviz.com/insidertrading/funds", "page"),
    ("groups", "groups", "groups_default", "https://finviz.com/groups", "page"),
    ("calendar_season_preview", "calendar.earnings_season_preview", "season_preview", "https://finviz.com/calendar/earnings/season-preview", "page"),
    ("calendar_earnings", "calendar.earnings", "earnings", "https://finviz.com/calendar/earnings", "page"),
    ("calendar_dividends", "calendar.dividends", "dividends", "https://finviz.com/calendar/dividends", "page"),
    ("calendar_economic", "calendar.economic", "economic", "https://finviz.com/calendar/economic", "page"),
    ("maps", "maps", "map_default", "https://finviz.com/map", "page"),
    ("futures", "futures", "futures", "https://finviz.com/futures", "page"),
    ("forex", "forex", "forex", "https://finviz.com/forex", "page"),
    ("crypto", "crypto", "crypto", "https://finviz.com/crypto", "page"),
    ("api_statement", "api", "statement_TDUP_IA", "https://finviz.com/api/statement?t=TDUP&so=F&s=IA", "api"),
    ("api_options_chain", "api", "options_TDUP", "https://finviz.com/api/options/TDUP?expiry=2026-11-20", "api"),
    # 2026-10-22, owner's go (up to 10 loads): the screener moved to /screener/stocks on 2026-10-21 and the run's
    # health check failed. The c1 screen as the gateway built it (old address, old filter code: the redirect is
    # recorded hop by hop), and the filter list on the new address (labels and option codes).
    ("screener_stocks_c1_redirect", "screener.views", "stocks_c1_rules",
     "https://finviz.com/screener?v=151&f=cap_smallunder,sh_price_o1,sh_avgvol_o200,ind_stocksonlyspac"
     "&c=0,1,2,3,4,5,6,7,65,66,67", "page"),
    ("screener_stocks_filters_all", "screener.filters", "stocks_all_ft4", "https://finviz.com/screener/stocks?v=111&ft=4",
     "page"),
    # the renamed filter: the c1 rules without the industry filter, and with "Shell Companies" (counts only)
    ("screener_stocks_count_no_industry", "screener.views", "stocks_c1_no_industry",
     "https://finviz.com/screener/stocks?v=111&f=cap_smallunder,sh_avgvol_o200,sh_price_o1", "page"),
    ("screener_stocks_count_shell", "screener.views", "stocks_c1_shell",
     "https://finviz.com/screener/stocks?v=111&f=cap_smallunder,industry_shellcompanies,sh_avgvol_o200,sh_price_o1", "page"),
    # the price capture's page on the new address: SPY and 19 of c1's tracked tickers, the capture's columns
    ("screener_stocks_prices", "screener.views", "stocks_prices_c1",
     "https://finviz.com/screener/stocks?v=151&t=SPY,BBAI,BETR,BKSY,BMBL,BMEA,CAST,CRML,DGXX,DQ,ENVX,FLNC,GLND,GOGO,GRML,"
     "HYFT,INMD,LAES,MAN,MXCT&c=1,86,87,88,65,81,66,67", "page"),
    # the renamed filter counted again close in time to the two counts above; SPY on the ETF screener
    ("screener_stocks_count_exshell", "screener.views", "stocks_c1_exshell",
     "https://finviz.com/screener/stocks?v=111&f=cap_smallunder,industry_stocksexshell,sh_avgvol_o200,sh_price_o1", "page"),
    ("screener_etf_spy", "screener.views", "etf_prices_spy",
     "https://finviz.com/screener/etf?v=151&t=SPY&c=1,86,87,88,65,81,66,67", "page"),
]

CHALLENGE_MARKERS = ("cf-chl", "challenge-platform", "captcha", "Just a moment...", "Attention Required")


def load_results() -> dict:
    return json.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.exists() else {}


def json_shape(text: str) -> str:
    """Top-level shape of a JSON body. Raises json.JSONDecodeError if the body is not JSON."""
    d = json.loads(text)
    if isinstance(d, dict):
        return "dict keys=" + ",".join(list(d.keys())[:20])
    if isinstance(d, list):
        return f"list len={len(d)}"
    return type(d).__name__


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    only = set(filter(None, a.only.split(",")))
    results = load_results()
    manifest = imc.load_manifest()
    date = common.today()

    failures: list[str] = []
    with httpx.Client(headers=HEADERS, follow_redirects=False, timeout=30.0) as client:
        for page_type, section_id, name, url, kind in TARGETS:
            if only and page_type not in only:
                continue
            key = imc.manifest_key(url, "", "raw_http")
            if kind == "page" and key in manifest:
                print(f"skip (cached raw_http): {page_type}")
                continue
            if kind == "api" and page_type in results:
                print(f"skip (already tested): {page_type}")
                continue
            if common.loads_remaining() < 1:
                print("BUDGET EXHAUSTED — stopping")
                return 2
            if a.dry_run:
                print(f"would GET {url}")
                continue
            hops = []
            cur = url
            resp = None
            for _ in range(6):  # follow redirects manually so that every hop is logged
                common.wait_for_delay()
                try:
                    resp = client.get(cur)
                except httpx.HTTPError as err:
                    common.log_request(cur, "error", "http_test", f"phase2 raw fetch {page_type}: {err!r}")
                    failures.append(f"{page_type}: request error {err!r}")
                    print(f"ERROR {page_type}: {err!r}")
                    resp = None
                    break
                common.log_request(cur, resp.status_code, "http_test", f"phase2 raw fetch {page_type}")
                hops.append({"url": cur, "status": resp.status_code,
                             "location": resp.headers.get("location")})
                if resp.is_redirect and resp.headers.get("location"):
                    cur = str(httpx.URL(cur).join(resp.headers["location"]))
                    continue
                break
            if resp is None:
                continue
            body = resp.text
            entry = {
                "page_type": page_type, "kind": kind, "url": url, "final_url": cur,
                "status": resp.status_code, "hops": hops,
                "content_type": resp.headers.get("content-type"),
                "bytes": len(resp.content), "server": resp.headers.get("server"),
                "cf_cache_status": resp.headers.get("cf-cache-status"),
                "fetched_at": common._now().isoformat(timespec="seconds"),
            }
            challenge = resp.status_code in (403, 429) or any(m in body[:20000] for m in CHALLENGE_MARKERS)
            if kind == "api":
                try:
                    entry["json_shape"] = json_shape(body)
                except json.JSONDecodeError as err:
                    entry["json_shape"] = f"NOT JSON: {err}"
                    failures.append(f"{page_type}: API body is not JSON ({err})")
            elif resp.status_code != 200 and not challenge:
                failures.append(f"{page_type}: HTTP {resp.status_code}, no fixture saved")
            elif resp.status_code == 200 and not challenge:
                out = common.fixture_path(section_id, f"{name}__raw_http", date, "html")
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(body, encoding="utf-8")
                key = imc.record(url, section_id, f"{name}__raw_http", out, None, "http_test",
                                 kind="raw_http", extra={"http_status": resp.status_code, "final_url": cur})
                # owner rule 2026-10-05: mask UI-hidden values in the raw body immediately
                man = imc.load_manifest()
                try:
                    mask_hidden_data.mask_fixture(man[key], man)
                except mask_hidden_data.MaskingError as err:
                    failures.append(f"{page_type}: masking failed: {err}")
                    print(f"ERROR {page_type}: masking failed: {err}")
                    out.unlink()                                  # never keep an unmasked page (owner rule)
                    man.pop(key, None)
                imc.save_manifest(man)
                entry["fixture"] = out.relative_to(common.ROOT).as_posix()
            entry["challenge_or_block"] = challenge
            results[page_type] = entry
            RESULTS.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"{page_type}: {resp.status_code} {len(resp.content)}B hops={len(hops)} "
                  f"{'CHALLENGE/BLOCK' if challenge else ''}")
            if challenge:
                print("STOP: 403/429/CAPTCHA encountered — record in docs/finviz/README.md §7 and ask the owner.")
                return 3
    print(f"done; loads used={common.loads_used()} remaining={common.loads_remaining()}; FAILED: {len(failures)}")
    for f in failures:
        print(f"  FAILED {f}")
    common.log_run("http_test.py " + " ".join(sys.argv[1:]), len(results), failures)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
