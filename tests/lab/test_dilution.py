"""The Lab's dilution study, offline: the Risk rules' flags at each gap's open from the filings and reverse splits known
then, the groups, the day-resampled contrast, the report and the command. Constructed bars and filings (test values)."""
from __future__ import annotations

import datetime as dt
import math

import pytest

from company.core.config import Paths
from company.departments.risk.rules import RiskSettings
from company.lab.commands import dilution_command
from company.lab.dilution import contrast, dilution_report, group_of, run_dilution_study
from tests.lab.test_earnings import DAYS, RULES, SETTINGS, SIGNAL, SINCE, at, fetched, lab, mover
from tests.support.finviz_site import ROOT

RISK = RiskSettings.load(ROOT / "config" / "risk.yaml")
PRIMARY = [r for r in RULES if r.name == SETTINGS.primary_rule]
GAP = [(5.4, 5.5, 5.3, 5.4)] + [(5.4, 5.4, 5.4, 5.4)] * 24          # +8 % at the open of DAYS[SIGNAL]
S = DAYS[SIGNAL]


def row(symbol, cik, form, when, items="", acc=None):
    return (symbol, cik, acc or f"{symbol}-{form}-{when.isoformat()}", form, when.date().isoformat(),
            when.date().isoformat(), when.isoformat(), items)


SYMBOLS = {   # symbol: (cik or None, its filings, the group expected at the gap's open)
    "VETO": (1, [("424B5", at(DAYS[SIGNAL - 3], 17), "")], "veto"),               # an offering priced 3 days before
    "PIPE": (2, [("8-K", at(DAYS[SIGNAL - 15], 8), "3.02,9.01")], "veto"),        # shares sold privately
    "SHLF": (3, [("S-3", at(DAYS[SIGNAL - 20], 16, 30), "")], "warn"),            # a shelf only
    "OLDO": (4, [("424B5", at(DAYS[SIGNAL - 40], 8), "")], "clean"),              # past the warning window
    "AFTR": (5, [("424B5", at(S, 10), "")], "clean"),                             # accepted after the open
    "EARL": (6, [("424B5", at(S, 7, 30), "")], "veto"),                           # accepted before the open
    "RSPL": (7, [], "veto"),                                                      # a reverse split 45 days before
    "DLST": (8, [("8-K", at(DAYS[SIGNAL - 60], 9), "3.01")], "warn"),             # a delisting notice
    "CLEN": (9, [], "clean"),
    "GONE": (None, [], "unknown"),                                                # not in EDGAR's ticker list
}


def world(path):
    spy = mover("SPY", [(100.0, 100.0, 100.0, 100.0)] * 25, before=100.0)
    bars = spy + [b for t in SYMBOLS for b in mover(t, GAP)]
    filings = [row(t, cik, form, when, items) for t, (cik, rows, _) in SYMBOLS.items() for form, when, items in rows]
    done = [fetched(t, cik) for t, (cik, _, _) in SYMBOLS.items()]
    conn = lab(path, bars, filings, done)
    conn.execute("INSERT INTO splits VALUES (?, ?, ?, ?, ?)", ("RSPL", DAYS[SIGNAL - 45].isoformat(), "reverse_split",
                                                               10.0, 1.0))
    conn.commit()
    return conn


def test_the_flags_at_the_gaps_open_use_only_what_was_known(tmp_path):
    conn = world(tmp_path / "lab.db")
    try:
        r = run_dilution_study(conn, PRIMARY, SETTINGS.costs, 5.0, RISK, SINCE)
    finally:
        conn.close()
    gaps = {t.symbol: r.group(t) for t in r.study.trades if t.setup == "gap_up_open5" and t.signal == S}
    assert gaps == {t: expected for t, (_, _, expected) in SYMBOLS.items()}
    codes = {f.code for f in r.flags[("PIPE", S)]} | {f.code for f in r.flags[("RSPL", S)]}
    assert codes == {"unregistered_sale", "reverse_split"}
    assert [f.severity for f in r.flags[("DLST", S)]] == ["warn"]
    assert r.coverage["symbols_known"] == 9 and r.coverage["symbols_not_listed"] == 1
    assert group_of(None) == "unknown" and group_of([]) == "clean"


def test_the_contrast_resamples_whole_days():
    d1, d2, d3 = DAYS[:3]
    items = [(d1, "veto", -0.10), (d1, "clean", 0.02), (d2, "veto", -0.06), (d2, "clean", 0.00),
             (d3, "clean", 0.04), (d3, "unknown", 0.50)]
    value, low, high = contrast(items, {"veto"}, {"clean"})
    assert value == pytest.approx(-0.08 - 0.02) and low <= value <= high and high < 0
    assert all(math.isnan(x) for x in contrast(items, {"warn"}, {"clean"}))         # no warn trades


def test_the_report_and_the_command(tmp_path):
    conn = world(tmp_path / "lab.db")
    try:
        r = run_dilution_study(conn, PRIMARY, SETTINGS.costs, 5.0, RISK, SINCE)
    finally:
        conn.close()
    text = dilution_report(r, RISK, SETTINGS.primary_rule, DAYS[30], SINCE)
    assert "| gap_up_open5 | veto | all | 4 |" in text and "| gap_up_open5 | unknown | all | 1 |" in text
    assert "| gap_up_open5 | offering (veto) | 2 |" in text and "## 3. What the veto would have done" in text
    assert "Confirmed (the veto group below the clean group" in text
    paths = Paths.default(root=ROOT, data_dir=tmp_path / "data")
    assert dilution_command(paths, None)[0] == 1                                     # no data/lab.db
    (tmp_path / "data").mkdir()
    world(tmp_path / "data" / "lab.db").close()
    code, lines = dilution_command(paths, DAYS[30])
    report = tmp_path / "data" / "reports" / "lab" / f"dilution-{dt.date.today()}-floor5.md"
    assert code == 0 and str(report) in lines[1] and report.exists() and lines[2].startswith("events: veto ")
