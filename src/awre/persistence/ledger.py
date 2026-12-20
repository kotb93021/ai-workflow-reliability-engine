"""SQLite-backed workflow ledger (REQ-028, REQ-029, REQ-030, ADR-017).

Implements the existing ``WorkflowLedger`` interface with the semantics of
``InMemoryWorkflowLedger``: the terminal result and its review item are stored together,
first writer wins, and an existing key returns the stored entry with ``created=False``.
Entries are loaded with full validation and every denormalized column is cross-checked
against the validated result, so tampered or corrupt rows raise ``LedgerError`` instead of
being trusted.

Rows written by one ``commit``: one ``workflow_executions`` row, its ``workflow_events``
rows, and at most one ``review_items`` row. Inside the finalization transaction on the same
session ``commit`` is a savepoint and shares that transaction with the registry writes.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from awre.deduplication.models import TERMINAL_CLASSIFICATIONS
from awre.persistence.errors import (
    IntegrityViolationError,
    PersistenceError,
    StoredDataError,
)
from awre.persistence.faults import (
    AFTER_REVIEW_ITEM,
    AFTER_WORKFLOW_RESULT,
    InjectedFault,
)
from awre.persistence.serialization import (
    attach_stored_provenance,
    event_to_row,
    ledger_entry_from_row,
    provenance_table_present,
    provenance_to_row,
    review_item_from_row,
    review_item_to_row,
    workflow_execution_to_row,
)
from awre.persistence.unit_of_work import SqliteSession
from awre.workflows.ledger import (
    CommitOutcome,
    LedgerEntry,
    LedgerError,
    WorkflowLedger,
)
from awre.workflows.models import ReviewItem
from awre.workflows.states import STORED_TERMINAL_OUTCOMES

_INSERT_EXECUTION = (
    "INSERT INTO workflow_executions (workflow_execution_id, idempotency_key, request_fingerprint, "
    "routing_outcome, final_state, workflow_policy_version, business_policy_version, "
    "dedup_policy_version, contract_sha256, invoice_sha256, contract_document_id, invoice_document_id, "
    "deduplication_execution_id, review_item_id, retry_eligible, requires_intervention, duration_ms, "
    "financial_approval, payment_action, result_json) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_INSERT_EVENT = (
    "INSERT INTO workflow_events (workflow_execution_id, sequence, stage, subject, previous_state, "
    "next_state, outcome, reason_codes_json, related_execution_id, elapsed_ms) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_INSERT_REVIEW = (
    "INSERT INTO review_items (review_item_id, workflow_execution_id, routing_outcome, "
    "exception_category, duplicate_classification, existing_record_id, recommendation_only, "
    "financial_approval, payment_action, item_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_INSERT_PROVENANCE = (
    "INSERT INTO extraction_provenance (workflow_execution_id, role, record_status, document_id, "
    "content_sha256, extraction_execution_id, provider_name, execution_mode, simulated, "
    "configured_model, response_model, prompt_version, token_usage_status, prompt_tokens, "
    "output_tokens, total_tokens, extraction_outcome, successful_live_execution) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


class LedgerBusyError(LedgerError):
    """The database stayed locked longer than the busy timeout."""


@contextmanager
def _ledger_errors() -> Iterator[None]:
    try:
        yield
    except LedgerError:
        raise
    except PersistenceError as error:
        if type(error).__name__ == "DatabaseBusyError":
            raise LedgerBusyError("the ledger database is busy") from error
        raise LedgerError(f"{type(error).__name__}: {error}") from error
    except (sqlite3.Error, InjectedFault) as error:
        raise LedgerError(f"{type(error).__name__}: {error}") from error


class SqliteWorkflowLedger(WorkflowLedger):
    """Durable ledger on one ``SqliteSession``. Use one session per thread."""

    def __init__(self, session: SqliteSession) -> None:
        self._session = session

    # ------------------------------------------------------------------- reads

    def get(self, idempotency_key: str) -> LedgerEntry | None:
        with _ledger_errors():
            return self._load(idempotency_key)

    def _load(self, idempotency_key: str) -> LedgerEntry | None:
        row = self._session.execute(
            "SELECT * FROM workflow_executions WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        if row is None:
            return None
        events = self._session.execute(
            "SELECT * FROM workflow_events WHERE workflow_execution_id = ? ORDER BY sequence",
            (row["workflow_execution_id"],),
        ).fetchall()
        review = self._session.execute(
            "SELECT review_item_id FROM review_items WHERE workflow_execution_id = ?",
            (row["workflow_execution_id"],),
        ).fetchone()
        try:
            entry = ledger_entry_from_row(
                row, events, None if review is None else review["review_item_id"]
            )
            return self._with_provenance(entry)
        except StoredDataError as error:
            raise LedgerError(f"stored workflow data rejected: {error}") from error

    def _with_provenance(self, entry: LedgerEntry) -> LedgerEntry:
        if not provenance_table_present(self._session.execute):
            return entry
        rows = self._session.execute(
            "SELECT * FROM extraction_provenance WHERE workflow_execution_id = ? ORDER BY role",
            (entry.result.workflow_execution_id,),
        ).fetchall()
        result = attach_stored_provenance(entry.result, rows)
        if result is entry.result:
            return entry
        return entry.model_copy(update={"result": result})

    def review_item_count(self) -> int:
        with _ledger_errors():
            return int(
                self._session.execute("SELECT COUNT(*) FROM review_items").fetchone()[0]
            )

    def review_items(self) -> tuple[ReviewItem, ...]:
        with _ledger_errors():
            rows = self._session.execute(
                "SELECT * FROM review_items ORDER BY rowid"
            ).fetchall()
            try:
                return tuple(review_item_from_row(row) for row in rows)
            except StoredDataError as error:
                raise LedgerError(f"stored review item rejected: {error}") from error

    def entry_count(self) -> int:
        with _ledger_errors():
            return int(
                self._session.execute(
                    "SELECT COUNT(*) FROM workflow_executions"
                ).fetchone()[0]
            )

    # ------------------------------------------------------------------ commit

    def commit(
        self, entry: LedgerEntry, review_item: ReviewItem | None
    ) -> CommitOutcome:
        result = entry.result
        if result.routing_outcome not in STORED_TERMINAL_OUTCOMES:
            raise LedgerError(
                "only stored terminal outcomes can be committed to the ledger"
            )
        if (
            entry.idempotency_key != result.idempotency_key
            or entry.request_fingerprint != result.request_fingerprint
        ):
            raise LedgerError("the ledger entry disagrees with its result")
        if (review_item is None) != (result.review_item_id is None) or (
            review_item is not None
            and (
                review_item.review_item_id != result.review_item_id
                or review_item.workflow_execution_id != result.workflow_execution_id
            )
        ):
            raise LedgerError("the review item does not match the workflow result")
        report = result.deduplication_report
        dedup_id = (
            result.deduplication_execution_id
            if report is not None and report.classification in TERMINAL_CLASSIFICATIONS
            else None
        )
        with _ledger_errors():
            try:
                with self._session.write():
                    existing = self._load(entry.idempotency_key)
                    if existing is not None:
                        return CommitOutcome(entry=existing, created=False)
                    self._session.execute(
                        _INSERT_EXECUTION, workflow_execution_to_row(result, dedup_id)
                    )
                    for event in result.events:
                        self._session.execute(
                            _INSERT_EVENT,
                            event_to_row(result.workflow_execution_id, event),
                        )
                    self._session.faults.hit(AFTER_WORKFLOW_RESULT)
                    if review_item is not None:
                        self._session.execute(
                            _INSERT_REVIEW, review_item_to_row(review_item)
                        )
                    self._session.faults.hit(AFTER_REVIEW_ITEM)
                    # Version 1 databases used by migration fixtures have no provenance table.
                    # A current database always has it; the insert shares this transaction.
                    if provenance_table_present(self._session.execute):
                        self._session.execute(
                            _INSERT_PROVENANCE,
                            provenance_to_row(
                                result.workflow_execution_id,
                                "contract",
                                result.contract_provenance,
                            ),
                        )
                        self._session.execute(
                            _INSERT_PROVENANCE,
                            provenance_to_row(
                                result.workflow_execution_id,
                                "invoice",
                                result.invoice_provenance,
                            ),
                        )
                    return CommitOutcome(entry=entry, created=True)
            except IntegrityViolationError as error:
                # Another writer stored this key first (or a constraint rejected the data).
                existing = self._load(entry.idempotency_key)
                if existing is not None:
                    return CommitOutcome(entry=existing, created=False)
                raise LedgerError(
                    f"the database rejected the workflow result: {error}"
                ) from error
