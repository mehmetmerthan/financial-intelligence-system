"""The --go guard (docs/decisions/0002 D41): every command that can make live requests refuses with exit code 2 unless
--go is given, before any network call, database write or lock. No test here runs a command with --go."""
from __future__ import annotations

import re

import filelock
import pytest

import company.app
from company import cli
from company.core.config import Paths
from company.llm.providers.anthropic import AnthropicProvider
from company.services.finviz import FinvizGateway
from company.services.finviz.fetcher import Fetcher
from tests.support.finviz_site import ROOT

LIVE = [
    ["run-daily"],
    ["run-daily", "--dry-run"],
    ["run-daily", "--dry-run", "--force"],
    ["run-daily", "--calibration"],
    ["run-daily", "--dry-run", "--max-candidates", "15"],
    ["measure"],
    ["measure", "--dry-run"],
    ["rehearsal"],
    ["rehearsal", "--max-candidates", "3"],
    ["ask", "biotech under $10"],
    ["ask", "biotech under $10", "--max-candidates", "3"],
    ["lab", "fetch"],
    ["lab", "fetch", "--start", "2024-01-01"],
    ["lab", "filings"],
    ["lab", "filings", "--since", "2023-12-01"],
    ["lab", "form4"],
    ["lab", "news"],
    ["lab", "news", "--since", "2026-07-01"],
    ["lab", "replay"],
    ["lab", "replay", "--per-day", "2", "--cap-usd", "5"],
    ["lab", "swing-data"],
]


@pytest.fixture
def tripwires(monkeypatch):
    """Whatever a live command would do first raises and is recorded: building the company (database, .env, gateway),
    the run and measurement entry points, the Finviz gateway, path resolution, the run lock, and the two network
    modules (the Finviz fetcher and the Anthropic adapter; 0002 D32)."""
    touched: list[str] = []

    def wire(name):
        def tripped(*args, **kwargs):
            touched.append(name)
            raise AssertionError(f"{name} was reached without --go")
        return tripped

    monkeypatch.setattr(company.app.Company, "build", wire("Company.build"))
    monkeypatch.setattr(company.app, "daily", wire("daily"))
    monkeypatch.setattr(company.app, "measure", wire("measure"))
    monkeypatch.setattr(company.app, "rehearsal", wire("rehearsal"))
    monkeypatch.setattr(FinvizGateway, "__init__", wire("FinvizGateway"))
    monkeypatch.setattr(Paths, "default", wire("Paths.default"))
    monkeypatch.setattr(filelock.BaseFileLock, "acquire", wire("lock"))
    monkeypatch.setattr(Fetcher, "__init__", wire("Fetcher"))
    monkeypatch.setattr(Fetcher, "get", wire("Fetcher.get"))
    monkeypatch.setattr(AnthropicProvider, "__init__", wire("AnthropicProvider"))
    monkeypatch.setattr(AnthropicProvider, "complete", wire("AnthropicProvider.complete"))
    return touched


@pytest.mark.parametrize("argv", LIVE, ids=" ".join)
def test_a_live_command_without_go_refuses_and_touches_nothing(argv, tripwires, capsys):
    assert cli.main(argv) == 2
    assert tripwires == []
    err = capsys.readouterr().err
    name = f"lab {argv[1]}" if argv[0] == "lab" else argv[0]
    assert f"company {name} can make live requests" in err and "--go" in err and "nothing was done" in err


def test_max_candidates_without_dry_run_is_refused_before_anything_else(tripwires, capsys):
    assert cli.main(["run-daily", "--max-candidates", "15"]) == 2
    assert tripwires == [] and "--max-candidates works only with --dry-run" in capsys.readouterr().err


def test_go_is_an_option_of_exactly_the_live_commands():
    p = cli.parser()
    for argv in LIVE:
        assert p.parse_args(argv + ["--go"]).go is True                # parsed only, never run
        assert p.parse_args(argv).go is False
    for argv in (["status"], ["report", "weekly"], ["report", "daily", "2026-10-12"]):
        assert not hasattr(p.parse_args(argv), "go")                   # local reads only
    with pytest.raises(SystemExit):                                    # the one-off command is gone (D51)
        p.parse_args(["verify-prices", "--go"])


def test_the_scheduled_task_passes_go_and_nothing_else():
    text = (ROOT / "docs" / "how-to" / "schedule-daily-run.md").read_text(encoding="utf-8")
    (arguments,) = re.findall(r"Arguments: `([^`]*)`", text)
    assert arguments.split() == ["run-daily", "--go"]


def test_a_rehearsal_size_below_one_is_refused_first(tripwires, capsys):
    assert cli.main(["rehearsal", "--max-candidates", "0"]) == 2
    assert tripwires == [] and "--max-candidates must be at least 1" in capsys.readouterr().err
