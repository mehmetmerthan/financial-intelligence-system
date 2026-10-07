"""Architecture: one gate. Only fetcher.py imports an HTTP client; nothing else calls Finviz; the normal request
path never loads scripts/mapping (the masking module is used only to save a debug page after a ParseError)."""
from __future__ import annotations

import ast
import json
import subprocess
import sys

from .conftest import ROOT

PACKAGE = ROOT / "src" / "company" / "services" / "finviz"
FETCHER = PACKAGE / "fetcher.py"
HTTP_MODULES = {"httpx", "httpx2", "requests", "aiohttp", "urllib3", "http.client", "urllib.request", "playwright", "socket"}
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


def test_only_fetcher_imports_an_http_client():
    offenders = []
    for p in python_files():
        for mod in imported_modules(p):
            if (mod in HTTP_MODULES or mod.split(".")[0] in HTTP_MODULES) and p != FETCHER:
                offenders.append(f"{p.relative_to(ROOT)}: {mod}")
    assert offenders == []
    assert "httpx" in set(imported_modules(FETCHER))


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
gw.get_quote("MSFT"); gw.get_news("MSFT"); gw.track_prices(["MSFT"]); gw.run_preset_screen("top_gainers")
gw.run_screen(gw.build_screen(filters=["cap_mega"]).url)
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
