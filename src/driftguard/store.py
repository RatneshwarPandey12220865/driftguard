"""Versioned contract registry on SQLite.

The registry is append-only: a contract version is never edited, so a report made last
month can always be reproduced.
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from driftguard.model import Contract

_SCHEMA = """
CREATE TABLE IF NOT EXISTS contracts (
    service     TEXT NOT NULL,
    version     INTEGER NOT NULL,
    label       TEXT NOT NULL,
    source      TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    body        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (service, version)
);
CREATE TABLE IF NOT EXISTS checks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    service     TEXT NOT NULL,
    result      TEXT NOT NULL,
    report      TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS checks_by_service ON checks (service, id);
"""


class NotFound(LookupError):
    """No such service or version."""


@dataclass(frozen=True)
class StoredContract:
    version: int
    created_at: str
    contract: Contract

    @property
    def name(self) -> str:
        label = self.contract.label
        return f"#{self.version} ({label})" if label else f"#{self.version}"


def now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


class Registry:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def save(self, contract: Contract) -> tuple[StoredContract, bool]:
        """Store a contract. Returns ``(stored, created)``; an unchanged shape is not stored."""
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")  # two CI jobs must not claim the same version
            row = db.execute(
                "SELECT * FROM contracts WHERE service = ? ORDER BY version DESC LIMIT 1",
                (contract.service,),
            ).fetchone()
            if row and row["fingerprint"] == contract.fingerprint:
                return _hydrate(row), False
            version = row["version"] + 1 if row else 1
            created = now()
            db.execute(
                "INSERT INTO contracts VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    contract.service,
                    version,
                    contract.label,
                    contract.source,
                    contract.fingerprint,
                    json.dumps(contract.to_dict()),
                    created,
                ),
            )
        return StoredContract(version, created, contract), True

    def get(self, service: str, version: int | None = None) -> StoredContract:
        """Fetch one version, or the latest when ``version`` is omitted."""
        sql = "SELECT * FROM contracts WHERE service = ?"
        args: tuple[Any, ...] = (service,)
        if version is not None:
            sql, args = f"{sql} AND version = ?", (service, version)
        with self._connect() as db:
            row = db.execute(f"{sql} ORDER BY version DESC LIMIT 1", args).fetchone()
        if row is None:
            wanted = "contract" if version is None else f"version {version}"
            raise NotFound(f"the registry has no {wanted} for {service!r}")
        return _hydrate(row)

    def versions(self, service: str) -> list[StoredContract]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM contracts WHERE service = ? ORDER BY version", (service,)
            ).fetchall()
        return [_hydrate(r) for r in rows]

    def services(self) -> list[str]:
        with self._connect() as db:
            rows = db.execute("SELECT DISTINCT service FROM contracts ORDER BY service")
            return [r["service"] for r in rows]

    def save_check(self, service: str, report: dict[str, Any]) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO checks (service, result, report, created_at) VALUES (?, ?, ?, ?)",
                (service, report["result"], json.dumps(report), now()),
            )

    def checks(self, service: str, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM checks WHERE service = ? ORDER BY id DESC LIMIT ?", (service, limit)
            ).fetchall()
        return [json.loads(r["report"]) | {"id": r["id"]} for r in rows]


def _hydrate(row: sqlite3.Row) -> StoredContract:
    contract = Contract.from_dict(json.loads(row["body"]))
    return StoredContract(row["version"], row["created_at"], contract)
