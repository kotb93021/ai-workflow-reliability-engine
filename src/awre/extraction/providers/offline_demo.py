"""Offline, simulated extraction for the local demo API (REQ-039).

This is NOT an AI model and NOT a general extractor. It recognizes a small, closed catalog of
synthetic sample documents by the SHA-256 of their (newline-normalized) text and replays
explicitly labeled, scripted field values for them. Any other document is refused with a
configuration error; nothing is ever guessed or fabricated for an unknown document.

The catalog values are written out literally here. They are NOT read from the test fixtures
under ``tests/fixtures/expected``; a test cross-checks the two independently. One entry
(``INV-2090``) deliberately claims a wrong total, to simulate an AI misreading a document, so the
independent source verification can be shown to catch it.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field

from awre.extraction.errors import ConfigurationError
from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers.scripted import ScriptedMockProvider, build_mock_payload
from awre.schemas.document import DocumentKind

PROVIDER_NAME = "offline-demo-simulated"
MODE = "mock"


def text_digest(document_text: str) -> str:
    """SHA-256 of the document text with Windows line endings normalized to LF."""

    return hashlib.sha256(
        document_text.replace("\r\n", "\n").encode("utf-8")
    ).hexdigest()


@dataclass(frozen=True)
class DemoDocument:
    sample: str
    kind: DocumentKind
    text_sha256: str
    true_values: Mapping[str, str | None]
    simulated_misreads: Mapping[str, str | None] = field(default_factory=dict)


_NORTHWIND = "Northwind Demo Supplies LLC"

DEMO_CATALOG: tuple[DemoDocument, ...] = (
    DemoDocument(
        sample="samples/contracts/valid-contract-001.txt",
        kind=DocumentKind.CONTRACT,
        text_sha256="36794e0fe187e0543d27609bf2778e85aaf28c034e49acf3c42d5c85b0fa4ab7",
        true_values={
            "contract_id": "CTR-1001",
            "vendor_name": _NORTHWIND,
            "buyer_name": "Contoso Example Buyer Ltd",
            "effective_date": "2026-01-15",
            "currency": "USD",
            "total_value": "1250.00",
            "payment_terms": "Net 30",
        },
    ),
    DemoDocument(
        sample="samples/invoices/matching-invoice-001.txt",
        kind=DocumentKind.INVOICE,
        text_sha256="1d190bee37bdbab323bc9d92d6ee0c15a2890a9f86da69e579c4c5d728e0d7f2",
        true_values={
            "invoice_id": "INV-2001",
            "vendor_name": _NORTHWIND,
            "invoice_date": "2026-02-01",
            "currency": "USD",
            "total_amount": "1250.00",
            "contract_reference": "CTR-1001",
        },
    ),
    DemoDocument(
        sample="samples/invoices/amount-discrepancy-invoice-001.txt",
        kind=DocumentKind.INVOICE,
        text_sha256="8d4a025e32504216adcc474e08368580ce69efc90319e89c544adb6b638288c2",
        true_values={
            "invoice_id": "INV-2002",
            "vendor_name": _NORTHWIND,
            "invoice_date": "2026-02-02",
            "currency": "USD",
            "total_amount": "1400.00",
            "contract_reference": "CTR-1001",
        },
    ),
    DemoDocument(
        sample="samples/invoices/conflicting-amount-invoice-001.txt",
        kind=DocumentKind.INVOICE,
        text_sha256="8656caf6d4e543c95fd36492e922790077e413d0777399543cb3155d65491425",
        true_values={
            "invoice_id": "INV-2001",
            "vendor_name": _NORTHWIND,
            "invoice_date": "2026-02-01",
            "currency": "USD",
            "total_amount": "1300.00",
            "contract_reference": "CTR-1001",
        },
    ),
    DemoDocument(
        sample="samples/invoices/api-demo-misread-total-001.txt",
        kind=DocumentKind.INVOICE,
        text_sha256="e7385d69706c8a5d4ef87d1e4d2b64dc0e9db23e00f266b835274a808615e807",
        true_values={
            "invoice_id": "INV-2090",
            "vendor_name": _NORTHWIND,
            "invoice_date": "2026-02-10",
            "currency": "USD",
            "total_amount": "1250.00",
            "contract_reference": "CTR-1001",
        },
        # The document says 1250.00. The simulated reader claims 9999.00 while quoting the real
        # line, which is the schema-valid error that independent verification must catch.
        simulated_misreads={"total_amount": "9999.00"},
    ),
)


class OfflineDemoProvider:
    """Replays labeled scripted extractions for the closed demo catalog. Never uses a network."""

    name = PROVIDER_NAME
    mode = MODE
    model: str | None = None

    def __init__(self, catalog: tuple[DemoDocument, ...] = DEMO_CATALOG) -> None:
        self._by_digest = {entry.text_sha256: entry for entry in catalog}
        if len(self._by_digest) != len(catalog):
            raise ValueError("the demo catalog has duplicate document digests")

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        entry = self._by_digest.get(text_digest(request.document_text))
        if entry is None:
            raise ConfigurationError(
                "the offline demo extractor does not recognize this document; it only reads the "
                "documented synthetic sample documents"
            )
        if entry.kind is not request.kind:
            raise ConfigurationError(
                "the offline demo extractor recognized the document as a different kind"
            )
        payload = build_mock_payload(
            entry.kind,
            entry.true_values,
            value_overrides=dict(entry.simulated_misreads),
        )
        response = ScriptedMockProvider(payload).generate(request)
        return ProviderResponse(
            raw_text=response.raw_text,
            provider_name=self.name,
            model=self.model,
            mode=self.mode,
            usage=None,
            mock_generated=True,
        )
