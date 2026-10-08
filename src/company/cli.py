"""`company` command (docs/versions/v0.md §11). Stage 3a: `verify-prices`; the other commands follow in stage 5."""
from __future__ import annotations

import argparse
import json
import sys

from company.core.clock import SystemClock, load_calendar
from company.core.config import Paths


def cmd_verify_prices(args: argparse.Namespace) -> int:
    from company.services.finviz import FinvizGateway, FinvizGatewayError
    from company.services.prices.verify import in_window, report, verify

    paths = Paths.default()
    calendar, now = load_calendar(paths.root), SystemClock().now()
    if not in_window(now, calendar) and not args.anytime:
        print("verify-prices runs only on trading days between 07:00 and 09:15 New York time (docs/versions/v0.md "
              "§6.2); refused", file=sys.stderr)
        return 2
    try:
        d = verify(FinvizGateway(paths.root), now, calendar)
    except FinvizGatewayError as e:
        print(json.dumps(e.to_dict(), ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(d, ensure_ascii=False, indent=2) if args.json else report(d))
    return 1 if d["missing"] or d["errors"] else 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="company", description="The v0 prediction lab (docs/versions/v0.md).")
    sub = p.add_subparsers(dest="command", required=True)
    v = sub.add_parser("verify-prices", help="one-off pre-market check of the screener price columns (3 page loads)")
    v.add_argument("--json", action="store_true")
    v.add_argument("--anytime", action="store_true", help=argparse.SUPPRESS)   # offline tests only
    v.set_defaults(func=cmd_verify_prices)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
