"""Deduplication and idempotency tests DUP-001 to DUP-028 (REQ-008, REQ-019 to REQ-021).

Every test runs the real ingestion, extraction orchestration, schema validation,
and semantic verification. Only the external provider boundary is replaced by an
offline scripted provider. Expected values are literal, and are separate from the
source documents and from the code under test.
"""

from __future__ import annotations

import dataclasses
import shutil
import sys
import threading
import time
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError
from tests.business_helpers import (
    document_fixture,
    run_fixture,
    verified_pair,
)
from tests.dedup_helpers import (
    CASE_VARIANT_VENDOR,
    COMMA_VENDOR,
    CONFLICT_AMOUNT,
    CONFLICT_CURRENCY,
    CONFLICT_DATE,
    CONFLICT_REFERENCE,
    MATCHING,
    MATCHING_PDF,
    MISSING_INVOICE_ID,
    OTHER_VENDOR_SAME_ID,
    REISSUED,
    REPO_ROOT,
    SAME_VENDOR_OTHER_ID,
    HookedRegistry,
    failing_on,
    independent_request_fingerprint,
    independent_sha256,
    new_service,
    record_for,
    report_signature,
    run_invoice,
    source_bytes,
    stored_record,
)

from awre.business import BusinessOutcome, BusinessValidationService
from awre.deduplication import (
    BusinessIdentity,
    DeduplicationReport,
    DeduplicationService,
    DuplicateClassification,
    IdempotencyOutcome,
    InMemoryRegistry,
    InvalidIdempotencyKeyError,
    RecordExistsError,
    RegistryError,
)
from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers.mock import MockExtractionProvider
from awre.extraction.providers.scripted import ScriptedMockProvider, build_mock_payload
from awre.pipeline.models import FoundationOutcome
from awre.pipeline.service import FoundationPipeline
from awre.schemas.document import DocumentKind

C = DuplicateClassification
I = IdempotencyOutcome  # noqa: E741

NORTHWIND_KEY = "northwind demo supplies llc"
REQUIRED_EVIDENCE_FIELDS = {
    "vendor_name",
    "invoice_id",
    "contract_reference",
    "currency",
    "total_amount",
    "invoice_date",
}


def _no_approval(report: DeduplicationReport) -> None:
    assert report.financial_approval is False
    assert report.payment_action is False


# --- DUP-001 ------------------------------------------------------------------------


def test_dup_001_new_verified_invoice_is_registered() -> None:
    service, registry = new_service()
    result = run_invoice(MATCHING)
    assert result.outcome is FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE

    report = service.process(result, "key-001")

    assert report.classification is C.NEW_INVOICE
    assert report.idempotency_outcome is I.FIRST_EXECUTION
    assert report.registered is True
    assert report.registered_record_id is not None
    assert report.existing_record_id is None
    assert report.registry_size_after == 1
    assert registry.record_count() == 1
    assert report.reason_codes == ("NEW_BUSINESS_IDENTITY",)
    assert report.business_identity is not None
    assert report.business_identity.vendor_key == NORTHWIND_KEY
    assert report.business_identity.invoice_key == "INV-2001"
    assert report.candidate_facts is not None
    assert report.candidate_facts.total_amount == Decimal("1250.00")
    assert report.candidate_facts.currency == "USD"
    assert report.candidate_facts.invoice_date == "2026-02-01"
    assert report.candidate_facts.contract_reference == "CTR-1001"
    assert report.may_continue_workflow is True
    assert report.human_review_required is False
    _no_approval(report)


# --- DUP-002, DUP-003 ---------------------------------------------------------------


def test_dup_002_identical_file_submitted_twice_is_an_exact_duplicate() -> None:
    service, registry = new_service()
    first = service.process(run_invoice(MATCHING), "key-a")
    second = service.process(run_invoice(MATCHING), "key-b")

    assert first.classification is C.NEW_INVOICE
    assert second.classification is C.EXACT_FILE_DUPLICATE
    assert second.idempotency_outcome is I.FIRST_EXECUTION
    assert second.existing_record_id == first.registered_record_id
    assert second.reason_codes == ("IDENTICAL_CONTENT_HASH",)
    assert second.registered is False
    assert second.registry_size_after == 1
    assert registry.record_count() == 1
    assert second.may_continue_workflow is False
    _no_approval(second)


@pytest.mark.parametrize(
    ("fixture_id", "renamed"),
    [(MATCHING, "completely-different-name.txt"), (MATCHING_PDF, "renamed-export.pdf")],
)
def test_dup_003_identical_bytes_with_a_different_filename_is_an_exact_duplicate(
    tmp_path: Path, fixture_id: str, renamed: str
) -> None:
    service, registry = new_service()
    original_name = Path(document_fixture(fixture_id)["source_path"]).name
    copy = tmp_path / renamed
    shutil.copyfile(REPO_ROOT / document_fixture(fixture_id)["source_path"], copy)
    assert copy.name != original_name
    assert copy.read_bytes() == source_bytes(fixture_id)

    first = service.process(run_invoice(fixture_id), "key-a")
    second = service.process(run_invoice(fixture_id, path=copy), "key-b")

    assert second.classification is C.EXACT_FILE_DUPLICATE
    assert (
        second.content_sha256 == first.content_sha256 == independent_sha256(fixture_id)
    )
    assert second.existing_record_id == first.registered_record_id
    assert registry.record_count() == 1


# --- DUP-004 ------------------------------------------------------------------------


@pytest.mark.parametrize("second_fixture", [REISSUED, MATCHING_PDF])
def test_dup_004_different_file_with_the_same_business_identity_is_a_business_duplicate(
    second_fixture: str,
) -> None:
    service, registry = new_service()
    first = service.process(run_invoice(MATCHING), "key-a")
    second = service.process(run_invoice(second_fixture), "key-b")

    assert independent_sha256(second_fixture) != independent_sha256(MATCHING)
    assert second.content_sha256 == independent_sha256(second_fixture)
    assert second.classification is C.BUSINESS_DUPLICATE
    assert second.reason_codes == ("SAME_BUSINESS_IDENTITY_EQUIVALENT_DATA",)
    assert second.existing_record_id == first.registered_record_id
    assert second.conflicts == ()
    assert second.registered is False
    assert registry.record_count() == 1
    assert second.business_identity == first.business_identity
    _no_approval(second)


# --- DUP-005, DUP-006 and DUP-023 ---------------------------------------------------


@pytest.mark.parametrize(
    ("conflicting_fixture", "field_name", "existing_value", "candidate_value"),
    [
        (CONFLICT_AMOUNT, "total_amount", "1250.00", "1300.00"),  # DUP-005
        (CONFLICT_CURRENCY, "currency", "USD", "EUR"),  # DUP-006
        (CONFLICT_DATE, "invoice_date", "2026-02-01", "2026-02-15"),  # DUP-023
        (CONFLICT_REFERENCE, "contract_reference", "CTR-1001", "CTR-1002"),  # DUP-023
    ],
)
def test_dup_005_006_023_conflicting_value_under_the_same_identity_is_flagged(
    conflicting_fixture: str, field_name: str, existing_value: str, candidate_value: str
) -> None:
    service, registry = new_service()
    first = service.process(run_invoice(MATCHING), "key-a")
    before = record_for(first, registry)

    second = service.process(run_invoice(conflicting_fixture), "key-b")

    assert second.classification is C.CONFLICTING_DUPLICATE
    assert [
        (c.field_name, c.existing_value, c.candidate_value) for c in second.conflicts
    ] == [(field_name, existing_value, candidate_value)]
    assert second.reason_codes == (
        "SAME_BUSINESS_IDENTITY_CONFLICTING_DATA",
        f"CONFLICT_{field_name.upper()}",
    )
    assert second.existing_record_id == first.registered_record_id
    assert second.registered is False
    assert second.may_continue_workflow is False
    assert second.human_review_required is True
    assert registry.record_count() == 1
    assert record_for(first, registry) == before  # the existing record is untouched
    _no_approval(second)


# --- DUP-007, DUP-008 ---------------------------------------------------------------


def test_dup_007_same_invoice_id_from_a_different_vendor_is_a_new_invoice() -> None:
    service, registry = new_service()
    first = service.process(run_invoice(MATCHING), "key-a")
    second = service.process(run_invoice(OTHER_VENDOR_SAME_ID), "key-b")

    assert second.classification is C.NEW_INVOICE
    assert second.business_identity is not None and first.business_identity is not None
    assert (
        second.business_identity.invoice_key
        == first.business_identity.invoice_key
        == "INV-2001"
    )
    assert second.business_identity.vendor_key == "fabrikam example services inc"
    assert second.business_identity.digest != first.business_identity.digest
    assert registry.record_count() == 2


def test_dup_008_same_vendor_with_a_different_invoice_id_is_a_new_invoice() -> None:
    service, registry = new_service()
    first = service.process(run_invoice(MATCHING), "key-a")
    second = service.process(run_invoice(SAME_VENDOR_OTHER_ID), "key-b")

    assert second.classification is C.NEW_INVOICE
    assert second.business_identity is not None and first.business_identity is not None
    assert second.business_identity.vendor_key == first.business_identity.vendor_key
    assert second.business_identity.invoice_key == "INV-2002"
    assert registry.record_count() == 2


# --- DUP-009, DUP-010, DUP-028 ------------------------------------------------------


def test_dup_009_missing_verified_business_identity_requires_verification() -> None:
    service, registry = new_service()
    report = service.process(run_invoice(MISSING_INVOICE_ID), "key-a")

    assert report.classification is C.VERIFICATION_REQUIRED
    assert report.idempotency_outcome is I.NOT_RECORDED
    assert report.registered is False
    assert report.business_identity is None
    assert report.candidate_facts is None
    assert ("invoice", "invoice_id", "REQUIRED_FIELD_MISSING") in {
        (item.document_role.value, item.field_name, item.reason_code)
        for item in report.input_findings
    }
    assert "VERIFIED_INVOICE_REQUIRED" in report.reason_codes
    assert report.human_review_required is True
    assert registry.record_count() == 0


@pytest.mark.parametrize(
    "claimed",
    [
        {"vendor_name": None},
        {"invoice_id": None},
        {"total_amount": None},
        {"invoice_date": None},
    ],
)
def test_dup_009_each_missing_claimed_field_requires_verification(
    claimed: dict[str, None],
) -> None:
    service, registry = new_service()
    report = service.process(
        run_invoice(MATCHING, {"value_overrides": claimed}), "key-a"
    )

    assert report.classification is C.VERIFICATION_REQUIRED
    assert report.registered is False
    assert registry.record_count() == 0


@pytest.mark.parametrize(
    ("claimed", "never_registered_identity"),
    [
        ({"invoice_id": "INV-9999"}, (NORTHWIND_KEY, "INV-9999")),
        (
            {"vendor_name": "Fabrikam Example Services Inc"},
            ("fabrikam example services inc", "INV-2001"),
        ),
        ({"total_amount": "9999.00"}, None),
        ({"currency": "EUR"}, None),
    ],
)
def test_dup_010_failed_source_verification_never_registers_an_ai_claimed_identity(
    claimed: dict[str, str], never_registered_identity: tuple[str, str] | None
) -> None:
    service, registry = new_service()
    result = run_invoice(MATCHING, {"value_overrides": claimed})
    assert result.outcome is not FoundationOutcome.VERIFIED_WITHIN_SUPPORTED_SCOPE

    report = service.process(result, "key-a")

    assert report.classification is C.VERIFICATION_REQUIRED
    assert report.registered is False
    assert report.business_identity is None
    assert report.candidate_facts is None
    assert report.existing_record_id is None
    assert report.input_findings
    assert registry.record_count() == 0
    if never_registered_identity is not None:
        digest = BusinessIdentity.from_keys(*never_registered_identity).digest
        assert stored_record(registry, digest) is None


def test_dup_010_provider_failure_requires_verification() -> None:
    class ExplodingProvider:
        name = "exploding"
        mode = "mock"
        model = None

        def generate(self, request: ProviderRequest) -> ProviderResponse:
            raise RuntimeError("provider exploded")

    service, registry = new_service()
    result = run_invoice(MATCHING, provider=ExplodingProvider())
    assert result.outcome is FoundationOutcome.PROVIDER_FAILED

    report = service.process(result, "key-a")

    assert report.classification is C.VERIFICATION_REQUIRED
    assert "EXTRACTION_FAILED" in {item.reason_code for item in report.input_findings}
    assert registry.record_count() == 0


@pytest.mark.parametrize(
    "damage", ["value_missing", "evidence_missing", "view_missing"]
)
@pytest.mark.parametrize(
    "field_name", ["vendor_name", "invoice_id", "total_amount", "invoice_date"]
)
def test_dup_010_a_damaged_verified_view_is_an_explicit_verification_required_never_a_key_error(
    monkeypatch: pytest.MonkeyPatch, field_name: str, damage: str
) -> None:
    """Simulates a defective gate (no findings, damaged view). A crash would fail this test."""

    from awre.deduplication import service as service_module

    real_assess = service_module.assess_document

    def defective_assess(*args, **kwargs):
        assessment = real_assess(*args, **kwargs)
        assert (
            assessment.view is not None and not assessment.findings
        )  # the input is genuinely verified
        if damage == "view_missing":
            return dataclasses.replace(assessment, view=None)
        values, evidence = dict(assessment.view.values), dict(assessment.view.evidence)
        if damage == "value_missing":
            del values[field_name]
        else:
            del evidence[field_name]
        return dataclasses.replace(
            assessment,
            view=dataclasses.replace(assessment.view, values=values, evidence=evidence),
        )

    monkeypatch.setattr(service_module, "assess_document", defective_assess)
    service, registry = new_service()

    report = service.process(run_invoice(MATCHING), "key-a")

    assert report.classification is C.VERIFICATION_REQUIRED
    assert report.idempotency_outcome is I.NOT_RECORDED
    assert report.registered is False
    assert report.business_identity is None
    assert {item.reason_code for item in report.input_findings} == {
        "VERIFIED_VIEW_INCOMPLETE"
    }
    assert registry.record_count() == 0


def test_dup_028_failed_ingestion_has_no_fingerprint_and_requires_verification(
    tmp_path: Path,
) -> None:
    service, registry = new_service()
    result = run_invoice(MATCHING, path=tmp_path / "does-not-exist.txt")
    assert result.outcome is FoundationOutcome.INGESTION_FAILED

    report = service.process(result, "key-a")

    assert report.classification is C.VERIFICATION_REQUIRED
    assert report.request_fingerprint is None
    assert report.document_id is None and report.content_sha256 is None
    assert "INGESTION_NOT_COMPLETED" in {
        item.reason_code for item in report.input_findings
    }
    assert report.idempotency_outcome is I.NOT_RECORDED
    assert registry.record_count() == 0
    # The key was not consumed: the same key still works for a valid submission.
    assert (
        service.process(run_invoice(MATCHING), "key-a").classification is C.NEW_INVOICE
    )


def test_dup_028_a_contract_submitted_in_the_invoice_slot_requires_verification() -> (
    None
):
    service, registry = new_service()
    contract = run_fixture("valid-contract-001")

    report = service.process(contract, "key-a")

    assert report.classification is C.VERIFICATION_REQUIRED
    assert "DOCUMENT_TYPE_MISMATCH" in {
        item.reason_code for item in report.input_findings
    }
    assert registry.record_count() == 0


# --- DUP-011 ------------------------------------------------------------------------


def test_dup_011_existing_record_is_not_overwritten_by_any_later_submission() -> None:
    service, registry = new_service()
    first = service.process(run_invoice(MATCHING), "key-a")
    original = record_for(first, registry)

    for index, fixture in enumerate(
        [
            CONFLICT_AMOUNT,
            CONFLICT_CURRENCY,
            CONFLICT_DATE,
            CONFLICT_REFERENCE,
            REISSUED,
            MATCHING_PDF,
            MATCHING,
        ]
    ):
        service.process(run_invoice(fixture), f"later-{index}")
        assert registry.record_count() == 1
        assert record_for(first, registry) == original

    assert original.facts.total_amount == Decimal("1250.00")
    assert original.content_sha256 == independent_sha256(MATCHING)
    assert original.registered_with_idempotency_key == "key-a"


def test_dup_011_registry_itself_rejects_an_overwrite() -> None:
    service, registry = new_service()
    first = service.process(run_invoice(MATCHING), "key-a")
    original = record_for(first, registry)

    same_identity = original.model_copy(
        update={"record_id": "other-record", "content_sha256": "f" * 64}
    )
    same_file = original.model_copy(
        update={
            "record_id": "another-record",
            "identity": BusinessIdentity.from_keys("some other vendor", "INV-1"),
        }
    )
    for attempt in (same_identity, same_file):
        with pytest.raises(RecordExistsError):
            with registry.transaction() as tx:
                tx.add_record(attempt)
        assert registry.record_count() == 1
        assert record_for(first, registry) == original


# --- DUP-012 ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("second_fixture", "classification"),
    [
        (MATCHING, C.EXACT_FILE_DUPLICATE),
        (REISSUED, C.BUSINESS_DUPLICATE),
        (CONFLICT_AMOUNT, C.CONFLICTING_DUPLICATE),
    ],
)
def test_dup_012_duplicate_evidence_is_traceable(
    second_fixture: str, classification: C
) -> None:
    service, registry = new_service()
    first = service.process(run_invoice(MATCHING), "key-a")
    second = service.process(run_invoice(second_fixture), "key-b")

    assert second.classification is classification
    assert second.execution_id and second.execution_id != first.execution_id
    assert second.policy_version == "dedup-policy-v1"
    assert second.idempotency_key == "key-b"
    assert second.document_id is not None
    assert second.content_sha256 == independent_sha256(second_fixture)
    assert second.request_fingerprint == independent_request_fingerprint(
        independent_sha256(second_fixture)
    )
    assert second.existing_record_id == first.registered_record_id
    assert second.existing_document_id == first.document_id
    assert second.verification_run_id
    assert second.registry_size_after == 1
    assert {item.field_name for item in second.evidence} == REQUIRED_EVIDENCE_FIELDS
    for item in second.evidence:
        assert item.document_id == second.document_id
        assert item.content_sha256 == second.content_sha256
        assert item.verification_run_id == second.verification_run_id
        assert item.verification_status == "VERIFIED"
        assert item.source_end_offset > item.source_start_offset
    stored = record_for(first, registry)
    assert stored.registered_by_execution_id == first.execution_id
    assert {item.field_name for item in stored.evidence} == REQUIRED_EVIDENCE_FIELDS


# --- DUP-013, DUP-014, DUP-015, DUP-016 ---------------------------------------------


def test_dup_013_same_key_and_same_request_replays_the_original_result(
    tmp_path: Path,
) -> None:
    service, registry = new_service()
    first = service.process(run_invoice(MATCHING), "idem-1")
    copy = tmp_path / "other-filename.txt"
    shutil.copyfile(REPO_ROOT / document_fixture(MATCHING)["source_path"], copy)

    replay = service.process(run_invoice(MATCHING, path=copy), "idem-1")

    assert replay.classification is C.NEW_INVOICE
    assert replay.idempotency_outcome is I.REPLAYED
    assert replay.original_execution_id == first.execution_id
    assert replay.execution_id != first.execution_id
    assert replay.registered_record_id == first.registered_record_id
    assert replay.registered is False  # this execution did not mutate the registry
    assert "IDEMPOTENT_REPLAY" in replay.reason_codes
    assert replay.request_fingerprint == first.request_fingerprint
    assert registry.record_count() == 1
    _no_approval(replay)


def test_dup_013_a_stored_duplicate_result_is_replayed_too() -> None:
    service, registry = new_service()
    service.process(run_invoice(MATCHING), "key-a")
    first = service.process(run_invoice(CONFLICT_AMOUNT), "key-conflict")
    replay = service.process(run_invoice(CONFLICT_AMOUNT), "key-conflict")

    assert first.classification is C.CONFLICTING_DUPLICATE
    assert replay.classification is C.CONFLICTING_DUPLICATE
    assert replay.idempotency_outcome is I.REPLAYED
    assert replay.conflicts == first.conflicts
    assert registry.record_count() == 1


@pytest.mark.parametrize(
    "other_fixture", [CONFLICT_AMOUNT, OTHER_VENDOR_SAME_ID, REISSUED]
)
def test_dup_014_same_key_with_a_different_request_is_an_idempotency_conflict(
    other_fixture: str,
) -> None:
    service, registry = new_service()
    first = service.process(run_invoice(MATCHING), "idem-1")

    conflict = service.process(run_invoice(other_fixture), "idem-1")

    assert conflict.classification is C.IDEMPOTENCY_CONFLICT
    assert conflict.idempotency_outcome is I.KEY_CONFLICT
    assert conflict.original_execution_id == first.execution_id
    assert conflict.reason_codes == ("IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST",)
    assert conflict.registered is False
    assert conflict.existing_record_id is None
    assert conflict.registry_size_after == 1
    assert (
        registry.record_count() == 1
    )  # the new request was neither classified nor registered
    assert conflict.human_review_required is True
    # The original result is unchanged and still replayable.
    replay = service.process(run_invoice(MATCHING), "idem-1")
    assert replay.idempotency_outcome is I.REPLAYED
    assert replay.registered_record_id == first.registered_record_id
    _no_approval(conflict)


def test_dup_015_different_key_with_the_same_business_identity_runs_duplicate_detection() -> (
    None
):
    service, registry = new_service()
    service.process(run_invoice(MATCHING), "idem-1")

    equivalent = service.process(run_invoice(REISSUED), "idem-2")
    conflicting = service.process(run_invoice(CONFLICT_AMOUNT), "idem-3")

    assert equivalent.classification is C.BUSINESS_DUPLICATE
    assert equivalent.idempotency_outcome is I.FIRST_EXECUTION
    assert conflicting.classification is C.CONFLICTING_DUPLICATE
    assert registry.record_count() == 1


def test_dup_015_different_key_with_a_different_identity_is_a_new_candidate() -> None:
    service, registry = new_service()
    service.process(run_invoice(MATCHING), "idem-1")
    second = service.process(run_invoice(SAME_VENDOR_OTHER_ID), "idem-2")

    assert second.classification is C.NEW_INVOICE
    assert registry.record_count() == 2


def test_dup_016_replay_does_not_increase_or_mutate_the_registry() -> None:
    service, registry = new_service()
    first = service.process(run_invoice(MATCHING), "idem-1")
    record = record_for(first, registry)

    for _ in range(25):
        replay = service.process(run_invoice(MATCHING), "idem-1")
        assert replay.idempotency_outcome is I.REPLAYED
        assert replay.registry_size_after == 1
        assert replay.registered is False

    assert registry.record_count() == 1
    assert record_for(first, registry) == record


# --- DUP-017 ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "operation",
    [
        "begin",
        "get_execution",
        "find_record_by_content_hash",
        "find_record_by_identity",
        "add_record",
        "record_count",
        "store_execution",
        "commit",
    ],
)
def test_dup_017_registry_failure_is_explicit_leaves_no_partial_state_and_allows_retry(
    operation: str,
) -> None:
    registry = HookedRegistry(failing_on(operation))
    service = DeduplicationService(registry)

    report = service.process(run_invoice(MATCHING), "key-a")

    assert report.classification is C.DEDUPLICATION_FAILED
    assert report.idempotency_outcome is I.NOT_RECORDED
    assert report.registered is False
    assert report.registry_size_after is None
    assert report.reason_codes == ("REGISTRY_FAILURE", "RegistryError")
    assert report.may_continue_workflow is False
    assert report.human_review_required is True
    _no_approval(report)

    registry.hook = lambda name: None  # the registry recovers
    assert (
        registry.record_count() == 0
    )  # nothing was registered, even for failures after add_record
    retry = service.process(run_invoice(MATCHING), "key-a")  # the key was not consumed
    assert retry.classification is C.NEW_INVOICE
    assert retry.idempotency_outcome is I.FIRST_EXECUTION
    assert registry.record_count() == 1


def test_dup_017_unknown_errors_are_not_mapped_to_success_and_release_the_lock() -> (
    None
):
    registry = HookedRegistry(failing_on("add_record", RuntimeError("storage bug")))
    service = DeduplicationService(registry)

    with pytest.raises(RuntimeError, match="storage bug"):
        service.process(run_invoice(MATCHING), "key-a")

    registry.hook = lambda name: None
    assert registry.record_count() == 0
    assert (
        service.process(run_invoice(MATCHING), "key-a").classification is C.NEW_INVOICE
    )


# --- DUP-018 ------------------------------------------------------------------------


def _run_concurrently(jobs: list) -> list:
    barrier = threading.Barrier(len(jobs))
    results: list = [None] * len(jobs)
    errors: list[BaseException] = []

    def worker(index: int) -> None:
        try:
            barrier.wait(timeout=10)
            results[index] = jobs[index]()
        except BaseException as error:  # noqa: BLE001 - recorded and re-raised by the test
            errors.append(error)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(len(jobs))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not errors, errors
    assert all(not thread.is_alive() for thread in threads)
    return results


def _slow(operation: str) -> None:
    if operation in (
        "find_record_by_content_hash",
        "find_record_by_identity",
        "get_execution",
    ):
        time.sleep(0.003)  # widens any check-then-register race window


def test_dup_018_concurrent_submissions_of_one_invoice_register_exactly_one_record() -> (
    None
):
    registry = HookedRegistry(_slow)
    service = DeduplicationService(registry)
    result = run_invoice(MATCHING)

    reports = _run_concurrently(
        [lambda i=i: service.process(result, f"concurrent-{i}") for i in range(16)]
    )

    kinds = [report.classification for report in reports]
    assert kinds.count(C.NEW_INVOICE) == 1
    assert kinds.count(C.EXACT_FILE_DUPLICATE) == 15
    assert registry.record_count() == 1
    assert sum(report.registered for report in reports) == 1


def test_dup_018_concurrent_submissions_with_one_key_execute_once_and_replay_the_rest() -> (
    None
):
    registry = HookedRegistry(_slow)
    service = DeduplicationService(registry)
    result = run_invoice(MATCHING)

    reports = _run_concurrently(
        [lambda: service.process(result, "same-key") for _ in range(16)]
    )

    outcomes = [report.idempotency_outcome for report in reports]
    assert outcomes.count(I.FIRST_EXECUTION) == 1
    assert outcomes.count(I.REPLAYED) == 15
    assert len({report.registered_record_id for report in reports}) == 1
    assert registry.record_count() == 1


def test_dup_018_concurrent_equivalent_files_register_one_record() -> None:
    registry = HookedRegistry(_slow)
    service = DeduplicationService(registry)
    results = [run_invoice(MATCHING), run_invoice(REISSUED), run_invoice(MATCHING_PDF)]

    reports = _run_concurrently(
        [lambda i=i: service.process(results[i % 3], f"k-{i}") for i in range(12)]
    )

    kinds = [report.classification for report in reports]
    assert kinds.count(C.NEW_INVOICE) == 1
    assert set(kinds) <= {C.NEW_INVOICE, C.EXACT_FILE_DUPLICATE, C.BUSINESS_DUPLICATE}
    assert registry.record_count() == 1


# --- DUP-019 ------------------------------------------------------------------------


def test_dup_019_results_do_not_depend_on_the_provider() -> None:
    scripted_service, scripted_registry = new_service()
    built_in_service, built_in_registry = new_service()
    built_in = FoundationPipeline(MockExtractionProvider("success_invoice")).run(
        REPO_ROOT / "samples/invoices/matching-invoice-001.txt",
        kind=DocumentKind.INVOICE,
    )

    scripted = scripted_service.process(run_invoice(MATCHING), "key-a")
    other = built_in_service.process(built_in, "key-a")

    assert scripted.classification is C.NEW_INVOICE
    assert report_signature(other) == report_signature(scripted)
    assert scripted_registry.record_count() == built_in_registry.record_count() == 1
    assert "mock" not in other.model_dump_json().lower().replace("mock_generated", "")


def test_dup_019_a_second_provider_identity_still_deduplicates_the_same_file() -> None:
    class OtherVendorProvider:
        name = "another-vendor"
        mode = "mock"
        model = "another-model-v9"

        def __init__(self) -> None:
            fixture = document_fixture(MATCHING)
            self._inner = ScriptedMockProvider(
                build_mock_payload(DocumentKind.INVOICE, fixture["fields"])
            )

        def generate(self, request: ProviderRequest) -> ProviderResponse:
            return dataclasses.replace(
                self._inner.generate(request), provider_name=self.name, model=self.model
            )

    service, registry = new_service()
    first = service.process(run_invoice(MATCHING), "key-a")
    second = service.process(
        run_invoice(MATCHING, provider=OtherVendorProvider()), "key-b"
    )

    assert first.classification is C.NEW_INVOICE
    assert second.classification is C.EXACT_FILE_DUPLICATE
    assert "another-vendor" not in second.model_dump_json()
    assert registry.record_count() == 1


# --- DUP-020 ------------------------------------------------------------------------


def test_dup_020_no_report_class_approves_or_pays() -> None:
    service, registry = new_service()
    reports = [
        service.process(run_invoice(MATCHING), "k1"),  # NEW_INVOICE
        service.process(run_invoice(MATCHING), "k2"),  # EXACT_FILE_DUPLICATE
        service.process(run_invoice(REISSUED), "k3"),  # BUSINESS_DUPLICATE
        service.process(run_invoice(CONFLICT_AMOUNT), "k4"),  # CONFLICTING_DUPLICATE
        service.process(run_invoice(MISSING_INVOICE_ID), "k5"),  # VERIFICATION_REQUIRED
        service.process(
            run_invoice(OTHER_VENDOR_SAME_ID), "k1"
        ),  # IDEMPOTENCY_CONFLICT
        service.process(run_invoice(MATCHING), "k1"),  # replay
        DeduplicationService(
            HookedRegistry(failing_on("begin"))
        ).process(  # DEDUPLICATION_FAILED
            run_invoice(MATCHING), "k6"
        ),
    ]

    assert {report.classification for report in reports} == set(C)
    for report in reports:
        _no_approval(report)
        dumped = report.model_dump()
        assert dumped["financial_approval"] is False
        assert dumped["payment_action"] is False
        fields = {
            name: getattr(report, name) for name in DeduplicationReport.model_fields
        }
        DeduplicationReport(**fields)  # control: the unmodified fields are valid
        with pytest.raises(ValidationError):
            DeduplicationReport(**{**fields, "financial_approval": True})
        with pytest.raises(ValidationError):
            DeduplicationReport(**{**fields, "payment_action": True})
        with pytest.raises((ValidationError, TypeError)):
            report.financial_approval = True  # type: ignore[misc]
    assert registry.record_count() == 1  # only the first invoice was registered


def test_dup_020_an_invoice_with_a_business_exception_is_only_seen_not_approved() -> (
    None
):
    contract, invoice = verified_pair("amount-discrepancy-invoice-001")
    business = BusinessValidationService().validate(contract, invoice)
    assert business.outcome is BusinessOutcome.BUSINESS_EXCEPTION

    service, registry = new_service()
    report = service.process(invoice, "key-a")

    assert (
        report.classification is C.NEW_INVOICE
    )  # registration means "seen", not "accepted"
    assert report.financial_approval is False and business.financial_approval is False
    assert report.payment_action is False and business.payment_action is False
    assert service.process(invoice, "key-b").classification is C.EXACT_FILE_DUPLICATE
    assert registry.record_count() == 1


# --- DUP-021 ------------------------------------------------------------------------


def test_dup_021_an_identical_registered_file_is_never_a_new_invoice(
    tmp_path: Path,
) -> None:
    service, registry = new_service()
    service.process(run_invoice(MATCHING), "key-a")
    copy = tmp_path / "invoice-final-FINAL-v2.txt"
    shutil.copyfile(REPO_ROOT / document_fixture(MATCHING)["source_path"], copy)

    report = service.process(run_invoice(MATCHING, path=copy), "key-b")

    # Both the content hash and the business identity match. Exact file identity wins.
    assert report.classification is C.EXACT_FILE_DUPLICATE
    assert report.classification is not C.NEW_INVOICE
    assert report.classification is not C.BUSINESS_DUPLICATE
    assert registry.record_count() == 1


def test_dup_021_an_identical_file_under_a_different_verified_identity_is_a_conflict() -> (
    None
):
    source_service, source_registry = new_service()
    first = source_service.process(run_invoice(MATCHING), "key-a")
    genuine = record_for(first, source_registry)

    registry = InMemoryRegistry()
    seeded = genuine.model_copy(
        update={
            "identity": BusinessIdentity.from_keys("seeded other vendor", "INV-SEEDED")
        }
    )
    with registry.transaction() as tx:
        tx.add_record(seeded)
    service = DeduplicationService(registry)

    report = service.process(run_invoice(MATCHING), "key-b")

    assert report.classification is C.CONFLICTING_DUPLICATE
    assert "IDENTICAL_FILE_DIFFERENT_VERIFIED_IDENTITY" in report.reason_codes
    assert report.existing_record_id == seeded.record_id
    assert registry.record_count() == 1


# --- DUP-022 ------------------------------------------------------------------------


def test_dup_022_case_variant_vendor_is_the_same_business_identity() -> None:
    service, registry = new_service()
    first = service.process(run_invoice(MATCHING), "key-a")
    second = service.process(run_invoice(CASE_VARIANT_VENDOR), "key-b")

    assert second.classification is C.BUSINESS_DUPLICATE
    assert second.business_identity == first.business_identity
    assert second.candidate_facts is not None
    assert (
        second.candidate_facts.vendor_name == "NORTHWIND DEMO SUPPLIES LLC"
    )  # original spelling kept
    assert registry.record_count() == 1


def test_dup_022_comma_variant_vendor_is_not_fuzzy_matched() -> None:
    service, registry = new_service()
    service.process(run_invoice(MATCHING), "key-a")
    second = service.process(run_invoice(COMMA_VENDOR), "key-b")

    assert second.classification is C.NEW_INVOICE
    assert second.business_identity is not None
    assert second.business_identity.vendor_key == "northwind demo supplies, llc"
    assert registry.record_count() == 2


# --- DUP-024 and DUP-025 (service level) --------------------------------------------


@pytest.mark.parametrize(
    "bad_key",
    [
        "",
        " ",
        "a b",
        "a" * 129,
        "ключ",
        "key\n",
        " key",
        "key ",
        "k/ey",
        "k?y",
        None,
        123,
        b"key",
    ],
)
def test_dup_024_invalid_idempotency_keys_are_rejected_before_any_registry_access(
    bad_key: object,
) -> None:
    calls: list[str] = []
    registry = HookedRegistry(calls.append)
    service = DeduplicationService(registry)
    result = run_invoice(MATCHING)

    with pytest.raises(InvalidIdempotencyKeyError):
        service.process(result, bad_key)  # type: ignore[arg-type]

    assert calls == []


@pytest.mark.parametrize("good_key", ["a", "A-b_c.d:e", "x" * 128, "0123456789"])
def test_dup_024_documented_valid_keys_are_accepted(good_key: str) -> None:
    service, _ = new_service()
    assert (
        service.process(run_invoice(MATCHING), good_key).classification is C.NEW_INVOICE
    )


def test_dup_025_a_verification_failure_does_not_consume_the_key() -> None:
    service, registry = new_service()
    wrong = service.process(
        run_invoice(MATCHING, {"value_overrides": {"invoice_id": "INV-9999"}}),
        "retry-key",
    )
    assert wrong.classification is C.VERIFICATION_REQUIRED
    assert wrong.idempotency_outcome is I.NOT_RECORDED

    corrected = service.process(run_invoice(MATCHING), "retry-key")
    assert corrected.classification is C.NEW_INVOICE
    assert corrected.idempotency_outcome is I.FIRST_EXECUTION
    assert registry.record_count() == 1


def test_dup_025_a_non_terminal_result_does_not_block_a_different_request_on_the_same_key() -> (
    None
):
    service, registry = new_service()
    service.process(
        run_invoice(MISSING_INVOICE_ID), "shared-key"
    )  # VERIFICATION_REQUIRED, not stored

    other = service.process(run_invoice(MATCHING), "shared-key")

    assert other.classification is C.NEW_INVOICE
    assert other.idempotency_outcome is I.FIRST_EXECUTION
    assert registry.record_count() == 1


def test_dup_025_an_idempotency_conflict_is_not_stored_and_leaves_the_original_in_place() -> (
    None
):
    service, registry = new_service()
    first = service.process(run_invoice(MATCHING), "k")
    for _ in range(3):
        assert (
            service.process(run_invoice(CONFLICT_AMOUNT), "k").classification
            is C.IDEMPOTENCY_CONFLICT
        )
    replay = service.process(run_invoice(MATCHING), "k")
    assert replay.idempotency_outcome is I.REPLAYED
    assert replay.original_execution_id == first.execution_id
    assert registry.record_count() == 1


# --- DUP-017 / DUP-025 combined: registry failure mid-idempotency ------------------


def test_dup_017_failure_after_a_successful_first_execution_does_not_corrupt_the_replay() -> (
    None
):
    registry = HookedRegistry()
    service = DeduplicationService(registry)
    first = service.process(run_invoice(MATCHING), "key-a")

    registry.hook = failing_on("get_execution")
    failed = service.process(run_invoice(MATCHING), "key-a")
    assert failed.classification is C.DEDUPLICATION_FAILED

    registry.hook = lambda name: None
    replay = service.process(run_invoice(MATCHING), "key-a")
    assert replay.idempotency_outcome is I.REPLAYED
    assert replay.original_execution_id == first.execution_id
    assert registry.record_count() == 1


def test_registry_failure_raised_as_registry_error_is_a_registry_error() -> None:
    assert issubclass(RecordExistsError, RegistryError)


# --- DUP-029 ------------------------------------------------------------------------


def _load_demo():
    import importlib.util

    path = REPO_ROOT / "scripts" / "offline_deduplication_demo.py"
    spec = importlib.util.spec_from_file_location("dedup_demo_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = (
        module  # dataclasses resolve string annotations through sys.modules
    )
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[spec.name]
        raise
    return module


def test_dup_029_demo_is_offline_labeled_simulated_and_shows_registry_size_after_each_step(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _load_demo().main() == 0
    out = capsys.readouterr().out

    assert "SIMULATED" in out and "not Gemini output" in out
    assert "in memory only" in out
    assert out.count("REGISTRY SIZE AFTER:") == 8
    for classification in (
        "NEW_INVOICE",
        "EXACT_FILE_DUPLICATE",
        "BUSINESS_DUPLICATE",
        "CONFLICTING_DUPLICATE",
        "IDEMPOTENCY_CONFLICT",
    ):
        assert f"classification:      {classification}" in out
    assert "idempotency outcome: REPLAYED" in out
    assert (
        "conflict:            total_amount: existing=1250.00 candidate=1300.00" in out
    )
    assert out.count("financial_approval=False payment_action=False") == 8
    assert "All steps matched the independently written expectations: yes" in out
