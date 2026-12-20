"""SQLite review-state store (REQ-045, REQ-046, ADR-020).

Records review decisions. One decision is one transaction that

1. reads the current state and version,
2. refuses a stale expected version and a transition the table does not allow,
3. appends the decision event, and
4. updates the review state to the next version,

so the state and its history cannot disagree. The transaction is ``BEGIN IMMEDIATE``: the
write lock is taken before the read, so two concurrent decisions are serialized and the
second sees the first one's committed version. The ``UPDATE ... WHERE version = ?`` and the
``UNIQUE (review_item_id, version)`` constraint are further guards behind the check.

The original workflow result, the review item and the invoice record are never written here.
"""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from pydantic import ValidationError

from awre.persistence.errors import DatabaseBusyError, PersistenceError, StoredDataError
from awre.persistence.faults import (
    AFTER_REVIEW_DECISION_INSERT,
    AFTER_REVIEW_STATE_UPDATE,
    InjectedFault,
)
from awre.persistence.unit_of_work import SqliteSession
from awre.reviews import (
    UNAUTHENTICATED_ACTOR,
    ReviewDecision,
    ReviewDisposition,
    ReviewError,
    ReviewNotFoundError,
    ReviewState,
    ReviewStatus,
    ReviewStorageError,
    ReviewStoreBusyError,
    StaleReviewVersionError,
    format_timestamp,
    plan_decision,
    validate_note,
)

_INSERT_DECISION = (
    "INSERT INTO review_decisions (decision_id, review_item_id, version, disposition, previous_state, "
    "new_state, reviewer_note, decided_at, actor, financial_approval, payment_action) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0)"
)


def status_from_row(row: sqlite3.Row) -> ReviewStatus:
    try:
        return ReviewStatus(
            review_item_id=row["review_item_id"],
            state=ReviewState(row["state"]),
            version=row["version"],
            updated_at=row["updated_at"],
        )
    except (ValidationError, ValueError, TypeError) as error:
        raise StoredDataError(
            "a stored review state failed validation when loaded"
        ) from error


def decision_from_row(row: sqlite3.Row) -> ReviewDecision:
    try:
        if row["financial_approval"] != 0 or row["payment_action"] != 0:
            raise StoredDataError(
                "a stored review decision carries an approval or payment flag"
            )
        return ReviewDecision(
            decision_id=row["decision_id"],
            review_item_id=row["review_item_id"],
            version=row["version"],
            disposition=ReviewDisposition(row["disposition"]),
            previous_state=ReviewState(row["previous_state"]),
            new_state=ReviewState(row["new_state"]),
            reviewer_note=row["reviewer_note"],
            decided_at=row["decided_at"],
            actor=row["actor"],
        )
    except StoredDataError:
        raise
    except (ValidationError, ValueError, TypeError) as error:
        raise StoredDataError(
            "a stored review decision failed validation when loaded"
        ) from error


@dataclass(frozen=True)
class DecisionOutcome:
    decision: ReviewDecision
    status: ReviewStatus


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SqliteReviewStore:
    """Review decisions on one ``SqliteSession``. Use one session per thread."""

    def __init__(
        self,
        session: SqliteSession,
        *,
        clock: Callable[[], datetime] = _utc_now,
        id_factory: Callable[[], str] = lambda: uuid.uuid4().hex,
    ) -> None:
        self._session = session
        self._clock = clock
        self._id_factory = id_factory

    def get_status(self, review_item_id: str) -> ReviewStatus | None:
        try:
            row = self._session.execute(
                "SELECT * FROM review_states WHERE review_item_id = ?",
                (review_item_id,),
            ).fetchone()
            return None if row is None else status_from_row(row)
        except (PersistenceError, sqlite3.Error) as error:
            raise _translate(error) from error

    def decisions(self, review_item_id: str) -> tuple[ReviewDecision, ...]:
        try:
            rows = self._session.execute(
                "SELECT * FROM review_decisions WHERE review_item_id = ? ORDER BY version",
                (review_item_id,),
            ).fetchall()
            return tuple(decision_from_row(row) for row in rows)
        except (PersistenceError, sqlite3.Error) as error:
            raise _translate(error) from error

    def decide(
        self,
        review_item_id: str,
        disposition: ReviewDisposition,
        note: str | None,
        expected_version: int,
    ) -> DecisionOutcome:
        """Record one decision atomically, or raise a ``ReviewError`` and record nothing."""

        checked_note = validate_note(note)
        try:
            with self._session.write():
                row = self._session.execute(
                    "SELECT * FROM review_states WHERE review_item_id = ?",
                    (review_item_id,),
                ).fetchone()
                if row is None:
                    exists = self._session.execute(
                        "SELECT 1 FROM review_items WHERE review_item_id = ?",
                        (review_item_id,),
                    ).fetchone()
                    if exists is None:
                        raise ReviewNotFoundError("no review item has this identity")
                    raise StoredDataError("a review item has no review state")
                current = status_from_row(row)
                plan = plan_decision(
                    current.state, current.version, disposition, expected_version
                )

                decided_at = format_timestamp(self._clock())
                decision = ReviewDecision(
                    decision_id=self._id_factory(),
                    review_item_id=review_item_id,
                    version=plan.new_version,
                    disposition=disposition,
                    previous_state=current.state,
                    new_state=plan.new_state,
                    reviewer_note=checked_note,
                    decided_at=decided_at,
                    actor=UNAUTHENTICATED_ACTOR,
                )
                self._session.execute(
                    _INSERT_DECISION,
                    (
                        decision.decision_id,
                        review_item_id,
                        decision.version,
                        disposition.value,
                        current.state.value,
                        plan.new_state.value,
                        checked_note,
                        decided_at,
                        UNAUTHENTICATED_ACTOR,
                    ),
                )
                self._session.faults.hit(AFTER_REVIEW_DECISION_INSERT)
                updated = self._session.execute(
                    "UPDATE review_states SET state = ?, version = ?, updated_at = ? "
                    "WHERE review_item_id = ? AND version = ?",
                    (
                        plan.new_state.value,
                        plan.new_version,
                        decided_at,
                        review_item_id,
                        current.version,
                    ),
                )
                if updated.rowcount != 1:
                    raise StaleReviewVersionError(
                        expected_version, current.version, current.state
                    )
                self._session.faults.hit(AFTER_REVIEW_STATE_UPDATE)
                status = ReviewStatus(
                    review_item_id=review_item_id,
                    state=plan.new_state,
                    version=plan.new_version,
                    updated_at=decided_at,
                )
            return DecisionOutcome(decision=decision, status=status)
        except ReviewError:
            raise
        except (PersistenceError, sqlite3.Error, InjectedFault) as error:
            raise _translate(error) from error


def _translate(error: BaseException) -> ReviewError:
    if isinstance(error, DatabaseBusyError):
        return ReviewStoreBusyError("the review database is busy")
    return ReviewStorageError(f"{type(error).__name__}: the review store failed")


__all__ = [
    "DecisionOutcome",
    "SqliteReviewStore",
    "decision_from_row",
    "status_from_row",
]
