"""The agent replay (D62), offline: the candidates, the analyst's input from the Lab's data (quote, news, SEC press
releases, insider purchases), the press-release fetch, the analyst and CEO calls with their live validators through
the fake provider, the replay's own ledger and cap, the report and the commands. Every value is a test value."""
from __future__ import annotations

import datetime as dt
import json
import re

from company.core.config import Paths
from company.lab.commands import replay_command, replay_company, replay_report_command
from company.lab.news import open_at, prepare as prepare_news
from company.lab.replay import (build_input, fetch_exhibits, order_key, prepare, quote_of, release_filings,
                                select_events)
from company.lab.data import bars_of
from company.lab.insiders import prepare as prepare_insiders
from company.llm.providers.fake import FakeProvider, FakeReply
from company.services.news.edgar import EdgarError, Exhibit
from company.departments.research.schemas import assessment_validator, input_articles, input_headlines
from company.core.contracts import Assessment
from tests.lab.test_earnings import DAYS, SETTINGS, SIGNAL, at, fetched, lab, mover
from tests.support.finviz_site import ROOT

S = DAYS[SIGNAL]
GAP = [(5.4, 5.6, 5.3, 5.5)] + [(5.5, 5.6, 5.4, 5.5)] * 24                               # +8 % at the open
RELEASE = ("<html><body><p>Example Therapeutics Announces Positive Topline Results</p><p>CAMBRIDGE, Mass., March 2, "
           "2025 - Example Therapeutics today announced that its Phase 2 trial met its primary endpoint with a "
           "statistically significant reduction in symptoms. " + "The company will discuss the data. " * 20
           + "</p><p>Forward-Looking Statements</p><p>This press release contains forward-looking statements.</p>"
           "</body></html>")


def news_row(conn, i, symbol, when, headline, content=""):
    conn.execute("INSERT INTO news_items VALUES (?, ?, ?, ?, '', ?, 'benzinga', '', ?)",
                 (i, when.isoformat(), None, headline, content, f"https://example.com/{i}"))
    conn.execute("INSERT INTO news_symbols VALUES (?, ?)", (i, symbol))


def world(path, symbols=("EXTH", "GAPB", "GAPC")):
    spy = mover("SPY", [(100.0, 100.0, 100.0, 100.0)] * 25, before=100.0)
    filings = [("EXTH", 7, "0001-25-000001", "8-K", S.isoformat(), S.isoformat(), at(S, 7, 0).isoformat(), "8.01"),
               ("EXTH", 7, "0001-25-000002", "8-K", S.isoformat(), S.isoformat(), at(S, 10, 0).isoformat(), "8.01")]
    conn = lab(path, spy + [b for t in symbols for b in mover(t, GAP)], filings,
               [fetched(t, 7 if t == "EXTH" else 8 + k) for k, t in enumerate(symbols)])
    conn.executemany("INSERT INTO assets VALUES (?, 'active', ?, 'NASDAQ', 'us_equity', 1, 1)",
                     [(t, f"{t} Inc") for t in symbols])
    prepare_news(conn)
    prepare_insiders(conn)
    prepare(conn)
    news_row(conn, 1, "EXTH", open_at(S) - dt.timedelta(hours=2), "Example Therapeutics Shares Jump Premarket",
             "<p>" + "Shares of Example Therapeutics rose in premarket trading after the company reported data. " * 8
             + "</p>")
    news_row(conn, 2, "EXTH", open_at(S) - dt.timedelta(days=3), "Example Therapeutics To Present At Conference")
    news_row(conn, 3, "EXTH", open_at(S) + dt.timedelta(minutes=10), "After The Open: Example Therapeutics Rallies")
    conn.execute("INSERT INTO insider_filings VALUES ('f1', '2025q1', ?, 7, 'EXTH', 0)",
                 ((S - dt.timedelta(days=20)).isoformat(),))
    conn.execute("INSERT INTO insider_purchases VALUES ('f1', 'f1-0', ?, 1000, 5.0)",
                 ((S - dt.timedelta(days=21)).isoformat(),))
    conn.execute("INSERT INTO insider_owners VALUES ('f1', 101, 1, 0, 0, '')")
    conn.commit()
    return conn


class FakeEdgar:
    enabled = True

    def __init__(self, fail=(), refuse=None):
        self.fail, self.refuse, self.refused, self.asked = set(fail), refuse, "", []

    def exhibit(self, cik, accession, filed, form):
        self.asked.append(accession)
        if accession == self.refuse:
            self.refused = "HTTP 403 for https://www.sec.gov/x"
            raise EdgarError("SEC refused the request", 403)
        if accession in self.fail:
            raise EdgarError("HTTP 500 for https://www.sec.gov/x", 500)
        return Exhibit(url=f"https://www.sec.gov/{accession}/ex99.htm", html=RELEASE, filed=filed, form=form,
                       requests=2), 2

    def close(self):
        pass


def test_the_candidates_are_a_fixed_sample_of_each_sessions_gaps():
    from company.lab.study import LabTrade
    trade = lambda s, d: LabTrade("gap_up_open5", s, d, d, "r", 5.0, d, "time", 0, 0, 0, 0, 0)   # noqa: E731
    d = dt.date(2026, 7, 6)
    trades = [trade(s, d) for s in ("AAA", "BBB", "CCC")] + [trade("OLD", dt.date(2026, 6, 30))]
    events = select_events(trades, per_day=2)
    assert events == [(d, s) for s in sorted(("AAA", "BBB", "CCC"), key=lambda s: order_key(s, d))[:2]]
    assert select_events(trades, per_day=2) == events


def test_the_input_holds_only_what_was_known_before_the_open(tmp_path):
    conn = world(tmp_path / "lab.db")
    assert [r[0] for r in release_filings(conn, "EXTH", S)] == ["0001-25-000001"]       # the 10:00 one is after
    out = fetch_exhibits(conn, FakeEdgar(), [(S, "EXTH")])
    assert (out.filings, out.stored, out.failed) == (1, 1, 0)
    rows = bars_of(conn, "EXTH")
    q = quote_of("EXTH", S, rows, "Example Inc", "NASDAQ")
    assert q["header"]["price"] == 5.4 and q["snapshot"]["prev_close"] == 5.0 and q["snapshot"]["change_pct"] == 8.0
    assert q["snapshot"]["perf_week"] == 8.0 and q["header"]["price_session"] == "premarket"
    names = {"EXTH": ("Example Inc", "NASDAQ")}
    from company.lab.news import load_headlines
    snap = build_input(conn, S, "EXTH", rows, names, load_headlines(conn)[0]["EXTH"], {"EXTH": 7})
    data = snap["data"]
    heads = [n["news_headline"] for n in data["news"]["news"]]
    assert "After The Open: Example Therapeutics Rallies" not in heads and len(heads) == 3
    arts = data["articles"]
    assert [a["role"] for a in arts] == ["press_release", "other"] and arts[0]["site"] == "sec.gov"
    assert "Forward-Looking" not in arts[0]["text"] and "forward_looking" in arts[0]["removed"]
    labels = {n["news_headline"]: n["full_text"] for n in data["news"]["news"]}
    assert labels["Example Therapeutics To Present At Conference"].startswith("no text found")
    assert data["insider"]["insider_trading"][0]["insider_value"] == 5000
    assert snap["screener_reason"].startswith("Up 8.0% pre-market")
    validator = assessment_validator("EXTH", input_headlines(data), input_articles(data))
    good = Assessment.model_validate(assessment("EXTH", arts[0]))
    assert validator(good) == []
    conn.close()


def test_a_failed_release_is_retried_and_a_refusal_stops(tmp_path):
    conn = world(tmp_path / "lab.db")
    out = fetch_exhibits(conn, FakeEdgar(fail={"0001-25-000001"}), [(S, "EXTH")])
    assert out.failed == 1 and "HTTP 500" in out.errors[0]
    again = fetch_exhibits(conn, FakeEdgar(refuse="0001-25-000001"), [(S, "EXTH")])
    assert again.refused.startswith("HTTP 403")
    conn.close()


def assessment(ticker, article=None, direction="up", confidence=4):
    ev = []
    if article is not None:
        ev = [{"headline": article["headline"], "date": article["date"], "source": article["source"],
               "article": article["id"], "quote": "its Phase 2 trial met its primary endpoint", "why": "a real result"}]
    return {"ticker": ticker, "direction": direction, "confidence": confidence, "expected_move": "medium",
            "news_verdict": "genuine", "pricing_case": "under_reaction", "catalyst": "trial result", "evidence": ev,
            "red_flags": [], "thesis_breakers": ["the move fades"], "summary": "Under-reaction to a real result."}


def analyst_reply(req):
    user = next(m["content"] for m in req.messages if m["role"] == "user")
    text = user if isinstance(user, str) else " ".join(b.get("text", "") for b in user)
    ticker = re.search(r"Candidate: ([A-Z]+)\.", text).group(1)
    return FakeReply(json=assessment(ticker, direction="up" if ticker != "GAPC" else "down"))


def ceo_reply(req):
    user = next(m["content"] for m in req.messages if m["role"] == "user")
    text = user if isinstance(user, str) else " ".join(b.get("text", "") for b in user)
    block = json.loads(text.split("```json\n", 1)[1].split("\n```", 1)[0])
    up = [a["ticker"] for a in block if a["direction"] == "up"]
    return FakeReply(json={"predictions": [{"ticker": t, "direction": "up", "conviction": 3, "horizon_sessions": 5,
                                            "rank": k + 1, "thesis": "a real catalyst", "invalidation": "fades",
                                            "rationale_tr": "gerçek bir haber"} for k, t in enumerate(up[:1])],
                           "rejected_note": "", "no_pick_reason": ""})


def test_the_replay_runs_the_live_agents_in_its_own_ledger(tmp_path, monkeypatch):
    import company.lab.replay as replay
    monkeypatch.setattr(replay, "START", DAYS[0])
    monkeypatch.setattr(replay, "END", DAYS[-1])
    data = tmp_path / "data"
    data.mkdir()
    world(data / "lab.db").close()
    paths = Paths.default(root=ROOT, data_dir=data)
    provider = FakeProvider({"news_analyst": analyst_reply, "ceo": ceo_reply})
    code, lines = replay_command(paths, per_day=3, cap_usd=50, threads=2, edgar=FakeEdgar(), provider=provider,
                                 progress=lambda _: None)
    assert code == 0, lines
    assert "3 assessed now" in lines[1] and "1 decided, 1 picks" in lines[1]
    assert (data / "lab" / "replay" / "company.db").exists() and not (data / "company.db").exists()
    report = (data / "reports" / "lab" / f"replay-{dt.date.today()}.md").read_text(encoding="utf-8")
    assert "| all replayed gaps (assessed) | 3 |" in report and "| all picks | 1 |" in report
    assert "## 4. The tests" in report
    again = replay_command(paths, per_day=3, cap_usd=50, threads=2, edgar=FakeEdgar(), provider=provider,
                           progress=lambda _: None)
    assert again[0] == 0 and "3 done before" in again[1][1]
    assert replay_report_command(paths)[0] == 0


def test_the_replay_company_has_its_own_cap(tmp_path):
    paths = Paths.default(root=ROOT, data_dir=tmp_path / "data")
    c = replay_company(paths, 12.5, provider=FakeProvider())
    try:
        assert c.settings.budget.monthly_cap_usd == 12.5 and c.settings.budget.daily_fuse_usd == 12.5
        assert c.db.sqlite_path.parent == tmp_path / "data" / "lab" / "replay"
    finally:
        c.db.engine.dispose()


def test_a_test_needs_enough_trades():
    """One lucky trade passes no test (the replay of 2026-11-07 had one up 4-5 rating)."""
    from company.lab.replay import MIN_DAYS, MIN_TRADES, verdict
    from company.lab.study import LabTrade
    d = dt.date(2026, 7, 1)
    one = [LabTrade("gap_up_open5", "AAA", d, d, "r", 5.0, d, "time", 0.1, 0.0, 0.1, 0.0, 0.1)]
    pool = one + [LabTrade("gap_up_open5", f"B{k}", d + dt.timedelta(days=k), d + dt.timedelta(days=k), "r", 5.0, d,
                           "time", -0.1, 0.0, -0.1, 0.0, -0.1) for k in range(1, 40)]
    v = verdict(one, pool)
    assert not v["enough"] and not v["adds_value"] and not v["profitable"] and (MIN_TRADES, MIN_DAYS) == (30, 10)
