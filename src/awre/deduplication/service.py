"""Deduplication and idempotency orchestration (REQ-019 to REQ-021, ADR-013, ADR-014).

Consumes the ``PipelineResult`` of one invoice. It reads values only through the
business input gate, so a business identity can never be built from an AI claim
that independent verification did not support. It calls no provider, parses no
document, and never approves or pays.

Precedence inside one atomic registry transaction:

1. The idempotency key. A stored result with the same request fingerprint is
   replayed, and one with a different fingerprint is an ``IDEMPOTENCY_CONFLICT``.
2. The verified input gate (``VERIFICATION_REQUIRED``).
3. Exact file identity (``EXACT_FILE_DUPLICATE``).
4. Business identity, then comparison of the remaining verified values
   (``CONFLICTING_DUPLICATE`` or ``BUSINESS_DUPLICATE``).
5. Otherwise ``NEW_INVOICE``, the only outcome that registers a record.

A ``RegistryError`` anywhere becomes ``DEDUPLICATION_FAILED``.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from decimal import Decimal
from typing import TypedDict

from awre.business import DocumentRole, EvidenceReference, FindingCategory, InputFinding
from awre.business.gate import DocumentAssessment, assess_document
from awre.deduplication.identity import (
    DEFAULT_DEDUP_POLICY,
    DeduplicationPolicy,
    business_identity,
    compare_facts,
    facts_from_verified_values,
)
from awre.deduplication.models import (
    TERMINAL_CLASSIFICATIONS,
    BusinessIdentity,
    DeduplicationReport,
    DuplicateClassification,
    IdempotencyOutcome,
    InvoiceRecord,
    StoredExecution,
    VerifiedInvoiceFacts,
    request_fingerprint,
    validate_idempotency_key,
)
from awre.deduplication.registry import (
    DeduplicationRegistry,
    RegistryError,
    RegistryTransaction,
)
from awre.pipeline.models import PipelineResult


class _CommonReportFields(TypedDict):
    execution_id: str
    policy_version: str
    idempotency_key: str
    request_fingerprint: str | None
    document_id: str | None
    content_sha256: str | None
    business_identity: BusinessIdentity | None
    candidate_facts: VerifiedInvoiceFacts | None
    verification_run_id: str | None
    evidence: tuple[EvidenceReference, ...]


class DeduplicationService:
    """Classify one verified invoice against a registry, idempotently."""

    def __init__(
        self,
        registry: DeduplicationRegistry,
        policy: DeduplicationPolicy | None = None,
    ) -> None:
        self._registry = registry
        self._policy = DEFAULT_DEDUP_POLICY if policy is None else policy

    @property
    def policy_version(self) -> str:
        """Version of the deduplication policy this service applies (read-only)."""

        return self._policy.version

    # ------------------------------------------------------------------ public

    def process(
        self, invoice_result: PipelineResult, idempotency_key: str
    ) -> DeduplicationReport:
        """Process one invoice submission.

        Raises ``InvalidIdempotencyKeyError`` for an unacceptable key, before any
        registry access. Registry failures are returned as ``DEDUPLICATION_FAILED``.
        """

        key = validate_idempotency_key(idempotency_key)
        execution_id = uuid.uuid4().hex
        assessment = assess_document(
            DocumentRole.INVOICE, invoice_result, self._policy.required_fields
        )
        fingerprint = (
            None
            if assessment.content_sha256 is None
            else request_fingerprint(
                document_sha256=assessment.content_sha256,
                policy_version=self._policy.version,
            )
        )
        try:
            if fingerprint is None:
                return self._unverified_without_fingerprint(
                    execution_id, key, assessment
                )
            with self._registry.transaction() as tx:
                return self._process_in_transaction(
                    tx, execution_id, key, fingerprint, assessment
                )
        except RegistryError as error:
            return self._failed_report(
                execution_id, key, fingerprint, assessment, error
            )

    # ------------------------------------------------------------ transaction

    def _process_in_transaction(
        self,
        tx: RegistryTransaction,
        execution_id: str,
        key: str,
        fingerprint: str,
        assessment: DocumentAssessment,
    ) -> DeduplicationReport:
        stored = tx.get_execution(key)
        if stored is not None:
            if stored.request_fingerprint == fingerprint:
                return self._replay(tx, execution_id, stored)
            return self._key_conflict(
                tx, execution_id, key, fingerprint, assessment, stored
            )

        values = self._verified_values(assessment)
        if values is None:
            return self._verification_required(
                tx, execution_id, key, fingerprint, assessment
            )

        facts = facts_from_verified_values(values)
        identity = business_identity(facts)
        content_sha256 = assessment.content_sha256
        document_id = assessment.document_id
        if (
            content_sha256 is None or document_id is None
        ):  # unreachable: fingerprint implies both
            return self._verification_required(
                tx, execution_id, key, fingerprint, assessment
            )
        view = assessment.view
        evidence = (
            ()
            if view is None
            else tuple(view.evidence[name] for name in self._policy.required_fields)
        )
        verification_run_id = None if view is None else view.verification_run_id

        common: _CommonReportFields = {
            "execution_id": execution_id,
            "policy_version": self._policy.version,
            "idempotency_key": key,
            "request_fingerprint": fingerprint,
            "document_id": document_id,
            "content_sha256": content_sha256,
            "business_identity": identity,
            "candidate_facts": facts,
            "verification_run_id": verification_run_id,
            "evidence": evidence,
        }

        # 3. Exact file identity has precedence over business identity.
        same_file = tx.find_record_by_content_hash(content_sha256)
        if same_file is not None:
            if same_file.identity.digest != identity.digest:
                return self._finish(
                    tx,
                    key,
                    fingerprint,
                    DeduplicationReport(
                        **common,
                        idempotency_outcome=IdempotencyOutcome.FIRST_EXECUTION,
                        classification=DuplicateClassification.CONFLICTING_DUPLICATE,
                        reason_codes=(
                            "IDENTICAL_CONTENT_HASH",
                            "IDENTICAL_FILE_DIFFERENT_VERIFIED_IDENTITY",
                        ),
                        explanation=(
                            "the file is already registered but its verified business identity differs "
                            "from the registered one; the registry is not modified"
                        ),
                        existing_record_id=same_file.record_id,
                        existing_document_id=same_file.document_id,
                        registered=False,
                        registry_size_after=tx.record_count(),
                    ),
                )
            return self._finish(
                tx,
                key,
                fingerprint,
                DeduplicationReport(
                    **common,
                    idempotency_outcome=IdempotencyOutcome.FIRST_EXECUTION,
                    classification=DuplicateClassification.EXACT_FILE_DUPLICATE,
                    reason_codes=("IDENTICAL_CONTENT_HASH",),
                    explanation=(
                        "the same document bytes are already registered; the filename is not part of identity"
                    ),
                    existing_record_id=same_file.record_id,
                    existing_document_id=same_file.document_id,
                    registered=False,
                    registry_size_after=tx.record_count(),
                ),
            )

        # 4. Business identity.
        same_identity = tx.find_record_by_identity(identity.digest)
        if same_identity is not None:
            conflicts = compare_facts(same_identity.facts, facts)
            if conflicts:
                return self._finish(
                    tx,
                    key,
                    fingerprint,
                    DeduplicationReport(
                        **common,
                        idempotency_outcome=IdempotencyOutcome.FIRST_EXECUTION,
                        classification=DuplicateClassification.CONFLICTING_DUPLICATE,
                        reason_codes=(
                            "SAME_BUSINESS_IDENTITY_CONFLICTING_DATA",
                            *(
                                f"CONFLICT_{item.field_name.upper()}"
                                for item in conflicts
                            ),
                        ),
                        explanation=(
                            "a different document carries the same business identity with conflicting "
                            "verified values; the existing record is not overwritten"
                        ),
                        existing_record_id=same_identity.record_id,
                        existing_document_id=same_identity.document_id,
                        conflicts=tuple(conflicts),
                        registered=False,
                        registry_size_after=tx.record_count(),
                    ),
                )
            return self._finish(
                tx,
                key,
                fingerprint,
                DeduplicationReport(
                    **common,
                    idempotency_outcome=IdempotencyOutcome.FIRST_EXECUTION,
                    classification=DuplicateClassification.BUSINESS_DUPLICATE,
                    reason_codes=("SAME_BUSINESS_IDENTITY_EQUIVALENT_DATA",),
                    explanation=(
                        "a different document carries the same business identity and equivalent verified "
                        "values"
                    ),
                    existing_record_id=same_identity.record_id,
                    existing_document_id=same_identity.document_id,
                    registered=False,
                    registry_size_after=tx.record_count(),
                ),
            )

        # 5. New invoice: the only outcome that mutates the registry.
        record = InvoiceRecord(
            record_id=uuid.uuid4().hex,
            content_sha256=content_sha256,
            document_id=document_id,
            identity=identity,
            facts=facts,
            verification_run_id=verification_run_id
            if verification_run_id is not None
            else "unavailable",
            registered_by_execution_id=execution_id,
            registered_with_idempotency_key=key,
            evidence=evidence,
        )
        tx.add_record(record)
        return self._finish(
            tx,
            key,
            fingerprint,
            DeduplicationReport(
                **common,
                idempotency_outcome=IdempotencyOutcome.FIRST_EXECUTION,
                classification=DuplicateClassification.NEW_INVOICE,
                reason_codes=("NEW_BUSINESS_IDENTITY",),
                explanation="no registered record shares this file or this verified business identity",
                registered_record_id=record.record_id,
                registered=True,
                registry_size_after=tx.record_count(),
            ),
        )

    # ----------------------------------------------------------------- helpers

    def _verified_values(
        self, assessment: DocumentAssessment
    ) -> Mapping[str, str | Decimal] | None:
        """Values usable for identity: only those from a gate-verified view.

        Returns ``None`` when the gate reported findings, when no view exists, or
        when the view lacks a required value or its evidence. A damaged view is
        therefore an explicit ``VERIFICATION_REQUIRED`` and never a ``KeyError``.
        """

        if assessment.findings or assessment.view is None:
            return None
        view = assessment.view
        if any(
            name not in view.values or name not in view.evidence
            for name in self._policy.required_fields
        ):
            return None
        return view.values

    @staticmethod
    def _finish(
        tx: RegistryTransaction,
        key: str,
        fingerprint: str,
        report: DeduplicationReport,
    ) -> DeduplicationReport:
        if report.classification in TERMINAL_CLASSIFICATIONS:
            tx.store_execution(
                StoredExecution(
                    idempotency_key=key,
                    request_fingerprint=fingerprint,
                    report=report,
                )
            )
        return report

    @staticmethod
    def _replay(
        tx: RegistryTransaction, execution_id: str, stored: StoredExecution
    ) -> DeduplicationReport:
        original = stored.report
        return original.model_copy(
            update={
                "execution_id": execution_id,
                "idempotency_outcome": IdempotencyOutcome.REPLAYED,
                "original_execution_id": original.execution_id,
                "reason_codes": (*original.reason_codes, "IDEMPOTENT_REPLAY"),
                "registered": False,
                "registry_size_after": tx.record_count(),
            }
        )

    def _key_conflict(
        self,
        tx: RegistryTransaction,
        execution_id: str,
        key: str,
        fingerprint: str,
        assessment: DocumentAssessment,
        stored: StoredExecution,
    ) -> DeduplicationReport:
        return DeduplicationReport(
            execution_id=execution_id,
            policy_version=self._policy.version,
            idempotency_key=key,
            request_fingerprint=fingerprint,
            idempotency_outcome=IdempotencyOutcome.KEY_CONFLICT,
            original_execution_id=stored.report.execution_id,
            classification=DuplicateClassification.IDEMPOTENCY_CONFLICT,
            reason_codes=("IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST",),
            explanation=(
                "this idempotency key already holds the result of a different request; "
                "nothing was classified or registered"
            ),
            document_id=assessment.document_id,
            content_sha256=assessment.content_sha256,
            registered=False,
            registry_size_after=tx.record_count(),
        )

    def _verification_required(
        self,
        tx: RegistryTransaction,
        execution_id: str,
        key: str,
        fingerprint: str | None,
        assessment: DocumentAssessment,
    ) -> DeduplicationReport:
        findings = self._findings(assessment)
        return DeduplicationReport(
            execution_id=execution_id,
            policy_version=self._policy.version,
            idempotency_key=key,
            request_fingerprint=fingerprint,
            idempotency_outcome=IdempotencyOutcome.NOT_RECORDED,
            classification=DuplicateClassification.VERIFICATION_REQUIRED,
            reason_codes=(
                "VERIFIED_INVOICE_REQUIRED",
                *sorted({item.reason_code for item in findings}),
            ),
            explanation=(
                "required identity and comparison values are not independently verified; "
                "nothing was registered and the idempotency key was not consumed"
            ),
            document_id=assessment.document_id,
            content_sha256=assessment.content_sha256,
            input_findings=tuple(findings),
            registered=False,
            registry_size_after=tx.record_count(),
        )

    def _unverified_without_fingerprint(
        self, execution_id: str, key: str, assessment: DocumentAssessment
    ) -> DeduplicationReport:
        findings = self._findings(assessment)
        return DeduplicationReport(
            execution_id=execution_id,
            policy_version=self._policy.version,
            idempotency_key=key,
            idempotency_outcome=IdempotencyOutcome.NOT_RECORDED,
            classification=DuplicateClassification.VERIFICATION_REQUIRED,
            reason_codes=(
                "VERIFIED_INVOICE_REQUIRED",
                *sorted({item.reason_code for item in findings}),
            ),
            explanation=(
                "no ingested document identity exists, so no request fingerprint can be derived; "
                "nothing was registered and the idempotency key was not consumed"
            ),
            input_findings=tuple(findings),
            registered=False,
            registry_size_after=self._safe_count(),
        )

    def _failed_report(
        self,
        execution_id: str,
        key: str,
        fingerprint: str | None,
        assessment: DocumentAssessment,
        error: RegistryError,
    ) -> DeduplicationReport:
        return DeduplicationReport(
            execution_id=execution_id,
            policy_version=self._policy.version,
            idempotency_key=key,
            request_fingerprint=fingerprint,
            idempotency_outcome=IdempotencyOutcome.NOT_RECORDED,
            classification=DuplicateClassification.DEDUPLICATION_FAILED,
            reason_codes=("REGISTRY_FAILURE", type(error).__name__),
            explanation=(
                "the registry failed; nothing was registered or stored and the idempotency key "
                "was not consumed, so the request may be retried"
            ),
            document_id=assessment.document_id,
            content_sha256=assessment.content_sha256,
            registered=False,
            registry_size_after=None,
        )

    def _safe_count(self) -> int | None:
        try:
            return self._registry.record_count()
        except RegistryError:
            return None

    @staticmethod
    def _findings(assessment: DocumentAssessment) -> list[InputFinding]:
        if assessment.findings:
            return list(assessment.findings)
        return [
            InputFinding(
                category=FindingCategory.SOURCE_VERIFICATION,
                document_role=DocumentRole.INVOICE,
                reason_code="VERIFIED_VIEW_INCOMPLETE",
                explanation="the verified input gate produced no verified view and no findings",
            )
        ]
