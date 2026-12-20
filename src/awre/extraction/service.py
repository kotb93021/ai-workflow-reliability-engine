"""Extraction orchestration.

Pipeline: ingested document -> provider -> raw response -> JSON parse ->
schema validation -> extraction result. Provider success is not business
approval or proof of factual accuracy.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from pydantic import ValidationError

from awre.extraction.errors import (
    ExtractionError,
    InvalidResponseError,
    RefusedOrBlockedError,
    UnknownProviderError,
)
from awre.extraction.evidence import ExecutionEvidence
from awre.extraction.money import parse_provider_money
from awre.extraction.prompts import (
    prompt_version_for,
    system_instruction_for,
    user_prompt_for,
)
from awre.extraction.provider import (
    ExtractionProvider,
    ProviderRequest,
    ProviderResponse,
)
from awre.extraction.response_models import (
    CandidateField,
    ContractProviderResponse,
    InvoiceProviderResponse,
)
from awre.ingestion.loader import IngestionResult
from awre.schemas.contract import ContractExtraction
from awre.schemas.document import DocumentKind, DocumentMetadata
from awre.schemas.evidence import SourceEvidenceReference
from awre.schemas.extraction import ExtractionResult
from awre.schemas.fields import ExtractedField, FieldPresence
from awre.schemas.invoice import InvoiceExtraction
from awre.schemas.status import ProcessingState, ProcessingStatus
from awre.schemas.types import parse_currency, parse_iso_date, parse_nonempty_str

MAX_OUTPUT_TOKENS = 2048


@dataclass(frozen=True)
class ExtractionOutcome:
    result: ExtractionResult
    evidence: ExecutionEvidence


class ExtractionService:
    """Depends on ExtractionProvider, not on a specific vendor SDK."""

    def __init__(self, provider: ExtractionProvider) -> None:
        self._provider = provider

    def extract(
        self,
        ingested: IngestionResult,
        *,
        kind: DocumentKind,
    ) -> ExtractionOutcome:
        if kind not in {DocumentKind.CONTRACT, DocumentKind.INVOICE}:
            raise ValueError("extraction requires an explicit contract or invoice kind")

        started = time.perf_counter()
        execution_id = uuid.uuid4().hex
        prompt_version = prompt_version_for(kind)
        document = ingested.metadata.model_copy(update={"kind": kind})
        request = ProviderRequest(
            kind=kind,
            document_text=ingested.extracted_text,
            prompt_version=prompt_version,
            system_instruction=system_instruction_for(kind),
            user_prompt=user_prompt_for(kind, ingested.extracted_text),
            response_schema=_schema_for(kind),
            max_output_tokens=MAX_OUTPUT_TOKENS,
        )

        try:
            response = self._provider.generate(request)
            result = self._result_from_response(document, kind, response)
            outcome = "needs_review" if result.status.review_required else "succeeded"
            error_category = None
        except ExtractionError as exc:
            result = _failed_result(document, execution_id, exc)
            outcome = "failed"
            error_category = exc.category
            response = None
        except Exception:
            wrapped = UnknownProviderError("provider failed unexpectedly")
            result = _failed_result(document, execution_id, wrapped)
            outcome = "failed"
            error_category = wrapped.category
            response = None
        duration_ms = int((time.perf_counter() - started) * 1000)
        evidence = ExecutionEvidence(
            execution_id=execution_id,
            document_id=document.document_id,
            content_sha256=document.content_sha256,
            provider_name=self._provider.name,
            model=self._provider.model,
            mode=self._provider.mode,
            prompt_version=prompt_version,
            outcome=outcome,
            error_category=error_category,
            duration_ms=duration_ms,
            token_usage=None if response is None else response.usage,
            mock_generated=self._provider.mode == "mock",
            response_model_version=(
                None if response is None else response.response_model_version
            ),
        )
        return ExtractionOutcome(result=result, evidence=evidence)

    def _result_from_response(
        self,
        document: DocumentMetadata,
        kind: DocumentKind,
        response: ProviderResponse,
    ) -> ExtractionResult:
        if response.blocked or response.refused:
            raise RefusedOrBlockedError("provider refused or blocked the response")
        if response.raw_text is None or response.raw_text.strip() == "":
            raise InvalidResponseError("provider returned an empty response")
        try:
            payload = json.loads(response.raw_text)
        except json.JSONDecodeError as exc:
            raise InvalidResponseError("provider returned malformed JSON") from exc
        if not isinstance(payload, dict):
            raise InvalidResponseError("provider returned a non-object JSON payload")

        try:
            contract: ContractExtraction | None
            invoice: InvoiceExtraction | None
            if kind is DocumentKind.CONTRACT:
                contract_payload = ContractProviderResponse.model_validate(payload)
                contract = _contract_from_provider(
                    contract_payload, document.document_id
                )
                invoice = None
                incomplete = _contract_incomplete(contract)
            else:
                invoice_payload = InvoiceProviderResponse.model_validate(payload)
                contract = None
                invoice = _invoice_from_provider(invoice_payload, document.document_id)
                incomplete = _invoice_incomplete(invoice)
        except (ValidationError, ValueError) as exc:
            raise InvalidResponseError(
                "provider response failed schema validation"
            ) from exc

        if incomplete:
            status = ProcessingStatus(
                run_id=uuid.uuid4().hex,
                state=ProcessingState.NEEDS_REVIEW,
                review_required=True,
            )
        else:
            status = ProcessingStatus(
                run_id=uuid.uuid4().hex,
                state=ProcessingState.SUCCEEDED,
                review_required=False,
            )
        return ExtractionResult(
            document=document,
            status=status,
            contract=contract,
            invoice=invoice,
            factual_accuracy_verified=False,
            evidence_verified=False,
        )


def _schema_for(kind: DocumentKind) -> dict:
    if kind is DocumentKind.CONTRACT:
        return ContractProviderResponse.model_json_schema()
    return InvoiceProviderResponse.model_json_schema()


def _failed_result(
    document: DocumentMetadata,
    execution_id: str,
    exc: ExtractionError,
) -> ExtractionResult:
    return ExtractionResult(
        document=document,
        status=ProcessingStatus(
            run_id=execution_id,
            state=ProcessingState.FAILED,
            review_required=True,
            error_code=exc.category,
            error_message="extraction failed",
        ),
        factual_accuracy_verified=False,
        evidence_verified=False,
        errors=["extraction failed"],
    )


def _candidate_evidence(
    document_id: str,
    field: CandidateField,
) -> list[SourceEvidenceReference]:
    if field.quote is None:
        return []
    locator = (
        f"candidate page {field.page}" if field.page is not None else "candidate quote"
    )
    return [
        SourceEvidenceReference(
            document_id=document_id,
            quote=field.quote,
            locator=locator,
        )
    ]


def _extracted_text_field(
    field: CandidateField,
    document_id: str,
) -> ExtractedField[str]:
    evidence = _candidate_evidence(document_id, field)
    if field.value is None:
        return ExtractedField(
            presence=FieldPresence.MISSING, value=None, evidence=evidence
        )
    value = parse_nonempty_str(field.value)
    if field.uncertain:
        return ExtractedField(
            presence=FieldPresence.UNCERTAIN,
            value=value,
            evidence=evidence,
            uncertainty_reason=field.uncertainty_reason,
        )
    return ExtractedField(
        presence=FieldPresence.PRESENT, value=value, evidence=evidence
    )


def _extracted_date_field(
    field: CandidateField,
    document_id: str,
) -> ExtractedField[date]:
    evidence = _candidate_evidence(document_id, field)
    if field.value is None:
        return ExtractedField(
            presence=FieldPresence.MISSING, value=None, evidence=evidence
        )
    value = parse_iso_date(field.value)
    if field.uncertain:
        return ExtractedField(
            presence=FieldPresence.UNCERTAIN,
            value=value,
            evidence=evidence,
            uncertainty_reason=field.uncertainty_reason,
        )
    return ExtractedField(
        presence=FieldPresence.PRESENT, value=value, evidence=evidence
    )


def _extracted_currency_field(
    field: CandidateField,
    document_id: str,
) -> ExtractedField[str]:
    evidence = _candidate_evidence(document_id, field)
    if field.value is None:
        return ExtractedField(
            presence=FieldPresence.MISSING, value=None, evidence=evidence
        )
    value = parse_currency(field.value)
    if field.uncertain:
        return ExtractedField(
            presence=FieldPresence.UNCERTAIN,
            value=value,
            evidence=evidence,
            uncertainty_reason=field.uncertainty_reason,
        )
    return ExtractedField(
        presence=FieldPresence.PRESENT, value=value, evidence=evidence
    )


def _extracted_money_field(
    field: CandidateField,
    document_id: str,
) -> ExtractedField[Decimal]:
    evidence = _candidate_evidence(document_id, field)
    if field.value is None:
        return ExtractedField(
            presence=FieldPresence.MISSING, value=None, evidence=evidence
        )
    value = parse_provider_money(field.value)
    if field.uncertain:
        return ExtractedField(
            presence=FieldPresence.UNCERTAIN,
            value=value,
            evidence=evidence,
            uncertainty_reason=field.uncertainty_reason,
        )
    return ExtractedField(
        presence=FieldPresence.PRESENT, value=value, evidence=evidence
    )


def _contract_from_provider(
    payload: ContractProviderResponse,
    document_id: str,
) -> ContractExtraction:
    return ContractExtraction(
        contract_id=_extracted_text_field(payload.contract_id, document_id),
        vendor_name=_extracted_text_field(payload.vendor_name, document_id),
        buyer_name=_extracted_text_field(payload.buyer_name, document_id),
        effective_date=_extracted_date_field(payload.effective_date, document_id),
        currency=_extracted_currency_field(payload.currency, document_id),
        total_value=_extracted_money_field(payload.total_value, document_id),
        payment_terms=_extracted_text_field(payload.payment_terms, document_id),
    )


def _invoice_from_provider(
    payload: InvoiceProviderResponse,
    document_id: str,
) -> InvoiceExtraction:
    return InvoiceExtraction(
        invoice_id=_extracted_text_field(payload.invoice_id, document_id),
        vendor_name=_extracted_text_field(payload.vendor_name, document_id),
        invoice_date=_extracted_date_field(payload.invoice_date, document_id),
        currency=_extracted_currency_field(payload.currency, document_id),
        total_amount=_extracted_money_field(payload.total_amount, document_id),
        contract_reference=_extracted_text_field(
            payload.contract_reference, document_id
        ),
    )


def _contract_incomplete(contract: ContractExtraction) -> bool:
    return any(
        field.presence is not FieldPresence.PRESENT
        for field in (
            contract.contract_id,
            contract.vendor_name,
            contract.buyer_name,
            contract.effective_date,
            contract.currency,
            contract.total_value,
            contract.payment_terms,
        )
    )


def _invoice_incomplete(invoice: InvoiceExtraction) -> bool:
    return any(
        field.presence is not FieldPresence.PRESENT
        for field in (
            invoice.invoice_id,
            invoice.vendor_name,
            invoice.invoice_date,
            invoice.currency,
            invoice.total_amount,
            invoice.contract_reference,
        )
    )
