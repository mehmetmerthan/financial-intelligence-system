"""Fixture health check (no page loads): fixtures/finviz/manifest.json -> docs/finviz/fixture-health.md.

Usage:
  .venv/Scripts/python scripts/mapping/check_fixtures.py
      Exit code 0 = no FAIL, 1 = at least one FAIL. Writes docs/finviz/fixture-health.md (problems first).

Checks per fixture (only saved files, the manifest and logs are read):
  1. recorded HTTP status is 200 (manifest http_status; else the frozen mapping request log
     docs/history/mapping-requests.log by URL / alias; API bodies: the frozen MCP network listings
     docs/history/mapping-mcp-network.txt). Nothing outside git is read (logs/, .playwright-mcp/).
  2. file size is plausible (HTML >= 20,000 chars; JSON parses and is non-empty)
  3. <title> contains the expected ticker / section words (redirects to /elite or /register are
     accepted only where they are the documented outcome)
  4. no CAPTCHA / block / error wording in the title or visible text
  5. the section's key element exists (e.g. snapshot table on quote pages, result rows on screener
     pages); raw_http pages are checked for their static content or their embedded JSON block
  6. every rendered_dom HTML has its PNG screenshot (>= 5 KB)
  7. every section of docs/finviz/site-inventory.md has at least one fixture or a recorded skip reason
Severity: FAIL = defect or missing artefact; NOTE = expected, documented outcome (shown, not a problem).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

OUT = common.DOCS_DIR / "fixture-health.md"
MIN_HTML = 20_000
MIN_PNG = 5_000
ERROR_PHRASES = ["access denied", "captcha", "attention required", "just a moment", "too many requests",
                 "rate limit exceeded", "403 forbidden", "error 1020", "internal server error",
                 "page not found", "service unavailable", "bad gateway", "request blocked",
                 "unusual traffic", "verify you are human"]
LOG_ALIASES = {"https://finviz.com/stock?t=MSFT&p=d": ["https://finviz.com/quote.ashx?t=MSFT"]}
# documented redirects: section -> (title must contain, note)
EXPECTED_REDIRECT = {
    "pricing": ("Finviz Elite", "Compare tab (ty=p) redirects free users to /elite (elite_only)"),
    "api_and_exports": ("Finviz Elite", "/api-and-exports redirects to /elite (elite_only)"),
    "charts": ("Finviz Elite", "/charts redirects to /elite (elite_only)"),
    "calendar.export": ("Finviz Elite", "export URL redirects to /elite (elite_only)"),
    "portfolio": ("Create a Free Account", "/portfolio redirects to /register (login_required)"),
    "news.media_sources": ("Log in to Finviz", "/media_sources redirects to /login (login_required)"),
}
# documented non-HTML responses: section -> (exact visible body text, note)
EXPECTED_BODY = {
    "screener.export_csv": ('{"status":"success","data":[]}',
                            "export endpoint returns JSON with no rows for a free user (elite_only in effect)"),
}
TITLE_WORDS = {
    "home": ["Finviz"], "screener": ["Screener"], "news.article": [], "news": ["News"],
    "insider.person": ["Insider"], "insider.latest": ["Insider"], "insider.managers": ["Managers"],
    "insider.funds": ["Funds"], "insider.manager_detail": [], "insider.fund_detail": [],
    "groups": ["Group"], "calendar.earnings_season_preview": ["Earnings"], "calendar.earnings": ["Earnings"],
    "calendar.dividends": ["Dividends"], "calendar.economic": ["Economic"], "maps.bubbles": ["Bubbles"],
    "maps": ["Map"], "futures.performance": ["Futures"], "futures": ["Futures"], "market.index": ["SPX"],
    "forex": ["Forex"], "crypto": ["Crypto"], "help": ["Help"],
}
INVENTORY_MAP = {
    "screener": ["screener.views"], "screener.signals": ["screener.views"], "screener.sort": ["screener.views"],
    "quote": ["quote.overview"], "quote.financials.statements": ["quote.overview"], "quote.compare": ["pricing"],
    "futures.performance": ["futures.performance"],
}
SKIP_REASONS = {
    "account": "not loaded: no login in this project (the /register page reached from /portfolio is the portfolio fixture)",
    "corporate": "static corporate pages (P3): listed only, no data",
    "alerts": "no free URL exists (Elite feature per pricing table)",
    "backtests": "not found anywhere on the site",
}


def soup_text(html: str) -> tuple[BeautifulSoup, str, str]:
    s = BeautifulSoup(html, "lxml")
    title = s.title.get_text(" ", strip=True) if s.title else ""
    v = BeautifulSoup(html, "lxml")
    for t in v(["script", "style", "noscript", "iframe", "svg"]):
        t.decompose()
    return s, title, re.sub(r"\s+", " ", v.get_text(" "))


def header_table(s, words) -> list:
    return [t for t in s.find_all("table") if t.find("tr") and all(w in t.find("tr").get_text(" ") for w in words)]


def page_block(s):
    """The new screener page's JSON block (data/rows, data/totalCount), or None."""
    for sc in s.find_all("script", type="application/json"):
        text = sc.string or ""
        if '"totalCount"' in text:
            try:
                block = json.loads(text)
            except ValueError:
                return None
            if isinstance(block.get("data"), dict) and isinstance(block["data"].get("rows"), list):
                return block
    return None


def key_check(e: dict, s: BeautifulSoup, text: str) -> tuple[bool, str, str]:
    """Return (ok, description, severity-if-not-ok)."""
    sec, raw = e["section_id"], e["kind"] == "raw_http"
    q = parse_qs(urlparse(e.get("final_url") or e["url"]).query)
    n = lambda sel: len(s.select(sel))  # noqa: E731
    if sec in EXPECTED_REDIRECT:
        if sec == "portfolio":
            return ("Create a Free Account" in text, "register form text", "FAIL")
        if sec == "news.media_sources":
            return (n("form") >= 1, "login form", "FAIL")
        return (n("table.js-comparison-table") >= 1, "Free vs Elite comparison table", "FAIL")
    if sec.startswith("quote."):
        snap = n("table.snapshot-table2 td")
        if raw or sec in ("quote.overview", "quote.chart_variant") or e["name"] == "spy":
            return (snap >= 100, f"snapshot cells = {snap}", "FAIL")
        if sec == "quote.short_interest":
            c = len(s.select("table.financials-table tr"))
            return (c >= 2, f"short-interest table rows = {c}", "FAIL")
        empty = re.search(r"(Dividends|Forecast data|Options|Revenue data|Earnings data) (are|is) not available for this stock", text)
        if sec in ("quote.financials", "quote.revenue", "quote.dividends", "quote.forecast") or e["name"] == "spy_dividends":
            c = n("table.financials-table")
            if c == 0 and empty:
                return (False, f"empty state shown: '{empty[0]}'", "NOTE")
            return (c >= 1, f"financials-table count = {c}", "FAIL")
        if sec in ("quote.options", "quote.options_volatility"):
            if empty:
                return (False, f"empty state shown: '{empty[0]}'", "NOTE")
            tb = header_table(s, ["Strike"]) + header_table(s, ["Contract Name"]) + header_table(s, ["Expiry"])
            rows = max((len(t.find_all("tr")) for t in tb), default=0)
            return (rows >= 2, f"option chain rows = {rows}", "FAIL")
        if sec == "quote.filings":
            c = n("a[href*='sec.gov']")
            return (c >= 1, f"sec.gov links = {c}", "FAIL")
    if sec.startswith("screener"):
        if raw or sec == "screener.filters" and not s.select("#screener-total"):
            pass
        block = page_block(s)       # the screener page since 2026-10-21 (/screener/stocks, /screener/etf): JSON block
        if sec == "screener.filters":
            c = n("select[data-filter]")
            if c == 0 and block is not None:
                c = len((block.get("filters") or {}).get("filters") or [])
                return (c >= 1, f"filters in the page's JSON block = {c}", "FAIL")
            return (c >= 1, f"filter selects = {c}", "FAIL")
        if (q.get("v") or [""])[0] == "711":  # Maps view: a canvas map instead of the result table
            c = n("canvas")
            return (c >= 1, f"map canvas = {c}", "FAIL")
        tot = s.select_one("#screener-total")
        rows = n("a.tab-link") + n("[data-boxover-ticker]") + n("img[src*='chart']") + n("canvas")
        if tot is None and block is not None:
            count = s.select_one(".fv-table_toolbar-count")
            json_rows = len(block["data"]["rows"])
            return (count is not None and json_rows >= 1, f"total ({'yes' if count else 'no'}) and rows in the page's "
                    f"JSON block = {json_rows}", "FAIL")
        return (bool(tot) and rows >= 1, f"#screener-total={'yes' if tot else 'no'}, result items = {rows}", "FAIL")
    if sec == "home":
        c = n("table")
        return (c >= 20, f"tables = {c}", "FAIL")
    if sec == "news.article":
        return (len(text) >= 3000, f"visible text chars = {len(text)}", "FAIL")
    if sec.startswith("news"):
        c = n("table.styled-table-new tr")
        return (c >= 10, f"news rows = {c}", "FAIL")
    if sec in ("insider.latest", "insider.person"):
        tb = header_table(s, ["Relationship"])
        rows = max((len(t.find_all("tr")) for t in tb), default=0)
        return (rows >= 3, f"transaction rows = {rows}", "FAIL")
    if sec in ("insider.managers", "insider.funds"):
        if raw:
            return (bool(s.find("script", id="route-init-data")), "route-init-data block", "FAIL")
        c = n("a[href*='/insidertrading/managers/'], a[href*='/insidertrading/funds/']")
        return (c >= 5, f"manager/fund links = {c}", "FAIL")
    if sec in ("insider.manager_detail", "insider.fund_detail"):
        c = n("a[href*='stock?t=']") + n("a[href*='/stock?t=']")
        return (c >= 5, f"holding ticker links = {c}", "FAIL")
    if sec == "groups":
        if raw:
            return ("FinvizInitGroupsPerformance" in str(s), "inline groups data", "FAIL")
        v = (q.get("v") or ["210"])[0]
        if v in ("110", "120", "140", "150", "160"):
            c = max((len(t.find_all("tr")) for t in header_table(s, ["Name"])), default=0)
            return (c >= 5, f"group table rows = {c}", "FAIL")
        c = n("svg") + n("canvas") + n("img")
        return (c >= 1, f"visual elements (svg/canvas/img) = {c}", "FAIL")
    if sec.startswith("calendar."):
        if raw:
            return (bool(s.find("script", id="route-init-data")), "route-init-data block", "FAIL")
        if sec == "calendar.earnings_season_preview":
            c = n("a[href*='stock?t=']")
            return (c >= 10, f"ticker links = {c}", "FAIL")
        rows = sum(len(t.find_all("tr")) for t in s.select("table.styled-table-new"))
        if rows < 2 and "No results match your selected date" in text:
            return (False, "table empty: 'No results match your selected date.'", "NOTE")
        return (rows >= 2, f"calendar rows = {rows}", "FAIL")
    if sec in ("maps", "maps.bubbles"):
        c = n("canvas") + n("svg")
        return (raw or c >= 1, "raw: title only" if raw else f"canvas/svg = {c}", "FAIL")
    if sec in ("futures", "forex", "crypto", "futures.performance", "market.index"):
        if raw:
            return (bool(s.find("script", id=re.compile(r"init-data$"))), "*-init-data block", "FAIL")
        c = n("a[href*='t=']") + n("canvas")
        return (c >= 3, f"instrument links + canvas = {c}", "FAIL")
    if sec == "help":
        return (len(text) >= 500, f"visible text chars = {len(text)}", "FAIL")
    return (True, "no specific key element defined", "NOTE")


def recorded_status(e: dict, log_rows: list[dict], net_lines: list[str]):
    if e.get("http_status") is not None:
        return e["http_status"], "manifest"
    urls = [e["url"], e.get("final_url")] + LOG_ALIASES.get(e["url"], [])
    for r in reversed(log_rows):
        if r["url"] in urls:
            return r["status"], f"mapping-requests.log ({r['source']})"
    for ln in net_lines:
        if f"[GET] {e['url']} =>" in ln:
            m = re.search(r"=> \[(\d+)\]", ln)
            if m:
                return m[1], "MCP network listing"
    return None, "not recorded"


def main() -> int:
    manifest = json.loads((common.FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8"))
    log_rows = common.read_mapping_log()  # frozen, mapping sources only (gateway rows say nothing about fixtures)
    net_lines = common.MAPPING_NET_PATH.read_text(encoding="utf-8").splitlines()
    rows, problems, notes = [], [], []
    for key, e in sorted(manifest.items(), key=lambda kv: kv[1]["html"]):
        path = common.ROOT / e["html"]
        issues, nts = [], []
        status, src = recorded_status(e, log_rows, net_lines)
        if str(status) != "200":
            issues.append(f"HTTP status {status} ({src})")
        if not path.exists():
            issues.append("file missing")
            rows.append((e, status, 0, "", "-", "-", "-", issues, nts))
            problems.append((e, issues))
            continue
        size = path.stat().st_size
        title, key_desc, png_desc = "", "-", "n/a"
        if path.suffix == ".json":
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
                ok = d not in (None, {}, []) and size > 2
                key_desc = f"valid JSON ({type(d).__name__})"
                if not ok:
                    issues.append("empty JSON")
            except json.JSONDecodeError:
                issues.append("invalid JSON")
        else:
            s, title, text = soup_text(path.read_text(encoding="utf-8"))
            if e["section_id"] in EXPECTED_BODY:
                want, note = EXPECTED_BODY[e["section_id"]]
                if text.strip() == want:
                    nts.append(f"expected response: {note}")
                else:
                    issues.append(f"unexpected body for {e['section_id']} ({len(text)} chars)")
                png = common.ROOT / e["png"] if e.get("png") else None
                png_desc = "ok" if png and png.exists() and png.stat().st_size >= 1000 else "missing"
                if png_desc != "ok":
                    issues.append("PNG screenshot missing")
                rows.append((e, status, size, title, "documented JSON body", png_desc, src, issues, nts))
                if issues:
                    problems.append((e, issues))
                if nts:
                    notes.append((e, nts))
                continue
            if size < MIN_HTML:
                issues.append(f"HTML too small ({size} bytes)")
            low = (title + " " + text).lower()
            hits = [p for p in ERROR_PHRASES if p in low]
            if hits:
                issues.append(f"error/block wording: {hits}")
            sec = e["section_id"]
            if sec in EXPECTED_REDIRECT:
                want, note = EXPECTED_REDIRECT[sec]
                if want not in title:
                    issues.append(f"title {title!r} lacks {want!r}")
                else:
                    nts.append(f"expected redirect: {note}")
            else:
                t = (parse_qs(urlparse(e["url"]).query).get("t") or [None])[0]
                words = [t] if sec.startswith("quote.") and t and "," not in t else next(
                    (w for k, w in sorted(TITLE_WORDS.items(), key=lambda kv: -len(kv[0])) if sec.startswith(k)), [])
                missing = [w for w in words if w.lower() not in title.lower()]
                if missing or not title:
                    issues.append(f"title {title!r} lacks {missing or 'any text'}")
            ok, key_desc, sev = key_check(e, s, text)
            if not ok:
                (issues if sev == "FAIL" else nts).append(f"key element: {key_desc}")
            if e["kind"] == "rendered_dom":
                png = common.ROOT / e["png"] if e.get("png") else None
                if (not png or not png.exists()) and e.get("png_note"):
                    nts.append(f"no screenshot: {e['png_note']}")          # a documented exception (manifest)
                    png_desc = "none (documented)"
                elif not png or not png.exists():
                    issues.append("PNG screenshot missing")
                    png_desc = "missing"
                elif png.stat().st_size < MIN_PNG:
                    issues.append(f"PNG too small ({png.stat().st_size} bytes)")
                    png_desc = "too small"
                else:
                    png_desc = "ok"
        rows.append((e, status, size, title, key_desc, png_desc, src, issues, nts))
        if issues:
            problems.append((e, issues))
        if nts:
            notes.append((e, nts))
    # inventory coverage
    inv = []
    have = {e["section_id"] for e in manifest.values()}
    for ln in (common.DOCS_DIR / "site-inventory.md").read_text(encoding="utf-8").splitlines():
        m = re.match(r"\|\s*`([a-z0-9_.]+)`", ln)
        if not m or "| section_id |" in ln:
            continue
        sid = m[1]
        targets = INVENTORY_MAP.get(sid, [sid])
        found = [t for t in targets if t in have]
        if found:
            inv.append((sid, "fixture", ", ".join(found)))
        elif sid in SKIP_REASONS:
            inv.append((sid, "skipped", SKIP_REASONS[sid]))
        else:
            inv.append((sid, "MISSING", "no fixture and no recorded skip reason"))
    inv_missing = [x for x in inv if x[1] == "MISSING"]

    fail = bool(problems or inv_missing)
    L = ["# Fixture health check", "",
         f"Generated by `scripts/mapping/check_fixtures.py` on {common._now().isoformat(timespec='seconds')} "
         "(no page loads; reads `fixtures/finviz/manifest.json`, the fixture files and the frozen mapping logs "
         "in `docs/history/`).", "",
         f"**Result: {'PROBLEMS FOUND' if fail else 'NO PROBLEMS'}** — {len(manifest)} fixtures, "
         f"{len(problems)} with problems, {len(notes)} with notes; inventory sections without fixture or "
         f"skip reason: {len(inv_missing)}.", ""]
    L += ["## 1. Problems (FAIL)", ""]
    if not problems and not inv_missing:
        L.append("None.")
    for e, iss in problems:
        L.append(f"- `{e['html']}` [{e['kind']}{', state ' + e['state'] if e.get('state') else ''}]: " + "; ".join(iss))
    for sid, _, why in inv_missing:
        L.append(f"- inventory section `{sid}`: {why}")
    L += ["", "## 2. Notes (expected, documented outcomes — not problems)", ""]
    L += [f"- `{e['html']}`: " + "; ".join(n) for e, n in notes] or ["None."]
    L += ["", "## 3. Inventory coverage", "", "| Inventory section | Coverage | Fixture sections / reason |", "|---|---|---|"]
    L += [f"| `{a}` | {b} | {c} |" for a, b, c in inv]
    L += ["", "## 4. All fixtures", "",
          "| Fixture | Kind | State | HTTP (source) | Size (bytes) | Title | Key element | PNG | Result |",
          "|---|---|---|---|---|---|---|---|---|"]
    for e, status, size, title, kd, pd, src, iss, nts in rows:
        res = "FAIL" if iss else ("note" if nts else "ok")
        L.append(f"| `{e['html'].replace('fixtures/finviz/', '')}` | {e['kind']} | {e.get('state') or ''} | {status} ({src}) | "
                 f"{size:,} | {title[:50].replace('|', '/')} | {kd} | {pd} | {res} |")
    OUT.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(common.ROOT)}: {len(manifest)} fixtures, {len(problems)} with problems, "
          f"{len(notes)} notes, {len(inv_missing)} inventory sections missing -> {'FAIL' if fail else 'PASS'}")
    common.log_run("check_fixtures.py", len(manifest) - len(problems),
                   [f"{e['html']}: {'; '.join(i)}" for e, i in problems] + [f"inventory {s}: {w}" for s, _, w in inv_missing])
    return 1 if fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
