"""Step 4 with the news reader (D46), offline: the texts and every headline's outcome are stored, the analyst gets the
full texts and the label of each fresh headline in its one call, its quoted evidence passes the check, and a resumed
run reuses the stored texts instead of reading the pages again."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from company.llm.providers.fake_responders import DRY_RUN_SCRIPTS, news_analyst
from company.services.database.tables import AssessmentRow, NewsArticleRow, NewsItemRow, RunRow
from tests.departments.test_research_executive import step3, step4
from tests.support.company import World
from tests.support.news import SyntheticWeb, offline_reader


def with_reader(w, calls=None):
    web = SyntheticWeb()

    def recording(url):
        if calls is not None:
            calls.append(url)
        return web(url)
    w.ctx.services["news"] = offline_reader(w.finviz, w.clock.now, web=recording)
    return w


def analyst_data(req):
    text = req.messages[0]["content"][0]["text"]
    return json.loads(text.split("```json\n", 1)[1].split("\n```", 1)[0])


def test_the_analyst_reads_the_full_texts_in_its_one_call(tmp_path):
    w = with_reader(World(tmp_path))
    try:
        step3(w)
        done = step4(w)
        assert done.assessed == ["KOSS", "MSFT", "TDUP"]
        cov = done.news_coverage
        assert cov["candidates"] == 3 and cov["fresh"] > 0 and cov["read"] >= 3 and cov["events"] >= cov["read"]
        # the run's browser (owner 2026-10-27): one Chrome, no crash; the run's AP snapshots are summed too
        assert cov["chrome"] == {"starts": 1, "restarts": 0, "retries": 0, "lost_to_crash": []}
        assert "skipped" in cov
        with w.db.session() as s:
            arts = list(s.scalars(select(NewsArticleRow)))
            items = list(s.scalars(select(NewsItemRow)))
            evidence = {a.ticker: a.evidence for a in s.scalars(select(AssessmentRow))}
        assert {a.ticker for a in arts} == {"MSFT", "TDUP"}               # KOSS has no headline of the last 7 days
        assert {i.status for i in items if i.ticker == "KOSS"} == {"older"}
        assert all(a.ref.startswith("A") and a.url and a.text and a.method in ("gateway", "browser") for a in arts)
        assert {a.source_kind for a in arts} <= {"finviz", "free", "wire", "other"}
        assert all(i.status in ("read", "same_event", "over_limit", "no_text", "older") for i in items)
        assert all(i.attempts for i in items if i.status == "read")
        tried = [a for i in items for a in i.attempts if a.get("site")]           # every try names its site
        assert tried and sum(sum(o.values()) for o in cov["sites"].values()) >= len(tried)
        # one analyst call per candidate, holding the texts and the label of each fresh headline
        calls = {r.messages[0]["content"][0]["text"].split(".")[0]: r for r in w.fake.requests
                 if r.agent == "news_analyst"}
        assert len(calls) == 3
        data = analyst_data(calls["Candidate: MSFT"])
        assert data["articles"] and {"id", "headline", "date", "source", "site", "role", "text"} <= set(data["articles"][0])
        labelled = [n for n in data["news"]["news"] if "full_text" in n]
        assert labelled and any(n["full_text"].startswith("read in full: A") for n in labelled)
        assert all("news_link" not in n for n in data["news"]["news"])        # agents never browse (D16)
        assert analyst_data(calls["Candidate: KOSS"]).get("articles") == []
        # the fake analyst quotes A1 exactly; the stored evidence passed the quote check
        assert evidence["KOSS"] == []
        assert all(ev and ev[0]["article"] == "A1" and ev[0]["quote"] for t, ev in evidence.items() if t != "KOSS")
    finally:
        w.close()


def test_a_resumed_run_reuses_the_stored_texts(tmp_path):
    state = {"crash": True}

    def analyst(req):
        if state["crash"] and "Candidate: MSFT" in req.messages[0]["content"][0]["text"]:
            raise KeyboardInterrupt                                # the process dies after MSFT's news was read
        return news_analyst(req)
    calls: list[str] = []
    w = with_reader(World(tmp_path, scripts={**DRY_RUN_SCRIPTS, "news_analyst": analyst}), calls)
    try:
        step3(w)
        with pytest.raises(KeyboardInterrupt):
            step4(w)
        with w.db.session() as s:
            msft = list(s.scalars(select(NewsItemRow).where(NewsItemRow.ticker == "MSFT")))
            msft_arts = len(s.scalars(select(NewsArticleRow).where(NewsArticleRow.ticker == "MSFT")).all())
        tried = {a["url"] for i in msft for a in i.attempts if a.get("method") == "browser"}
        assert msft and msft_arts and tried
        opened = len(calls)
        state["crash"] = False
        with_reader(w, calls)                                       # a fresh reader, as in a new process
        done = step4(w)
        assert done.assessed == ["KOSS", "MSFT", "TDUP"]
        with w.db.session() as s:                                   # no second set of rows for MSFT
            assert len(s.scalars(select(NewsItemRow).where(NewsItemRow.ticker == "MSFT")).all()) == len(msft)
            assert len(s.scalars(select(NewsArticleRow).where(NewsArticleRow.ticker == "MSFT")).all()) == msft_arts
        assert not tried & set(calls[opened:])                      # MSFT's pages were not opened again
    finally:
        w.close()


def test_a_failing_news_reader_never_fails_the_step(tmp_path):
    """Rehearsal 20261026-1d377b: an exception inside the reader failed step 4 for all 15 candidates. Now the candidate
    gets its headlines without texts, the run notes say why, and the other candidates are read as usual."""
    w = with_reader(World(tmp_path))
    reader = w.ctx.services["news"]
    original = reader.read

    def flaky(run_id, ticker, *a, **k):
        if ticker == "MSFT":
            raise ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host")
        return original(run_id, ticker, *a, **k)
    reader.read = flaky
    try:
        step3(w)
        done = step4(w)
        assert done.assessed == ["KOSS", "MSFT", "TDUP"]
        with w.db.session() as s:
            notes = s.get(RunRow, w.run_id).notes
            arts = {a.ticker for a in s.scalars(select(NewsArticleRow))}
        assert any(n.startswith("news reader failed for MSFT (headlines without texts): ConnectionResetError")
                   for n in notes)
        assert arts == {"TDUP"}                                             # TDUP read as usual
    finally:
        w.close()
