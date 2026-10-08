"""The .env reader and the company data paths."""
from __future__ import annotations

import pytest

from company.core.config import Paths, read_env_file


def test_env_reader_handles_bom_comments_quotes_and_never_overrides(tmp_path):
    p = tmp_path / ".env"
    p.write_bytes("\ufeff# comment\nANTHROPIC_API_KEY=sk-test\nexport B='two words'\nC=\"q\"\nEMPTY=\nKEEP=new\n"
                  .encode("utf-8"))
    env = {"KEEP": "old"}
    assert read_env_file(p, env) == ["ANTHROPIC_API_KEY", "B", "C"]
    assert env == {"KEEP": "old", "ANTHROPIC_API_KEY": "sk-test", "B": "two words", "C": "q"}


def test_env_reader_rejects_malformed_lines_and_ignores_a_missing_file(tmp_path):
    p = tmp_path / ".env"
    p.write_text("NOT A PAIR\n", encoding="utf-8")
    with pytest.raises(ValueError, match=":1: expected KEY=VALUE"):
        read_env_file(p, {})
    assert read_env_file(tmp_path / "missing.env", {}) == []


def test_paths_keep_dry_runs_apart(tmp_path):
    real, dry = Paths.default(tmp_path, tmp_path / "data"), Paths.default(tmp_path, tmp_path / "data", dryrun=True)
    assert real.db_file.name == "company.db" and dry.db_file.name == "dryrun.db"
    assert dry.reports_dir == real.reports_dir / "dryrun"
    assert real.logs_dir == tmp_path / "data" / "logs"
