"""The catalyst study (D62), offline: fresh news between the previous close and the open, the groups, the kind of news
from fixed headline patterns, the report and the command. Constructed bars and news items (test values)."""
from __future__ import annotations

import datetime as dt

from company.core.config import Paths
from company.lab.catalysts import kind_of, run_catalyst_study
from company.lab.commands import catalysts_command
from company.lab.news import open_at, prepare
from tests.lab.test_earnings import DAYS, RULES, SETTINGS, SIGNAL, lab, mover
from tests.support.finviz_site import ROOT

S = DAYS[SIGNAL]
GAP = [(5.4, 5.5, 5.3, 5.4)] + [(5.4, 5.4, 5.4, 5.4)] * 24


def world(path, done=True):
    spy = mover("SPY", [(100.0, 100.0, 100.0, 100.0)] * 25, before=100.0)
    conn = lab(path, spy + [b for t in ("FDAX", "DEAL", "STAL", "NONE") for b in mover(t, GAP)])
    prepare(conn)
    items = [(1, "FDAX", open_at(S) - dt.timedelta(hours=3), "FDAX Receives FDA Approval For Its Lead Drug"),
             (2, "DEAL", open_at(S) - dt.timedelta(hours=12), "DEAL To Be Acquired By Bigco In Definitive Agreement"),
             (3, "STAL", open_at(S) - dt.timedelta(days=2), "STAL Announces Contract"),           # before the close
             (4, "NONE", open_at(S) - dt.timedelta(days=9), "NONE Old News")]                     # outside 7 days
    for i, s, when, headline in items:
        conn.execute("INSERT INTO news_items VALUES (?, ?, NULL, ?, '', '', 'benzinga', '', '')",
                     (i, when.isoformat(), headline))
        conn.execute("INSERT INTO news_symbols VALUES (?, ?)", (i, s))
    if done:
        conn.execute("INSERT INTO news_days VALUES (?, 4, 4, 1, '2026-11-07T00:00:00+00:00')", (S.isoformat(),))
    conn.commit()
    return conn


def test_the_groups_and_kinds_at_the_gaps_open(tmp_path):
    conn = world(tmp_path / "lab.db")
    r = run_catalyst_study(conn, RULES, SETTINGS.costs, 5.0)
    conn.close()
    got = {k[0]: (v.group, v.kind) for k, v in r.news.items() if k[1] == S}
    assert got == {"FDAX": ("fresh", "fda_clinical"), "DEAL": ("fresh", "deal"), "STAL": ("stale", None),
                   "NONE": ("none", None)}
    assert kind_of(["Example Prices $10 Million Registered Direct Offering"]) == "offering"
    assert kind_of(["Example Reports Third Quarter Results"]) == "earnings"
    assert kind_of(["Example Shares Trade Higher"]) == "other"


def test_the_report_and_the_command(tmp_path):
    paths = Paths.default(root=ROOT, data_dir=tmp_path / "data")
    (tmp_path / "data").mkdir()
    world(tmp_path / "data" / "lab.db", done=False).close()
    code, lines = catalysts_command(paths, DAYS[30])
    assert code == 1 and "run `company lab news --go` first" in lines[0]
    world(tmp_path / "x.db").close()
    (tmp_path / "data" / "lab.db").unlink()
    (tmp_path / "x.db").rename(tmp_path / "data" / "lab.db")
    code, lines = catalysts_command(paths, DAYS[30])
    report = tmp_path / "data" / "reports" / "lab" / f"catalysts-{dt.date.today()}-floor5.md"
    assert code == 0 and lines[2] == "gaps: fresh 2, stale 1, none 1, unknown 0" and report.exists()
    text = report.read_text(encoding="utf-8")
    assert "| fresh | all | 2 |" in text and "| fda_clinical | 1 |" in text and "## 6. What holds up" in text and "## 5. Each kind" in text
