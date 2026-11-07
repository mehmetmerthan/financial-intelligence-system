"""`company` command (docs/versions/v0.md §11).

  company run-daily --go [--dry-run] [--force] [--calibration]
  company measure --go [--dry-run]
  company report daily [DATE] [--dry-run]
  company status [--dry-run]
  company rehearsal --go [--max-candidates N]
  company ask "<request>" --go [--max-candidates N]
  company lab fetch --go [--start DATE] [--end DATE]
  company lab study [--holdout-from DATE] [--min-price USD]
  company lab exits [--holdout-from DATE] [--min-price USD]
  company lab filings --go [--since DATE]
  company lab earnings [--holdout-from DATE] [--min-price USD]
  company lab dilution [--holdout-from DATE] [--min-price USD]
  company lab form4 --go
  company lab insiders [--holdout-from DATE] [--min-price USD]
  company lab news --go [--since DATE]
  company lab catalysts [--holdout-from DATE] [--min-price USD]
  company lab replay --go [--per-day N] [--cap-usd USD] [--threads N]
  company lab replay-report

The commands that can make live requests (run-daily, measure, rehearsal, ask, lab fetch, lab filings) refuse
without --go, before any network call, database write or lock (docs/decisions/0002 D41). --go is the owner's go for
that run.

Exit codes: 0 done (or not a trading day), 2 refused (no --go, outside the start window, or another run holds the
lock), 1 any failure, late step, block or budget stop. Every run also logs to logs/company.log.
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys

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


def _refused_without_go(args: argparse.Namespace, what: str = "Finviz page loads, LLM API calls") -> bool:
    """The first check of every live command: without --go nothing is built, loaded, written or locked (D41)."""
    if args.go:
        return False
    print(f"company {args.command} can make live requests ({what}) and runs only with --go, "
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

    rh = sub.add_parser("rehearsal", help="the screener, the analysts and the CEO with the real models on today's "
                                          "data, for review (costs API money; data/dryrun.db, never measured)")
    rh.add_argument("--max-candidates", type=int, help="candidates for this rehearsal (default 8)")
    _go(rh)
    rh.set_defaults(func=cmd_rehearsal)

    ak = sub.add_parser("ask", help="the firm on your request, with the real models (costs API money; production "
                                    "database; the picks are measured; refused 06:30-09:30 New York on trading days)")
    ak.add_argument("request", help="what you are looking for, in your words (the mandate's limits still apply)")
    ak.add_argument("--max-candidates", type=int, help="candidates for this request (default 8)")
    _go(ak)
    ak.set_defaults(func=cmd_ask)

    lab = sub.add_parser("lab", help="the Lab's event studies on Alpaca's daily bars (D56)")
    lab_sub = lab.add_subparsers(dest="lab_command", required=True)
    lf = lab_sub.add_parser("fetch", help="Alpaca's asset list and the universe's daily bars into data/lab.db "
                                          "(Alpaca only; resumable)")
    lf.add_argument("--start", help="first session (default 2024-01-01)")
    lf.add_argument("--end", help="last session (default: yesterday, New York)")
    lf.add_argument("--db", default="lab.db", help="the Lab database under data/ (default lab.db; e.g. lab-2020.db "
                                                   "for an earlier period)")
    _go(lf)
    ls = lab_sub.add_parser("study", help="the event studies on data/lab.db (offline); report in data/reports/lab/")
    ls.add_argument("--holdout-from", help="first entry day of the holdout period (default 2025-07-01)")
    ls.add_argument("--min-price", type=float,
                    help="the universe's price floor in USD (default: the firm's, config/finviz_rules.yaml)")
    le = lab_sub.add_parser("exits", help="the exit-rule study on data/lab.db: gaps bought at their open under a fixed "
                                          "grid of exit rules (offline); report in data/reports/lab/")
    le.add_argument("--holdout-from", help="first entry day of the holdout period (default 2025-07-01)")
    le.add_argument("--min-price", type=float,
                    help="the universe's price floor in USD (default: the firm's, config/finviz_rules.yaml)")
    lg = lab_sub.add_parser("filings", help="SEC EDGAR filings of every symbol with bars into data/lab.db (SEC only; "
                                            "resumable)")
    lg.add_argument("--since", help="first filing day (default 2023-12-01)")
    _go(lg)
    ln = lab_sub.add_parser("earnings", help="the earnings study on data/lab.db: earnings reactions bought at their "
                                             "open (offline); report in data/reports/lab/")
    ln.add_argument("--holdout-from", help="first entry day of the holdout period (default 2025-07-01)")
    ln.add_argument("--min-price", type=float,
                    help="the universe's price floor in USD (default: the firm's, config/finviz_rules.yaml)")
    ld = lab_sub.add_parser("dilution", help="the Risk veto's study on data/lab.db: the firm's trade split by the "
                                             "Risk rules' flags at its open (offline); report in data/reports/lab/")
    ld.add_argument("--holdout-from", help="first entry day of the holdout period (default 2025-07-01)")
    ld.add_argument("--min-price", type=float,
                    help="the universe's price floor in USD (default: the firm's, config/finviz_rules.yaml)")
    l4 = lab_sub.add_parser("form4", help="SEC's quarterly insider data sets (Forms 3, 4, 5) into data/lab/form345/ "
                                          "and their purchases into data/lab.db (SEC only; resumable)")
    l4.add_argument("--db", default="lab.db", help="the Lab database under data/ (default lab.db)")
    l4.add_argument("--first-quarter", default="2023q4", help="the first quarter (default 2023q4)")
    _go(l4)
    li = lab_sub.add_parser("insiders", help="the insider study on data/lab.db: the firm's trade after directors' and "
                                             "officers' purchases (offline); report in data/reports/lab/")
    li.add_argument("--holdout-from", help="first entry day of the holdout period (default 2025-07-01)")
    li.add_argument("--min-price", type=float,
                    help="the universe's price floor in USD (default: the firm's, config/finviz_rules.yaml)")
    li.add_argument("--db", default="lab.db", help="the Lab database under data/ (default lab.db)")
    lw = lab_sub.add_parser("news", help="Alpaca's news headlines of every gap session's stocks into data/lab.db "
                                          "(Alpaca only; resumable)")
    lw.add_argument("--since", help="first session (default: every gap session in data/lab.db)")
    lw.add_argument("--db", default="lab.db", help="the Lab database under data/ (default lab.db)")
    _go(lw)
    lc = lab_sub.add_parser("catalysts", help="the catalyst study on data/lab.db: gaps with and without fresh news, by "
                                              "kind of news (offline); report in data/reports/lab/")
    lc.add_argument("--holdout-from", help="first entry day of the holdout period (default 2025-07-01)")
    lc.add_argument("--min-price", type=float,
                    help="the universe's price floor in USD (default: the firm's, config/finviz_rules.yaml)")
    lc.add_argument("--db", default="lab.db", help="the Lab database under data/ (default lab.db)")
    lr = lab_sub.add_parser("replay", help="the news analyst and the CEO replayed on gaps after the models' training "
                                           "data (SEC and Anthropic; costs API money in its own ledger; resumable)")
    lr.add_argument("--per-day", type=int, default=8, help="gaps per session (default 8)")
    lr.add_argument("--cap-usd", type=float, default=300.0, help="the replay's spending cap (default 300)")
    lr.add_argument("--threads", type=int, default=6, help="calls in parallel (default 6)")
    _go(lr)
    lab_sub.add_parser("replay-report", help="the replay's report again (offline)")
    lsd = lab_sub.add_parser("swing-data", help="Alpaca's asset list with its lending flags and SPY's, QQQ's and "
                                                "IWM's daily bars since 2019 into data/lab.db (Alpaca only, D65)")
    _go(lsd)
    lsw = lab_sub.add_parser("swing", help="the short-term strategies on data/lab-2020.db and data/lab.db (offline, "
                                           "D65); report in data/reports/lab/")
    lsw.add_argument("--holdout-from", help="first entry day of the holdout period (default 2025-07-01)")
    lsw.add_argument("--min-price", type=float,
                     help="the universe's price floor in USD (default: the firm's, config/finviz_rules.yaml)")
    lab.set_defaults(func=cmd_lab)
    return p


def cmd_lab(args: argparse.Namespace) -> int:
    day = lambda v: dt.date.fromisoformat(v) if v else None      # noqa: E731
    if args.lab_command == "fetch":
        args.command = "lab fetch"
        if _refused_without_go(args, "Alpaca market-data requests and its asset list"):
            return 2
    if args.lab_command == "news":
        args.command = "lab news"
        if _refused_without_go(args, "Alpaca market-data requests (news)"):
            return 2
    if args.lab_command == "swing-data":
        args.command = "lab swing-data"
        if _refused_without_go(args, "Alpaca market-data requests and its asset list"):
            return 2
    if args.lab_command == "replay":
        args.command = "lab replay"
        if _refused_without_go(args, "SEC EDGAR requests and Anthropic calls (API money)"):
            return 2
    if args.lab_command in ("filings", "form4"):
        args.command = f"lab {args.lab_command}"
        if _refused_without_go(args, "SEC EDGAR requests"):
            return 2
    from company.lab.commands import (dilution_command, earnings_command, exits_command, fetch_command,
                                      filings_command, form4_command, insiders_command, news_command,
                                      catalysts_command, replay_command, replay_report_command, study_command,
                                      swing_command, swing_data_command)
    paths = Paths.default()
    if args.lab_command == "fetch":
        _logging(paths)
        code, lines = fetch_command(paths, day(args.start), day(args.end), db=args.db)
    elif args.lab_command == "filings":
        _logging(paths)
        code, lines = filings_command(paths, day(args.since))
    elif args.lab_command == "form4":
        _logging(paths)
        code, lines = form4_command(paths, db_name=args.db, first_quarter=args.first_quarter)
    elif args.lab_command == "news":
        _logging(paths)
        code, lines = news_command(paths, day(args.since), db_name=args.db)
    elif args.lab_command == "catalysts":
        code, lines = catalysts_command(paths, day(args.holdout_from), args.min_price, db_name=args.db)
    elif args.lab_command == "replay":
        _logging(paths)
        code, lines = replay_command(paths, args.per_day, args.cap_usd, args.threads)
    elif args.lab_command == "replay-report":
        code, lines = replay_report_command(paths)
    elif args.lab_command == "swing-data":
        _logging(paths)
        code, lines = swing_data_command(paths)
    elif args.lab_command == "swing":
        code, lines = swing_command(paths, day(args.holdout_from), args.min_price)
    elif args.lab_command == "insiders":
        code, lines = insiders_command(paths, day(args.holdout_from), args.min_price, db_name=args.db)
    elif args.lab_command == "earnings":
        code, lines = earnings_command(paths, day(args.holdout_from), args.min_price)
    elif args.lab_command == "dilution":
        code, lines = dilution_command(paths, day(args.holdout_from), args.min_price)
    elif args.lab_command == "exits":
        code, lines = exits_command(paths, day(args.holdout_from), args.min_price)
    else:
        code, lines = study_command(paths, day(args.holdout_from), args.min_price)
    for line in lines:
        print(line)
    return code


def cmd_ask(args: argparse.Namespace) -> int:
    from company.app import ASK_CANDIDATES, ask
    if args.max_candidates is not None and args.max_candidates < 1:
        print("--max-candidates must be at least 1", file=sys.stderr)
        return 2
    if _refused_without_go(args):
        return 2
    company = _company(args)
    return _print(ask(company, args.request, max_candidates=args.max_candidates or ASK_CANDIDATES))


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
