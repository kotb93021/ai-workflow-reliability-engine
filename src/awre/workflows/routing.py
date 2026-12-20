"""Centralized, versioned routing policy ``workflow-policy-v1`` (REQ-023).

``decide`` is a pure function. It maps the observed outcomes of the components
to exactly one routing outcome. The first matching rule wins, and the order of
the checks below is the documented precedence:

 1. unexpected component error                    -> PROCESSING_FAILED
 2. ingestion failure of either document          -> PROCESSING_FAILED
 3. provider failure of either document           -> RETRYABLE_FAILURE or PROCESSING_FAILED
 4. business gate: structural failure             -> PROCESSING_FAILED
 5. business gate: source verification required   -> SOURCE_VERIFICATION_REQUIRED
 6. business outcome unknown                      -> PROCESSING_FAILED (fail closed)
 7. deduplication missing or unknown              -> PROCESSING_FAILED (fail closed)
 8. deduplication registry failure                -> RETRYABLE_FAILURE
 9. deduplication verification required           -> SOURCE_VERIFICATION_REQUIRED
10. deduplication key conflict                    -> IDEMPOTENCY_CONFLICT
11. conflicting duplicate                         -> DUPLICATE_CONFLICT
12. exact-file or business duplicate              -> DUPLICATE_BLOCKED
13. new invoice, business exception               -> BUSINESS_EXCEPTION
14. new invoice, business rules passed            -> READY_FOR_HUMAN_REVIEW

(Idempotent replay and workflow key conflicts are decided by the service before
any component runs, from the ledger, and are not part of this function.)

Anything that does not match a known value falls through to PROCESSING_FAILED.
There is no default branch that routes to READY_FOR_HUMAN_REVIEW.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from awre.business import BusinessOutcome, DocumentRole, InputFinding, RuleStatus
from awre.deduplication import DuplicateClassification
from awre.workflows.decisions import ExceptionCategory, disposition_for
from awre.workflows.models import ExceptionInfo
from awre.workflows.states import RoutingOutcome, WorkflowStage

_AMBIGUOUS_CODES = frozenset({"EVIDENCE_AMBIGUOUS", "FIELD_UNCERTAIN"})
_MISSING_CODES = frozenset({"REQUIRED_FIELD_MISSING", "EXTRACTION_INCOMPLETE"})
_ROLLUP_CODES = frozenset(
    {"VERIFICATION_NOT_VERIFIED", "FOUNDATION_OUTCOME_NOT_VERIFIED"}
)


@dataclass(frozen=True)
class DocumentFailure:
    """A failure of one stage for one document, as observed. Carries no provider message."""

    role: DocumentRole
    stage: WorkflowStage
    category: ExceptionCategory
    reason_code: str


@dataclass(frozen=True)
class RoutingInputs:
    """Everything ``decide`` may look at. All fields are observed facts."""

    component_error: tuple[WorkflowStage, str] | None = None
    ingestion_failures: Sequence[DocumentFailure] = ()
    provider_failures: Sequence[DocumentFailure] = ()
    business_report: Any = None
    deduplication_report: Any = None


@dataclass(frozen=True)
class RoutingDecision:
    outcome: RoutingOutcome
    reason_codes: tuple[str, ...]
    exception: ExceptionInfo | None
    source_stage: WorkflowStage


def make_exception(
    category: ExceptionCategory,
    stage: WorkflowStage,
    reason_code: str,
    subject: DocumentRole | None = None,
) -> ExceptionInfo:
    disposition = disposition_for(category, reason_code)
    return ExceptionInfo(
        category=category,
        source_stage=stage,
        subject=subject,
        reason_code=reason_code,
        retryable=disposition.retryable,
        requires_intervention=disposition.requires_intervention,
    )


def business_outcome_of(report: Any) -> BusinessOutcome | None:
    value = getattr(report, "outcome", None)
    return value if isinstance(value, BusinessOutcome) else None


def classification_of(report: Any) -> DuplicateClassification | None:
    value = getattr(report, "classification", None)
    return value if isinstance(value, DuplicateClassification) else None


def may_continue_to_deduplication(report: Any) -> bool:
    """Duplicate classification runs only when both documents passed the verified-input gate.

    The business gate reports ``BUSINESS_RULES_PASSED`` or ``BUSINESS_EXCEPTION`` only
    when both documents satisfy the source-verification and structural requirements.
    Any other or unknown outcome means "do not classify".
    """

    return business_outcome_of(report) in {
        BusinessOutcome.BUSINESS_RULES_PASSED,
        BusinessOutcome.BUSINESS_EXCEPTION,
    }


def _unique(codes: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(codes))


def _failure(
    reason_code: str,
    stage: WorkflowStage,
    category: ExceptionCategory = ExceptionCategory.REGISTRY_OR_INTERNAL_FAILURE,
    subject: DocumentRole | None = None,
    extra: Sequence[str] = (),
) -> RoutingDecision:
    exception = make_exception(category, stage, reason_code, subject)
    outcome = (
        RoutingOutcome.RETRYABLE_FAILURE
        if exception.retryable
        else RoutingOutcome.PROCESSING_FAILED
    )
    return RoutingDecision(outcome, _unique([reason_code, *extra]), exception, stage)


def _finding_codes(findings: Sequence[InputFinding]) -> list[str]:
    return [
        f"{item.document_role.value if item.document_role else 'case'}:{item.reason_code}"
        for item in findings
    ]


def _verification_category(findings: Sequence[InputFinding]) -> ExceptionCategory:
    """Worst category first: contradicted or unsupported, then ambiguous, then missing.

    Roll-up codes that accompany every verification problem carry no information about
    its kind and are ignored. If nothing specific remains, the category is the most
    cautious one (unsupported or contradicted).
    """

    codes = {item.reason_code for item in findings} - _ROLLUP_CODES
    if not codes or codes - (_AMBIGUOUS_CODES | _MISSING_CODES):
        return ExceptionCategory.UNSUPPORTED_OR_CONTRADICTED_EXTRACTION
    if codes & _AMBIGUOUS_CODES:
        return ExceptionCategory.AMBIGUOUS_EVIDENCE
    return ExceptionCategory.MISSING_INFORMATION


def _verification_decision(
    findings: Sequence[InputFinding], stage: WorkflowStage, extra: Sequence[str] = ()
) -> RoutingDecision:
    category = _verification_category(findings)
    subject = next(
        (item.document_role for item in findings if item.document_role), None
    )
    reason = "SOURCE_VERIFICATION_REQUIRED"
    exception = make_exception(category, stage, reason, subject)
    return RoutingDecision(
        RoutingOutcome.SOURCE_VERIFICATION_REQUIRED,
        _unique([reason, *_finding_codes(findings), *extra]),
        exception,
        stage,
    )


def _business_failure_codes(business_report: Any) -> list[str]:
    if business_outcome_of(business_report) is not BusinessOutcome.BUSINESS_EXCEPTION:
        return []
    return [
        f"{item.rule_id}:{item.reason_code}"
        for item in business_report.rule_results
        if item.status is RuleStatus.FAIL
    ]


def decide(inputs: RoutingInputs) -> RoutingDecision:
    """Return the routing decision for the observed component outcomes."""

    # 1. Unexpected component error.
    if inputs.component_error is not None:
        stage, error_type = inputs.component_error
        return _failure(
            "UNEXPECTED_COMPONENT_ERROR", stage, extra=(f"ERROR_TYPE_{error_type}",)
        )

    # 2. Ingestion failure of either document.
    if inputs.ingestion_failures:
        first = inputs.ingestion_failures[0]
        codes = [
            f"{item.role.value.upper()}_{item.reason_code}"
            for item in inputs.ingestion_failures
        ]
        return RoutingDecision(
            RoutingOutcome.PROCESSING_FAILED,
            _unique(["DOCUMENT_INGESTION_FAILED", *codes]),
            make_exception(first.category, first.stage, first.reason_code, first.role),
            first.stage,
        )

    # 3. Provider failure of either document.
    if inputs.provider_failures:
        failures = list(inputs.provider_failures)
        non_retryable = [
            item for item in failures if not disposition_for(item.category).retryable
        ]
        primary = non_retryable[0] if non_retryable else failures[0]
        codes = [
            f"{item.role.value.upper()}_{item.category.value}" for item in failures
        ]
        return RoutingDecision(
            RoutingOutcome.PROCESSING_FAILED
            if non_retryable
            else RoutingOutcome.RETRYABLE_FAILURE,
            _unique(["PROVIDER_FAILURE", *codes]),
            make_exception(
                primary.category, primary.stage, primary.reason_code, primary.role
            ),
            primary.stage,
        )

    business = inputs.business_report
    business_outcome = business_outcome_of(business)

    # 4. Business gate: structural failure.
    if business_outcome is BusinessOutcome.VALIDATION_FAILED:
        return RoutingDecision(
            RoutingOutcome.PROCESSING_FAILED,
            _unique(
                ["BUSINESS_INPUT_INVALID", *_finding_codes(business.input_findings)]
            ),
            make_exception(
                ExceptionCategory.INVALID_OR_UNSUPPORTED_DOCUMENT,
                WorkflowStage.BUSINESS_VALIDATION,
                "BUSINESS_INPUT_INVALID",
                next(
                    (
                        f.document_role
                        for f in business.input_findings
                        if f.document_role
                    ),
                    None,
                ),
            ),
            WorkflowStage.BUSINESS_VALIDATION,
        )

    # 5. Business gate: source verification required. No duplicate classification.
    if business_outcome is BusinessOutcome.SOURCE_VERIFICATION_REQUIRED:
        return _verification_decision(
            business.input_findings, WorkflowStage.BUSINESS_VALIDATION
        )

    # 6. Unknown business outcome: fail closed.
    if not may_continue_to_deduplication(business):
        return _failure("UNKNOWN_BUSINESS_OUTCOME", WorkflowStage.BUSINESS_VALIDATION)

    # 7. Deduplication missing or unknown: fail closed.
    dedup = inputs.deduplication_report
    classification = classification_of(dedup)
    if dedup is None:
        return _failure("DEDUPLICATION_NOT_EXECUTED", WorkflowStage.DEDUPLICATION)
    if classification is None:
        return _failure("UNKNOWN_DEDUPLICATION_OUTCOME", WorkflowStage.DEDUPLICATION)

    dedup_codes = list(getattr(dedup, "reason_codes", ()))
    business_codes = _business_failure_codes(business)

    # 8. Registry failure inside deduplication.
    if classification is DuplicateClassification.DEDUPLICATION_FAILED:
        return _failure(
            "REGISTRY_FAILURE", WorkflowStage.DEDUPLICATION, extra=dedup_codes
        )

    # 9. Deduplication could not use verified identity values.
    if classification is DuplicateClassification.VERIFICATION_REQUIRED:
        return _verification_decision(
            dedup.input_findings, WorkflowStage.DEDUPLICATION, dedup_codes
        )

    # 10. The invoice-level key is bound to a different request.
    if classification is DuplicateClassification.IDEMPOTENCY_CONFLICT:
        return RoutingDecision(
            RoutingOutcome.IDEMPOTENCY_CONFLICT,
            _unique(["DEDUPLICATION_KEY_CONFLICT", *dedup_codes]),
            make_exception(
                ExceptionCategory.IDEMPOTENCY_CONFLICT,
                WorkflowStage.DEDUPLICATION,
                "DEDUPLICATION_KEY_CONFLICT",
            ),
            WorkflowStage.DEDUPLICATION,
        )

    # 11. Conflicting duplicate. Business findings are preserved next to the conflict.
    if classification is DuplicateClassification.CONFLICTING_DUPLICATE:
        return RoutingDecision(
            RoutingOutcome.DUPLICATE_CONFLICT,
            _unique(["CONFLICTING_DUPLICATE", *dedup_codes, *business_codes]),
            make_exception(
                ExceptionCategory.CONFLICTING_DUPLICATE,
                WorkflowStage.DEDUPLICATION,
                "CONFLICTING_DUPLICATE",
            ),
            WorkflowStage.DEDUPLICATION,
        )

    # 12. Exact-file or business duplicate: blocked, no second record, no second review item.
    if classification in {
        DuplicateClassification.EXACT_FILE_DUPLICATE,
        DuplicateClassification.BUSINESS_DUPLICATE,
    }:
        return RoutingDecision(
            RoutingOutcome.DUPLICATE_BLOCKED,
            _unique(["DUPLICATE_INVOICE", *dedup_codes, *business_codes]),
            make_exception(
                ExceptionCategory.DUPLICATE_INVOICE,
                WorkflowStage.DEDUPLICATION,
                "DUPLICATE_INVOICE",
            ),
            WorkflowStage.DEDUPLICATION,
        )

    if classification is DuplicateClassification.NEW_INVOICE:
        # 13. Verified but business-invalid new invoice. Registered as seen, never accepted.
        if business_outcome is BusinessOutcome.BUSINESS_EXCEPTION:
            return RoutingDecision(
                RoutingOutcome.BUSINESS_EXCEPTION,
                _unique(["BUSINESS_RULE_VIOLATION", *business_codes, *dedup_codes]),
                make_exception(
                    ExceptionCategory.BUSINESS_RULE_VIOLATION,
                    WorkflowStage.BUSINESS_VALIDATION,
                    "BUSINESS_RULE_VIOLATION",
                ),
                WorkflowStage.BUSINESS_VALIDATION,
            )
        # 14. All checks passed. This is a recommendation to review, not an approval.
        if business_outcome is BusinessOutcome.BUSINESS_RULES_PASSED:
            return RoutingDecision(
                RoutingOutcome.READY_FOR_HUMAN_REVIEW,
                _unique(["BUSINESS_RULES_PASSED", *dedup_codes]),
                None,
                WorkflowStage.ROUTING,
            )

    # Anything else is unsupported. Fail closed.
    return _failure("UNSUPPORTED_COMPONENT_OUTCOME", WorkflowStage.ROUTING)


__all__ = [
    "DocumentFailure",
    "RoutingDecision",
    "RoutingInputs",
    "business_outcome_of",
    "classification_of",
    "decide",
    "make_exception",
    "may_continue_to_deduplication",
]
