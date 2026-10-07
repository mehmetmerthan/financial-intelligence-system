"""Screener fixtures -> catalog/screener/*.json (filters, signals, sort options, views, columns, url).

Usage:
  .venv/Scripts/python scripts/mapping/extract_screener_catalog.py [--date YYYY-MM-DD]
      Reads the newest screener fixtures (or those of --date) listed in fixtures/finviz/manifest.json
      and writes sorted, stable JSON so that a re-run on future fixtures can be diffed to detect site
      changes. Exit code 0 = OK, 1 = a required fixture/element was missing (listed; nothing is
      skipped silently - owner rule 2026-10-05).

Inputs (rendered_dom fixtures, values read only from the visible DOM, never from embedded JSON):
  screener.views/v111_default         Descriptive tab (default), signal and sort selects, view tabs
  screener.filters/{fundamental_ft2, technical_ft3, etf_ft5, news_ft6, all_ft4}   filter tabs
  screener.views/v<code>_samples      every view for MSFT, TDUP, KOSS, SPY (t= parameter)
  screener.views/v151_samples__column_picker   Customize dialog (column keys, labels, groups)
  screener.custom_columns/all_columns_samples  Custom view with all 130 columns (ids from c=)
Outputs (catalog/screener/): filters.json, signals.json, sort_options.json, views.json,
  columns.json, url.json. Each record carries "status" and "source_fixture".
  filters.json is enriched with config/screener_filters.yaml (applies_to, EN/TR descriptions,
  neden_onemli_tr) and per-option structural semantics from option_semantics.py.
"""
from __future__ import annotations

import argparse
import html as htmllib
import json
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import yaml
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import option_semantics as osm  # noqa: E402

OUT = common.CATALOG_DIR / "screener"
FILTER_CFG = common.ROOT / "config" / "screener_filters.yaml"
MAX_WORDS = 20
SAMPLES = ["MSFT", "TDUP", "KOSS", "SPY"]
TABS = [("Descriptive", "", "screener.views", "v111_default"),
        ("Fundamental", "2", "screener.filters", "fundamental_ft2"),
        ("Technical", "3", "screener.filters", "technical_ft3"),
        ("News", "6", "screener.filters", "news_ft6"),
        ("ETF", "5", "screener.filters", "etf_ft5"),
        ("All", "4", "screener.filters", "all_ft4")]
errors: list[str] = []


def fixture(section: str, name: str, date: str | None) -> Path | None:
    p = common.fixture_path(section, name, date) if date else common.existing_fixture(section, name)
    if not p or not p.exists():
        errors.append(f"missing fixture {section}/{name}")
        return None
    return p


def soup(p: Path) -> BeautifulSoup:
    return BeautifulSoup(p.read_text(encoding="utf-8"), "lxml")


def rel(p: Path) -> str:
    return p.relative_to(common.ROOT).as_posix()


def option_availability(label: str) -> str:
    return "elite_only" if "(Elite only)" in label or label == "Elite only" else "free"


def tooltip(span) -> tuple[str | None, str | None]:
    raw = span.get("data-boxover-html") if span else None
    if not raw:
        return None, None
    t = BeautifulSoup(htmllib.unescape(raw), "lxml")
    b = t.find("b")
    title = b.get_text(" ", strip=True) if b else None
    if b:
        b.extract()
    text = re.sub(r"\s+", " ", t.get_text(" ", strip=True)).strip() or None
    return title, text


def extract_filters(date):
    by_code: dict[str, dict] = {}
    for tab, ft, sec, name in TABS:
        p = fixture(sec, name, date)
        if not p:
            continue
        s = soup(p)
        sels = s.find_all("select", attrs={"data-filter": True})
        if not sels:
            errors.append(f"no filter selects in {rel(p)}")
        for pos, sel in enumerate(sels, 1):
            code = sel["data-filter"]
            td = sel.find_parent("td")
            lab_td = td.find_previous_sibling("td") if td else None
            span = lab_td.find("span") if lab_td else None
            label = (lab_td.get_text(" ", strip=True) if lab_td else None)
            if not label:
                errors.append(f"filter {code}: label not found in {rel(p)}")
            rec = by_code.setdefault(code, {"code_prefix": code, "label": label, "tabs": {}, "options": None})
            rec["tabs"][tab] = pos
            if tab != "All" and "tab" not in rec:
                rec["tab"] = tab
            if rec["options"] is None:
                t_title, t_text = tooltip(span)
                opts = []
                for o in sel.find_all("option"):
                    val, lab = o.get("value", ""), o.get_text(strip=True)
                    if val == "" and lab == "Any":
                        continue
                    kind = "custom_range" if lab.startswith("Custom") and "(Elite only)" in lab else (
                        "custom_ta" if lab == "Custom TA" else "preset")
                    opts.append({"label": lab, "value": val,
                                 "code": f"{code}_{val}" if val and kind == "preset" else None,
                                 "kind": kind, "availability": option_availability(lab),
                                 "disabled": o.has_attr("disabled")})
                rec.update({
                    "options": opts,
                    "select_disabled": sel.has_attr("disabled"),
                    "finviz_tooltip_title": t_title,
                    "finviz_tooltip_text": t_text,
                    "source_fixture": rel(p),
                })
    out = []
    for code, r in by_code.items():
        free = [o for o in r["options"] if o["availability"] == "free" and o["kind"] == "preset"]
        custom = [o for o in r["options"] if o["kind"] == "custom_range"]
        out.append({
            "code_prefix": code,
            "label": r["label"],
            "tab": r.get("tab"),
            "position_in_tab": r["tabs"].get(r.get("tab")),
            "in_all_tab": "All" in r["tabs"],
            "availability": "free" if free else "elite_only",
            "url_syntax": f"f={code}_<option value>; several filters comma-separated",
            "custom_range": {
                "offered": bool(custom),
                "availability": "elite_only" if custom else None,
                "syntax": None,
                "status": "unverified (custom ranges are Elite only; syntax not observed)" if custom else None,
            },
            "options": r["options"],
            "option_counts": {"preset_free": len(free),
                              "elite_only": sum(1 for o in r["options"] if o["availability"] == "elite_only"),
                              "total_option_elements_incl_any": len(r["options"]) + 1},
            "finviz_tooltip_title": r["finviz_tooltip_title"],
            "finviz_tooltip_text": r["finviz_tooltip_text"],
            "description_source": "finviz_tooltip" if r["finviz_tooltip_text"] else None,
            "status": "verified",
            "source_fixture": r["source_fixture"],
        })
    tab_order = {t[0]: i for i, t in enumerate(TABS)}
    out.sort(key=lambda x: (tab_order.get(x["tab"], 99), x["position_in_tab"] or 0, x["code_prefix"]))
    return out


def extract_signals_sort(date):
    p = fixture("screener.views", "v111_default", date)
    if not p:
        return [], {}, []
    s = soup(p)
    sig = s.find("select", id="signalSelect")
    order = s.find("select", id="orderSelect")
    odir = s.find("select", id="orderDirSelect")
    signals, sorts = [], []
    if not sig or not order or not odir:
        errors.append("signal/order selects missing in v111_default")
        return [], {}, []
    for o in sig.find_all("option"):
        q = parse_qs(urlparse(o.get("value", "")).query)
        code = (q.get("s") or [None])[0]
        signals.append({"label": o.get_text(strip=True), "code": code,
                        "url_param": f"s={code}" if code else "(no s parameter)",
                        "availability": option_availability(o.get_text(strip=True)),
                        "status": "verified", "source_fixture": rel(p)})
    for i, o in enumerate(order.find_all("option"), 1):
        q = parse_qs(urlparse(o.get("value", "")).query)
        code = (q.get("o") or [None])[0]
        sorts.append({"position": i, "label": o.get_text(strip=True), "code": code,
                      "ascending": f"o={code}", "descending": f"o=-{code}",
                      "status": "verified", "source_fixture": rel(p)})
    direction = {o.get_text(strip=True): o.get("value") for o in odir.find_all("option")}
    return signals, direction, sorts


def ticker_of_row(tr) -> str | None:
    for a in tr.find_all("a", href=True):
        m = re.search(r"[?&]t=([A-Z0-9.\-]+)", a["href"])
        if m:
            return m[1]
    return None


def result_table(s):
    hdr = next((tr for tr in s.find_all("tr") if tr.get_text(strip=True).startswith("No.")
                and len(tr.find_all(["td", "th"])) > 3 and not tr.find("table")), None)
    if not hdr:
        return None, []
    cols = [c.get_text(" ", strip=True) for c in hdr.find_all(["td", "th"])]
    rows = []
    for tr in hdr.find_parent("table").find_all("tr"):
        if tr is hdr or tr.find("table"):
            continue
        cells = tr.find_all("td")
        if len(cells) != len(cols):
            continue
        t = ticker_of_row(tr)
        if t:
            vals = [c.get_text(" ", strip=True) for c in cells]
            for i, col in enumerate(cols):  # the Ticker cell also contains the logo letter ("M MSFT")
                if col == "Ticker":
                    vals[i] = t
            rows.append((t, vals, hdr))
    return cols, rows


def extract_views(date):
    p = fixture("screener.views", "v111_default", date)
    views = []
    if not p:
        return views
    s = soup(p)
    tabs = []
    elite_tabs = []
    for td in s.select("td.screener-view-button"):
        a = td.find("a", href=True)
        if not a:
            errors.append(f"view tab without link: {td.get_text(' ', strip=True)!r}")
            continue
        if a["href"].startswith("javascript:") and "openEliteFeaturesDialog" in a["href"]:
            elite_tabs.append((a.get_text(" ", strip=True), a["href"]))
            continue
        q = parse_qs(urlparse(a["href"]).query)
        code = (q.get("v") or [None])[0]
        if not code:
            errors.append(f"view tab without v= code: {a['href']!r}")
            continue
        tabs.append((code, a.get_text(" ", strip=True)))
    if not tabs:
        errors.append("view tabs not found in v111_default")
    for code, label in [("110", "Filters (Overview without filter panel)")] + tabs:
        f = fixture("screener.views", f"v{code}_samples", date)
        rec = {"code": code, "label": label, "url": f"/screener?v={code}", "tab_label": label if code != "110" else None,
               "columns": [], "examples": {}, "status": "verified", "source_fixture": rel(f) if f else None}
        if f:
            vs = soup(f)
            total = vs.select_one("#screener-total")
            rec["total_text"] = total.get_text(" ", strip=True) if total else None
            cols, rows = result_table(vs)
            if cols:
                rec["kind"] = "table"
                rec["columns"] = cols
                for t, vals, _ in rows:
                    rec["examples"][t] = dict(zip(cols, vals))
            elif card_tables(vs):
                rec["kind"] = "ticker_cards"
                fields = []
                for tk, pairs in card_tables(vs).items():
                    rec["examples"][tk] = pairs
                    fields += [k for k in pairs if k not in fields]
                rec["columns"] = fields
                rec["notes"] = "one label/value card per ticker (no column table); 'columns' lists the card labels"
            elif vs.select("[data-boxover-ticker]"):
                rec["kind"] = "ticker_list"
                rec["examples"] = {e["data-boxover-ticker"]: {"hover_popup": {k[len("data-boxover-"):]: v for k, v in e.attrs.items() if k.startswith("data-boxover-")}}
                                   for e in vs.select("[data-boxover-ticker]") if e["data-boxover-ticker"] in SAMPLES}
            elif vs.find("canvas") and code == "711":
                rec["kind"] = "map (canvas)"
                rec["availability_note"] = "free_visual"
                rec["usage_status"] = "deferred"  # owner decision 2026-10-05: free_visual not used for now
            elif code == "211":
                rec["kind"] = "charts (one chart per ticker)"
                rec["availability_note"] = "free_visual"
                rec["usage_status"] = "deferred"  # owner decision 2026-10-05: free_visual not used for now
                rec["chart_elements"] = {"canvas": len(vs.find_all("canvas")), "img": len(vs.find_all("img"))}
            else:
                imgs = [i.get("src", "") for i in vs.find_all("img") if "chart" in i.get("src", "")]
                rec["kind"] = "charts (images)" if imgs else "other (no result table)"
                rec["chart_image_url_examples"] = sorted(set(imgs))[:4] if imgs else None
            missing = [t for t in SAMPLES if rec["kind"] == "table" and t not in rec["examples"]]
            if missing:
                rec["notes"] = f"sample tickers not in the table: {missing}"
        views.append(rec)
    for label, href in elite_tabs:
        views.append({"code": None, "label": label, "url": None, "tab_label": label, "kind": "elite dialog",
                      "availability": "elite_only", "columns": [], "examples": {},
                      "notes": f"tab link is {href!r}: opens the Elite features dialog for free users",
                      "status": "verified", "source_fixture": rel(p)})
    return views


def card_tables(s) -> dict:
    """Per-ticker label/value cards (views Basic, TA, News, Snapshot).

    The card header table (class screener_snapshot-table-header) starts with 'Ticker' | '<T> [<exch>, ...]';
    the card's other label/value tables are siblings inside the same container.
    """
    out = {}
    for head in s.find_all("table"):
        first = head.find("td")
        if not first or first.get_text(strip=True) != "Ticker" or head.find("table"):
            continue
        tds = head.find_all("td")
        if len(tds) < 2:
            continue
        tk = tds[1].get_text(" ", strip=True).split(" ")[0]
        if tk not in SAMPLES:
            continue
        box = head
        while box.parent is not None and len([x for x in box.parent.find_all("table")
                                               if x.find("td") and x.find("td").get_text(strip=True) == "Ticker"]) == 1:
            box = box.parent
        pairs = {}
        for tb in box.find_all("table"):
            if tb.find("table") or "snapshot-table" not in " ".join(tb.get("class") or []):
                continue
            for tr in tb.find_all("tr"):
                cells = [c.get_text(" ", strip=True) for c in tr.find_all("td")]
                for i in range(0, len(cells) - 1, 2):
                    if cells[i]:
                        pairs.setdefault(cells[i], cells[i + 1])
        news = [a.get_text(" ", strip=True) for a in box.find_all("a", href=True)
                if a["href"].startswith("http") and "finviz.com" not in a["href"]]
        if news:
            pairs["__news_links_in_card__"] = str(len(news))
        out[tk] = pairs
    return out


def extract_columns(date):
    picker = fixture("screener.views", "v151_samples__column_picker", date)
    allc = fixture("screener.custom_columns", "all_columns_samples", date)
    if not picker or not allc:
        return []
    ps = soup(picker)
    picks = []
    for det in ps.select("details"):
        summ = det.find("summary")
        group = summ.get_text(" ", strip=True) if summ else None
        for b in det.select("button[data-testid^='customize-columns-toggle-']"):
            picks.append({"picker_key": b["data-testid"][len("customize-columns-toggle-"):],
                          "picker_label": b.get_text(" ", strip=True), "group": group,
                          "selected_in_default_custom_view": b.get("aria-selected") == "true"})
    a_s = soup(allc)
    hdr = next((tr for tr in a_s.find_all("tr") if tr.get_text(strip=True).startswith("No.") and not tr.find("table")), None)
    if not hdr:
        errors.append("all-columns header row not found")
        return []
    cells = hdr.find_all(["td", "th"])
    c_ids = None
    sort_codes = []
    for c in cells:
        oc = c.get("onclick", "")
        m = re.search(r"window\.location='([^']+)'", oc)
        q = parse_qs(urlparse(htmllib.unescape(m[1])).query) if m else {}
        sort_codes.append((q.get("o") or [None])[0])
        if c_ids is None and q.get("c"):
            c_ids = [int(x) for x in unquote(q["c"][0]).split(",")]
    if not c_ids:
        c_ids = [int(x) for x in parse_qs(urlparse(json.loads((common.FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8"))
                 [next(k for k, v in json.loads((common.FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8")).items() if v["html"] == rel(allc))]["url"]).query)["c"][0].split(",")]
    labels = [c.get_text(" ", strip=True) for c in cells]
    if not (len(labels) == len(c_ids) == len(picks)):
        errors.append(f"column count mismatch: header {len(labels)}, ids {len(c_ids)}, picker {len(picks)}")
    _, rows = result_table(a_s)
    ex = {t: vals for t, vals, _ in rows}
    norm = lambda x: re.sub(r"[^a-z0-9]", "", (x or "").lower())  # noqa: E731
    pick_by_key = {norm(pk["picker_key"]): pk for pk in picks}
    used = set()
    out = []
    for i, (cid, lab) in enumerate(zip(c_ids, labels)):
        sc = sort_codes[i].lstrip("-") if sort_codes[i] else None
        key = norm(sc) if sc else ("row" if lab == "No." else None)
        pk = pick_by_key.get(key or "", {})
        if not pk:
            errors.append(f"column id {cid} ({lab!r}): no picker entry with key matching sort code {sc!r}")
        else:
            used.add(norm(pk["picker_key"]))
        out.append({"id": cid, "header_label": lab, "picker_label": pk.get("picker_label"),
                    "picker_key": pk.get("picker_key"), "group": pk.get("group"),
                    "selected_in_default_custom_view": pk.get("selected_in_default_custom_view"),
                    "sort_code": sc, "position_in_select_all_order": i + 1,
                    "examples": {t: ex[t][i] for t in SAMPLES if t in ex},
                    "also_available_in": [], "status": "verified",
                    "source_fixture": [rel(picker), rel(allc)]})
    for k, pk in pick_by_key.items():
        if k not in used:
            errors.append(f"picker column {pk['picker_label']!r} ({pk['picker_key']}) not found in the all-columns header")
    out.sort(key=lambda x: x["id"])
    return out


def enrich_filters(filters: list[dict], columns: list[dict]) -> dict:
    """Add applies_to, EN/TR descriptions (config/screener_filters.yaml) and per-option semantics
    (option_semantics.py). Returns the semantics summary for filters.json."""
    raw_cfg = yaml.safe_load(FILTER_CFG.read_text(encoding="utf-8")) or {}
    cfg = raw_cfg.get("filters") or {}
    desc_source = raw_cfg.get("description_source", "ai_unreviewed")
    if desc_source not in ("ai_unreviewed", "owner_reviewed"):
        errors.append(f"config/screener_filters.yaml: unknown description_source {desc_source!r}")
    for extra in sorted(set(cfg) - {f["code_prefix"] for f in filters}):
        errors.append(f"config/screener_filters.yaml: {extra!r} is not a filter on the site")
    spy = {c["id"]: (c.get("examples") or {}).get("SPY") for c in columns}
    counts = {"list_item": 0, "parsed": 0, "unparsed": 0, "elite_placeholder": 0}
    by_basis: dict[str, int] = {}
    unparsed, anomalies, overridden = [], [], []
    for i, f in enumerate(filters):
        p = f["code_prefix"]
        e = cfg.get(p)
        if not e:
            errors.append(f"filter {p}: no entry in config/screener_filters.yaml")
            e = {}
        # applies_to: ETF tab -> etf; else SPY example of the matching screener column(s)
        if f["tab"] == "ETF":
            applies, basis, a_status = "etf", "filter is on the ETF tab", "verified"
        elif e.get("columns"):
            missing = [c for c in e["columns"] if c not in spy]
            if missing:
                errors.append(f"filter {p}: column ids {missing} not in columns.json")
            vals = {c: spy.get(c) for c in e["columns"]}
            applies = "both" if any(v not in (None, "", "-") for v in vals.values()) else "stock"
            basis = "SPY in screener column(s) " + ", ".join(f"{c}={v!r}" for c, v in vals.items())
            a_status = "verified"
        else:
            applies, basis = e.get("applies_to"), e.get("applies_to_basis")
            a_status = e.get("applies_to_status", "inferred")
            if applies not in ("stock", "etf", "both") or not basis:
                errors.append(f"filter {p}: needs columns or applies_to + applies_to_basis")
        for k in ("description_en", "aciklama_tr", "neden_onemli_tr"):
            v = e.get(k)
            if not v:
                errors.append(f"filter {p}: {k} missing")
            elif len(v.split()) > MAX_WORDS:
                errors.append(f"filter {p}: {k} has {len(v.split())} words (max {MAX_WORDS})")
        free = [o for o in f["options"] if o["availability"] == "free" and o["kind"] != "custom_range"]
        style = "list" if p in osm.LIST_FILTERS else ("patterned" if free else "elite_locked")
        for o in f["options"]:
            if o["kind"] == "custom_range":
                continue
            status, sem = osm.parse(p, o["label"], o["value"])
            ov = (e.get("option_overrides") or {}).get(o["value"])
            if ov:  # owner-verified correction of a label error (config/screener_filters.yaml)
                if not ov.get("semantics") or not ov.get("note"):
                    errors.append(f"{o['code']}: option_overrides needs semantics and note")
                status, sem = "parsed", ov["semantics"]
                o["semantics_note"] = ov.get("note")
                overridden.append(f"{o['code']}: label {o['label']!r} corrected by an owner-verified override "
                                  f"({sem['operator']} {sem['value']}{sem.get('unit') or ''})")
            counts[status] += 1
            if status == "list_item":
                continue  # list filters: label + code only (owner decision)
            o["semantics_status"] = status
            if sem:
                o["semantics"] = sem
                by_basis[sem["basis"]] = by_basis.get(sem["basis"], 0) + 1
            if status == "unparsed":
                unparsed.append({"code": o["code"] or f"{p}_{o['value']}", "label": o["label"]})
        for v in set(e.get("option_overrides") or {}) - {o["value"] for o in f["options"]}:
            errors.append(f"filter {p}: option_overrides names unknown option value {v!r}")
        anomalies += osm.anomalies(p, f["options"])
        rec = {}
        for k, v in f.items():
            if k == "description_source":
                continue
            rec[k] = v
            if k == "in_all_tab":
                rec.update({"applies_to": applies, "applies_to_basis": basis, "applies_to_status": a_status,
                            "option_style": style})
            if k == "finviz_tooltip_text":
                rec.update({"description_en": e.get("description_en"), "aciklama_tr": e.get("aciklama_tr"),
                            "neden_onemli_tr": e.get("neden_onemli_tr"), "description_source": desc_source,
                            "description_basis": "finviz_tooltip" if f.get("finviz_tooltip_text") else None})
        filters[i] = rec
    return {"free_options": counts["list_item"] + counts["parsed"] + counts["unparsed"],
            "list_items": counts["list_item"], "parsed": counts["parsed"], "unparsed": counts["unparsed"],
            "elite_placeholders": counts["elite_placeholder"], "parsed_by_basis": dict(sorted(by_basis.items())),
            "unparsed_options": unparsed, "label_code_anomalies": anomalies + overridden,
            "schema": "see scripts/mapping/option_semantics.py (module docstring)"}


def write(name: str, data) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=False) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    a = ap.parse_args()
    filters = extract_filters(a.date)
    signals, direction, sorts = extract_signals_sort(a.date)
    views = extract_views(a.date)
    columns = extract_columns(a.date)
    summary = enrich_filters(filters, columns)
    meta = {"capture_date": a.date or common.today(), "generator": "scripts/mapping/extract_screener_catalog.py"}
    write("filters.json", {**meta, "count": len(filters), "semantics_summary": summary, "filters": filters})
    write("signals.json", {**meta, "count": len(signals), "signals": signals})
    write("sort_options.json", {**meta, "count": len(sorts), "direction_select": direction, "sort_options": sorts})
    write("views.json", {**meta, "count": len(views), "rows_per_page_free": 20, "views": views})
    write("columns.json", {**meta, "count": len(columns), "columns": columns})
    write("url.json", {**meta, "parameters": {
        "v": "view code (see views.json)", "f": "filters: <code_prefix>_<option value>, comma-separated",
        "ft": "filter tab shown: none=Descriptive, 2 Fundamental, 3 Technical, 4 All, 5 ETF, 6 News",
        "o": "sort code; '-' prefix = descending (see sort_options.json)", "s": "signal code (signals.json)",
        "t": "comma-separated tickers to restrict the result", "r": "first row of the page: 1, 21, 41, ... (20 rows per page)",
        "c": "Custom view (v=151) column ids, comma-separated, in display order (columns.json)"},
        "total_count": {"selector": "#screener-total", "format": "#<first row> / <total> Total", "regex": r"#(\d+) / (\d+) Total"},
        "status": "verified", "see": "docs/finviz/url-grammar.md §4"})
    print(f"filters {len(filters)}, signals {len(signals)}, sort options {len(sorts)}, views {len(views)}, "
          f"columns {len(columns)}; errors {len(errors)}")
    print(f"options: {summary['free_options']} free = {summary['list_items']} list items + {summary['parsed']} parsed "
          f"+ {summary['unparsed']} unparsed; {summary['elite_placeholders']} Elite placeholders; "
          f"{len(summary['label_code_anomalies'])} label/code anomalies")
    for e in errors:
        print(f"  FAILED {e}")
    common.log_run("extract_screener_catalog.py " + " ".join(sys.argv[1:]), 6, errors)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
