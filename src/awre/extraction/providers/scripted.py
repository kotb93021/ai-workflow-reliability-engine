"""Offline scripted provider for tests and demos.

Replays a caller-supplied structured response through the normal extraction
path. It never uses the network and always labels its output mock-generated.
It is not a model and its responses must never be presented as real model
output.

The label strings below are written out literally on purpose. They are
authored independently of the verification rules so that a mistake in one
cannot silently agree with a mistake in the other.
"""

from __future__ import annotations

import json
from collections.abc import Mapping

from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.schemas.document import DocumentKind

_INVOICE_LABELS = (
    ("invoice_id", "Invoice ID"),
    ("vendor_name", "Vendor"),
    ("invoice_date", "Invoice Date"),
    ("currency", "Currency"),
    ("total_amount", "Total Amount"),
    ("contract_reference", "Contract Reference"),
)

_CONTRACT_LABELS = (
    ("contract_id", "Contract ID"),
    ("vendor_name", "Vendor"),
    ("buyer_name", "Buyer"),
    ("effective_date", "Effective Date"),
    ("currency", "Currency"),
    ("total_value", "Total Contract Value"),
    ("payment_terms", "Payment Terms"),
)


def build_mock_payload(
    kind: DocumentKind,
    true_values: Mapping[str, str | None],
    *,
    value_overrides: Mapping[str, str | None] | None = None,
    quote_overrides: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Build a provider-style payload from independently specified document values.

    ``true_values`` are the document's real field values. By default each field
    claims its true value and quotes its true source line. ``value_overrides``
    change only the claimed value (a simulated extraction error). A genuine
    quote with a wrong claimed value is exactly the schema-valid error that
    independent verification must catch. ``quote_overrides`` replace the quote
    text for fields whose source line is formatted differently.
    """

    labels: tuple[tuple[str, str], ...]
    if kind is DocumentKind.INVOICE:
        labels = _INVOICE_LABELS
    elif kind is DocumentKind.CONTRACT:
        labels = _CONTRACT_LABELS
    else:
        raise ValueError("scripted payloads support only invoices and contracts")
    claimed = {} if value_overrides is None else dict(value_overrides)
    quotes = {} if quote_overrides is None else dict(quote_overrides)
    payload: dict[str, object] = {}
    for name, label in labels:
        if name not in true_values:
            raise ValueError(f"true_values is missing the field {name}")
        true_value = true_values[name]
        value = claimed[name] if name in claimed else true_value
        quote = quotes.get(
            name, f"{label}: {'[MISSING]' if true_value is None else true_value}"
        )
        payload[name] = {
            "value": value,
            "quote": quote,
            "page": 1,
            "uncertain": False,
            "uncertainty_reason": None,
        }
    return payload


class ScriptedMockProvider:
    """Offline provider that replays one fixed structured response."""

    name = "mock-scripted"
    mode = "mock"
    model = None

    def __init__(self, payload: Mapping[str, object]) -> None:
        self._raw_text = json.dumps(dict(payload))

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        return ProviderResponse(
            raw_text=self._raw_text,
            provider_name=self.name,
            model=self.model,
            mode=self.mode,
            usage=None,
            mock_generated=True,
        )


class ScriptedByKindProvider:
    """Offline provider that answers each request with the response scripted for its kind.

    A two-document workflow needs one provider that can answer both a contract
    request and an invoice request. Each request is routed by ``request.kind``.
    A kind with no scripted provider raises ``KeyError`` so a missing script can
    never be mistaken for an empty extraction.
    """

    name = "mock-scripted"
    mode = "mock"
    model = None

    def __init__(self, providers: Mapping[DocumentKind, ScriptedMockProvider]) -> None:
        self._providers = dict(providers)

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        return self._providers[request.kind].generate(request)


class FailingScriptedProvider:
    """Offline provider that always raises the given extraction error.

    Used to simulate provider timeouts, rate limits, and authentication failures
    without a network. The error is raised as supplied, so tests and demos choose
    the failure category explicitly.
    """

    name = "mock-failing"
    mode = "mock"
    model = None

    def __init__(self, error: Exception) -> None:
        self._error = error

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        raise self._error


class RawResponseProvider:
    """Offline provider that returns a fixed raw text, for malformed-response simulations."""

    name = "mock-raw"
    mode = "mock"
    model = None

    def __init__(self, raw_text: str | None) -> None:
        self._raw_text = raw_text

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        return ProviderResponse(
            raw_text=self._raw_text,
            provider_name=self.name,
            model=self.model,
            mode=self.mode,
            usage=None,
            mock_generated=True,
        )
