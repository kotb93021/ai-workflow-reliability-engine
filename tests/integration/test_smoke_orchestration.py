"""Offline checks for live-smoke orchestration with an injected provider."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from awre.extraction.providers.gemini import GeminiExtractionProvider
from awre.extraction.providers.mock_responses import (
    INCORRECT_AMOUNT_INVOICE_JSON,
    SUCCESS_INVOICE_JSON,
)
from awre.pipeline.models import FoundationOutcome
from awre.pipeline.service import FoundationPipeline
from awre.schemas.document import DocumentKind

REPO_ROOT = Path(__file__).resolve().parents[2]


class FakeGeminiModels:
    def __init__(self, response) -> None:
        self.response = response
        self.calls: list[dict] = []

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


class FakeGeminiClient:
    def __init__(self, response) -> None:
        self.models = FakeGeminiModels(response)


def test_smoke_orchestration_requires_semantic_verification() -> None:
    client = FakeGeminiClient(
        SimpleNamespace(
            text=SUCCESS_INVOICE_JSON,
            usage_metadata=None,
            candidates=[],
            prompt_feedback=None,
            model_version="simulated-response-model",
        )
    )
    provider = GeminiExtractionProvider(
        api_key=None,
        model="gemini-3.8-flash",
        timeout_seconds=5,
        enable_live=True,
        client=client,
    )
    result = FoundationPipeline(provider).run(
        REPO_ROOT / "samples/invoices/matching-invoice-001.txt",
        kind=DocumentKind.INVOICE,
    )
    assert len(client.models.calls) == 1
    assert result.outcome is FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
    assert result.verification is not None
    assert result.extraction_evidence is not None
    assert (
        result.extraction_evidence.response_model_version == "simulated-response-model"
    )
    assert result.evidence.financial_approval is False


def test_smoke_orchestration_does_not_pass_on_api_success_alone() -> None:
    client = FakeGeminiClient(
        SimpleNamespace(
            text=INCORRECT_AMOUNT_INVOICE_JSON,
            usage_metadata=None,
            candidates=[],
            prompt_feedback=None,
            model_version=None,
        )
    )
    provider = GeminiExtractionProvider(
        api_key=None,
        model="gemini-3.8-flash",
        timeout_seconds=5,
        enable_live=True,
        client=client,
    )
    result = FoundationPipeline(provider).run(
        REPO_ROOT / "samples/invoices/matching-invoice-001.txt",
        kind=DocumentKind.INVOICE,
    )
    assert result.extraction is not None
    assert result.extraction.status.state.value == "succeeded"
    assert result.outcome is FoundationOutcome.REVIEW_REQUIRED
    assert result.outcome is not FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE
