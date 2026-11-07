"""The Lab's insider study, offline: SEC's quarterly data set parsed (Form 4 purchases and their owners), the fetch
(resumable, the latest quarter not yet published, a refusal stops it, an unreadable file), the buy's rules, when a buy is
known at an open, the cooldown, the gap test's groups, the report and the commands. The data set's column names are
SEC's (the 2024q1 file, read 2026-11-07); every row is a test value (not captured data)."""
from __future__ import annotations

import datetime as dt
import io
import zipfile

import pytest

from company.core.config import Paths
from company.lab.commands import form4_command, insiders_command
from company.lab.data import connect
from company.lab.insiders import (DATA_SETS, covered, fetch_form4, insider_report, parse_quarter, prepare, quarters,
                                  recent_group, run_insider_study, sec_date, store)
from company.services.news.edgar import EdgarError
from tests.lab.test_earnings import DAYS, RULES, SETTINGS, SIGNAL, SINCE, fetched, lab, mover
from tests.support.finviz_site import ROOT

SUBMISSION = ["ACCESSION_NUMBER", "FILING_DATE", "PERIOD_OF_REPORT", "DATE_OF_ORIG_SUB", "NO_SECURITIES_OWNED",
              "NOT_SUBJECT_SEC16", "FORM3_HOLDINGS_REPORTED", "FORM4_TRANS_REPORTED", "DOCUMENT_TYPE", "ISSUERCIK",
              "ISSUERNAME", "ISSUERTRADINGSYMBOL", "REMARKS", "AFF10B5ONE"]
OWNER = ["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNERNAME", "RPTOWNER_RELATIONSHIP", "RPTOWNER_TITLE", "RPTOWNER_TXT",
         "RPTOWNER_STREET1", "RPTOWNER_STREET2", "RPTOWNER_CITY", "RPTOWNER_STATE", "RPTOWNER_ZIPCODE",
         "RPTOWNER_STATE_DESC", "FILE_NUMBER"]
TRANS = ["ACCESSION_NUMBER", "NONDERIV_TRANS_SK", "SECURITY_TITLE", "SECURITY_TITLE_FN", "TRANS_DATE", "TRANS_DATE_FN",
         "DEEMED_EXECUTION_DATE", "DEEMED_EXECUTION_DATE_FN", "TRANS_FORM_TYPE", "TRANS_CODE", "EQUITY_SWAP_INVOLVED",
         "EQUITY_SWAP_TRANS_CD_FN", "TRANS_TIMELINESS", "TRANS_TIMELINESS_FN", "TRANS_SHARES", "TRANS_SHARES_FN",
         "TRANS_PRICEPERSHARE", "TRANS_PRICEPERSHARE_FN", "TRANS_ACQUIRED_DISP_CD", "TRANS_ACQUIRED_DISP_CD_FN",
         "SHRS_OWND_FOLWNG_TRANS", "SHRS_OWND_FOLWNG_TRANS_FN", "VALU_OWND_FOLWNG_TRANS", "VALU_OWND_FOLWNG_TRANS_FN",
         "DIRECT_INDIRECT_OWNERSHIP", "DIRECT_INDIRECT_OWNERSHIP_FN", "NATURE_OF_OWNERSHIP", "NATURE_OF_OWNERSHIP_FN"]
MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
PRIMARY = SETTINGS.primary_rule


def sec(day: dt.date) -> str:
    return f"{day.day:02d}-{MON[day.month - 1]}-{day.year}"


def tsv(head, rows):
    return "\t".join(head) + "\n" + "".join("\t".join(r.get(h, "") for h in head) + "\n" for r in rows)


def data_set(filings, extra_rows=""):
    """filings: (accession, filed, issuer cik, symbol, doc type, plan, [(owner cik, relationship, title)],
    [(code, acquired, traded, shares, price)])."""
    subs, owners, trans = [], [], []
    for acc, filed, cik, symbol, doc, plan, people, rows in filings:
        subs.append({"ACCESSION_NUMBER": acc, "FILING_DATE": sec(filed), "DOCUMENT_TYPE": doc,
                     "ISSUERCIK": f"{cik:010d}", "ISSUERNAME": f"{symbol} Corp", "ISSUERTRADINGSYMBOL": symbol.lower(),
                     "AFF10B5ONE": "1" if plan else "0"})
        owners += [{"ACCESSION_NUMBER": acc, "RPTOWNERCIK": f"{o:010d}", "RPTOWNERNAME": f"Owner {o}",
                    "RPTOWNER_RELATIONSHIP": rel, "RPTOWNER_TITLE": title} for o, rel, title in people]
        trans += [{"ACCESSION_NUMBER": acc, "NONDERIV_TRANS_SK": f"{acc}-{k}", "SECURITY_TITLE": "Common Stock",
                   "TRANS_DATE": sec(traded), "TRANS_FORM_TYPE": "4", "TRANS_CODE": code, "TRANS_SHARES": str(shares),
                   "TRANS_PRICEPERSHARE": str(price), "TRANS_ACQUIRED_DISP_CD": acquired}
                  for k, (code, acquired, traded, shares, price) in enumerate(rows)]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("SUBMISSION.tsv", tsv(SUBMISSION, subs) + extra_rows)
        z.writestr("REPORTINGOWNER.tsv", tsv(OWNER, owners))
        z.writestr("NONDERIV_TRANS.tsv", tsv(TRANS, trans))
    return buf.getvalue()


D = lambda k: DAYS[k]                                                     # noqa: E731
DIRECTOR, OFFICER, TEN = "Director", "Officer", "TenPercentOwner"


def buy(acc, filed, cik, symbol, owner, rel=DIRECTOR, value=20_000, traded=None, doc="4", plan=False, code="P"):
    return (acc, filed, cik, symbol, doc, plan, [(owner, rel, "CEO" if rel == OFFICER else "")],
            [(code, "A", traded or filed, value / 10, 10.0)])


SYMBOLS = {   # symbol: (cik or None, its Form 4 purchases)
    "BIGB": (11, [buy("b1", D(SIGNAL - 1), 11, "BIGB", 101, OFFICER, 150_000)]),          # $150,000 by the CEO
    "SAME": (12, [buy("s1", D(SIGNAL), 12, "SAME", 102)]),                                # dated the session itself
    "CLUS": (13, [buy("c1", D(SIGNAL - 20), 13, "CLUS", 103), buy("c2", D(SIGNAL - 10), 13, "CLUS", 104),
                  buy("c3", D(SIGNAL - 1), 13, "CLUS", 105)]),                             # 3 directors in 30 days
    "PLAN": (14, [buy("p1", D(SIGNAL - 1), 14, "PLAN", 106, plan=True)]),                 # a 10b5-1 plan
    "TENP": (15, [buy("t1", D(SIGNAL - 1), 15, "TENP", 107, TEN)]),                       # a 10 % owner only
    "STAL": (16, [buy("x1", D(SIGNAL - 1), 16, "STAL", 108, traded=D(SIGNAL - 41))]),     # traded 40 days before
    "AMND": (17, [buy("a1", D(SIGNAL - 1), 17, "AMND", 109, doc="4/A")]),                 # an amendment
    "SELL": (18, [buy("z1", D(SIGNAL - 1), 18, "SELL", 110, code="S")]),                  # a sale
    "DAIL": (19, [buy(f"d{k}", D(k), 19, "DAIL", 111) for k in (SIGNAL - 6, SIGNAL - 5, SIGNAL - 4)]),
    "GONE": (None, [buy("g1", D(SIGNAL - 1), 99, "GONE", 112)]),                          # not in EDGAR's ticker list
    "GAPR": (21, [buy("r1", D(SIGNAL - 15), 21, "GAPR", 113)]),                           # a gap after a recent buy
    "GAPO": (22, [buy("o1", D(SIGNAL - 40), 22, "GAPO", 114)]),                           # the buy 40 days before
    "GAPN": (23, []),                                                                     # a gap, no buy
}
GAPS = ("GAPR", "GAPO", "GAPN", "GONE")
FLAT = [(5.0, 5.0, 5.0, 5.0)] * 25
GAP = [(5.4, 5.5, 5.3, 5.4)] + [(5.4, 5.4, 5.4, 5.4)] * 24                               # +8 % at the open


def world(path):
    spy = mover("SPY", [(100.0, 100.0, 100.0, 100.0)] * 25, before=100.0)
    bars = spy + [b for t in SYMBOLS for b in mover(t, GAP if t in GAPS else FLAT)]
    conn = lab(path, bars, (), [fetched(t, cik) for t, (cik, _) in SYMBOLS.items()])
    store(conn, parse_quarter(data_set([f for _, rows in SYMBOLS.values() for f in rows]), "2025q1"))
    conn.execute("INSERT INTO insider_quarters VALUES ('2024q4', 1, 0, 0, 0, '2026-11-07T00:00:00+00:00')")
    conn.commit()
    return conn


# ----------------------------------------------------------------------------- the data set and the quarters
def test_the_quarters_and_the_coverage():
    assert quarters("2023q4", dt.date(2025, 2, 10)) == ["2023q4", "2024q1", "2024q2", "2024q3", "2024q4"]
    assert quarters("2025q1", dt.date(2025, 2, 10)) == []
    assert covered(["2024q4", "2025q1", "2025q3"]) == (dt.date(2024, 10, 1), dt.date(2025, 3, 30))   # stops at a gap
    assert covered([]) is None
    assert sec_date("31-JAN-2024") == dt.date(2024, 1, 31) and sec_date("") is None and sec_date("2024-01-31") is None


def test_a_data_set_gives_the_form4_purchases_and_their_owners():
    day = dt.date(2025, 2, 3)
    filings = [buy("k1", day, 7, "KEEP", 201, "Director,Officer", 50_000), buy("k2", day, 7, "KEEP", 202, code="S"),
               buy("k3", day, 7, "KEEP", 203, doc="4/A"), buy("k4", day, 7, "KEEP", 204, doc="5")]
    p = parse_quarter(data_set(filings, extra_rows="broken\trow\n"), "2025q1")
    assert p.counts["form4"] == 2 and p.counts["malformed:SUBMISSION.tsv"] == 1
    assert p.filings == [("k1", "2025q1", "2025-02-03", 7, "KEEP", 0)]                     # the symbol upper-cased
    assert p.purchases == [("k1", "k1-0", "2025-02-03", 5000.0, 10.0)]
    assert p.owners == [("k1", 201, 1, 1, 0, "")]


# ----------------------------------------------------------------------------- the fetch
class FakeSec:
    enabled = True

    def __init__(self, files, missing=(), refuse=None, moved=()):
        self.files, self.missing, self.refuse, self.moved = files, set(missing), refuse, set(moved)
        self.refused, self.asked = "", []

    def download(self, path):
        q = path.rsplit("/", 1)[1].split("_")[0]
        folder = [w.format(quarter=q) for w in DATA_SETS].index(path)          # one of the two folders
        if folder == 0:
            self.asked.append(q)
        if q == self.refuse:
            self.refused = "HTTP 429 for https://www.sec.gov/x"
            raise EdgarError("SEC refused the request", 429)
        if q in self.missing or q not in self.files or (q in self.moved) != (folder == 1):
            raise EdgarError(f"HTTP 404 for https://www.sec.gov{path}", 404)
        return self.files[q]

    def close(self):
        pass


def test_the_fetch_stores_each_quarter_once_and_waits_for_the_latest(tmp_path):
    one = data_set([buy("q1", dt.date(2024, 8, 5), 7, "KEEP", 201)])
    sec_ = FakeSec({"2024q3": one}, moved={"2024q3"})                         # in SEC's newer folder
    conn = connect(tmp_path / "lab.db")
    out = fetch_form4(conn, sec_, tmp_path / "form345", dt.date(2025, 2, 10), first="2024q3")
    assert (out.quarters, out.parsed, out.downloaded, out.failed, out.unpublished) == (2, 1, 1, 0, "2024q4")
    assert out.requests == 4                                                    # each quarter tried in both folders
    assert (tmp_path / "form345" / "2024q3_form345.zip").read_bytes() == one
    assert "2024q4: not published yet" in "\n".join(out.lines())
    again = fetch_form4(conn, sec_, tmp_path / "form345", dt.date(2025, 2, 10), first="2024q3")
    assert (again.skipped, again.parsed) == (1, 0) and sec_.asked == ["2024q3", "2024q4", "2024q4"]
    assert conn.execute("SELECT quarter, filings, purchases FROM insider_quarters").fetchall() == [("2024q3", 1, 1)]
    conn.close()


def test_a_missing_older_quarter_fails_and_a_refusal_stops(tmp_path):
    conn = connect(tmp_path / "lab.db")
    out = fetch_form4(conn, FakeSec({"2024q4": data_set([])}), tmp_path / "f", dt.date(2025, 2, 10), first="2024q3")
    assert out.failed == 1 and out.errors[0].startswith("2024q3: HTTP 404") and out.parsed == 1
    sec_ = FakeSec({}, refuse="2024q2")
    out = fetch_form4(conn, sec_, tmp_path / "f", dt.date(2025, 2, 10), first="2024q2")
    assert out.refused.startswith("HTTP 429") and sec_.asked == ["2024q2"] and out.failed == 0
    conn.close()


def test_an_unreadable_file_is_moved_aside_and_fails(tmp_path):
    (tmp_path / "f").mkdir()
    (tmp_path / "f" / "2024q3_form345.zip").write_bytes(b"not a zip")
    conn = connect(tmp_path / "lab.db")
    out = fetch_form4(conn, FakeSec({}), tmp_path / "f", dt.date(2024, 11, 1), first="2024q3")
    assert out.failed == 1 and "unreadable data set" in out.errors[0] and (tmp_path / "f" / "2024q3_form345.bad").exists()
    conn.close()


# ----------------------------------------------------------------------------- the study
def run(tmp_path):
    conn = world(tmp_path / "lab.db")
    try:
        return run_insider_study(conn, RULES, SETTINGS.costs, 5.0, SINCE)
    finally:
        conn.close()


def test_the_buys_and_their_events_use_only_what_was_known_at_the_open(tmp_path):
    r = run(tmp_path)
    hits = {}
    for t in r.study.trades:
        if t.rule == PRIMARY and t.setup.startswith("ins_"):
            hits.setdefault(t.setup, set()).add((t.symbol, t.signal))
    s = D(SIGNAL)
    assert hits["ins_buy"] == {("BIGB", s), ("SAME", D(SIGNAL + 1)), ("CLUS", D(SIGNAL - 19)),
                               ("CLUS", D(SIGNAL - 9)), ("CLUS", s), ("DAIL", D(SIGNAL - 5)), ("GONE", s),
                               ("GAPR", D(SIGNAL - 14)), ("GAPO", D(SIGNAL - 39))}
    assert hits["ins_buy_100k"] == {("BIGB", s)}
    assert hits["ins_cluster3"] == {("CLUS", s)}
    info = r.info[("BIGB", s)]
    assert (info.value, info.buyers30, info.officer) == (150_000, 1, True)
    cov = r.coverage
    assert (cov["left_out:10b5-1_plan"], cov["left_out:no_director_or_officer"], cov["left_out:no_purchase_kept"]) \
        == (1, 1, 1)
    assert cov["buy_sessions:cooldown"] == 2 and cov["symbols_by_ticker"] == 1 and cov["symbols_by_ticker_with_buys"] == 1


def test_the_gap_test_groups_gaps_by_a_buy_in_the_30_days_before(tmp_path):
    r = run(tmp_path)
    groups = {k[0]: g for k, g in r.groups.items() if k[1] == D(SIGNAL)}
    assert groups == {"GAPR": "recent", "GAPO": "none", "GAPN": "none", "GONE": "unknown"}
    assert recent_group(None, D(SIGNAL), r.cover) == "unknown"
    assert r.cover == (dt.date(2024, 10, 1), dt.date(2025, 3, 30))


def test_the_report_and_the_commands(tmp_path):
    r = run(tmp_path)
    text = insider_report(r, RULES, PRIMARY, D(SIGNAL - 10))
    assert "| ins_buy_100k | all | 1 |" in text and "## 3. The gap test" in text
    assert "| recent | all | 1 |" in text and "| unknown | all | 1 |" in text
    assert "Insider setups confirmed" in text and "The gap test (recent minus none" in text
    paths = Paths.default(root=ROOT, data_dir=tmp_path / "data")
    assert insiders_command(paths, None)[0] == 1                                          # no data/lab.db
    assert form4_command(paths, edgar=FakeSec({}))[0] == 1
    empty = Paths.default(root=ROOT, data_dir=tmp_path / "empty")
    (tmp_path / "empty").mkdir()
    conn = lab(tmp_path / "empty" / "lab.db", mover("SPY", FLAT, before=100.0))
    prepare(conn)
    conn.close()
    code, lines = insiders_command(empty, None)
    assert code == 1 and "run `company lab form4 --go` first" in lines[0]
    (tmp_path / "data").mkdir()
    world(tmp_path / "data" / "lab.db").close()
    code, lines = insiders_command(paths, D(SIGNAL - 10))
    report = tmp_path / "data" / "reports" / "lab" / f"insiders-{dt.date.today()}-floor5.md"
    assert code == 0 and str(report) in lines[1] and report.exists() and "ins_cluster3 1" in lines[2]
    text = report.read_text(encoding="utf-8")
    assert "## 5. What holds up" in text and text.index("## 5.") < text.index("## 6. Exploratory, added after")
    assert "| ins_buy | time_60 | before" in text                     # CLUS's and GAPO's early buys have 60 sessions


def test_the_form4_command_records_a_failure_with_a_non_zero_exit(tmp_path):
    paths = Paths.default(root=ROOT, data_dir=tmp_path / "data")
    (tmp_path / "data").mkdir()
    connect(tmp_path / "data" / "lab.db").close()
    code, lines = form4_command(paths, edgar=FakeSec({}), today=dt.date(2024, 5, 1), progress=lambda _: None)
    assert code == 1 and any(line.startswith("error: 2023q4: HTTP 404") and line.endswith("(in neither folder)")
                             for line in lines)                                 # not the latest
    assert any(line.startswith("2024q1: not published yet") for line in lines)
    off = FakeSec({})
    off.enabled = False
    assert form4_command(paths, edgar=off)[1][0].startswith("SEC EDGAR is off")


@pytest.mark.parametrize("value", ["1", "true"])
def test_the_10b5_1_flag_is_read(value):
    raw = data_set([buy("p", dt.date(2025, 2, 3), 7, "KEEP", 201)])
    z = zipfile.ZipFile(io.BytesIO(raw))
    sub = z.read("SUBMISSION.tsv").decode().replace("\t0\n", f"\t{value}\n")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        out.writestr("SUBMISSION.tsv", sub)
        for name in ("REPORTINGOWNER.tsv", "NONDERIV_TRANS.tsv"):
            out.writestr(name, z.read(name))
    assert parse_quarter(buf.getvalue(), "2025q1").filings[0][-1] == 1
