"""Read repository for the HTTP API (REQ-043, REQ-044, ADR-019).

Dedicated, read-only queries over the persisted data. No SQL lives in HTTP handlers. Every row
is loaded through the same strict validation as the ledger and the registry, and the
denormalized columns are cross-checked against the validated JSON, so a tampered or
inconsistent row raises ``StoredDataError`` and is never returned as data.

Ordering is ascending creation order (``rowid``): rows are only ever appended, so a page never
shifts when new rows arrive. ``limit`` and ``offset`` are bound parameters.

Metrics are plain counts of persisted rows read in one consistent snapshot. Nothing that is not
stored (replays, conflicts, failures, provider calls, latencies) is, or can be, reported.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar

from awre.deduplication.models import InvoiceRecord
from awre.persistence.errors import DatabaseBusyError, PersistenceError, StoredDataError
from awre.persistence.migrations import STORED_WORKFLOW_OUTCOMES, read_schema_version
from awre.persistence.reviews import decision_from_row, status_from_row
from awre.persistence.serialization import (
    attach_stored_provenance,
    check_workflow_row,
    invoice_record_from_row,
    provenance_table_present,
    review_item_from_row,
    workflow_result_from_rows,
)
from awre.persistence.unit_of_work import SqliteSession
from awre.reviews import ReviewDecision, ReviewState, ReviewStatus
from awre.workflows.models import ReviewItem, WorkflowResult

T = TypeVar("T")

MAX_PAGE_SIZE = 200
DEFAULT_PAGE_SIZE = 50


class ReadError(Exception):
    """A read failed. Nothing was changed."""


class ReadBusyError(ReadError):
    """The database stayed locked longer than the busy timeout."""


class ReadStoredDataError(ReadError):
    """A stored row is malformed or inconsistent. It is never returned as data."""


@dataclass(frozen=True)
class Page(Generic[T]):
    items: tuple[T, ...]
    total: int
    limit: int
    offset: int

    @property
    def next_offset(self) -> int | None:
        following = self.offset + len(self.items)
        return following if following < self.total else None


@dataclass(frozen=True)
class StoredWorkflow:
    """A stored terminal workflow result with the current state of its review item, if any."""

    result: WorkflowResult
    review: ReviewStatus | None


@dataclass(frozen=True)
class StoredReview:
    item: ReviewItem
    status: ReviewStatus


@dataclass(frozen=True)
class PersistedMetrics:
    """Counts of persisted rows. See the module docstring for what is deliberately absent."""

    schema_version: int
    workflow_executions_total: int
    workflow_executions_by_outcome: dict[str, int]
    invoice_records_total: int
    review_items_total: int
    review_items_by_state: dict[str, int]
    review_decisions_total: int
    open_review_cases: int


def _bound(limit: int, offset: int) -> None:
    if not 1 <= limit <= MAX_PAGE_SIZE:
        raise ValueError(f"limit must be between 1 and {MAX_PAGE_SIZE}")
    if offset < 0:
        raise ValueError("offset must not be negative")


class SqliteReadRepository:
    """Read-only queries on one ``SqliteSession``. Use one session per thread."""

    def __init__(self, session: SqliteSession) -> None:
        self._session = session

    # ------------------------------------------------------------------ helpers

    def _guard(self, error: BaseException) -> ReadError:
        if isinstance(error, DatabaseBusyError):
            return ReadBusyError("the database is busy")
        if isinstance(error, StoredDataError):
            return ReadStoredDataError("stored data failed validation")
        return ReadError(f"{type(error).__name__}: the read failed")

    # ---------------------------------------------------------------- workflows

    def _load_workflows(
        self, rows: Sequence[sqlite3.Row]
    ) -> tuple[StoredWorkflow, ...]:
        if not rows:
            return ()
        ids = [row["workflow_execution_id"] for row in rows]
        id_json = json.dumps(ids)
        event_rows = self._session.execute(
            "SELECT * FROM workflow_events "
            "WHERE workflow_execution_id IN (SELECT value FROM json_each(?)) "
            "ORDER BY workflow_execution_id, sequence",
            (id_json,),
        ).fetchall()
        events_by_id: dict[str, list[sqlite3.Row]] = {}
        for event_row in event_rows:
            events_by_id.setdefault(event_row["workflow_execution_id"], []).append(
                event_row
            )
        review_rows = self._session.execute(
            "SELECT s.* FROM review_states s JOIN review_items i ON i.review_item_id = s.review_item_id "
            "WHERE i.workflow_execution_id IN (SELECT value FROM json_each(?))",
            (id_json,),
        ).fetchall()
        review_by_item = {
            row["review_item_id"]: status_from_row(row) for row in review_rows
        }
        loaded: list[StoredWorkflow] = []
        for row in rows:
            result = workflow_result_from_rows(
                row, events_by_id.get(row["workflow_execution_id"], [])
            )
            check_workflow_row(row, result, result.review_item_id)
            if provenance_table_present(self._session.execute):
                provenance_rows = self._session.execute(
                    "SELECT * FROM extraction_provenance WHERE workflow_execution_id = ? ORDER BY role",
                    (row["workflow_execution_id"],),
                ).fetchall()
                result = attach_stored_provenance(result, provenance_rows)
            review = None
            if result.review_item_id is not None:
                review = review_by_item.get(result.review_item_id)
                if review is None:
                    raise StoredDataError("a stored review item has no review state")
            loaded.append(StoredWorkflow(result=result, review=review))
        return tuple(loaded)

    def list_workflows(
        self, *, limit: int, offset: int, outcome: str | None = None
    ) -> Page[StoredWorkflow]:
        _bound(limit, offset)
        if outcome is not None and outcome not in STORED_WORKFLOW_OUTCOMES:
            raise ValueError("outcome is not a stored workflow outcome")
        try:
            with self._session.read():
                total = int(
                    self._session.execute(
                        "SELECT COUNT(*) FROM workflow_executions WHERE (? IS NULL OR routing_outcome = ?)",
                        (outcome, outcome),
                    ).fetchone()[0]
                )
                rows = self._session.execute(
                    "SELECT * FROM workflow_executions WHERE (? IS NULL OR routing_outcome = ?) "
                    "ORDER BY rowid LIMIT ? OFFSET ?",
                    (outcome, outcome, limit, offset),
                ).fetchall()
                return Page(self._load_workflows(rows), total, limit, offset)
        except (PersistenceError, sqlite3.Error) as error:
            raise self._guard(error) from error

    def get_workflow(self, execution_id: str) -> StoredWorkflow | None:
        try:
            with self._session.read():
                row = self._session.execute(
                    "SELECT * FROM workflow_executions WHERE workflow_execution_id = ?",
                    (execution_id,),
                ).fetchone()
                if row is None:
                    return None
                return self._load_workflows([row])[0]
        except (PersistenceError, sqlite3.Error) as error:
            raise self._guard(error) from error

    # ----------------------------------------------------------------- invoices

    def list_invoices(
        self,
        *,
        limit: int,
        offset: int,
        invoice_id: str | None = None,
        currency: str | None = None,
    ) -> Page[InvoiceRecord]:
        _bound(limit, offset)
        try:
            with self._session.read():
                params = (invoice_id, invoice_id, currency, currency)
                total = int(
                    self._session.execute(
                        "SELECT COUNT(*) FROM invoice_records "
                        "WHERE (? IS NULL OR invoice_id = ?) "
                        "AND (? IS NULL OR currency = ?)",
                        params,
                    ).fetchone()[0]
                )
                rows = self._session.execute(
                    "SELECT * FROM invoice_records "
                    "WHERE (? IS NULL OR invoice_id = ?) "
                    "AND (? IS NULL OR currency = ?) "
                    "ORDER BY rowid LIMIT ? OFFSET ?",
                    (*params, limit, offset),
                ).fetchall()
                return Page(
                    tuple(invoice_record_from_row(row) for row in rows),
                    total,
                    limit,
                    offset,
                )
        except (PersistenceError, sqlite3.Error) as error:
            raise self._guard(error) from error

    # ------------------------------------------------------------------ reviews

    def _load_reviews(self, rows: Sequence[sqlite3.Row]) -> tuple[StoredReview, ...]:
        loaded: list[StoredReview] = []
        for row in rows:
            item = review_item_from_row(row)
            state_row = self._session.execute(
                "SELECT * FROM review_states WHERE review_item_id = ?",
                (item.review_item_id,),
            ).fetchone()
            if state_row is None:
                raise StoredDataError("a stored review item has no review state")
            loaded.append(StoredReview(item=item, status=status_from_row(state_row)))
        return tuple(loaded)

    def list_reviews(
        self,
        *,
        limit: int,
        offset: int,
        state: ReviewState | None = None,
        routing_outcome: str | None = None,
    ) -> Page[StoredReview]:
        _bound(limit, offset)
        state_value = None if state is None else state.value
        try:
            with self._session.read():
                params = (state_value, state_value, routing_outcome, routing_outcome)
                total = int(
                    self._session.execute(
                        "SELECT COUNT(*) FROM review_items i "
                        "JOIN review_states s ON s.review_item_id = i.review_item_id "
                        "WHERE (? IS NULL OR s.state = ?) "
                        "AND (? IS NULL OR i.routing_outcome = ?)",
                        params,
                    ).fetchone()[0]
                )
                rows = self._session.execute(
                    "SELECT i.* FROM review_items i "
                    "JOIN review_states s ON s.review_item_id = i.review_item_id "
                    "WHERE (? IS NULL OR s.state = ?) "
                    "AND (? IS NULL OR i.routing_outcome = ?) "
                    "ORDER BY i.rowid LIMIT ? OFFSET ?",
                    (*params, limit, offset),
                ).fetchall()
                return Page(self._load_reviews(rows), total, limit, offset)
        except (PersistenceError, sqlite3.Error) as error:
            raise self._guard(error) from error

    def get_review(self, review_item_id: str) -> StoredReview | None:
        try:
            with self._session.read():
                row = self._session.execute(
                    "SELECT * FROM review_items WHERE review_item_id = ?",
                    (review_item_id,),
                ).fetchone()
                if row is None:
                    return None
                return self._load_reviews([row])[0]
        except (PersistenceError, sqlite3.Error) as error:
            raise self._guard(error) from error

    def review_decisions(self, review_item_id: str) -> tuple[ReviewDecision, ...]:
        try:
            with self._session.read():
                rows = self._session.execute(
                    "SELECT * FROM review_decisions WHERE review_item_id = ? ORDER BY version",
                    (review_item_id,),
                ).fetchall()
                return tuple(decision_from_row(row) for row in rows)
        except (PersistenceError, sqlite3.Error) as error:
            raise self._guard(error) from error

    # ------------------------------------------------------------------ metrics

    def schema_version(self) -> int:
        try:
            return read_schema_version(self._session.conn)
        except sqlite3.Error as error:
            raise self._guard(error) from error

    def metrics(self) -> PersistedMetrics:
        try:
            with self._session.read():
                execute = self._session.execute
                by_outcome = {name: 0 for name in STORED_WORKFLOW_OUTCOMES}
                for row in execute(
                    "SELECT routing_outcome, COUNT(*) AS n FROM workflow_executions GROUP BY routing_outcome"
                ).fetchall():
                    if row["routing_outcome"] not in by_outcome:
                        raise StoredDataError(
                            "a stored workflow has an unknown routing outcome"
                        )
                    by_outcome[row["routing_outcome"]] = int(row["n"])
                by_state = {state.value: 0 for state in ReviewState}
                for row in execute(
                    "SELECT state, COUNT(*) AS n FROM review_states GROUP BY state"
                ).fetchall():
                    if row["state"] not in by_state:
                        raise StoredDataError("a stored review has an unknown state")
                    by_state[row["state"]] = int(row["n"])
                return PersistedMetrics(
                    schema_version=read_schema_version(self._session.conn),
                    workflow_executions_total=int(
                        execute("SELECT COUNT(*) FROM workflow_executions").fetchone()[
                            0
                        ]
                    ),
                    workflow_executions_by_outcome=by_outcome,
                    invoice_records_total=int(
                        execute("SELECT COUNT(*) FROM invoice_records").fetchone()[0]
                    ),
                    review_items_total=int(
                        execute("SELECT COUNT(*) FROM review_items").fetchone()[0]
                    ),
                    review_items_by_state=by_state,
                    review_decisions_total=int(
                        execute("SELECT COUNT(*) FROM review_decisions").fetchone()[0]
                    ),
                    open_review_cases=sum(
                        count
                        for name, count in by_state.items()
                        if name != ReviewState.CLOSED.value
                    ),
                )
        except (PersistenceError, sqlite3.Error) as error:
            raise self._guard(error) from error


__all__ = [
    "DEFAULT_PAGE_SIZE",
    "MAX_PAGE_SIZE",
    "Page",
    "PersistedMetrics",
    "ReadBusyError",
    "ReadError",
    "ReadStoredDataError",
    "SqliteReadRepository",
    "StoredReview",
    "StoredWorkflow",
]
