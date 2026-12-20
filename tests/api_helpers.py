"""Helpers for the HTTP API tests (Day 003 Task 002).

The real FastAPI application runs through an HTTP test client on real SQLite files in temporary
directories, with the real workflow components. Only the extraction provider and named fault
points are replaced. Expected values live in the tests as literals; database state is read with
independent SQL through a separate read-only connection (``tests.persistence_helpers``).

No test here reads a ``.env`` file: the autouse fixture in ``tests/conftest.py`` points
``AWRE_ENV_FILE`` at a nonexistent file, and the offline API never loads one anyway.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from awre.api import ApiSettings, create_app
from awre.extraction.provider import ExtractionProvider

REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLES = REPO_ROOT / "samples"

CONTRACT = SAMPLES / "contracts" / "valid-contract-001.txt"
MATCHING = SAMPLES / "invoices" / "matching-invoice-001.txt"  # INV-2001, 1250.00
OVERBILLED = (
    SAMPLES / "invoices" / "amount-discrepancy-invoice-001.txt"
)  # INV-2002, 1400.00
CONFLICT = (
    SAMPLES / "invoices" / "conflicting-amount-invoice-001.txt"
)  # INV-2001, 1300.00
MISREAD = (
    SAMPLES / "invoices" / "api-demo-misread-total-001.txt"
)  # INV-2090, simulated misread

WORKFLOWS = "/api/v1/workflows"


class ApiEnv:
    """One application, one database file and one upload temp root."""

    def __init__(self, tmp_path: Path, **overrides: Any) -> None:
        self.tmp_path = tmp_path
        self.db = tmp_path / "awre.db"
        self.uploads = tmp_path / "uploads"
        self.settings = ApiSettings(
            database_path=self.db, upload_temp_root=self.uploads, **overrides
        )

    def app(
        self,
        provider: ExtractionProvider | None = None,
        **kwargs: Any,
    ) -> Any:
        if provider is not None:
            kwargs["provider_factory"] = lambda settings: provider
        return create_app(self.settings, **kwargs)

    @contextmanager
    def client(
        self, provider: ExtractionProvider | None = None, **kwargs: Any
    ) -> Iterator[TestClient]:
        # raise_server_exceptions=False: an unexpected error must surface as the API's 500
        # response, which is exactly what the tests observe.
        with TestClient(
            self.app(provider, **kwargs), raise_server_exceptions=False
        ) as client:
            yield client

    def leftover_uploads(self) -> list[str]:
        return (
            []
            if not self.uploads.exists()
            else sorted(path.name for path in self.uploads.iterdir())
        )


def files_for(
    contract: Path | bytes = CONTRACT,
    invoice: Path | bytes = MATCHING,
    *,
    contract_name: str = "contract.txt",
    invoice_name: str = "invoice.txt",
    contract_type: str = "text/plain",
    invoice_type: str = "text/plain",
) -> dict[str, tuple[str, bytes, str]]:
    def data(source: Path | bytes) -> bytes:
        return source if isinstance(source, bytes) else source.read_bytes()

    return {
        "contract": (contract_name, data(contract), contract_type),
        "invoice": (invoice_name, data(invoice), invoice_type),
    }


def submit(
    client: TestClient,
    key: str | None,
    contract: Path | bytes = CONTRACT,
    invoice: Path | bytes = MATCHING,
    **file_options: Any,
) -> Any:
    headers = {} if key is None else {"Idempotency-Key": key}
    return client.post(
        WORKFLOWS, files=files_for(contract, invoice, **file_options), headers=headers
    )


def error_code(response: Any) -> str:
    return str(response.json()["error"]["code"])


ProviderFactory = Callable[[ApiSettings], ExtractionProvider]
