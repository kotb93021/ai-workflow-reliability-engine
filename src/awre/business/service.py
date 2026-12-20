"""Business validation orchestration (REQ-016 to REQ-018).

Consumes the results of two ``FoundationPipeline`` runs: one contract and one
invoice. It does not call a provider, parse documents, store anything, or
duplicate field-level semantic verification. It never approves or pays.
"""

from __future__ import annotations

import uuid

from awre.business.gate import GateResult, run_gate
from awre.business.models import (
    BusinessOutcome,
    BusinessValidationReport,
    FindingCategory,
    RuleStatus,
)
from awre.business.rules import (
    DEFAULT_POLICY,
    BusinessPolicy,
    blocked_results,
    evaluate_rules,
)
from awre.pipeline.models import PipelineResult


def _blocked_outcome(gate: GateResult) -> BusinessOutcome:
    if any(item.category is FindingCategory.STRUCTURAL for item in gate.findings):
        return BusinessOutcome.VALIDATION_FAILED
    return BusinessOutcome.SOURCE_VERIFICATION_REQUIRED


class BusinessValidationService:
    """Validate one invoice against one contract under a documented business policy."""

    def __init__(self, policy: BusinessPolicy | None = None) -> None:
        self._policy = DEFAULT_POLICY if policy is None else policy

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
        common = {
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
                # The gate produced no findings and no verified view. That is an
                # internal inconsistency and must never become a pass.
                raise RuntimeError("verified input gate returned neither findings nor verified views")
            return BusinessValidationReport(
                **common,
                outcome=_blocked_outcome(gate),
                rule_results=blocked_results(
                    contract_document_id=gate.contract.document_id,
                    invoice_document_id=gate.invoice.document_id,
                    findings=findings,
                ),
                input_findings=findings,
            )

        if gate.contract.view is None or gate.invoice.view is None:
            raise RuntimeError("verified input gate passed without verified views")
        results = evaluate_rules(self._policy, gate.contract.view, gate.invoice.view)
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
