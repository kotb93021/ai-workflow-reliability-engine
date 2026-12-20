"""Verified input gate (REQ-016).

Business rules may only see documents whose source verification evidence is
present, consistent, and complete. The gate inspects the evidence itself. It
never trusts an outcome flag by itself, never repairs or fills values, and
never mutates its inputs.

Findings have two categories:

- ``STRUCTURAL``: the pair or a document is not what it claims to be (wrong
  document type, inconsistent identity, same document in both roles).
- ``SOURCE_VERIFICATION``: the document is the right kind of document but its
  extraction or verification is missing, failed, incomplete, contradicted,
  ambiguous, or inconsistent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from awre.business.models import (
    DocumentRole,
    EvidenceReference,
    FindingCategory,
    InputFinding,
    VerifiedDocument,
)
from awre.pipeline.models import FoundationOutcome, PipelineResult
from awre.schemas.contract import ContractExtraction
from awre.schemas.document import DocumentKind
from awre.schemas.fields import ExtractedField, FieldPresence
from awre.schemas.invoice import InvoiceExtraction
from awre.schemas.status import ProcessingState
from awre.validation.models import (
    DocumentVerificationOutcome,
    FieldVerificationResult,
    FieldVerificationStatus,
    VerificationReport,
)

_ROLE_KIND = {
    DocumentRole.CONTRACT: DocumentKind.CONTRACT,
    DocumentRole.INVOICE: DocumentKind.INVOICE,
}


@dataclass
class DocumentAssessment:
    role: DocumentRole
    foundation_outcome: str
    document_id: str | None = None
    content_sha256: str | None = None
    extracted_values: dict[str, str | None] = field(default_factory=dict)
    findings: list[InputFinding] = field(default_factory=list)
    view: VerifiedDocument | None = None


@dataclass
class GateResult:
    contract: DocumentAssessment
    invoice: DocumentAssessment
    pair_findings: list[InputFinding]

    @property
    def findings(self) -> list[InputFinding]:
        return [*self.contract.findings, *self.invoice.findings, *self.pair_findings]

    @property
    def passed(self) -> bool:
        return (
            not self.findings
            and self.contract.view is not None
            and self.invoice.view is not None
        )


def _canonical(value: object) -> str:
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def _payload(
    result: PipelineResult, kind: DocumentKind
) -> ContractExtraction | InvoiceExtraction | None:
    extraction = result.extraction
    if extraction is None:
        return None
    return extraction.contract if kind is DocumentKind.CONTRACT else extraction.invoice


def _extracted_values(
    payload: ContractExtraction | InvoiceExtraction | None,
) -> dict[str, str | None]:
    """Original extracted values, as text, for every payload field."""

    if payload is None:
        return {}
    values: dict[str, str | None] = {}
    for name in type(payload).model_fields:
        extracted = getattr(payload, name)
        if not isinstance(extracted, ExtractedField):
            continue
        values[name] = None if extracted.value is None else _canonical(extracted.value)
    return values


class _Collector:
    def __init__(self, role: DocumentRole) -> None:
        self.role = role
        self.findings: list[InputFinding] = []
        self._seen: set[tuple[str, str | None]] = set()

    def add(
        self,
        category: FindingCategory,
        code: str,
        explanation: str,
        field_name: str | None = None,
    ) -> None:
        key = (code, field_name)
        if key in self._seen:
            return
        self._seen.add(key)
        self.findings.append(
            InputFinding(
                category=category,
                document_role=self.role,
                field_name=field_name,
                reason_code=code,
                explanation=explanation,
            )
        )

    def structural(
        self, code: str, explanation: str, field_name: str | None = None
    ) -> None:
        self.add(FindingCategory.STRUCTURAL, code, explanation, field_name)

    def source(
        self, code: str, explanation: str, field_name: str | None = None
    ) -> None:
        self.add(FindingCategory.SOURCE_VERIFICATION, code, explanation, field_name)


def _check_identity(
    collector: _Collector,
    *,
    component: str,
    document_id: str | None,
    content_sha256: str | None,
    expected_id: str,
    expected_sha: str,
) -> None:
    if document_id != expected_id:
        collector.structural(
            "DOCUMENT_IDENTITY_INCONSISTENT",
            f"{component} document_id does not match the ingested document",
        )
    if content_sha256 != expected_sha:
        collector.structural(
            "DOCUMENT_IDENTITY_INCONSISTENT",
            f"{component} content hash does not match the ingested document",
        )


def _field_status_code(status: FieldVerificationStatus) -> str:
    if status is FieldVerificationStatus.CONTRADICTED:
        return "EVIDENCE_CONTRADICTED"
    if status is FieldVerificationStatus.AMBIGUOUS:
        return "EVIDENCE_AMBIGUOUS"
    if status is FieldVerificationStatus.MISSING:
        return "REQUIRED_FIELD_MISSING"
    return "FIELD_NOT_VERIFIED"


def _check_required_fields(
    collector: _Collector,
    *,
    role: DocumentRole,
    payload: ContractExtraction | InvoiceExtraction,
    required_fields: tuple[str, ...],
    verification: VerificationReport | None,
    document_id: str,
    content_sha256: str,
) -> tuple[dict[str, str | Decimal], dict[str, EvidenceReference]]:
    values: dict[str, str | Decimal] = {}
    evidence: dict[str, EvidenceReference] = {}
    for name in required_fields:
        candidate = getattr(payload, name, None)
        extracted = candidate if isinstance(candidate, ExtractedField) else None
        if extracted is None:
            collector.source(
                "REQUIRED_FIELD_MISSING",
                "required field is absent from the extraction",
                name,
            )
            continue
        usable = True
        if extracted.presence is FieldPresence.MISSING or extracted.value is None:
            collector.source(
                "REQUIRED_FIELD_MISSING",
                "required field is missing from the extraction",
                name,
            )
            usable = False
        elif extracted.presence is FieldPresence.UNCERTAIN:
            collector.source(
                "FIELD_UNCERTAIN",
                "required field is marked uncertain by the extraction",
                name,
            )
            usable = False
        if verification is None:
            continue
        matches: list[FieldVerificationResult] = [
            item for item in verification.field_results if item.field_name == name
        ]
        if not matches:
            collector.source(
                "FIELD_EVIDENCE_MISSING",
                "the verification report has no result for this required field",
                name,
            )
            continue
        if len(matches) > 1:
            collector.source(
                "FIELD_VALUE_INCONSISTENT",
                "the verification report has more than one result for this required field",
                name,
            )
            continue
        result = matches[0]
        if result.document_id != document_id:
            collector.structural(
                "DOCUMENT_IDENTITY_INCONSISTENT",
                "field verification result belongs to a different document",
                name,
            )
            continue
        if result.status is not FieldVerificationStatus.VERIFIED:
            collector.source(
                _field_status_code(result.status),
                f"field verification status is {result.status.value} ({result.reason_code})",
                name,
            )
            continue
        located = result.located_evidence
        if located is None:
            collector.source(
                "FIELD_EVIDENCE_MISSING",
                "field is marked VERIFIED but carries no located evidence",
                name,
            )
            continue
        if (
            located.document_id != document_id
            or located.content_sha256 != content_sha256
        ):
            collector.structural(
                "DOCUMENT_IDENTITY_INCONSISTENT",
                "located evidence belongs to a different document or content hash",
                name,
            )
            continue
        if not usable:
            continue
        if result.original_extracted_value != _canonical(extracted.value):
            collector.source(
                "FIELD_VALUE_INCONSISTENT",
                "the verified value differs from the extracted value",
                name,
            )
            continue
        values[name] = (
            extracted.value
            if isinstance(extracted.value, Decimal)
            else _canonical(extracted.value)
        )
        evidence[name] = EvidenceReference(
            document_role=role,
            document_id=document_id,
            content_sha256=content_sha256,
            field_name=name,
            verification_run_id=verification.verification_run_id,
            verification_rule_id=result.rule_id,
            verification_status=result.status.value,
            original_extracted_value=result.original_extracted_value
            or _canonical(extracted.value),
            page_number=located.page_number,
            source_start_offset=located.span.start_offset,
            source_end_offset=located.span.end_offset,
            original_quote=located.original_quote,
        )
    return values, evidence


def assess_document(
    role: DocumentRole,
    result: PipelineResult,
    required_fields: tuple[str, ...],
) -> DocumentAssessment:
    kind = _ROLE_KIND[role]
    collector = _Collector(role)
    assessment = DocumentAssessment(role=role, foundation_outcome=result.outcome.value)

    ingestion = result.ingestion
    if ingestion is None:
        collector.source(
            "INGESTION_NOT_COMPLETED",
            f"ingestion did not complete (error category: {result.evidence.error_category})",
        )
        assessment.findings = collector.findings
        return assessment

    metadata = ingestion.metadata
    document_id = metadata.document_id
    content_sha256 = metadata.content_sha256
    assessment.document_id = document_id
    assessment.content_sha256 = content_sha256

    if metadata.kind is not kind:
        collector.structural(
            "DOCUMENT_TYPE_MISMATCH",
            f"the {role.value} slot holds a document ingested as {metadata.kind.value}",
        )

    extraction = result.extraction
    payload: ContractExtraction | InvoiceExtraction | None = None
    if extraction is None:
        collector.source("EXTRACTION_FAILED", "no extraction result is present")
    else:
        if (
            extraction.document.kind is not kind
            or (extraction.invoice is not None and kind is not DocumentKind.INVOICE)
            or (extraction.contract is not None and kind is not DocumentKind.CONTRACT)
        ):
            collector.structural(
                "DOCUMENT_TYPE_MISMATCH",
                f"the extraction in the {role.value} slot is not a {role.value} extraction",
            )
        _check_identity(
            collector,
            component="extraction",
            document_id=extraction.document.document_id,
            content_sha256=extraction.document.content_sha256,
            expected_id=document_id,
            expected_sha=content_sha256,
        )
        if extraction.status.state is ProcessingState.FAILED:
            collector.source(
                "EXTRACTION_FAILED",
                f"extraction failed (error code: {extraction.status.error_code})",
            )
        elif (
            extraction.status.state is not ProcessingState.SUCCEEDED
            or extraction.status.review_required
        ):
            collector.source(
                "EXTRACTION_INCOMPLETE",
                f"extraction state is {extraction.status.state.value} and requires review",
            )
        payload = _payload(result, kind)
        if payload is None and extraction.status.state is not ProcessingState.FAILED:
            collector.source(
                "EXTRACTION_FAILED", f"extraction carries no {role.value} payload"
            )

    evidence_record = result.extraction_evidence
    if extraction is not None and extraction.status.state is not ProcessingState.FAILED:
        if evidence_record is None:
            collector.source(
                "EXTRACTION_EVIDENCE_MISSING",
                "extraction execution evidence is missing",
            )
    if evidence_record is not None:
        _check_identity(
            collector,
            component="extraction execution evidence",
            document_id=evidence_record.document_id,
            content_sha256=evidence_record.content_sha256,
            expected_id=document_id,
            expected_sha=content_sha256,
        )
    _check_identity(
        collector,
        component="pipeline evidence",
        document_id=result.evidence.document_id,
        content_sha256=result.evidence.content_sha256,
        expected_id=document_id,
        expected_sha=content_sha256,
    )

    verification = result.verification
    if verification is None:
        collector.source(
            "VERIFICATION_EVIDENCE_MISSING",
            "no verification report is present; the foundation outcome flag is not trusted without it",
        )
    else:
        _check_identity(
            collector,
            component="verification report",
            document_id=verification.document_id,
            content_sha256=verification.content_sha256,
            expected_id=document_id,
            expected_sha=content_sha256,
        )
        if (
            evidence_record is not None
            and verification.extraction_execution_id != evidence_record.execution_id
        ):
            collector.source(
                "VERIFICATION_LINK_MISMATCH",
                "the verification report does not belong to this extraction execution",
            )
        if (
            verification.outcome
            is not DocumentVerificationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
        ):
            collector.source(
                "VERIFICATION_NOT_VERIFIED",
                f"verification outcome is {verification.outcome.value}",
            )

    verified_flag = result.outcome is FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    if not verified_flag:
        collector.source(
            "FOUNDATION_OUTCOME_NOT_VERIFIED",
            f"foundation outcome is {result.outcome.value}",
        )
    evidence_verified = (
        verification is not None
        and verification.outcome
        is DocumentVerificationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    )
    if verified_flag != evidence_verified:
        collector.source(
            "STATUS_EVIDENCE_INCONSISTENT",
            "the foundation outcome flag and the verification evidence disagree",
        )

    assessment.extracted_values = _extracted_values(payload)
    values: dict[str, str | Decimal] = {}
    evidence: dict[str, EvidenceReference] = {}
    if payload is not None:
        values, evidence = _check_required_fields(
            collector,
            role=role,
            payload=payload,
            required_fields=required_fields,
            verification=verification,
            document_id=document_id,
            content_sha256=content_sha256,
        )

    assessment.findings = collector.findings
    if not collector.findings and verification is not None:
        assessment.view = VerifiedDocument(
            role=role,
            document_id=document_id,
            content_sha256=content_sha256,
            verification_run_id=verification.verification_run_id,
            values=values,
            evidence=evidence,
        )
    return assessment


def run_gate(
    contract_result: PipelineResult,
    invoice_result: PipelineResult,
    *,
    contract_required: tuple[str, ...],
    invoice_required: tuple[str, ...],
) -> GateResult:
    contract = assess_document(
        DocumentRole.CONTRACT, contract_result, contract_required
    )
    invoice = assess_document(DocumentRole.INVOICE, invoice_result, invoice_required)
    pair: list[InputFinding] = []
    if contract.document_id is not None and invoice.document_id is not None:
        if (
            contract.document_id == invoice.document_id
            or contract.content_sha256 == invoice.content_sha256
        ):
            pair.append(
                InputFinding(
                    category=FindingCategory.STRUCTURAL,
                    document_role=None,
                    reason_code="SAME_DOCUMENT_BOTH_ROLES",
                    explanation="the contract and the invoice are the same document",
                )
            )
    return GateResult(contract=contract, invoice=invoice, pair_findings=pair)
