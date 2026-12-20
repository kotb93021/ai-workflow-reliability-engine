"""SQLite-backed deduplication registry (REQ-026, REQ-027, ADR-017).

Implements the existing ``DeduplicationRegistry`` interface with the semantics of
``InMemoryRegistry``: records are immutable and never overwritten, a duplicate identity or
content hash raises ``RecordExistsError``, a second result under one key raises
``IdempotencyKeyExistsError``, and any storage failure is a ``RegistryError`` that the
deduplication service maps to ``DEDUPLICATION_FAILED``.

Uniqueness is enforced by the database itself (UNIQUE constraints), in addition to the
checks the service makes, so a faulty caller still cannot create two records for one
identity.

Standalone, ``transaction()`` is one ``BEGIN IMMEDIATE`` transaction. Inside the
finalization transaction on the same session it is a savepoint.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from types import TracebackType

from awre.deduplication.models import InvoiceRecord, StoredExecution
from awre.deduplication.registry import (
    DeduplicationRegistry,
    IdempotencyKeyExistsError,
    RecordExistsError,
    RegistryError,
    RegistryTransaction,
)
from awre.persistence.errors import (
    DatabaseBusyError,
    IntegrityViolationError,
    PersistenceError,
    StoredDataError,
)
from awre.persistence.faults import (
    AFTER_DEDUP_RESULT,
    AFTER_INVOICE_REGISTRATION,
    BEFORE_INVOICE_REGISTRATION,
    InjectedFault,
)
from awre.persistence.serialization import (
    invoice_record_from_row,
    invoice_record_to_row,
    stored_execution_from_row,
    stored_execution_to_row,
)
from awre.persistence.unit_of_work import SqliteSession


class PersistentRegistryError(RegistryError):
    """A storage failure in the SQLite registry."""


class RegistryBusyError(PersistentRegistryError):
    """The database stayed locked longer than the busy timeout."""


class RegistryStoredDataError(PersistentRegistryError):
    """Stored registry data is malformed or inconsistent."""


@contextmanager
def _registry_errors() -> Iterator[None]:
    try:
        yield
    except RegistryError:
        raise
    except DatabaseBusyError as error:
        raise RegistryBusyError("the registry database is busy") from error
    except StoredDataError as error:
        raise RegistryStoredDataError(str(error)) from error
    except (PersistenceError, sqlite3.Error, InjectedFault) as error:
        raise PersistentRegistryError(f"{type(error).__name__}: {error}") from error


def _is_unique(error: BaseException) -> bool:
    return isinstance(error, IntegrityViolationError) and str(error).startswith(
        "UNIQUE constraint failed"
    )


_INSERT_RECORD = (
    "INSERT INTO invoice_records (record_id, content_sha256, identity_digest, document_id, vendor_key, "
    "invoice_key, vendor_name, invoice_id, contract_reference, currency, total_amount, invoice_date, "
    "verification_run_id, registered_by_execution_id, registered_with_idempotency_key, evidence_json) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_INSERT_EXECUTION = (
    "INSERT INTO deduplication_executions (execution_id, idempotency_key, request_fingerprint, "
    "policy_version, classification, document_id, content_sha256, registered_record_id, "
    "existing_record_id, report_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


class _SqliteTransaction(RegistryTransaction):
    def __init__(self, session: SqliteSession) -> None:
        self._session = session

    def get_execution(self, idempotency_key: str) -> StoredExecution | None:
        with _registry_errors():
            row = self._session.execute(
                "SELECT * FROM deduplication_executions WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            return None if row is None else stored_execution_from_row(row)

    def find_record_by_content_hash(self, content_sha256: str) -> InvoiceRecord | None:
        with _registry_errors():
            row = self._session.execute(
                "SELECT * FROM invoice_records WHERE content_sha256 = ?",
                (content_sha256,),
            ).fetchone()
            return None if row is None else invoice_record_from_row(row)

    def find_record_by_identity(self, identity_digest: str) -> InvoiceRecord | None:
        with _registry_errors():
            row = self._session.execute(
                "SELECT * FROM invoice_records WHERE identity_digest = ?",
                (identity_digest,),
            ).fetchone()
            return None if row is None else invoice_record_from_row(row)

    def add_record(self, record: InvoiceRecord) -> None:
        with _registry_errors():
            self._session.faults.hit(BEFORE_INVOICE_REGISTRATION)
            try:
                self._session.execute(_INSERT_RECORD, invoice_record_to_row(record))
            except IntegrityViolationError as error:
                if _is_unique(error):
                    raise RecordExistsError(
                        "a record with this business identity or content hash already exists"
                    ) from error
                raise
            self._session.faults.hit(AFTER_INVOICE_REGISTRATION)

    def store_execution(self, execution: StoredExecution) -> None:
        with _registry_errors():
            try:
                self._session.execute(
                    _INSERT_EXECUTION, stored_execution_to_row(execution)
                )
            except IntegrityViolationError as error:
                if _is_unique(error):
                    raise IdempotencyKeyExistsError(
                        "a result is already stored under this idempotency key"
                    ) from error
                raise
            self._session.faults.hit(AFTER_DEDUP_RESULT)

    def record_count(self) -> int:
        with _registry_errors():
            return int(
                self._session.execute(
                    "SELECT COUNT(*) FROM invoice_records"
                ).fetchone()[0]
            )


class _TransactionContext(AbstractContextManager[RegistryTransaction]):
    def __init__(self, session: SqliteSession) -> None:
        self._session = session
        self._write: AbstractContextManager[None] | None = None

    def __enter__(self) -> RegistryTransaction:
        with _registry_errors():
            self._write = self._session.write()
            self._write.__enter__()
        return _SqliteTransaction(self._session)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool | None:
        assert self._write is not None
        write, self._write = self._write, None
        if exc_type is not None:
            # Roll back and let the original exception propagate unchanged.
            with _registry_errors():
                write.__exit__(exc_type, exc, traceback)
            return None
        with _registry_errors():
            write.__exit__(None, None, None)
        return None


class SqliteRegistry(DeduplicationRegistry):
    """Durable registry on one ``SqliteSession``. Use one session per thread."""

    def __init__(self, session: SqliteSession) -> None:
        self._session = session

    def transaction(self) -> AbstractContextManager[RegistryTransaction]:
        return _TransactionContext(self._session)

    def record_count(self) -> int:
        return _SqliteTransaction(self._session).record_count()
