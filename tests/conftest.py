"""Every test runs offline (docs/01-architecture.md §7): the real browser for news pages (D45) never starts.

Every company built in a test gets a fake Chrome instead (tests/support/news.py): it serves a synthetic article page
for each headline link of the fixture quote pages and robots.txt for every site, and its waits cost no real time. A
test about a missing browser replaces `chrome_driver` itself."""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _offline_browser(monkeypatch):
    from company.services.news import browser
    from tests.support.news import FakeDriver, SyntheticWeb

    monkeypatch.setattr(browser, "chrome_driver", lambda settings: FakeDriver(SyntheticWeb()))
    monkeypatch.setattr(browser, "_sleep", lambda seconds: None)
