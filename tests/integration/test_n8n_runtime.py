"""Actual n8n runtime tests (Day 003 Task 003, REQ-050 to REQ-059).

CLASS: runtime. Every test here sends real HTTP requests to the production webhook of a real,
pinned, isolated n8n process (installed by ``scripts/install_local_n8n.ps1``) that executes the
exported workflow ``integrations/n8n/workflows/awre-document-processing.json``. Behind it runs the
real FastAPI application with real SQLite (``LiveAwre``); only the extraction provider and named fault
points are replaced. A controlled HTTP server (``StubBackend``) replaces AWRE only where a malformed
or hostile reply must be produced. Database state is read through an independent read-only SQLite
connection. Expected values are literals or are computed with ``hashlib`` from the bytes that were
sent; they never come from the code path under test.

These tests are excluded from the default run. Run them with::

    .\\.venv\\Scripts\\python.exe -m pytest -m n8n_runtime

If n8n is not installed the module fails loudly; it never skips silently and never reports success.
The environment variable ``AWRE_N8N_WORKFLOW`` points the run at a mutated workflow copy (used only
by ``scripts/n8n_mutation_experiments.py``).
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from tests.n8n_support import (
    CONFLICT,
    CONTRACT,
    MATCHING,
    MISREAD,
    OVERBILLED,
    WORKFLOW_FILE,
    LiveAwre,
    N8nRuntime,
    StubBackend,
    StubReply,
    n8n_installed,
    stack,
    submit,
    v1_success,
)
from tests.persistence_helpers import count, query, table_counts

from awre.extraction.errors import AuthenticationError, RateLimitError, TimeoutError_
from awre.persistence import AFTER_COMMIT, FaultInjector

pytestmark = pytest.mark.n8n_runtime

NOTHING = {
    "invoice_records": 0,
    "deduplication_executions": 0,
    "workflow_executions": 0,
    "workflow_events": 0,
    "review_items": 0,
}
CONTRACT_SHA = "36794e0fe187e0543d27609bf2778e85aaf28c034e49acf3c42d5c85b0fa4ab7"
MATCHING_SHA = "1d190bee37bdbab323bc9d92d6ee0c15a2890a9f86da69e579c4c5d728e0d7f2"
SAFETY_ALL_FALSE = {
    "financial_approval": False,
    "payment_action": False,
    "review_item_created_by_automation": False,
    "notification_sent": False,
}
RETRY_TEXT = "Repeat the identical request: same Idempotency-Key, same contract bytes and same invoice bytes. Never generate a new key."


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ----------------------------------------------------------------------------- fixtures


@pytest.fixture(scope="session")
def n8n() -> Iterator[N8nRuntime]:
    if not n8n_installed():
        pytest.fail(
            "n8n is not installed. Run: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\install_local_n8n.ps1",
            pytrace=False,
        )
    workflow = Path(os.environ.get("AWRE_N8N_WORKFLOW") or WORKFLOW_FILE).resolve()
    runtime = N8nRuntime("main", workflow=workflow)
    try:
        runtime.start()
        yield runtime
    finally:
        runtime.stop()


@pytest.fixture
def live(tmp_path: Path) -> Iterator[LiveAwre]:
    with LiveAwre(tmp_path / "awre") as server:
        yield server


def rows(db: Path, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    return [tuple(row) for row in query(db, sql, params)]


def multipart_parts(content_type: str, body: bytes) -> dict[str, tuple[str, bytes]]:
    """Split a multipart/form-data body by hand (exact bytes, no decoding). Returns name -> (filename, bytes)."""

    boundary = content_type.split("boundary=", 1)[1].strip().strip('"').encode()
    parts: dict[str, tuple[str, bytes]] = {}
    for chunk in body.split(b"--" + boundary):
        if chunk in (b"", b"--", b"--\r\n") or chunk.startswith(b"--"):
            continue
        head, _, rest = chunk.partition(b"\r\n\r\n")
        assert rest.endswith(b"\r\n"), (
            "a part must end with CRLF before the next boundary"
        )
        data = rest[:-2]
        text = head.decode("latin-1")
        name = text.split('name="', 1)[1].split('"', 1)[0]
        filename = (
            text.split('filename="', 1)[1].split('"', 1)[0]
            if 'filename="' in text
            else ""
        )
        parts[name] = (filename, data)
    return parts


# --------------------------------------------------------- N8N-004, N8N-005, N8N-006


def test_n8n_004_multipart_documents_reach_awre_and_are_stored(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    response = submit(n8n, "n8n-004")
    assert response.status_code == 200
    body = response.json()
    assert body["automation_status"] == "HUMAN_REVIEW_REQUIRED"
    execution_id = body["awre"]["workflow_execution_id"]
    stored = rows(
        live.db,
        "SELECT workflow_execution_id, routing_outcome, review_item_id FROM workflow_executions WHERE idempotency_key = ?",
        ("n8n-004",),
    )
    assert stored == [
        (execution_id, "READY_FOR_HUMAN_REVIEW", body["awre"]["review_item_id"])
    ]
    assert (
        count(live.db, "invoice_records") == 1
    )  # the invoice text was really extracted from the forwarded bytes


def test_n8n_005_both_document_hashes_seen_by_awre_equal_the_bytes_that_were_sent(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    contract_bytes, invoice_bytes = CONTRACT.read_bytes(), MATCHING.read_bytes()
    assert (
        sha(contract_bytes) == CONTRACT_SHA and sha(invoice_bytes) == MATCHING_SHA
    )  # literals from the API suite
    assert submit(n8n, "n8n-005").status_code == 200
    assert rows(
        live.db,
        "SELECT contract_sha256, invoice_sha256 FROM workflow_executions WHERE idempotency_key = 'n8n-005'",
    ) == [(sha(contract_bytes), sha(invoice_bytes))]
    assert rows(live.db, "SELECT content_sha256 FROM invoice_records") == [
        (sha(invoice_bytes),)
    ]


def test_n8n_005_every_byte_value_survives_the_hop_through_n8n_unchanged(
    n8n: N8nRuntime,
) -> None:
    every_byte = (
        bytes(range(256)) * 4
    )  # includes NUL, CR, LF, 0x80-0xFF and a CRLF sequence
    crlf_text = (
        "Ünïcödé — contract\r\nline two\r\n\r\n".encode("utf-8") + b"\x00\xff\xfe\r\n"
    )
    with StubBackend(StubReply(200, v1_success())) as stub:
        response = submit(n8n, "n8n-005-bytes", contract=every_byte, invoice=crlf_text)
    assert response.status_code == 200
    assert len(stub.requests) == 1
    request = stub.requests[0]
    assert request.path == "/api/v1/workflows"
    parts = multipart_parts(request.headers["content-type"], request.body)
    assert sorted(parts) == ["contract", "invoice"]
    assert parts["contract"][1] == every_byte and sha(parts["contract"][1]) == sha(
        every_byte
    )
    assert parts["invoice"][1] == crlf_text and sha(parts["invoice"][1]) == sha(
        crlf_text
    )


@pytest.mark.parametrize(
    "key", ["n8n-006", "A.b_c:d-9", "k" * 128, "0", "Mixed.Case:Key_123-x"]
)
def test_n8n_006_the_idempotency_key_is_forwarded_unchanged(
    n8n: N8nRuntime, key: str
) -> None:
    with StubBackend(StubReply(200, v1_success())) as stub:
        assert submit(n8n, key).status_code == 200
    assert [r.headers["idempotency-key"] for r in stub.requests] == [key]


def test_n8n_006_the_key_stored_by_awre_is_the_key_that_was_sent(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    key = "Order.2026-12:20_A"
    assert submit(n8n, key).status_code == 200
    assert rows(live.db, "SELECT idempotency_key FROM workflow_executions") == [(key,)]


# ------------------------------------------------------------------ N8N-007 .. N8N-012


def test_n8n_007_a_valid_pair_is_routed_to_human_review_with_the_existing_review_item(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    response = submit(n8n, "n8n-007")
    body = response.json()
    assert response.status_code == 200
    assert (body["automation_version"], body["branch"], body["automation_status"]) == (
        "v1",
        "HUMAN_REVIEW",
        "HUMAN_REVIEW_REQUIRED",
    )
    assert body["next_action"] == "OPEN_EXISTING_REVIEW_ITEM"
    assert body["result_origin"] == "FRESH_EXECUTION"
    awre = body["awre"]
    assert (awre["http_status"], awre["outcome"], awre["idempotency_outcome"]) == (
        200,
        "READY_FOR_HUMAN_REVIEW",
        "FIRST_EXECUTION",
    )
    assert awre["original_workflow_execution_id"] is None and awre["error_code"] is None
    assert awre["retry_eligible"] is False and body["retry"] is None
    assert awre["review_state"] == "OPEN"
    assert body["request_id"].isdigit()
    # The review item reference is the one AWRE stored, not one the workflow made up.
    assert rows(
        live.db, "SELECT review_item_id, workflow_execution_id FROM review_items"
    ) == [(awre["review_item_id"], awre["workflow_execution_id"])]
    # Current server mode is separate from the stored execution provenance.
    assert body["provenance"]["current_server_provider_mode"] == "offline"
    assert body["provenance"]["current_server_simulated"] is True
    assert body["provenance"]["historical_provider_mode"] == "mock"
    assert (
        body["provenance"]["execution_provenance"]["contract"]["provider_name"]
        == "offline-demo-simulated"
    )
    assert body["provenance"]["execution_provenance"]["invoice"]["simulated"] is True
    assert body["safety"] == SAFETY_ALL_FALSE
    assert response.headers["cache-control"] == "no-store"


def test_n8n_008_an_http_200_business_exception_never_enters_the_normal_branch(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    response = submit(n8n, "n8n-008", invoice=OVERBILLED)
    body = response.json()
    assert body["awre"]["http_status"] == 200  # AWRE answered 200 ...
    assert body["awre"]["outcome"] == "BUSINESS_EXCEPTION"
    assert (
        body["branch"] == "BUSINESS_EXCEPTION"
        and body["automation_status"] == "BUSINESS_EXCEPTION_REVIEW_REQUIRED"
    )
    assert (
        body["branch"] != "HUMAN_REVIEW"
        and body["automation_status"] != "HUMAN_REVIEW_REQUIRED"
    )  # ... but it is no normal success
    assert body["next_action"] == "REVIEW_BUSINESS_EXCEPTION"
    assert rows(live.db, "SELECT routing_outcome FROM workflow_executions") == [
        ("BUSINESS_EXCEPTION",)
    ]
    assert body["awre"]["review_item_id"] is not None


def test_n8n_009_source_verification_required_routes_to_source_correction(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    response = submit(n8n, "n8n-009", invoice=MISREAD)
    body = response.json()
    assert (
        body["awre"]["http_status"] == 200
        and body["awre"]["outcome"] == "SOURCE_VERIFICATION_REQUIRED"
    )
    assert (body["branch"], body["automation_status"]) == (
        "SOURCE_VERIFICATION",
        "SOURCE_VERIFICATION_REQUIRED",
    )
    assert body["next_action"] == "CORRECT_OR_VERIFY_SOURCE_DOCUMENTS"
    assert rows(live.db, "SELECT routing_outcome FROM workflow_executions") == [
        ("SOURCE_VERIFICATION_REQUIRED",)
    ]


def test_n8n_010_an_exact_duplicate_is_blocked_and_processing_stops(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    first = submit(n8n, "n8n-010-a").json()
    second = submit(
        n8n, "n8n-010-b"
    ).json()  # same documents, a new key chosen by the caller
    assert first["branch"] == "HUMAN_REVIEW"
    assert second["awre"]["outcome"] == "DUPLICATE_BLOCKED"
    assert (second["branch"], second["automation_status"]) == (
        "DUPLICATE_STOP",
        "DUPLICATE_PROCESSING_STOPPED",
    )
    assert second["next_action"] == "STOP_NO_FURTHER_PROCESSING"
    assert (
        second["awre"]["review_item_id"] is None
    )  # AWRE creates no review item for an exact duplicate
    assert count(live.db, "invoice_records") == 1
    assert count(live.db, "review_items") == 1
    assert count(live.db, "workflow_executions") == 2


def test_n8n_011_a_conflicting_duplicate_is_routed_to_conflict_review(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    assert submit(n8n, "n8n-011-a").json()["branch"] == "HUMAN_REVIEW"
    body = submit(
        n8n, "n8n-011-b", invoice=CONFLICT
    ).json()  # same vendor and invoice number, different total
    assert body["awre"]["outcome"] == "DUPLICATE_CONFLICT"
    assert (body["branch"], body["automation_status"]) == (
        "DUPLICATE_CONFLICT",
        "DUPLICATE_CONFLICT_REVIEW_REQUIRED",
    )
    assert body["awre"]["review_item_id"] is not None
    assert rows(live.db, "SELECT total_amount FROM invoice_records") == [
        ("1250.00",)
    ]  # the original record is untouched
    assert count(live.db, "invoice_records") == 1


def test_n8n_012_a_replay_is_a_stored_result_that_references_the_original(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    first = submit(n8n, "n8n-012").json()
    replay = submit(n8n, "n8n-012").json()
    assert replay["awre"]["outcome"] == "IDEMPOTENT_REPLAY"
    assert (replay["branch"], replay["automation_status"]) == (
        "REPLAY",
        "REPLAY_OF_STORED_RESULT",
    )
    assert (
        replay["result_origin"] == "STORED_RESULT_REPLAY"
        and first["result_origin"] == "FRESH_EXECUTION"
    )
    assert replay["awre"]["idempotency_outcome"] == "REPLAYED"
    assert (
        replay["awre"]["original_workflow_execution_id"]
        == first["awre"]["workflow_execution_id"]
    )
    assert replay["awre"]["original_outcome"] == "READY_FOR_HUMAN_REVIEW"
    assert (
        replay["awre"]["review_item_id"] == first["awre"]["review_item_id"]
    )  # the same review item
    assert replay["next_action"] == "REFERENCE_ORIGINAL_EXECUTION"
    assert "not new output" in replay["message"]
    assert replay["provenance"]["historical_provider_mode"] == "mock"
    assert (
        replay["provenance"]["execution_provenance"]
        == first["provenance"]["execution_provenance"]
    )
    assert "stored result" in replay["provenance"]["note"]
    assert count(live.db, "workflow_executions") == 1  # nothing new was stored


# ------------------------------------------------------------------ N8N-013 .. N8N-014


def test_n8n_013_reusing_a_key_for_different_documents_is_a_request_conflict(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    first = submit(n8n, "n8n-013").json()
    before = table_counts(live.db)
    response = submit(n8n, "n8n-013", invoice=OVERBILLED)
    body = response.json()
    assert response.status_code == 409
    assert (
        body["awre"]["http_status"] == 409
        and body["awre"]["error_code"] == "IDEMPOTENCY_KEY_CONFLICT"
    )
    assert (
        body["awre"]["retryable"] is False and body["retry"] is None
    )  # retrying cannot succeed
    assert (body["branch"], body["automation_status"]) == (
        "REQUEST_CONFLICT",
        "REQUEST_CONFLICT",
    )
    assert body["result_origin"] == "NOT_APPLICABLE"
    assert (
        body["awre"]["original_workflow_execution_id"]
        == first["awre"]["workflow_execution_id"]
    )
    assert table_counts(live.db) == before


def test_n8n_014_a_changed_contract_under_the_same_key_is_detected_and_changes_nothing(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    assert submit(n8n, "n8n-014").status_code == 200
    before, calls = table_counts(live.db), live.provider.calls
    changed = CONTRACT.read_bytes() + b"\n"  # one extra byte
    response = submit(n8n, "n8n-014", contract=changed)
    assert response.status_code == 409
    assert response.json()["awre"]["error_code"] == "IDEMPOTENCY_KEY_CONFLICT"
    assert table_counts(live.db) == before
    assert live.provider.calls == calls


# ------------------------------------------------------------------ N8N-015 .. N8N-017


GATEWAY_CASES = [
    ("missing_invoice", dict(invoice=None), 422, "MISSING_DOCUMENT"),
    ("missing_contract", dict(contract=None), 422, "MISSING_DOCUMENT"),
    ("both_missing", dict(contract=None, invoice=None), 422, "MISSING_DOCUMENT"),
    ("extra_file", dict(extra_files={"attachment": b"x"}), 400, "UNEXPECTED_INPUT"),
    ("extra_field", dict(extra_fields={"note": "hello"}), 400, "UNEXPECTED_INPUT"),
    (
        "destination_url",
        dict(extra_fields={"destination_url": "http://127.0.0.1:9/evil"}),
        400,
        "UNEXPECTED_INPUT",
    ),
    (
        "filesystem_path",
        dict(extra_fields={"path": "C:\\Windows\\win.ini"}),
        400,
        "UNEXPECTED_INPUT",
    ),
    (
        "provider_override",
        dict(extra_fields={"provider": "gemini", "model": "x"}),
        400,
        "UNEXPECTED_INPUT",
    ),
    (
        "api_key",
        dict(extra_fields={"api_key": "sk-TEST-NOT-REAL"}),
        400,
        "UNEXPECTED_INPUT",
    ),
    (
        "payment_instruction",
        dict(extra_fields={"pay_now": "true", "amount": "1250.00"}),
        400,
        "UNEXPECTED_INPUT",
    ),
    (
        "approval_instruction",
        dict(extra_fields={"approve": "true"}),
        400,
        "UNEXPECTED_INPUT",
    ),
    (
        "contract_as_text",
        dict(contract=None, extra_fields={"contract": "pasted text"}),
        422,
        "MISSING_DOCUMENT",
    ),
]


@pytest.mark.parametrize(
    ("label", "options", "status", "code"),
    GATEWAY_CASES,
    ids=[case[0] for case in GATEWAY_CASES],
)
def test_n8n_015_a_bad_request_is_rejected_before_any_backend_call(
    n8n: N8nRuntime, label: str, options: dict[str, Any], status: int, code: str
) -> None:
    with StubBackend(StubReply(200, v1_success())) as stub:
        response = submit(n8n, f"n8n-015-{label}", **options)
    body = response.json()
    assert response.status_code == status
    assert (body["automation_status"], body["branch"]) == (
        "REQUEST_REJECTED_AT_GATEWAY",
        "GATEWAY_REJECTED",
    )
    assert body["rejection"]["code"] == code and body["rejection"]["status"] == status
    assert (
        body["awre"] is None
        and body["retry"] is None
        and body["result_origin"] == "NOT_APPLICABLE"
    )
    assert stub.requests == []  # nothing was sent to the backend
    assert (
        "sk-TEST" not in response.text and "C:\\" not in response.text
    )  # submitted values are not echoed


def test_n8n_015_a_json_body_is_not_a_document_submission(n8n: N8nRuntime) -> None:
    with StubBackend(StubReply(200, v1_success())) as stub:
        response = httpx.post(
            n8n.webhook_url,
            json={
                "contract": "x",
                "invoice": "y",
                "destination_url": "http://127.0.0.1:9",
            },
            headers={"Idempotency-Key": "n8n-015-json"},
            timeout=60,
        )
    assert response.status_code in (400, 422)
    assert response.json()["automation_status"] == "REQUEST_REJECTED_AT_GATEWAY"
    assert stub.requests == []


KEY_CASES = [
    ("missing", None, "IDEMPOTENCY_KEY_REQUIRED"),
    ("empty", "", "IDEMPOTENCY_KEY_REQUIRED"),
    ("space_inside", "bad key", "IDEMPOTENCY_KEY_INVALID"),
    ("comma", "a,b", "IDEMPOTENCY_KEY_INVALID"),
    ("slash", "a/b", "IDEMPOTENCY_KEY_INVALID"),
    ("too_long", "k" * 129, "IDEMPOTENCY_KEY_INVALID"),
    ("unicode", "schlüssel", "IDEMPOTENCY_KEY_INVALID"),
    ("semicolon", "a;b", "IDEMPOTENCY_KEY_INVALID"),
]


@pytest.mark.parametrize(
    ("label", "key", "code"), KEY_CASES, ids=[case[0] for case in KEY_CASES]
)
def test_n8n_016_a_missing_or_invalid_key_is_rejected_and_awre_stores_nothing(
    n8n: N8nRuntime, live: LiveAwre, label: str, key: str | None, code: str
) -> None:
    headers = (
        {"Idempotency-Key": key.encode("utf-8")}
        if key is not None and label == "unicode"
        else None
    )
    if headers is not None:
        response = submit(n8n, None, headers=headers)  # type: ignore[arg-type]
    elif key == "":
        response = submit(n8n, None, headers={"Idempotency-Key": ""})
    else:
        response = submit(n8n, key)
    body = response.json()
    assert response.status_code == 422
    assert body["rejection"]["code"] == code
    assert body["branch"] == "GATEWAY_REJECTED" and body["retry"] is None
    assert table_counts(live.db) == NOTHING
    assert live.provider.calls == 0


def test_n8n_016_two_key_headers_are_not_merged_into_a_valid_key(
    n8n: N8nRuntime,
) -> None:
    with StubBackend(StubReply(200, v1_success())) as stub:
        response = httpx.post(
            n8n.webhook_url,
            files={
                "contract": ("c.txt", b"a", "text/plain"),
                "invoice": ("i.txt", b"b", "text/plain"),
            },
            headers=[("Idempotency-Key", "first"), ("Idempotency-Key", "second")],
            timeout=60,
        )
    assert (
        response.status_code == 422
        and response.json()["rejection"]["code"] == "IDEMPOTENCY_KEY_INVALID"
    )
    assert stub.requests == []


def test_n8n_017_awre_upload_limits_stay_effective_behind_n8n(
    n8n: N8nRuntime, tmp_path: Path
) -> None:
    with LiveAwre(tmp_path / "awre") as live:
        just_over = b"a" * (1_048_576 + 1)  # AWRE's default per-file limit is 1 MiB
        one = submit(n8n, "n8n-017-a", invoice=just_over)
        assert one.status_code == 413
        assert one.json()["rejection"]["code"] == "FILE_TOO_LARGE"
        assert one.json()["branch"] == "GATEWAY_REJECTED"
        assert (
            one.json()["retry"] is None
        )  # sending the same oversized file again cannot succeed
        # Two 1.5 MB files exceed n8n's observed total file-byte bound of 2 MiB, so n8n
        # answers with its own HTTP 413. The response is not a retryable backend outage.
        two = submit(
            n8n, "n8n-017-b", contract=b"c" * 1_500_000, invoice=b"i" * 1_500_000
        )
        assert two.status_code == 413
        assert "BACKEND_UNAVAILABLE" not in two.text
        two_body = two.json()
        if "automation_version" in two_body:
            assert two_body["rejection"]["code"] == "FILE_TOO_LARGE"
            assert two_body["retry"] is None
        else:
            assert two_body == {
                "code": 413,
                "message": "The submitted form data exceeds the allowed size.",
            }
        assert table_counts(live.db) == NOTHING
        assert live.provider.calls == 0
        # AWRE is still healthy and serves a valid request afterwards.
        assert submit(n8n, "n8n-017-ok").status_code == 200


def test_n8n_017_what_n8n_itself_does_with_a_file_over_its_own_bound_is_recorded_and_not_assumed(
    n8n: N8nRuntime,
) -> None:
    """Observed behavior of n8n 2.50.16 with N8N_FORMDATA_FILE_SIZE_MAX=2 (MiB): a 5 MiB part is refused with
    HTTP 413 by n8n itself, in n8n's own response format, and nothing reaches the backend. This test pins
    the observation. It does NOT claim that n8n refuses the request *before* it has read the body."""

    with StubBackend(StubReply(200, v1_success())) as stub:
        response = submit(n8n, "n8n-017-c", invoice=b"x" * (5 * 1024 * 1024))
    assert response.status_code == 413
    assert stub.requests == []
    assert (
        "automation_version" not in response.text
    )  # this response is n8n's, not the automation envelope


# ------------------------------------------------------------------ N8N-018 .. N8N-020


def assert_safe_retry(body: dict[str, Any], *, uncertain: bool = False) -> None:
    assert (
        body["automation_status"] == "RETRY_SAFELY_WITH_SAME_KEY"
        and body["branch"] == "SAFE_RETRY"
    )
    assert body["next_action"] == "REPEAT_IDENTICAL_REQUEST"
    assert body["retry"] == {
        "allowed": True,
        "same_idempotency_key_required": True,
        "same_contract_bytes_required": True,
        "same_invoice_bytes_required": True,
        "new_key_allowed": False,
        "outcome_uncertain": uncertain,
        "instruction": RETRY_TEXT,
    }
    assert body["result_origin"] == "NOT_APPLICABLE"
    assert body["awre"]["outcome"] in (None, "RETRYABLE_FAILURE")
    assert "READY_FOR_HUMAN_REVIEW" not in json.dumps(
        body
    )  # never a fabricated success
    assert body["safety"] == SAFETY_ALL_FALSE


def test_n8n_018_an_unavailable_backend_is_a_retryable_instruction_not_a_success(
    n8n: N8nRuntime,
) -> None:
    response = submit(n8n, "n8n-018-down")  # nothing listens on 127.0.0.1:8000
    assert response.status_code == 503
    body = response.json()
    assert (
        body["awre"]["error_code"] == "BACKEND_UNAVAILABLE"
        and body["awre"]["http_status"] is None
    )
    assert_safe_retry(body)


def test_n8n_018_a_connection_dropped_without_a_reply_is_retryable_with_the_same_key(
    n8n: N8nRuntime,
) -> None:
    with StubBackend(StubReply(drop=True)) as stub:
        response = submit(n8n, "n8n-018-drop")
    assert len(stub.requests) == 1  # n8n did not retry on its own
    assert response.status_code == 503
    assert_safe_retry(response.json())


def test_n8n_018_a_backend_timeout_is_bounded_and_retryable_with_the_same_key(
    n8n: N8nRuntime,
) -> None:
    with StubBackend(
        StubReply(200, v1_success(), delay=36)
    ) as stub:  # longer than the 30 s HTTP timeout
        response = submit(n8n, "n8n-018-timeout", timeout=120)
    assert len(stub.requests) == 1  # no automatic resubmission
    assert response.status_code == 503
    body = response.json()
    assert body["awre"]["error_code"] == "BACKEND_TIMEOUT"
    assert_safe_retry(body)


PROVIDER_FAILURES = [
    (
        "provider_timeout",
        TimeoutError_("simulated provider timeout"),
        "PROVIDER_TIMEOUT",
    ),
    (
        "provider_rate_limit",
        RateLimitError("simulated provider rate limit"),
        "PROVIDER_RATE_LIMITED",
    ),
]


@pytest.mark.parametrize(
    ("label", "failure", "code"),
    PROVIDER_FAILURES,
    ids=[case[0] for case in PROVIDER_FAILURES],
)
def test_n8n_019_a_retryable_provider_failure_is_routed_to_retry_and_the_same_key_then_succeeds(
    n8n: N8nRuntime, live: LiveAwre, label: str, failure: Exception, code: str
) -> None:
    live.provider.fail_with = failure
    response = submit(n8n, "n8n-019")
    body = response.json()
    assert response.status_code == 503
    assert (
        body["awre"]["http_status"] == 503
        and body["awre"]["error_code"] == code
        and body["awre"]["retryable"] is True
    )
    assert_safe_retry(body)
    assert (
        count(live.db, "workflow_executions") == 0
        and count(live.db, "review_items") == 0
    )  # nothing was stored
    live.provider.fail_with = None
    retry = submit(n8n, "n8n-019")  # the same key and the same bytes
    assert retry.status_code == 200
    assert retry.json()["automation_status"] == "HUMAN_REVIEW_REQUIRED"
    assert rows(live.db, "SELECT idempotency_key FROM workflow_executions") == [
        ("n8n-019",)
    ]


def test_n8n_019_a_busy_database_is_retryable_with_the_same_key(
    n8n: N8nRuntime, tmp_path: Path
) -> None:
    with LiveAwre(tmp_path / "awre", busy_timeout_ms=150) as live:
        assert (
            submit(n8n, "n8n-019-warm").status_code == 200
        )  # creates the schema; stored under another key
        locker = sqlite3.connect(str(live.db), isolation_level=None)
        try:
            locker.execute("BEGIN IMMEDIATE")  # another writer holds the lock
            response = submit(n8n, "n8n-019-busy", invoice=OVERBILLED)
        finally:
            locker.execute("ROLLBACK")
            locker.close()
        body = response.json()
        assert (
            response.status_code == 503
            and body["awre"]["error_code"] == "DATABASE_BUSY"
        )
        assert_safe_retry(body)
        assert rows(
            live.db,
            "SELECT COUNT(*) FROM workflow_executions WHERE idempotency_key = 'n8n-019-busy'",
        ) == [(0,)]
        retry = submit(n8n, "n8n-019-busy", invoice=OVERBILLED)
        assert (
            retry.status_code == 200 and retry.json()["branch"] == "BUSINESS_EXCEPTION"
        )


def test_n8n_019_an_authentication_failure_is_not_retryable_and_needs_an_operator(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    live.provider.fail_with = AuthenticationError(
        "simulated rejected credential sk-TEST-SECRET-0123 at C:\\private\\.env"
    )
    response = submit(n8n, "n8n-019-auth")
    body = response.json()
    assert response.status_code == 502
    assert (
        body["awre"]["error_code"] == "PROVIDER_AUTHENTICATION_FAILED"
        and body["awre"]["retryable"] is False
    )
    assert (body["branch"], body["automation_status"]) == (
        "OPERATOR",
        "OPERATOR_INTERVENTION_REQUIRED",
    )
    assert body["retry"] is None and body["next_action"] == "CONTACT_OPERATOR"
    assert (
        "sk-TEST" not in response.text
        and "C:\\" not in response.text
        and "private" not in response.text
    )


def test_n8n_020_an_uncertain_commit_is_retried_with_the_same_key_and_replays_the_stored_result(
    n8n: N8nRuntime, tmp_path: Path
) -> None:
    faults = FaultInjector()
    faults.arm(AFTER_COMMIT)
    with LiveAwre(tmp_path / "awre", faults=faults) as live:
        response = submit(n8n, "n8n-020")
        body = response.json()
        assert (
            response.status_code == 503
            and body["awre"]["error_code"] == "COMMIT_OUTCOME_UNCERTAIN"
        )
        assert_safe_retry(body, uncertain=True)
        assert body["awre"]["outcome"] in (None, "RETRYABLE_FAILURE")
        # The rows really were committed even though the outcome was reported as uncertain.
        assert count(live.db, "workflow_executions") == 1
        calls = live.provider.calls
        retry = submit(n8n, "n8n-020")  # identical request, identical key
        replay = retry.json()
        assert retry.status_code == 200
        assert (
            replay["awre"]["outcome"] == "IDEMPOTENT_REPLAY"
            and replay["awre"]["original_outcome"] == "READY_FOR_HUMAN_REVIEW"
        )
        assert replay["result_origin"] == "STORED_RESULT_REPLAY"
        assert live.provider.calls == calls  # the replay called no provider
        assert rows(
            live.db, "SELECT DISTINCT idempotency_key FROM workflow_executions"
        ) == [("n8n-020",)]  # never a new key
        assert (
            count(live.db, "invoice_records") == 1
            and count(live.db, "review_items") == 1
        )


# ------------------------------------------------------------------ N8N-021 .. N8N-022


def assert_failed_closed(response: httpx.Response, reason: str) -> None:
    body = response.json()
    assert response.status_code == 502, response.text
    assert (
        body["automation_status"] == "FAILED_CLOSED_INVALID_BACKEND_RESPONSE"
        and body["branch"] == "FAILED_CLOSED"
    )
    assert body["awre"]["invalid_reason"] == reason
    assert body["awre"]["outcome"] is None and body["awre"]["review_item_id"] is None
    assert body["retry"] is None and body["result_origin"] == "NOT_APPLICABLE"
    assert "READY_FOR_HUMAN_REVIEW" not in json.dumps(body)
    assert body["safety"] == SAFETY_ALL_FALSE


@pytest.mark.parametrize(
    "outcome",
    [
        "APPROVED",
        "PAID",
        "ready_for_human_review",
        "",
        "READY_FOR_HUMAN_REVIEW ",
        "PROCESSING_FAILED",
        "RETRYABLE_FAILURE",
    ],
)
def test_n8n_021_an_unknown_or_misplaced_outcome_in_an_http_200_is_rejected(
    n8n: N8nRuntime, outcome: str
) -> None:
    with StubBackend(StubReply(200, v1_success(outcome=outcome))):
        response = submit(n8n, "n8n-021")
    assert_failed_closed(response, "UNKNOWN_OUTCOME")


def test_n8n_021_a_missing_outcome_is_rejected(n8n: N8nRuntime) -> None:
    body = json.loads(v1_success())
    del body["data"]["outcome"]
    with StubBackend(StubReply(200, json.dumps(body).encode())):
        response = submit(n8n, "n8n-021-missing")
    assert_failed_closed(response, "UNKNOWN_OUTCOME")


def mutated(**changes: Any) -> bytes:
    body = json.loads(v1_success())
    for key, value in changes.items():
        if value is _DELETE:
            del body["data"][key]
        else:
            body["data"][key] = value
    return json.dumps(body).encode()


_DELETE = object()
ENVELOPE_PROBLEM = json.dumps(
    {"api_version": "v1", "error": {"code": "X", "message": "m"}}
).encode()  # no "retryable"

MALFORMED = [
    (
        "html_page",
        StubReply(200, b"<html>proxy error</html>", "text/html"),
        "BODY_NOT_JSON",
    ),
    ("empty_body", StubReply(200, b""), "BODY_NOT_JSON"),
    (
        "truncated_json",
        StubReply(200, b'{"api_version": "v1", "data": {"outcome": '),
        "BODY_NOT_JSON",
    ),
    ("json_array", StubReply(200, b"[]"), "BODY_NOT_AN_OBJECT"),
    # Observed: n8n's HTTP node hands the literal text "null" to the workflow as no text at all.
    ("json_null", StubReply(200, b"null"), "BODY_NOT_JSON"),
    (
        "wrong_version",
        StubReply(200, json.dumps({"api_version": "v2", "data": {}}).encode()),
        "UNSUPPORTED_API_VERSION",
    ),
    (
        "no_version",
        StubReply(200, json.dumps({"data": {}}).encode()),
        "UNSUPPORTED_API_VERSION",
    ),
    (
        "no_data",
        StubReply(200, json.dumps({"api_version": "v1"}).encode()),
        "DATA_MISSING",
    ),
    (
        "data_is_a_list",
        StubReply(200, json.dumps({"api_version": "v1", "data": []}).encode()),
        "DATA_MISSING",
    ),
    (
        "approval_true",
        StubReply(200, mutated(financial_approval=True)),
        "APPROVAL_FLAG_NOT_FALSE",
    ),
    (
        "payment_true",
        StubReply(200, mutated(payment_action=True)),
        "APPROVAL_FLAG_NOT_FALSE",
    ),
    (
        "approval_missing",
        StubReply(200, mutated(financial_approval=_DELETE)),
        "APPROVAL_FLAG_NOT_FALSE",
    ),
    (
        "payment_missing",
        StubReply(200, mutated(payment_action=_DELETE)),
        "APPROVAL_FLAG_NOT_FALSE",
    ),
    (
        "approval_string",
        StubReply(200, mutated(financial_approval="false")),
        "APPROVAL_FLAG_NOT_FALSE",
    ),
    (
        "approval_zero",
        StubReply(200, mutated(payment_action=0)),
        "APPROVAL_FLAG_NOT_FALSE",
    ),
    (
        "execution_id_missing",
        StubReply(200, mutated(workflow_execution_id=_DELETE)),
        "EXECUTION_ID_MISSING",
    ),
    (
        "execution_id_empty",
        StubReply(200, mutated(workflow_execution_id="")),
        "EXECUTION_ID_MISSING",
    ),
    (
        "reason_codes_string",
        StubReply(200, mutated(reason_codes="NONE")),
        "REASON_CODES_INVALID",
    ),
    (
        "reason_codes_mixed",
        StubReply(200, mutated(reason_codes=["A", 1])),
        "REASON_CODES_INVALID",
    ),
    (
        "idempotency_outcome_unknown",
        StubReply(200, mutated(idempotency_outcome="MAYBE")),
        "IDEMPOTENCY_OUTCOME_INVALID",
    ),
    (
        "retry_flag_missing",
        StubReply(200, mutated(retry_eligible=_DELETE)),
        "RETRY_FLAG_INVALID",
    ),
    (
        "provider_mode_unknown",
        StubReply(200, mutated(provider_mode="live")),
        "PROVIDER_MODE_INVALID",
    ),
    (
        "simulated_not_boolean",
        StubReply(200, mutated(simulated="yes")),
        "PROVIDER_MODE_INVALID",
    ),
    (
        "ready_marked_replayed",
        StubReply(200, mutated(idempotency_outcome="REPLAYED")),
        "REPLAY_FIELDS_INCONSISTENT",
    ),
    (
        "replay_without_original",
        StubReply(
            200, mutated(outcome="IDEMPOTENT_REPLAY", idempotency_outcome="REPLAYED")
        ),
        "REPLAY_ORIGINAL_MISSING",
    ),
    (
        "review_missing",
        StubReply(200, mutated(review=None)),
        "REVIEW_REFERENCE_MISSING",
    ),
    (
        "review_without_id",
        StubReply(200, mutated(review={"state": "OPEN"})),
        "REVIEW_REFERENCE_MISSING",
    ),
    (
        "error_envelope_incomplete",
        StubReply(500, ENVELOPE_PROBLEM),
        "ERROR_ENVELOPE_INVALID",
    ),
    (
        "error_without_envelope",
        StubReply(500, json.dumps({"api_version": "v1"}).encode()),
        "ERROR_ENVELOPE_INVALID",
    ),
    ("success_status_201", StubReply(201, v1_success()), "ERROR_ENVELOPE_INVALID"),
    (
        "retryable_with_wrong_status",
        StubReply(
            502,
            json.dumps(
                {
                    "api_version": "v1",
                    "error": {"code": "X", "message": "m", "retryable": True},
                }
            ).encode(),
        ),
        "RETRYABLE_WITH_UNEXPECTED_STATUS",
    ),
    (
        "redirect",
        StubReply(
            302,
            json.dumps(
                {
                    "api_version": "v1",
                    "error": {"code": "X", "message": "m", "retryable": False},
                }
            ).encode(),
        ),
        "UNEXPECTED_STATUS",
    ),
]


@pytest.mark.parametrize(
    ("label", "reply", "reason"), MALFORMED, ids=[case[0] for case in MALFORMED]
)
def test_n8n_022_a_malformed_backend_reply_is_rejected_and_never_routed(
    n8n: N8nRuntime, label: str, reply: StubReply, reason: str
) -> None:
    with StubBackend(reply) as stub:
        response = submit(n8n, f"n8n-022-{label}")
    assert len(stub.requests) == 1
    assert_failed_closed(response, reason)


def test_n8n_022_a_well_formed_reply_from_the_same_stub_is_accepted(
    n8n: N8nRuntime,
) -> None:
    """Control: the stub itself is not what makes the cases above fail."""

    with StubBackend(StubReply(200, v1_success())):
        body = submit(n8n, "n8n-022-control").json()
    assert (
        body["branch"] == "HUMAN_REVIEW"
        and body["awre"]["review_item_id"] == "stub-review-1"
    )


def test_n8n_022_non_retryable_backend_errors_need_an_operator_and_are_not_retryable(
    n8n: N8nRuntime,
) -> None:
    envelope = json.dumps(
        {
            "api_version": "v1",
            "error": {
                "code": "WORKFLOW_PROCESSING_FAILED",
                "message": "m",
                "retryable": False,
                "details": {},
            },
        }
    ).encode()
    with StubBackend(StubReply(500, envelope)):
        response = submit(n8n, "n8n-022-500")
    body = response.json()
    assert (
        response.status_code == 502
        and body["branch"] == "OPERATOR"
        and body["retry"] is None
    )
    assert body["awre"]["http_status"] == 500 and body["awre"]["retryable"] is False


# ------------------------------------------------------------------ N8N-023, N8N-024


SEQUENCE = [
    ("seq-1", MATCHING, CONTRACT),
    ("seq-1", MATCHING, CONTRACT),  # replay
    ("seq-2", MATCHING, CONTRACT),  # exact duplicate
    ("seq-3", OVERBILLED, CONTRACT),  # business exception
    ("seq-4", CONFLICT, CONTRACT),  # conflicting duplicate
    ("seq-5", MISREAD, CONTRACT),  # source verification
    ("seq-3", MATCHING, CONTRACT),  # key conflict
    ("seq-6", b"\x00\x01binary", CONTRACT),  # unsupported document
]


def database_picture(db: Path) -> dict[str, Any]:
    return {
        "counts": table_counts(db),
        "decisions": count(db, "review_decisions"),
        "outcomes": rows(
            db,
            "SELECT idempotency_key, routing_outcome, review_item_id IS NOT NULL FROM workflow_executions ORDER BY idempotency_key",
        ),
        "records": rows(
            db,
            "SELECT invoice_id, total_amount FROM invoice_records ORDER BY invoice_id",
        ),
    }


def test_n8n_023_the_workflow_creates_nothing_that_a_direct_awre_call_would_not(
    n8n: N8nRuntime, tmp_path: Path
) -> None:
    """Differential check. The same request sequence is sent (a) through n8n and (b) straight to AWRE, each
    against its own fresh database. If the automation created a review item, an invoice record or any other
    row of its own, the two database pictures would differ."""

    with LiveAwre(tmp_path / "via-n8n") as live:
        for key, invoice, contract in SEQUENCE:
            submit(n8n, key, contract=contract, invoice=invoice)
        through_n8n = database_picture(live.db)
        provider_calls_n8n = live.provider.calls
    with LiveAwre(tmp_path / "direct") as live:
        for key, invoice, contract in SEQUENCE:
            files = {
                "contract": (
                    "contract.txt",
                    contract if isinstance(contract, bytes) else contract.read_bytes(),
                    "text/plain",
                ),
                "invoice": (
                    "invoice.txt",
                    invoice if isinstance(invoice, bytes) else invoice.read_bytes(),
                    "text/plain",
                ),
            }
            httpx.post(
                "http://127.0.0.1:8000/api/v1/workflows",
                files=files,
                headers={"Idempotency-Key": key},
                timeout=60,
            )
        direct = database_picture(live.db)
        provider_calls_direct = live.provider.calls
    assert through_n8n == direct
    assert provider_calls_n8n == provider_calls_direct
    assert (
        through_n8n["decisions"] == 0
    )  # the automation closed, acknowledged and corrected nothing
    # Independent expectation, written out literally for this sequence:
    assert dict(((k, o) for k, o, _ in through_n8n["outcomes"])) == {
        "seq-1": "READY_FOR_HUMAN_REVIEW",
        "seq-2": "DUPLICATE_BLOCKED",
        "seq-3": "BUSINESS_EXCEPTION",
        "seq-4": "DUPLICATE_CONFLICT",
        "seq-5": "SOURCE_VERIFICATION_REQUIRED",
    }


def test_n8n_024_a_replay_and_a_key_conflict_cause_no_extra_provider_call(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    submit(n8n, "n8n-024")
    calls = live.provider.calls
    assert calls > 0
    for _ in range(3):
        assert submit(n8n, "n8n-024").json()["awre"]["outcome"] == "IDEMPOTENT_REPLAY"
    assert submit(n8n, "n8n-024", invoice=OVERBILLED).status_code == 409
    assert live.provider.calls == calls
    assert count(live.db, "workflow_executions") == 1


# ------------------------------------------------------------------ N8N-025


def test_n8n_025_n8n_and_awre_listen_on_loopback_only(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    n8n_sockets = stack.listening_addresses(n8n.pid)
    assert f"127.0.0.1:{n8n.port}" in n8n_sockets
    assert n8n_sockets and all(
        address.startswith("127.0.0.1:") for address in n8n_sockets
    ), n8n_sockets
    awre_sockets = stack.listening_addresses(
        os.getpid()
    )  # the test process hosts the real AWRE server
    assert "127.0.0.1:8000" in awre_sockets
    assert all(address.startswith("127.0.0.1:") for address in awre_sockets), (
        awre_sockets
    )
    log = n8n.log_text()
    assert f"http://127.0.0.1:{n8n.port}" in log and "0.0.0.0" not in log
    assert "Task Broker ready on 127.0.0.1" in log


def test_n8n_025_nothing_answers_on_a_non_loopback_address_of_this_machine(
    n8n: N8nRuntime,
) -> None:
    import socket

    addresses = {
        info[4][0]
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        if not info[4][0].startswith("127.")
    }
    for address in addresses:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(1.0)
            assert probe.connect_ex((address, n8n.port)) != 0, (
                f"n8n answers on {address}"
            )


# ------------------------------------------------------------------ N8N-026, N8N-027


def test_n8n_026_no_approval_payment_or_notification_exists_in_any_response_or_in_awre(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    bodies = []
    for key, invoice, contract in SEQUENCE:
        bodies.append(submit(n8n, key, contract=contract, invoice=invoice).json())
    bodies.append(submit(n8n, None).json())
    assert len(bodies) == 9
    for body in bodies:
        assert body["safety"] == SAFETY_ALL_FALSE
        assert body["branch"] != "APPROVED" and "PAY" not in body["automation_status"]
    assert count(live.db, "review_decisions") == 0
    assert rows(
        live.db,
        "SELECT COUNT(*) FROM workflow_executions WHERE financial_approval != 0 OR payment_action != 0",
    ) == [(0,)]
    assert rows(
        live.db,
        "SELECT COUNT(*) FROM review_items WHERE financial_approval != 0 OR payment_action != 0",
    ) == [(0,)]
    assert rows(
        live.db, "SELECT COUNT(*) FROM review_states WHERE state != 'OPEN'"
    ) == [(0,)]  # nothing was acknowledged or closed


def test_n8n_027_caller_supplied_destinations_headers_and_query_strings_do_not_change_the_target(
    n8n: N8nRuntime,
) -> None:
    with StubBackend(StubReply(200, v1_success())) as stub:
        response = httpx.post(
            n8n.webhook_url
            + "?url=http://127.0.0.1:9/evil&path=C:/Windows&provider=gemini",
            files={
                "contract": ("c.txt", b"contract", "text/plain"),
                "invoice": ("i.txt", b"invoice", "text/plain"),
            },
            headers={
                "Idempotency-Key": "n8n-027",
                "Destination": "http://127.0.0.1:9/evil",
                "X-Forwarded-Host": "evil.example",
                "Host-Override": "127.0.0.1:9",
                "Authorization": "Bearer sk-TEST-NOT-REAL",
                "X-Provider": "gemini",
            },
            timeout=60,
        )
    assert response.status_code == 200
    assert len(stub.requests) == 1
    request = stub.requests[0]
    assert request.path == "/api/v1/workflows"  # no query string, no caller-chosen path
    forwarded = set(request.headers)
    for name in (
        "destination",
        "x-forwarded-host",
        "host-override",
        "authorization",
        "x-provider",
    ):
        assert name not in forwarded, name
    assert "sk-TEST" not in request.body.decode(
        "latin-1"
    ) and "evil" not in request.body.decode("latin-1")
    assert request.headers["host"] == "127.0.0.1:8000"


# ------------------------------------------------------------------ N8N-028


def n8n_database(runtime: N8nRuntime) -> Path:
    return Path(runtime.config.n8n_data_dir) / ".n8n" / "database.sqlite"


def test_n8n_028_the_sanitized_artifact_is_imported_published_and_executed(
    n8n: N8nRuntime, live: LiveAwre
) -> None:
    config = n8n.config
    artifact = Path(os.environ.get("AWRE_N8N_WORKFLOW") or WORKFLOW_FILE)
    # The file that was imported is the sanitized artifact, byte for byte.
    assert (config.state_dir / "imported-workflow.sha256").read_text(
        encoding="utf-8"
    ).strip() == sha(artifact.read_bytes())
    # n8n's own CLI lists it, once.
    assert [name for _, name in stack.list_workflows(config)] == [
        "AWRE Document Processing"
    ]
    versions = stack.installed_versions(config)
    assert versions["n8n"] == "2.50.16" and versions["node"].lstrip("v") == "24.24.0"
    assert "n8n ready on 127.0.0.1" in n8n.log_text()
    # An end-to-end execution through the production webhook.
    response = submit(n8n, "n8n-028")
    assert response.status_code == 200 and response.json()["branch"] == "HUMAN_REVIEW"
    assert count(live.db, "workflow_executions") == 1
    # n8n's own execution record, read independently from its SQLite database.
    database = n8n_database(n8n)
    uri = f"file:{database.as_posix()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        statuses = [
            row[0] for row in connection.execute("SELECT status FROM execution_entity")
        ]
    finally:
        connection.close()
    assert statuses and set(statuses) <= {"success", "error"}
    assert "success" in statuses


def test_n8n_028_the_n8n_process_environment_carried_no_gemini_key_or_unrelated_credential(
    n8n: N8nRuntime,
) -> None:
    env = stack.n8n_environment(n8n.config)
    assert not any(
        "GEMINI" in name.upper() or "GOOGLE" in name.upper() or "KEY" in name.upper()
        for name in env
    )
