"""Serialization between the domain models and database rows (REQ-029, REQ-034, ADR-017).

Formats:

* Models are stored as Pydantic JSON of the existing strict, frozen models. ``Decimal`` is
  a JSON string (``"1250.00"``), never a number, so no binary floating point is involved.
  Enums are their string values. Tuples are JSON arrays.
* ``invoice_records.total_amount`` is exact decimal text (``str(Decimal)``).
* Workflow events live in ``workflow_events``. ``workflow_executions.result_json`` holds the
  result **without** its events, so there is one authoritative copy.
* ``reason_codes_json`` columns are JSON arrays of strings.

Loading re-validates with the same models and cross-checks the denormalized columns against
the JSON. Anything malformed or inconsistent raises ``StoredDataError``. Nothing is coerced.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from awre.business.models import EvidenceReference
from awre.deduplication.models import (
    BusinessIdentity,
    DeduplicationReport,
    InvoiceRecord,
    StoredExecution,
    VerifiedInvoiceFacts,
)
from awre.persistence.errors import StoredDataError
from awre.workflows.ledger import LedgerEntry
from awre.workflows.models import ReviewItem, WorkflowEvent, WorkflowResult
from awre.workflows.provenance import NOT_RECORDED, DocumentExecutionProvenance

M = TypeVar("M", bound=BaseModel)

_PLAIN_DECIMAL = re.compile(r"-?\d+(\.\d+)?")


def dumps(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def loads_json(text: object, what: str) -> Any:
    if not isinstance(text, str):
        raise StoredDataError(f"{what} is not stored as text")
    try:
        return json.loads(text)
    except ValueError as error:
        raise StoredDataError(f"{what} is not valid JSON") from error


def load_model(model: type[M], text: object, what: str) -> M:
    if not isinstance(text, str):
        raise StoredDataError(f"{what} is not stored as text")
    try:
        return model.model_validate_json(text)
    except (ValidationError, ValueError) as error:
        raise StoredDataError(f"{what} failed validation when loaded") from error


# ------------------------------------------------------------------------- decimal


def decimal_to_text(value: Decimal) -> str:
    """Exact plain-digit text (``1250.00``). Exponent forms and non-finite values are refused."""

    if not value.is_finite():
        raise StoredDataError("a non-finite Decimal cannot be stored")
    text = str(value)
    if _PLAIN_DECIMAL.fullmatch(text) is None:
        raise StoredDataError(
            "a Decimal in exponent notation cannot be stored as money text"
        )
    return text


def decimal_from_text(value: object, what: str) -> Decimal:
    """Parse stored money text. Only canonical plain-digit text is accepted, never coerced."""

    if not isinstance(value, str):
        raise StoredDataError(f"{what} is not stored as exact decimal text")
    if _PLAIN_DECIMAL.fullmatch(value) is None:
        raise StoredDataError(f"{what} is not plain decimal text")
    try:
        result = Decimal(value)
    except InvalidOperation as error:
        raise StoredDataError(f"{what} is not a valid decimal") from error
    if str(result) != value:
        raise StoredDataError(f"{what} is not in canonical decimal form")
    return result


# ------------------------------------------------------------------ invoice records


def invoice_record_to_row(record: InvoiceRecord) -> tuple[object, ...]:
    facts = record.facts
    return (
        record.record_id,
        record.content_sha256,
        record.identity.digest,
        record.document_id,
        record.identity.vendor_key,
        record.identity.invoice_key,
        facts.vendor_name,
        facts.invoice_id,
        facts.contract_reference,
        facts.currency,
        decimal_to_text(facts.total_amount),
        facts.invoice_date,
        record.verification_run_id,
        record.registered_by_execution_id,
        record.registered_with_idempotency_key,
        dumps([item.model_dump(mode="json") for item in record.evidence]),
    )


def invoice_record_from_row(row: sqlite3.Row) -> InvoiceRecord:
    try:
        evidence_raw = loads_json(row["evidence_json"], "invoice evidence")
        if not isinstance(evidence_raw, list):
            raise StoredDataError("invoice evidence is not a list")
        evidence = tuple(
            EvidenceReference.model_validate_json(json.dumps(item))
            for item in evidence_raw
        )
        return InvoiceRecord(
            record_id=row["record_id"],
            content_sha256=row["content_sha256"],
            document_id=row["document_id"],
            identity=BusinessIdentity(
                vendor_key=row["vendor_key"],
                invoice_key=row["invoice_key"],
                digest=row["identity_digest"],
            ),
            facts=VerifiedInvoiceFacts(
                vendor_name=row["vendor_name"],
                invoice_id=row["invoice_id"],
                contract_reference=row["contract_reference"],
                currency=row["currency"],
                total_amount=decimal_from_text(row["total_amount"], "total_amount"),
                invoice_date=row["invoice_date"],
            ),
            verification_run_id=row["verification_run_id"],
            registered_by_execution_id=row["registered_by_execution_id"],
            registered_with_idempotency_key=row["registered_with_idempotency_key"],
            evidence=evidence,
        )
    except StoredDataError:
        raise
    except (ValidationError, ValueError, TypeError) as error:
        raise StoredDataError(
            "a stored invoice record failed validation when loaded"
        ) from error


# ------------------------------------------------------- deduplication executions


def stored_execution_to_row(execution: StoredExecution) -> tuple[object, ...]:
    report = execution.report
    return (
        report.execution_id,
        execution.idempotency_key,
        execution.request_fingerprint,
        report.policy_version,
        report.classification.value,
        report.document_id,
        report.content_sha256,
        report.registered_record_id,
        report.existing_record_id,
        report.model_dump_json(),
    )


def stored_execution_from_row(row: sqlite3.Row) -> StoredExecution:
    report = load_model(DeduplicationReport, row["report_json"], "deduplication report")
    mismatches = [
        report.execution_id != row["execution_id"],
        report.idempotency_key != row["idempotency_key"],
        report.request_fingerprint != row["request_fingerprint"],
        report.policy_version != row["policy_version"],
        report.classification.value != row["classification"],
        report.document_id != row["document_id"],
        report.content_sha256 != row["content_sha256"],
        report.registered_record_id != row["registered_record_id"],
        report.existing_record_id != row["existing_record_id"],
    ]
    if any(mismatches):
        raise StoredDataError(
            "a stored deduplication execution disagrees with its columns"
        )
    try:
        return StoredExecution(
            idempotency_key=row["idempotency_key"],
            request_fingerprint=row["request_fingerprint"],
            report=report,
        )
    except ValidationError as error:
        raise StoredDataError(
            "a stored deduplication execution failed validation"
        ) from error


# ------------------------------------------------------------ workflow executions


def result_json_without_events(result: WorkflowResult) -> str:
    return result.model_dump_json(exclude={"events"})


def event_to_row(execution_id: str, event: WorkflowEvent) -> tuple[object, ...]:
    return (
        execution_id,
        event.sequence,
        event.stage.value,
        None if event.subject is None else event.subject.value,
        event.previous_state.value,
        event.next_state.value,
        event.outcome,
        dumps(list(event.reason_codes)),
        event.related_execution_id,
        event.elapsed_ms,
    )


def _event_from_row(row: sqlite3.Row) -> dict[str, Any]:
    codes = loads_json(row["reason_codes_json"], "event reason codes")
    if not isinstance(codes, list) or not all(isinstance(code, str) for code in codes):
        raise StoredDataError("event reason codes are not a list of strings")
    return {
        "sequence": row["sequence"],
        "workflow_execution_id": row["workflow_execution_id"],
        "stage": row["stage"],
        "subject": row["subject"],
        "previous_state": row["previous_state"],
        "next_state": row["next_state"],
        "outcome": row["outcome"],
        "reason_codes": codes,
        "related_execution_id": row["related_execution_id"],
        "elapsed_ms": row["elapsed_ms"],
    }


def workflow_result_from_rows(
    row: sqlite3.Row, event_rows: Sequence[sqlite3.Row]
) -> WorkflowResult:
    data = loads_json(row["result_json"], "workflow result")
    if not isinstance(data, dict):
        raise StoredDataError("a stored workflow result is not a JSON object")
    if "events" in data:
        raise StoredDataError("a stored workflow result must not embed its events")
    data["events"] = [_event_from_row(item) for item in event_rows]
    try:
        # Strict JSON validation of the reassembled document, so enums and decimals are checked.
        result = WorkflowResult.model_validate_json(json.dumps(data))
    except (ValidationError, ValueError) as error:
        raise StoredDataError(
            "a stored workflow result failed validation when loaded"
        ) from error
    return result


def check_workflow_row(
    row: sqlite3.Row, result: WorkflowResult, review_item_id: str | None
) -> None:
    """Cross-check the denormalized columns against the validated result."""

    checks = {
        "workflow_execution_id": result.workflow_execution_id,
        "idempotency_key": result.idempotency_key,
        "request_fingerprint": result.request_fingerprint,
        "routing_outcome": result.routing_outcome.value,
        "final_state": result.final_state.value,
        "workflow_policy_version": result.workflow_policy_version,
        "business_policy_version": result.business_policy_version,
        "dedup_policy_version": result.dedup_policy_version,
        "contract_sha256": result.contract.content_sha256,
        "invoice_sha256": result.invoice.content_sha256,
        "contract_document_id": result.contract.document_id,
        "invoice_document_id": result.invoice.document_id,
        "review_item_id": result.review_item_id,
        "retry_eligible": int(result.retry_eligible),
        "requires_intervention": int(result.requires_intervention),
        "duration_ms": result.duration_ms,
        "financial_approval": 0,
        "payment_action": 0,
    }
    for column, expected in checks.items():
        if row[column] != expected:
            raise StoredDataError(
                f"workflow_executions.{column} disagrees with the stored result"
            )
    if review_item_id != result.review_item_id:
        raise StoredDataError(
            "the stored review item does not match the workflow result"
        )
    # The column is NULL when the deduplication result was not a stored (terminal) one.
    if row["deduplication_execution_id"] not in (
        None,
        result.deduplication_execution_id,
    ):
        raise StoredDataError(
            "workflow_executions.deduplication_execution_id disagrees with the stored result"
        )


def _simulated_text(value: bool | str) -> str:
    if value == NOT_RECORDED:
        return NOT_RECORDED
    if value is True:
        return "true"
    if value is False:
        return "false"
    raise StoredDataError("provenance simulated flag is not a recorded boolean")


def provenance_to_row(
    execution_id: str, role: str, provenance: DocumentExecutionProvenance
) -> tuple[object, ...]:
    return (
        execution_id,
        role,
        provenance.record_status,
        provenance.document_id,
        provenance.content_sha256,
        provenance.extraction_execution_id,
        provenance.provider_name,
        provenance.execution_mode,
        _simulated_text(provenance.simulated),
        provenance.configured_model,
        provenance.response_model,
        provenance.prompt_version,
        provenance.token_usage_status,
        provenance.prompt_tokens,
        provenance.output_tokens,
        provenance.total_tokens,
        provenance.extraction_outcome,
        int(provenance.successful_live_execution),
    )


def provenance_from_row(row: sqlite3.Row) -> DocumentExecutionProvenance:
    simulated_raw = row["simulated"]
    if simulated_raw == "true":
        simulated: bool | str = True
    elif simulated_raw == "false":
        simulated = False
    elif simulated_raw == NOT_RECORDED:
        simulated = NOT_RECORDED
    else:
        raise StoredDataError("stored provenance simulated flag is not recognized")
    live = row["successful_live_execution"]
    if live not in (0, 1):
        raise StoredDataError("stored provenance live flag is not 0 or 1")
    try:
        return DocumentExecutionProvenance(
            record_status=row["record_status"],
            document_id=row["document_id"],
            content_sha256=row["content_sha256"],
            extraction_execution_id=row["extraction_execution_id"],
            provider_name=row["provider_name"],
            execution_mode=row["execution_mode"],
            simulated=simulated,  # type: ignore[arg-type]
            configured_model=row["configured_model"],
            response_model=row["response_model"],
            prompt_version=row["prompt_version"],
            token_usage_status=row["token_usage_status"],
            prompt_tokens=row["prompt_tokens"],
            output_tokens=row["output_tokens"],
            total_tokens=row["total_tokens"],
            extraction_outcome=row["extraction_outcome"],
            successful_live_execution=bool(live),
        )
    except (ValidationError, ValueError) as error:
        raise StoredDataError("stored provenance failed validation") from error


def provenance_table_present(session_execute: object) -> bool:
    """True when schema version 3 created ``extraction_provenance``."""

    row = session_execute(  # type: ignore[operator]
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'extraction_provenance'"
    ).fetchone()
    return row is not None


def attach_stored_provenance(
    result: WorkflowResult, rows: Sequence[sqlite3.Row]
) -> WorkflowResult:
    """Replace result provenance with the stored rows.

    No rows means the execution was stored before provenance support. The historical
    answer is ``NOT_RECORDED``. Current server settings are not consulted. A result that
    claims recorded provenance without matching rows is rejected.
    """

    if not rows:
        if (
            result.contract_provenance.record_status == "RECORDED"
            or result.invoice_provenance.record_status == "RECORDED"
        ):
            raise StoredDataError("recorded provenance is missing its stored rows")
        return result.model_copy(
            update={
                "contract_provenance": DocumentExecutionProvenance.not_recorded(),
                "invoice_provenance": DocumentExecutionProvenance.not_recorded(),
            }
        )
    by_role = {row["role"]: provenance_from_row(row) for row in rows}
    if set(by_role) != {"contract", "invoice"}:
        raise StoredDataError(
            "stored provenance must contain both the contract and the invoice"
        )
    if (
        by_role["contract"] != result.contract_provenance
        or by_role["invoice"] != result.invoice_provenance
    ):
        raise StoredDataError("stored provenance disagrees with the workflow result")
    return result


def ledger_entry_from_row(
    row: sqlite3.Row, event_rows: Sequence[sqlite3.Row], review_item_id: str | None
) -> LedgerEntry:
    result = workflow_result_from_rows(row, event_rows)
    check_workflow_row(row, result, review_item_id)
    try:
        return LedgerEntry(
            idempotency_key=row["idempotency_key"],
            request_fingerprint=row["request_fingerprint"],
            result=result,
        )
    except ValidationError as error:
        raise StoredDataError("a stored ledger entry failed validation") from error


def workflow_execution_to_row(
    result: WorkflowResult, dedup_execution_id: str | None
) -> tuple[object, ...]:
    if (
        result.request_fingerprint is None
        or result.contract.content_sha256 is None
        or result.invoice.content_sha256 is None
        or result.contract.document_id is None
        or result.invoice.document_id is None
    ):
        raise StoredDataError(
            "a stored result needs a fingerprint and both document identities"
        )
    return (
        result.workflow_execution_id,
        result.idempotency_key,
        result.request_fingerprint,
        result.routing_outcome.value,
        result.final_state.value,
        result.workflow_policy_version,
        result.business_policy_version,
        result.dedup_policy_version,
        result.contract.content_sha256,
        result.invoice.content_sha256,
        result.contract.document_id,
        result.invoice.document_id,
        dedup_execution_id,
        result.review_item_id,
        int(result.retry_eligible),
        int(result.requires_intervention),
        result.duration_ms,
        0,
        0,
        result_json_without_events(result),
    )


# ------------------------------------------------------------------ review items


def review_item_to_row(item: ReviewItem) -> tuple[object, ...]:
    return (
        item.review_item_id,
        item.workflow_execution_id,
        item.routing_outcome.value,
        None if item.exception_category is None else item.exception_category.value,
        None
        if item.duplicate_classification is None
        else item.duplicate_classification.value,
        item.existing_record_id,
        1,
        0,
        0,
        item.model_dump_json(),
    )


def review_item_from_row(row: sqlite3.Row) -> ReviewItem:
    item = load_model(ReviewItem, row["item_json"], "review item")
    mismatches = [
        item.review_item_id != row["review_item_id"],
        item.workflow_execution_id != row["workflow_execution_id"],
        item.routing_outcome.value != row["routing_outcome"],
        (None if item.exception_category is None else item.exception_category.value)
        != row["exception_category"],
        (
            None
            if item.duplicate_classification is None
            else item.duplicate_classification.value
        )
        != row["duplicate_classification"],
        item.existing_record_id != row["existing_record_id"],
    ]
    if any(mismatches):
        raise StoredDataError("a stored review item disagrees with its columns")
    return item
