"""HTTP API units that need no running application (REQ-038 to REQ-050).

API-013 to API-016 (upload validation), API-019 (filename sanitization), API-045 (outcome mapping),
API-047 (import boundary), API-048 (no .env), API-049 (offline catalog), API-050 (launcher),
API-052 (no forbidden routes). Expected values are literals written here.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from awre.api import ApiSettings, create_app
from awre.api.__main__ import ACK_FLAG, parse_bind
from awre.api.errors import ApiError
from awre.api.outcomes import ERROR_OUTCOMES, SUCCESS_OUTCOMES, error_for_result
from awre.api.routers import health, invoices, metrics, reviews, workflows
from awre.api.settings import ApiSettingsError
from awre.api.uploads import sanitize_display_name, validate_upload
from awre.extraction.errors import ConfigurationError
from awre.extraction.provider import ProviderRequest
from awre.extraction.providers.offline_demo import (
    DEMO_CATALOG,
    OfflineDemoProvider,
    text_digest,
)
from awre.schemas.document import DocumentKind
from awre.workflows.states import RoutingOutcome
from tests.api_helpers import REPO_ROOT
from tests.business_helpers import document_fixture

SRC = REPO_ROOT / "src" / "awre"


# ------------------------------------------------------------------------------------- settings


def test_settings_defaults_and_validation() -> None:
    settings = ApiSettings.from_environment({})
    assert settings.mode == "offline"
    assert settings.database_path == Path("runtime") / "awre-api.db"
    assert (settings.max_file_bytes, settings.max_pdf_pages) == (1_048_576, 20)
    assert settings.max_upload_body_bytes == 2 * 1_048_576 + 16 * 1024
    assert ApiSettings.from_environment({"AWRE_API_MODE": "gemini"}).mode == "gemini"
    for bad in (
        {"AWRE_API_MODE": "live"},
        {"AWRE_MAX_FILE_BYTES": "0"},
        {"AWRE_MAX_PDF_PAGES": "x"},
    ):
        with pytest.raises(ApiSettingsError):
            ApiSettings.from_environment(bad)
    with pytest.raises(ApiSettingsError):
        ApiSettings(database_path=Path("x.db"), max_file_bytes=0)
    with pytest.raises(ApiSettingsError):
        ApiSettings(database_path=Path("x.db"), mode="mock")  # type: ignore[arg-type]


# ------------------------------------------------------------------------- API-019 sanitization


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("invoice.txt", "invoice.txt"),
        ("../../etc/passwd.txt", "passwd.txt"),
        ("..\\..\\windows\\system32\\evil.txt", "evil.txt"),
        ("C:\\Users\\omar\\secret.txt", "secret.txt"),
        ("/abs/path/contract.pdf", "contract.txt"),
        (
            "CON.txt",
            "CON.txt",
        ),  # reserved device names are harmless: the disk name is generated
        ("a\x00b.txt", "ab.txt"),
        ("evil\r\nSet-Cookie: x.txt", "evilSet-Cookie_ x.txt"),
        (
            "<script>alert(1)</script>.txt",
            "script.txt",
        ),  # the basename after the slash is kept`r`n        ("<b onload=x>.txt", "_b onload_x_.txt"),
        ("   ...   .txt", "invoice.txt"),
        ("", "invoice.txt"),
        (None, "invoice.txt"),
        ("x" * 500 + ".txt", "x" * 64 + ".txt"),
        ("naïve-ünicode.txt", "na_ve-_nicode.txt"),
    ],
)
def test_api_019_display_names_are_basenames_in_a_restricted_alphabet(
    raw: str | None, expected: str
) -> None:
    assert sanitize_display_name(raw, "invoice", "txt") == expected


def test_api_019_a_display_name_can_never_contain_a_separator_or_a_traversal_segment() -> (
    None
):
    hostile = [
        "../x",
        "..\\x",
        "a/../../b",
        "....//....//x",
        "%2e%2e%2fx",
        "x:y",
        "x|y",
        "x*y",
        "x?y",
    ]
    for raw in hostile:
        name = sanitize_display_name(raw, "contract", "txt")
        assert (
            "/" not in name
            and "\\" not in name
            and ".." not in name.replace(".txt", "")
        )
        assert all(ch.isalnum() or ch in "._ -" for ch in name)


# --------------------------------------------------------------------------- upload validation


def _error(**kwargs: object) -> tuple[int, str]:
    with pytest.raises(ApiError) as raised:
        validate_upload(**kwargs)  # type: ignore[arg-type]
    return raised.value.status_code, raised.value.code


def test_api_013_unsupported_formats_are_415() -> None:
    base = {"role": "invoice", "max_bytes": 100}
    assert _error(**base, filename="a.docx", content_type=None, data=b"hello") == (
        415,
        "UNSUPPORTED_DOCUMENT_FORMAT",
    )
    assert _error(**base, filename="a", content_type=None, data=b"hello") == (
        415,
        "UNSUPPORTED_DOCUMENT_FORMAT",
    )
    assert _error(**base, filename=None, content_type=None, data=b"hello") == (
        415,
        "UNSUPPORTED_DOCUMENT_FORMAT",
    )
    # A binary file (NUL bytes) that is not a PDF is not text, whatever its name says.
    assert _error(**base, filename="a.txt", content_type=None, data=b"MZ\x00\x01") == (
        415,
        "UNSUPPORTED_DOCUMENT_FORMAT",
    )


def test_api_013_extension_content_and_declared_type_must_agree() -> None:
    base = {"role": "contract", "max_bytes": 1000}
    pdf = b"%PDF-1.4\n%fake"
    assert _error(**base, filename="a.txt", content_type="text/plain", data=pdf) == (
        415,
        "DOCUMENT_TYPE_MISMATCH",
    )
    assert _error(
        **base, filename="a.pdf", content_type="application/pdf", data=b"plain text"
    ) == (
        415,
        "DOCUMENT_TYPE_MISMATCH",
    )
    assert _error(
        **base, filename="a.txt", content_type="application/pdf", data=b"plain text"
    ) == (
        415,
        "DOCUMENT_TYPE_MISMATCH",
    )
    assert _error(
        **base, filename="a.txt", content_type="image/png", data=b"plain text"
    ) == (
        415,
        "DOCUMENT_TYPE_MISMATCH",
    )


def test_api_013_agreeing_uploads_are_accepted_and_get_generated_disk_names() -> None:
    txt = validate_upload(
        "contract", "My Contract.TXT", "text/plain; charset=utf-8", b"hello", 100
    )
    assert (txt.document_type, txt.display_name, txt.disk_name) == (
        "txt",
        "My Contract.txt",
        "contract.txt",
    )
    pdf = validate_upload("invoice", "inv.pdf", "application/pdf", b"%PDF-1.7 x", 100)
    assert (pdf.document_type, pdf.disk_name) == ("pdf", "invoice.pdf")
    # A generic content type or none at all is accepted; the bytes decide.
    assert (
        validate_upload(
            "invoice", "i.txt", "application/octet-stream", b"x", 100
        ).document_type
        == "txt"
    )
    assert validate_upload("invoice", "i.txt", None, b"x", 100).document_type == "txt"


def test_api_015_an_empty_file_is_422() -> None:
    assert _error(
        role="invoice", filename="a.txt", content_type=None, data=b"", max_bytes=10
    ) == (
        422,
        "DOCUMENT_EMPTY",
    )


def test_api_016_the_per_file_limit_is_exact() -> None:
    assert (
        validate_upload("invoice", "a.txt", None, b"x" * 10, 10).data == b"x" * 10
    )  # at the limit
    assert _error(
        role="invoice",
        filename="a.txt",
        content_type=None,
        data=b"x" * 11,
        max_bytes=10,
    ) == (
        413,
        "FILE_TOO_LARGE",
    )


# ------------------------------------------------------------------------ API-045 outcome table


def test_api_045_every_routing_outcome_has_exactly_one_documented_mapping() -> None:
    all_outcomes = set(RoutingOutcome)
    assert SUCCESS_OUTCOMES | ERROR_OUTCOMES == all_outcomes
    assert SUCCESS_OUTCOMES & ERROR_OUTCOMES == set()
    assert {o.value for o in SUCCESS_OUTCOMES} == {
        "READY_FOR_HUMAN_REVIEW",
        "SOURCE_VERIFICATION_REQUIRED",
        "BUSINESS_EXCEPTION",
        "DUPLICATE_BLOCKED",
        "DUPLICATE_CONFLICT",
        "IDEMPOTENT_REPLAY",
    }
    assert {o.value for o in ERROR_OUTCOMES} == {
        "IDEMPOTENCY_CONFLICT",
        "RETRYABLE_FAILURE",
        "PROCESSING_FAILED",
    }


def test_api_045_an_unrecognized_outcome_is_a_500_never_a_success() -> None:
    fake = SimpleNamespace(
        routing_outcome="SOMETHING_NEW", exception=None, reason_codes=("X",)
    )
    error = error_for_result(fake, "offline", {"outcome": "SOMETHING_NEW"})
    assert error is not None
    assert (error.status_code, error.code) == (500, "WORKFLOW_PROCESSING_FAILED")


def test_api_045_a_retryable_failure_is_always_retryable_503() -> None:
    result = SimpleNamespace(
        routing_outcome=RoutingOutcome.RETRYABLE_FAILURE,
        exception=None,
        reason_codes=("UNKNOWN",),
    )
    error = error_for_result(result, "offline", {})
    assert error is not None
    assert (error.status_code, error.retryable) == (503, True)
    assert error.details["retry_with_same_request"] is True


# ----------------------------------------------------------------------- API-047 import boundary


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
    return names


def test_api_047_only_the_api_package_imports_a_web_framework() -> None:
    web = ("fastapi", "starlette", "uvicorn", "multipart", "httpx")
    offenders = []
    scanned = 0
    for path in SRC.rglob("*.py"):
        relative = path.relative_to(SRC).as_posix()
        if relative.startswith("api/") or relative.startswith("dashboard/"):
            continue
        scanned += 1
        offenders += [
            (relative, name) for name in _imports(path) if name.split(".")[0] in web
        ]
    assert scanned > 60
    assert offenders == []


def test_api_047_the_api_package_has_no_sql_and_does_not_import_sqlite() -> None:
    for path in (SRC / "api").rglob("*.py"):
        assert "sqlite3" not in _imports(path), path.name
        text = path.read_text(encoding="utf-8").upper()
        for statement in (
            "SELECT ",
            "INSERT INTO",
            "UPDATE ",
            "DELETE FROM",
            "CREATE TABLE",
        ):
            assert statement not in text.replace("\n", " "), (path.name, statement)


# ------------------------------------------------------------------------------ API-048 no .env


def test_api_048_the_offline_api_never_reads_a_dotenv_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient

    from tests.api_helpers import ApiEnv, submit

    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the offline API read a .env file")

    monkeypatch.setattr("awre.config.read_dotenv", forbidden)
    monkeypatch.setattr("awre.config.default_env_file", forbidden)
    env = ApiEnv(tmp_path)
    with TestClient(env.app(), raise_server_exceptions=False) as client:
        assert client.get("/health").status_code == 200
        response = submit(client, "no-dotenv-1")
        assert (response.status_code, response.json()["data"]["outcome"]) == (
            200,
            "READY_FOR_HUMAN_REVIEW",
        )


def test_api_048_from_environment_reads_only_the_process_environment(
    tmp_path: Path,
) -> None:
    dotenv = tmp_path / "dotenv"
    dotenv.write_text("AWRE_API_MODE=gemini\nAWRE_MAX_FILE_BYTES=7\n", encoding="utf-8")
    settings = ApiSettings.from_environment({"AWRE_ENV_FILE": str(dotenv)})
    assert (settings.mode, settings.max_file_bytes) == ("offline", 1_048_576)


# ---------------------------------------------------------------------------- API-049 catalog


FIXTURE_BY_SAMPLE = {
    "samples/contracts/valid-contract-001.txt": "valid-contract-001",
    "samples/invoices/matching-invoice-001.txt": "matching-invoice-001",
    "samples/invoices/amount-discrepancy-invoice-001.txt": "amount-discrepancy-invoice-001",
    "samples/invoices/conflicting-amount-invoice-001.txt": "conflicting-amount-invoice-001",
}


def test_api_049_the_catalog_covers_exactly_the_documented_samples() -> None:
    assert sorted(entry.sample for entry in DEMO_CATALOG) == sorted(
        [*FIXTURE_BY_SAMPLE, "samples/invoices/api-demo-misread-total-001.txt"]
    )


@pytest.mark.parametrize("entry", DEMO_CATALOG, ids=lambda e: e.sample)
def test_api_049_each_entry_matches_its_sample_document(entry) -> None:  # type: ignore[no-untyped-def]
    text = (REPO_ROOT / entry.sample).read_text(encoding="utf-8")
    assert "\r" not in text
    assert text_digest(text) == entry.text_sha256
    assert (
        text_digest(text.replace("\n", "\r\n")) == entry.text_sha256
    )  # line endings do not matter


@pytest.mark.parametrize("sample", sorted(FIXTURE_BY_SAMPLE))
def test_api_049_catalog_values_equal_the_independent_fixture_values(
    sample: str,
) -> None:
    entry = next(item for item in DEMO_CATALOG if item.sample == sample)
    fixture = document_fixture(FIXTURE_BY_SAMPLE[sample])
    assert fixture["source_path"] == sample
    assert dict(entry.true_values) == fixture["fields"]
    assert entry.kind is DocumentKind(fixture["kind"])
    assert dict(entry.simulated_misreads) == {}


def test_api_049_the_misread_sample_claims_a_value_the_document_does_not_contain() -> (
    None
):
    entry = next(
        item
        for item in DEMO_CATALOG
        if item.sample.endswith("api-demo-misread-total-001.txt")
    )
    text = (REPO_ROOT / entry.sample).read_text(encoding="utf-8")
    assert "Total Amount: 1250.00" in text and "9999.00" not in text
    assert dict(entry.true_values) == {
        "invoice_id": "INV-2090",
        "vendor_name": "Northwind Demo Supplies LLC",
        "invoice_date": "2026-02-10",
        "currency": "USD",
        "total_amount": "1250.00",
        "contract_reference": "CTR-1001",
    }
    assert dict(entry.simulated_misreads) == {"total_amount": "9999.00"}


def _request(kind: DocumentKind, text: str) -> ProviderRequest:
    return ProviderRequest(
        kind=kind,
        document_text=text,
        prompt_version="p",
        system_instruction="s",
        user_prompt="u",
        response_schema={},
        max_output_tokens=10,
    )


def test_api_049_an_unknown_document_is_refused_not_fabricated() -> None:
    provider = OfflineDemoProvider()
    with pytest.raises(ConfigurationError):
        provider.generate(
            _request(DocumentKind.INVOICE, "Invoice ID: INV-9999\nTotal Amount: 5.00\n")
        )
    with pytest.raises(ConfigurationError):
        provider.generate(_request(DocumentKind.INVOICE, ""))
    # A known contract presented as an invoice is refused too.
    contract_text = (REPO_ROOT / "samples/contracts/valid-contract-001.txt").read_text(
        encoding="utf-8"
    )
    with pytest.raises(ConfigurationError):
        provider.generate(_request(DocumentKind.INVOICE, contract_text))


def test_api_049_a_known_document_is_labeled_simulated_and_carries_the_catalog_values() -> (
    None
):
    text = (REPO_ROOT / "samples/invoices/matching-invoice-001.txt").read_text(
        encoding="utf-8"
    )
    response = OfflineDemoProvider().generate(_request(DocumentKind.INVOICE, text))
    assert (response.provider_name, response.mode, response.mock_generated) == (
        "offline-demo-simulated",
        "mock",
        True,
    )
    payload = json.loads(response.raw_text or "")
    assert payload["total_amount"]["value"] == "1250.00"
    assert payload["invoice_id"]["quote"] == "Invoice ID: INV-2001"


# ---------------------------------------------------------------------------- API-050 launcher


def test_api_050_the_launcher_binds_to_loopback_by_default() -> None:
    assert parse_bind([]) == ("127.0.0.1", 8000)
    assert parse_bind(["--port", "8123"]) == ("127.0.0.1", 8123)
    assert parse_bind(["--host", "localhost"]) == ("localhost", 8000)


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.20", "::", "example.com", ""])
def test_api_050_a_non_loopback_host_is_refused_without_the_acknowledgement(
    host: str,
) -> None:
    with pytest.raises(SystemExit) as raised:
        parse_bind(["--host", host])
    assert raised.value.code == 2
    assert parse_bind(["--host", host, ACK_FLAG])[0] == host


@pytest.mark.parametrize("port", ["0", "65536", "-1"])
def test_api_050_an_invalid_port_is_refused(port: str) -> None:
    with pytest.raises(SystemExit):
        parse_bind(["--port", port])


# ---------------------------------------------------------------------- API-052 forbidden routes


EXPECTED_ROUTES = {
    ("GET", "/health"),
    ("POST", "/api/v1/workflows"),
    ("GET", "/api/v1/workflows"),
    ("GET", "/api/v1/workflows/{execution_id}"),
    ("GET", "/api/v1/invoices"),
    ("GET", "/api/v1/reviews"),
    ("GET", "/api/v1/reviews/{review_item_id}"),
    ("POST", "/api/v1/reviews/{review_item_id}/decision"),
    ("GET", "/api/v1/metrics"),
}
FRAMEWORK_ROUTES = {
    "/openapi.json",
    "/docs",
    "/docs/oauth2-redirect",
    "/redoc",
    "/dashboard",
    "/dashboard/",
    "/dashboard/static",
}


def test_api_052_the_application_exposes_exactly_the_documented_routes(
    tmp_path: Path,
) -> None:
    app = create_app(ApiSettings(database_path=tmp_path / "x.db"))
    documented: set[tuple[str, str]] = set()
    for path, operations in app.openapi()["paths"].items():
        documented.update((method.upper(), path) for method in operations)
    assert documented == EXPECTED_ROUTES

    # Routes the OpenAPI document could hide: every route on every router, and any route
    # registered directly on the application, must be one of the documented ones or a framework page.
    registered: set[tuple[str, str]] = set()
    for module in (health, workflows, invoices, reviews, metrics):
        for route in module.router.routes:
            registered.update(
                (m, route.path) for m in route.methods - {"HEAD", "OPTIONS"}
            )  # type: ignore[attr-defined]
    assert registered == EXPECTED_ROUTES
    direct = {
        getattr(route, "path", None)
        for route in app.router.routes
        if not type(route).__name__.startswith("_")
    }
    assert direct <= FRAMEWORK_ROUTES
    dashboard_paths = {
        route.path
        for route in app.router.routes
        if getattr(route, "path", "").startswith("/dashboard")
    }
    assert "/dashboard/static" in dashboard_paths

    forbidden = (
        "approve",
        "approval",
        "pay",
        "webhook",
        "notify",
        "notification",
        "cache",
        "n8n",
    )
    assert not [
        path
        for _, path in documented
        if any(word in path.lower() for word in forbidden)
    ]
