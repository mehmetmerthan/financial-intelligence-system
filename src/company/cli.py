"""`company` command (docs/versions/v0.md §11).

  company run-daily --go [--dry-run] [--force] [--calibration]
  company measure --go [--dry-run]
  company report daily [DATE] [--dry-run]
  company status [--dry-run]
  company verify-prices --go
  company rehearsal --go [--max-candidates N]

The commands that can make live requests (run-daily, measure, verify-prices, rehearsal) refuse without --go, before
any network call, database write or lock (docs/decisions/0002 D41). --go is the owner's go for that run.

Exit codes: 0 done (or not a trading day), 2 refused (no --go, outside the start window, or another run holds the
lock), 1 any failure, late step, block or budget stop. Every run also logs to logs/company.log.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys

from company.core.clock import NY, SystemClock, load_calendar
from company.core.config import Paths


def _logging(paths: Paths) -> None:
    paths.logs_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("company")
    if any(getattr(h, "_company", False) for h in root.handlers):
        return
    fh = logging.FileHandler(paths.logs_dir / "company.log", encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    fh._company = True  # type: ignore[attr-defined]
    eh = logging.StreamHandler(sys.stderr)
    eh.setLevel(logging.WARNING)
    eh.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    eh._company = True  # type: ignore[attr-defined]
    root.addHandler(fh)
    root.addHandler(eh)
    root.setLevel(logging.INFO)


def _company(args: argparse.Namespace):
    from company.app import Company
    company = Company.build(dry_run=getattr(args, "dry_run", False))
    _logging(company.paths)
    return company


def _refused_without_go(args: argparse.Namespace) -> bool:
    """The first check of every live command: without --go nothing is built, loaded, written or locked (D41)."""
    if args.go:
        return False
    print(f"company {args.command} can make live requests (Finviz page loads, LLM API calls) and runs only with --go, "
          "the owner's go for this run (docs/decisions/0002 D41); refused, nothing was done", file=sys.stderr)
    return True


def _print(outcome) -> int:
    for line in outcome.lines:
        print(line)
    return outcome.exit_code


def cmd_run_daily(args: argparse.Namespace) -> int:
    from company.app import daily
    if args.max_candidates is not None and not args.dry_run:
        print("--max-candidates works only with --dry-run (a real run takes max_candidates from config/company.yaml)",
              file=sys.stderr)
        return 2
    if _refused_without_go(args):
        return 2
    company = _company(args)
    if args.max_candidates is not None:
        company.config = company.config.model_copy(update={"max_candidates": args.max_candidates})
    return _print(daily(company, force=args.force, calibration=args.calibration))


def cmd_measure(args: argparse.Namespace) -> int:
    from company.app import measure
    if _refused_without_go(args):
        return 2
    return _print(measure(_company(args)))


def cmd_report(args: argparse.Namespace) -> int:
    from company.app import report_daily
    if args.kind == "weekly":
        from company.app import report_weekly
        return _print(report_weekly(_company(args)))
    day = dt.date.fromisoformat(args.date) if args.date else None
    return _print(report_daily(_company(args), day))


def cmd_status(args: argparse.Namespace) -> int:
    from company.app import status
    return _print(status(_company(args)))


def cmd_verify_prices(args: argparse.Namespace) -> int:
    from company.services.finviz import FinvizGateway, FinvizGatewayError
    from company.services.prices.verify import in_window, report, verify

    if _refused_without_go(args):
        return 2
    paths = Paths.default()
    calendar, now = load_calendar(paths.root), SystemClock().now()
    if not in_window(now, calendar):
        print("verify-prices runs only on trading days between 07:00 and 09:15 New York time (docs/versions/v0.md "
              "§6.2); refused", file=sys.stderr)
        return 2
    try:
        d = verify(FinvizGateway(paths.root), now)
    except FinvizGatewayError as e:
        print(json.dumps(e.to_dict(), ensure_ascii=False), file=sys.stderr)
        return 1
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    saved = paths.data_dir / f"verify-prices-{now.astimezone(NY):%Y-%m-%d-%H%M}.json"
    saved.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(d, ensure_ascii=False, indent=2) if args.json else report(d))
    print()
    print(f"saved: {saved}")
    sc = d["screener"]
    return 1 if sc["missing_tickers"] or sc["failed_tickers"] or sc["errors"] else 0


def _go(p: argparse.ArgumentParser) -> None:
    p.add_argument("--go", action="store_true",
                   help="required: the owner's go for this live run (Finviz page loads, LLM API calls)")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="company", description="The v0 prediction lab (docs/versions/v0.md).")
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("run-daily", help="the daily run (trading days, 07:00-09:15 New York)")
    r.add_argument("--dry-run", action="store_true", help="fake LLM, separate database data/dryrun.db")
    r.add_argument("--force", action="store_true", help="start outside the start window (cutoffs still apply)")
    r.add_argument("--calibration", action="store_true", help="the measuring run: 5 candidates, wide max_tokens")
    r.add_argument("--max-candidates", type=int, help="dry runs only: override max_candidates for this run")
    _go(r)
    r.set_defaults(func=cmd_run_daily)

    m = sub.add_parser("measure", help="price capture and outcome measurement only")
    m.add_argument("--dry-run", action="store_true")
    _go(m)
    m.set_defaults(func=cmd_measure)

    rep = sub.add_parser("report", help="write a report to data/reports/ and print its path")
    rep.add_argument("kind", choices=["daily", "weekly"])
    rep.add_argument("date", nargs="?", help="trading date of the daily report (default: the latest run)")
    rep.add_argument("--dry-run", action="store_true")
    rep.set_defaults(func=cmd_report)

    st = sub.add_parser("status", help="last runs, spend, open measurements, cohort")
    st.add_argument("--dry-run", action="store_true")
    st.set_defaults(func=cmd_status)

    v = sub.add_parser("verify-prices", help="one-off pre-market check of the screener price columns (3 page loads)")
    v.add_argument("--json", action="store_true")
    _go(v)
    v.set_defaults(func=cmd_verify_prices)

    rh = sub.add_parser("rehearsal", help="the screener, the analysts and the CEO with the real models on today's "
                                          "data, for review (costs API money; data/dryrun.db, never measured)")
    rh.add_argument("--max-candidates", type=int, help="candidates for this rehearsal (default 8)")
    _go(rh)
    rh.set_defaults(func=cmd_rehearsal)
    return p


def cmd_rehearsal(args: argparse.Namespace) -> int:
    from company.app import Company, rehearsal
    if args.max_candidates is not None and args.max_candidates < 1:
        print("--max-candidates must be at least 1", file=sys.stderr)
        return 2
    if _refused_without_go(args):
        return 2
    company = Company.build(rehearsal=True)
    _logging(company.paths)
    if args.max_candidates is None:
        return _print(rehearsal(company))
    return _print(rehearsal(company, max_candidates=args.max_candidates))


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except Exception:                                    # logged with its traceback, then a non-zero exit
        logging.getLogger("company.cli").exception("company %s failed", args.command)
        raise


if __name__ == "__main__":
    raise SystemExit(main())
