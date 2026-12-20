"""Unit tests for business rules, models, and package boundaries (REQ-017, REQ-018).

Expected values are written literally. Verified documents are built by hand so
each rule is exercised in isolation from ingestion and extraction.
"""

from __future__ import annotations

import ast
import json
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from awre.business import (
    BusinessOutcome,
    BusinessValidationReport,
    DocumentRole,
    EvidenceReference,
    FindingCategory,
    InputFinding,
    RuleStatus,
    normalize_reference,
    normalize_vendor,
)
from awre.business.models import BusinessRuleResult, VerifiedDocument
from awre.business.rules import (
    DEFAULT_POLICY,
    blocked_results,
    evaluate_rules,
    rule_amount,
    rule_contract_reference,
    rule_currency,
    rule_vendor_identity,
)
from awre.extraction.providers.scripted import ScriptedMockProvider, build_mock_payload
from awre.schemas.document import DocumentKind

REPO_ROOT = Path(__file__).resolve().parents[2]
SHA_A = "a" * 64
SHA_B = "b" * 64


def _ref(
    role: DocumentRole, doc_id: str, sha: str, field: str, value: str
) -> EvidenceReference:
    return EvidenceReference(
        document_role=role,
        document_id=doc_id,
        content_sha256=sha,
        field_name=field,
        verification_run_id="run-1",
        verification_rule_id=f"verification-rules-v1:{role.value}:{field}",
        verification_status="VERIFIED",
        original_extracted_value=value,
        page_number=1,
        source_start_offset=0,
        source_end_offset=len(value),
        original_quote=value,
    )


def _document(role: DocumentRole, values: dict[str, str | Decimal]) -> VerifiedDocument:
    doc_id, sha = (
        ("doc-contract", SHA_A)
        if role is DocumentRole.CONTRACT
        else ("doc-invoice", SHA_B)
    )
    evidence = {
        name: _ref(
            role,
            doc_id,
            sha,
            name,
            value if isinstance(value, str) else format(value, "f"),
        )
        for name, value in values.items()
    }
    return VerifiedDocument(
        role=role,
        document_id=doc_id,
        content_sha256=sha,
        verification_run_id="run-1",
        values=values,
        evidence=evidence,
    )


def _contract(**overrides: str | Decimal) -> VerifiedDocument:
    values: dict[str, str | Decimal] = {
        "contract_id": "CTR-1001",
        "vendor_name": "Northwind Demo Supplies LLC",
        "currency": "USD",
        "total_value": Decimal("1250.00"),
    }
    values.update(overrides)
    return _document(DocumentRole.CONTRACT, values)


def _invoice(**overrides: str | Decimal) -> VerifiedDocument:
    values: dict[str, str | Decimal] = {
        "invoice_id": "INV-1",
        "vendor_name": "Northwind Demo Supplies LLC",
        "contract_reference": "CTR-1001",
        "currency": "USD",
        "total_amount": Decimal("1250.00"),
    }
    values.update(overrides)
    return _document(DocumentRole.INVOICE, values)


# --- BUS-018: documented vendor normalization, not fuzzy -----------------------


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("Northwind Demo Supplies LLC", "NORTHWIND DEMO SUPPLIES LLC"),
        ("Northwind Demo Supplies LLC", "  Northwind   Demo\tSupplies  LLC "),
        (
            "Café Example Ltd",
            "Cafe\u0301 Example Ltd",
        ),  # precomposed vs combining accent (NFC)
    ],
)
def test_bus_018_documented_normalization_accepts_only_case_whitespace_and_nfc(
    left: str, right: str
) -> None:
    assert normalize_vendor(left) == normalize_vendor(right)
    result = rule_vendor_identity(
        _contract(vendor_name=left), _invoice(vendor_name=right)
    )
    assert result.status is RuleStatus.PASS
    assert result.reason_code == "VENDOR_MATCHES"


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("Northwind Demo Supplies LLC", "Northwind Demo Supplies, LLC"),
        ("Northwind Demo Supplies LLC", "Northwind Demo Supplies"),
        ("Northwind Demo Supplies LLC", "Northwind Demo Supplies Inc"),
        ("Northwind Demo Supplies LLC", "Northwnd Demo Supplies LLC"),
        ("Northwind Demo Supplies LLC", "Northwind Demo Supply LLC"),
        ("Northwind Demo Supplies LLC", "Northwind Demo Supplies L.L.C."),
    ],
)
def test_bus_018_near_matches_are_not_accepted(left: str, right: str) -> None:
    assert normalize_vendor(left) != normalize_vendor(right)
    result = rule_vendor_identity(
        _contract(vendor_name=left), _invoice(vendor_name=right)
    )
    assert result.status is RuleStatus.FAIL
    assert result.reason_code == "VENDOR_MISMATCH"
    assert result.expected_value == left
    assert result.observed_value == right


def test_bus_018_contract_reference_is_case_sensitive_but_trims_whitespace() -> None:
    assert normalize_reference("  CTR-1001 ") == "CTR-1001"
    assert (
        rule_contract_reference(
            _contract(contract_id="CTR-1001"), _invoice(contract_reference=" CTR-1001 ")
        ).status
        is RuleStatus.PASS
    )
    lower = rule_contract_reference(
        _contract(contract_id="CTR-1001"), _invoice(contract_reference="ctr-1001")
    )
    assert lower.status is RuleStatus.FAIL
    assert lower.reason_code == "CONTRACT_REFERENCE_MISMATCH"


# --- BUS-019: Decimal amount comparison ----------------------------------------


def test_bus_019_decimal_equality_ignores_scale_but_not_value() -> None:
    usd_pass = rule_amount(
        _contract(total_value=Decimal("1250.0")),
        _invoice(total_amount=Decimal("1250.00")),
        rule_currency(_contract(), _invoice()),
    )
    assert usd_pass.status is RuleStatus.PASS
    assert usd_pass.reason_code == "AMOUNT_MATCHES"


def test_bus_019_discrepancy_is_exact_and_signed() -> None:
    currency = rule_currency(_contract(), _invoice())
    over = rule_amount(
        _contract(total_value=Decimal("0.10")),
        _invoice(total_amount=Decimal("0.30")),
        currency,
    )
    # 0.30 - 0.10 is exactly 0.20 with Decimal. Binary floats would not give this.
    assert over.monetary_discrepancy == Decimal("0.20")
    assert str(over.monetary_discrepancy) == "0.20"
    under = rule_amount(
        _contract(total_value=Decimal("1250.10")),
        _invoice(total_amount=Decimal("1250.00")),
        currency,
    )
    assert under.monetary_discrepancy == Decimal("-0.10")
    assert under.reason_code == "AMOUNT_UNDERBILLED"
    high_precision = rule_amount(
        _contract(total_value=Decimal("1250.000")),
        _invoice(total_amount=Decimal("1250.005")),
        currency,
    )
    assert high_precision.monetary_discrepancy == Decimal("0.005")
    assert high_precision.reason_code == "AMOUNT_OVERBILLED"


def test_bus_019_float_amounts_are_rejected_explicitly() -> None:
    currency = rule_currency(_contract(), _invoice())
    contract = _contract()
    view = VerifiedDocument(
        role=DocumentRole.INVOICE,
        document_id="doc-invoice",
        content_sha256=SHA_B,
        verification_run_id="run-1",
        values={"total_amount": 1250.0},  # type: ignore[dict-item]
        evidence=_invoice().evidence,
    )
    with pytest.raises(TypeError):
        rule_amount(contract, view, currency)


# --- BUS-020: no currency conversion -------------------------------------------


@pytest.mark.parametrize(
    "invoice_amount", [Decimal("1250.00"), Decimal("1400.00"), Decimal("1100.00")]
)
def test_bus_020_currency_mismatch_blocks_the_amount_rule_whatever_the_numbers(
    invoice_amount: Decimal,
) -> None:
    contract = _contract()
    invoice = _invoice(currency="EUR", total_amount=invoice_amount)
    currency = rule_currency(contract, invoice)
    assert currency.status is RuleStatus.FAIL
    amount = rule_amount(contract, invoice, currency)
    assert amount.status is RuleStatus.BLOCKED
    assert amount.reason_code == "AMOUNT_NOT_COMPARABLE_CURRENCY_MISMATCH"
    assert amount.monetary_discrepancy is None


def test_evaluate_rules_returns_all_five_rules_in_order() -> None:
    results = evaluate_rules(DEFAULT_POLICY, _contract(), _invoice())
    assert [item.rule_id for item in results] == [
        "RULE-001",
        "RULE-002",
        "RULE-003",
        "RULE-004",
        "RULE-005",
    ]
    assert {item.rule_version for item in results} == {"v1"}
    assert all(item.status is RuleStatus.PASS for item in results)


def test_policy_is_the_documented_demonstration_policy() -> None:
    assert DEFAULT_POLICY.version == "business-policy-v1"
    assert DEFAULT_POLICY.contract_required_fields == (
        "contract_id",
        "vendor_name",
        "currency",
        "total_value",
    )
    assert DEFAULT_POLICY.invoice_required_fields == (
        "invoice_id",
        "vendor_name",
        "contract_reference",
        "currency",
        "total_amount",
    )


# --- BUS-021: package independence ------------------------------------------------


FORBIDDEN_IMPORT_PREFIXES = (
    "google",
    "openai",
    "requests",
    "httpx",
    "sqlite3",
    "sqlalchemy",
    "n8n",
    "awre.extraction",
    "awre.ingestion",
    "awre.persistence",
    "awre.workflows",
    "awre.pipeline.service",
)
ALLOWED_AWRE_PREFIXES = (
    "awre.business",
    "awre.schemas",
    "awre.validation.models",
    "awre.pipeline.models",
)


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif (
            isinstance(node, ast.ImportFrom)
            and node.module is not None
            and node.level == 0
        ):
            found.append(node.module)
    return found


def test_bus_021_business_package_has_no_provider_parser_storage_or_workflow_imports() -> (
    None
):
    files = sorted((REPO_ROOT / "src" / "awre" / "business").glob("*.py"))
    assert {path.name for path in files} >= {
        "__init__.py",
        "models.py",
        "rules.py",
        "gate.py",
        "service.py",
    }
    for path in files:
        for module in _imports(path):
            assert not module.startswith(FORBIDDEN_IMPORT_PREFIXES), (
                f"{path.name} imports {module}"
            )
            if module.startswith("awre"):
                assert module.startswith(ALLOWED_AWRE_PREFIXES), (
                    f"{path.name} imports {module}"
                )


# --- BUS-023: report invariants -----------------------------------------------------


def _pass_result(rule_id: str = "RULE-001") -> BusinessRuleResult:
    return BusinessRuleResult(
        rule_id=rule_id,
        rule_version="v1",
        status=RuleStatus.PASS,
        reason_code="OK",
        explanation="ok",
        evidence=[_ref(DocumentRole.CONTRACT, "d", SHA_A, "contract_id", "CTR-1001")],
    )


def _fail_result() -> BusinessRuleResult:
    return _pass_result().model_copy(update={"status": RuleStatus.FAIL})


def _blocked_result() -> BusinessRuleResult:
    return BusinessRuleResult(
        rule_id="RULE-001",
        rule_version="v1",
        status=RuleStatus.BLOCKED,
        reason_code="BLOCKED_BY_INPUT_GATE",
        explanation="blocked",
    )


def _finding(category: FindingCategory) -> InputFinding:
    return InputFinding(category=category, reason_code="X", explanation="x")


def _report(
    outcome: BusinessOutcome, rules: list, findings: list
) -> BusinessValidationReport:
    return BusinessValidationReport(
        validation_run_id="run",
        policy_version="business-policy-v1",
        outcome=outcome,
        rule_results=rules,
        input_findings=findings,
    )


def test_bus_023_passed_requires_all_rules_pass_and_no_findings() -> None:
    assert _report(
        BusinessOutcome.BUSINESS_RULES_PASSED, [_pass_result()], []
    ).may_continue_workflow
    with pytest.raises(ValidationError):
        _report(
            BusinessOutcome.BUSINESS_RULES_PASSED, [_pass_result(), _fail_result()], []
        )
    with pytest.raises(ValidationError):
        _report(BusinessOutcome.BUSINESS_RULES_PASSED, [_blocked_result()], [])
    with pytest.raises(ValidationError):
        _report(BusinessOutcome.BUSINESS_RULES_PASSED, [], [])
    with pytest.raises(ValidationError):
        _report(
            BusinessOutcome.BUSINESS_RULES_PASSED,
            [_pass_result()],
            [_finding(FindingCategory.SOURCE_VERIFICATION)],
        )


def test_bus_023_exception_requires_a_failed_rule_and_no_findings() -> None:
    assert not _report(
        BusinessOutcome.BUSINESS_EXCEPTION, [_fail_result()], []
    ).may_continue_workflow
    with pytest.raises(ValidationError):
        _report(BusinessOutcome.BUSINESS_EXCEPTION, [_pass_result()], [])
    with pytest.raises(ValidationError):
        _report(
            BusinessOutcome.BUSINESS_EXCEPTION,
            [_fail_result()],
            [_finding(FindingCategory.SOURCE_VERIFICATION)],
        )


def test_bus_023_blocked_outcomes_require_findings_and_all_rules_blocked() -> None:
    source = [_finding(FindingCategory.SOURCE_VERIFICATION)]
    structural = [_finding(FindingCategory.STRUCTURAL)]
    assert _report(
        BusinessOutcome.SOURCE_VERIFICATION_REQUIRED, [_blocked_result()], source
    )
    assert _report(BusinessOutcome.VALIDATION_FAILED, [_blocked_result()], structural)
    with pytest.raises(ValidationError):
        _report(BusinessOutcome.SOURCE_VERIFICATION_REQUIRED, [_blocked_result()], [])
    with pytest.raises(ValidationError):
        _report(BusinessOutcome.SOURCE_VERIFICATION_REQUIRED, [_pass_result()], source)
    with pytest.raises(ValidationError):
        _report(
            BusinessOutcome.SOURCE_VERIFICATION_REQUIRED,
            [_blocked_result()],
            structural,
        )
    with pytest.raises(ValidationError):
        _report(BusinessOutcome.VALIDATION_FAILED, [_blocked_result()], source)


def test_bus_023_evaluated_rule_results_require_evidence() -> None:
    with pytest.raises(ValidationError):
        BusinessRuleResult(
            rule_id="RULE-001",
            rule_version="v1",
            status=RuleStatus.PASS,
            reason_code="OK",
            explanation="ok",
        )


def test_bus_023_approval_flags_cannot_be_true() -> None:
    for flag in ("financial_approval", "payment_action"):
        with pytest.raises(ValidationError):
            BusinessValidationReport(
                validation_run_id="run",
                policy_version="business-policy-v1",
                outcome=BusinessOutcome.BUSINESS_RULES_PASSED,
                rule_results=[_pass_result()],
                input_findings=[],
                **{flag: True},
            )


def test_blocked_results_use_field_level_reason_only_for_rule_005() -> None:
    findings = [
        InputFinding(
            category=FindingCategory.SOURCE_VERIFICATION,
            document_role=DocumentRole.INVOICE,
            field_name="total_amount",
            reason_code="REQUIRED_FIELD_MISSING",
            explanation="missing",
        )
    ]
    results = blocked_results(
        contract_document_id="c", invoice_document_id="i", findings=findings
    )
    by_rule = {item.rule_id: item for item in results}
    assert by_rule["RULE-005"].reason_code == "REQUIRED_INFORMATION_INCOMPLETE"
    for rule_id in ("RULE-001", "RULE-002", "RULE-003", "RULE-004"):
        assert by_rule[rule_id].reason_code == "BLOCKED_BY_INPUT_GATE"
    assert all(item.status is RuleStatus.BLOCKED for item in results)

    document_level = [
        InputFinding(
            category=FindingCategory.SOURCE_VERIFICATION,
            document_role=DocumentRole.INVOICE,
            reason_code="INGESTION_NOT_COMPLETED",
            explanation="x",
        )
    ]
    results = blocked_results(
        contract_document_id=None, invoice_document_id=None, findings=document_level
    )
    assert {item.reason_code for item in results} == {"BLOCKED_BY_INPUT_GATE"}


# --- scripted provider ---------------------------------------------------------------


def test_scripted_payload_claims_true_values_and_quotes_true_lines() -> None:
    values = {
        "invoice_id": "INV-1",
        "vendor_name": "V",
        "invoice_date": "2026-01-01",
        "currency": "USD",
        "total_amount": "10.00",
        "contract_reference": "CTR-1",
    }
    payload = build_mock_payload(DocumentKind.INVOICE, values)
    assert payload["total_amount"] == {
        "value": "10.00",
        "quote": "Total Amount: 10.00",
        "page": 1,
        "uncertain": False,
        "uncertainty_reason": None,
    }
    wrong = build_mock_payload(
        DocumentKind.INVOICE, values, value_overrides={"total_amount": "99.00"}
    )
    assert wrong["total_amount"]["value"] == "99.00"  # type: ignore[index]
    assert wrong["total_amount"]["quote"] == "Total Amount: 10.00"  # type: ignore[index]
    missing = build_mock_payload(DocumentKind.INVOICE, {**values, "total_amount": None})
    assert missing["total_amount"]["value"] is None  # type: ignore[index]
    assert missing["total_amount"]["quote"] == "Total Amount: [MISSING]"  # type: ignore[index]


def test_scripted_payload_rejects_unknown_kind_and_incomplete_values() -> None:
    with pytest.raises(ValueError):
        build_mock_payload(DocumentKind.UNKNOWN, {})
    with pytest.raises(ValueError):
        build_mock_payload(DocumentKind.INVOICE, {"invoice_id": "INV-1"})


def test_scripted_provider_is_labeled_mock_and_replays_the_payload() -> None:
    from awre.extraction.provider import ProviderRequest

    provider = ScriptedMockProvider({"a": 1})
    request = ProviderRequest(
        kind=DocumentKind.INVOICE,
        document_text="x",
        prompt_version="p",
        system_instruction="s",
        user_prompt="u",
        response_schema={},
        max_output_tokens=10,
    )
    response = provider.generate(request)
    assert provider.mode == "mock"
    assert response.mock_generated is True
    assert response.usage is None
    assert json.loads(response.raw_text or "") == {"a": 1}
