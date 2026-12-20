"""Workflow execution ledger interface and in-memory implementation (REQ-024).

The ledger stores the terminal workflow result under the workflow idempotency
key, together with the review item that result created, in one lock-protected
operation. First writer wins. It is a store separate from the invoice registry:
there is no atomic transaction across the two. Single process, in memory, not
persistent, not distributed.
"""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from awre.schemas.types import NonEmptyStr, Sha256Hex
from awre.workflows.models import ReviewItem, WorkflowResult


class LedgerError(Exception):
    """Base class for ledger failures. The workflow maps it to a retryable failure."""


class LedgerEntry(BaseModel):
    """One stored terminal workflow result and the fingerprint of the request that produced it."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    idempotency_key: NonEmptyStr
    request_fingerprint: Sha256Hex
    result: WorkflowResult


@dataclass(frozen=True)
class CommitOutcome:
    """``created`` is False when the key already held an entry; ``entry`` is the stored one."""

    entry: LedgerEntry
    created: bool


class WorkflowLedger(ABC):
    """Interface for the workflow execution ledger and its review items."""

    @abstractmethod
    def get(self, idempotency_key: str) -> LedgerEntry | None:
        """Return the stored entry for the key, or None."""

    @abstractmethod
    def commit(
        self, entry: LedgerEntry, review_item: ReviewItem | None
    ) -> CommitOutcome:
        """Store the entry and its review item together unless the key already holds an entry.

        If the key already holds an entry, nothing is stored and that entry is returned
        with ``created=False``. Raises ``LedgerError`` on a store failure, in which case
        nothing was stored.
        """

    @abstractmethod
    def review_item_count(self) -> int: ...

    @abstractmethod
    def review_items(self) -> tuple[ReviewItem, ...]: ...

    @abstractmethod
    def entry_count(self) -> int: ...


class InMemoryWorkflowLedger(WorkflowLedger):
    """Process-local ledger guarded by a single lock."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[str, LedgerEntry] = {}
        self._review_items: list[ReviewItem] = []

    def get(self, idempotency_key: str) -> LedgerEntry | None:
        with self._lock:
            return self._entries.get(idempotency_key)

    def commit(
        self, entry: LedgerEntry, review_item: ReviewItem | None
    ) -> CommitOutcome:
        with self._lock:
            existing = self._entries.get(entry.idempotency_key)
            if existing is not None:
                return CommitOutcome(entry=existing, created=False)
            self._entries[entry.idempotency_key] = entry
            if review_item is not None:
                self._review_items.append(review_item)
            return CommitOutcome(entry=entry, created=True)

    def review_item_count(self) -> int:
        with self._lock:
            return len(self._review_items)

    def review_items(self) -> tuple[ReviewItem, ...]:
        with self._lock:
            return tuple(self._review_items)

    def entry_count(self) -> int:
        with self._lock:
            return len(self._entries)
