"""Demonstration business policy ``business-policy-v1`` (REQ-017).

This is a synthetic policy that exercises the architecture. It is not a
universal invoicing rule. In particular the exact-match amount rule makes no
assumption about partial payments, taxes, installments, or amendments.

Rules receive only ``VerifiedDocument`` values that already passed the
verified input gate. They never re-read source text, never call a provider,
and never convert currencies.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from decimal import Decimal

from awre.business.models import (
    BusinessRuleResult,
    EvidenceReference,
    InputFinding,
    RuleStatus,
    VerifiedDocument,
)

BUSINESS_POLICY_VERSION = "business-policy-v1"
RULE_VERSION = "v1"

RULE_CONTRACT_REFERENCE = "RULE-001"
RULE_VENDOR_IDENTITY = "RULE-002"
RULE_CURRENCY = "RULE-003"
RULE_AMOUNT = "RULE-004"
RULE_COMPLETENESS = "RULE-005"

RULE_IDS = (
    RULE_CONTRACT_REFERENCE,
    RULE_VENDOR_IDENTITY,
    RULE_CURRENCY,
    RULE_AMOUNT,
    RULE_COMPLETENESS,
)

CONTRACT_REQUIRED_FIELDS = ("contract_id", "vendor_name", "currency", "total_value")
INVOICE_REQUIRED_FIELDS = (
    "invoice_id",
    "vendor_name",
    "contract_reference",
    "currency",
    "total_amount",
)

# Reason codes that indicate required information is incomplete or unverified
# for a field (as opposed to a document-level problem).
FIELD_LEVEL_FINDING_CODES = frozenset(
    {
        "REQUIRED_FIELD_MISSING",
        "FIELD_UNCERTAIN",
        "EVIDENCE_CONTRADICTED",
        "EVIDENCE_AMBIGUOUS",
        "FIELD_NOT_VERIFIED",
        "FIELD_EVIDENCE_MISSING",
        "FIELD_VALUE_INCONSISTENT",
        "VERIFIED_VIEW_INCOMPLETE",
    }
)


@dataclass(frozen=True)
class BusinessPolicy:
    version: str = BUSINESS_POLICY_VERSION
    contract_required_fields: tuple[str, ...] = CONTRACT_REQUIRED_FIELDS
    invoice_required_fields: tuple[str, ...] = INVOICE_REQUIRED_FIELDS


DEFAULT_POLICY = BusinessPolicy()


def normalize_vendor(value: str) -> str:
    """Documented vendor normalization: Unicode NFC, whitespace collapse, case folding.

    Nothing else is changed. Punctuation, legal suffixes, abbreviations, and
    spelling are significant, so near matches are not accepted.
    """

    return " ".join(unicodedata.normalize("NFC", value).split()).casefold()


def normalize_reference(value: str) -> str:
    """Documented identifier normalization: trim and collapse whitespace. Case-sensitive."""

    return " ".join(value.split())


def _text(value: str | Decimal) -> str:
    if isinstance(value, Decimal):
        return format(value, "f")
    return value


def _evidence(
    names: tuple[tuple[VerifiedDocument, str], ...],
) -> list[EvidenceReference]:
    return [document.evidence[field_name] for document, field_name in names]


def _result(
    *,
    rule_id: str,
    status: RuleStatus,
    reason_code: str,
    explanation: str,
    contract: VerifiedDocument | None,
    invoice: VerifiedDocument | None,
    expected: str | None = None,
    observed: str | None = None,
    discrepancy: Decimal | None = None,
    evidence: list[EvidenceReference] | None = None,
) -> BusinessRuleResult:
    return BusinessRuleResult(
        rule_id=rule_id,
        rule_version=RULE_VERSION,
        status=status,
        reason_code=reason_code,
        explanation=explanation,
        expected_value=expected,
        observed_value=observed,
        monetary_discrepancy=discrepancy,
        contract_document_id=None if contract is None else contract.document_id,
        invoice_document_id=None if invoice is None else invoice.document_id,
        evidence=[] if evidence is None else evidence,
    )


def rule_contract_reference(
    contract: VerifiedDocument, invoice: VerifiedDocument
) -> BusinessRuleResult:
    expected = _text(contract.values["contract_id"])
    observed = _text(invoice.values["contract_reference"])
    matches = normalize_reference(expected) == normalize_reference(observed)
    return _result(
        rule_id=RULE_CONTRACT_REFERENCE,
        status=RuleStatus.PASS if matches else RuleStatus.FAIL,
        reason_code="CONTRACT_REFERENCE_MATCHES"
        if matches
        else "CONTRACT_REFERENCE_MISMATCH",
        explanation=(
            "invoice contract reference equals the verified contract identifier"
            if matches
            else "invoice contract reference differs from the verified contract identifier"
        ),
        contract=contract,
        invoice=invoice,
        expected=expected,
        observed=observed,
        evidence=_evidence(
            ((contract, "contract_id"), (invoice, "contract_reference"))
        ),
    )


def rule_vendor_identity(
    contract: VerifiedDocument, invoice: VerifiedDocument
) -> BusinessRuleResult:
    expected = _text(contract.values["vendor_name"])
    observed = _text(invoice.values["vendor_name"])
    matches = normalize_vendor(expected) == normalize_vendor(observed)
    return _result(
        rule_id=RULE_VENDOR_IDENTITY,
        status=RuleStatus.PASS if matches else RuleStatus.FAIL,
        reason_code="VENDOR_MATCHES" if matches else "VENDOR_MISMATCH",
        explanation=(
            "invoice vendor equals the contract vendor after documented normalization "
            "(NFC, whitespace collapse, case folding)"
            if matches
            else "invoice vendor differs from the contract vendor after documented normalization; "
            "fuzzy matching is not applied"
        ),
        contract=contract,
        invoice=invoice,
        expected=expected,
        observed=observed,
        evidence=_evidence(((contract, "vendor_name"), (invoice, "vendor_name"))),
    )


def rule_currency(
    contract: VerifiedDocument, invoice: VerifiedDocument
) -> BusinessRuleResult:
    expected = _text(contract.values["currency"])
    observed = _text(invoice.values["currency"])
    matches = expected == observed
    return _result(
        rule_id=RULE_CURRENCY,
        status=RuleStatus.PASS if matches else RuleStatus.FAIL,
        reason_code="CURRENCY_MATCHES" if matches else "CURRENCY_MISMATCH",
        explanation=(
            "invoice currency equals the contract currency"
            if matches
            else "invoice currency differs from the contract currency; no conversion is attempted"
        ),
        contract=contract,
        invoice=invoice,
        expected=expected,
        observed=observed,
        evidence=_evidence(((contract, "currency"), (invoice, "currency"))),
    )


def rule_amount(
    contract: VerifiedDocument,
    invoice: VerifiedDocument,
    currency_result: BusinessRuleResult,
) -> BusinessRuleResult:
    contract_amount = contract.values["total_value"]
    invoice_amount = invoice.values["total_amount"]
    if not isinstance(contract_amount, Decimal) or not isinstance(
        invoice_amount, Decimal
    ):
        raise TypeError("RULE-004 requires Decimal amounts")
    expected = format(contract_amount, "f")
    observed = format(invoice_amount, "f")
    evidence = _evidence(((contract, "total_value"), (invoice, "total_amount")))
    if currency_result.status is not RuleStatus.PASS:
        return _result(
            rule_id=RULE_AMOUNT,
            status=RuleStatus.BLOCKED,
            reason_code="AMOUNT_NOT_COMPARABLE_CURRENCY_MISMATCH",
            explanation=(
                "amounts are in different currencies and are not compared; "
                "no currency conversion is attempted"
            ),
            contract=contract,
            invoice=invoice,
            expected=expected,
            observed=observed,
            evidence=evidence,
        )
    if invoice_amount == contract_amount:
        return _result(
            rule_id=RULE_AMOUNT,
            status=RuleStatus.PASS,
            reason_code="AMOUNT_MATCHES",
            explanation="invoice amount equals the contractual amount (exact-match demonstration policy)",
            contract=contract,
            invoice=invoice,
            expected=expected,
            observed=observed,
            evidence=evidence,
        )
    discrepancy = invoice_amount - contract_amount
    over = discrepancy > 0
    return _result(
        rule_id=RULE_AMOUNT,
        status=RuleStatus.FAIL,
        reason_code="AMOUNT_OVERBILLED" if over else "AMOUNT_UNDERBILLED",
        explanation=(
            f"invoice amount {observed} is {'above' if over else 'below'} the contractual amount "
            f"{expected} by {format(abs(discrepancy), 'f')} "
            "(signed discrepancy is invoice minus contract)"
        ),
        contract=contract,
        invoice=invoice,
        expected=expected,
        observed=observed,
        discrepancy=discrepancy,
        evidence=evidence,
    )


def rule_completeness(
    policy: BusinessPolicy, contract: VerifiedDocument, invoice: VerifiedDocument
) -> BusinessRuleResult:
    evidence: list[EvidenceReference] = []
    for document, required in (
        (contract, policy.contract_required_fields),
        (invoice, policy.invoice_required_fields),
    ):
        evidence.extend(document.evidence[name] for name in required)
    return _result(
        rule_id=RULE_COMPLETENESS,
        status=RuleStatus.PASS,
        reason_code="REQUIRED_INFORMATION_COMPLETE",
        explanation="every policy-required field is present and independently verified in both documents",
        contract=contract,
        invoice=invoice,
        expected="contract: "
        + ", ".join(policy.contract_required_fields)
        + "; invoice: "
        + ", ".join(policy.invoice_required_fields),
        observed="all required fields present and VERIFIED",
        evidence=evidence,
    )


def evaluate_rules(
    policy: BusinessPolicy, contract: VerifiedDocument, invoice: VerifiedDocument
) -> list[BusinessRuleResult]:
    """Evaluate every rule so all relevant failures are reported together."""

    reference = rule_contract_reference(contract, invoice)
    vendor = rule_vendor_identity(contract, invoice)
    currency = rule_currency(contract, invoice)
    amount = rule_amount(contract, invoice, currency)
    completeness = rule_completeness(policy, contract, invoice)
    return [reference, vendor, currency, amount, completeness]


def blocked_results(
    *,
    contract_document_id: str | None,
    invoice_document_id: str | None,
    findings: list[InputFinding],
) -> list[BusinessRuleResult]:
    """Return a BLOCKED result for every rule when the input gate did not pass."""

    field_level = any(
        item.reason_code in FIELD_LEVEL_FINDING_CODES for item in findings
    )
    summary = "; ".join(sorted({item.reason_code for item in findings}))
    results: list[BusinessRuleResult] = []
    for rule_id in RULE_IDS:
        if rule_id == RULE_COMPLETENESS and field_level:
            reason = "REQUIRED_INFORMATION_INCOMPLETE"
            explanation = (
                "required information is missing or not independently verified; "
                f"findings: {summary}"
            )
        else:
            reason = "BLOCKED_BY_INPUT_GATE"
            explanation = f"rule not evaluated because the verified input gate did not pass; findings: {summary}"
        results.append(
            BusinessRuleResult(
                rule_id=rule_id,
                rule_version=RULE_VERSION,
                status=RuleStatus.BLOCKED,
                reason_code=reason,
                explanation=explanation,
                contract_document_id=contract_document_id,
                invoice_document_id=invoice_document_id,
            )
        )
    return results
