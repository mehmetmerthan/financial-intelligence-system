"""Architecture: one gate. Only the network modules on the allowlist import an HTTP client; finviz.com appears only
in fetcher.py, so nothing else calls Finviz; the normal request path never loads scripts/mapping (the masking module
is used only to save a debug page after a ParseError). Rules: docs/01-architecture.md §7, docs/decisions/0002 (D32)."""
from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import PurePosixPath

from .conftest import ROOT

PACKAGE = ROOT / "src" / "company" / "services" / "finviz"
FETCHER = PACKAGE / "fetcher.py"
HTTP_MODULES = {"httpx", "httpx2", "requests", "aiohttp", "urllib3", "http.client", "urllib.request", "playwright", "socket",
                "selenium", "undetected_chromedriver"}
# Network modules: the only files that may import an HTTP client (repo-relative patterns; `*` stays inside one folder).
# LLM provider adapters use the official SDKs (anthropic, openai); they are listed so an adapter may pass an HTTP
# client to its SDK. D32 as widened by the owner on 2026-10-16 (D45-D47): the browser that reads news pages, the SEC
# EDGAR client and the Alpaca market-data client. finviz.com still appears only in fetcher.py: Finviz-hosted article
# pages go through FinvizGateway.
NETWORK_MODULES = ("src/company/services/finviz/fetcher.py", "src/company/llm/providers/*.py",
                   "src/company/services/news/browser.py", "src/company/services/news/edgar.py",
                   "src/company/services/prices/alpaca.py")
# scripts/mapping is the closed mapping-phase toolchain (own page budget; new loads need owner approval, CLAUDE.md)
EXEMPT = ROOT / "scripts" / "mapping"


def python_files():
    for base in (ROOT / "src", ROOT / "tests", ROOT / "scripts"):
        for p in base.rglob("*.py"):
            if EXEMPT not in p.parents and "__pycache__" not in p.parts:
                yield p


def imported_modules(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield node.module


def is_network_module(path):
    rel = PurePosixPath(path.relative_to(ROOT).as_posix())
    # match() anchors at the right only; equal part counts make it a whole-path match
    return any(len(rel.parts) == len(PurePosixPath(p).parts) and rel.match(p) for p in NETWORK_MODULES)


def test_only_network_modules_import_an_http_client():
    offenders = []
    for p in python_files():
        for mod in imported_modules(p):
            if (mod in HTTP_MODULES or mod.split(".")[0] in HTTP_MODULES) and not is_network_module(p):
                offenders.append(f"{p.relative_to(ROOT)}: {mod}")
    assert offenders == []
    assert "httpx" in set(imported_modules(FETCHER))


def test_network_allowlist_matches_only_its_files():
    assert is_network_module(FETCHER)
    assert is_network_module(ROOT / "src" / "company" / "llm" / "providers" / "anthropic.py")
    services = ROOT / "src" / "company" / "services"
    for module in (services / "news" / "browser.py", services / "news" / "edgar.py", services / "prices" / "alpaca.py"):
        assert is_network_module(module), module
    for other in (PACKAGE / "gateway.py", ROOT / "src" / "company" / "llm" / "gateway.py",
                  ROOT / "src" / "company" / "llm" / "providers" / "sub" / "x.py",
                  ROOT / "tests" / "src" / "company" / "services" / "finviz" / "fetcher.py",
                  services / "news" / "reader.py", services / "news" / "extract.py", services / "web_log.py"):
        assert not is_network_module(other), other


def test_only_the_browser_module_drives_a_browser():
    """D45: undetected-chromedriver and selenium are imported by services/news/browser.py alone."""
    drivers = {"selenium", "undetected_chromedriver"}
    users = sorted(str(p.relative_to(ROOT)) for p in python_files()
                   if any(m.split(".")[0] in drivers for m in imported_modules(p)))
    assert users == [str((ROOT / "src" / "company" / "services" / "news" / "browser.py").relative_to(ROOT))]


def test_finviz_host_appears_only_in_the_fetcher():
    offenders = [str(p.relative_to(ROOT)) for p in (ROOT / "src").rglob("*.py")
                 if "finviz.com" in p.read_text(encoding="utf-8") and p != FETCHER]
    assert offenders == []


PROBE = r"""
import json, sys, pathlib
sys.path.insert(0, sys.argv[1])
from tests.finviz.conftest import FixtureSite, ROOT, Clock, captured, ALL_COLUMNS
from company.services.finviz import FinvizGateway
from company.services.finviz.fetcher import mock_transport
clock = Clock(captured(ALL_COLUMNS))
gw = FinvizGateway(ROOT, data_dir=pathlib.Path(sys.argv[2]), transport=mock_transport(FixtureSite()), clock=clock, sleep=clock.sleep)
gw.get_quote("MSFT"); gw.get_news("MSFT"); gw.track_prices(["MSFT"])   # presets wait for column 64's mapping
gw.run_screen(gw.build_screen(filters=["geo_usa"]).url)   # the real screen rules apply
mapping = str(ROOT / "scripts" / "mapping")
print(json.dumps(sorted(n for n, m in list(sys.modules.items()) if str(getattr(m, "__file__", "") or "").startswith(mapping))))
"""


def test_normal_path_does_not_load_scripts_mapping(tmp_path):
    out = subprocess.run([sys.executable, "-c", PROBE, str(ROOT), str(tmp_path)], capture_output=True, text=True,
                         timeout=120, cwd=ROOT)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout.strip().splitlines()[-1]) == []


def test_cache_holds_parsed_json_only(make_gateway, tmp_path):
    gw = make_gateway()
    gw.get_quote("MSFT")
    files = list((tmp_path / "data" / "cache").iterdir())
    assert files and all(f.suffix == ".json" for f in files)
    for f in files:
        rec = json.loads(f.read_text(encoding="utf-8"))
        assert "<html" not in json.dumps(rec).lower() and "__ELITE_MASKED__" not in json.dumps(rec)
