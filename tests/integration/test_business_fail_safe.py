"""BUS-025: invalid source verification yields an explicit BLOCKED outcome.

Task 001 Mutation B showed that when the input gate stopped reporting findings,
some tests only failed because a rule function raised ``KeyError``. A crash is
not evidence of correct fail-safe behavior. These tests require a structured,
explicit blocked report instead, both for genuinely invalid inputs and for a
simulated defect in the gate.

Expected values are literal and independent of the implementation.
"""

from __future__ import annotations

import dataclasses

import pytest
from tests.business_helpers import run_scenario, scenario_by_id, verified_pair

from awre.business import BusinessOutcome, BusinessValidationService, RuleStatus
from awre.business import service as service_module
from awre.business.models import DocumentRole, FindingCategory

ALL_RULES = ("RULE-001", "RULE-002", "RULE-003", "RULE-004", "RULE-005")

CONTRACT_REQUIRED = ("contract_id", "vendor_name", "currency", "total_value")
INVOICE_REQUIRED = (
    "invoice_id",
    "vendor_name",
    "contract_reference",
    "currency",
    "total_amount",
)


def _assert_explicit_blocked(report, *, outcome: BusinessOutcome) -> None:
    assert report.outcome is outcome
    assert [item.rule_id for item in report.rule_results] == list(ALL_RULES)
    assert all(item.status is RuleStatus.BLOCKED for item in report.rule_results)
    assert report.input_findings, "a blocked report must name at least one finding"
    assert report.may_continue_workflow is False
    assert report.human_review_required is True
    assert report.financial_approval is False
    assert report.payment_action is False


@pytest.mark.parametrize(
    ("scenario_id", "role", "field_name", "reason_code"),
    [
        ("G", DocumentRole.INVOICE, "total_amount", "REQUIRED_FIELD_MISSING"),
        ("H", DocumentRole.INVOICE, "total_amount", "EVIDENCE_CONTRADICTED"),
        ("J", DocumentRole.CONTRACT, "total_value", "EVIDENCE_AMBIGUOUS"),
    ],
)
def test_bus_025_invalid_source_verification_returns_explicit_blocked_report(
    scenario_id: str, role: DocumentRole, field_name: str, reason_code: str
) -> None:
    """The call returns a report. An exception of any type would fail this test."""

    scenario = scenario_by_id(scenario_id)
    _, _, report = run_scenario(scenario)

    _assert_explicit_blocked(
        report, outcome=BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
    )
    named = {
        (item.document_role, item.field_name, item.reason_code)
        for item in report.input_findings
    }
    assert (role, field_name, reason_code) in named
    assert all(
        item.category is FindingCategory.SOURCE_VERIFICATION
        for item in report.input_findings
    )


def _gate_without_findings(monkeypatch: pytest.MonkeyPatch, *, mutate_view) -> None:
    """Simulate a defective gate: it reports no findings and passes a damaged view on."""

    real_run_gate = service_module.run_gate

    def defective_run_gate(*args, **kwargs):
        gate = real_run_gate(*args, **kwargs)
        for assessment in (gate.contract, gate.invoice):
            assessment.findings = []
        return mutate_view(gate)

    monkeypatch.setattr(service_module, "run_gate", defective_run_gate)


@pytest.mark.parametrize(
    ("role", "field_name"),
    [(DocumentRole.CONTRACT, name) for name in CONTRACT_REQUIRED]
    + [(DocumentRole.INVOICE, name) for name in INVOICE_REQUIRED],
)
@pytest.mark.parametrize("damage", ["value_missing", "evidence_missing"])
def test_bus_025_incomplete_verified_view_is_blocked_not_a_key_error(
    monkeypatch: pytest.MonkeyPatch, role: DocumentRole, field_name: str, damage: str
) -> None:
    """A gate defect that leaves a verified view incomplete cannot reach the rules."""

    contract, invoice = verified_pair()
    # Sanity: with an undamaged gate the same inputs are a clean pass.
    clean = BusinessValidationService().validate(contract, invoice)
    assert clean.outcome is BusinessOutcome.BUSINESS_RULES_PASSED

    def damage_view(gate):
        assessment = gate.contract if role is DocumentRole.CONTRACT else gate.invoice
        view = assessment.view
        assert view is not None
        values = dict(view.values)
        evidence = dict(view.evidence)
        if damage == "value_missing":
            del values[field_name]
        else:
            del evidence[field_name]
        broken = dataclasses.replace(view, values=values, evidence=evidence)
        replaced = dataclasses.replace(assessment, view=broken)
        if role is DocumentRole.CONTRACT:
            return dataclasses.replace(gate, contract=replaced)
        return dataclasses.replace(gate, invoice=replaced)

    _gate_without_findings(monkeypatch, mutate_view=damage_view)

    report = BusinessValidationService().validate(contract, invoice)

    _assert_explicit_blocked(
        report, outcome=BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
    )
    named = {
        (item.document_role, item.field_name, item.reason_code)
        for item in report.input_findings
    }
    assert (role, field_name, "VERIFIED_VIEW_INCOMPLETE") in named


def test_bus_025_gate_with_neither_findings_nor_views_is_blocked_not_a_pass_or_crash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    contract, invoice = verified_pair()

    def drop_views(gate):
        gate.contract.view = None
        gate.invoice.view = None
        return gate

    _gate_without_findings(monkeypatch, mutate_view=drop_views)

    report = BusinessValidationService().validate(contract, invoice)

    _assert_explicit_blocked(
        report, outcome=BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
    )
    assert {item.reason_code for item in report.input_findings} == {
        "VERIFIED_VIEW_INCOMPLETE"
    }


def test_bus_025_blocked_reports_never_contain_a_rule_pass_or_fail_for_invalid_sources() -> (
    None
):
    """Invalid sources never yield PASS or FAIL rule results, so no business conclusion leaks."""

    for scenario_id in ("G", "H", "J"):
        _, _, report = run_scenario(scenario_by_id(scenario_id))
        statuses = {item.status for item in report.rule_results}
        assert statuses == {RuleStatus.BLOCKED}, scenario_id
