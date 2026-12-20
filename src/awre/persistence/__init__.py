"""Durable SQLite persistence for AWRE (Day 003 Task 001, ADR-017, ADR-018).

The in-memory registry and ledger remain available and unchanged. This package adds
SQLite equivalents and an atomic finalization boundary that lets the registry and the
ledger share one transaction.

Nothing here is a production deployment: one file on one machine, standard-library
``sqlite3``, one connection per thread.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from awre.persistence.database import DEFAULT_BUSY_TIMEOUT_MS, Database, IntegrityReport
from awre.persistence.errors import (
    CommitOutcomeUncertainError,
    DatabaseBusyError,
    DatabaseOperationError,
    FinalizationError,
    IntegrityViolationError,
    NotAnAwreDatabaseError,
    PersistenceError,
    SchemaVersionError,
    StoredDataError,
    TransactionNotStartedError,
    TransactionRolledBackError,
)
from awre.persistence.faults import (
    AFTER_COMMIT,
    AFTER_DEDUP_RESULT,
    AFTER_INVOICE_REGISTRATION,
    AFTER_REVIEW_DECISION_INSERT,
    AFTER_REVIEW_ITEM,
    AFTER_REVIEW_STATE_UPDATE,
    AFTER_WORKFLOW_RESULT,
    BEFORE_COMMIT,
    BEFORE_INVOICE_REGISTRATION,
    FAULT_POINTS,
    NO_FAULTS,
    REVIEW_FAULT_POINTS,
    FaultInjector,
    InjectedFault,
)
from awre.persistence.ledger import SqliteWorkflowLedger
from awre.persistence.migrations import LATEST_SCHEMA_VERSION, MIGRATIONS
from awre.persistence.reads import (
    Page,
    PersistedMetrics,
    ReadBusyError,
    ReadError,
    ReadStoredDataError,
    SqliteReadRepository,
    StoredReview,
    StoredWorkflow,
)
from awre.persistence.registry import SqliteRegistry
from awre.persistence.reviews import DecisionOutcome, SqliteReviewStore
from awre.persistence.unit_of_work import SqliteFinalizationBoundary, SqliteSession


@dataclass
class PersistentStores:
    """The registry, ledger and finalization boundary sharing one connection.

    Build one per thread. ``close()`` closes the connection; an open transaction, if any, is
    rolled back.
    """

    database: Database
    session: SqliteSession
    registry: SqliteRegistry
    ledger: SqliteWorkflowLedger
    boundary: SqliteFinalizationBoundary
    reviews: SqliteReviewStore
    reads: SqliteReadRepository

    def close(self) -> None:
        self.session.close()


def open_stores(
    path: str | Path,
    *,
    faults: FaultInjector = NO_FAULTS,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    initialize: bool = True,
) -> PersistentStores:
    """Open (creating and migrating if needed) the database and build the stores on one session."""

    database = Database(path, busy_timeout_ms=busy_timeout_ms)
    if initialize:
        database.initialize()
    session = SqliteSession(database, faults)
    return PersistentStores(
        database=database,
        session=session,
        registry=SqliteRegistry(session),
        ledger=SqliteWorkflowLedger(session),
        boundary=SqliteFinalizationBoundary(session),
        reviews=SqliteReviewStore(session),
        reads=SqliteReadRepository(session),
    )


__all__ = [
    "AFTER_COMMIT",
    "AFTER_REVIEW_DECISION_INSERT",
    "AFTER_REVIEW_STATE_UPDATE",
    "DecisionOutcome",
    "Page",
    "PersistedMetrics",
    "REVIEW_FAULT_POINTS",
    "ReadBusyError",
    "ReadError",
    "ReadStoredDataError",
    "SqliteReadRepository",
    "SqliteReviewStore",
    "StoredReview",
    "StoredWorkflow",
    "AFTER_DEDUP_RESULT",
    "AFTER_INVOICE_REGISTRATION",
    "AFTER_REVIEW_ITEM",
    "AFTER_WORKFLOW_RESULT",
    "BEFORE_COMMIT",
    "BEFORE_INVOICE_REGISTRATION",
    "CommitOutcomeUncertainError",
    "Database",
    "DatabaseBusyError",
    "DatabaseOperationError",
    "FAULT_POINTS",
    "FaultInjector",
    "FinalizationError",
    "InjectedFault",
    "IntegrityReport",
    "IntegrityViolationError",
    "LATEST_SCHEMA_VERSION",
    "MIGRATIONS",
    "NO_FAULTS",
    "NotAnAwreDatabaseError",
    "PersistenceError",
    "PersistentStores",
    "SchemaVersionError",
    "SqliteFinalizationBoundary",
    "SqliteRegistry",
    "SqliteSession",
    "SqliteWorkflowLedger",
    "StoredDataError",
    "TransactionNotStartedError",
    "TransactionRolledBackError",
    "open_stores",
]
