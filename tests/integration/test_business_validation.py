"""Business validation tests BUS-001 to BUS-017 (REQ-016 to REQ-018).

Real ingestion, extraction orchestration, semantic verification, and business
validation run for every test. Only the provider boundary is replaced by an
offline scripted provider. All tests are network-free.
"""

from __future__ import annotations

import copy
import dataclasses
from decimal import Decimal

import pytest
from pydantic import ValidationError
from tests.business_helpers import (
    CONTRACT_FIXTURE,
    MATCHING_INVOICE_FIXTURE,
    REPO_ROOT,
    document_fixture,
    load_scenarios,
    run_fixture,
    run_scenario,
    scenario_by_id,
    verified_pair,
)

from awre.business import (
    BusinessOutcome,
    BusinessRuleResult,
    BusinessValidationReport,
    BusinessValidationService,
    FindingCategory,
    RuleStatus,
)
from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers.mock import MockExtractionProvider
from awre.extraction.providers.scripted import ScriptedMockProvider, build_mock_payload
from awre.pipeline.models import FoundationOutcome
from awre.pipeline.service import FoundationPipeline
from awre.schemas.document import DocumentKind
from awre.validation.models import FieldVerificationStatus

SERVICE = BusinessValidationService()
RULES = ("RULE-001", "RULE-002", "RULE-003", "RULE-004", "RULE-005")


def _codes(report: BusinessValidationReport) -> set[str]:
    return {item.reason_code for item in report.input_findings}


# --- independent expectations for every scenario ---------------------------


@pytest.mark.parametrize(
    "scenario", load_scenarios(), ids=lambda item: f"scenario-{item['id']}"
)
def test_scenario_matches_independent_expectation(scenario: dict) -> None:
    _, _, report = run_scenario(scenario)
    expected = scenario["expected"]
    assert report.outcome.value == expected["outcome"]
    assert report.policy_version == "business-policy-v1"
    assert [item.rule_id for item in report.rule_results] == list(RULES)
    for rule_id, spec in expected["rules"].items():
        actual = report.rule(rule_id)
        assert actual.status.value == spec["status"], rule_id
        assert actual.reason_code == spec["reason_code"], rule_id
        assert actual.rule_version == "v1"
        if "expected_value" in spec:
            assert actual.expected_value == spec["expected_value"], rule_id
        if "observed_value" in spec:
            assert actual.observed_value == spec["observed_value"], rule_id
        if "monetary_discrepancy" in spec:
            assert actual.monetary_discrepancy == Decimal(
                spec["monetary_discrepancy"]
            ), rule_id
            assert str(actual.monetary_discrepancy) == spec["monetary_discrepancy"], (
                rule_id
            )
        else:
            assert actual.monetary_discrepancy is None, rule_id
    for finding in expected["findings"]:
        assert any(
            item.document_role is not None
            and item.document_role.value == finding["document_role"]
            and item.reason_code == finding["reason_code"]
            and item.field_name == finding["field_name"]
            for item in report.input_findings
        ), finding
    for role in expected.get("roles_without_findings", []):
        assert not [
            item
            for item in report.input_findings
            if item.document_role is not None and item.document_role.value == role
        ]
    for code in expected.get("must_not_report_codes", []):
        assert code not in {item.reason_code for item in report.rule_results}
    if not expected["findings"]:
        assert report.input_findings == []
    # Every scenario: never approve, never pay.
    assert report.financial_approval is False
    assert report.payment_action is False


# --- BUS-001 .. BUS-006: rules -----------------------------------------------


def test_bus_001_fully_matching_documents_pass() -> None:
    _, _, report = run_scenario(scenario_by_id("A"))
    assert report.outcome is BusinessOutcome.BUSINESS_RULES_PASSED
    assert all(item.status is RuleStatus.PASS for item in report.rule_results)
    assert report.may_continue_workflow is True
    assert report.human_review_required is False
    assert report.input_findings == []


def test_bus_002_overbilling_detected_with_exact_discrepancy() -> None:
    _, _, report = run_scenario(scenario_by_id("I"))
    assert report.outcome is BusinessOutcome.BUSINESS_EXCEPTION
    amount = report.rule("RULE-004")
    assert amount.status is RuleStatus.FAIL
    assert amount.reason_code == "AMOUNT_OVERBILLED"
    assert isinstance(amount.monetary_discrepancy, Decimal)
    assert amount.monetary_discrepancy == Decimal("150.00")
    assert report.may_continue_workflow is False
    assert report.human_review_required is True


def test_bus_003_underbilling_detected_and_distinct_from_overbilling() -> None:
    _, _, under = run_scenario(scenario_by_id("C"))
    _, _, over = run_scenario(scenario_by_id("I"))
    assert under.outcome is BusinessOutcome.BUSINESS_EXCEPTION
    assert under.rule("RULE-004").reason_code == "AMOUNT_UNDERBILLED"
    assert under.rule("RULE-004").monetary_discrepancy == Decimal("-150.00")
    assert over.rule("RULE-004").reason_code == "AMOUNT_OVERBILLED"
    assert under.rule("RULE-004").reason_code != over.rule("RULE-004").reason_code


def test_bus_004_currency_mismatch_detected_without_conversion() -> None:
    _, invoice, report = run_scenario(scenario_by_id("D"))
    assert invoice.extraction is not None and invoice.extraction.invoice is not None
    assert invoice.extraction.invoice.total_amount.value == Decimal("1250.00")
    assert report.outcome is BusinessOutcome.BUSINESS_EXCEPTION
    assert report.rule("RULE-003").status is RuleStatus.FAIL
    assert report.rule("RULE-003").reason_code == "CURRENCY_MISMATCH"
    # Equal numeric amounts in different currencies are not declared a match.
    assert report.rule("RULE-004").status is RuleStatus.BLOCKED
    assert report.rule("RULE-004").monetary_discrepancy is None


def test_bus_005_vendor_mismatch_detected_and_near_match_not_accepted() -> None:
    _, _, different = run_scenario(scenario_by_id("E"))
    _, _, near = run_scenario(scenario_by_id("L"))
    for report in (different, near):
        assert report.outcome is BusinessOutcome.BUSINESS_EXCEPTION
        assert report.rule("RULE-002").status is RuleStatus.FAIL
        assert report.rule("RULE-002").reason_code == "VENDOR_MISMATCH"
    assert near.rule("RULE-002").observed_value == "Northwind Demo Supplies, LLC"


def test_bus_006_contract_reference_mismatch_detected() -> None:
    _, _, report = run_scenario(scenario_by_id("F"))
    assert report.outcome is BusinessOutcome.BUSINESS_EXCEPTION
    assert report.rule("RULE-001").status is RuleStatus.FAIL
    assert report.rule("RULE-001").reason_code == "CONTRACT_REFERENCE_MISMATCH"
    assert report.rule("RULE-001").expected_value == "CTR-1001"
    assert report.rule("RULE-001").observed_value == "CTR-9999"


# --- BUS-007 .. BUS-010: verified input gate --------------------------------


def test_bus_007_missing_required_fields_block_processing() -> None:
    contract, invoice, report = run_scenario(scenario_by_id("G"))
    assert invoice.outcome is FoundationOutcome.EXTRACTION_INCOMPLETE
    assert report.outcome is BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
    assert all(item.status is RuleStatus.BLOCKED for item in report.rule_results)
    assert "REQUIRED_FIELD_MISSING" in _codes(report)
    assert report.rule("RULE-005").reason_code == "REQUIRED_INFORMATION_INCOMPLETE"
    assert report.may_continue_workflow is False
    # The missing value stays missing. Nothing is fabricated.
    assert report.invoice_extracted_values["total_amount"] is None
    assert contract.outcome is FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE


@pytest.mark.parametrize(
    "case",
    [
        "contradicted",
        "ambiguous",
        "failed_ingestion",
        "failed_extraction",
        "malformed_response",
    ],
)
def test_bus_008_failed_source_verification_blocks_processing(case: str) -> None:
    contract = run_fixture(CONTRACT_FIXTURE)
    if case == "contradicted":
        invoice = run_fixture(
            MATCHING_INVOICE_FIXTURE,
            {"mode": "incorrect", "value_overrides": {"total_amount": "9999.00"}},
        )
        expected_code = "EVIDENCE_CONTRADICTED"
    elif case == "ambiguous":
        # The source has two conflicting totals. The simulated AI picks one of them.
        invoice = run_fixture(
            "ver-c-conflicting-totals-001",
            {
                "mode": "picks_one_total",
                "value_overrides": {"total_amount": "2100.00"},
                "quote_overrides": {"total_amount": "Total Amount: 2100.00"},
            },
        )
        expected_code = "EVIDENCE_AMBIGUOUS"
    elif case == "failed_ingestion":
        invoice = FoundationPipeline(MockExtractionProvider("success_invoice")).run(
            REPO_ROOT / "samples/pdf/malformed-001.pdf", kind=DocumentKind.INVOICE
        )
        expected_code = "INGESTION_NOT_COMPLETED"
    elif case == "failed_extraction":
        invoice = FoundationPipeline(MockExtractionProvider("timeout")).run(
            REPO_ROOT / "samples/invoices/matching-invoice-001.txt",
            kind=DocumentKind.INVOICE,
        )
        expected_code = "EXTRACTION_FAILED"
    else:
        invoice = FoundationPipeline(MockExtractionProvider("malformed_json")).run(
            REPO_ROOT / "samples/invoices/matching-invoice-001.txt",
            kind=DocumentKind.INVOICE,
        )
        expected_code = "EXTRACTION_FAILED"
    assert invoice.outcome is not FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    report = SERVICE.validate(contract, invoice)
    assert report.outcome is BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
    assert expected_code in _codes(report)
    assert all(item.status is RuleStatus.BLOCKED for item in report.rule_results)
    assert not any(item.status is RuleStatus.FAIL for item in report.rule_results)
    assert report.may_continue_workflow is False


def test_bus_009_incorrect_ai_extraction_is_not_a_business_exception() -> None:
    _, invoice_wrong, wrong = run_scenario(scenario_by_id("H"))
    _, _, genuine = run_scenario(scenario_by_id("I"))
    # H: the AI claimed 9999.00; the source says 1250.00. Extraction reliability problem.
    assert (
        invoice_wrong.extraction is not None
        and invoice_wrong.extraction.invoice is not None
    )
    assert invoice_wrong.extraction.invoice.total_amount.value == Decimal("9999.00")
    assert wrong.outcome is BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
    assert "EVIDENCE_CONTRADICTED" in _codes(wrong)
    assert not any(item.status is RuleStatus.FAIL for item in wrong.rule_results)
    assert wrong.invoice_extracted_values["total_amount"] == "9999.00"
    # I: the AI was right; the document violates the contract. Business exception.
    assert genuine.outcome is BusinessOutcome.BUSINESS_EXCEPTION
    assert genuine.input_findings == []
    assert genuine.rule("RULE-004").status is RuleStatus.FAIL
    assert wrong.outcome is not genuine.outcome


def test_bus_010_unverified_contract_blocks_processing() -> None:
    contract, invoice, report = run_scenario(scenario_by_id("J"))
    assert invoice.outcome is FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    assert contract.outcome is FoundationOutcome.REVIEW_REQUIRED
    assert report.outcome is BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
    roles = {
        item.document_role.value for item in report.input_findings if item.document_role
    }
    assert roles == {"contract"}
    assert all(item.status is RuleStatus.BLOCKED for item in report.rule_results)


# --- BUS-011 .. BUS-013 ------------------------------------------------------


def test_bus_011_decimal_precision_is_preserved() -> None:
    _, _, penny = run_scenario(scenario_by_id("B"))
    amount = penny.rule("RULE-004")
    assert amount.monetary_discrepancy == Decimal("0.01")
    assert amount.expected_value == "1250.00"
    assert amount.observed_value == "1250.01"
    # A thousands-separated source amount with the same value passes exactly.
    _, _, formatted = run_scenario(scenario_by_id("M"))
    assert formatted.outcome is BusinessOutcome.BUSINESS_RULES_PASSED
    assert formatted.rule("RULE-004").observed_value == "1250.00"


def test_bus_012_all_relevant_rule_failures_are_reported() -> None:
    _, _, report = run_scenario(scenario_by_id("K"))
    failed = {
        item.rule_id: item.reason_code
        for item in report.rule_results
        if item.status is RuleStatus.FAIL
    }
    assert failed == {
        "RULE-001": "CONTRACT_REFERENCE_MISMATCH",
        "RULE-002": "VENDOR_MISMATCH",
        "RULE-004": "AMOUNT_OVERBILLED",
    }
    assert report.rule("RULE-003").status is RuleStatus.PASS


def test_bus_013_rule_results_include_traceable_evidence() -> None:
    contract, invoice, report = run_scenario(scenario_by_id("I"))
    assert contract.ingestion is not None and invoice.ingestion is not None
    assert contract.verification is not None and invoice.verification is not None
    expected_fields = {
        "RULE-001": {("contract", "contract_id"), ("invoice", "contract_reference")},
        "RULE-002": {("contract", "vendor_name"), ("invoice", "vendor_name")},
        "RULE-003": {("contract", "currency"), ("invoice", "currency")},
        "RULE-004": {("contract", "total_value"), ("invoice", "total_amount")},
    }
    for rule_id, fields in expected_fields.items():
        result = report.rule(rule_id)
        assert {
            (item.document_role.value, item.field_name) for item in result.evidence
        } == fields
        assert result.contract_document_id == contract.ingestion.metadata.document_id
        assert result.invoice_document_id == invoice.ingestion.metadata.document_id
    # RULE-005 references every required field of both documents.
    assert len(report.rule("RULE-005").evidence) == 4 + 5
    for result in report.rule_results:
        for item in result.evidence:
            source = contract if item.document_role.value == "contract" else invoice
            assert source.ingestion is not None and source.verification is not None
            assert item.document_id == source.ingestion.metadata.document_id
            assert item.content_sha256 == source.ingestion.metadata.content_sha256
            assert item.verification_run_id == source.verification.verification_run_id
            assert item.verification_status == "VERIFIED"
            text = source.ingestion.extracted_text
            assert item.original_quote != ""
            assert (
                text[item.source_start_offset : item.source_end_offset]
                == item.original_quote
            )
            assert item.page_number == 1
    total = next(
        item
        for item in report.rule("RULE-004").evidence
        if item.field_name == "total_amount"
    )
    assert total.original_quote == "Total Amount: 1400.00"
    assert total.original_extracted_value == "1400.00"


# --- BUS-014, BUS-015 ----------------------------------------------------------


class _OtherVendorProvider:
    """A different provider identity. Business results must not depend on it."""

    name = "another-vendor"
    mode = "mock"
    model = "another-model-v9"

    def __init__(self, inner: ScriptedMockProvider) -> None:
        self._inner = inner

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        response = self._inner.generate(request)
        return dataclasses.replace(response, provider_name=self.name, model=self.model)


def _signature(report: BusinessValidationReport) -> list[tuple]:
    return [
        (
            item.rule_id,
            item.status,
            item.reason_code,
            item.expected_value,
            item.observed_value,
            item.monetary_discrepancy,
        )
        for item in report.rule_results
    ]


@pytest.mark.parametrize("scenario_id", ["A", "I", "H"])
def test_bus_014_business_results_are_provider_independent(scenario_id: str) -> None:
    scenario = scenario_by_id(scenario_id)
    _, _, baseline = run_scenario(scenario)

    def _run(fixture_key: str, wrapper):
        spec = scenario[fixture_key]
        inner = ScriptedMockProvider(
            build_mock_payload(
                DocumentKind(document_fixture(spec["fixture"])["kind"]),
                document_fixture(spec["fixture"])["fields"],
                value_overrides=spec.get("ai", {}).get("value_overrides"),
                quote_overrides=spec.get("ai", {}).get("quote_overrides"),
            )
        )
        return run_fixture(spec["fixture"], provider=wrapper(inner))

    other_contract = _run("contract", _OtherVendorProvider)
    other_invoice = _run("invoice", _OtherVendorProvider)
    assert other_invoice.evidence.provider_name == "another-vendor"
    other = SERVICE.validate(other_contract, other_invoice)
    assert other.outcome is baseline.outcome
    assert _signature(other) == _signature(baseline)
    serialized = other.model_dump_json()
    assert "another-vendor" not in serialized
    assert "another-model-v9" not in serialized


def test_bus_014_built_in_mock_provider_gives_the_same_result_as_scripted() -> None:
    contract = FoundationPipeline(MockExtractionProvider("success_contract")).run(
        REPO_ROOT / "samples/contracts/valid-contract-001.txt",
        kind=DocumentKind.CONTRACT,
    )
    invoice = FoundationPipeline(MockExtractionProvider("success_invoice")).run(
        REPO_ROOT / "samples/invoices/matching-invoice-001.txt",
        kind=DocumentKind.INVOICE,
    )
    built_in = SERVICE.validate(contract, invoice)
    _, _, scripted = run_scenario(scenario_by_id("A"))
    assert built_in.outcome is BusinessOutcome.BUSINESS_RULES_PASSED
    assert _signature(built_in) == _signature(scripted)


def test_bus_015_business_success_does_not_approve_or_pay() -> None:
    _, _, report = run_scenario(scenario_by_id("A"))
    assert report.outcome is BusinessOutcome.BUSINESS_RULES_PASSED
    assert report.financial_approval is False
    assert report.payment_action is False
    dumped = report.model_dump()
    assert dumped["financial_approval"] is False
    assert dumped["payment_action"] is False
    with pytest.raises(ValidationError):
        BusinessValidationReport(
            **{
                **dumped,
                "financial_approval": True,
                "rule_results": report.rule_results,
            }
        )
    with pytest.raises(ValidationError):
        BusinessValidationReport(
            **{**dumped, "payment_action": True, "rule_results": report.rule_results}
        )
    for path in sorted((REPO_ROOT / "src" / "awre" / "business").glob("*.py")):
        source = path.read_text(encoding="utf-8")
        for forbidden in (
            "approve_payment",
            "initiate_payment",
            "def approve",
            "def pay",
        ):
            assert forbidden not in source, f"{path.name} contains {forbidden}"


# --- BUS-016: invalid associations ---------------------------------------------


def test_bus_016_same_document_in_both_roles_is_rejected() -> None:
    invoice = run_fixture(MATCHING_INVOICE_FIXTURE)
    report = SERVICE.validate(invoice, invoice)
    assert report.outcome is BusinessOutcome.VALIDATION_FAILED
    assert "SAME_DOCUMENT_BOTH_ROLES" in _codes(report)
    assert all(item.status is RuleStatus.BLOCKED for item in report.rule_results)


def test_bus_016_swapped_roles_are_rejected() -> None:
    contract, invoice = verified_pair()
    report = SERVICE.validate(invoice, contract)
    assert report.outcome is BusinessOutcome.VALIDATION_FAILED
    assert "DOCUMENT_TYPE_MISMATCH" in _codes(report)
    roles = {
        item.document_role.value
        for item in report.input_findings
        if item.reason_code == "DOCUMENT_TYPE_MISMATCH"
        and item.document_role is not None
    }
    assert roles == {"contract", "invoice"}
    assert all(item.status is RuleStatus.BLOCKED for item in report.rule_results)


def test_bus_016_invoice_in_both_slots_with_different_documents_is_rejected_by_type() -> (
    None
):
    first = run_fixture(MATCHING_INVOICE_FIXTURE)
    second = run_fixture("underbilled-invoice-001")
    report = SERVICE.validate(first, second)
    assert report.outcome is BusinessOutcome.VALIDATION_FAILED
    assert "DOCUMENT_TYPE_MISMATCH" in _codes(report)


def test_bus_016_inconsistent_document_identity_is_rejected() -> None:
    contract, invoice = verified_pair()
    assert invoice.verification is not None and invoice.extraction is not None
    tampered_verification = invoice.verification.model_copy(
        update={"document_id": "SYN-OTHER-DOC"}
    )
    report = SERVICE.validate(
        contract, dataclasses.replace(invoice, verification=tampered_verification)
    )
    assert report.outcome is BusinessOutcome.VALIDATION_FAILED
    assert "DOCUMENT_IDENTITY_INCONSISTENT" in _codes(report)
    assert any(
        item.category is FindingCategory.STRUCTURAL for item in report.input_findings
    )

    other_hash = "f" * 64
    tampered_hash = invoice.verification.model_copy(
        update={"content_sha256": other_hash}
    )
    report = SERVICE.validate(
        contract, dataclasses.replace(invoice, verification=tampered_hash)
    )
    assert report.outcome is BusinessOutcome.VALIDATION_FAILED

    other_document = invoice.extraction.document.model_copy(
        update={"document_id": "SYN-OTHER-DOC"}
    )
    tampered_extraction = invoice.extraction.model_copy(
        update={"document": other_document}
    )
    report = SERVICE.validate(
        contract, dataclasses.replace(invoice, extraction=tampered_extraction)
    )
    assert report.outcome is BusinessOutcome.VALIDATION_FAILED
    assert "DOCUMENT_IDENTITY_INCONSISTENT" in _codes(report)


def test_bus_016_structural_findings_take_precedence_over_source_findings() -> None:
    contract, _ = verified_pair()
    wrong = run_fixture(
        MATCHING_INVOICE_FIXTURE,
        {"mode": "incorrect", "value_overrides": {"total_amount": "9999.00"}},
    )
    report = SERVICE.validate(wrong, contract)  # swapped AND unverified
    assert report.outcome is BusinessOutcome.VALIDATION_FAILED
    categories = {item.category for item in report.input_findings}
    assert categories == {
        FindingCategory.STRUCTURAL,
        FindingCategory.SOURCE_VERIFICATION,
    }


# --- BUS-017: a status flag cannot bypass missing or inconsistent evidence -------


def test_bus_017_verified_flag_without_verification_report_is_blocked() -> None:
    contract, invoice = verified_pair()
    assert invoice.outcome is FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    stripped = dataclasses.replace(invoice, verification=None)
    assert (
        stripped.outcome is FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    )  # flag still says verified
    report = SERVICE.validate(contract, stripped)
    assert report.outcome is BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
    assert {"VERIFICATION_EVIDENCE_MISSING", "STATUS_EVIDENCE_INCONSISTENT"} <= _codes(
        report
    )
    assert all(item.status is RuleStatus.BLOCKED for item in report.rule_results)


def test_bus_017_verified_flag_with_non_verified_report_is_blocked() -> None:
    contract, invoice = verified_pair()
    assert invoice.verification is not None
    flipped = invoice.verification.model_copy(
        update={"outcome": invoice.verification.outcome.__class__.REVIEW_REQUIRED}
    )
    report = SERVICE.validate(
        contract, dataclasses.replace(invoice, verification=flipped)
    )
    assert report.outcome is BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
    assert {"VERIFICATION_NOT_VERIFIED", "STATUS_EVIDENCE_INCONSISTENT"} <= _codes(
        report
    )


def test_bus_017_verified_report_with_contradicted_field_is_blocked() -> None:
    contract, invoice = verified_pair()
    assert invoice.verification is not None
    results = [
        item.model_copy(update={"status": FieldVerificationStatus.CONTRADICTED})
        if item.field_name == "total_amount"
        else item
        for item in invoice.verification.field_results
    ]
    tampered = invoice.verification.model_copy(update={"field_results": results})
    assert (
        tampered.outcome.value == "VERIFIED_WITHIN_SUPPORTED_SCOPE"
    )  # report-level flag unchanged
    report = SERVICE.validate(
        contract, dataclasses.replace(invoice, verification=tampered)
    )
    assert report.outcome is BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
    assert "EVIDENCE_CONTRADICTED" in _codes(report)


def test_bus_017_verified_report_missing_a_required_field_result_is_blocked() -> None:
    contract, invoice = verified_pair()
    assert invoice.verification is not None
    results = [
        item
        for item in invoice.verification.field_results
        if item.field_name != "total_amount"
    ]
    tampered = invoice.verification.model_copy(update={"field_results": results})
    report = SERVICE.validate(
        contract, dataclasses.replace(invoice, verification=tampered)
    )
    assert report.outcome is BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
    assert "FIELD_EVIDENCE_MISSING" in _codes(report)


def test_bus_017_verified_field_without_located_evidence_is_blocked() -> None:
    contract, invoice = verified_pair()
    assert invoice.verification is not None
    results = [
        item.model_copy(update={"located_evidence": None})
        if item.field_name == "total_amount"
        else item
        for item in invoice.verification.field_results
    ]
    tampered = invoice.verification.model_copy(update={"field_results": results})
    report = SERVICE.validate(
        contract, dataclasses.replace(invoice, verification=tampered)
    )
    assert report.outcome is BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
    assert "FIELD_EVIDENCE_MISSING" in _codes(report)


def test_bus_017_verification_for_a_different_extraction_run_is_blocked() -> None:
    contract, invoice = verified_pair()
    assert invoice.verification is not None
    tampered = invoice.verification.model_copy(
        update={"extraction_execution_id": "some-other-run"}
    )
    report = SERVICE.validate(
        contract, dataclasses.replace(invoice, verification=tampered)
    )
    assert report.outcome is BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
    assert "VERIFICATION_LINK_MISMATCH" in _codes(report)


def test_bus_017_verified_value_that_differs_from_extracted_value_is_blocked() -> None:
    contract, invoice = verified_pair()
    assert invoice.verification is not None
    results = [
        item.model_copy(update={"original_extracted_value": "1.00"})
        if item.field_name == "total_amount"
        else item
        for item in invoice.verification.field_results
    ]
    tampered = invoice.verification.model_copy(update={"field_results": results})
    report = SERVICE.validate(
        contract, dataclasses.replace(invoice, verification=tampered)
    )
    assert report.outcome is BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
    assert "FIELD_VALUE_INCONSISTENT" in _codes(report)


def test_bus_017_flag_downgrade_alone_still_blocks_even_with_intact_evidence() -> None:
    contract, invoice = verified_pair()
    downgraded = dataclasses.replace(invoice, outcome=FoundationOutcome.REVIEW_REQUIRED)
    report = SERVICE.validate(contract, downgraded)
    assert report.outcome is BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
    assert "FOUNDATION_OUTCOME_NOT_VERIFIED" in _codes(report)


# --- BUS-022: originals preserved, inputs not mutated -----------------------------


@pytest.mark.parametrize("scenario_id", ["A", "H", "I", "G"])
def test_bus_022_inputs_are_not_mutated_and_original_values_are_preserved(
    scenario_id: str,
) -> None:
    scenario = scenario_by_id(scenario_id)
    contract = run_fixture(
        scenario["contract"]["fixture"], scenario["contract"].get("ai")
    )
    invoice = run_fixture(scenario["invoice"]["fixture"], scenario["invoice"].get("ai"))
    before_contract = copy.deepcopy(contract)
    before_invoice = copy.deepcopy(invoice)
    report = SERVICE.validate(contract, invoice)
    assert contract == before_contract
    assert invoice == before_invoice
    assert invoice.extraction is not None and invoice.extraction.invoice is not None
    extracted_total = invoice.extraction.invoice.total_amount.value
    expected_text = None if extracted_total is None else format(extracted_total, "f")
    assert report.invoice_extracted_values["total_amount"] == expected_text
    assert report.contract_extracted_values["total_value"] == "1250.00"
    assert contract.ingestion is not None and invoice.ingestion is not None
    assert report.contract_document_id == contract.ingestion.metadata.document_id
    assert report.invoice_document_id == invoice.ingestion.metadata.document_id
    assert report.contract_content_sha256 == contract.ingestion.metadata.content_sha256  # type: ignore[union-attr]
    assert report.invoice_content_sha256 == invoice.ingestion.metadata.content_sha256  # type: ignore[union-attr]
    assert report.contract_foundation_outcome == contract.outcome.value
    assert report.invoice_foundation_outcome == invoice.outcome.value


def _load_demo():
    import importlib.util

    path = REPO_ROOT / "scripts" / "offline_business_validation_demo.py"
    spec = importlib.util.spec_from_file_location("business_demo_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_bus_024_demo_is_offline_labeled_simulated_and_shows_the_distinction(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _load_demo().main([]) == 0
    out = capsys.readouterr().out
    assert "SIMULATED" in out
    assert "not Gemini" in out
    assert "amount the AI claimed:         9999.00" in out
    assert "amount observed in the source: 1250.00" in out
    assert "outcome: SOURCE_VERIFICATION_REQUIRED" in out
    assert "outcome: BUSINESS_EXCEPTION" in out
    assert "discrepancy=150.00" in out
    assert "financial_approval: False | payment_action: False" in out
    assert "distinction observed: yes" in out


def test_bus_024_demo_all_scenarios_table_matches_independent_expectations(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _load_demo().main(["--all"]) == 0
    lines = capsys.readouterr().out.splitlines()
    for scenario in load_scenarios():
        row = next(line for line in lines if line.startswith(f"{scenario['id']:<3} "))
        assert scenario["expected"]["outcome"] in row


def test_rule_result_discrepancy_only_valid_on_failed_amount_rule() -> None:
    with pytest.raises(ValidationError):
        BusinessRuleResult(
            rule_id="RULE-001",
            rule_version="v1",
            status=RuleStatus.FAIL,
            reason_code="X",
            explanation="x",
            monetary_discrepancy=Decimal("1.00"),
        )
