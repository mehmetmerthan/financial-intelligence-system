"""Structural meaning of screener filter options, derived by code from the option label (and its URL code).

Used by extract_screener_catalog.py. No descriptions are written per option (owner decision 2026-10-05);
each option of a patterned filter gets a `semantics` object instead:
  operator   >, <, >=, <=, =, between, or_better, or_worse, is, on, since, within_last, within_next,
             older_than, up, down, crossed, crossed_above, crossed_below, new_high, new_low
  value | min/max, unit ("%", "USD", "shares", "ratio", "index", "days", ...)
  optional: measure (when a filter mixes several measures), period, name (preset name such as "Low"),
            session (before_open / after_close), subject / reference (moving-average comparisons)
  basis      "label"       relation stated in the label (Over / Under / to / > / < / or more ...)
             "label+code"  direction taken from the code suffix (u = under, o = over), label gives the number
             "inferred"    relation implied, e.g. "Up 5%" read as >= 5 % (documented in filters.md)
             "label_typo_verified"  the label has a typo; corrected by an owner-verified override in
                           config/screener_filters.yaml (option_overrides), evidence in the override note
List filters (sector, industry, country, ...) keep label + code only. Options that fit no rule are
"unparsed" and listed in filters.json -> semantics_summary.unparsed.
"""
from __future__ import annotations

import re

LIST_FILTERS = {"exch", "idx", "sec", "ind", "geo", "theme", "subtheme", "ta_pattern", "ta_candlestick",
                "etf_category", "etf_assettype", "etf_sponsor", "etf_tags", "etf_trackedindex"}

BASE_UNIT = {  # unit of a bare number (no %, no $) in the label
    "sh_relvol": "ratio", "sh_price": "USD", "fa_pe": "ratio", "fa_fpe": "ratio", "fa_peg": "ratio",
    "fa_ps": "ratio", "fa_pb": "ratio", "fa_pc": "ratio", "fa_pfcf": "ratio", "fa_evebitda": "ratio",
    "fa_evsales": "ratio", "fa_curratio": "ratio", "fa_quickratio": "ratio", "fa_ltdebteq": "ratio",
    "fa_debteq": "ratio", "ta_beta": "ratio", "ta_averagetruerange": "USD", "ta_rsi": "index",
    "sh_avgvol": "shares", "sh_curvol": "shares", "sh_outstanding": "shares", "sh_float": "shares",
    "an_recom": "recommendation (1 = Strong Buy ... 5 = Strong Sell)",
}
NUM = r"[-+]?\$?\d[\d,]*(?:\.\d+)?(?:bln|mln|K|M|B)?%?"
PERIODS = {"Today": "day", "Week": "week", "Month": "month", "Quarter": "quarter", "Half": "half_year",
           "YTD": "ytd", "Year": "year"}


def number(tok: str, prefix: str) -> tuple[float | int, str | None]:
    t = tok.strip()
    unit = None
    if t.endswith("%"):
        unit, t = "%", t[:-1]
    neg = t.startswith("-")
    t = t.lstrip("+-")
    if t.startswith("$"):
        unit, t = "USD", t[1:]
    mult = 1
    for suf, m in (("bln", 10**9), ("mln", 10**6), ("K", 10**3), ("M", 10**6), ("B", 10**9)):
        if t.endswith(suf):
            mult, t = m, t[:-len(suf)]
            break
    v = float(t.replace(",", "")) * mult * (-1 if neg else 1)
    v = int(v) if v == int(v) else round(v, 6)
    return v, unit or BASE_UNIT.get(prefix)


def rel(op: str, tok: str, prefix: str, basis: str = "label", **extra) -> dict:
    v, u = number(tok, prefix)
    return {**extra, "operator": op, "value": v, "unit": u, "basis": basis}


def between(lo: str, hi: str, prefix: str, basis: str = "label", **extra) -> dict:
    a, ua = number(lo, prefix)
    b, ub = number(hi, prefix)
    return {**extra, "operator": "between", "min": a, "max": b, "unit": ua or ub, "basis": basis}


def generic(prefix: str, label: str, **extra) -> dict | None:
    """Under X / Over X / X to Y / Name (<X) / Name (X-Y%) / Name (X)."""
    m = re.fullmatch(rf"Under ({NUM})", label)
    if m:
        return rel("<", m[1], prefix, **extra)
    m = re.fullmatch(rf"Over ({NUM})", label)
    if m:
        return rel(">", m[1], prefix, **extra)
    m = re.fullmatch(rf"({NUM}) to ({NUM})", label)
    if m:
        return between(m[1], m[2], prefix, **extra)
    m = re.fullmatch(rf"([A-Za-z][A-Za-z ]*?) \((<|>)({NUM})\)", label)
    if m:
        return rel(m[2], m[3], prefix, name=m[1], **extra)
    m = re.fullmatch(rf"([A-Za-z][A-Za-z ]*?) \(({NUM})-({NUM})\)", label)
    if m:
        lo = m[2] + ("%" if m[3].endswith("%") and not m[2].endswith("%") else "")
        return between(lo, m[3], prefix, name=m[1], **extra)
    m = re.fullmatch(rf"([A-Za-z][A-Za-z ]*?) \(({NUM})\)", label)
    if m and prefix not in ("ta_rsi",):
        return rel("=", m[2], prefix, name=m[1], **extra)
    return None


def parse(prefix: str, label: str, value: str) -> tuple[str, dict | None]:
    """-> (status, semantics); status = parsed | unparsed | elite_placeholder | list_item."""
    if label == "Elite only" or "(Elite only)" in label:
        return "elite_placeholder", None
    if prefix in LIST_FILTERS:
        return "list_item", None
    s = _parse(prefix, label, value)
    return ("parsed", s) if s else ("unparsed", None)


def _parse(p: str, lab: str, val: str) -> dict | None:
    if p == "cap":
        m = re.fullmatch(r"([+-]?)(\w+) \((.+)\)", lab)
        if not m:
            return None
        name, inner = m[1] + m[2], m[3]
        if mm := re.fullmatch(rf"({NUM}) and more", inner):
            return rel(">=", mm[1], p, name=name)
        if mm := re.fullmatch(rf"under ({NUM})", inner):
            return rel("<", mm[1], p, name=name)
        if mm := re.fullmatch(rf"over ({NUM})", inner):
            return rel(">", mm[1], p, name=name)
        if mm := re.fullmatch(rf"({NUM}) to ({NUM})", inner):
            return between(mm[1], mm[2], p, name=name)
        return None
    if p == "an_recom":
        if m := re.fullmatch(r"(Buy|Hold|Sell) or (better|worse)", lab):
            return {"operator": f"or_{m[2]}", "value": m[1], "unit": BASE_UNIT[p], "basis": "label"}
        if lab in ("Buy", "Hold", "Sell"):
            return {"operator": "=", "value": lab, "unit": BASE_UNIT[p], "basis": "label"}
        return generic(p, lab)  # Strong Buy (1), Strong Sell (5)
    if p == "sh_opt":
        m = re.fullmatch(r"(Not )?[Oo]ptionable(?: and (not )?shortable)?", lab)
        if m:
            flags = {"optionable": not m[1]}
            if " and " in lab:
                flags["shortable"] = not m[2]
            return {"operator": "is", "value": flags, "unit": None, "basis": "label"}
        if m := re.fullmatch(r"(Not )?[Ss]hortable", lab):
            return {"operator": "is", "value": {"shortable": not m[1]}, "unit": None, "basis": "label"}
        if m := re.fullmatch(rf"Over ({NUM}) available to short", lab):
            usd = "$" in m[1]
            s = rel(">", m[1], p, measure="usd_available_to_short" if usd else "shares_available_to_short")
            s["unit"] = "USD" if usd else "shares"
            return s
        return None
    if p == "sh_curvol":
        if m := re.fullmatch(rf"Over ({NUM}) shares float", lab):
            return rel(">", m[1], p, measure="volume_pct_of_float")
        if "$" in lab:
            return generic(p, lab, measure="dollar_volume")
        return generic(p, lab)
    if p == "sh_float":
        return generic(p, lab, measure="float_pct_of_outstanding") if lab.endswith("%") else generic(p, lab)
    if p in ("earningsdate", "ipodate", "news_date"):
        return _time(lab)
    if p == "targetprice":
        if m := re.fullmatch(rf"({NUM}) (Above|Below) Price", lab):
            v, u = number(m[1], p)
            return {"measure": "target_price_vs_price", "operator": ">=" if m[2] == "Above" else "<=",
                    "value": v if m[2] == "Above" else -v, "unit": u, "basis": "inferred"}
        if m := re.fullmatch(r"(Above|Below) Price", lab):
            return {"measure": "target_price_vs_price", "operator": ">" if m[1] == "Above" else "<",
                    "value": 0, "unit": "%", "basis": "label"}
        return None
    if p in ("ta_perf", "ta_perf2"):
        m = re.fullmatch(rf"(Today|Week|Month|Quarter|Half|YTD|Year|\d+ Years) (Up|Down|{NUM})", lab)
        if not m:
            return None
        period = PERIODS.get(m[1]) or m[1].replace(" Years", "y")
        if m[2] in ("Up", "Down"):
            return {"measure": "performance", "period": period, "operator": ">" if m[2] == "Up" else "<",
                    "value": 0, "unit": "%", "basis": "label"}
        op = {"u": "<", "o": ">"}.get(val[-1:])
        if not op:
            return None
        return rel(op, m[2], p, basis="label+code", measure="performance", period=period)
    if p == "fa_divgrowth":
        if m := re.fullmatch(r"(\d) Years? Positive", lab):
            return {"measure": f"dividend_growth_{m[1]}y", "operator": ">", "value": 0, "unit": "%", "basis": "label"}
        if m := re.fullmatch(rf"(\d) Years? Over ({NUM})", lab):
            return rel(">", m[2], p, measure=f"dividend_growth_{m[1]}y")
        if m := re.fullmatch(r"Growing (\d+)\+ Years?", lab):
            return {"measure": "consecutive_years_of_dividend_growth", "operator": ">=", "value": int(m[1]),
                    "unit": "years", "basis": "label"}
        return None
    if p == "fa_epsrev":
        measure = {"b": "eps_and_revenue_surprise", "e": "eps_surprise", "r": "revenue_surprise"}.get(val[:1])
        if not measure:
            return None
        s = generic(p, lab, measure=measure)
        if s:
            s["basis"] = "label+code"  # which surprise (EPS / revenue / both) comes from the code's first letter
        return s
    if p == "ta_volatility":
        if m := re.fullmatch(rf"(Week|Month) - Over ({NUM})", lab):
            return rel(">", m[2], p, measure=f"volatility_{m[1].lower()}")
        return None
    if p == "ta_rsi":
        if m := re.fullmatch(r"(Overbought|Oversold) \((\d+)\)", lab):
            return {"name": m[1], "operator": ">" if m[1] == "Overbought" else "<", "value": int(m[2]),
                    "unit": "index", "basis": "inferred"}
        return generic(p, lab)
    if p in ("ta_gap", "ta_change", "ta_changeopen"):
        if lab in ("Up", "Down"):
            return {"operator": lab.lower(), "value": None, "unit": None, "basis": "label"}
        if m := re.fullmatch(rf"(Up|Down) ({NUM})", lab):
            v, u = number(m[2], p)
            return {"operator": ">=" if m[1] == "Up" else "<=", "value": v if m[1] == "Up" else -v, "unit": u,
                    "basis": "inferred"}
        return None
    if p in ("ta_sma20", "ta_sma50", "ta_sma200"):
        if m := re.fullmatch(r"Price (above|below) (SMA\d+)", lab):
            return {"measure": f"price_vs_{m[2].lower()}", "operator": ">" if m[1] == "above" else "<",
                    "value": 0, "unit": "%", "basis": "label"}
        if m := re.fullmatch(r"Price (\d+)% (above|below) (SMA\d+)", lab):
            v = int(m[1])
            return {"measure": f"price_vs_{m[3].lower()}", "operator": ">=" if m[2] == "above" else "<=",
                    "value": v if m[2] == "above" else -v, "unit": "%", "basis": "inferred"}
        if m := re.fullmatch(r"(Price|SMA\d+) crossed (SMA\d+)(?: (above|below))?", lab):
            return {"subject": m[1].lower(), "reference": m[2].lower(),
                    "operator": "crossed" + (f"_{m[3]}" if m[3] else ""), "value": None, "unit": None, "basis": "label"}
        if m := re.fullmatch(r"(SMA\d+) (above|below) (SMA\d+)", lab):
            return {"subject": m[1].lower(), "reference": m[3].lower(), "operator": ">" if m[2] == "above" else "<",
                    "value": None, "unit": None, "basis": "label"}
        return None
    if p in ("ta_highlow20d", "ta_highlow50d", "ta_highlow52w", "ta_alltime"):
        if m := re.fullmatch(r"New (High|Low)", lab):
            return {"operator": f"new_{m[1].lower()}", "value": None, "unit": None, "basis": "label"}
        if m := re.fullmatch(rf"({NUM}) or more (below High|above Low)", lab):
            v, u = number(m[1], p)
            hi = m[2] == "below High"
            return {"measure": "distance_from_high" if hi else "distance_from_low", "operator": "<=" if hi else ">=",
                    "value": -v if hi else v, "unit": u, "basis": "label"}
        if m := re.fullmatch(r"(\d+)-(\d+)% (below High|above Low)", lab):
            lo, hi_ = int(m[1]), int(m[2])
            if m[3] == "below High":
                return {"measure": "distance_from_high", "operator": "between", "min": -hi_, "max": -lo,
                        "unit": "%", "basis": "label"}
            return {"measure": "distance_from_low", "operator": "between", "min": lo, "max": hi_, "unit": "%",
                    "basis": "label"}
        return None
    if p == "etf_fundflows":
        if m := re.fullmatch(rf"(\d+ Month|YTD) - (Over|Under) ({NUM})", lab):
            per = "ytd" if m[1] == "YTD" else m[1].replace(" Month", "m")
            return rel(">" if m[2] == "Over" else "<", m[3], p, measure=f"net_fund_flows_pct_{per}")
        return None
    if p == "etf_return":
        if m := re.fullmatch(rf"(\d+) Year - (Over|Under) ({NUM})", lab):
            return rel(">" if m[2] == "Over" else "<", m[3], p, measure=f"annualized_return_{m[1]}y")
        return None
    return generic(p, lab)


def _time(lab: str) -> dict | None:
    sess = {"Before Market Open": "before_open", "After Market Close": "after_close"}
    if m := re.fullmatch(r"(Today|Tomorrow|Yesterday)(?: (Before Market Open|After Market Close))?", lab):
        d = {"operator": "on", "value": m[1].lower(), "unit": "day", "basis": "label"}
        if m[2]:
            d["session"] = sess[m[2]]
        return d
    if m := re.fullmatch(r"(Aftermarket Today|In the Aftermarket Yesterday)", lab):
        return {"operator": "on", "value": "today" if "Today" in lab else "yesterday", "unit": "day",
                "session": "after_close", "basis": "label"}
    if m := re.fullmatch(r"Since (the Aftermarket )?Yesterday", lab):
        d = {"operator": "since", "value": "yesterday", "unit": "day", "basis": "label"}
        if m[1]:
            d["session"] = "after_close"
        return d
    if m := re.fullmatch(r"(Next|Previous) (\d+) Days", lab):
        return {"operator": "within_next" if m[1] == "Next" else "within_last", "value": int(m[2]), "unit": "days",
                "basis": "label"}
    if m := re.fullmatch(r"(This|Next|Previous) (Week|Month)", lab):
        return {"operator": "on", "value": f"{m[1].lower()}_{m[2].lower()}", "unit": m[2].lower(), "basis": "label"}
    if m := re.fullmatch(r"In the last (minute|hour|day|week|month|quarter|year)", lab):
        return {"operator": "within_last", "value": 1, "unit": m[1] + "s", "basis": "label"}
    if m := re.fullmatch(r"In the last (\d+) (minutes|hours|days|years)", lab):
        return {"operator": "within_last", "value": int(m[1]), "unit": m[2], "basis": "label"}
    if lab == "More than a year ago":
        return {"operator": "older_than", "value": 1, "unit": "years", "basis": "label"}
    if m := re.fullmatch(r"More than (\d+) years ago", lab):
        return {"operator": "older_than", "value": int(m[1]), "unit": "years", "basis": "label"}
    return None


def anomalies(prefix: str, options: list[dict]) -> list[str]:
    """Label/code inconsistencies worth reporting (not errors): direction vs code, sign vs name, duplicate codes."""
    out = []
    seen = {}
    for o in options:
        if o.get("code"):
            if o["code"] in seen:
                out.append(f"{o['code']}: same code for {seen[o['code']]!r} and {o['label']!r}")
            seen[o["code"]] = o["label"]
        s = o.get("semantics")
        if not s:
            continue
        v = o["value"]
        op = s.get("operator")
        if s.get("basis") == "label" and op in ("<", ">") and re.fullmatch(r"(Under|Over) .*", o["label"]):
            lead = v[:1] if re.match(r"[uo]-?\d", v) else ""  # u5 / o5 / u-50 style codes only
            if lead and (lead == "u") != (op == "<"):
                out.append(f"{o['code']}: label {o['label']!r} but code starts with {lead!r}")
        name = s.get("name") or ""
        if "Negative" in name and op == "<" and isinstance(s.get("value"), (int, float)) and s["value"] > 0:
            out.append(f"{o['code']}: name {name!r} but threshold <{s['value']} is positive (label {o['label']!r})")
        if s.get("measure") == "performance" and isinstance(s.get("value"), (int, float)) and s["value"] != 0:
            if (s["value"] < 0) != (op == "<"):
                out.append(f"{o['code']}: sign of {o['label']!r} does not match code direction")
    return out
