"""A rendered load of the new screener page (/screener/stocks, since 2026-10-21) with every stock column, to map each
column id to the key of its value in the page's JSON block and to the format the page shows it in.

Usage:
  .venv/Scripts/python scripts/mapping/capture_screener_columns.py [--dry-run]
  .venv/Scripts/python scripts/mapping/capture_screener_columns.py --from-fixture FIXTURE.html

Owner's gos: 2026-10-22 (the screener repair, up to 10 page loads; this script's load at 1440 px drew the cells of 26
columns only, because the table draws just the columns on screen) and 2026-10-23 (the wide capture: up to 2 loads with
a very wide window). The page draws its table in the browser from a JSON block, so the gateway (plain HTTP) has to
read the JSON and format each value as the page shows it. The browser page and its JSON block come from one load, so
the shown cells and the values are the same moment.

What it does: one page load (Playwright, desktop User-Agent, a window WIDTH px wide so the table draws every column;
>= MIN_DELAY_SECONDS since the last load; budget check; logged in logs/requests.log, source = script; STOP on
403/429/CAPTCHA) of the 113 stock columns (the 17 ETF-only columns are not on the stocks page since 2026-10-21: the
rendered page of 2026-10-22 drew no header for them). The shown cells are read in memory (the table is scrolled
sideways if some are still not drawn); the page is saved as a fixture and masked at once (mask_hidden_data; owner
rule). Each column header names its row key (data-column-id); for every column the format whose formatted value equals
the shown cell in every row with a value is found. The result (column id, header, key, format, rows matched; no
values) goes to catalog/screener/new_page_columns.json, and every column matched in every row with a value (at least
MIN_ROWS rows) is added to catalog/screener/page_columns.json; an existing entry that disagrees is an error.
--from-fixture repeats the mapping offline from a saved rendered fixture (no page load).
Exit 1 on any error or STOP (owner rule: no silent errors).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import import_mcp_capture as imc  # noqa: E402
import mask_hidden_data  # noqa: E402

# large and small companies, with and without dividends, earnings, options and news, so most columns have values
TICKERS = "AAPL,BBAI,CVX,ENVX,GOGO,IBM,JNJ,JPM,KO,MO,MSFT,NVDA,O,OPK,PFE,PLTR,T,TSLA,VZ,XOM"
ETF_ONLY = (100, 103, 105, 107, 108, 109, 112, 113, 114, 115, 116, 117, 120, 121, 122, 151, 152)
WIDTH = 10240                       # the table of all 113 stock columns was 8,369 px wide on 2026-10-22
MIN_ROWS = 3
OUT = common.ROOT / "catalog" / "screener" / "new_page_columns.json"
PAGE_COLUMNS = common.ROOT / "catalog" / "screener" / "page_columns.json"
FIXTURE_NAME = "stocks_wide_columns"
EVIDENCE_TEXT = ("Per capture of the screener page: for each requested column, the key its header names, the part of the "
                 "JSON row that holds it, the format whose formatted value equals the shown cell, and in how many rows; "
                 "no values. 'in memory': the cells read while the page was open (the table scrolled sideways); 'saved "
                 "page': the cells the saved fixture holds. Written by scripts/mapping/capture_screener_columns.py.")
CHALLENGE = ("Just a moment...", "Attention Required", "cf-chl", "captcha-delivery", "px-captcha")

GRID_JS = """async () => {
  const grid = document.querySelector('[role=grid]');
  const heads = [...document.querySelectorAll('[role=columnheader]')].map(h => ({
    i: Number(h.getAttribute('aria-colindex')), key: h.getAttribute('data-column-id'),
    label: (h.getAttribute('aria-label') || h.innerText.split('\\n')[0]).trim()}));
  const rows = {};
  const take = () => {
    for (const r of document.querySelectorAll('[role=row]')) {
      const cells = r.querySelectorAll('[role=gridcell],[role=cell]');
      if (!cells.length) continue;
      const k = r.getAttribute('aria-rowindex');
      rows[k] = rows[k] || {};
      for (const c of cells) rows[k][c.getAttribute('aria-colindex')] = c.innerText.trim();
    }
  };
  take();
  let scrolled = 0;
  const full = () => Object.values(rows).every(r => Object.keys(r).length >= heads.length);
  while (!full() && grid && grid.scrollLeft + grid.clientWidth < grid.scrollWidth && scrolled < 60) {
    grid.scrollLeft += Math.max(200, grid.clientWidth - 100);
    scrolled += 1;
    await new Promise(res => setTimeout(res, 400));
    take();
  }
  return {heads, rows: Object.values(rows), scrolled, width: grid ? grid.clientWidth : null};
}"""


def fixed(x: float, decimals: int, rounding: str = ROUND_HALF_EVEN) -> str:
    """The page rounds the printed number (its shortest decimal form): a plain number half to even (3.245 -> "3.24"),
    a number shown with K/M/B/T half away from zero (64.525 -> "64.53B", 16.095 -> "16.10B"); seen 2026-10-23."""
    return format(Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-decimals), rounding=rounding), "f")


def suffix(x: float, decimals: int = 2) -> str:
    for cut, s in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(x) >= cut:
            return fixed(x / cut, decimals, ROUND_HALF_UP) + s
    return fixed(x, decimals, ROUND_HALF_UP)


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def millions_mb(x: float) -> str:
    """A value in millions shown in M or B only (Enterprise Value 5103930.5 -> "5103.93B", 723.09 -> "723.09M")."""
    return fixed(x / 1000, 2, ROUND_HALF_UP) + "B" if abs(x) >= 1000 else fixed(x, 2, ROUND_HALF_UP) + "M"


def _iso(v, fmt: str):
    if not isinstance(v, str):
        return None
    try:
        return dt.datetime.fromisoformat(v).strftime(fmt)
    except ValueError:
        return None


def _earnings(v, style: str):
    """'2026-11-02T16:30:00' -> the date and the session: after the close (AMC) from 16:00, before the open (BMO)
    before 09:30, the date alone in between and at 00:00 (no time). Only 08:30 and 16:30 were seen (2026-10-23)."""
    if not isinstance(v, str) or "T" not in v:
        return None
    try:
        t = dt.datetime.fromisoformat(v)
    except ValueError:
        return None
    timing = ("AMC" if t.time() >= dt.time(16) else
              "BMO" if dt.time(0) < t.time() < dt.time(9, 30) else "")
    day = t.strftime("%b %d")
    if style == "space":
        return f"{day} {timing}".strip()
    return f"{day}/{timing[0].lower()}" if timing else day


# name -> function(value) -> shown text, or None when the format does not apply to the value; tried in this order
FORMATS = {
    "text": lambda v: v if isinstance(v, str) else None,
    "decimal2": lambda v: fixed(v, 2) if _num(v) else None,
    "percent2": lambda v: fixed(v, 2) + "%" if _num(v) else None,
    "integer_commas": lambda v: f"{int(fixed(v, 0)):,}" if _num(v) else None,
    "integer": lambda v: fixed(v, 0) if _num(v) else None,
    "suffix2_millions": lambda v: suffix(v * 1e6) if _num(v) else None,
    "suffix2_thousands": lambda v: suffix(v * 1e3) if _num(v) else None,
    "suffix2_units": lambda v: suffix(v) if _num(v) else None,
    "decimal1": lambda v: fixed(v, 1) if _num(v) else None,
    "decimal3": lambda v: fixed(v, 3) if _num(v) else None,
    "decimal4": lambda v: fixed(v, 4) if _num(v) else None,
    "percent1": lambda v: fixed(v, 1) + "%" if _num(v) else None,
    "yes_no": lambda v: ("Yes" if v else "No") if isinstance(v, bool) or v in (0, 1) else None,
    "millions_mb2": lambda v: millions_mb(v) if _num(v) else None,
    "finviz_url": lambda v: ("https://finviz.com" + v if v.startswith("/") else v) if isinstance(v, str) else None,
    "date_mdy": lambda v: _iso(v, "%m/%d/%Y"),
    "date_mon_d_y": lambda v: _iso(v, "%b %d, %Y"),
    "date_mon_d": lambda v: _iso(v, "%b %d"),
    "date_iso": lambda v: _iso(v, "%Y-%m-%d"),
    "earnings_mon_d_session": lambda v: _earnings(v, "space"),
    "earnings_mon_d_slash": lambda v: _earnings(v, "slash"),
}
# page_columns.json "formats": what each format the page uses shows
FORMAT_TEXT = {
    "text": "as is",
    "decimal2": "2 decimals",
    "percent2": "2 decimals and %",
    "integer_commas": "whole number with thousands commas",
    "integer": "whole number",
    "suffix2_millions": "value in millions, shown with K/M/B/T and 2 decimals",
    "suffix2_units": "value as is, shown with K/M/B/T and 2 decimals",
    "millions_mb2": "value in millions, shown in M below 1,000 and in B above (never K or T), 2 decimals",
    "date_mdy": "ISO date shown as MM/DD/YYYY",
    "earnings_mon_d_slash": "ISO date-time shown as 'Mon DD', with /b before 09:30 and /a from 16:00 (only 08:30 and "
                            "16:30 seen); the date alone at 00:00 or during the session",
    "finviz_url": "as is; a Finviz path (/news/...) shown as https://finviz.com/news/...",
    "row_number": "the page's first row + the row's place (1-based)",
}


def shown(v, fmt: str) -> str | None:
    if v is None:
        return None
    try:
        return FORMATS[fmt](v)
    except (TypeError, ValueError):
        return None


def stock_column_ids() -> list[int]:
    cols = json.loads((common.ROOT / "catalog" / "screener" / "columns.json").read_text(encoding="utf-8"))["columns"]
    return [c["id"] for c in cols if c["id"] not in ETF_ONLY]


def header_labels() -> dict[int, str]:
    cols = json.loads((common.ROOT / "catalog" / "screener" / "columns.json").read_text(encoding="utf-8"))["columns"]
    return {c["id"]: c["header_label"] for c in cols}


def grid_from_soup(soup) -> dict:
    """The table as the saved rendered page holds it (only the columns drawn at the moment it was saved)."""
    heads = [{"i": int(h["aria-colindex"]), "key": h.get("data-column-id"),
              "label": (h.get("aria-label") or h.get_text("\n").split("\n")[0]).strip()}
             for h in soup.select("[role=columnheader]")]
    rows = []
    for r in soup.select("[role=row]"):
        cells = r.select("[role=gridcell],[role=cell]")
        if cells:
            rows.append({c["aria-colindex"]: c.get_text(" ", strip=True) for c in cells})
    return {"heads": heads, "rows": rows, "scrolled": 0, "width": None}


def block_of(soup) -> dict | None:
    for s in soup.find_all("script", type="application/json"):
        text = s.string or ""
        if '"totalCount"' in text:
            return json.loads(text)
    return None


def map_columns(ids: list[int], grid: dict, json_rows: list[dict]) -> list[dict]:
    """One entry per requested column: the header's key, the JSON part holding it and the format matching the most
    rows with a value."""
    labels = header_labels()
    heads = sorted(grid["heads"], key=lambda h: h["i"])
    got, want = [h["label"] for h in heads], [labels[i] for i in ids]
    if got != want:
        bad = next(n for n, (a, b) in enumerate(zip(got + [None] * len(want), want + [None] * len(got))) if a != b)
        raise ValueError(f"the page's headers differ from the requested columns at position {bad}: "
                         f"{got[bad:bad + 3]} vs {want[bad:bad + 3]}")
    tick = str(next(h["i"] for h in heads if h["key"] == "ticker"))
    by_ticker = {(r.get("text") or {}).get("ticker"): r for r in json_rows}
    pairs_all = [(r, by_ticker.get(r.get(tick))) for r in grid["rows"]]
    if any(j is None for _r, j in pairs_all):
        raise ValueError("a shown row has no row in the JSON block")
    out = []
    for cid, h in zip(ids, heads):
        col = str(h["i"])
        drawn = [(r[col], j) for r, j in pairs_all if col in r]
        filled = [(t, j) for t, j in drawn if t not in ("", "-")]
        entry = {"id": cid, "header_label": h["label"], "key": h["key"], "rows_drawn": len(drawn),
                 "rows_with_value": len(filled), "part": None, "format": None, "rows_matched": 0}
        if h["key"] == "row":
            entry.update({"format": "row_number", "rows_matched": len(filled)})
            out.append(entry)
            continue
        for part in ("text", "numbers"):
            if not any(h["key"] in (j.get(part) or {}) for _t, j in drawn):
                continue
            for fmt in FORMATS:
                hits = sum(1 for t, j in filled if shown((j.get(part) or {}).get(h["key"]), fmt) == t)
                if hits > entry["rows_matched"] or (entry["part"] is None and hits == 0):
                    entry.update({"part": part, "format": fmt if hits else None, "rows_matched": hits})
            empty_ok = all((j.get(part) or {}).get(h["key"]) in (None, "") for t, j in drawn
                           if t in ("", "-") and entry["part"] == part)
            entry["empty_cells_are_empty_values"] = empty_ok
        out.append(entry)
    return out


def verified(m: dict) -> bool:
    return (m["format"] is not None and m["rows_with_value"] >= MIN_ROWS and m["rows_matched"] == m["rows_with_value"]
            and m.get("empty_cells_are_empty_values", True))


def merge(mapped: list[dict], evidence: str) -> tuple[list[int], list[str]]:
    """Add every verified column to page_columns.json; -> (ids added, conflicts with existing entries)."""
    pc = json.loads(PAGE_COLUMNS.read_text(encoding="utf-8"))
    have = {c["id"]: c for c in pc["columns"]}
    added, conflicts = [], []
    for m in mapped:
        if not verified(m):
            continue
        old = have.get(m["id"])
        if old is not None:
            if m["format"] != old["format"] or (m["format"] != "row_number" and
                                                (m["key"], m["part"]) != (old["key"], old["part"])):
                conflicts.append(f"{m['id']} {m['header_label']}: page_columns.json has {old['part']}/{old['key']}/"
                                 f"{old['format']}, the page shows {m['part']}/{m['key']}/{m['format']}")
            continue
        have[m["id"]] = {"id": m["id"], "header_label": m["header_label"], "part": m["part"], "key": m["key"],
                         "format": m["format"],
                         "evidence": f"{evidence} ({m['rows_matched']}/{m['rows_with_value']} rows)"}
        added.append(m["id"])
    if added and not conflicts:
        pc["columns"] = [have[i] for i in sorted(have)]
        used = {c["format"] for c in pc["columns"]}
        pc["formats"] = {f: FORMAT_TEXT[f] for f in FORMAT_TEXT if f in used}
        PAGE_COLUMNS.write_text(json.dumps(pc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return added, conflicts


def report(ids: list[int], grid: dict, json_rows: list[dict], source: str, evidence: str) -> list[str]:
    """Map, write the evidence file, merge into page_columns.json, print a summary; -> failures."""
    try:
        mapped = map_columns(ids, grid, json_rows)
    except ValueError as err:
        return [f"mapping failed: {err}"]
    record = {"source": source, "rows": len(grid["rows"]), "window_px": grid.get("width"),
              "scroll_steps": grid.get("scrolled"), "columns": mapped}
    ev = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    ev = ev if "captures" in ev else {"description": EVIDENCE_TEXT, "captures": {}}
    ev["captures"][evidence] = record                       # one record per capture (and per way it was read)
    OUT.write_text(json.dumps(ev, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    added, conflicts = merge(mapped, evidence)
    open_ = [m for m in mapped if not verified(m)]
    print(f"{len(mapped)} columns: {len(mapped) - len(open_)} verified, {len(added)} added to page_columns.json; "
          f"not verified: {len(open_)}")
    for m in open_:
        print(f"  {m['id']:>3} {m['header_label']!r}: key {m['key']}, part {m['part']}, format {m['format']}, "
              f"{m['rows_matched']}/{m['rows_with_value']} rows (drawn {m['rows_drawn']})")
    return [f"conflict: {c}" for c in conflicts]


def from_fixture(path: Path) -> int:
    soup = BeautifulSoup(path.read_text(encoding="utf-8"), "lxml")
    block = block_of(soup)
    if block is None:
        print(f"ERROR: no JSON block in {path}")
        return 1
    q = parse_qs(urlparse(block["url"]).query)
    ids = [int(x) for x in q["c"][0].split(",") if int(x) not in ETF_ONLY]
    failures = report(ids, grid_from_soup(soup), block["data"]["rows"], block["url"], f"{path.stem} (saved page)")
    for f in failures:
        print("FAILED", f)
    return 1 if failures else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--from-fixture")
    ap.add_argument("--columns", help="a subset of the stock columns, comma-separated ids (a second, narrow load)")
    ap.add_argument("--name", default=FIXTURE_NAME)
    a = ap.parse_args()
    if a.from_fixture:
        return from_fixture(Path(a.from_fixture))
    ids = stock_column_ids()
    if a.columns:
        wanted = [int(x) for x in a.columns.split(",")]
        if any(i not in ids for i in wanted):
            print(f"ERROR: not stock columns: {[i for i in wanted if i not in ids]}")
            return 1
        ids = wanted
    url = f"https://finviz.com/screener/stocks?v=151&t={TICKERS}&c={','.join(map(str, ids))}"
    if a.dry_run:
        print(f"would load {url[:160]}... ({len(ids)} columns, window {WIDTH} px)")
        return 0
    if common.loads_remaining() < 1:
        print("BUDGET EXHAUSTED")
        return 3
    from playwright.sync_api import sync_playwright
    failures: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(user_agent=common.USER_AGENT, viewport={"width": WIDTH, "height": 1600},
                                  locale="en-US")
        page = ctx.new_page()
        try:
            common.wait_for_delay()
            resp = page.goto(url, wait_until="domcontentloaded", timeout=60000)
            status = resp.status if resp else "none"
            common.log_request(url, status, "script", f"wide screener capture 2026-10-23: {len(ids)} stock columns, "
                                                      f"window {WIDTH} px, {a.name}")
            title = page.title()
            head = page.content()[:30000]
            if status in (403, 429) or any(c in title or c in head for c in CHALLENGE):
                print(f"STOP: status {status}, title {title!r}: record in docs/finviz/README.md §7 and ask the owner")
                return 3
            page.wait_for_function("document.querySelectorAll('[role=row]').length > 2", timeout=30000)
            page.wait_for_timeout(2500)
            grid = page.evaluate(GRID_JS)
            html = page.content()
        finally:
            page.close()
            ctx.close()
            browser.close()
    block = block_of(BeautifulSoup(html, "lxml"))
    if not block or not grid["rows"]:
        print("ERROR: no JSON block or no rows on the page")
        return 1
    print(f"window {grid['width']} px, {len(grid['heads'])} headers, {len(grid['rows'])} rows, cells per row "
          f"{sorted({len(r) for r in grid['rows']})}, scroll steps {grid['scrolled']}")
    date = common.today()
    out = common.fixture_path("screener.views", a.name, date, "html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    key = imc.record(url, "screener.views", a.name, out, None, "script", kind="rendered_dom",
                     extra={"http_status": status, "window_px": WIDTH,
                            "png_note": "the column capture (capture_screener_columns.py) keeps no picture; the "
                                        "mapping reads the cells while the page is open and from the saved page"})
    man = imc.load_manifest()
    try:
        mask_hidden_data.mask_fixture(man[key], man)
    except mask_hidden_data.MaskingError as err:
        failures.append(f"masking failed: {err}")
        out.unlink()                                                    # never keep an unmasked page
        man.pop(key, None)
    imc.save_manifest(man)
    if not failures:
        failures += report(ids, grid, block["data"]["rows"], url, f"{out.stem} (in memory)")
    del html, block                                                     # the unmasked page lived in memory only
    common.log_run("capture_screener_columns.py", 1, failures)
    for f in failures:
        print("FAILED", f)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
