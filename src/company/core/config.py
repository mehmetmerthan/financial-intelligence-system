"""Company configuration: repository root, YAML under config/, the .env reader and the data paths.

Paths in config files are relative to the repository root. Tests pass `data_dir` to send every written file
(database, backups, reports, lock, logs) into one folder, the same seam the Finviz gateway uses.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import MutableMapping

import yaml

from company.services.finviz.catalog import find_root


def repo_root() -> Path:
    return find_root()


def load_yaml(path: Path) -> dict:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a mapping at the top level")
    return raw


def read_env_file(path: Path, environ: MutableMapping[str, str] | None = None) -> list[str]:
    """Load KEY=VALUE lines from a .env file into the environment; returns the keys it set.

    UTF-8 with or without BOM, `#` comments, optional `export ` prefix and quotes. Empty values are skipped, and a
    variable that is already set is never overridden. A malformed line raises (no silent errors).
    """
    env = os.environ if environ is None else environ
    p = Path(path)
    if not p.exists():
        return []
    loaded = []
    for n, line in enumerate(p.read_text(encoding="utf-8-sig").splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("export "):
            s = s[len("export "):].lstrip()
        key, sep, value = s.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or not key.isidentifier():
            raise ValueError(f"{p}:{n}: expected KEY=VALUE")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if not value or key in env:
            continue
        env[key] = value
        loaded.append(key)
    return loaded


@dataclass(frozen=True)
class Paths:
    """Where the company writes. `dryrun` runs get their own database and report folder (never measurement data)."""
    root: Path
    data_dir: Path
    logs_dir: Path
    dryrun: bool = False

    @classmethod
    def default(cls, root: Path | None = None, data_dir: Path | None = None, dryrun: bool = False) -> "Paths":
        root = Path(root) if root else repo_root()
        if data_dir:
            return cls(root, Path(data_dir), Path(data_dir) / "logs", dryrun)
        return cls(root, root / "data", root / "logs", dryrun)

    @property
    def db_file(self) -> Path:
        return self.data_dir / ("dryrun.db" if self.dryrun else "company.db")

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports" / "dryrun" if self.dryrun else self.data_dir / "reports"

    @property
    def lock_file(self) -> Path:
        return self.data_dir / "company.lock"

    @property
    def env_file(self) -> Path:
        return self.root / ".env"
