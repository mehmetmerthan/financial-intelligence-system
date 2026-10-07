"""`finviz` command (owner tests). Also: python -m company.services.finviz.cli ...

  finviz filters [--tab T] [--applies-to stock|etf|all]
  finviz describe <prefix>
  finviz find <prefix> --op OP --value V [--min A --max B] --unit U [--measure M] [--period P] [--label L]
  finviz signals | columns [--group G]
  finviz screen --filter CODE [--filter CODE ...] [--signal S] [--sort O] [--desc] [--columns 1,2,65] [--tickers A,B] [--pages N]
  finviz preset <name> [--pages N]
  finviz quote <TICKER> | news <TICKER> [--limit N] [--since-days D] | ratings <TICKER> [--limit N]
  finviz insider <TICKER> [--limit N] | prices <T1,T2,...>
  finviz health
Readable tables by default, --json for the raw result. Exit codes: 0 ok, 1 error or health problem, 2 invalid input.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from .errors import FinvizGatewayError, ValidationError
from .gateway import FinvizGateway

WIDTH = 60


def _fmt(v: Any) -> str:
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:,.4f}".rstrip("0").rstrip(".") if abs(v) < 1e6 else f"{v:,.0f}"
    if isinstance(v, list):
        return ", ".join(map(str, v))
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def table(rows: list[dict], cols: list[str] | None = None, width: int = WIDTH) -> str:
    if not rows:
        return "(no rows)"
    cols = cols or list(rows[0])
    cells = [[_fmt(r.get(c))[:width] for c in cols] for r in rows]
    w = [max(len(c), *(len(x[i]) for x in cells)) for i, c in enumerate(cols)]
    line = lambda xs: "  ".join(x.ljust(w[i]) for i, x in enumerate(xs)).rstrip()  # noqa: E731
    return "\n".join([line(cols), line(["-" * n for n in w])] + [line(x) for x in cells])


def pairs(d: dict, title: str) -> str:
    w = max((len(k) for k in d), default=0)
    return f"[{title}]\n" + "\n".join(f"  {k.ljust(w)}  {_fmt(v)}" for k, v in d.items())


def meta_line(m: dict) -> str:
    bits = [f"capability {m['capability']}", f"requests used {m['requests_used']}", f"from cache {m['from_cache']}"]
    if m.get("total_results") is not None:
        bits.append(f"total {m['total_results']}")
    if m.get("mandatory_filters_applied"):
        bits.append("mandatory filters " + ",".join(m["mandatory_filters_applied"]))
    out = "[meta] " + "; ".join(bits) + (f"\n[meta] source {', '.join(m['source_urls'])}" if m.get("source_urls") else "")
    return out + "".join(f"\n[note] {n}" for n in m.get("notes") or [])


def render(cmd: str, d: dict) -> str:
    if cmd == "quote":
        parts = [pairs(d["header"], "header"), pairs(d["snapshot"], "snapshot")]
        if d.get("profile"):
            parts.append(pairs(d["profile"], "profile"))
        return "\n".join(parts + [meta_line(d["meta"])])
    if cmd == "news":
        out = table(d["news"], ["news_datetime", "news_source", "news_headline"], 90)
        if d.get("why_moving"):
            out = pairs(d["why_moving"], "why moving") + "\n\n" + out
        return out + "\n" + meta_line(d["meta"])
    if cmd in ("ratings", "insider"):
        block = "analyst_ratings" if cmd == "ratings" else "insider_trading"
        return pairs(d["snapshot"], "snapshot") + "\n\n" + table(d[block], width=40) + "\n" + meta_line(d["meta"])
    if cmd == "prices":
        return table(d["rows"]) + f"\nmissing_tickers: {', '.join(d['missing_tickers']) or 'none'}\n" + meta_line(d["meta"])
    if cmd == "describe":
        opts = [{"code": o["code"], "label": o["label"], "semantics": o.get("semantics")} for o in d["options"]]
        return f"{d['description']}\n\n" + table(opts, width=80) + "\n" + meta_line(d["meta"])
    if cmd == "find":
        return pairs({k: d[k] for k in ("code", "label", "semantics")}, "option")
    if cmd == "build":
        return d["url"]
    rows = d.get("rows") or []
    if cmd == "filters":
        return table(rows, ["code_prefix", "name", "option_count", "description"], 70) + "\n" + meta_line(d["meta"])
    return table(rows) + (f"\ntotal: {d['total']}" if "total" in d else "") + "\n" + meta_line(d["meta"])


def _num_or_text(v: str | None) -> Any:
    if v is None:
        return None
    try:
        return float(v) if any(c in v for c in ".eE") else int(v)
    except ValueError:
        return v


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="print the raw result as JSON")
    ap = argparse.ArgumentParser(prog="finviz", description="Finviz gateway CLI (all access goes through FinvizGateway).",
                                 parents=[common])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("filters", parents=[common], help="list screener filters")
    p.add_argument("--tab")
    p.add_argument("--applies-to", default="stock", choices=["stock", "etf", "all"])
    p = sub.add_parser("describe", parents=[common], help="options of one filter")
    p.add_argument("prefix")
    p = sub.add_parser("find", parents=[common], help="intent -> option code")
    p.add_argument("prefix")
    for a in ("--op", "--value", "--min", "--max", "--unit", "--measure", "--period", "--label"):
        p.add_argument(a)
    sub.add_parser("signals", parents=[common], help="list screener signals")
    p = sub.add_parser("columns", parents=[common], help="list custom-view columns")
    p.add_argument("--group")
    p = sub.add_parser("screen", parents=[common], help="build and run a screen")
    p.add_argument("--filter", action="append", default=[], help="filter option code (repeatable, or comma-separated)")
    p.add_argument("--signal")
    p.add_argument("--sort")
    p.add_argument("--desc", action="store_true")
    p.add_argument("--columns", help="column ids or keys, comma-separated (default: Finviz custom default)")
    p.add_argument("--tickers")
    p.add_argument("--pages", type=int, default=1)
    p.add_argument("--caller", default="cli")
    p.add_argument("--build-only", action="store_true", help="print the validated URL without running it")
    p = sub.add_parser("preset", parents=[common], help="run a named preset screen")
    p.add_argument("name")
    p.add_argument("--pages", type=int, default=1)
    p.add_argument("--caller", default="cli")
    p = sub.add_parser("quote", parents=[common], help="quote of one ticker")
    p.add_argument("ticker")
    p = sub.add_parser("news", parents=[common], help="news of one ticker")
    p.add_argument("ticker")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--since-days", type=int)
    for name, what in (("ratings", "analyst ratings"), ("insider", "insider transactions")):
        p = sub.add_parser(name, parents=[common], help=f"{what} of one ticker (same page as quote)")
        p.add_argument("ticker")
        p.add_argument("--limit", type=int, default=20)
    p = sub.add_parser("prices", parents=[common], help="price, change, volume of many tickers")
    p.add_argument("tickers", help="comma-separated tickers")
    sub.add_parser("health", parents=[common], help="live check: get_quote(MSFT) + one-page screen (~2 requests)")
    return ap


def run(a: argparse.Namespace, gw: FinvizGateway) -> tuple[str, Any]:
    c = a.cmd
    if c == "filters":
        return c, gw.list_filters(a.tab, a.applies_to)
    if c == "describe":
        return c, gw.describe_filter(a.prefix)
    if c == "find":
        intent = {k: v for k, v in {"operator": a.op, "value": _num_or_text(a.value), "min": _num_or_text(a.min),
                                    "max": _num_or_text(a.max), "unit": a.unit, "measure": a.measure,
                                    "period": a.period, "label": a.label}.items() if v is not None}
        return c, gw.find_option(a.prefix, intent)
    if c == "signals":
        return c, gw.list_signals()
    if c == "columns":
        return c, gw.list_columns(a.group)
    if c == "screen":
        filters = [x for f in a.filter for x in f.split(",") if x]
        built = gw.build_screen(filters=filters, signal=a.signal, sort=a.sort, descending=a.desc,
                                columns=a.columns, tickers=a.tickers)
        if a.build_only:
            return "build", built
        return c, gw.run_screen(built.url, pages=a.pages, caller=a.caller)
    if c == "preset":
        return c, gw.run_preset_screen(a.name, pages=a.pages, caller=a.caller)
    if c == "quote":
        return c, gw.get_quote(a.ticker)
    if c == "news":
        return c, gw.get_news(a.ticker, limit=a.limit, since_days=a.since_days)
    if c == "ratings":
        return c, gw.get_analyst_ratings(a.ticker, limit=a.limit)
    if c == "insider":
        return c, gw.get_insider(a.ticker, limit=a.limit)
    if c == "prices":
        return c, gw.track_prices(a.tickers)
    raise ValueError(c)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    a = build_parser().parse_args(argv)
    try:
        gw = FinvizGateway()
        if a.cmd == "health":
            rep = gw.health()
            if a.json:
                print(json.dumps(rep, indent=2, ensure_ascii=False))
            else:
                print(pairs(rep["checked"], "checked") + "\n" + pairs(rep["fetcher"], "fetcher"))
                print(f"requests used: {rep['requests_used']}")
                print("health: OK" if rep["ok"] else "health: PROBLEMS\n" + "\n".join(f"  - {p}" for p in rep["problems"]))
            return 0 if rep["ok"] else 1
        cmd, result = run(a, gw)
        d = result.to_dict()
        print(json.dumps(d, indent=2, ensure_ascii=False) if a.json else render(cmd, d))
        return 0
    except FinvizGatewayError as e:
        d = e.to_dict()
        print(json.dumps(d, indent=2, ensure_ascii=False, default=str) if a.json else f"ERROR {d['error']}: {e}",
              file=sys.stdout if a.json else sys.stderr)
        return 2 if isinstance(e, ValidationError) else 1


if __name__ == "__main__":
    raise SystemExit(main())
