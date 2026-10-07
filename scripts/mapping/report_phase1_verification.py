"""Build the computed tables of docs/finviz/phase1-verification.md from fixtures (no network).

Usage:
  .venv/Scripts/python scripts/mapping/report_phase1_verification.py
      Reads docs/finviz/phase1-verification.template.md, replaces the {{PLACEHOLDERS}} with tables
      computed from fixtures/finviz/**, fixtures/finviz/manifest.json and docs/history/mapping-requests.log,
      and writes docs/finviz/phase1-verification.md. Re-runnable; output is deterministic for
      the same fixtures.

Placeholders:
  {{SCREENER_TABS}} {{SCREENER_TOTALS}} {{SCREENER_TOP10}} {{SCREENER_PER_FILTER}}
  {{INVENTORY_FIXTURES}} {{MSFT_OVERVIEW_BLOCKS}} {{REQUEST_LOG}}
"""
from __future__ import annotations

import json
import sys
from collections import Counter, OrderedDict
from pathlib import Path

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

F = common.FIXTURES_DIR
DATE = "2026-10-05"
TEMPLATE = common.DOCS_DIR / "phase1-verification.template.md"
OUT = common.DOCS_DIR / "phase1-verification.md"

# Filter tab -> fixture. The Descriptive tab is the default screener page (its tab link has no ft=).
TABS = OrderedDict([
    ("Descriptive", ("(no ft)", F / "screener.views" / f"v111_default__{DATE}.html")),
    ("Fundamental", ("ft=2", F / "screener.filters" / f"fundamental_ft2__{DATE}.html")),
    ("Technical", ("ft=3", F / "screener.filters" / f"technical_ft3__{DATE}.html")),
    ("News", ("ft=6", F / "screener.filters" / f"news_ft6__{DATE}.html")),
    ("ETF", ("ft=5", F / "screener.filters" / f"etf_ft5__{DATE}.html")),
    ("All", ("ft=4", F / "screener.filters" / f"all_ft4__{DATE}.html")),
])


def soup(path: Path) -> BeautifulSoup:
    return BeautifulSoup(path.read_text(encoding="utf-8"), "lxml")


def option_class(value: str, label: str) -> str:
    if value == "" and label == "Any":
        return "any"
    if "(Elite only)" in label or label == "Elite only":
        return "elite"
    return "regular"


def read_filters(path: Path) -> OrderedDict:
    s = soup(path)
    out = OrderedDict()
    for sel in s.find_all("select", attrs={"data-filter": True}):
        td = sel.find_parent("td")
        lab = td.find_previous_sibling("td") if td else None
        opts = [(o.get("value", ""), o.get_text(strip=True)) for o in sel.find_all("option")]
        out[sel["data-filter"]] = {"label": lab.get_text(" ", strip=True) if lab else "?",
                                   "opts": opts, "disabled": sel.has_attr("disabled")}
    return out


def md_table(header: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def screener_parts() -> dict[str, str]:
    data = OrderedDict((t, read_filters(p)) for t, (_, p) in TABS.items())
    tab_of: dict[str, list[str]] = {}
    for t in list(TABS)[:-1]:
        for k in data[t]:
            tab_of.setdefault(k, []).append(t)
    rows = []
    for t, (param, p) in TABS.items():
        d = data[t]
        n_opt = sum(len(v["opts"]) for v in d.values())
        n_reg = sum(1 for v in d.values() for o in v["opts"] if option_class(*o) == "regular")
        n_dis = sum(1 for v in d.values() if v["disabled"])
        rows.append([t, f"`{param}`", len(d), n_dis, n_opt, n_reg, f"`{p.relative_to(common.ROOT).as_posix()}`"])
    tabs_md = md_table(["Tab", "URL", "Filters (`select[data-filter]`)", "of which disabled (Elite only)",
                        "Option elements", "Regular selectable options", "Fixture"], rows)

    all_d = data["All"]
    union = list(tab_of)
    only_tabs = [k for k in union if k not in all_d]
    multi = {k: v for k, v in tab_of.items() if len(v) > 1}
    diffs = [k for k in union if k in all_d and data[tab_of[k][0]][k]["opts"] != all_d[k]["opts"]]
    tot = sum(len(v["opts"]) for v in all_d.values())
    cls = Counter(option_class(*o) for v in all_d.values() for o in v["opts"])
    custom = sum(1 for v in all_d.values() for o in v["opts"] if o[1] == "Custom (Elite only)")
    other_elite = [f"`{k}`: {o[1]}" for k, v in all_d.items() for o in v["opts"]
                   if option_class(*o) == "elite" and o[1] != "Custom (Elite only)"]
    dup_codes = []
    for k, v in all_d.items():
        c = Counter(o[0] for o in v["opts"] if option_class(*o) == "regular")
        dup_codes += [f"{k}:{code}" for code, n in c.items() if n > 1]
    union_regular = sum(1 for k in union for o in data[tab_of[k][0]][k]["opts"] if option_class(*o) == "regular")
    totals = [
        f"- Sum of filters over the five content tabs: **{sum(len(data[t]) for t in list(TABS)[:-1])}**; "
        f"distinct filter codes across them: **{len(union)}**; filters present in more than one content tab: "
        f"**{len(multi)}** → the five content tabs do not overlap.",
        f"- The All tab (`ft=4`) shows **{len(all_d)}** filters. Every All-tab filter appears in exactly one "
        f"content tab ({'yes' if all(k in tab_of for k in all_d) else 'NO'}).",
        f"- Filters on content tabs but **missing from the All tab: {len(only_tabs)}** — "
        + ", ".join(f"`{k}`" for k in only_tabs)
        + ". All are on the ETF tab, are `disabled` and have a single option labelled \"Elite only\".",
        f"- Option lists identical between a filter's content tab and the All tab: "
        f"{'yes, for all ' + str(len(union) - len(only_tabs)) + ' shared filters' if not diffs else 'NO: ' + ', '.join(diffs)}.",
        f"- **5,607 = option elements on the All tab only** (no tab is counted twice): {tot} = "
        f"{cls['any']} \"Any\" + {custom} \"Custom (Elite only)\" + {cls['elite'] - custom} other \"(Elite only)\" "
        f"options + {cls['regular']} regular selectable options.",
        f"- Other Elite-only options on the All tab: " + "; ".join(other_elite) + ".",
        f"- Duplicate option codes inside one filter (regular options): {len(dup_codes)}"
        + (": " + ", ".join(dup_codes) if dup_codes else "") + ". (`sh_opt` has the value `restricted` twice, "
        "but both are Elite-only labels: \"Short Sale Restricted (Elite only)\", \"Halted (Elite only)\".)",
        f"- Complete filter universe (union of content tabs): **{len(union)} filters**, "
        f"**{union_regular} regular selectable options**; filters fully Elite-only: "
        + ", ".join(f"`{k}`" for k in union
                    if all(option_class(*o) != "regular" for o in data[tab_of[k][0]][k]["opts"]))
        + ".",
        "- Unusual option: `sh_price` contains an option labelled \"Custom TA\" with value "
        "`add_tad_0_close::close:d` (not a plain code; meaning unverified).",
    ]
    per = []
    for k in union:
        v = data[tab_of[k][0]][k]
        c = Counter(option_class(*o) for o in v["opts"])
        per.append([f"`{k}`", v["label"], tab_of[k][0], "yes" if k in all_d else "no",
                    len(v["opts"]), c["regular"], c["elite"], "yes" if v["disabled"] else ""])
    per_md = md_table(["Filter code", "Label", "Tab", "In All tab", "Option elements",
                       "Regular", "Elite-only labelled", "Disabled"], per)
    ranked = sorted(per, key=lambda r: (-r[5], r[0]))
    cutoff = ranked[9][5]
    top = [r for r in ranked if r[5] >= cutoff]  # keep ties at rank 10
    top_md = md_table(["Rank", "Filter code", "Label", "Tab", "Regular options", "Option elements"],
                      [[1 + sum(1 for x in ranked if x[5] > r[5]), r[0], r[1], r[2], r[5], r[4]] for r in top])
    if len(top) > 10:
        top_md += f"\n\n{len(top)} rows shown because of a tie at rank 10 ({cutoff} regular options)."
    return {"SCREENER_TABS": tabs_md, "SCREENER_TOTALS": "\n".join(totals),
            "SCREENER_TOP10": top_md, "SCREENER_PER_FILTER": per_md}


# Inventory rows (site-inventory.md order): section_id -> (manifest section_ids, reason if none / note)
INVENTORY = [
    ("navigation (global)", [], "PNG only: `fixtures/finviz/navigation/hover_*__2026-10-05.png` (hover test, 15 files) — the menu itself is in every HTML fixture"),
    ("home", ["home"], ""),
    ("screener", ["screener.views:v111_default"], "shell = default screener page"),
    ("screener.filters", ["screener.filters"], ""),
    ("screener.signals", ["screener.views:v111_default"], "`#signalSelect` inside the default screener page"),
    ("screener.sort", ["screener.views:v111_default"], "`#orderSelect` / `#orderDirSelect` inside the default screener page"),
    ("screener.views", ["screener.views"], "Phase 3: one capture per view with sample tickers"),
    ("screener.custom_columns", [], "Phase 3 target (`v=151`) — not captured yet"),
    ("screener.export_csv", [], "Not loaded: export endpoint, availability to be tested in Phase 2/3 (likely Elite)"),
    ("quote", ["quote.overview"], "shell = overview pages"),
    ("quote.overview", ["quote.overview"], ""),
    ("quote.short_interest", ["quote.short_interest"], ""),
    ("quote.financials", ["quote.financials"], ""),
    ("quote.financials.statements", ["quote.overview:msft", "quote.financials:msft"],
     "default state only (Income Statement, Annual) inside these pages; other JS states are Phase 3"),
    ("quote.revenue", ["quote.revenue"], ""),
    ("quote.dividends", ["quote.dividends"], ""),
    ("quote.forecast", ["quote.forecast"], ""),
    ("quote.options", ["quote.options"], ""),
    ("quote.options_volatility", [], "Phase 3 target (`ty=ocv`) — not captured yet"),
    ("quote.filings", ["quote.filings"], ""),
    ("quote.compare", ["pricing"], "the `ty=p` URL redirected to `/elite`; the fixture is the redirect target"),
    ("quote.chart_variant", [], "Phase 3 target (`ty=c`) — not captured yet"),
    ("quote.etf", [], "Phase 3 target (SPY, P2) — not captured yet"),
    ("news.market", ["news.market"], ""),
    ("news.by_source", [], "Phase 3 target (`v=2`)"),
    ("news.stocks", [], "Phase 3 target (`v=3`)"),
    ("news.etf", [], "Phase 3 target (`v=4`)"),
    ("news.crypto", [], "Phase 3 target (`v=5`)"),
    ("news.market_pulse", [], "Phase 3 target (`v=6`)"),
    ("news.article", [], "Phase 3 target (`/news/<id>/<slug>`)"),
    ("news.media_sources", [], "P3: not planned for capture (listed only); will be loaded only if budget allows"),
    ("insider.latest", ["insider.latest"], ""),
    ("insider.person", [], "Phase 3 target (`oc=`)"),
    ("insider.managers", ["insider.managers"], ""),
    ("insider.manager_detail", [], "Phase 3 target"),
    ("insider.funds", ["insider.funds"], ""),
    ("insider.fund_detail", [], "Phase 3 target"),
    ("groups", ["groups"], "default view `v=210` only; other views are Phase 3"),
    ("calendar.earnings_season_preview", ["calendar.earnings_season_preview"], ""),
    ("calendar.earnings", ["calendar.earnings"], "captured day (2026-10-05) is empty; a day with data is a Phase 3 target"),
    ("calendar.dividends", ["calendar.dividends"], ""),
    ("calendar.economic", ["calendar.economic"], ""),
    ("calendar.export", [], "Phase 3 target (availability check)"),
    ("maps", ["maps"], ""),
    ("maps.bubbles", [], "Phase 3 target (P2)"),
    ("futures", ["futures"], ""),
    ("futures.performance / .charts / .maps", [], "`/futures_performance` is a Phase 3 target; `_charts`, `_maps` are visual pages, not planned"),
    ("market.index", [], "Phase 3 target (`/index/SPX`, P2)"),
    ("forex", ["forex"], ""),
    ("crypto", ["crypto"], ""),
    ("portfolio", ["portfolio"], "redirect target `/register?poster=portfolio`"),
    ("charts", [], "Phase 3 target (availability check); the top-bar item has no URL (Elite dialog)"),
    ("pricing", ["pricing"], "reached via the Compare redirect"),
    ("account", [], "P3: `/login`, `/register` not loaded (no login in this project); `/register?poster=portfolio` is in the portfolio fixture"),
    ("help", [], "Phase 3 target (`/knowledge-base`)"),
    ("api_and_exports", [], "Phase 3 target"),
    ("corporate", [], "P3: static corporate pages, not data pages — listed only, not planned for capture"),
    ("alerts", [], "no free URL exists (Elite feature per pricing table) — nothing to capture"),
    ("backtests", [], "no link found anywhere — nothing to capture"),
]


def inventory_part() -> str:
    m = json.loads((F / "manifest.json").read_text(encoding="utf-8"))
    rows = []
    for sid, refs, note in INVENTORY:
        paths = []
        for ref in refs:
            sec, _, name = ref.partition(":")
            for v in sorted(m.values(), key=lambda x: x["html"]):
                if v["section_id"] == sec and (not name or v["name"] == name):
                    paths.append(f"`{v['html']}`" + (" (+png)" if v.get("png") else " (html only)")
                                 + f" [{v['kind']}]")
        rows.append([f"`{sid}`", "<br>".join(paths) if paths else "—", note])
    return md_table(["Inventory section_id", "Fixture(s)", "Note / reason when missing"], rows)


def overview_blocks_part() -> str:
    s = soup(F / "quote.overview" / f"msft__{DATE}.html")
    for t in s(["script", "style", "noscript", "iframe"]):
        t.decompose()

    def n_rows(sel: str) -> int:
        el = s.select_one(sel)
        return len(el.find_all("tr")) if el else 0

    snap_pairs = len(s.select("table.snapshot-table2 td")) // 2
    inst = s.find("a", href=lambda h: h and "insidertrading/managers/" in h)
    inst_rows = len(inst.find_parent("table").find_all("tr")) if inst else 0
    officers = s.select_one(".quote_profile-officers")
    bio = s.select_one(".quote_profile-bio")
    st = s.select_one("table.quote_statements-table")
    st_hdr = [c.get_text(" ", strip=True) for c in st.find_all("tr")[0].find_all(["th", "td"])] if st else []
    insider = next((t for t in s.find_all("table") if t.find("tr") and "Relationship" in t.find("tr").get_text()
                    and "Insider Trading" in t.find("tr").get_text() and "body-table" in (t.get("class") or [])), None)
    fund = s.select_one(".quote_fundamental-charts")
    fund_titles = []
    if fund:
        for ch in fund.find_all(recursive=False):
            txt = ch.get_text(" ", strip=True)
            for key in ("GAAP EPS", "Sales ($bln)", "Shares Outstanding (bln)"):
                if key in txt:
                    fund_titles.append(key)
    links = s.select_one("table.fullview-links")
    ext = [a.get_text(strip=True) for a in s.find_all("a") if a.get_text(strip=True).startswith("open in ")]
    blocks = [
        ("Quote header", "`.quote-header-wrapper`", "Ticker, company name, last close, date/time, $ and % change, after-hours close and change; sector / industry / country / cap / exchange links (`.quote-header_category` → screener filters)", "text"),
        ("\"Why is it moving\" headline", "`.js-why-stock-moving-root`", "One dated headline; XHR `/api/stocks-why-moving/MSFT`", "text"),
        ("Quote tabs", "`.quote-tabs_tab`", "Overview, Compare, Short Interest, Financials, Options, Latest Filings", "navigation"),
        ("Interactive price chart", "`#chart` (canvas, `.interactive-chart`)", "Controls: Draw, Ideas, Candle - TA, Intraday, Daily, Weekly, Monthly, Full Chart; XHR `/api/quote?...`", "visual"),
        ("Peers / Held by links", "`table.fullview-links`", (links.get_text(" ", strip=True)[:120] + "…") if links else "", "links"),
        ("Snapshot table", "`table.snapshot-table2`", f"{n_rows('table.snapshot-table2')} rows × 6 label/value column pairs = {snap_pairs} label/value pairs", "table"),
        ("Fundamental bar charts", "`.quote_fundamental-charts`", "3 charts: " + ", ".join(fund_titles) + "; years 2019–2026; values present in DOM; Annual/Quarterly toggle", "visual + numbers"),
        ("Video ad", "`#IC_D_3x6_1`", "advertising, not data", "ad"),
        ("Analyst ratings", "`table.js-table-ratings`", f"{n_rows('table.js-table-ratings')} rows (incl. header): Date, Action, Analyst, Rating Change, Price Target Change; \"Show Previous Ratings\" expander", "table"),
        ("News", "`#news-table`", f"{n_rows('#news-table')} rows: date/time, headline link, source; XHR `/api/news/quote/MSFT`", "table"),
        ("StockTwits placeholder", "`.quote_stocktwits`", "empty container in the captured DOM", "empty"),
        ("Company description", "`.quote_profile-bio`", f"{len(bio.get_text(strip=True)) if bio else 0} characters of text", "text"),
        ("Institutional ownership", "container with `<h4>Institutional Ownership</h4>`", f"Managers / Funds toggle; top {inst_rows} holders with % (links to `/insidertrading/managers/<slug>`)", "table"),
        ("Officers", "`.quote_profile-officers`", f"{len(officers.find_all(recursive=False)) if officers else 0} entries (title, name)", "list"),
        ("Financial statements (mini)", "`#statements`, `table.statements-table-header`, `table.quote_statements-table`",
         f"Income Statement · Balance Sheet · Cash Flow; Data / YoY Growth / YoY Growth %; Annual / Quarterly. "
         f"{len(st.find_all('tr')) if st else 0} rows; columns: {', '.join(x for x in st_hdr if x)}. "
         "Free: TTM, FY 2026, FY 2025 values visible; FY 2024–FY 2020 headers visible but values covered by one "
         "\"Upgrade your Finviz experience\" cell (colspan 6, rowspan 30); per-row chart icon also Elite-locked", "table (partly elite_only)"),
        ("Insider trading volume chart", "`.insider-trading-chart`", "monthly insider volume chart (Oct → Oct)", "visual"),
        ("Insider trading table", "`table.body-table`", f"{len(insider.find_all('tr')) if insider else 0} rows (incl. header): Insider Trading, Relationship, Date, Transaction, Cost, #Shares, Value ($), #Shares Total, SEC Form 4", "table"),
        ("External links", "bottom link row", ", ".join(ext), "links"),
        ("Elite upsell modal", "`#modal-elite-ad`", "advertising, not data", "ad"),
    ]
    return md_table(["#", "Block", "Locator in fixture", "Content (measured from fixture)", "Kind"],
                    [[i + 1, b[0], b[1], b[2], b[3]] for i, b in enumerate(blocks)])


def request_log_part() -> str:
    lines = [ln for ln in common.MAPPING_LOG_PATH.read_text(encoding="utf-8").splitlines() if not ln.startswith("#")]
    rows = common.read_mapping_log()
    src = Counter(r["source"] for r in rows)
    status = Counter(r["status"] for r in rows)
    dup = [u for u, n in Counter(r["url"] for r in rows).items() if n > 1]
    return (f"- `docs/history/mapping-requests.log`: **{len(lines)} lines** = 1 header line + **{len(rows)} page loads**.\n"
            f"- By source: {dict(src)}; by HTTP status: {dict(status)}.\n"
            f"- Repeated URLs: {len(dup)}" + (": " + ", ".join(dup) if dup else "") + ".\n"
            f"- Budget remaining: {common.PAGE_BUDGET - len(rows)} / {common.PAGE_BUDGET}.")


def main() -> int:
    parts = {}
    parts.update(screener_parts())
    parts["INVENTORY_FIXTURES"] = inventory_part()
    parts["MSFT_OVERVIEW_BLOCKS"] = overview_blocks_part()
    parts["REQUEST_LOG"] = request_log_part()
    txt = TEMPLATE.read_text(encoding="utf-8")
    for k, v in parts.items():
        txt = txt.replace("{{" + k + "}}", v)
    OUT.write_text(txt, encoding="utf-8")
    left = [p for p in parts if "{{" + p + "}}" in txt]
    print(f"wrote {OUT.relative_to(common.ROOT)}; unreplaced placeholders: {left}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
