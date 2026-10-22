"""One rendered load of the new screener page (/screener/stocks, since 2026-10-21) with every catalog column, to map
each column id to the key of its value in the page's JSON block and to the format the page shows it in.

Usage:
  .venv/Scripts/python scripts/mapping/capture_screener_columns.py [--dry-run]

Owner's go of 2026-10-22 (the screener repair, up to 10 page loads). The page draws its table in the browser from a
JSON block, so the gateway (plain HTTP) has to read the JSON and format each value as the page shows it. The browser
page and its JSON block come from one load, so the shown cells and the values are the same moment.

What it does: one page load (Playwright, desktop User-Agent; >= MIN_DELAY_SECONDS since the last load; budget check;
logged in logs/requests.log, source = script; STOP on 403/429/CAPTCHA). In memory, for every shown column (in the
requested order) it finds the JSON key and the format whose formatted value equals the shown cell in the rows; only
the result (column id, header, key, format, rows matched) is written: catalog/screener/new_page_columns.json. No value
is written there. The rendered page is then saved as a fixture and masked at once (mask_hidden_data; owner rule).
Exit 1 on any error or STOP (owner rule: no silent errors).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import import_mcp_capture as imc  # noqa: E402
import mask_hidden_data  # noqa: E402

TICKERS = "BBAI,BETR,BKSY,BMBL,BMEA,CAST,CRML,DGXX,DQ,ENVX,FLNC,GLND,GOGO,GRML,HYFT,INMD,LAES,MAN,MXCT,OPK"
OUT = common.ROOT / "catalog" / "screener" / "new_page_columns.json"
CHALLENGE = ("Just a moment...", "Attention Required", "cf-chl", "captcha-delivery", "px-captcha")


def column_ids() -> list[int]:
    cols = json.loads((common.ROOT / "catalog" / "screener" / "columns.json").read_text(encoding="utf-8"))["columns"]
    return [c["id"] for c in cols]


def suffix(x: float, decimals: int = 2) -> str:
    for cut, s in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(x) >= cut:
            return f"{x / cut:.{decimals}f}{s}"
    return f"{x:.{decimals}f}"


# name -> function(value) -> shown text; tried in this order (the first that matches most rows wins)
FORMATS = {
    "text": lambda v: str(v),
    "decimal2": lambda v: f"{v:.2f}",
    "percent2": lambda v: f"{v:.2f}%",
    "integer_commas": lambda v: f"{round(v):,}",
    "integer": lambda v: f"{round(v)}",
    "suffix2_millions": lambda v: suffix(v * 1e6),
    "suffix2_thousands": lambda v: suffix(v * 1e3),
    "suffix2_units": lambda v: suffix(v),
    "decimal1": lambda v: f"{v:.1f}",
    "decimal3": lambda v: f"{v:.3f}",
    "decimal4": lambda v: f"{v:.4f}",
    "percent1": lambda v: f"{v:.1f}%",
}


def shown(v, fmt: str) -> str | None:
    if v is None:
        return None
    try:
        return FORMATS[fmt](v) if fmt == "text" or isinstance(v, (int, float)) else None
    except (TypeError, ValueError):
        return None


def map_columns(ids: list[int], headers: list[str], cells: list[list[str]], rows: list[dict]) -> list[dict]:
    out = []
    for i, cid in enumerate(ids):
        best = None
        texts = [r[i] if i < len(r) else "" for r in cells]
        for row_json_part in ("text", "numbers"):
            keys = set().union(*(set((j.get(row_json_part) or {})) for j in rows)) if rows else set()
            for key in sorted(keys):
                for fmt in FORMATS:
                    hits = sum(1 for t, j in zip(texts, rows)
                               if t not in ("", "-") and shown((j.get(row_json_part) or {}).get(key), fmt) == t)
                    if hits and (best is None or hits > best["rows_matched"]):
                        best = {"part": row_json_part, "key": key, "format": fmt, "rows_matched": hits}
        filled = sum(1 for t in texts if t not in ("", "-"))
        entry = {"id": cid, "header": headers[i] if i < len(headers) else "", "rows_with_value": filled}
        entry.update(best or {"part": None, "key": None, "format": None, "rows_matched": 0})
        out.append(entry)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    ids = column_ids()
    url = f"https://finviz.com/screener/stocks?v=151&t={TICKERS}&c={','.join(map(str, ids))}"
    if a.dry_run:
        print(f"would load {url[:160]}... ({len(ids)} columns)")
        return 0
    if common.loads_remaining() < 1:
        print("BUDGET EXHAUSTED")
        return 3
    from playwright.sync_api import sync_playwright
    failures: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(user_agent=common.USER_AGENT, viewport={"width": 1440, "height": 900}, locale="en-US")
        page = ctx.new_page()
        try:
            common.wait_for_delay()
            resp = page.goto(url, wait_until="domcontentloaded", timeout=60000)
            status = resp.status if resp else "none"
            common.log_request(url, status, "script", "screener repair 2026-10-22: every column, rendered")
            title = page.title()
            head = page.content()[:30000]
            if status in (403, 429) or any(c in title or c in head for c in CHALLENGE):
                print(f"STOP: status {status}, title {title!r}: record in PROGRESS.md and ask the owner")
                return 3
            page.wait_for_function("document.querySelectorAll('[role=row]').length > 2", timeout=30000)
            page.wait_for_timeout(2500)
            grid = page.evaluate("""() => [...document.querySelectorAll('[role=row]')].map(r =>
                [...r.querySelectorAll('[role=columnheader],[role=cell],[role=gridcell]')].map(c => c.innerText.trim()))""")
            block = page.evaluate("""() => { const s = [...document.querySelectorAll('script[type="application/json"]')]
                .find(x => x.textContent.length > 1000); return s ? JSON.parse(s.textContent) : null; }""")
            html = page.content()
        finally:
            page.close()
            ctx.close()
            browser.close()
    if not block or len(grid) < 2:
        print("ERROR: no JSON block or no rows on the page")
        return 1
    headers = [h.split("\n")[0] for h in grid[0]]
    cells = grid[1:]
    by_ticker = {r["text"].get("ticker"): r for r in block["data"]["rows"]}
    rows = [by_ticker.get(c[1] if len(c) > 1 else None) or {} for c in cells]
    mapped = map_columns(ids, headers, cells, rows)
    OUT.write_text(json.dumps({"source": url, "loaded": common._now().isoformat(timespec="seconds"),
                               "rows": len(cells), "columns": mapped}, indent=1, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    weak = [m for m in mapped if m["rows_with_value"] and m["rows_matched"] < m["rows_with_value"]]
    print(f"mapped {sum(1 for m in mapped if m['key'])}/{len(mapped)} columns; not matching every filled row: "
          f"{len(weak)}; written {OUT.relative_to(common.ROOT)}")
    date = common.today()
    out = common.fixture_path("screener.views", "stocks_all_columns", date, "html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    key = imc.record(url, "screener.views", "stocks_all_columns", out, None, "script", kind="rendered_dom",
                     extra={"http_status": status})
    man = imc.load_manifest()
    try:
        mask_hidden_data.mask_fixture(man[key], man)
    except mask_hidden_data.MaskingError as err:
        failures.append(f"masking failed: {err}")
        out.unlink()                                                    # never keep an unmasked page
        man.pop(key, None)
    imc.save_manifest(man)
    common.log_run("capture_screener_columns.py", 1, failures)
    for f in failures:
        print("FAILED", f)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
