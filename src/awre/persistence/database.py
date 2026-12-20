"""SQLite database lifecycle (REQ-034, REQ-036, ADR-017).

Connection settings, applied to every connection this class opens:

* ``isolation_level=None``: Python never opens a transaction implicitly. The stores issue
  ``BEGIN IMMEDIATE``, ``SAVEPOINT``, ``COMMIT`` and ``ROLLBACK`` explicitly.
* ``PRAGMA foreign_keys=ON``, verified after it is set. Off by default in SQLite.
* ``busy_timeout``: a bounded wait (default 5000 ms) for another connection's write lock.
  Beyond it the operation fails with ``DatabaseBusyError``. There is no retry loop.
* ``journal_mode=WAL`` for file databases, so readers do not block the writer.
* ``synchronous=FULL``: a committed transaction is flushed to disk before COMMIT returns.
* Each connection is used by one thread only (``check_same_thread`` stays on). Concurrent
  work uses one connection per thread.

``initialize()`` runs the migrations once. Open the database, initialize it, and only then
start concurrent connections.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from awre.persistence.errors import (
    DatabaseBusyError,
    DatabaseOperationError,
    IntegrityViolationError,
    PersistenceError,
    StoredDataError,
)
from awre.persistence.migrations import (
    LATEST_SCHEMA_VERSION,
    apply_migrations,
    read_schema_version,
)

DEFAULT_BUSY_TIMEOUT_MS = 5000


def translate_sqlite_error(error: sqlite3.Error) -> PersistenceError:
    """Map a ``sqlite3`` error to an explicit persistence error. Never maps to success."""

    message = str(error)
    lowered = message.lower()
    if isinstance(error, sqlite3.IntegrityError):
        return IntegrityViolationError(message)
    if isinstance(error, sqlite3.OperationalError) and (
        "locked" in lowered or "busy" in lowered
    ):
        return DatabaseBusyError(message)
    if isinstance(error, sqlite3.DatabaseError) and (
        "malformed" in lowered or "not a database" in lowered or "corrupt" in lowered
    ):
        return StoredDataError(message)
    return DatabaseOperationError(message)


def is_unique_violation(error: BaseException) -> bool:
    return isinstance(error, sqlite3.IntegrityError) and str(error).startswith(
        "UNIQUE constraint failed"
    )


@dataclass(frozen=True)
class IntegrityReport:
    integrity_check: tuple[str, ...]
    foreign_key_violations: int

    @property
    def clean(self) -> bool:
        return self.integrity_check == ("ok",) and self.foreign_key_violations == 0


class Database:
    """A SQLite file and the rules for opening connections to it."""

    def __init__(
        self, path: str | Path, *, busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS
    ) -> None:
        text = str(path)
        if text in {"", ":memory:"} or text.startswith("file:"):
            raise ValueError(
                "a file path is required; shared in-memory databases are not supported"
            )
        if busy_timeout_ms < 0:
            raise ValueError("busy_timeout_ms cannot be negative")
        self.path = Path(path)
        self.busy_timeout_ms = busy_timeout_ms

    def connect(self) -> sqlite3.Connection:
        """Open a configured connection. The caller owns it and must close it."""

        try:
            conn = sqlite3.connect(
                str(self.path),
                timeout=self.busy_timeout_ms / 1000,
                isolation_level=None,
                check_same_thread=True,
            )
            conn.row_factory = sqlite3.Row
            conn.execute(f"PRAGMA busy_timeout = {int(self.busy_timeout_ms)}")
            conn.execute("PRAGMA foreign_keys = ON")
            if conn.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
                conn.close()
                raise DatabaseOperationError(
                    "SQLite did not enable foreign key enforcement"
                )
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = FULL")
        except sqlite3.Error as error:
            raise translate_sqlite_error(error) from error
        return conn

    def initialize(self) -> int:
        """Create or verify the schema. Idempotent. Returns the schema version."""

        conn = self.connect()
        try:
            return apply_migrations(conn)
        finally:
            conn.close()

    def schema_version(self) -> int:
        conn = self.connect()
        try:
            return read_schema_version(conn)
        except sqlite3.Error as error:
            raise translate_sqlite_error(error) from error
        finally:
            conn.close()

    def check_integrity(self) -> IntegrityReport:
        """Run SQLite's own integrity and foreign key checks on a fresh connection."""

        conn = self.connect()
        try:
            integrity = tuple(
                row[0] for row in conn.execute("PRAGMA integrity_check").fetchall()
            )
            violations = len(conn.execute("PRAGMA foreign_key_check").fetchall())
            return IntegrityReport(integrity, violations)
        except sqlite3.Error as error:
            raise translate_sqlite_error(error) from error
        finally:
            conn.close()


__all__ = [
    "DEFAULT_BUSY_TIMEOUT_MS",
    "LATEST_SCHEMA_VERSION",
    "Database",
    "IntegrityReport",
    "is_unique_violation",
    "translate_sqlite_error",
]
