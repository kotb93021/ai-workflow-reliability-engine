"""Business validation orchestration (REQ-016 to REQ-018).

Consumes the results of two ``FoundationPipeline`` runs: one contract and one
invoice. It does not call a provider, parse documents, store anything, or
duplicate field-level semantic verification. It never approves or pays.
"""

from __future__ import annotations

import uuid
from typing import TypedDict

from awre.business.gate import GateResult, run_gate
from awre.business.models import (
    BusinessOutcome,
    BusinessValidationReport,
    DocumentRole,
    FindingCategory,
    InputFinding,
    RuleStatus,
)
from awre.business.rules import (
    DEFAULT_POLICY,
    BusinessPolicy,
    blocked_results,
    evaluate_rules,
)
from awre.pipeline.models import PipelineResult


class _CommonReportFields(TypedDict):
    validation_run_id: str
    policy_version: str
    contract_document_id: str | None
    invoice_document_id: str | None
    contract_content_sha256: str | None
    invoice_content_sha256: str | None
    contract_foundation_outcome: str | None
    invoice_foundation_outcome: str | None
    contract_extracted_values: dict[str, str | None]
    invoice_extracted_values: dict[str, str | None]


def _blocked_outcome_for(findings: list[InputFinding]) -> BusinessOutcome:
    if any(item.category is FindingCategory.STRUCTURAL for item in findings):
        return BusinessOutcome.VALIDATION_FAILED
    return BusinessOutcome.SOURCE_VERIFICATION_REQUIRED


class BusinessValidationService:
    """Validate one invoice against one contract under a documented business policy."""

    def __init__(self, policy: BusinessPolicy | None = None) -> None:
        self._policy = DEFAULT_POLICY if policy is None else policy

    @property
    def policy_version(self) -> str:
        """Version of the business policy this service applies (read-only)."""

        return self._policy.version

    def _view_integrity_findings(self, gate: GateResult) -> list[InputFinding]:
        findings: list[InputFinding] = []
        for role, assessment, required in (
            (
                DocumentRole.CONTRACT,
                gate.contract,
                self._policy.contract_required_fields,
            ),
            (DocumentRole.INVOICE, gate.invoice, self._policy.invoice_required_fields),
        ):
            view = assessment.view
            if view is None:
                findings.append(
                    InputFinding(
                        category=FindingCategory.SOURCE_VERIFICATION,
                        document_role=role,
                        reason_code="VERIFIED_VIEW_INCOMPLETE",
                        explanation="no verified view is available for this document",
                    )
                )
                continue
            for name in required:
                if name not in view.values or name not in view.evidence:
                    findings.append(
                        InputFinding(
                            category=FindingCategory.SOURCE_VERIFICATION,
                            document_role=role,
                            field_name=name,
                            reason_code="VERIFIED_VIEW_INCOMPLETE",
                            explanation="the verified view lacks a required value or its evidence",
                        )
                    )
        return findings

    @staticmethod
    def _blocked_report(
        common: _CommonReportFields, gate: GateResult, findings: list[InputFinding]
    ) -> BusinessValidationReport:
        return BusinessValidationReport(
            **common,
            outcome=_blocked_outcome_for(findings),
            rule_results=blocked_results(
                contract_document_id=gate.contract.document_id,
                invoice_document_id=gate.invoice.document_id,
                findings=findings,
            ),
            input_findings=findings,
        )

    def validate(
        self,
        contract_result: PipelineResult,
        invoice_result: PipelineResult,
    ) -> BusinessValidationReport:
        gate = run_gate(
            contract_result,
            invoice_result,
            contract_required=self._policy.contract_required_fields,
            invoice_required=self._policy.invoice_required_fields,
        )
        common: _CommonReportFields = {
            "validation_run_id": uuid.uuid4().hex,
            "policy_version": self._policy.version,
            "contract_document_id": gate.contract.document_id,
            "invoice_document_id": gate.invoice.document_id,
            "contract_content_sha256": gate.contract.content_sha256,
            "invoice_content_sha256": gate.invoice.content_sha256,
            "contract_foundation_outcome": gate.contract.foundation_outcome,
            "invoice_foundation_outcome": gate.invoice.foundation_outcome,
            "contract_extracted_values": dict(gate.contract.extracted_values),
            "invoice_extracted_values": dict(gate.invoice.extracted_values),
        }

        if not gate.passed:
            findings = gate.findings
            if not findings:
                # The gate neither passed nor explained why. That is an internal
                # inconsistency. It is reported as an explicit blocked outcome and
                # never becomes a pass or an unhandled exception.
                findings = [
                    InputFinding(
                        category=FindingCategory.SOURCE_VERIFICATION,
                        reason_code="VERIFIED_VIEW_INCOMPLETE",
                        explanation="the verified input gate returned neither findings nor verified views",
                    )
                ]
            return self._blocked_report(common, gate, findings)

        # Second line of defense: never evaluate a rule on a view that lacks a
        # required verified value or its evidence. This is reported as an explicit
        # blocked outcome instead of surfacing as a KeyError from a rule function.
        integrity = self._view_integrity_findings(gate)
        if integrity:
            return self._blocked_report(common, gate, integrity)

        contract_view = gate.contract.view
        invoice_view = gate.invoice.view
        if (
            contract_view is None or invoice_view is None
        ):  # unreachable after the check above
            return self._blocked_report(
                common, gate, self._view_integrity_findings(gate)
            )
        results = evaluate_rules(self._policy, contract_view, invoice_view)
        failed = any(item.status is RuleStatus.FAIL for item in results)
        return BusinessValidationReport(
            **common,
            outcome=(
                BusinessOutcome.BUSINESS_EXCEPTION
                if failed
                else BusinessOutcome.BUSINESS_RULES_PASSED
            ),
            rule_results=results,
            input_findings=[],
        )
