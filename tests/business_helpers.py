"""Helpers for business validation tests.

Only the external provider boundary is replaced. Ingestion, extraction
orchestration, schema validation, semantic verification, and business
validation all run for real. Expected values come from JSON fixtures that are
separate from both the source documents and the code under test.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from awre.business import BusinessValidationReport, BusinessValidationService
from awre.extraction.providers.scripted import ScriptedMockProvider, build_mock_payload
from awre.pipeline.models import PipelineResult
from awre.pipeline.service import FoundationPipeline
from awre.schemas.document import DocumentKind

REPO_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_DIR = REPO_ROOT / "tests" / "fixtures" / "expected"

CONTRACT_FIXTURE = "valid-contract-001"
MATCHING_INVOICE_FIXTURE = "matching-invoice-001"


def load_json(name: str) -> dict[str, Any]:
    return json.loads((EXPECTED_DIR / name).read_text(encoding="utf-8"))


def load_scenarios() -> list[dict[str, Any]]:
    return load_json("business-scenarios.json")["scenarios"]


def scenario_by_id(scenario_id: str) -> dict[str, Any]:
    for scenario in load_scenarios():
        if scenario["id"] == scenario_id:
            return scenario
    raise KeyError(scenario_id)


def document_fixture(fixture_id: str) -> dict[str, Any]:
    return load_json(f"{fixture_id}.json")


def provider_for(
    fixture_id: str, ai: dict[str, Any] | None = None
) -> ScriptedMockProvider:
    fixture = document_fixture(fixture_id)
    kind = DocumentKind(fixture["kind"])
    spec = {"mode": "faithful"} if ai is None else ai
    payload = build_mock_payload(
        kind,
        fixture["fields"],
        value_overrides=spec.get("value_overrides"),
        quote_overrides=spec.get("quote_overrides"),
    )
    return ScriptedMockProvider(payload)


def run_fixture(
    fixture_id: str,
    ai: dict[str, Any] | None = None,
    *,
    provider: Any | None = None,
) -> PipelineResult:
    fixture = document_fixture(fixture_id)
    chosen = provider_for(fixture_id, ai) if provider is None else provider
    return FoundationPipeline(chosen).run(
        REPO_ROOT / fixture["source_path"],
        kind=DocumentKind(fixture["kind"]),
    )


def run_scenario(
    scenario: dict[str, Any],
) -> tuple[PipelineResult, PipelineResult, BusinessValidationReport]:
    contract = run_fixture(
        scenario["contract"]["fixture"], scenario["contract"].get("ai")
    )
    invoice = run_fixture(scenario["invoice"]["fixture"], scenario["invoice"].get("ai"))
    report = BusinessValidationService().validate(contract, invoice)
    return contract, invoice, report


def verified_pair(
    invoice_fixture: str = MATCHING_INVOICE_FIXTURE,
    invoice_ai: dict[str, Any] | None = None,
) -> tuple[PipelineResult, PipelineResult]:
    return run_fixture(CONTRACT_FIXTURE), run_fixture(invoice_fixture, invoice_ai)
