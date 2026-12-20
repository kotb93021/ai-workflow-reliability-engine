"""Registry interface and in-memory implementation (REQ-020, REQ-021, ADR-014).

The interface is storage-neutral. The only implementation here keeps data in
process memory: nothing survives a restart and nothing is shared between
processes or machines. A transaction groups the idempotency-key lookup, the
classification reads, the registration, and the result storage. The in-memory
implementation serializes transactions with a lock and applies the staged
writes only when the transaction exits cleanly, so a failure leaves no partial
state.
"""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from contextlib import AbstractContextManager
from types import TracebackType

from awre.deduplication.models import InvoiceRecord, StoredExecution


class RegistryError(Exception):
    """Base class for registry failures. The service maps it to DEDUPLICATION_FAILED."""


class RecordExistsError(RegistryError):
    """A record with the same business identity or content hash already exists."""


class IdempotencyKeyExistsError(RegistryError):
    """A result is already stored under this idempotency key."""


class RegistryTransaction(ABC):
    @abstractmethod
    def get_execution(self, idempotency_key: str) -> StoredExecution | None: ...

    @abstractmethod
    def find_record_by_content_hash(
        self, content_sha256: str
    ) -> InvoiceRecord | None: ...

    @abstractmethod
    def find_record_by_identity(self, identity_digest: str) -> InvoiceRecord | None: ...

    @abstractmethod
    def add_record(self, record: InvoiceRecord) -> None:
        """Register a new record. Must raise ``RecordExistsError`` rather than overwrite."""

    @abstractmethod
    def store_execution(self, execution: StoredExecution) -> None:
        """Store a terminal result. Must raise ``IdempotencyKeyExistsError`` rather than overwrite."""

    @abstractmethod
    def record_count(self) -> int:
        """Number of records, including records staged in this transaction."""


class DeduplicationRegistry(ABC):
    @abstractmethod
    def transaction(self) -> AbstractContextManager[RegistryTransaction]:
        """Open an atomic transaction. Writes apply only if the block exits without an exception."""

    @abstractmethod
    def record_count(self) -> int: ...


class _InMemoryTransaction(RegistryTransaction):
    def __init__(self, registry: InMemoryRegistry) -> None:
        self._registry = registry
        self._staged_records: list[InvoiceRecord] = []
        self._staged_executions: list[StoredExecution] = []

    def get_execution(self, idempotency_key: str) -> StoredExecution | None:
        for staged in self._staged_executions:
            if staged.idempotency_key == idempotency_key:
                return staged
        return self._registry._executions.get(idempotency_key)

    def find_record_by_content_hash(self, content_sha256: str) -> InvoiceRecord | None:
        for staged in self._staged_records:
            if staged.content_sha256 == content_sha256:
                return staged
        return self._registry._by_hash.get(content_sha256)

    def find_record_by_identity(self, identity_digest: str) -> InvoiceRecord | None:
        for staged in self._staged_records:
            if staged.identity.digest == identity_digest:
                return staged
        return self._registry._by_identity.get(identity_digest)

    def add_record(self, record: InvoiceRecord) -> None:
        if (
            self.find_record_by_identity(record.identity.digest) is not None
            or self.find_record_by_content_hash(record.content_sha256) is not None
        ):
            raise RecordExistsError(
                "a record with this business identity or content hash already exists"
            )
        self._staged_records.append(record)

    def store_execution(self, execution: StoredExecution) -> None:
        if self.get_execution(execution.idempotency_key) is not None:
            raise IdempotencyKeyExistsError(
                "a result is already stored under this idempotency key"
            )
        self._staged_executions.append(execution)

    def record_count(self) -> int:
        return len(self._registry._by_identity) + len(self._staged_records)

    def _commit(self) -> None:
        for record in self._staged_records:
            self._registry._by_identity[record.identity.digest] = record
            self._registry._by_hash[record.content_sha256] = record
        for execution in self._staged_executions:
            self._registry._executions[execution.idempotency_key] = execution


class _TransactionContext(AbstractContextManager[RegistryTransaction]):
    def __init__(self, registry: InMemoryRegistry) -> None:
        self._registry = registry
        self._transaction: _InMemoryTransaction | None = None

    def __enter__(self) -> RegistryTransaction:
        self._registry._lock.acquire()
        self._transaction = _InMemoryTransaction(self._registry)
        return self._transaction

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        try:
            if exc_type is None and self._transaction is not None:
                self._transaction._commit()
        finally:
            self._transaction = None
            self._registry._lock.release()


class InMemoryRegistry(DeduplicationRegistry):
    """Process-local registry. Not persistent, not distributed."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_identity: dict[str, InvoiceRecord] = {}
        self._by_hash: dict[str, InvoiceRecord] = {}
        self._executions: dict[str, StoredExecution] = {}

    def transaction(self) -> AbstractContextManager[RegistryTransaction]:
        return _TransactionContext(self)

    def record_count(self) -> int:
        with self._lock:
            return len(self._by_identity)
