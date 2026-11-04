"""One targeted screener load to verify a capability contract (e.g. track_prices with an unknown ticker).

Usage:
  .venv/Scripts/python scripts/mapping/probe_screener.py --name NAME --url URL [--requested T1,T2,...]

Loads URL once (plain HTTP, desktop User-Agent) under the project rules: budget check, >= MIN_DELAY_SECONDS
since the last load, refuses a URL already in logs/requests.log (cache rule), logs the load (source = script),
STOP on 403/429/CAPTCHA. The page is not saved; only the HTTP status, the "#1 / N Total" text, the returned
tickers and the column headers go to logs/probe_screener.json under NAME. With --requested, the tickers that
were requested but not returned are reported. Exit 1 on any error or STOP (owner rule: no silent errors).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import extract_screener_catalog as esc  # noqa: E402  (result table parsing)
import validate_screener_codes as vsc  # noqa: E402  (headers, total parsing, challenge markers)

OUT = common.ROOT / "logs" / "probe_screener.json"


def result_rows(s: BeautifulSoup) -> tuple[list[str] | None, list[str]]:
    """Header cells and row tickers of the result table. The header is the row with a "Ticker" cell (a custom
    view may omit the "No." column, which esc.result_table expects - bug found on the first probe 2026-10-06)."""
    hdr = next((tr for tr in s.find_all("tr") if not tr.find("table")
                and any(c.get_text(" ", strip=True) == "Ticker" for c in tr.find_all(["td", "th"]))), None)
    if hdr is None:
        return None, []
    cols = [c.get_text(" ", strip=True) for c in hdr.find_all(["td", "th"])]
    rows = [esc.ticker_of_row(tr) for tr in hdr.find_parent("table").find_all("tr")
            if tr is not hdr and not tr.find("table") and len(tr.find_all("td")) == len(cols)]
    return cols, [t for t in rows if t]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--requested", default="")
    a = ap.parse_args()
    if not a.url.startswith("https://finviz.com/screener?"):
        print("STOP: only https://finviz.com/screener? URLs are probed")
        return 1
    if common.was_loaded(a.url):
        print(f"STOP: {a.url} was already loaded (cache rule) - see logs/probe_screener.json")
        return 1
    if common.loads_remaining() < 1:
        print("STOP: page budget exhausted - ask the owner")
        return 1
    common.wait_for_delay()
    failures = []
    try:
        with httpx.Client(headers=vsc.HEADERS, follow_redirects=False, timeout=30.0) as client:
            r = client.get(a.url)
    except httpx.HTTPError as e:
        common.log_request(a.url, "error", "script", f"probe {a.name}: {type(e).__name__}")
        print(f"FAILED request: {e}")
        common.log_run(f"probe_screener.py {a.name}", 0, [str(e)])
        return 1
    body = r.text
    challenge = r.status_code in (403, 429) or any(m in body[:20000] for m in vsc.CHALLENGE_MARKERS)
    total, total_text = vsc.total_of(body) if r.status_code == 200 else (None, f"HTTP {r.status_code}")
    cols, returned = result_rows(BeautifulSoup(body, "lxml")) if r.status_code == 200 else (None, [])
    if r.status_code == 200 and cols is None:
        failures.append("result table header (a 'Ticker' cell) not found")
    common.log_request(a.url, r.status_code, "script", f"probe {a.name}: total={total} returned={','.join(returned)}")
    requested = [t for t in a.requested.split(",") if t]
    rec = {"url": a.url, "http_status": r.status_code, "total": total, "total_text": total_text,
           "columns": cols, "returned": returned, "requested": requested,
           "missing": [t for t in requested if t not in returned],
           "loaded_at": common._now().isoformat(timespec="seconds")}
    data = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    data[a.name] = rec
    OUT.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(rec, ensure_ascii=False))
    if challenge:
        failures.append(f"STOP: HTTP {r.status_code} / challenge - record in docs/finviz/README.md §7 and ask the owner")
    if r.status_code != 200:
        failures.append(f"HTTP {r.status_code}")
    for f in failures:
        print(f"  FAILED {f}")
    common.log_run(f"probe_screener.py {a.name}", 1, failures)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
