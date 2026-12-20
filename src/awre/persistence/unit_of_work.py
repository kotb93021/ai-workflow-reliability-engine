"""One connection, one transaction boundary (REQ-031, REQ-032, ADR-018).

``SqliteSession`` owns a single connection. The registry, the ledger and the finalization
boundary built on the same session share that connection, which is what makes one SQLite
transaction cover invoice registration, the deduplication result, the workflow result, its
events and the review item. Two independent stores with their own commits would not be
atomic.

Write nesting:

* With no write transaction open, ``write()`` starts ``BEGIN IMMEDIATE`` (the write lock
  is taken up front, so a recheck inside the transaction sees the latest committed state
  and cannot be invalidated by another writer) and commits on a clean exit.
* With a write transaction open (the finalization transaction), ``write()`` opens a
  ``SAVEPOINT``. A failing store call rolls back to its savepoint. Only the finalization
  boundary decides whether everything commits.

Savepoint names come from an internal counter, never from input.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

from awre.persistence.database import Database, translate_sqlite_error
from awre.persistence.errors import (
    CommitOutcomeUncertainError,
    DatabaseOperationError,
    FinalizationError,
    PersistenceError,
    TransactionNotStartedError,
    TransactionRolledBackError,
)
from awre.persistence.faults import (
    AFTER_COMMIT,
    BEFORE_COMMIT,
    NO_FAULTS,
    FaultInjector,
    InjectedFault,
)
from awre.workflows.finalization import FinalizationBoundary, FinalizationTransaction


class SqliteSession:
    """A connection plus the state of its write transaction. Single thread only."""

    def __init__(self, database: Database, faults: FaultInjector = NO_FAULTS) -> None:
        self.database = database
        self.faults = faults
        self.conn: sqlite3.Connection = database.connect()
        self._depth = 0
        self._savepoints = 0
        self._closed = False

    # ------------------------------------------------------------------ state

    @property
    def in_write_transaction(self) -> bool:
        return self._depth > 0

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        finally:
            self.conn.close()

    # -------------------------------------------------------------- primitives

    def execute(self, sql: str, parameters: tuple[object, ...] = ()) -> sqlite3.Cursor:
        """Run parameterized SQL. ``sql`` is constant text; values go in ``parameters``."""

        try:
            return self.conn.execute(sql, parameters)
        except sqlite3.Error as error:
            raise translate_sqlite_error(error) from error

    def begin(self) -> None:
        self.execute("BEGIN IMMEDIATE")
        self._depth = 1

    def commit(self) -> None:
        self.execute("COMMIT")
        self._depth = 0

    def rollback(self) -> None:
        """Roll back and leave no transaction open. Raises if that cannot be confirmed."""

        self._depth = 0
        try:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
        except sqlite3.Error as error:
            raise translate_sqlite_error(error) from error

    # -------------------------------------------------------------------- read

    @contextmanager
    def read(self) -> Iterator[None]:
        """One consistent read snapshot for several queries (a deferred read transaction).

        Under WAL a reader sees the database as of its first read and never blocks, or is
        blocked by, the writer. Inside a write transaction, or inside another read, this does
        nothing: the surrounding transaction already provides the snapshot.
        """

        if self._depth > 0 or self.conn.in_transaction:
            yield
            return
        self.execute("BEGIN")
        try:
            yield
        finally:
            try:
                if self.conn.in_transaction:
                    self.conn.execute("ROLLBACK")
            except sqlite3.Error as error:
                raise translate_sqlite_error(error) from error

    # ------------------------------------------------------------------- write

    @contextmanager
    def write(self) -> Iterator[None]:
        """A write transaction (top level) or a savepoint (nested in the finalization transaction)."""

        if self._depth > 0:
            self._savepoints += 1
            name = f"awre_sp_{self._savepoints}"
            self.execute(f"SAVEPOINT {name}")
            self._depth += 1
            try:
                yield
            except BaseException:
                self._depth -= 1
                self.execute(f"ROLLBACK TO {name}")
                self.execute(f"RELEASE {name}")
                raise
            self._depth -= 1
            self.execute(f"RELEASE {name}")
            return

        self.begin()
        try:
            yield
        except BaseException:
            self.rollback()
            raise
        try:
            self.commit()
        except PersistenceError:
            self.rollback()
            raise


class _Transaction(FinalizationTransaction):
    def __init__(self) -> None:
        self._rollback_requested = False
        self._active = True

    def rollback(self) -> None:
        self._rollback_requested = True

    @property
    def active(self) -> bool:
        return self._active

    @property
    def rollback_requested(self) -> bool:
        return self._rollback_requested

    def close(self) -> None:
        self._active = False


class _FinalizationContext:
    def __init__(self, session: SqliteSession) -> None:
        self._session = session
        self._tx = _Transaction()

    def __enter__(self) -> FinalizationTransaction:
        if self._session.in_write_transaction:
            raise FinalizationError("the finalization transaction is not reentrant")
        try:
            self._session.begin()
        except PersistenceError as error:
            self._tx.close()
            raise TransactionNotStartedError(
                f"the write transaction could not be started: {error}"
            ) from error
        return self._tx

    def __exit__(
        self, exc_type: object, exc: object, traceback: object
    ) -> Literal[False]:
        session = self._session
        try:
            if exc_type is not None or self._tx.rollback_requested:
                session.rollback()
                return False
            try:
                session.faults.hit(BEFORE_COMMIT)
            except InjectedFault as fault:
                session.rollback()
                raise TransactionRolledBackError(
                    f"rolled back before commit: {fault}"
                ) from fault
            try:
                session.commit()
            except PersistenceError as error:
                try:
                    session.rollback()
                except PersistenceError as rollback_error:
                    raise CommitOutcomeUncertainError(
                        "the commit failed and the rollback could not be confirmed"
                    ) from rollback_error
                raise TransactionRolledBackError(
                    f"the commit failed and was rolled back: {error}"
                ) from error
            try:
                session.faults.hit(AFTER_COMMIT)
            except InjectedFault as fault:
                raise CommitOutcomeUncertainError(
                    f"the response was lost after the commit: {fault}"
                ) from fault
            return False
        finally:
            self._tx.close()


class SqliteFinalizationBoundary(FinalizationBoundary):
    """The atomic finalization transaction over one ``SqliteSession``."""

    def __init__(self, session: SqliteSession) -> None:
        self._session = session

    def transaction(self) -> _FinalizationContext:
        return _FinalizationContext(self._session)

    @property
    def in_transaction(self) -> bool:
        return self._session.in_write_transaction


__all__ = [
    "DatabaseOperationError",
    "SqliteFinalizationBoundary",
    "SqliteSession",
]
