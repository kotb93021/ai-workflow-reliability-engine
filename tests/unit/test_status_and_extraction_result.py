"""Unit tests for processing status and extraction results."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from awre.schemas.document import DocumentKind
from awre.schemas.extraction import ExtractionResult
from awre.schemas.status import ProcessingState, ProcessingStatus
from tests.unit.helpers import (
    document_metadata,
    succeeded_status,
    valid_contract,
    valid_invoice,
)


def test_succeeded_status() -> None:
    status = succeeded_status()
    assert status.state is ProcessingState.SUCCEEDED
    assert status.review_required is False


def test_failed_status_requires_review_and_error_code() -> None:
    status = ProcessingStatus(
        run_id="run-fail",
        state=ProcessingState.FAILED,
        review_required=True,
        error_code="external_service_failure",
        error_message="provider timeout",
    )
    assert status.review_required is True


def test_failed_status_cannot_omit_review() -> None:
    with pytest.raises(ValidationError):
        ProcessingStatus(
            run_id="run-fail",
            state=ProcessingState.FAILED,
            review_required=False,
            error_code="external_service_failure",
        )


def test_succeeded_status_cannot_carry_errors() -> None:
    with pytest.raises(ValidationError):
        ProcessingStatus(
            run_id="run-bad",
            state=ProcessingState.SUCCEEDED,
            review_required=False,
            error_code="external_service_failure",
        )


def test_needs_review_requires_review_flag() -> None:
    with pytest.raises(ValidationError):
        ProcessingStatus(
            run_id="run-review",
            state=ProcessingState.NEEDS_REVIEW,
            review_required=False,
        )


def test_successful_contract_extraction_result() -> None:
    result = ExtractionResult(
        document=document_metadata(),
        status=succeeded_status(),
        contract=valid_contract(),
        factual_accuracy_verified=False,
    )
    assert result.contract is not None
    assert result.factual_accuracy_verified is False


def test_schema_valid_result_is_not_automatically_factually_verified() -> None:
    result = ExtractionResult(
        document=document_metadata(
            document_id="SYN-INVOICE-001",
            kind=DocumentKind.INVOICE,
            source_filename="matching-invoice-001.txt",
        ),
        status=succeeded_status("run-invoice"),
        invoice=valid_invoice(),
    )
    assert result.factual_accuracy_verified is False


def test_failed_extraction_cannot_include_payload() -> None:
    with pytest.raises(ValidationError):
        ExtractionResult(
            document=document_metadata(),
            status=ProcessingStatus(
                run_id="run-fail",
                state=ProcessingState.FAILED,
                review_required=True,
                error_code="parse_error",
            ),
            contract=valid_contract(),
        )


def test_succeeded_extraction_cannot_include_errors() -> None:
    with pytest.raises(ValidationError):
        ExtractionResult(
            document=document_metadata(),
            status=succeeded_status(),
            contract=valid_contract(),
            errors=["hidden failure"],
        )
