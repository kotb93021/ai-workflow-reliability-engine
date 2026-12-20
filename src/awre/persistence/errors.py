"""Explicit persistence failures (REQ-034, REQ-036, REQ-037).

Nothing here maps to a success state. Stores translate ``sqlite3`` errors into these
classes, and the registry and ledger translate them again into the existing
``RegistryError`` and ``LedgerError`` that the domain already handles.
"""

from __future__ import annotations


class PersistenceError(Exception):
    """Base class for every failure raised by the persistence layer."""


class DatabaseBusyError(PersistenceError):
    """The database stayed locked longer than the bounded busy timeout."""


class DatabaseOperationError(PersistenceError):
    """A SQLite operation failed (I/O error, disk full, corrupt file, ...)."""


class SchemaVersionError(PersistenceError):
    """The database schema is newer than, or inconsistent with, what this code supports."""


class NotAnAwreDatabaseError(SchemaVersionError):
    """The file holds tables but no AWRE migration history. It is left untouched."""


class StoredDataError(PersistenceError):
    """Stored data is malformed or inconsistent. It is never coerced into valid data."""


class IntegrityViolationError(PersistenceError):
    """A database constraint rejected a write (unique, foreign key, check)."""


# The finalization errors are defined storage-neutrally in ``awre.workflows.finalization``
# and re-exported here for convenience.
from awre.workflows.finalization import (  # noqa: E402
    CommitOutcomeUncertainError,
    FinalizationError,
    TransactionNotStartedError,
    TransactionRolledBackError,
)

__all__ = [
    "CommitOutcomeUncertainError",
    "DatabaseBusyError",
    "DatabaseOperationError",
    "FinalizationError",
    "IntegrityViolationError",
    "NotAnAwreDatabaseError",
    "PersistenceError",
    "SchemaVersionError",
    "StoredDataError",
    "TransactionNotStartedError",
    "TransactionRolledBackError",
]
