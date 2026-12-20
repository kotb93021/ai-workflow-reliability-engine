"""Business validation result models (REQ-016 to REQ-018).

Passing business rules means an invoice may continue through the workflow.
It is never financial approval and never a payment action. These models
record in-memory results only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from awre.schemas.types import NonEmptyStr, Sha256Hex


class RuleStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"


class BusinessOutcome(str, Enum):
    BUSINESS_RULES_PASSED = "BUSINESS_RULES_PASSED"
    BUSINESS_EXCEPTION = "BUSINESS_EXCEPTION"
    SOURCE_VERIFICATION_REQUIRED = "SOURCE_VERIFICATION_REQUIRED"
    VALIDATION_FAILED = "VALIDATION_FAILED"


class FindingCategory(str, Enum):
    """Why the verified input gate did not pass."""

    STRUCTURAL = "STRUCTURAL"
    SOURCE_VERIFICATION = "SOURCE_VERIFICATION"


class DocumentRole(str, Enum):
    CONTRACT = "contract"
    INVOICE = "invoice"


class EvidenceReference(BaseModel):
    """Pointer from a rule result to independently located verification evidence."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    document_role: DocumentRole
    document_id: NonEmptyStr
    content_sha256: Sha256Hex
    field_name: NonEmptyStr
    verification_run_id: NonEmptyStr
    verification_rule_id: NonEmptyStr
    verification_status: NonEmptyStr
    original_extracted_value: NonEmptyStr
    page_number: int = Field(ge=1)
    source_start_offset: int = Field(ge=0)
    source_end_offset: int = Field(ge=0)
    original_quote: str


class InputFinding(BaseModel):
    """A reason the verified input gate rejected or blocked an input."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    category: FindingCategory
    document_role: DocumentRole | None = None
    field_name: str | None = None
    reason_code: NonEmptyStr
    explanation: NonEmptyStr


class BusinessRuleResult(BaseModel):
    """Outcome of one business rule for one contract and invoice pair."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    rule_id: NonEmptyStr
    rule_version: NonEmptyStr
    status: RuleStatus
    reason_code: NonEmptyStr
    explanation: NonEmptyStr
    expected_value: str | None = None
    observed_value: str | None = None
    monetary_discrepancy: Decimal | None = None
    contract_document_id: str | None = None
    invoice_document_id: str | None = None
    evidence: list[EvidenceReference] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_result(self) -> BusinessRuleResult:
        if self.monetary_discrepancy is not None:
            if self.rule_id != "RULE-004" or self.status is not RuleStatus.FAIL:
                raise ValueError(
                    "a monetary discrepancy is only valid on a failed RULE-004"
                )
        if self.status in {RuleStatus.PASS, RuleStatus.FAIL} and not self.evidence:
            raise ValueError("evaluated rule results require evidence references")
        return self


class BusinessValidationReport(BaseModel):
    """In-memory business validation result for one contract and invoice pair."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    validation_run_id: NonEmptyStr
    policy_version: NonEmptyStr
    outcome: BusinessOutcome
    rule_results: list[BusinessRuleResult]
    input_findings: list[InputFinding]
    contract_document_id: str | None = None
    invoice_document_id: str | None = None
    contract_content_sha256: str | None = None
    invoice_content_sha256: str | None = None
    contract_foundation_outcome: str | None = None
    invoice_foundation_outcome: str | None = None
    contract_extracted_values: dict[str, str | None] = Field(default_factory=dict)
    invoice_extracted_values: dict[str, str | None] = Field(default_factory=dict)
    financial_approval: Literal[False] = False
    payment_action: Literal[False] = False

    @model_validator(mode="after")
    def validate_outcome_consistency(self) -> BusinessValidationReport:
        statuses = [item.status for item in self.rule_results]
        if self.outcome is BusinessOutcome.BUSINESS_RULES_PASSED:
            if self.input_findings or any(
                status is not RuleStatus.PASS for status in statuses
            ):
                raise ValueError(
                    "BUSINESS_RULES_PASSED requires all rules to pass and no findings"
                )
            if not statuses:
                raise ValueError("BUSINESS_RULES_PASSED requires evaluated rules")
        elif self.outcome is BusinessOutcome.BUSINESS_EXCEPTION:
            if self.input_findings:
                raise ValueError("BUSINESS_EXCEPTION cannot carry input findings")
            if RuleStatus.FAIL not in statuses:
                raise ValueError("BUSINESS_EXCEPTION requires at least one failed rule")
        else:
            if not self.input_findings:
                raise ValueError("blocked outcomes require at least one input finding")
            if any(status is not RuleStatus.BLOCKED for status in statuses):
                raise ValueError("blocked outcomes require every rule to be BLOCKED")
            categories = {item.category for item in self.input_findings}
            if self.outcome is BusinessOutcome.VALIDATION_FAILED:
                if FindingCategory.STRUCTURAL not in categories:
                    raise ValueError("VALIDATION_FAILED requires a structural finding")
            elif FindingCategory.STRUCTURAL in categories:
                raise ValueError("structural findings require VALIDATION_FAILED")
        return self

    @property
    def may_continue_workflow(self) -> bool:
        """True only when all business rules passed. This is not approval."""

        return self.outcome is BusinessOutcome.BUSINESS_RULES_PASSED

    @property
    def human_review_required(self) -> bool:
        return self.outcome is not BusinessOutcome.BUSINESS_RULES_PASSED

    def rule(self, rule_id: str) -> BusinessRuleResult:
        for item in self.rule_results:
            if item.rule_id == rule_id:
                return item
        raise KeyError(rule_id)


@dataclass(frozen=True)
class VerifiedDocument:
    """Canonical typed values of one document that passed the verified input gate."""

    role: DocumentRole
    document_id: str
    content_sha256: str
    verification_run_id: str
    values: dict[str, str | Decimal] = field(default_factory=dict)
    evidence: dict[str, EvidenceReference] = field(default_factory=dict)
