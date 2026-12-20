"""HTTP API: submission, idempotency, upload safety and failure mapping (API-001 to API-025,
API-040 to API-046).

The real FastAPI application runs through an HTTP test client against a real SQLite file in a
temporary directory, with the real workflow components. Only the extraction provider and named fault
points are replaced. Expected values are literals; persisted effects are read with independent SQL.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.api_helpers import (
    CONFLICT,
    CONTRACT,
    MATCHING,
    MISREAD,
    OVERBILLED,
    REPO_ROOT,
    WORKFLOWS,
    ApiEnv,
    error_code,
    files_for,
    submit,
)
from tests.persistence_helpers import count, query, raw_reader, table_counts

from awre.api import ApiSettings, ApiStartupError, create_app
from awre.extraction.errors import AuthenticationError, TimeoutError_
from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers.offline_demo import OfflineDemoProvider
from awre.persistence import AFTER_COMMIT, FaultInjector, open_stores
from awre.persistence.errors import SchemaVersionError

CONTRACT_SHA = "36794e0fe187e0543d27609bf2778e85aaf28c034e49acf3c42d5c85b0fa4ab7"
MATCHING_SHA = "1d190bee37bdbab323bc9d92d6ee0c15a2890a9f86da69e579c4c5d728e0d7f2"
NOTHING = {
    "invoice_records": 0,
    "deduplication_executions": 0,
    "workflow_executions": 0,
    "workflow_events": 0,
    "review_items": 0,
}
SECRET = "sk-TEST-SECRET-0123456789"


class RecordingProvider:
    """Wraps the real offline demo provider. Counts calls and can fail on demand."""

    name = "offline-demo-simulated"
    mode = "mock"
    model = None

    def __init__(self) -> None:
        self.inner = OfflineDemoProvider()
        self.calls = 0
        self.fail_with: Exception | None = None
        self.seen_files: list[list[str]] = []
        self.watch: Path | None = None
        self.gate: threading.Event | None = None
        self.entered = threading.Event()

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        self.calls += 1
        self.entered.set()
        if self.watch is not None and self.watch.exists():
            self.seen_files.append(
                sorted(p.name for p in self.watch.rglob("*") if p.is_file())
            )
        if self.gate is not None:
            assert self.gate.wait(timeout=20), "the test never released the provider"
        if self.fail_with is not None:
            raise self.fail_with
        return self.inner.generate(request)


def rows(env: ApiEnv, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in query(env.db, sql, params)]


def nothing_stored(env: ApiEnv) -> bool:
    return env.db.exists() and table_counts(env.db) == NOTHING


# ------------------------------------------------------------------------------------- API-001


def test_api_001_the_factory_builds_independent_applications(tmp_path: Path) -> None:
    one, two = ApiEnv(tmp_path / "one"), ApiEnv(tmp_path / "two")
    with one.client() as first, two.client() as second:
        assert submit(first, "k").status_code == 200
        assert first.get("/api/v1/workflows").json()["page"]["total"] == 1
        assert (
            second.get("/api/v1/workflows").json()["page"]["total"] == 0
        )  # a different database
    assert count(one.db, "workflow_executions") == 1
    assert count(two.db, "workflow_executions") == 0


def test_api_001_startup_creates_the_schema_at_the_latest_version(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path / "nested" / "dir")  # even the parent directory is created
    assert not env.db.exists()
    with env.client() as client:
        assert client.get("/health").json()["schema_version"] == 3
    assert [
        tuple(r)
        for r in query(env.db, "SELECT version FROM schema_migrations ORDER BY version")
    ] == [(1,), (2,), (3,)]


def test_api_001_a_newer_schema_fails_startup_explicitly(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    with env.client():
        pass
    conn = sqlite3.connect(str(env.db), isolation_level=None)
    conn.execute(
        "INSERT INTO schema_migrations VALUES (99, 'future', ?, '2030-01-01T00:00:00+00:00')",
        ("a" * 64,),
    )
    conn.close()
    with pytest.raises(SchemaVersionError, match="newer"):
        with TestClient(env.app()):
            pass  # pragma: no cover


def test_api_001_gemini_mode_without_trusted_configuration_fails_startup_with_no_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = ApiEnv(tmp_path, mode="gemini")
    with pytest.raises(ApiStartupError, match="AWRE_PROVIDER=gemini"):
        with TestClient(env.app()):
            pass  # pragma: no cover
    # Even with the provider named, live execution must be explicitly enabled; nothing is called.
    monkeypatch.setenv("AWRE_PROVIDER", "gemini")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ApiStartupError) as raised:
        with TestClient(env.app()):
            pass  # pragma: no cover
    assert str(raised.value) == (
        "gemini mode is not configured (missing: AWRE_ENABLE_LIVE_LLM, GEMINI_API_KEY, GEMINI_MODEL)"
    )


def test_api_001_gemini_mode_starts_only_from_trusted_server_configuration_and_health_calls_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A syntactically valid configuration with a dummy value. Startup builds the provider object
    # but makes no network call; /health never calls the provider either.
    monkeypatch.setenv("AWRE_PROVIDER", "gemini")
    monkeypatch.setenv("AWRE_ENABLE_LIVE_LLM", "true")
    monkeypatch.setenv("GEMINI_MODEL", "test-model-name")
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-not-a-real-key")
    env = ApiEnv(tmp_path, mode="gemini")
    with env.client() as client:
        health = client.get("/health").json()
    assert (health["mode"], health["simulated"], health["provider"]) == (
        "gemini",
        False,
        "gemini",
    )
    assert "dummy-not-a-real-key" not in json.dumps(health)


# ------------------------------------------------------------------------------------- API-002


def test_api_002_health_reports_mode_and_schema_and_calls_no_provider(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    provider = RecordingProvider()
    with env.client(provider) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "mode": "offline",
        "simulated": True,
        "provider": "offline-demo-simulated",
        "schema_version": 3,
        "live_provider_called": False,
    }
    assert provider.calls == 0


# ----------------------------------------------------------------------------- API-003 to API-007


def test_api_003_a_valid_invoice_is_ready_for_human_review_and_persisted(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        response = submit(client, "invoice-2001-attempt-1")
    assert response.status_code == 200
    body = response.json()
    assert body["api_version"] == "v1"
    data = body["data"]
    assert data["outcome"] == "READY_FOR_HUMAN_REVIEW"
    assert data["final_state"] == "ROUTED"
    assert data["idempotency_key"] == "invoice-2001-attempt-1"
    assert data["idempotency_outcome"] == "FIRST_EXECUTION"
    assert data["reason_codes"] == ["BUSINESS_RULES_PASSED", "NEW_BUSINESS_IDENTITY"]
    assert data["retry_eligible"] is False and data["requires_intervention"] is False
    assert data["business_outcome"] == "BUSINESS_RULES_PASSED"
    assert data["deduplication_classification"] == "NEW_INVOICE"
    assert data["invoice_registered_by_this_execution"] is True
    assert (data["contract"]["document_id"], data["contract"]["content_sha256"]) == (
        CONTRACT_SHA,
        CONTRACT_SHA,
    )
    assert (data["invoice"]["document_id"], data["invoice"]["content_sha256"]) == (
        MATCHING_SHA,
        MATCHING_SHA,
    )
    assert data["provider_mode"] == "offline" and data["simulated"] is True
    assert data["financial_approval"] is False and data["payment_action"] is False
    assert data["submitted_filenames"] == {
        "contract": "contract.txt",
        "invoice": "invoice.txt",
    }
    assert data["review"]["state"] == "OPEN" and data["review"]["version"] == 1
    assert set(data["execution_references"]) == {
        "pipeline_run_ids",
        "extraction_execution_ids",
        "verification_run_ids",
        "business_validation_run_id",
        "deduplication_execution_id",
    }

    assert table_counts(env.db) == {
        **NOTHING,
        "invoice_records": 1,
        "deduplication_executions": 1,
        "workflow_executions": 1,
        "workflow_events": 9,
        "review_items": 1,
    }
    assert rows(
        env,
        "SELECT workflow_execution_id, routing_outcome, idempotency_key FROM workflow_executions",
    ) == [
        (
            data["workflow_execution_id"],
            "READY_FOR_HUMAN_REVIEW",
            "invoice-2001-attempt-1",
        )
    ]
    assert rows(
        env, "SELECT invoice_id, total_amount, currency FROM invoice_records"
    ) == [("INV-2001", "1250.00", "USD")]
    assert rows(env, "SELECT review_item_id, state, version FROM review_states") == [
        (data["review"]["review_item_id"], "OPEN", 1)
    ]


def test_api_004_genuine_overbilling_is_http_200_business_exception_with_the_discrepancy(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        response = submit(client, "over-1", invoice=OVERBILLED)
        assert response.status_code == 200  # HTTP success is not business correctness
        data = response.json()["data"]
        assert data["outcome"] == "BUSINESS_EXCEPTION"
        assert data["business_outcome"] == "BUSINESS_EXCEPTION"
        assert data["exception_category"] == "BUSINESS_RULE_VIOLATION"
        assert data["requires_intervention"] is True and data["retry_eligible"] is False
        assert data["review"]["state"] == "OPEN"
        detail = client.get(
            f"/api/v1/workflows/{data['workflow_execution_id']}"
        ).json()["data"]
    amount_rule = next(
        r
        for r in detail["business_report"]["rule_results"]
        if r["rule_id"] == "RULE-004"
    )
    assert (amount_rule["status"], amount_rule["reason_code"]) == (
        "FAIL",
        "AMOUNT_OVERBILLED",
    )
    assert (amount_rule["expected_value"], amount_rule["observed_value"]) == (
        "1250.00",
        "1400.00",
    )
    assert amount_rule["monetary_discrepancy"] == "150.00"
    # The invoice is recorded as seen, with its identity, but a review item exists for a person.
    assert rows(env, "SELECT invoice_id, total_amount FROM invoice_records") == [
        ("INV-2002", "1400.00")
    ]
    assert count(env.db, "review_items") == 1


def test_api_005_a_wrong_simulated_extraction_requires_source_verification_and_registers_nothing(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        response = submit(client, "misread-1", invoice=MISREAD)
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["outcome"] == "SOURCE_VERIFICATION_REQUIRED"
    assert "invoice:EVIDENCE_CONTRADICTED" in data["reason_codes"]
    assert data["exception_category"] == "UNSUPPORTED_OR_CONTRADICTED_EXTRACTION"
    assert data["invoice_registered_by_this_execution"] is False
    assert (
        data["deduplication_classification"] is None
    )  # business rules and dedup never ran
    assert data["simulated"] is True
    assert count(env.db, "invoice_records") == 0
    assert count(env.db, "deduplication_executions") == 0
    assert (
        count(env.db, "review_items") == 1
    )  # a person must look; it is not an approval


def test_api_006_an_exact_duplicate_under_a_new_key_is_blocked_without_new_rows(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        first = submit(client, "first").json()["data"]
        before = table_counts(env.db)
        second = submit(client, "second")
    assert second.status_code == 200
    data = second.json()["data"]
    assert data["outcome"] == "DUPLICATE_BLOCKED"
    assert data["reason_codes"] == ["DUPLICATE_INVOICE", "IDENTICAL_CONTENT_HASH"]
    assert data["deduplication_classification"] == "EXACT_FILE_DUPLICATE"
    assert data["invoice_registered_by_this_execution"] is False
    assert data["review"] is None
    after = table_counts(env.db)
    assert after["invoice_records"] == before["invoice_records"] == 1
    assert after["review_items"] == before["review_items"] == 1
    assert (
        after["workflow_executions"] == 2
    )  # the blocked duplicate is a stored, explainable conclusion
    assert first["workflow_execution_id"] != data["workflow_execution_id"]


def test_api_007_a_conflicting_duplicate_has_a_review_item_and_leaves_the_original_unchanged(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        original = submit(client, "orig").json()["data"]
        record_before = rows(env, "SELECT * FROM invoice_records")
        response = submit(client, "conflict", invoice=CONFLICT)
        assert response.status_code == 200
        data = response.json()["data"]
        review = client.get(
            f"/api/v1/reviews/{data['review']['review_item_id']}"
        ).json()["data"]
    assert data["outcome"] == "DUPLICATE_CONFLICT"
    assert data["deduplication_classification"] == "CONFLICTING_DUPLICATE"
    assert data["reason_codes"][:3] == [
        "CONFLICTING_DUPLICATE",
        "SAME_BUSINESS_IDENTITY_CONFLICTING_DATA",
        "CONFLICT_TOTAL_AMOUNT",
    ]
    assert review["duplicate_conflicts"] == [
        {
            "field_name": "total_amount",
            "existing_value": "1250.00",
            "candidate_value": "1300.00",
        }
    ]
    assert review["existing_record_id"] == original["registered_record_id"]
    assert (
        rows(env, "SELECT * FROM invoice_records") == record_before
    )  # the original is untouched
    assert count(env.db, "invoice_records") == 1


# ----------------------------------------------------------------------------- API-008 to API-012


def test_api_008_a_missing_idempotency_key_is_422_with_no_side_effect(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    provider = RecordingProvider()
    with env.client(provider) as client:
        response = submit(client, None)
    assert response.status_code == 422
    assert error_code(response) == "IDEMPOTENCY_KEY_REQUIRED"
    assert response.json()["error"]["retryable"] is False
    assert nothing_stored(env) and provider.calls == 0


@pytest.mark.parametrize("key", [" k", "k ", "a b", "k/1", "x" * 129, "k;drop", "k\t"])
def test_api_009_an_invalid_idempotency_key_is_422_with_no_side_effect(
    tmp_path: Path, key: str
) -> None:
    env = ApiEnv(tmp_path)
    provider = RecordingProvider()
    with env.client(provider) as client:
        response = submit(client, key)
    assert response.status_code == 422
    assert error_code(response) == "IDEMPOTENCY_KEY_INVALID"
    assert nothing_stored(env) and provider.calls == 0


def test_api_009_a_non_ascii_idempotency_key_is_422(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        response = client.post(
            WORKFLOWS,
            files=files_for(),
            headers={"Idempotency-Key": "caf\u00e9".encode("utf-8")},  # type: ignore[dict-item]
        )
    assert (response.status_code, error_code(response)) == (
        422,
        "IDEMPOTENCY_KEY_INVALID",
    )
    assert nothing_stored(env)


def test_api_009_the_boundary_keys_are_accepted(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        assert submit(client, "k").status_code == 200
        assert submit(client, "A" * 128).status_code == 200
        assert submit(client, "a.B_c:d-1").status_code == 200


def test_api_010_the_same_key_and_request_is_an_idempotent_replay(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        first = submit(client, "same").json()["data"]
        before = table_counts(env.db)
        replay = submit(client, "same")
    assert replay.status_code == 200
    data = replay.json()["data"]
    assert data["outcome"] == "IDEMPOTENT_REPLAY"
    assert data["idempotency_outcome"] == "REPLAYED"
    assert data["original_workflow_execution_id"] == first["workflow_execution_id"]
    assert data["original_outcome"] == "READY_FOR_HUMAN_REVIEW"
    assert data["invoice_registered_by_this_execution"] is False
    assert table_counts(env.db) == before  # no new row of any kind


def test_api_010_a_replay_survives_an_application_restart(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        first = submit(client, "durable").json()["data"]
    with (
        env.client() as restarted
    ):  # a brand new application and runtime on the same file
        replay = submit(restarted, "durable").json()["data"]
    assert (replay["outcome"], replay["original_workflow_execution_id"]) == (
        "IDEMPOTENT_REPLAY",
        first["workflow_execution_id"],
    )
    assert count(env.db, "workflow_executions") == 1


@pytest.mark.parametrize("different", ["invoice", "contract"])
def test_api_011_the_same_key_with_a_different_request_is_a_409_with_no_side_effect(
    tmp_path: Path, different: str
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        first = submit(client, "k1").json()["data"]
        before = table_counts(env.db)
        if different == "invoice":
            response = submit(client, "k1", invoice=OVERBILLED)
        else:
            other_contract = CONTRACT.read_bytes() + b"Addendum: none.\n"
            response = submit(client, "k1", contract=other_contract)
    assert response.status_code == 409
    body = response.json()
    assert body["error"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"
    assert body["error"]["retryable"] is False
    assert body["error"]["details"] == {
        "original_workflow_execution_id": first["workflow_execution_id"]
    }
    assert body["workflow"]["outcome"] == "IDEMPOTENCY_CONFLICT"
    assert table_counts(env.db) == before


def test_api_012_a_replay_and_a_key_conflict_make_no_provider_call(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    provider = RecordingProvider()
    with env.client(provider) as client:
        assert submit(client, "k").status_code == 200
        calls_after_first = provider.calls
        assert calls_after_first == 2  # one contract call and one invoice call
        assert submit(client, "k").json()["data"]["outcome"] == "IDEMPOTENT_REPLAY"
        assert submit(client, "k", invoice=OVERBILLED).status_code == 409
        assert provider.calls == calls_after_first


# ----------------------------------------------------------------------------- API-013 to API-015


def test_api_013_unsupported_and_mismatched_documents_are_415_with_no_side_effect(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    provider = RecordingProvider()
    with env.client(provider) as client:
        docx = submit(client, "a", invoice_name="invoice.docx")
        no_extension = submit(client, "b", invoice_name="invoice")
        binary = submit(
            client, "c", invoice=b"MZ\x00\x01binary", invoice_name="invoice.txt"
        )
        mismatch = submit(
            client, "d", invoice=b"%PDF-1.4 not really", invoice_name="invoice.txt"
        )
        wrong_mime = submit(client, "e", invoice_type="application/pdf")
        both_wrong = submit(
            client, "f", contract_name="contract.txt", contract=b"%PDF-1.4 x"
        )
    assert [(r.status_code, error_code(r)) for r in (docx, no_extension, binary)] == [
        (415, "UNSUPPORTED_DOCUMENT_FORMAT")
    ] * 3
    assert [
        (r.status_code, error_code(r)) for r in (mismatch, wrong_mime, both_wrong)
    ] == [(415, "DOCUMENT_TYPE_MISMATCH")] * 3
    assert nothing_stored(env) and provider.calls == 0
    assert env.leftover_uploads() == []


@pytest.mark.parametrize(
    ("name", "content_type", "label"),
    [
        ("encrypted-001.pdf", "application/pdf", "encrypted"),
        ("no-text-001.pdf", "application/pdf", "no text"),
        ("malformed-001.pdf", "application/pdf", "malformed"),
        ("page-limit-001.pdf", "application/pdf", "page limit"),
    ],
)
def test_api_014_invalid_pdf_documents_are_422_document_invalid_with_no_side_effect(
    tmp_path: Path, name: str, content_type: str, label: str
) -> None:
    env = ApiEnv(tmp_path, max_pdf_pages=20)
    provider = RecordingProvider()
    pdf = (REPO_ROOT / "samples" / "pdf" / name).read_bytes()
    if (
        label == "page limit"
    ):  # the sample's page count is above this deployment's configured limit
        env = ApiEnv(tmp_path, max_pdf_pages=1)
    with env.client(provider) as client:
        response = submit(
            client,
            "k",
            invoice=pdf,
            invoice_name="invoice.pdf",
            invoice_type=content_type,
        )
    assert response.status_code == 422, label
    assert error_code(response) == "DOCUMENT_INVALID", label
    assert response.json()["workflow"]["outcome"] == "PROCESSING_FAILED"
    assert response.json()["error"]["retryable"] is False
    assert (
        nothing_stored(env) and provider.calls == 0
    )  # the contract was not even sent to the provider


def test_api_014_a_text_file_that_is_not_utf8_is_422(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        response = submit(
            client,
            "k",
            invoice=b"Invoice ID: INV-1\n\xff\xfe\xfa",
            invoice_name="invoice.txt",
        )
    assert (response.status_code, error_code(response)) == (422, "DOCUMENT_INVALID")
    assert nothing_stored(env)


def test_api_015_an_empty_document_is_422_document_empty(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        response = submit(client, "k", invoice=b"")
    assert (response.status_code, error_code(response)) == (422, "DOCUMENT_EMPTY")
    assert response.json()["error"]["details"] == {"role": "invoice"}
    assert nothing_stored(env)


def test_an_unknown_document_in_offline_mode_is_refused_not_fabricated(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        response = submit(
            client,
            "k",
            invoice=b"SYNTHETIC INVOICE\nInvoice ID: INV-777\nTotal Amount: 5.00\n",
        )
    assert (response.status_code, error_code(response)) == (
        422,
        "DEMO_DOCUMENT_NOT_SUPPORTED",
    )
    assert response.json()["error"]["retryable"] is False
    assert nothing_stored(env)


# ----------------------------------------------------------------------------- API-016 to API-018


def test_api_016_a_file_over_the_per_file_limit_is_413_file_too_large_and_not_processed(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path, max_file_bytes=1000)
    provider = RecordingProvider()
    with env.client(provider) as client:
        at_limit = submit(
            client, "ok", invoice=b"x" * 1000
        )  # exactly at the limit: accepted, then not a known sample
        over = submit(client, "k", invoice=b"x" * 1001)
    assert (at_limit.status_code, error_code(at_limit)) == (
        422,
        "DEMO_DOCUMENT_NOT_SUPPORTED",
    )
    assert (over.status_code, error_code(over)) == (413, "FILE_TOO_LARGE")
    assert over.json()["error"]["details"] == {"role": "invoice", "limit_bytes": 1000}
    assert (
        provider.calls == 2
    )  # the at-limit request's contract and invoice; the over-limit one added none
    assert nothing_stored(env)


def test_api_017_a_request_over_the_total_limit_is_413_and_not_processed(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path, max_file_bytes=1000)  # total limit: 2 * 1000 + 16384
    provider = RecordingProvider()
    with env.client(provider) as client:
        response = submit(client, "k", invoice=b"x" * 200_000)
    assert (response.status_code, error_code(response)) == (413, "REQUEST_TOO_LARGE")
    assert response.json()["error"]["details"] == {"limit_bytes": 18384}
    assert provider.calls == 0 and nothing_stored(env)


def _multipart(
    contract: bytes, invoice: bytes, boundary: str = "AWRETESTBOUNDARY"
) -> tuple[bytes, dict[str, str]]:
    def part(name: str, data: bytes) -> bytes:
        return (
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{name}.txt"\r\n'
                "Content-Type: text/plain\r\n\r\n"
            ).encode()
            + data
            + b"\r\n"
        )

    body = (
        part("contract", contract)
        + part("invoice", invoice)
        + f"--{boundary}--\r\n".encode()
    )
    return body, {
        "content-type": f"multipart/form-data; boundary={boundary}",
        "Idempotency-Key": "k",
    }


def test_api_018_a_lying_declared_length_cannot_bypass_the_total_limit(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path, max_file_bytes=1000)
    provider = RecordingProvider()
    body, headers = _multipart(CONTRACT.read_bytes(), b"x" * 200_000)
    with env.client(provider) as client:
        response = client.post(
            WORKFLOWS, content=body, headers={**headers, "content-length": "50"}
        )
    assert (response.status_code, error_code(response)) == (413, "REQUEST_TOO_LARGE")
    assert provider.calls == 0 and nothing_stored(env)


def test_api_018_a_chunked_body_with_no_length_cannot_bypass_the_total_limit(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path, max_file_bytes=1000)
    provider = RecordingProvider()
    body, headers = _multipart(CONTRACT.read_bytes(), b"x" * 200_000)

    def chunks() -> Any:
        for start in range(0, len(body), 4096):
            yield body[start : start + 4096]

    with env.client(provider) as client:
        response = client.post(WORKFLOWS, content=chunks(), headers=headers)
    assert (response.status_code, error_code(response)) == (413, "REQUEST_TOO_LARGE")
    assert provider.calls == 0 and nothing_stored(env)


@pytest.mark.parametrize("declared", ["abc", "-5", "1.5"])
def test_api_018_a_malformed_content_length_is_400(
    tmp_path: Path, declared: str
) -> None:
    env = ApiEnv(tmp_path)
    body, headers = _multipart(CONTRACT.read_bytes(), MATCHING.read_bytes())
    with env.client() as client:
        response = client.post(
            WORKFLOWS, content=body, headers={**headers, "content-length": declared}
        )
    assert (response.status_code, error_code(response)) == (400, "MALFORMED_REQUEST")
    assert nothing_stored(env)


def test_api_018_a_non_upload_body_has_its_own_small_limit(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        response = client.post(
            "/api/v1/reviews/x/decision",
            content=b'{"disposition": "ACKNOWLEDGE", "expected_version": 1, "note": "'
            + b"n" * 20_000
            + b'"}',
            headers={"content-type": "application/json"},
        )
    assert (response.status_code, error_code(response)) == (413, "REQUEST_TOO_LARGE")


def test_the_exact_boundary_body_is_not_rejected_by_the_body_limit(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path, max_file_bytes=2000)
    body, headers = _multipart(CONTRACT.read_bytes(), MATCHING.read_bytes())
    with env.client() as client:
        assert client.post(WORKFLOWS, content=body, headers=headers).status_code == 200


# ----------------------------------------------------------------------------- API-019, API-020


HOSTILE_NAMES = [
    "../../evil.txt",
    "..\\..\\Windows\\System32\\evil.txt",
    "C:\\Users\\omar\\.ssh\\id_rsa.txt",
    "/etc/passwd.txt",
    "CON.txt",
    "NUL.txt",
    "a" * 400 + ".txt",
    "evil\x00.txt",
    "<script>alert(1)</script>.txt",
    "name with spaces & symbols;.txt",
]


@pytest.mark.parametrize("name", HOSTILE_NAMES, ids=range(len(HOSTILE_NAMES)))
def test_api_019_hostile_filenames_never_reach_a_path_and_are_sanitized_in_the_response(
    tmp_path: Path, name: str
) -> None:
    env = ApiEnv(tmp_path)
    provider = RecordingProvider()
    provider.watch = env.uploads
    files = files_for(contract_name=name, invoice_name=name)
    with env.client(provider) as client:
        response = client.post(WORKFLOWS, files=files, headers={"Idempotency-Key": "k"})
        detail = client.get(
            f"/api/v1/workflows/{response.json()['data']['workflow_execution_id']}"
        )
    assert response.status_code == 200
    data = response.json()["data"]
    for display in data["submitted_filenames"].values():
        assert re.fullmatch(r"[A-Za-z0-9._ -]{1,68}\.txt", display), display
        assert ".." not in display.replace(".txt", "")
    # On disk, files only ever had the application-generated names, inside the request directory.
    assert provider.seen_files and all(
        seen == ["contract.txt", "invoice.txt"] for seen in provider.seen_files
    )
    assert data["contract"]["source_filename"] == "contract.txt"
    assert data["invoice"]["source_filename"] == "invoice.txt"
    # Nothing was written anywhere except the database and the (now empty) upload root.
    written = sorted(
        p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()
    )
    assert all(item.startswith("awre.db") for item in written), written
    assert env.leftover_uploads() == []
    # No response ever contains a temporary path or a drive path.
    for text in (response.text, detail.text):
        assert str(tmp_path) not in text and "awre-upload" not in text
        assert "C:\\" not in text and "/etc/" not in text


def test_api_020_temporary_files_are_removed_after_success_and_after_every_kind_of_failure(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    provider = RecordingProvider()
    provider.watch = env.uploads
    with env.client(provider) as client:
        assert submit(client, "ok").status_code == 200
        assert env.leftover_uploads() == []

        provider.fail_with = TimeoutError_("slow")
        assert submit(client, "slow", invoice=OVERBILLED).status_code == 503
        assert env.leftover_uploads() == []

        provider.fail_with = None
        assert submit(client, "conflict", invoice=OVERBILLED).status_code == 200
        assert submit(client, "conflict", invoice=MATCHING).status_code == 409
        assert env.leftover_uploads() == []

        assert submit(client, "bad", invoice=b"\xff\xfe\xfa").status_code == 422
        assert env.leftover_uploads() == []
    assert provider.seen_files  # files really existed while the provider ran


def test_api_020_temporary_files_are_removed_when_the_workflow_raises(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)

    class Exploding:
        def run(self, *args: Any, **kwargs: Any) -> None:
            assert list(
                env.uploads.rglob("*")
            )  # the files exist while the workflow runs
            raise RuntimeError("boom")

    with env.client(
        workflow_service_factory=lambda stores, provider: Exploding()
    ) as client:  # type: ignore[arg-type,return-value]
        response = submit(client, "k")
    assert (response.status_code, error_code(response)) == (500, "INTERNAL_ERROR")
    assert env.leftover_uploads() == []


# ----------------------------------------------------------------------------- API-021 to API-025


def test_api_021_a_provider_timeout_is_a_retryable_503_that_consumes_no_key(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    provider = RecordingProvider()
    provider.fail_with = TimeoutError_("the provider timed out")
    with env.client(provider) as client:
        response = submit(client, "retry-me")
        body = response.json()
        assert (
            response.status_code,
            body["error"]["code"],
            body["error"]["retryable"],
        ) == (
            503,
            "PROVIDER_TIMEOUT",
            True,
        )
        assert body["error"]["details"]["retry_with_same_request"] is True
        assert "same Idempotency-Key" in body["error"]["details"]["instruction"]
        assert (
            body["workflow"]["outcome"] == "RETRYABLE_FAILURE"
            and body["workflow"]["retry_eligible"] is True
        )
        assert nothing_stored(env)  # nothing stored, so the key is not consumed

        provider.fail_with = None
        retry = submit(client, "retry-me")  # the very same key now succeeds
    assert (retry.status_code, retry.json()["data"]["outcome"]) == (
        200,
        "READY_FOR_HUMAN_REVIEW",
    )
    assert retry.json()["data"]["idempotency_outcome"] == "FIRST_EXECUTION"


def test_api_022_a_provider_authentication_failure_is_502_and_leaks_nothing(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    provider = RecordingProvider()
    provider.fail_with = AuthenticationError(
        f"401 invalid key {SECRET} at C:\\Users\\omar\\.env"
    )
    with env.client(provider) as client:
        response = submit(client, "auth")
    assert (response.status_code, error_code(response)) == (
        502,
        "PROVIDER_AUTHENTICATION_FAILED",
    )
    assert response.json()["error"]["retryable"] is False
    assert (
        SECRET not in response.text
        and "C:\\" not in response.text
        and "401 invalid key" not in response.text
        and "invalid key" not in response.text
    )
    assert nothing_stored(env)


def test_api_023_a_busy_database_is_a_retryable_503_with_nothing_stored(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path, busy_timeout_ms=150)
    with env.client() as client:
        locker = sqlite3.connect(str(env.db), isolation_level=None)
        try:
            locker.execute("BEGIN IMMEDIATE")  # another writer holds the lock
            response = submit(client, "busy")
            health = client.get("/health")  # reads are not blocked by a WAL writer
        finally:
            locker.execute("ROLLBACK")
            locker.close()
        assert health.status_code == 200
        assert (response.status_code, error_code(response)) == (503, "DATABASE_BUSY")
        assert response.json()["error"]["retryable"] is True
        assert nothing_stored(env)
        retry = submit(client, "busy")  # once the lock is gone the same key works
    assert (retry.status_code, retry.json()["data"]["outcome"]) == (
        200,
        "READY_FOR_HUMAN_REVIEW",
    )


def test_api_024_an_uncertain_commit_is_503_with_the_retry_instruction_and_the_retry_replays(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    faults = FaultInjector()
    faults.arm(AFTER_COMMIT)
    provider = RecordingProvider()
    with env.client(
        provider,
        store_factory=lambda: open_stores(env.db, faults=faults, initialize=False),
    ) as client:
        response = submit(client, "uncertain")
        calls_after_first = provider.calls
        body = response.json()
        assert (response.status_code, body["error"]["code"]) == (
            503,
            "COMMIT_OUTCOME_UNCERTAIN",
        )
        assert body["error"]["retryable"] is True
        assert body["error"]["details"]["retry_with_same_request"] is True
        assert "same Idempotency-Key" in body["error"]["details"]["instruction"]
        assert "Do not generate a new key" in body["error"]["details"]["instruction"]
        assert "data" not in body  # an unknown outcome is never presented as a success
        # The rows really were committed, even though the outcome was reported as uncertain.
        assert table_counts(env.db)["workflow_executions"] == 1
        assert faults.reached[AFTER_COMMIT] == 1

        retry = submit(client, "uncertain")
    assert retry.status_code == 200
    assert retry.json()["data"]["outcome"] == "IDEMPOTENT_REPLAY"
    assert retry.json()["data"]["original_outcome"] == "READY_FOR_HUMAN_REVIEW"
    assert provider.calls == calls_after_first  # the replay called no provider
    assert count(env.db, "invoice_records") == 1 and count(env.db, "review_items") == 1


def test_api_025_an_unexpected_internal_error_is_a_500_without_any_exception_detail(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    env = ApiEnv(tmp_path)

    class Exploding:
        def run(self, *args: Any, **kwargs: Any) -> None:
            raise RuntimeError(
                f"SELECT * FROM secrets WHERE key='{SECRET}' at {tmp_path}"
            )

    caplog.set_level(logging.DEBUG, logger="awre.api")
    with env.client(
        workflow_service_factory=lambda stores, provider: Exploding()
    ) as client:  # type: ignore[arg-type,return-value]
        response = submit(client, "k")
    assert response.status_code == 500
    assert response.json() == {
        "api_version": "v1",
        "error": {
            "code": "INTERNAL_ERROR",
            "message": "An unexpected internal error occurred. Nothing was reported as success.",
            "retryable": False,
            "details": {},
        },
    }
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "RuntimeError" in logged  # the class is logged for the operator ...
    assert (
        SECRET not in logged and str(tmp_path) not in logged and "SELECT" not in logged
    )  # ... nothing else


def test_api_045_an_unrecognized_outcome_from_the_workflow_is_a_500_not_a_200(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)

    class Weird:
        routing_outcome = "SOMETHING_NEW"
        review_item_id = None
        exception = None
        reason_codes = ("X",)

    class Service:
        def run(self, *args: Any, **kwargs: Any) -> Weird:
            return Weird()

    with env.client(
        workflow_service_factory=lambda stores, provider: Service()
    ) as client:  # type: ignore[arg-type,return-value]
        response = submit(client, "k")
    assert (response.status_code, error_code(response)) == (
        500,
        "WORKFLOW_PROCESSING_FAILED",
    )
    assert "data" not in response.json()


# --------------------------------------------------------------------- API-040, API-041, API-042


def _collect_responses(env: ApiEnv, provider: RecordingProvider) -> list[str]:
    texts: list[str] = []
    with env.client(provider) as client:
        texts.append(submit(client, "a").text)
        texts.append(submit(client, "a", invoice=OVERBILLED).text)  # conflict
        provider.fail_with = AuthenticationError(
            f"bad key {SECRET} in C:\\secret\\.env"
        )
        texts.append(submit(client, "b", invoice=OVERBILLED).text)
        provider.fail_with = TimeoutError_(f"timeout {SECRET}")
        texts.append(submit(client, "c", invoice=OVERBILLED).text)
        provider.fail_with = None
        texts.append(submit(client, "d", invoice=b"\xff\xfe").text)
        texts.append(submit(client, None).text)
        texts.append(client.get("/api/v1/workflows/does-not-exist").text)
        texts.append(client.get("/nope").text)
        texts.append(client.delete(WORKFLOWS).text)
        texts.append(client.get("/api/v1/workflows?limit=0").text)
        texts.append(client.get("/api/v1/workflows").text)
        texts.append(client.get("/api/v1/reviews").text)
        texts.append(client.get("/api/v1/metrics").text)
        texts.append(client.get("/openapi.json").text)
    return texts


def test_api_040_no_response_log_or_openapi_document_leaks_secrets_paths_or_sql(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    env = ApiEnv(tmp_path)
    texts = _collect_responses(env, RecordingProvider())
    texts.append("\n".join(record.getMessage() for record in caplog.records))
    forbidden = [
        SECRET,
        str(tmp_path),
        str(REPO_ROOT),
        "Traceback",
        "sqlite",
        "SELECT ",
        "INSERT INTO",
        "awre-upload",
        "GEMINI_API_KEY",
        "OPENAI_API_KEY",
        "AIza",
    ]
    for text in texts:
        for needle in forbidden:
            assert needle not in text, needle
        assert not re.search(
            r"[A-Za-z]:\\\\|[A-Za-z]:\\[A-Za-z]|/home/|/tmp/|/Users/",
            text.replace("\\\\", "\\"),
        )


def test_api_041_the_openapi_document_describes_every_endpoint_error_and_the_idempotency_header(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        schema = client.get("/openapi.json").json()
        docs = client.get("/docs")
    assert docs.status_code == 200 and "swagger" in docs.text.lower()
    assert schema["info"]["title"] == "AWRE Local Demo API"
    post = schema["paths"]["/api/v1/workflows"]["post"]
    header = next(p for p in post["parameters"] if p["in"] == "header")
    assert header["name"] == "Idempotency-Key" and header["required"] is True
    assert "A-Z a-z 0-9" in header["description"]
    assert set(post["responses"]) >= {
        "200",
        "400",
        "409",
        "413",
        "415",
        "422",
        "500",
        "502",
        "503",
    }
    body_ref = post["requestBody"]["content"]["multipart/form-data"]["schema"][
        "$ref"
    ].rsplit("/", 1)[1]
    body = schema["components"]["schemas"][body_ref]
    assert sorted(body["properties"]) == ["contract", "invoice"]
    assert "does not mean the invoice is correct" in post["description"].replace(
        "\n", " "
    )
    assert "example" in post["responses"]["200"]["content"]["application/json"]
    assert (
        "retry" in post["description"].lower() and "same" in post["description"].lower()
    )
    components = schema["components"]["schemas"]
    for name in (
        "ErrorEnvelope",
        "ErrorBody",
        "DecisionRequest",
        "MetricsData",
        "InvoiceOut",
        "WorkflowDetail",
    ):
        assert name in components, name
    decision = schema["paths"]["/api/v1/reviews/{review_item_id}/decision"]["post"]
    assert set(decision["responses"]) >= {"200", "404", "409", "422", "503"}
    assert "not an approval" in decision["description"]
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            assert operation.get("summary") and operation.get("description"), (
                method,
                path,
            )


def test_api_042_no_request_field_header_or_query_parameter_can_change_the_provider_mode(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    provider = RecordingProvider()
    with env.client(provider) as client:
        schema = client.get("/openapi.json").json()
        post = schema["paths"]["/api/v1/workflows"]["post"]
        assert [p["name"] for p in post["parameters"]] == ["Idempotency-Key"]

        response = client.post(
            WORKFLOWS,
            files=files_for(),
            params={
                "provider": "gemini",
                "mode": "gemini",
                "api_key": SECRET,
                "enable_live_llm": "true",
            },
            headers={
                "Idempotency-Key": "k",
                "X-AWRE-Provider": "gemini",
                "X-AWRE-Mode": "live",
                "Authorization": f"Bearer {SECRET}",
            },
        )
        extra_field = client.post(
            WORKFLOWS,
            files=files_for(),
            data={"provider": "gemini"},
            headers={"Idempotency-Key": "k2"},
        )
        health = client.get("/health", params={"mode": "gemini"}).json()
    assert response.status_code == 200
    assert (
        response.json()["data"]["provider_mode"],
        response.json()["data"]["simulated"],
    ) == ("offline", True)
    assert (extra_field.status_code, error_code(extra_field)) == (
        400,
        "MALFORMED_REQUEST",
    )  # fields are refused
    assert health["mode"] == "offline"
    assert provider.calls == 2  # only the configured (offline) provider was ever used
    assert SECRET not in response.text


# ----------------------------------------------------------------------------------- API-043


def test_api_043_requests_use_their_own_sessions_on_worker_threads_and_the_loop_stays_responsive(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    provider = RecordingProvider()
    provider.gate = threading.Event()
    opened: list[tuple[int, str]] = []
    closed: list[int] = []
    lock = threading.Lock()

    def tracking_stores() -> Any:
        stores = open_stores(env.db, initialize=False)
        with lock:
            opened.append((threading.get_ident(), threading.current_thread().name))
        original_close = stores.close

        def close() -> None:
            with lock:
                closed.append(threading.get_ident())
            original_close()

        stores.close = close  # type: ignore[method-assign]
        return stores

    holder: dict[str, Any] = {}
    with env.client(provider, store_factory=tracking_stores) as client:

        def slow_submit() -> None:
            holder["response"] = submit(client, "slow")

        thread = threading.Thread(target=slow_submit)
        thread.start()
        assert provider.entered.wait(
            timeout=20
        )  # the submission is now blocked inside the workflow
        health = client.get(
            "/health"
        )  # served while a workflow is in flight on a worker thread
        listing = client.get("/api/v1/workflows")
        assert (health.status_code, listing.status_code) == (200, 200)
        assert "response" not in holder  # the slow request really was still running
        provider.gate.set()
        thread.join(timeout=30)
    assert holder["response"].status_code == 200
    assert opened and all(name.startswith("AnyIO worker thread") for _, name in opened)
    assert sorted(ident for ident, _ in opened) == sorted(
        closed
    )  # every session closed on its own thread
    assert (
        len({ident for ident, _ in opened}) >= 2
    )  # different requests ran on different threads


def test_api_043_concurrent_submissions_register_exactly_one_invoice(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    results: list[tuple[int, str]] = []
    lock = threading.Lock()
    with env.client() as client:
        barrier = threading.Barrier(6)

        def worker(index: int) -> None:
            barrier.wait()
            response = submit(client, f"concurrent-{index}")
            with lock:
                results.append(
                    (response.status_code, response.json()["data"]["outcome"])
                )

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
    assert sorted(results) == [(200, "DUPLICATE_BLOCKED")] * 5 + [
        (200, "READY_FOR_HUMAN_REVIEW")
    ]
    assert count(env.db, "invoice_records") == 1 and count(env.db, "review_items") == 1
    assert count(env.db, "workflow_executions") == 6
    with raw_reader(env.db) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


# ----------------------------------------------------------------------------------- API-046


def test_api_046_extra_parts_and_a_wrong_body_shape_are_refused(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    provider = RecordingProvider()
    headers = {"Idempotency-Key": "k"}
    with env.client(provider) as client:
        extra_field = client.post(
            WORKFLOWS, files=files_for(), data={"note": "hi"}, headers=headers
        )
        third_file = client.post(
            WORKFLOWS,
            files={**files_for(), "extra": ("x.txt", b"x", "text/plain")},
            headers=headers,
        )
        many_files = client.post(
            WORKFLOWS,
            files=[("contract", ("a.txt", b"x", "text/plain"))] * 1
            + [("invoice", ("b.txt", b"y", "text/plain"))] * 60,
            headers=headers,
        )
        missing_invoice = client.post(
            WORKFLOWS, files={"contract": files_for()["contract"]}, headers=headers
        )
        json_body = client.post(WORKFLOWS, json={"contract": "x"}, headers=headers)
        no_boundary = client.post(
            WORKFLOWS,
            content=b"garbage",
            headers={**headers, "content-type": "multipart/form-data"},
        )
    assert [
        (r.status_code, error_code(r))
        for r in (extra_field, third_file, many_files, no_boundary)
    ] == [(400, "MALFORMED_REQUEST")] * 4
    assert [(r.status_code, error_code(r)) for r in (missing_invoice, json_body)] == [
        (422, "REQUEST_VALIDATION_FAILED")
    ] * 2
    assert missing_invoice.json()["error"]["details"]["problems"] == [
        {"location": ["body", "invoice"], "rule": "missing"}
    ]
    assert provider.calls == 0 and nothing_stored(env)


def test_the_launch_default_database_path_is_ignored_by_git() -> None:
    ignored = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "runtime/" in ignored and "*.db" in ignored
    assert json.dumps(str(ApiSettings.from_environment({}).database_path)).startswith(
        '"runtime'
    )
    assert create_app  # the factory is importable without side effects
