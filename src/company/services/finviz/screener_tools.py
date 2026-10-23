"""Screener toolset (no network): list_filters, describe_filter, find_option, list_signals, list_columns,
build_screen, plus parse_screen_url for run_screen. Every code is validated against the catalog; Finviz ignores
unknown codes silently, so nothing unvalidated ever leaves the gateway.
"""
from __future__ import annotations

import math
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

from .catalog import Catalog, nearest
from .errors import ValidationError
from .rules import Rules, check_filter_code

TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.-]{0,9}$")   # catalog validator `ticker`
MAX_TICKERS = 100                                       # catalog validator `tickers`
V0_VIEW = "151"
URL_PARAMS = ("v", "s", "f", "o", "t", "c")
OPERATORS = {">": ">", "over": ">", "above": ">", "<": "<", "under": "<", "below": "<", ">=": ">=", "<=": "<=",
             "=": "=", "==": "=", "between": "between"}
UNITS = {"%": ("%", 1), "pct": ("%", 1), "percent": ("%", 1), "usd": ("USD", 1), "$": ("USD", 1),
         "k$": ("USD", 1e3), "$k": ("USD", 1e3), "m$": ("USD", 1e6), "$m": ("USD", 1e6), "b$": ("USD", 1e9),
         "$b": ("USD", 1e9), "t$": ("USD", 1e12), "shares": ("shares", 1), "k": ("shares", 1e3),
         "m": ("shares", 1e6), "b": ("shares", 1e9), "ratio": ("ratio", 1), "x": ("ratio", 1), "index": ("index", 1)}
SEMANTIC_KEYS = ("measure", "period", "name", "session", "subject", "reference")
INTENT_KEYS = {"operator", "value", "min", "max", "unit", "label", *SEMANTIC_KEYS}


def normalize_tickers(tickers: Any, input_name: str = "tickers") -> list[str]:
    if isinstance(tickers, str):
        tickers = [t for t in re.split(r"[,\s]+", tickers) if t]
    if not isinstance(tickers, (list, tuple)) or not tickers:
        raise ValidationError(input_name, tickers, "give 1-100 tickers")
    out = []
    for t in tickers:
        u = str(t).strip().upper()
        if not TICKER_RE.match(u):
            raise ValidationError(input_name, t, "bad ticker (uppercase symbol, regex ^[A-Z0-9][A-Z0-9.-]{0,9}$)")
        if u not in out:
            out.append(u)
    if len(out) > MAX_TICKERS:
        raise ValidationError(input_name, len(out), f"at most {MAX_TICKERS} tickers per call")
    return out


def _unit(u: Any) -> tuple[str | None, float]:
    if u is None:
        return None, 1
    s = str(u).strip()
    if s.lower() in UNITS:
        return UNITS[s.lower()]
    if s.lower().startswith("recommendation"):
        return "recommendation", 1
    return s.lower().rstrip("s") or None, 1  # days/day, weeks/week, years/year ...


def _cat_unit(u: str | None) -> str | None:
    if u is None:
        return None
    if u in ("%", "USD", "shares", "ratio", "index"):
        return u
    return "recommendation" if u.startswith("recommendation") else u.lower().rstrip("s")


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-12)
    return str(a).strip().lower() == str(b).strip().lower()


def _num(v: Any) -> Any:
    if isinstance(v, str):
        try:
            return float(v.replace(",", ""))
        except ValueError:
            return v
    return v


class ScreenerTools:
    def __init__(self, catalog: Catalog, rules: Rules, base_url: str) -> None:
        self.catalog, self.rules, self.base_url = catalog, rules, base_url.rstrip("/")

    # ------------------------------------------------------------------ catalog views
    def _filter(self, code_prefix: Any) -> dict:
        p = str(code_prefix or "").strip().lower().rstrip("_")
        f = self.catalog.filter_by_prefix.get(p)
        if f is None:
            by_label = {x["label"].lower().rstrip("."): x for x in self.catalog.filters}
            f = by_label.get(p.rstrip("."))
        if f is None:
            raise ValidationError("code_prefix", code_prefix, "unknown filter (list_filters shows the code prefixes)",
                                  nearest(p, list(self.catalog.filter_by_prefix)))
        return f

    def list_filters(self, tab: str | None = None, applies_to: str = "stock") -> tuple[list[dict], list[str]]:
        tabs = [t["tab"] for t in self.catalog.tree["tabs"]]
        if tab is not None and tab not in tabs:
            raise ValidationError("tab", tab, "unknown tab", nearest(tab, tabs))
        allowed = {"stock": ("stock", "both"), "etf": ("etf", "both"), "all": ("stock", "etf", "both")}
        if applies_to not in allowed:
            raise ValidationError("applies_to", applies_to, "must be stock, etf or all", list(allowed))
        rows, hidden = [], []
        for t in self.catalog.tree["tabs"]:
            if tab is not None and t["tab"] != tab:
                continue
            for f in t["filters"]:
                if f["applies_to"] not in allowed[applies_to]:
                    continue
                if f["availability"] != "free":
                    hidden.append(f["name"])
                    continue
                rows.append({"name": f["name"], "code_prefix": f["code_prefix"], "description": f["description"],
                             "option_count": f["option_count"]})
        notes = [f"Elite only, not available: {', '.join(hidden)}"] if hidden else []
        return rows, notes

    def describe_filter(self, code_prefix: str) -> tuple[dict, list[str]]:
        f = self._filter(code_prefix)
        if f["option_style"] == "elite_locked" or not any(o["availability"] == "free" and o.get("code") for o in f["options"]):
            raise ValidationError("code_prefix", code_prefix, f"filter {f['code_prefix']} ({f['label']}) is Elite only; "
                                  "it has no free option and cannot be used (list_filters shows the free filters)")
        options, notes = [], []
        elite = sum(1 for o in f["options"] if o["availability"] != "free" and o["kind"] != "custom_range")
        for o in f["options"]:
            if o["availability"] == "free" and o.get("code"):
                options.append({"label": o["label"], "code": o["code"], "semantics": o.get("semantics")})
            elif o["availability"] == "free" and not o.get("code"):
                notes.append(f"option {o['label']!r} has no URL code and cannot be used")
        if elite:
            notes.append(f"{elite} Elite-only options are not available")
        if (f.get("custom_range") or {}).get("offered"):
            notes.append("custom ranges are Elite only (not available)")
        return {"description": f["description_en"], "options": options}, notes

    def find_option(self, code_prefix: str, intent: Any) -> dict:
        f = self._filter(code_prefix)
        if not isinstance(intent, dict) or not intent:
            raise ValidationError("intent", intent, "intent must be an object such as "
                                  "{operator: '<', value: 300, unit: 'M$'} (or {label: ...} for list filters)")
        extra = set(intent) - INTENT_KEYS
        if extra:
            raise ValidationError("intent", intent, f"unknown intent keys {sorted(extra)}", sorted(INTENT_KEYS))
        free = [o for o in f["options"] if o["availability"] == "free" and o.get("code")]
        if not free:
            raise ValidationError("code_prefix", f["code_prefix"], "filter has no free option (Elite only)")
        if "label" in intent:
            want = str(intent["label"]).strip().lower()
            hits = [o for o in free if want in (o["label"].lower(), str(o["value"]).lower(), o["code"].lower())]
            if len(hits) == 1:
                return {"code": hits[0]["code"], "label": hits[0]["label"], "semantics": hits[0].get("semantics")}
            raise ValidationError("intent", intent, f"no option of {f['code_prefix']} has this label",
                                  [f"{o['code']} ({o['label']})" for o in self._nearest_labels(want, free)])
        parsed = [o for o in free if o.get("semantics")]
        if not parsed:
            raise ValidationError("intent", intent, f"{f['code_prefix']} is a list filter without structured meaning; "
                                  "give {label: ...} (describe_filter lists the labels)",
                                  [f"{o['code']} ({o['label']})" for o in free[:5]])
        op = OPERATORS.get(str(intent.get("operator", "")).strip().lower(), str(intent.get("operator", "")).strip().lower())
        if not op:
            raise ValidationError("intent", intent, "operator missing (>, <, >=, <=, =, between, ...)")
        unit, scale = _unit(intent.get("unit"))

        def scaled(v):
            v = _num(v)
            return v * scale if isinstance(v, (int, float)) and not isinstance(v, bool) else v

        want = {"value": scaled(intent["value"])} if "value" in intent else {}
        if "min" in intent or "max" in intent:
            want.update({"min": scaled(intent.get("min")), "max": scaled(intent.get("max"))})
        if not want:
            raise ValidationError("intent", intent, "give value, or min and max")
        hits = []
        for o in parsed:
            s = o["semantics"]
            if s.get("operator") != op or _cat_unit(s.get("unit")) != unit:
                continue
            if not all(k in s and _same(s[k], v) for k, v in want.items()):
                continue
            if any(k in intent and not (k in s and _same(s[k], intent[k])) for k in SEMANTIC_KEYS):
                continue
            hits.append(o)
        if len(hits) == 1:
            return {"code": hits[0]["code"], "label": hits[0]["label"], "semantics": hits[0]["semantics"]}
        if len(hits) > 1:
            raise ValidationError("intent", intent, "several options match; add measure/period/name to choose",
                                  [f"{o['code']} ({o['label']})" for o in hits])
        raise ValidationError("intent", intent, f"no option of {f['code_prefix']} matches exactly (values are "
                              "compared after unit normalisation: M$ = 1,000,000 USD)",
                              [f"{o['code']} ({o['label']})" for o in self._nearest_semantics(op, unit, want, parsed)])

    @staticmethod
    def _nearest_labels(want: str, options: list[dict]) -> list[dict]:
        names = nearest(want, [o["label"] for o in options])
        return [next(o for o in options if o["label"] == n) for n in names] or options[:5]

    @staticmethod
    def _nearest_semantics(op: str, unit: str | None, want: dict, options: list[dict]) -> list[dict]:
        target = next((v for v in (want.get("value"), want.get("min"), want.get("max")) if isinstance(v, (int, float))), None)

        def score(o):
            s = o["semantics"]
            v = next((s.get(k) for k in ("value", "min", "max") if isinstance(s.get(k), (int, float))), None)
            dist = abs(math.log10(abs(v) + 1) - math.log10(abs(target) + 1)) if v is not None and target is not None else 99
            return (_cat_unit(s.get("unit")) != unit, s.get("operator") != op, dist)

        return sorted(options, key=score)[:5]

    def list_signals(self) -> list[dict]:
        return [{"name": s["name"], "code": s["code"]} for s in self.catalog.tree["signals"]]

    def list_columns(self, group: str | None = None) -> list[dict]:
        groups = [g["group"] for g in self.catalog.tree["column_groups"]]
        if group is not None and group not in groups:
            raise ValidationError("group", group, "unknown column group", nearest(group, groups))
        return [{"id": c["id"], "header": c["header_label"], "group": c["group"], "key": c["key"]}
                for c in self.catalog.columns.values() if (group is None or c["group"] == group)
                and c["id"] in self.catalog.page_columns]     # the columns the screener page can be read for

    # ------------------------------------------------------------------ screens
    def _columns(self, columns: Any) -> list[int]:
        if columns is None:
            ids = self.catalog.default_columns()
        else:
            if isinstance(columns, str):
                columns = [c for c in re.split(r"[,\s]+", columns) if c]
            ids = []
            for c in columns:
                s = str(c).strip()
                if s.isdigit() and int(s) in self.catalog.columns:
                    cid = int(s)
                elif s in self.catalog.column_by_key:
                    cid = self.catalog.column_by_key[s]["id"]
                else:
                    raise ValidationError("columns", c, "unknown column (list_columns shows ids and keys)",
                                          nearest(s, [str(i) for i in self.catalog.columns] + list(self.catalog.column_by_key)))
                if cid in ids:
                    raise ValidationError("columns", c, "column given twice")
                ids.append(cid)
        if 1 not in ids:  # the ticker column is always returned (screen log, missing tickers)
            ids.insert(1 if ids[:1] == [0] else 0, 1)
        unmapped = [i for i in ids if i not in self.catalog.page_columns]
        if unmapped:
            etf = [i for i in unmapped if i in self.catalog.etf_only_columns]
            why = (f"columns {etf} are ETF-only, the stocks page does not show them" if etf == unmapped else
                   f"the page computes or codes their values ({[i for i in unmapped if i not in etf]})" +
                   (f"; columns {etf} are ETF-only" if etf else ""))
            raise ValidationError("columns", unmapped, f"not available on Finviz's screener page since 2026-10-21 "
                                  f"({why}); list_columns shows the columns that are",
                                  [str(i) for i in sorted(self.catalog.page_columns)])
        return ids

    def build_screen(self, filters: Any = None, signal: str | None = None, sort: str | None = None,
                     descending: bool = False, view: Any = V0_VIEW, columns: Any = None, tickers: Any = None) -> dict:
        """Validate every choice; -> {url, parts, mandatory_filters, notes}. Mandatory filters are added at run time."""
        if isinstance(filters, str):
            filters = [x for x in re.split(r"[,\s]+", filters) if x]
        codes, by_prefix = [], {}
        for code in filters or []:
            code = str(code).strip()
            f, _ = check_filter_code(self.catalog, code)
            if f["code_prefix"] in by_prefix and by_prefix[f["code_prefix"]] != code:
                raise ValidationError("filters", [by_prefix[f["code_prefix"]], code],
                                      f"two options of one filter ({f['code_prefix']}, {f['label']}); keep one")
            if code not in codes:
                by_prefix[f["code_prefix"]] = code
                codes.append(code)
        self.rules.merge(codes)  # a conflict with a mandatory filter is reported now, not only at run time
        if signal not in (None, ""):
            if signal not in self.catalog.signal_by_code:
                raise ValidationError("signal", signal, "unknown signal (list_signals)", nearest(signal, list(self.catalog.signal_by_code)))
        else:
            signal = None
        if sort not in (None, ""):
            sort = str(sort).strip()
            if sort.startswith("-"):
                sort, descending = sort[1:], True
            if sort not in self.catalog.sort_codes:
                raise ValidationError("sort", sort, "unknown sort code", nearest(sort, sorted(self.catalog.sort_codes)))
        else:
            sort = None
        view = str(view if view not in (None, "") else V0_VIEW).strip()
        if view not in self.catalog.views:
            raise ValidationError("view", view, "unknown view", nearest(view, list(self.catalog.views)))
        if self.catalog.views[view]["availability"] != "free":
            raise ValidationError("view", view, f"view is {self.catalog.views[view]['availability']}", [V0_VIEW])
        if view != V0_VIEW:
            raise ValidationError("view", view, "v0 runs the custom view 151 only (its rows map to column keys); "
                                  "choose the columns you need with list_columns", [V0_VIEW])
        ids = self._columns(columns)
        tick = normalize_tickers(tickers) if tickers not in (None, "", []) else []
        params = [("v", view)]
        if signal:
            params.append(("s", signal))
        if codes:
            params.append(("f", ",".join(codes)))
        if sort:
            params.append(("o", ("-" if descending else "") + sort))
        if tick:
            params.append(("t", ",".join(tick)))
        params.append(("c", ",".join(map(str, ids))))
        url = self.base_url + "/screener/stocks?" + "&".join(f"{k}={v}" for k, v in params)   # since 2026-10-21
        notes = [f"mandatory filters added when the screen runs: {', '.join(self.rules.required)}"] if self.rules.required else []
        if self.rules.row_bounds:
            notes.append(f"row bounds applied when the screen runs: {self.rules.describe_bounds()} (rows outside them "
                         "or without a value are dropped)")
        return {"url": url, "parts": {"filters": codes, "signal": signal, "sort": sort, "descending": bool(descending and sort),
                                      "view": view, "columns": ids, "tickers": tick},
                "mandatory_filters": list(self.rules.required), "notes": notes}

    def parse_screen_url(self, url: str) -> dict:
        """A screener URL (from build_screen) -> build_screen arguments; anything else is a ValidationError."""
        u = urlparse(str(url).strip())
        host = urlparse(self.base_url).hostname
        if u.scheme and (u.hostname or "").removeprefix("www.") != host.removeprefix("www."):
            raise ValidationError("url", url, f"not a {host} URL; use a URL returned by build_screen")
        if u.path.rstrip("/") not in ("/screener", "screener", "/screener/stocks", "screener/stocks"):
            raise ValidationError("url", url, "not a screener URL; use a URL returned by build_screen")
        q = parse_qs(u.query, keep_blank_values=True)
        bad = [k for k in q if k not in URL_PARAMS]
        if bad:
            raise ValidationError("url", url, f"unsupported parameters {bad} (paging is the pages input)", list(URL_PARAMS))
        dup = [k for k, v in q.items() if len(v) > 1]
        if dup:
            raise ValidationError("url", url, f"parameter given twice: {dup}")
        g = {k: v[0] for k, v in q.items()}
        if "v" not in g:
            raise ValidationError("url", url, "missing v=151 (use a URL returned by build_screen)")
        sort = g.get("o") or None
        return {"filters": [x for x in g.get("f", "").split(",") if x], "signal": g.get("s") or None,
                "sort": sort.lstrip("-") if sort else None, "descending": bool(sort and sort.startswith("-")),
                "view": g["v"], "columns": [x for x in g.get("c", "").split(",") if x] or None,
                "tickers": [x for x in g.get("t", "").split(",") if x] or None}
