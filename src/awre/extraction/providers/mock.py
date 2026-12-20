"""Deterministic mock extraction provider.

This provider never uses the network. Results are labeled mock-generated.
"""

from __future__ import annotations

from awre.extraction.errors import (
    AuthenticationError,
    PermissionDeniedError,
    RateLimitError,
    RefusedOrBlockedError,
    ServiceUnavailableError,
    TimeoutError_,
    UnsupportedModelError,
)
from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers import mock_responses as payloads
from awre.schemas.document import DocumentKind

SCENARIO_PAYLOADS = {
    "success_contract": payloads.SUCCESS_CONTRACT_JSON,
    "success_invoice": payloads.SUCCESS_INVOICE_JSON,
    "missing_required": payloads.MISSING_REQUIRED_INVOICE_JSON,
    "incorrect_amount": payloads.INCORRECT_AMOUNT_INVOICE_JSON,
    "fabricated_evidence": payloads.FABRICATED_EVIDENCE_INVOICE_JSON,
    "wrong_currency": payloads.WRONG_CURRENCY_INVOICE_JSON,
    "malformed_json": payloads.MALFORMED_JSON,
    "unexpected_fields": payloads.UNEXPECTED_FIELDS_INVOICE_JSON,
    "invalid_response_types": payloads.INVALID_TYPES_INVOICE_JSON,
    "malformed_money": payloads.MALFORMED_MONEY_INVOICE_JSON,
    "model_identity": payloads.MODEL_IDENTITY_INVOICE_JSON,
}


class MockExtractionProvider:
    """Offline provider for tests, local development, and demos."""

    name = "mock"
    mode = "mock"
    model = None

    def __init__(self, scenario: str = "success_invoice") -> None:
        self.scenario = scenario

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        scenario = self.scenario
        if scenario == "success" and request.kind is DocumentKind.CONTRACT:
            scenario = "success_contract"
        elif scenario == "success" and request.kind is DocumentKind.INVOICE:
            scenario = "success_invoice"

        if scenario == "timeout":
            raise TimeoutError_("mock provider timed out")
        if scenario == "rate_limit":
            raise RateLimitError("mock provider rate limited the request")
        if scenario == "authentication_failure":
            raise AuthenticationError("mock provider authentication failed")
        if scenario == "permission_failure":
            raise PermissionDeniedError("mock provider permission denied")
        if scenario == "service_unavailable":
            raise ServiceUnavailableError("mock provider is unavailable")
        if scenario == "unsupported_model":
            raise UnsupportedModelError("mock provider model is unsupported")
        if scenario == "empty_response":
            return ProviderResponse(
                raw_text="",
                provider_name=self.name,
                model=self.model,
                mode=self.mode,
                usage=None,
                mock_generated=True,
            )
        if scenario == "refused_or_blocked":
            return ProviderResponse(
                raw_text=None,
                provider_name=self.name,
                model=self.model,
                mode=self.mode,
                usage=None,
                blocked=True,
                refused=True,
                mock_generated=True,
            )
        if scenario not in SCENARIO_PAYLOADS:
            raise ValueError(f"unknown mock scenario: {scenario}")
        return ProviderResponse(
            raw_text=SCENARIO_PAYLOADS[scenario],
            provider_name=self.name,
            model=self.model,
            mode=self.mode,
            usage=None,
            mock_generated=True,
        )
