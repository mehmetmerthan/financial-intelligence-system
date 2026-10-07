"""Fixtures -> catalog/sections/<section_id>.json (field records, brief §5.3) + catalog/index.json.

Usage:
  .venv/Scripts/python scripts/mapping/extract_fields.py            # write the catalog
  .venv/Scripts/python scripts/mapping/extract_fields.py --dump F   # also write all extracted labels to F
      (JSON: section_id, label, auto key, examples) - used to author config/glossary/*.yaml

Inputs: config/field_blocks.yaml (where each block is), config/glossary/*.yaml (keys, types,
categories, units, availability, EN/TR descriptions), catalog/screener/columns.json (cross-references),
rendered_dom fixtures. Labels and example values are read programmatically from the VISIBLE DOM of the
fixtures; embedded JSON (masked) is never read (owner rule 2026-10-05).

Exit code: 0 = every extracted label has a glossary entry and every block was found;
           1 = failures (missing fixture/table, labels without glossary entry, ...), all listed in the
               summary and in logs/script_runs.log. Records are still written, with status "unverified".
Run order: extract_screener_catalog.py first (this script adds keys, EN/TR descriptions and cross-references to
catalog/screener/columns.json).
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from collections import OrderedDict, defaultdict
from functools import lru_cache
from pathlib import Path

import yaml
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

BLOCKS = common.ROOT / "config" / "field_blocks.yaml"
GLOSSARY_DIR = common.ROOT / "config" / "glossary"
OUT = common.CATALOG_DIR / "sections"
SCREENER_COLUMNS = common.CATALOG_DIR / "screener" / "columns.json"
ROLE_FIELD = {"large": "example_large", "small": "example_small", "nano": "example_nano",
              "etf": "example_etf", "example": "example"}
failures: list[str] = []


# ----------------------------------------------------------------------------- helpers
@lru_cache(maxsize=256)
def page_soup(path: str) -> BeautifulSoup:
    s = BeautifulSoup(Path(path).read_text(encoding="utf-8"), "lxml")
    for t in s(["script", "style", "noscript", "iframe"]):
        t.decompose()
    return s


def fixture_for(page: str, name: str, date: str) -> Path | None:
    if "@" in name:
        name, page = name.split("@", 1)
    p = common.fixture_path(page, name, date)
    if not p.exists():
        failures.append(f"missing fixture {page}/{name}__{date}.html")
        return None
    return p


def txt(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip() if el is not None else ""


def first_row_cells(t) -> list[str]:
    tr = t.find("tr")
    return [txt(c) for c in tr.find_all(["td", "th"])] if tr else []


def find_table(s, locate: dict):
    """First table (without nested tables) whose header row contains every `header_contains` cell exactly."""
    for t in s.select(locate.get("selector", "table")):
        if t.find("table"):
            continue
        head = first_row_cells(t)
        if all(h in head for h in locate.get("header_contains", [])):
            return t
    return None


def snake(label: str) -> str:
    s = label.lower().replace("%", " pct ").replace("&", " and ").replace("#", " num ").replace("/", " ")
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return re.sub(r"_+", "_", s) or "field"


def dedupe(labels: list[str]) -> list[str]:
    seen = defaultdict(int)
    out = []
    for lab in labels:
        seen[lab] += 1
        out.append(lab if seen[lab] == 1 else f"{lab} ({seen[lab]})")
    return out


# ----------------------------------------------------------------------------- value types
PATTERNS = [
    ("range", re.compile(r"^-?[\d,.]+\s*-\s*[\d,.]+$")),
    ("change_arrow", re.compile(r"→")),
    ("percent", re.compile(r"^[-+]?[\d,]*\.?\d+%$")),
    ("number_with_suffix", re.compile(r"^[-+]?[\d,]*\.?\d+[KMBT]$")),
    ("currency", re.compile(r"^-?\$[\d,]*\.?\d+[KMBT]?$")),
    ("date", re.compile(r"^(?:[A-Z][a-z]{2} \d{1,2},? \d{4}|[A-Z][a-z]{2}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}|[A-Z][a-z]{2} \d{1,2})$")),
    ("time", re.compile(r"^\d{1,2}:\d{2}\s?(?:AM|PM)$")),
    ("integer", re.compile(r"^-?[\d,]+$")),
    ("decimal", re.compile(r"^[-+]?[\d,]*\.\d+$")),
]


def infer_type(examples: list[str]) -> str | None:
    vals = [e for e in examples if e and e not in ("-", "—", "N/A")]
    if not vals:
        return None
    types = []
    for v in vals:
        t = next((name for name, rx in PATTERNS if rx.search(v)), "text")
        types.append(t)
    return types[0] if len(set(types)) == 1 else "text"


# ----------------------------------------------------------------------------- generic extractors
LOCKED = "__ELITE_LOCK__"  # free users see a lock icon (link to /elite) instead of the value


def is_locked(c) -> bool:
    return not txt(c) and c.select_one('a[href*="/elite"] use[href*="lock"]') is not None


def ex_pairs(s, block) -> list[tuple[str, str]]:
    tables = s.select(block["locate"]["selector"])  # the snapshot is split into several tables
    if not tables:
        return []
    tds = [td for t in tables for td in t.find_all("td")]
    pairs = [(txt(tds[i]), LOCKED if is_locked(tds[i + 1]) else txt(tds[i + 1])) for i in range(0, len(tds) - 1, 2)]
    labels = dedupe([p[0] for p in pairs])
    return list(zip(labels, [p[1] for p in pairs]))


def pair_tooltips(s, block) -> dict[str, str]:
    """Finviz's own hover text for snapshot labels (data-boxover-html on the label cell)."""
    tds = [td for t in s.select(block["locate"]["selector"]) for td in t.find_all("td")]
    labels = dedupe([txt(tds[i]) for i in range(0, len(tds) - 1, 2)])
    out = {}
    for lab, td in zip(labels, tds[0::2]):
        raw = td.get("data-boxover-html")
        if raw:
            out[lab] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(raw))).strip()
    return out


def cell_value(c) -> str:
    """Visible text of a cell; for link-only cells (no text) the link URL."""
    if is_locked(c):
        return LOCKED
    v = txt(c)
    if not v:
        a = c.find("a", href=True)
        if a:
            v = a["href"]
    if not v:
        # icon-only cells (e.g. economic impact bars): report the icon name
        u = c.select_one("use[href*='#']")
        if u:
            v = "icon:" + u["href"].split("#", 1)[1]
    return v


def clean_ticker(v: str) -> str:
    """Ticker cells also contain the logo letter: 'M MSFT' -> 'MSFT' (only when the letter matches)."""
    m = re.match(r"^([A-Z0-9]) ([A-Z0-9][A-Z0-9.\-]*)$", v or "")
    return m[2] if m and m[2].startswith(m[1]) else v


def ex_columns(s, block) -> list[tuple[str, str]]:
    t = find_table(s, block["locate"])
    if not t:
        return []
    rows = t.find_all("tr")
    hdr = [txt(c) for c in rows[0].find_all(["td", "th"])]
    for i, new_label in (block.get("rename_headers") or {}).items():
        if int(i) < len(hdr):
            hdr[int(i)] = new_label
    data = None
    for r in rows[1:]:
        if block.get("layout") in ("multi_first", "multi_last"):
            break
        cells = r.find_all(["td", "th"])
        if len(cells) >= len(hdr) and any(cell_value(c) for c in cells):
            data = [cell_value(c) for c in cells]
            break
    if data is None and block.get("layout") == "multi_first":
        # first header spans several cells (e.g. 4 tickers + 1 signal): last len(hdr)-1 cells map 1:1
        r = next((r for r in rows[1:] if any(txt(c) for c in r.find_all(["td", "th"]))), None)
        if r is not None:
            cells = [cell_value(c) for c in r.find_all(["td", "th"])]
            k = len(hdr) - 1
            data = [", ".join(x for x in cells[:len(cells) - k] if x)] + cells[len(cells) - k:]
    if block.get("layout") == "multi_last":
        # last header spans several cells (e.g. date + several tickers): first len(hdr)-1 cells map 1:1
        r = next((r for r in rows[1:] if any(txt(c) for c in r.find_all(["td", "th"]))), None)
        if r is not None:
            cells = [cell_value(c) for c in r.find_all(["td", "th"])]
            k = len(hdr) - 1
            data = cells[:k] + [", ".join(x for x in cells[k:] if x)]
    if data is None:
        data = [""] * len(hdr)
    labels = dedupe([h or f"(unlabelled column {i + 1})" for i, h in enumerate(hdr)])
    out = []
    for lab, val in zip(labels, data):
        if lab.startswith("(unlabelled"):
            continue
        out.append((lab, clean_ticker(val) if lab.split(" (")[0] in ("Ticker",) else val))
    return out


def ex_rows(s, block) -> list[tuple[str, str]]:
    t = find_table(s, block["locate"])
    if not t:
        return []
    rows = t.find_all("tr")
    hdr = [txt(c) for c in rows[0].find_all(["td", "th"])]
    # first value column: first header cell after the label column(s) that is non-empty
    vcol = next((i for i, h in enumerate(hdr) if i > 0 and h), 1)
    out = []
    for r in rows[1:]:
        cells = r.find_all(["td", "th"])
        if not cells:
            continue
        lab = txt(cells[0])
        if not lab:
            continue
        val = cell_value(cells[vcol]) if len(cells) > vcol and not cells[vcol].get("colspan") else ""
        out.append((lab, val))
    labels = dedupe([o[0] for o in out])
    return list(zip(labels, [o[1] for o in out])) + [("__value_column__", hdr[vcol] if vcol < len(hdr) else "")]


# ----------------------------------------------------------------------------- custom extractors
def cx_quote_header(s, block):
    h = s.select_one(".quote-header-wrapper")
    if not h:
        return []
    out = [("Ticker", txt(h.select_one("h1"))), ("Company", txt(h.select_one("a.tab-link")))]
    seen = set()
    blocks = []
    for strong in h.select("strong.quote-price_price"):
        box = strong.find_parent(lambda t: t.name == "div" and t.find("span", class_="sr-only") is not None
                                 and "Percentage change" in t.get_text())
        if box is None or id(box) in seen:
            continue
        seen.add(id(box))
        t = txt(box)
        lab = txt(box.find(class_="sr-only")) or ""
        if any(b[0] == lab for b in blocks):
            continue
        m_dt = re.search(re.escape(strong.get_text(strip=True)) + r"\s+(.*?)\s+Dollar change", t)
        m_chg = re.search(r"Dollar change\s+([-+]?[\d.,]+)", t)
        m_pct = re.search(r"Percentage change\s+\(([-+]?[\d.,]+%)\)", t)
        blocks.append((lab, strong.get_text(strip=True), m_dt[1] if m_dt else "", m_chg[1] if m_chg else "",
                       m_pct[1] if m_pct else ""))
    names = ["Main", "Extended"]
    for i, (lab, price, dtm, chg, pct) in enumerate(blocks[:2]):
        n = names[i]
        out += [(f"{n} price label", lab), (f"{n} price", price), (f"{n} price date/time", dtm),
                (f"{n} change $", chg), (f"{n} change %", pct)]
    # category links point at screener filters; the filter prefix says what each link is
    # (ETF headers have no market-cap link, so position alone is not reliable)
    by_prefix = {"sec": "Sector", "ind": "Industry", "geo": "Country", "cap": "Market cap group", "exch": "Exchange"}
    found = {}
    for a in h.select("a.quote-header_category"):
        m = re.search(r"[?&]f=([a-z]+)_", a.get("href", ""))
        if not m or m[1] not in by_prefix:
            raise ValueError(f"quote header category link with unknown filter: {a.get('href')!r}")
        found[by_prefix[m[1]]] = txt(a)
    for lab in by_prefix.values():
        out.append((lab, found.get(lab)))
    return out


def cx_why_moving(s, block):
    w = s.select_one(".js-why-stock-moving-root")
    t = re.sub(r"\s+More$", "", txt(w))  # trailing "More" is the expand link
    if not t:
        return []  # the root exists but is empty when there is no "why is it moving" item
    m = re.match(r"^([A-Z][a-z]{2} \d{2}, \d{1,2}:\d{2} [AP]M)\s+(.*)$", t)
    return [("Date/time", m[1] if m else ""), ("Headline", (m[2] if m else t)[:120])]


def cx_news_rows(s, block):
    t = s.select_one(block["locate"]["selector"])
    if not t:
        return []
    r = next((r for r in t.find_all("tr") if r.find("a", href=True)), None)
    if not r:
        return [("Date/time", ""), ("Headline", ""), ("Source", ""), ("Link", "")]
    tds = r.find_all("td")
    a = r.find("a", href=True)
    src = r.find("span", string=re.compile(r"^\(.*\)$")) or r.select_one(".news-link-right span")
    return [("Date/time", txt(tds[0])), ("Headline", txt(a)[:120]), ("Source", txt(src).strip("()")),
            ("Link", a["href"][:120])]


def cx_profile(s, block):
    bio = s.select_one(".quote_profile-bio")
    off = s.select_one(".quote_profile-officers")
    first = off.find_all(recursive=False)[0] if off and off.find_all(recursive=False) else None
    parts = [txt(x) for x in first.find_all(recursive=False)] if first else []
    return [("Description", (txt(bio)[:100] + "…") if bio and len(txt(bio)) > 100 else txt(bio)),
            ("Officer title", parts[0] if parts else ""), ("Officer name", parts[1] if len(parts) > 1 else "")]


def cx_institutional(s, block):
    a = s.find("a", href=re.compile(r"/insidertrading/(managers|funds)/"))
    if not a:
        return [("Holder name", ""), ("% of shares held", ""), ("Holder link", "")]
    tr = a.find_parent("tr")
    cells = [txt(c) for c in tr.find_all("td")] if tr else []
    return [("Holder name", txt(a)), ("% of shares held", cells[-1] if cells else ""), ("Holder link", a["href"])]


def cx_fundamental_charts(s, block):
    box = s.select_one(".quote_fundamental-charts")
    out = []
    if not box:
        return out
    for ch in box.find_all(recursive=False):
        t = txt(ch)
        m = re.search(r"(GAAP EPS|EPS|Sales \(\$\w+\)|Shares Outstanding \(\w+\))\s+([-\d.,\s]+)$", t)
        title = m[1] if m else t[:30]
        vals = m[2].split() if m else []
        years = re.findall(r"\b(20\d\d|Q\d '\d\d)\b", t)
        key_title = re.sub(r"\s*\(.*\)", "", title)
        out.append((key_title, f"{vals[-1]} ({years[len(vals) - 1] if years and len(years) >= len(vals) else '?'}; unit label '{title}')" if vals else ""))
    return out


def cx_estimate_tables(s, block):
    out = []
    for t in s.select("table.financials-table"):
        head = first_row_cells(t)
        if not head or not head[0].startswith("Currency"):
            continue
        h = t.find_previous(["h2", "h3", "h4"])
        name = txt(h).replace(" Performance and Forecast", "") if h else "?"
        rows = t.find_all("tr")[1:]
        grid = {txt(r.find(["td", "th"])): [txt(c) for c in r.find_all(["td", "th"])[1:]] for r in rows}
        rep = grid.get("Reported", [])
        col = max((i for i, v in enumerate(rep) if v and v not in ("-", "—")), default=None)
        for lab, vals in grid.items():
            ex = vals[col] if col is not None and col < len(vals) else (vals[0] if vals else "")
            note = head[col + 1] if col is not None and col + 1 < len(head) else ""
            out.append((f"{name} {lab}", f"{ex} ({note})" if note else ex))
    return out


def cx_price_reaction(s, block):
    """Price Reaction to Earnings Reports: per report a 3-row group (prices, stock %, SPY %); example = latest report."""
    t = find_table(s, {"selector": "table", "header_contains": ["Report Date", "+1 Day"]})
    if not t:
        return []
    hdr = first_row_cells(t)
    rows = t.find_all("tr")[1:4]
    cells = [[txt(c) for c in r.find_all(["td", "th"])] for r in rows]
    if len(cells) < 3:
        raise ValueError(f"price reaction table has {len(cells)} data rows, expected a 3-row group")
    m = re.match(r"^RSI (\d+) (\S+) %$", cells[2][0])
    out = [("Report date and timing", cells[0][0]),
           ("Fiscal quarter label", cells[1][0]),
           ("RSI", m[1] if m else cells[2][0]),
           ("Benchmark", m[2] if m else "")]
    for row_name, row in (("price", cells[0]), ("stock %", cells[1]), ("SPY %", cells[2])):
        for i, h in enumerate(hdr):
            if i == 0 or not h:
                continue
            out.append((f"{h} ({row_name})", row[i] if i < len(row) else ""))
    return out


def cx_latest_revisions(s, block):
    h = next((el for el in s.find_all(True) if el.find(True) is None and txt(el) == "Latest Revisions"), None)
    if not h:
        return []
    box = h
    for _ in range(4):
        box = box.parent
    t = txt(box)
    m = re.search(r"(Q\d ‘\d\d|FY ‘\d\d) Estimate ([-\d.]+) Up Revisions (\d+ /\d+) Down Revisions (\d+ /\d+) Revision Date ([A-Z][a-z]{2} \d{2}, \d{4})", t)
    if not m:
        return [("Period", ""), ("Estimate", ""), ("Up revisions", ""), ("Down revisions", ""), ("Revision date", "")]
    return [("Period", m[1]), ("Estimate", m[2]), ("Up revisions", m[3]), ("Down revisions", m[4]), ("Revision date", m[5])]


def cx_revenue_tables(s, block):
    out = []
    for t in s.select("table.financials-table"):
        head = first_row_cells(t)
        if not head or not head[0].startswith("Currency"):
            continue
        h = t.find_previous(["h2", "h3", "h4"])
        name = txt(h) if h else "?"
        rows = t.find_all("tr")[1:]
        labels = [txt(r.find(["td", "th"])) for r in rows]
        last = [txt(c) for c in rows[0].find_all(["td", "th"])][-1] if rows else ""
        out.append((name, f"rows: {', '.join(labels[:4])}{'…' if len(labels) > 4 else ''}; years {head[1]}–{head[-1]}; "
                          f"first row latest = {last}"))
    return out


def cx_news_page(s, block):
    tabs = [t for t in s.select("table.styled-table-new") if len(t.find_all("tr")) > 10]
    out = []
    for name, t in zip(["News", "Blogs"], tabs[:2]):
        r = next((r for r in t.find_all("tr") if r.find("a", href=True)), None)
        tds = r.find_all("td") if r else []
        a = r.find("a", href=True) if r else None
        out += [(f"{name}: time", txt(tds[1]) if len(tds) > 1 else ""), (f"{name}: headline", txt(a)[:120]),
                (f"{name}: link", a["href"][:120] if a else "")]
    return out


def cx_market_breadth(s, block):
    """Home breadth boxes (div.market-stats): each box = left label + "54.1% (3040)", right label + "(2405) 42.8%",
    optional middle text (SMA50 / SMA200). Only printed text is read (the bar widths are not used)."""
    out = []
    for box in s.select("div.market-stats"):
        labels = box.select_one(".market-stats_labels")
        if labels is None:
            raise ValueError("market-stats box without .market-stats_labels")
        middle = " ".join(t.strip() for t in labels.find_all(string=True, recursive=False) if t.strip())
        for side in ("left", "right"):
            ps = [txt(p) for p in labels.select(f".market-stats_labels_{side} p")]
            if len(ps) != 2:
                raise ValueError(f"market-stats {side} side has {len(ps)} <p> elements, expected 2")
            pct = re.search(r"[\d.]+%", ps[1])
            cnt = re.search(r"\((\d+)\)", ps[1])
            if not pct or not cnt:
                raise ValueError(f"market-stats value {ps[1]!r} is not 'pct (count)'")
            name = f"{ps[0]} {middle}".strip()
            out += [(f"{name} %", pct[0]), (f"{name} count", cnt[1])]
    return out


def cx_holder_summary(s, block):
    t = find_table(s, {"selector": "table", "header_contains": ["Market Value - This Q"]})
    if not t:
        return []
    out = []
    for r in t.find_all("tr"):
        c = [txt(x) for x in r.find_all(["td", "th"])]
        if len(c) >= 2:
            out.append((c[0], c[1]))
    return out


CUSTOM = {"quote_header": cx_quote_header, "why_moving": cx_why_moving, "news_rows": cx_news_rows,
          "profile": cx_profile, "institutional": cx_institutional, "fundamental_charts": cx_fundamental_charts,
          "estimate_tables": cx_estimate_tables, "price_reaction": cx_price_reaction,
          "latest_revisions": cx_latest_revisions, "revenue_tables": cx_revenue_tables,
          "news_page": cx_news_page, "holder_summary": cx_holder_summary, "market_breadth": cx_market_breadth}
GENERIC = {"pairs": ex_pairs, "columns": ex_columns, "rows": ex_rows}


# ----------------------------------------------------------------------------- glossary
def load_glossary():
    """Merge config/glossary/*.yaml (each: {keys: {key: entry}}); duplicate keys are failures."""
    by_key = {}
    for f in sorted(GLOSSARY_DIR.glob("*.yaml")):
        g = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        src = g.get("description_source", "ai_unreviewed")  # file level: owner_reviewed | ai_unreviewed
        if src not in ("ai_unreviewed", "owner_reviewed"):
            failures.append(f"{f.name}: unknown description_source {src!r}")
        for k, v in (g.get("keys") or {}).items():
            if k in by_key:
                failures.append(f"glossary key {k!r} defined twice ({f.name})")
            by_key[k] = {**v, "_description_source": src}
    label_map = {}
    for key, e in by_key.items():
        for lab in e.get("labels", []):
            label_map.setdefault(lab, []).append((key, e.get("sections")))
        for sec, labs in (e.get("section_labels") or {}).items():  # labels that mean this key only in one section
            for lab in labs:
                label_map.setdefault(lab, []).append((key, [sec]))
    for lab, cands in label_map.items():
        general = [k for k, secs in cands if not secs]
        if len(general) > 1:
            failures.append(f"glossary label {lab!r} has several unrestricted keys {general}")
    return by_key, label_map


def resolve_key(label: str, section_id: str, label_map: dict) -> str | None:
    cands = label_map.get(label, [])
    scoped = [key for key, secs in cands if secs and any(section_id.startswith(x) for x in secs)]
    if len(scoped) > 1:
        failures.append(f"{section_id}: label {label!r} matches several section-scoped keys {scoped}")
    if scoped:
        return scoped[0]
    for key, secs in cands:
        if not secs:
            return key
    return None


# ----------------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump")
    a = ap.parse_args()
    cfg = yaml.safe_load(BLOCKS.read_text(encoding="utf-8"))
    date = cfg["capture_date"]
    by_key, label_map = load_glossary()
    dump = []
    sections = OrderedDict()
    for b in cfg["blocks"]:
        sid = b["section_id"]
        per_role = {}
        fixtures_used = []
        empty_states = []
        tooltips = {}
        for role, name in b["samples"].items():
            p = fixture_for(b["page"], name, date)
            if not p:
                continue
            fixtures_used.append(p.relative_to(common.ROOT).as_posix())
            s = page_soup(str(p))
            fn = CUSTOM[b["extractor"]] if b["kind"] == "custom" else GENERIC[b["kind"]]
            items = fn(s, b)
            if b["kind"] == "pairs":
                for lab, tip in pair_tooltips(s, b).items():
                    tooltips.setdefault(lab, tip)
            if not items:
                exp = (b.get("expect_empty") or {}).get(role)
                if exp is None:
                    failures.append(f"{sid}: nothing extracted from {p.name} (block not found or empty)")
                elif exp and not re.search(exp, txt(s.body)):
                    failures.append(f"{sid}: {p.name} is empty but the expected message {exp!r} is not on the page")
                else:
                    empty_states.append({"role": role, "fixture": p.relative_to(common.ROOT).as_posix(),
                                         "message": exp or "(block absent; documented empty state)"})
            per_role[role] = items
        q_examples = {}
        for role, name in (b.get("quarterly_samples") or {}).items():
            p = fixture_for(b["page"], name, date)
            if p:
                fixtures_used.append(p.relative_to(common.ROOT).as_posix())
                q_examples[role] = dict(ex_rows(page_soup(str(p)), b))
        labels = []
        for items in per_role.values():
            for lab, _ in items:
                if lab not in labels:
                    labels.append(lab)
        value_col = {r: dict(items).get("__value_column__") for r, items in per_role.items()}
        records = []
        for lab in labels:
            if lab == "__value_column__":
                continue
            ex = {role: dict(items).get(lab) for role, items in per_role.items()}
            locked = sorted(r for r, v in ex.items() if v == LOCKED)
            ex = {r: (None if v == LOCKED else v) for r, v in ex.items()}
            key = resolve_key(lab, sid, label_map)
            meta = by_key.get(key, {}) if key else {}
            rec = OrderedDict()
            rec["section_id"] = sid
            rec["label"] = lab
            rec["key"] = key or snake(lab)
            rec["example_large"] = ex.get("large")
            rec["example_small"] = ex.get("small")
            for role in ("nano", "etf", "example"):
                if role in ex:
                    rec[ROLE_FIELD[role]] = ex.get(role)
            if q_examples:
                rec["example_quarterly"] = {r: q.get(lab) for r, q in q_examples.items()}
            rec["value_type"] = (meta.get("value_type_by_section") or {}).get(sid) or meta.get("value_type") or infer_type([v for v in ex.values() if isinstance(v, str)])
            rec["unit"] = meta.get("unit")
            rec["null_token"] = meta.get("null_token", b.get("null_token", "-"))
            rec["data_category"] = meta.get("data_category") or b.get("data_category")
            rec["availability"] = (meta.get("availability_by_section", {}) or {}).get(sid) or meta.get("availability") or b.get("availability", "free")
            if locked:
                rec["availability"] = "elite_only"
            rec["also_available_in"] = []
            if lab in tooltips:
                rec["finviz_tooltip"] = tooltips[lab]
            rec["description_en"] = meta.get("description_en")
            rec["aciklama_tr"] = meta.get("aciklama_tr")
            rec["description_source"] = meta.get("_description_source") if meta.get("description_en") else None
            rec["status"] = meta.get("status") or ("verified" if key and meta.get("description_en") else "unverified")
            notes = [meta.get("notes")] if meta.get("notes") else []
            if b.get("field_notes"):
                notes.append(b["field_notes"])
            if locked:
                notes.append("free users see a lock icon linking to /elite instead of the value (" + ", ".join(locked) + ")")
            if any(value_col.values()):
                notes.append("example = first visible value column: " + ", ".join(f"{r}={c}" for r, c in value_col.items() if c))
            rec["notes"] = "; ".join(n.rstrip(". ") for n in notes)
            if not key:
                failures.append(f"{sid}: label {lab!r} has no glossary entry")
            records.append(rec)
            dump.append({"section_id": sid, "label": lab, "auto_key": snake(lab), "examples": ex})
        seen_keys = defaultdict(list)
        for r in records:
            seen_keys[r["key"]].append(r["label"])
        for k, labs in seen_keys.items():
            if len(labs) > 1:
                failures.append(f"{sid}: key {k!r} is used by several labels {labs} (keys must be unique within a section)")
        sections[sid] = {"section_id": sid, "page": b["page"], "kind": b["kind"], "capture_date": date,
                         "source_fixtures": sorted(set(fixtures_used)), "field_count": len(records),
                         "empty_states": empty_states,
                         "fields": records}
    # cross references: same key in other sections + screener columns
    key_secs = defaultdict(set)
    for sid, sec in sections.items():
        for r in sec["fields"]:
            key_secs[r["key"]].add(sid)
    cols = json.loads(SCREENER_COLUMNS.read_text(encoding="utf-8")) if SCREENER_COLUMNS.exists() else None
    col_by_key = defaultdict(list)
    if cols:
        for c in cols["columns"]:
            k = resolve_key(c["picker_label"] or "", "screener.custom_columns", label_map) or \
                resolve_key(c["header_label"], "screener.custom_columns", label_map)
            c["key"] = k
            if k:
                col_by_key[k].append(c["id"])
                m = by_key[k]
                c["value_type"] = (m.get("value_type_by_section") or {}).get("screener.custom_columns") or m.get("value_type")
                c["description_en"] = m.get("description_en")
                c["aciklama_tr"] = m.get("aciklama_tr")
                c["description_source"] = m.get("_description_source") if m.get("description_en") else None
    def locations(k: str, own: str | None) -> list[str]:
        refs = [f"{s}:{k}" for s in sorted(key_secs.get(k, [])) if s != own]
        refs += [f"screener.custom_column:{cid}" for cid in sorted(col_by_key.get(k, []))]
        return refs

    # xref_keys link keys that hold the same data in another shape; the relation is used in both directions
    related = defaultdict(set)
    for k, m in by_key.items():
        for xk in m.get("xref_keys", []):
            if xk not in by_key:
                failures.append(f"glossary key {k!r}: xref_keys names unknown key {xk!r}")
            related[k].add(xk)
            related[xk].add(k)

    def refs_for(k: str, own_section: str | None, own_column: int | None) -> list[str]:
        if by_key.get(k, {}).get("xref") is False:  # generic identifiers (ticker, company, row number ...)
            return []
        refs = locations(k, own_section)
        for rk in sorted(related.get(k, [])):
            refs += [x for x in locations(rk, None) if x not in refs]
        if own_column is not None:
            refs = [x for x in refs if x != f"screener.custom_column:{own_column}"]
        return refs

    for sid, sec in sections.items():
        for r in sec["fields"]:
            r["also_available_in"] = refs_for(r["key"], sid, None)
    if cols:
        for c in cols["columns"]:
            c["also_available_in"] = refs_for(c["key"], None, c["id"]) if c.get("key") else []
        SCREENER_COLUMNS.write_text(json.dumps(cols, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        missing_cols = [c["header_label"] for c in cols["columns"] if not c.get("key")]
        for lab in missing_cols:
            failures.append(f"screener column {lab!r} has no glossary entry")
    OUT.mkdir(parents=True, exist_ok=True)
    for sid, sec in sections.items():
        (OUT / f"{sid}.json").write_text(json.dumps(sec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    index = {"capture_date": date, "generator": "scripts/mapping/extract_fields.py",
             "sections": [{"section_id": sid, "file": f"catalog/sections/{sid}.json", "fields": s["field_count"],
                           "unverified": sum(1 for r in s["fields"] if r["status"] != "verified")}
                          for sid, s in sections.items()],
             "screener": [f"catalog/screener/{n}" for n in ("filters.json", "signals.json", "sort_options.json",
                                                            "views.json", "columns.json", "url.json")],
             "other": ["catalog/endpoints.json", "catalog/url_params.json"]}
    (common.CATALOG_DIR / "index.json").write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if a.dump:
        Path(a.dump).write_text(json.dumps(dump, indent=1, ensure_ascii=False), encoding="utf-8")
    total = sum(s["field_count"] for s in sections.values())
    unver = sum(1 for s in sections.values() for r in s["fields"] if r["status"] != "verified")
    print(f"sections {len(sections)}, fields {total}, unverified {unver}; failures {len(failures)}")
    for f in failures[:60]:
        print(f"  FAILED {f}")
    if len(failures) > 60:
        print(f"  ... {len(failures) - 60} more (see logs/script_runs.log)")
    common.log_run("extract_fields.py " + " ".join(sys.argv[1:]), total - unver, failures)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
