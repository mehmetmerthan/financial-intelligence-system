"""The daily report's "Sorunlar" (owner 2026-10-26): a day without a CEO decision names it with the reason, never
"Sorun yok"."""
from __future__ import annotations

from types import SimpleNamespace

from company.departments.audit.reports import _problems

RUN = SimpleNamespace(notes=[])


def step(status, note=""):
    return SimpleNamespace(status=status, note=note)


def test_a_day_without_a_decision_says_so_with_the_reason():
    insufficient = SimpleNamespace(status="insufficient_input",
                                   no_pick_reason="1 successful assessments; the CEO needs at least 3")
    out = _problems(RUN, {5: step("skipped", "1 successful assessments; the CEO needs at least 3")}, [], [], "",
                    insufficient)
    assert "Sorun yok." not in out
    assert "- CEO kararı yok: yetersiz girdi (3'ten az değerlendirme) — 1 successful assessments; the CEO needs at " \
           "least 3" in out
    none = _problems(RUN, {5: step("late", "decision_cutoff passed")}, [], [], "", None)
    assert "- CEO kararı yok: CEO adımı geç kalındı — decision_cutoff passed" in none
    assert any(line.startswith("- CEO kararı yok: CEO adımı çalışmadı") for line in _problems(RUN, {}, [], [], ""))


def test_a_decision_without_picks_is_a_decision():
    made = SimpleNamespace(status="made", no_pick_reason="nothing strong enough today")
    assert _problems(RUN, {5: step("done")}, [], [], "", made) == ["## Sorunlar", "", "Sorun yok.", ""]


def test_the_chromedriver_log_note_informs_and_is_no_problem():
    run = SimpleNamespace(notes=["ChromeDriver log: logs/chromedriver/20261027-abc123.log"])
    made = SimpleNamespace(status="made", no_pick_reason="")
    assert _problems(run, {5: step("done")}, [], [], "", made) == ["## Sorunlar", "", "Sorun yok.", ""]


def test_a_blocked_call_names_the_limit_that_stopped_it():
    made = SimpleNamespace(status="made", no_pick_reason="")
    monthly = SimpleNamespace(status="budget_blocked", error="monthly cap: this call may cost up to $1.2000, $0.5000 "
                                                              "left this month")
    fuse = SimpleNamespace(status="budget_blocked", error="daily fuse: this call may cost up to $1.2000, $0.5000 "
                                                           "left today")
    out = _problems(RUN, {5: step("done")}, [], [monthly], "", made)
    assert any("Aylık bütçe sınırı devreye girdi" in line for line in out)
    assert not any("Günlük sigorta" in line for line in out)
    out = _problems(RUN, {5: step("done")}, [], [fuse], "", made)
    assert any("Günlük sigorta devreye girdi" in line for line in out)
    assert not any("Aylık bütçe" in line for line in out)
