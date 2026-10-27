"""Outcome per news site (owner decision 2026-10-16): no site is skipped in advance, every link is tried once, and the
reports show which sites really showed a subscription or login wall."""
from __future__ import annotations

import datetime as dt

from company.departments.audit.reports import _news, site_table
from company.services.database.engine import Database
from company.services.database.tables import NewsItemRow, RunRow
from company.services.news import sites_line

COVERAGE = {"fresh": 3, "events": 2, "read": 1, "sources": {"sec": 1}, "same_event": 0, "over_limit": {},
            "no_text": {"paywall": 1}, "seconds": 12.0, "page_opens": 2, "finviz_loads": 0, "edgar_requests": 4,
            "candidates": 1, "sites": {"barrons.com": {"paywall": 1}, "sec.gov": {"read": 1},
                                       "wsj.com": {"login_wall": 1, "read": 1},
                                       "globenewswire.com": {"bot_check": 1, "site_stopped": 2}}}


def test_the_daily_report_names_the_sites_that_showed_a_wall():
    lines = _news({"news_coverage": COVERAGE})
    walls = [line for line in lines if line.startswith("- Duvar ya da engel gösteren siteler")]
    assert walls == ["- Duvar ya da engel gösteren siteler: barrons.com (abonelik duvarı 1); globenewswire.com (bot "
                     "kontrolü 1, bu çalıştırmada atlandı 2); wsj.com (giriş duvarı 1)."]
    assert not any(line.startswith("- Duvar") for line in _news({"news_coverage": {**COVERAGE, "sites": {
        "sec.gov": {"read": 1}}}}))
    assert sites_line(COVERAGE) == ("barrons.com paywall 1; globenewswire.com bot_check 1, site_stopped 2; sec.gov read "
                                    "1; wsj.com login_wall 1, read 1")


def test_the_daily_report_shows_the_runs_chrome_starts_restarts_retries_and_texts_lost():
    """Owner 2026-10-27: for every run, the Chrome starts, the restarts after a crash, the pages retried and any text
    lost to a crash; a run stored before has no such line."""
    chrome = {"starts": 2, "restarts": 1, "retries": 1, "lost_to_crash": []}
    lines = _news({"news_coverage": {**COVERAGE, "chrome": chrome}})
    assert "- Tarayıcı: Chrome başlatma 2, çökme sonrası yeniden başlatma 1, yeniden denenen sayfa 1; çökme " \
           "yüzünden metni kaybolan başlık: yok." in lines
    lost = {**chrome, "lost_to_crash": ["JBLU #5 JetBlue Shares in Tailspin"]}
    assert any(line.endswith("başlık: 1 (JBLU #5 JetBlue Shares in Tailspin).")
               for line in _news({"news_coverage": {**COVERAGE, "chrome": lost}}))
    assert not any(line.startswith("- Tarayıcı") for line in _news({"news_coverage": COVERAGE}))


def test_the_site_table_counts_every_stored_try(tmp_path):
    db = Database.for_file(tmp_path / "c.db")
    db.create_schema()
    tries = [[{"site": "barrons.com", "outcome": "paywall"}, {"site": "sec.gov", "outcome": "read"}],
             [{"site": "barrons.com", "outcome": "paywall"}], [{"site": "prnewswire.com", "outcome": "read"}],
             [{"site": "", "outcome": "no link"}, {"site": "yahoo.com", "outcome": "bot_check"}],
             [{"site": "yahoo.com", "outcome": "site_stopped"},
              {"site": "businesswire.com", "outcome": "connection_error"}]]
    with db.session() as s:
        s.add(RunRow(id="r1", kind="daily", trading_date=dt.date(2026, 10, 19), status="completed",
                     started_at=dt.datetime(2026, 10, 19, 12, tzinfo=dt.timezone.utc)))
        s.flush()
        for n, attempts in enumerate(tries):
            s.add(NewsItemRow(run_id="r1", ticker="OPK", position=n, headline=f"h{n}", role="other", status="no_text",
                              attempts=attempts))
        s.commit()
    with db.session() as s:
        table = site_table(s)
    assert "| barrons.com | 2 | 0 | 2 | 0 | 0 | 0 | 0 | 0 |" in table
    assert "| yahoo.com | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 1 |" in table               # a skip is not a try
    assert "| businesswire.com | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |" in table
    assert not any(r.startswith("|  |") for r in table)                          # a try without a site is not a row
    assert table.index("| barrons.com | 2 | 0 | 2 | 0 | 0 | 0 | 0 | 0 |") < table.index(
        "| prnewswire.com | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |")
