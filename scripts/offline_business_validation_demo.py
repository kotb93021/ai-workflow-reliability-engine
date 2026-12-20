#!/usr/bin/env python3
"""Offline business validation demo (Day 002 Task 001).

Runs the real ingestion, extraction orchestration, semantic verification, and
business validation on synthetic documents. Only the provider boundary is
replaced by an offline scripted provider.

ALL EXTRACTION RESULTS SHOWN HERE ARE SIMULATED. They are not Gemini output.
A passing business result is not financial approval and never initiates payment.

Usage:
    python scripts/offline_business_validation_demo.py          # the two contrast scenarios
    python scripts/offline_business_validation_demo.py --all    # every synthetic scenario
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from awre.business import (
    BusinessOutcome,
    BusinessValidationReport,
    BusinessValidationService,
)
from awre.extraction.providers.scripted import ScriptedMockProvider, build_mock_payload
from awre.pipeline.models import PipelineResult
from awre.pipeline.service import FoundationPipeline
from awre.schemas.document import DocumentKind

REPO_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_DIR = REPO_ROOT / "tests" / "fixtures" / "expected"

CLASSIFICATION = {
    BusinessOutcome.SOURCE_VERIFICATION_REQUIRED: (
        "EXTRACTION / SOURCE VERIFICATION PROBLEM: the extracted data cannot be trusted, "
        "so no business conclusion about the invoice is drawn"
    ),
    BusinessOutcome.BUSINESS_EXCEPTION: (
        "BUSINESS EXCEPTION: the extracted data is verified and the document itself "
        "violates the contract policy"
    ),
    BusinessOutcome.BUSINESS_RULES_PASSED: "BUSINESS RULES PASSED: the invoice may continue (not an approval)",
    BusinessOutcome.VALIDATION_FAILED: "VALIDATION FAILED: the inputs are not a valid contract and invoice pair",
}

CONTRAST = (
    ("H", "Scenario 1: the AI extracts the WRONG invoice amount"),
    (
        "I",
        "Scenario 2: the AI extracts the CORRECT amount, but the invoice violates the contract",
    ),
)


def _load(name: str) -> dict[str, Any]:
    return json.loads((EXPECTED_DIR / name).read_text(encoding="utf-8"))


def _run_document(spec: dict[str, Any]) -> tuple[PipelineResult, dict[str, Any]]:
    fixture = _load(f"{spec['fixture']}.json")
    ai = spec.get("ai", {})
    payload = build_mock_payload(
        DocumentKind(fixture["kind"]),
        fixture["fields"],
        value_overrides=ai.get("value_overrides"),
        quote_overrides=ai.get("quote_overrides"),
    )
    result = FoundationPipeline(ScriptedMockProvider(payload)).run(
        REPO_ROOT / fixture["source_path"], kind=DocumentKind(fixture["kind"])
    )
    return result, fixture


def _run_scenario(
    scenario: dict[str, Any],
) -> tuple[
    PipelineResult,
    dict[str, Any],
    PipelineResult,
    dict[str, Any],
    BusinessValidationReport,
]:
    contract, contract_fixture = _run_document(scenario["contract"])
    invoice, invoice_fixture = _run_document(scenario["invoice"])
    return (
        contract,
        contract_fixture,
        invoice,
        invoice_fixture,
        BusinessValidationService().validate(contract, invoice),
    )


def _print_detail(title: str, scenario: dict[str, Any]) -> BusinessValidationReport:
    contract, contract_fixture, invoice, invoice_fixture, report = _run_scenario(
        scenario
    )
    print("=" * 78)
    print(title)
    print("=" * 78)
    print(
        "SIMULATED provider output (not Gemini). provider:",
        invoice.evidence.provider_name,
        "| mode:",
        invoice.evidence.mode,
        "| mock_generated:",
        invoice.evidence.mock_generated,
    )
    print("contract source:", contract_fixture["source_path"])
    print("invoice source: ", invoice_fixture["source_path"])
    print()
    print("-- extraction and verification of the invoice amount")
    claimed = report.invoice_extracted_values.get("total_amount")
    print("  amount the AI claimed:        ", claimed)
    if invoice.verification is not None:
        for item in invoice.verification.field_results:
            if item.field_name == "total_amount":
                print("  amount observed in the source:", item.observed_source_value)
                print(
                    "  field verification status:    ",
                    item.status.value,
                    f"({item.reason_code})",
                )
    print("  invoice foundation outcome:   ", invoice.outcome.value)
    print("  contract foundation outcome:  ", contract.outcome.value)
    print()
    print("-- business validation (policy", report.policy_version + ")")
    print("  outcome:", report.outcome.value)
    for item in report.rule_results:
        line = f"  {item.rule_id} {item.rule_version} {item.status.value:<7} {item.reason_code}"
        if item.expected_value is not None or item.observed_value is not None:
            line += f"  expected={item.expected_value} observed={item.observed_value}"
        if item.monetary_discrepancy is not None:
            line += f"  discrepancy={item.monetary_discrepancy}"
        print(line)
    for finding in report.input_findings:
        role = "pair" if finding.document_role is None else finding.document_role.value
        print(
            f"  finding [{finding.category.value}] {role} {finding.field_name or '-'}: {finding.reason_code}"
        )
    print("  may_continue_workflow:", report.may_continue_workflow)
    print("  human_review_required:", report.human_review_required)
    print(
        "  financial_approval:",
        report.financial_approval,
        "| payment_action:",
        report.payment_action,
    )
    print()
    print("  CLASSIFICATION:", CLASSIFICATION[report.outcome])
    print()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline business validation demo")
    parser.add_argument(
        "--all", action="store_true", help="run every synthetic scenario in a table"
    )
    args = parser.parse_args(argv)

    print("AWRE offline business validation demo")
    print(
        "All extraction results are SIMULATED by an offline scripted provider. They are not Gemini output."
    )
    print(
        "Passing business rules is not financial approval. No payment is ever initiated."
    )
    print()
    scenarios = {
        item["id"]: item for item in _load("business-scenarios.json")["scenarios"]
    }

    if args.all:
        print(f"{'id':<3} {'outcome':<30} {'failed/blocked rules':<44} title")
        for scenario_id, scenario in scenarios.items():
            *_, report = _run_scenario(scenario)
            flagged = ", ".join(
                f"{item.rule_id}:{item.reason_code}"
                for item in report.rule_results
                if item.status.value == "FAIL"
            ) or ("all rules blocked" if report.input_findings else "none")
            print(
                f"{scenario_id:<3} {report.outcome.value:<30} {flagged:<44} {scenario['title']}"
            )
        return 0

    reports: dict[str, BusinessValidationReport] = {}
    for scenario_id, title in CONTRAST:
        reports[scenario_id] = _print_detail(title, scenarios[scenario_id])

    wrong_amount, genuine = reports["H"], reports["I"]
    print("=" * 78)
    print("Contrast")
    print("=" * 78)
    print("  AI extracts the wrong amount ->", wrong_amount.outcome.value)
    print(
        "  AI extracts the right amount, invoice violates contract ->",
        genuine.outcome.value,
    )
    ok = (
        wrong_amount.outcome is BusinessOutcome.SOURCE_VERIFICATION_REQUIRED
        and genuine.outcome is BusinessOutcome.BUSINESS_EXCEPTION
    )
    print("  distinction observed:", "yes" if ok else "NO")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
