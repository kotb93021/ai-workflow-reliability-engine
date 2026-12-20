"""Storage-neutral finalization boundary (REQ-031, REQ-032, ADR-018).

The in-memory registry and ledger commit independently, so a failure between them can
leave a registered invoice without a stored workflow result (ADR-016). A finalization
boundary lets stores that can share one transaction commit everything the workflow
decided, or nothing.

The workflow performs ingestion, provider calls and business validation **before**
entering the boundary, so no network call happens inside it. Inside it the workflow
rechecks the idempotency key, classifies the invoice (registering it if new), routes,
and commits the ledger entry. A clean exit commits. ``rollback()`` makes a clean exit
roll back instead. An exception rolls back and propagates.

Commit-time failures are reported with two distinct errors so a caller never has to guess:

* ``TransactionNotStartedError``: the transaction could not be opened; nothing was written.
* ``TransactionRolledBackError``: the transaction did not commit, and nothing persisted.
* ``CommitOutcomeUncertainError``: the caller cannot tell whether the commit happened.
  Retrying with the same idempotency key discovers a committed result, if any.

This module contains no SQL and no storage dependency.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from contextlib import AbstractContextManager


class FinalizationError(Exception):
    """Base class for failures of the finalization transaction itself."""


class TransactionRolledBackError(FinalizationError):
    """The transaction did not commit and is known to be rolled back."""


class TransactionNotStartedError(FinalizationError):
    """The transaction could not be opened (for example the write lock stayed busy).

    Nothing was written. Retrying with the same idempotency key is safe.
    """


class CommitOutcomeUncertainError(FinalizationError):
    """The caller cannot know whether the transaction committed."""


class FinalizationTransaction(ABC):
    @abstractmethod
    def rollback(self) -> None:
        """Roll back at the end of the block instead of committing. Idempotent."""

    @property
    @abstractmethod
    def active(self) -> bool:
        """True while the transaction is open."""


class FinalizationBoundary(ABC):
    @abstractmethod
    def transaction(self) -> AbstractContextManager[FinalizationTransaction]:
        """Open the finalization transaction. Not reentrant."""

    @property
    @abstractmethod
    def in_transaction(self) -> bool:
        """True while a finalization transaction is open on this boundary."""
