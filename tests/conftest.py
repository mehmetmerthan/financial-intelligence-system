"""Every test runs offline (docs/01-architecture.md §7): the real browser for news pages (D45) never starts.

Every company built in a test gets a fake Chrome instead (tests/support/news.py): it serves a synthetic article page
for each headline link of the fixture quote pages, and its waits cost no real time. A test about a missing browser
replaces `chrome_driver` itself.

The fixture Finviz site (tests/support/finviz_site.py) serves screener pages in the old layout (an HTML table with
every column), so the screener tools accept every catalog column in tests; on Finviz's page since 2026-10-21 only the
columns in catalog/screener/page_columns.json can be read, and tests marked `real_page_columns` use exactly those."""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _offline_browser(monkeypatch):
    from company.services.news import browser
    from tests.support.news import FakeDriver, SyntheticWeb

    monkeypatch.setattr(browser, "chrome_driver", lambda settings, note=None, driver_log=None: FakeDriver(SyntheticWeb()))
    monkeypatch.setattr(browser, "prepare_driver", lambda settings, note=None: "Chrome (test), ChromeDriver (test)")
    monkeypatch.setattr(browser, "_sleep", lambda seconds: None)


@pytest.fixture(autouse=True)
def _old_layout_columns(request, monkeypatch):
    if request.node.get_closest_marker("real_page_columns"):
        return
    from company.services.finviz import catalog as cat
    original = cat.Catalog.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        for cid in self.columns:                    # test pages only: the old table holds every column
            self.page_columns.setdefault(cid, {"id": cid, "part": None, "key": None, "format": "text",
                                               "test_only": True})
    monkeypatch.setattr(cat.Catalog, "__init__", init)
