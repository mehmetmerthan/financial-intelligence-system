"""Risk department (D55, D60), offline: the rules, the step on fake SEC and Alpaca sources, the report section and
EDGAR's recent-filings list. Filings, splits and bars are test values (not captured data)."""
from __future__ import annotations

import datetime as dt

import pytest
from pydantic import ValidationError

from company.core.contracts import BaselineDrawn, CandidateInfo, CandidatesProposed
from company.departments.audit.department import Audit
from company.departments.audit.reports import _risk
from company.departments.risk.department import Risk
from company.core.clock import NY, load_calendar
from company.departments.risk.rules import (HeadlineRule, RiskSettings, dollar_volume, filing_flags, liquidity_flags,
                                            split_flags)
from company.services.news.edgar import Filing, FilingList
from company.services.prices.alpaca import Bar, BarsResult, Split
from tests.support.company import World
from tests.support.finviz_site import ROOT

D = dt.date.fromisoformat
SETTINGS = RiskSettings.load(ROOT / "config" / "risk.yaml")
SHADOW = SETTINGS.model_copy(update={"mode": "shadow"})
CAL = load_calendar(ROOT)
TODAY = D("2026-10-05")                      # World's clock: Monday 2026-10-05, 08:00 New York


def filing(form, day, items=()):
    return Filing(form=form, filed=D(day), accession="0001-26-000001", items=tuple(items), url=f"https://sec/{form}")


# ----------------------------------------------------------------------------- rules
def test_offerings_by_form_and_age():
    flags = filing_flags([filing("424B5", "2026-10-01"), filing("S-3", "2026-09-20"), filing("S-1", "2026-08-01"),
                          filing("10-Q", "2026-10-02")], TODAY, SETTINGS)
    assert [(f.code, f.severity, f.detail) for f in flags] == [
        ("offering", "veto", "424B5 filed 2026-10-01 (4 days before)"),
        ("offering", "warn", "S-3 filed 2026-09-20 (15 days before)")]          # the S-1 is older than 30 days


def test_8k_items_unregistered_sale_and_delisting_notice():
    flags = filing_flags([filing("8-K", "2026-09-25", ["3.02", "9.01"]), filing("8-K", "2026-08-01", ["3.01"]),
                          filing("8-K", "2026-08-01", ["3.02"])], TODAY, SETTINGS)
    assert [(f.code, f.severity) for f in flags] == [("unregistered_sale", "veto"), ("delisting_notice", "warn")]


def test_reverse_splits_recent_announced_and_old():
    splits = [Split("AAA", "reverse_split", D("2026-08-01"), 1, 10), Split("BBB", "reverse_split", D("2026-10-09"), 1, 20),
              Split("CCC", "reverse_split", D("2025-06-01"), 1, 5), Split("DDD", "forward_split", D("2026-09-01"), 2, 1)]
    assert [(f.severity, f.detail) for f in split_flags(splits, "AAA", TODAY, SETTINGS)] == [
        ("veto", "reverse split 10:1 (65 days before, ex-date 2026-08-01)")]
    assert split_flags(splits, "BBB", TODAY, SETTINGS)[0].detail == "reverse split 20:1 (announced for 2026-10-09)"
    assert split_flags(splits, "CCC", TODAY, SETTINGS) == [] and split_flags(splits, "DDD", TODAY, SETTINGS) == []


def bars(ticker, close, volume, n=25, last=D("2026-10-02")):
    return [Bar(ticker, last - dt.timedelta(days=i), close, close, close, close, volume) for i in range(n)]


def test_dollar_volume_uses_the_last_sessions():
    rows = bars("AAA", 2.0, 100_000, n=5) + bars("AAA", 100.0, 1_000_000, n=1, last=D("2026-08-01"))
    assert dollar_volume(rows, "AAA", 5) == (200_000.0, 5)
    assert dollar_volume(rows, "ZZZ", 5) == (None, 0)
    assert liquidity_flags(200_000.0, 5, SETTINGS)[0].severity == "veto"
    assert liquidity_flags(750_000.0, 20, SETTINGS)[0].detail == "average dollar volume $750,000 over 20 sessions"
    assert liquidity_flags(2_000_000.0, 20, SETTINGS) == [] and liquidity_flags(None, 0, SETTINGS) == []


def test_the_settings_refuse_inconsistent_rules():
    raw = SETTINGS.model_dump()
    with pytest.raises(ValidationError, match="veto_forms not in offering.forms"):
        RiskSettings.model_validate({**raw, "offering": {**raw["offering"], "veto_forms": ["S-1", "10-K"]}})
    with pytest.raises(ValidationError, match="longer than lookback_days"):
        RiskSettings.model_validate({**raw, "lookback_days": 20})
    with pytest.raises(ValidationError):
        RiskSettings.model_validate({**raw, "mode": "off"})                    # shadow or veto only
    assert SETTINGS.mode == "veto"                                              # D60


# ----------------------------------------------------------------------------- the step
class FakeEdgar:
    enabled = True

    def __init__(self, data, unknown=()):
        self.data, self.unknown, self.asked = data, set(unknown), []

    def filings(self, ticker, since, until):
        self.asked.append((ticker, since, until))
        if ticker in self.unknown:
            return FilingList(note=f"{ticker} is not in EDGAR's ticker list", requests=1)
        return FilingList(filings=[f for f in self.data.get(ticker, []) if since <= f.filed <= until], found=True,
                          requests=1)


class FakeBars:
    def __init__(self, splits=(), rows=(), split_errors=(), news=(), news_errors=()):
        self._splits, self._rows, self._errors = list(splits), list(rows), list(split_errors)
        self._news, self._news_errors, self.news_asked = list(news), list(news_errors), []

    def news(self, tickers, start, end):
        self.news_asked.append((tuple(tickers), start, end))
        return [n for n in self._news if set(n.symbols) & set(tickers) and start <= n.created_at <= end], 1, \
            self._news_errors

    def splits(self, tickers, start, end):
        return [s for s in self._splits if s.ticker in tickers and start <= s.ex_date <= end], 1, self._errors

    def daily_bars(self, tickers, start, end):
        out = BarsResult(requests=1)
        for b in self._rows:
            if b.ticker in tickers and start <= b.session <= end:
                out.bars[(b.ticker, b.session)] = b
        return out


def run_step(tmp_path, edgar, fake_bars, status="done", candidates=("AAA", "BBB", "CCC", "EEE"), baseline=("DDD",),
             settings=SETTINGS):
    w = World(tmp_path)
    w.board.register(Audit())
    w.board.register(Risk(settings))
    w.ctx.services.update({"edgar": edgar, "bars": fake_bars})
    with w.ctx.transaction("research") as tx:
        tx.publish(CandidatesProposed(status=status, candidates=[CandidateInfo(ticker=t, reason="test", screen_id=1)
                                                                 for t in candidates]))
    with w.ctx.transaction("audit") as tx:
        tx.publish(BaselineDrawn(status="done", tickers=list(baseline), seed=1, universe_size=10))
    w.board.departments["risk"].handle(w.board.latest(w.run_id, "candidates.proposed"), w.ctx)
    msg = w.board.latest(w.run_id, "risk.assessed")
    w.close()
    return msg.parsed()


def sources():
    edgar = FakeEdgar({"AAA": [filing("424B5", "2026-10-01")], "BBB": [filing("S-3", "2026-09-20")],
                       "CCC": [filing("8-K", "2026-09-25", ["3.02"])], "DDD": [filing("8-K", "2026-08-01", ["3.01"])]},
                      unknown={"EEE"})
    fb = FakeBars(splits=[Split("BBB", "reverse_split", D("2026-08-01"), 1, 10)],
                  rows=bars("AAA", 2.0, 100_000) + bars("BBB", 10.0, 1_000_000) + bars("CCC", 5.0, 150_000)
                  + bars("DDD", 20.0, 500_000) + bars("EEE", 3.0, 1_000_000))
    return edgar, fb


def test_the_step_flags_candidates_and_baseline_and_names_missing_sources(tmp_path):
    edgar, fb = sources()
    out = run_step(tmp_path, edgar, fb)
    assert out.status == "done" and out.mode == "veto" and out.sec_requests == 5 and out.alpaca_requests == 3   # D64: + news
    checks = {c.ticker: c for c in out.checks}
    assert {t: c.role for t, c in checks.items()} == {"AAA": "candidate", "BBB": "candidate", "CCC": "candidate",
                                                      "DDD": "baseline", "EEE": "candidate"}
    assert {t: sorted(f.code for f in c.flags) for t, c in checks.items()} == {
        "AAA": ["offering", "thin_liquidity"], "BBB": ["offering", "reverse_split"],
        "CCC": ["thin_liquidity", "unregistered_sale"], "DDD": ["delisting_notice"], "EEE": []}
    assert {t: c.would_veto for t, c in checks.items()} == {"AAA": True, "BBB": True, "CCC": True, "DDD": False,
                                                            "EEE": False}
    assert checks["EEE"].missing == ["sec: EEE is not in EDGAR's ticker list"] and "sec" not in checks["EEE"].checked
    assert checks["AAA"].checked == ["alpaca_splits", "alpaca_bars", "alpaca_news", "sec"]
    assert out.note == "5 tickers checked (4 candidates); 4 flagged, 3 candidates vetoed (not assessed); " \
                       "1 with a source missing"
    assert edgar.asked[0][1:] == (D("2026-07-07"), TODAY)                       # 90 days back
    shadow = run_step(tmp_path / "shadow", *sources(), settings=SHADOW)
    assert shadow.mode == "shadow" and [c.would_veto for c in shadow.checks] == [c.would_veto for c in out.checks]
    assert "3 a veto would remove (shadow mode: none removed)" in shadow.note


def test_a_failed_source_is_named_never_read_as_no_risk(tmp_path):
    out = run_step(tmp_path, FakeEdgar({"AAA": [filing("424B5", "2026-10-01")]}),
                   FakeBars(split_errors=["splits AAA: HTTP 500 after 3 attempts"]), candidates=("AAA",), baseline=())
    (c,) = out.checks
    assert [f.code for f in c.flags] == ["offering"] and c.checked == ["alpaca_news", "sec"]
    assert c.missing == ["alpaca_splits: splits AAA: HTTP 500 after 3 attempts", "alpaca_bars: no bar in the last sessions"]


def test_without_sources_or_screens_the_step_is_skipped(tmp_path):
    assert "no source" in run_step(tmp_path / "a", None, None).note
    assert run_step(tmp_path / "a2", None, None).status == "skipped"
    out = run_step(tmp_path / "b", FakeEdgar({}), None, status="failed")
    assert out.status == "skipped" and out.note == "no candidates (step 3 failed)"


def test_without_alpaca_the_sec_check_still_runs(tmp_path):
    out = run_step(tmp_path, FakeEdgar({"AAA": [filing("S-1", "2026-10-02")]}), None, candidates=("AAA",), baseline=())
    (c,) = out.checks
    assert c.would_veto and c.checked == ["sec"] and c.missing == ["alpaca: no keys in .env"]


def test_the_report_section_lists_flags_and_gaps():
    payload = {"status": "done", "checks": [
        {"ticker": "AAA", "role": "candidate", "would_veto": True, "missing": [],
         "flags": [{"code": "offering", "severity": "veto", "detail": "424B5 filed 2026-10-01 (4 days before)"}]},
        {"ticker": "DDD", "role": "baseline", "would_veto": False, "missing": ["sec: off"], "flags": []},
        {"ticker": "FFF", "role": "candidate", "would_veto": False, "missing": [], "flags": []}],
        "sec_requests": 3, "alpaca_requests": 2}
    text = "\n".join(_risk(payload))
    assert "## Risk kontrolü (gölge mod)" in text
    assert "| AAA | aday | evet | hisse satışı (SEC kaydı) (veto): 424B5 filed 2026-10-01 (4 days before) | — |" in text
    assert "| DDD | kıyas | hayır | — | sec: off |" in text and "| FFF |" not in text
    assert "Kontrol edilen hisse 3; bayraklı 1; veto olurdu 1; SEC isteği 3, Alpaca isteği 2." in text
    assert _risk(None) == [] and "atlandı" in "\n".join(_risk({"status": "skipped", "note": "no source"}))


def test_the_report_section_in_veto_mode_counts_vetoed_candidates_only():
    payload = {"status": "done", "mode": "veto", "checks": [
        {"ticker": "AAA", "role": "candidate", "would_veto": True, "missing": [],
         "flags": [{"code": "unregistered_sale", "severity": "veto", "detail": "8-K item 3.02 filed 2026-09-25"}]},
        {"ticker": "DDD", "role": "baseline", "would_veto": True, "missing": [],
         "flags": [{"code": "reverse_split", "severity": "veto", "detail": "reverse split 10:1"}]}],
        "sec_requests": 2, "alpaca_requests": 2}
    text = "\n".join(_risk(payload))
    assert "## Risk kontrolü (veto modu)" in text and "| Hisse | Grup | Veto | Bayraklar | Eksik kaynak |" in text
    assert "adaylar değerlendirilmedi" in text and "veto edilen aday 1;" in text      # the baseline name only flagged
    failed = "\n".join(_risk({"status": "failed", "mode": "veto", "note": "boom"}))
    assert "Bu çalışmada veto uygulanmadı." in failed


def test_in_veto_mode_the_rules_are_in_the_cohort_key(tmp_path, monkeypatch):
    """D60: the veto decides which candidates the agents see, so its mode and rules are in the cohort key; shadow mode
    leaves the key as it was."""
    from company.departments.risk import rules
    from tests.e2e.test_daily_run import company
    c = company(tmp_path)
    key, parts = c.cohort(c.specs(False), False)
    assert parts["risk"]["mode"] == "veto" and parts["risk"]["offering"]["veto_days"] == 10
    monkeypatch.setattr(rules.RiskSettings, "load", classmethod(lambda cls, path: SHADOW))
    shadow_key, shadow_parts = c.cohort(c.specs(False), False)
    assert "risk" not in shadow_parts and shadow_key != key
    c.db.dispose()


def test_the_headline_rule_vetoes_a_candidate_with_fresh_contract_news(tmp_path):
    """D64: news since the previous session's close; its kind by the Lab's patterns (D62); only the vetoed kinds."""
    from company.services.prices.alpaca import NewsItem
    edgar, fb = sources()
    now = dt.datetime.combine(TODAY, dt.time(8, 0), tzinfo=NY)

    def item(i, sym, hours_before, headline):
        when = now - dt.timedelta(hours=hours_before)
        return NewsItem(i, headline, when, None, (sym,), "benzinga", "", "", "", "")
    fb._news = [item(1, "DDD", 3, "DDD Announces Strategic Partnership With Bigco"),
                item(2, "CCC", 2, "CCC Reports Third Quarter Results; Signs Supply Agreement"),
                item(3, "EEE", 70, "EEE Wins Contract")]                      # Friday 10:00: before its close
    settings = SETTINGS.model_copy(update={"headlines": HeadlineRule(veto_kinds=["contract"])})
    out = run_step(tmp_path, edgar, fb, settings=settings)
    flags = {c.ticker: [f.code for f in c.flags if f.source == "alpaca" and f.code.endswith("_news")] for c in out.checks}
    assert flags["DDD"] == ["contract_news"] and flags["CCC"] == [] and flags["EEE"] == []   # CCC: earnings first
    assert all("alpaca_news" in c.checked for c in out.checks)
    (asked,) = fb.news_asked
    assert asked[1] == CAL.session_close(CAL.previous_trading_day(TODAY)) and asked[2] == now
    with pytest.raises(ValidationError):
        HeadlineRule(veto_kinds=["rumour"])


def test_the_headline_rule_is_in_the_cohort_key_only_when_set(tmp_path, monkeypatch):
    """D64: config/risk.yaml vetoes contract news; without the rule the key leaves the field out, as before D64."""
    from company.departments.risk import rules
    from tests.e2e.test_daily_run import company
    assert SETTINGS.headlines is not None and SETTINGS.headlines.veto_kinds == ["contract"]
    c = company(tmp_path)
    key, parts = c.cohort(c.specs(False), False)
    assert parts["risk"]["headlines"] == {"veto_kinds": ["contract"]}
    unset = SETTINGS.model_copy(update={"headlines": None})
    monkeypatch.setattr(rules.RiskSettings, "load", classmethod(lambda cls, path: unset))
    old_key, old_parts = c.cohort(c.specs(False), False)
    assert "headlines" not in old_parts["risk"] and old_key != key
    c.db.dispose()
