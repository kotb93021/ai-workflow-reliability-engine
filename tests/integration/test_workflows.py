"""Workflow orchestration and exception routing tests (WF-001 to WF-039).

Every test runs the real ingestion, extraction orchestration, semantic verification,
business validation, deduplication, and workflow routing. Only the provider boundary
and explicitly injected fault boundaries are replaced. Expected values are literals
in this file or come from the JSON fixtures, never from the workflow code.
"""

from __future__ import annotations

import ast
import dataclasses
import hashlib
import threading
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.business_helpers import document_fixture
from tests.dedup_helpers import HookedRegistry, failing_on, stored_record
from tests.workflow_helpers import (
    CONFLICT_AMOUNT,
    CONTRACT,
    CURRENCY_MISMATCH,
    MATCHING,
    MATCHING_PDF,
    MISSING_REQUIRED,
    OTHER_INVOICE,
    OVERBILLED,
    REFERENCE_MISMATCH,
    REISSUED,
    REPO_ROOT,
    UNDERBILLED,
    UNVERIFIED_CONTRACT,
    VENDOR_MISMATCH,
    FaultyLedger,
    build_harness,
    source_path,
    stage_status,
)

from awre.business import DEFAULT_POLICY, BusinessValidationService
from awre.deduplication import (
    DEFAULT_DEDUP_POLICY,
    DeduplicationService,
    InvalidIdempotencyKeyError,
)
from awre.extraction.errors import (
    AuthenticationError,
    ConfigurationError,
    PermissionDeniedError,
    RateLimitError,
    RefusedOrBlockedError,
    ServiceUnavailableError,
    TimeoutError_,
)
from awre.extraction.providers.scripted import (
    ScriptedByKindProvider,
    ScriptedMockProvider,
    build_mock_payload,
)
from awre.pipeline.service import FoundationPipeline
from awre.schemas.document import DocumentKind
from awre.workflows import (
    ExceptionCategory,
    RoutingOutcome,
    WorkflowIdempotencyOutcome,
    WorkflowPolicy,
    WorkflowService,
    WorkflowStage,
    WorkflowState,
)

R = RoutingOutcome
BAD_TOTAL = {"value_overrides": {"total_amount": "9999.00"}}
BAD_CONTRACT_TOTAL = {"value_overrides": {"total_value": "9999.00"}}
FABRICATED_QUOTE = {
    "quote_overrides": {"total_amount": "Total Amount: 4242.00 (fabricated)"}
}

# Literal expectation: the state each stage reaches when it completes.
STATE_AFTER = {
    "INGESTION": "INGESTION_COMPLETED",
    "EXTRACTION": "EXTRACTION_COMPLETED",
    "SOURCE_VERIFICATION": "SOURCE_VERIFICATION_COMPLETED",
    "BUSINESS_VALIDATION": "BUSINESS_VALIDATION_COMPLETED",
    "DEDUPLICATION": "DEDUPLICATION_COMPLETED",
    "ROUTING": "ROUTED",
}


def sha256_of(fixture_id: str) -> str:
    return hashlib.sha256(source_path(fixture_id).read_bytes()).hexdigest()


def assert_no_approval(result) -> None:  # noqa: ANN001
    assert result.financial_approval is False
    assert result.payment_action is False
    for report in (result.business_report, result.deduplication_report):
        if report is not None:
            assert report.financial_approval is False
            assert report.payment_action is False
    assert '"financial_approval":true' not in result.model_dump_json().replace(" ", "")
    assert '"payment_action":true' not in result.model_dump_json().replace(" ", "")


def state_never_reached(result, state: str) -> bool:  # noqa: ANN001
    return all(event.next_state.value != state for event in result.events)


# ---------------------------------------------------------------- WF-001 to WF-006


def test_wf_001_fully_valid_invoice_is_ready_for_human_review() -> None:
    h = build_harness()
    result = h.run()

    assert result.routing_outcome is R.READY_FOR_HUMAN_REVIEW
    assert result.final_state is WorkflowState.ROUTED
    assert result.exception is None
    assert result.retry_eligible is False
    assert result.requires_intervention is False
    assert result.idempotency_outcome is WorkflowIdempotencyOutcome.FIRST_EXECUTION
    assert result.reason_codes == ("BUSINESS_RULES_PASSED", "NEW_BUSINESS_IDENTITY")
    assert result.business_report is not None
    assert result.business_report.outcome.value == "BUSINESS_RULES_PASSED"
    assert result.deduplication_report is not None
    assert result.deduplication_report.classification.value == "NEW_INVOICE"
    assert result.invoice_registered_by_this_execution is True
    assert h.registry_size() == 1
    assert h.ledger.entry_count() == 1
    assert h.ledger.review_item_count() == 1
    assert result.review_item_created is True
    assert h.ledger.review_items()[0].review_item_id == result.review_item_id
    for stage, subject in (
        ("INGESTION", "contract"),
        ("INGESTION", "invoice"),
        ("EXTRACTION", "contract"),
        ("EXTRACTION", "invoice"),
        ("SOURCE_VERIFICATION", "contract"),
        ("SOURCE_VERIFICATION", "invoice"),
        ("BUSINESS_VALIDATION", None),
        ("DEDUPLICATION", None),
        ("ROUTING", None),
    ):
        assert stage_status(result, stage, subject) == "COMPLETED"
    assert_no_approval(result)


@pytest.mark.parametrize(
    ("test_id", "invoice", "rule_id", "reason", "discrepancy"),
    [
        ("WF-002", OVERBILLED, "RULE-004", "AMOUNT_OVERBILLED", Decimal("0.01")),
        ("WF-003", UNDERBILLED, "RULE-004", "AMOUNT_UNDERBILLED", Decimal("-150.00")),
        ("WF-004", CURRENCY_MISMATCH, "RULE-003", "CURRENCY_MISMATCH", None),
        ("WF-005", VENDOR_MISMATCH, "RULE-002", "VENDOR_MISMATCH", None),
        ("WF-006", REFERENCE_MISMATCH, "RULE-001", "CONTRACT_REFERENCE_MISMATCH", None),
    ],
)
def test_wf_002_to_006_genuine_business_discrepancies_are_business_exceptions(
    test_id: str, invoice: str, rule_id: str, reason: str, discrepancy: Decimal | None
) -> None:
    h = build_harness()
    result = h.run(invoice=invoice)

    assert result.routing_outcome is R.BUSINESS_EXCEPTION, test_id
    assert result.exception is not None
    assert result.exception.category is ExceptionCategory.BUSINESS_RULE_VIOLATION
    assert result.retry_eligible is False
    assert f"{rule_id}:{reason}" in result.reason_codes
    # The actual business report is preserved, not summarized.
    report = result.business_report
    assert report is not None
    assert report.outcome.value == "BUSINESS_EXCEPTION"
    assert report.rule(rule_id).status.value == "FAIL"
    assert report.rule(rule_id).reason_code == reason
    assert report.rule(rule_id).monetary_discrepancy == discrepancy
    # A verified invoice is registered as seen (demonstration policy). That is not acceptance.
    assert h.registry_size() == 1
    assert result.invoice_registered_by_this_execution is True
    assert h.ledger.review_item_count() == 1
    item = h.ledger.review_items()[0]
    assert item.routing_outcome is R.BUSINESS_EXCEPTION
    assert any(finding.rule_id == rule_id for finding in item.business_findings)
    assert_no_approval(result)


def test_wf_004_currency_mismatch_blocks_the_amount_rule() -> None:
    result = build_harness().run(invoice=CURRENCY_MISMATCH)
    assert result.business_report is not None
    assert result.business_report.rule("RULE-004").status.value == "BLOCKED"
    assert result.business_report.rule("RULE-004").monetary_discrepancy is None


# ---------------------------------------------------------------- WF-007 to WF-010


@pytest.mark.parametrize(
    ("kwargs", "bad_role"),
    [
        ({"invoice_ai": BAD_TOTAL}, "invoice"),
        ({"contract_ai": BAD_CONTRACT_TOTAL}, "contract"),
    ],
)
def test_wf_007_incorrect_ai_extraction_blocks_downstream_business_processing(
    kwargs: dict, bad_role: str
) -> None:
    h = build_harness()
    result = h.run(**kwargs)

    assert result.routing_outcome is R.SOURCE_VERIFICATION_REQUIRED
    assert result.exception is not None
    assert (
        result.exception.category
        is ExceptionCategory.UNSUPPORTED_OR_CONTRADICTED_EXTRACTION
    )
    assert f"{bad_role}:EVIDENCE_CONTRADICTED" in result.reason_codes
    assert result.business_report is not None
    assert result.business_report.outcome.value == "SOURCE_VERIFICATION_REQUIRED"
    # Business rules were not evaluated on the unsupported value.
    assert all(
        rule.status.value == "BLOCKED" for rule in result.business_report.rule_results
    )
    assert all(
        "9999.00" not in (rule.observed_value or "")
        for rule in result.business_report.rule_results
    )
    assert stage_status(result, "BUSINESS_VALIDATION") == "BLOCKED"
    assert stage_status(result, "DEDUPLICATION") == "SKIPPED"
    assert result.deduplication_report is None
    assert h.registry_size() == 0
    assert result.invoice_registered_by_this_execution is False
    # The case still goes to a person.
    assert h.ledger.review_item_count() == 1
    assert h.ledger.review_items()[0].input_findings
    assert_no_approval(result)


def test_wf_008_fabricated_evidence_blocks_processing() -> None:
    h = build_harness()
    result = h.run(invoice_ai=FABRICATED_QUOTE)

    assert result.routing_outcome is R.SOURCE_VERIFICATION_REQUIRED
    assert result.exception is not None
    assert (
        result.exception.category
        is ExceptionCategory.UNSUPPORTED_OR_CONTRADICTED_EXTRACTION
    )
    assert "invoice:FIELD_NOT_VERIFIED" in result.reason_codes
    assert result.deduplication_report is None
    assert h.registry_size() == 0


def test_wf_009_missing_required_information_requires_source_verification() -> None:
    h = build_harness()
    result = h.run(invoice=MISSING_REQUIRED)

    assert result.routing_outcome is R.SOURCE_VERIFICATION_REQUIRED
    assert result.exception is not None
    assert result.exception.category is ExceptionCategory.MISSING_INFORMATION
    assert "invoice:REQUIRED_FIELD_MISSING" in result.reason_codes
    assert stage_status(result, "EXTRACTION", "invoice") == "COMPLETED_WITH_EXCEPTION"
    assert h.registry_size() == 0
    assert result.deduplication_report is None


def test_wf_010_ambiguous_source_evidence_requires_source_verification() -> None:
    h = build_harness()
    result = h.run(contract=UNVERIFIED_CONTRACT)

    assert result.routing_outcome is R.SOURCE_VERIFICATION_REQUIRED
    assert result.exception is not None
    assert result.exception.category is ExceptionCategory.AMBIGUOUS_EVIDENCE
    assert "contract:EVIDENCE_AMBIGUOUS" in result.reason_codes
    assert h.registry_size() == 0


# ---------------------------------------------------------------- WF-011, WF-012


def _write(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


@pytest.mark.parametrize("role", ["contract", "invoice"])
@pytest.mark.parametrize(
    ("make_path", "code"),
    [
        (
            lambda tmp: REPO_ROOT / "samples" / "pdf" / "malformed-001.pdf",
            "MALFORMED_PDF",
        ),
        (
            lambda tmp: REPO_ROOT / "samples" / "pdf" / "encrypted-001.pdf",
            "ENCRYPTED_PDF",
        ),
        (lambda tmp: _write(tmp, "empty.txt", b""), "EMPTY_FILE"),
        (lambda tmp: _write(tmp, "notes.docx", b"not supported"), "UNSUPPORTED_FORMAT"),
        (lambda tmp: tmp / "does-not-exist.txt", "MISSING_FILE"),
    ],
)
def test_wf_011_012_invalid_documents_block_registration(
    tmp_path: Path,
    role: str,
    make_path,
    code: str,  # noqa: ANN001
) -> None:
    h = build_harness()
    bad = make_path(tmp_path)
    kwargs = {f"{role}_path": bad}
    result = h.run(**kwargs)

    assert result.routing_outcome is R.PROCESSING_FAILED
    assert result.exception is not None
    assert (
        result.exception.category is ExceptionCategory.INVALID_OR_UNSUPPORTED_DOCUMENT
    )
    assert result.exception.subject.value == role
    assert result.retry_eligible is False
    assert result.requires_intervention is True
    assert f"{role.upper()}_{code}" in result.reason_codes
    assert stage_status(result, "INGESTION", role) == "FAILED"
    other = "invoice" if role == "contract" else "contract"
    assert stage_status(result, "INGESTION", other) == "COMPLETED"
    for stage in ("EXTRACTION", "SOURCE_VERIFICATION"):
        assert stage_status(result, stage, role) == "SKIPPED"
    assert stage_status(result, "BUSINESS_VALIDATION") == "SKIPPED"
    assert stage_status(result, "DEDUPLICATION") == "SKIPPED"
    # No provider call, nothing registered, nothing stored, no fingerprint.
    assert h.provider.call_count == 0
    assert h.registry_size() == 0
    assert h.ledger.entry_count() == 0
    assert h.ledger.review_item_count() == 0
    assert result.request_fingerprint is None
    assert result.idempotency_outcome is WorkflowIdempotencyOutcome.NOT_RECORDED


def test_wf_011_both_documents_invalid_reports_both_failures(tmp_path: Path) -> None:
    h = build_harness()
    result = h.run(
        contract_path=_write(tmp_path, "empty.txt", b""),
        invoice_path=tmp_path / "missing.txt",
    )
    assert result.routing_outcome is R.PROCESSING_FAILED
    assert "CONTRACT_EMPTY_FILE" in result.reason_codes
    assert "INVOICE_MISSING_FILE" in result.reason_codes
    assert stage_status(result, "INGESTION", "contract") == "FAILED"
    assert stage_status(result, "INGESTION", "invoice") == "FAILED"


# ---------------------------------------------------------------- WF-013 to WF-016


@pytest.mark.parametrize("role", ["contract", "invoice"])
@pytest.mark.parametrize(
    ("error", "category", "provider_code"),
    [
        (
            TimeoutError_("provider timed out"),
            ExceptionCategory.PROVIDER_TIMEOUT,
            "TIMEOUT",
        ),
        (
            RateLimitError("provider rate limited"),
            ExceptionCategory.PROVIDER_RATE_LIMIT,
            "RATE_LIMIT",
        ),
        (
            ServiceUnavailableError("provider unavailable"),
            ExceptionCategory.PROVIDER_UNAVAILABLE,
            "SERVICE_UNAVAILABLE",
        ),
    ],
)
def test_wf_013_014_transient_provider_failures_are_retryable(
    role: str, error: Exception, category: ExceptionCategory, provider_code: str
) -> None:
    h = build_harness()
    result = h.run(**{f"{role}_error": error})

    assert result.routing_outcome is R.RETRYABLE_FAILURE
    assert result.retry_eligible is True
    assert result.requires_intervention is False
    assert result.exception is not None
    assert result.exception.category is category
    assert result.exception.retryable is True
    assert result.exception.subject.value == role
    assert f"{role.upper()}_{category.value}" in result.reason_codes
    assert stage_status(result, "EXTRACTION", role) == "FAILED"
    assert stage_status(result, "SOURCE_VERIFICATION", role) == "SKIPPED"
    assert stage_status(result, "BUSINESS_VALIDATION") == "SKIPPED"
    assert stage_status(result, "DEDUPLICATION") == "SKIPPED"
    assert result.business_report is None
    assert h.registry_size() == 0
    assert h.ledger.entry_count() == 0
    assert h.ledger.review_item_count() == 0
    assert result.idempotency_outcome is WorkflowIdempotencyOutcome.NOT_RECORDED


@pytest.mark.parametrize(
    ("error", "category"),
    [
        (
            AuthenticationError("provider authentication failed"),
            ExceptionCategory.PROVIDER_AUTHENTICATION,
        ),
        (
            PermissionDeniedError("provider permission denied"),
            ExceptionCategory.PROVIDER_AUTHENTICATION,
        ),
        (
            ConfigurationError("provider misconfigured"),
            ExceptionCategory.PROVIDER_CONFIGURATION,
        ),
    ],
)
def test_wf_015_authentication_and_configuration_failures_need_intervention(
    error: Exception, category: ExceptionCategory
) -> None:
    h = build_harness()
    result = h.run(contract_error=error)

    assert result.routing_outcome is R.PROCESSING_FAILED
    assert result.retry_eligible is False
    assert result.requires_intervention is True
    assert result.exception is not None
    assert result.exception.category is category
    assert h.registry_size() == 0
    assert h.ledger.entry_count() == 0


def test_wf_015_provider_messages_and_secrets_never_reach_the_result() -> None:
    sentinel = "SECRET-SENTINEL-9f3b2c"
    h = build_harness()
    result = h.run(contract_error=AuthenticationError(f"key {sentinel} rejected"))

    assert sentinel not in result.model_dump_json()
    assert result.routing_outcome is R.PROCESSING_FAILED


def test_wf_016_malformed_provider_response_is_not_retried_and_not_a_success() -> None:
    h = build_harness()
    result = h.run(invoice_raw="this is not json {")

    assert result.routing_outcome is R.PROCESSING_FAILED
    assert result.exception is not None
    assert result.exception.category is ExceptionCategory.INVALID_PROVIDER_RESPONSE
    assert result.retry_eligible is False
    assert result.requires_intervention is True
    assert stage_status(result, "EXTRACTION", "invoice") == "FAILED"
    assert h.registry_size() == 0
    assert h.ledger.review_item_count() == 0


def test_wf_016_refused_response_and_unknown_provider_failure_fail_closed() -> None:
    h = build_harness()
    refused = h.run(invoice_error=RefusedOrBlockedError("blocked"), key="refused")
    assert refused.routing_outcome is R.PROCESSING_FAILED
    assert refused.exception is not None
    assert refused.exception.category is ExceptionCategory.INVALID_PROVIDER_RESPONSE

    unknown = h.run(
        invoice_error=ValueError("unexpected provider crash"), key="unknown"
    )
    assert unknown.routing_outcome is R.PROCESSING_FAILED
    assert unknown.exception is not None
    assert unknown.exception.category is ExceptionCategory.REGISTRY_OR_INTERNAL_FAILURE
    assert unknown.retry_eligible is False
    assert h.registry_size() == 0


def test_wf_013_both_providers_failing_with_mixed_retryability_is_not_retryable() -> (
    None
):
    h = build_harness()
    result = h.run(
        contract_error=TimeoutError_("t"), invoice_error=AuthenticationError("a")
    )

    assert result.routing_outcome is R.PROCESSING_FAILED
    assert result.retry_eligible is False
    assert result.exception is not None
    assert result.exception.category is ExceptionCategory.PROVIDER_AUTHENTICATION
    assert "CONTRACT_PROVIDER_TIMEOUT" in result.reason_codes
    assert "INVOICE_PROVIDER_AUTHENTICATION" in result.reason_codes


# ---------------------------------------------------------------- WF-017 to WF-020


def test_wf_017_exact_file_duplicate_is_blocked_without_a_second_record_or_review_item() -> (
    None
):
    h = build_harness()
    first = h.run(key="submission-1")
    second = h.run(key="submission-2")

    assert first.routing_outcome is R.READY_FOR_HUMAN_REVIEW
    assert second.routing_outcome is R.DUPLICATE_BLOCKED
    assert second.exception is not None
    assert second.exception.category is ExceptionCategory.DUPLICATE_INVOICE
    assert second.deduplication_report.classification.value == "EXACT_FILE_DUPLICATE"
    assert "IDENTICAL_CONTENT_HASH" in second.reason_codes
    assert (
        second.deduplication_report.existing_record_id
        == first.deduplication_report.registered_record_id
    )
    assert h.registry_size() == 1
    assert h.ledger.review_item_count() == 1
    assert second.review_item_id is None
    assert second.review_item_created is False
    assert second.retry_eligible is False


@pytest.mark.parametrize("duplicate", [REISSUED, MATCHING_PDF])
def test_wf_018_business_level_duplicate_is_blocked(duplicate: str) -> None:
    h = build_harness()
    h.run(key="submission-1")
    second = h.run(invoice=duplicate, key="submission-2")

    assert second.routing_outcome is R.DUPLICATE_BLOCKED
    assert second.deduplication_report.classification.value == "BUSINESS_DUPLICATE"
    assert "SAME_BUSINESS_IDENTITY_EQUIVALENT_DATA" in second.reason_codes
    assert h.registry_size() == 1
    assert h.ledger.review_item_count() == 1
    assert second.review_item_id is None


def test_wf_019_conflicting_duplicate_is_routed_and_never_overwrites_the_original() -> (
    None
):
    h = build_harness()
    first = h.run(key="submission-1", invoice=MATCHING)
    digest = first.deduplication_report.business_identity.digest
    before = stored_record(h.registry, digest)

    # Only the date differs, so the business rules still pass: a pure duplicate conflict.
    second = h.run(invoice="conflicting-date-invoice-001", key="submission-2")

    assert second.routing_outcome is R.DUPLICATE_CONFLICT
    assert second.exception is not None
    assert second.exception.category is ExceptionCategory.CONFLICTING_DUPLICATE
    assert second.business_report.outcome.value == "BUSINESS_RULES_PASSED"
    assert "CONFLICT_INVOICE_DATE" in second.reason_codes
    assert [c.field_name for c in second.deduplication_report.conflicts] == [
        "invoice_date"
    ]
    assert h.registry_size() == 1
    after = stored_record(h.registry, digest)
    assert after == before
    assert after.facts.invoice_date == "2026-02-01"
    assert after.registered_by_execution_id == first.deduplication_report.execution_id
    # A conflict is a review case, so it gets exactly one review item.
    assert h.ledger.review_item_count() == 2
    assert second.review_item_created is True


def test_wf_020_business_exception_and_duplicate_conflict_are_both_preserved() -> None:
    h = build_harness()
    first = h.run(key="submission-1")
    result = h.run(
        invoice=CONFLICT_AMOUNT, key="submission-2"
    )  # 1300.00 against a 1250.00 contract

    assert result.routing_outcome is R.DUPLICATE_CONFLICT
    # Business evidence is preserved in full.
    assert result.business_report.outcome.value == "BUSINESS_EXCEPTION"
    assert result.business_report.rule("RULE-004").reason_code == "AMOUNT_OVERBILLED"
    assert result.business_report.rule("RULE-004").monetary_discrepancy == Decimal(
        "50.00"
    )
    # Duplicate conflict evidence is preserved in full.
    conflicts = {
        c.field_name: (c.existing_value, c.candidate_value)
        for c in result.deduplication_report.conflicts
    }
    assert conflicts == {"total_amount": ("1250.00", "1300.00")}
    assert "RULE-004:AMOUNT_OVERBILLED" in result.reason_codes
    assert "CONFLICT_TOTAL_AMOUNT" in result.reason_codes
    # And both reach the person who reviews the case.
    item = h.ledger.review_items()[-1]
    assert item.routing_outcome is R.DUPLICATE_CONFLICT
    assert [f.rule_id for f in item.business_findings] == ["RULE-004"]
    assert {c.field_name for c in item.duplicate_conflicts} == {"total_amount"}
    assert item.existing_record_id == first.deduplication_report.registered_record_id
    assert item.duplicate_classification.value == "CONFLICTING_DUPLICATE"
    assert h.registry_size() == 1


def test_wf_020_a_resubmitted_business_exception_is_blocked_but_keeps_its_findings() -> (
    None
):
    h = build_harness()
    h.run(invoice=OVERBILLED, key="first")
    again = h.run(invoice=OVERBILLED, key="again")

    assert again.routing_outcome is R.DUPLICATE_BLOCKED
    assert again.business_report.outcome.value == "BUSINESS_EXCEPTION"
    assert "RULE-004:AMOUNT_OVERBILLED" in again.reason_codes
    assert (
        h.ledger.review_item_count() == 1
    )  # the original review item is not duplicated
    assert h.registry_size() == 1


# ---------------------------------------------------------------- WF-021 to WF-025


def test_wf_021_same_key_and_same_request_is_an_idempotent_replay() -> None:
    h = build_harness()
    original = h.run(key="replay-key")
    replay = h.run(key="replay-key")

    assert replay.routing_outcome is R.IDEMPOTENT_REPLAY
    assert replay.idempotency_outcome is WorkflowIdempotencyOutcome.REPLAYED
    assert replay.original_workflow_execution_id == original.workflow_execution_id
    assert replay.original_routing_outcome is R.READY_FOR_HUMAN_REVIEW
    assert replay.workflow_execution_id != original.workflow_execution_id
    assert replay.request_fingerprint == original.request_fingerprint
    assert replay.reason_codes == (
        "IDEMPOTENT_REPLAY",
        "ORIGINAL_READY_FOR_HUMAN_REVIEW",
    )
    assert replay.business_report == original.business_report
    assert replay.deduplication_report == original.deduplication_report
    assert replay.pipeline_run_ids == original.pipeline_run_ids
    assert replay.verification_run_ids == original.verification_run_ids
    assert (
        replay.review_item_id == original.review_item_id
    )  # a reference, not a new item
    assert replay.review_item_created is False
    assert replay.exception is None
    assert replay.retry_eligible is False
    assert (
        stage_status(replay, "INGESTION", "contract") == "COMPLETED"
    )  # identity was re-checked
    assert stage_status(replay, "EXTRACTION", "invoice") == "REPLAYED"
    assert stage_status(replay, "ROUTING") == "REPLAYED"
    assert (
        h.ledger.get("replay-key").result == original
    )  # the stored original is untouched


@pytest.mark.parametrize(
    ("scenario", "expected_original"),
    [
        ({"invoice": MATCHING}, R.READY_FOR_HUMAN_REVIEW),
        ({"invoice": OVERBILLED}, R.BUSINESS_EXCEPTION),
        (
            {"invoice": MATCHING, "invoice_ai": BAD_TOTAL},
            R.SOURCE_VERIFICATION_REQUIRED,
        ),
        ({"invoice": MATCHING, "seed": MATCHING}, R.DUPLICATE_BLOCKED),
        ({"invoice": CONFLICT_AMOUNT, "seed": MATCHING}, R.DUPLICATE_CONFLICT),
    ],
)
def test_wf_021_025_every_stored_terminal_outcome_replays_without_side_effects(
    scenario: dict, expected_original: RoutingOutcome
) -> None:
    h = build_harness()
    scenario = dict(scenario)
    seed = scenario.pop("seed", None)
    if seed is not None:
        h.run(invoice=seed, key="seed-key")
    first = h.run(key="target-key", **scenario)
    assert first.routing_outcome is expected_original

    records, reviews, entries, calls = (
        h.registry_size(),
        h.ledger.review_item_count(),
        h.ledger.entry_count(),
        h.provider.call_count,
    )
    for _ in range(3):
        replay = h.run(key="target-key", **scenario)
        assert replay.routing_outcome is R.IDEMPOTENT_REPLAY
        assert replay.original_routing_outcome is expected_original
        assert replay.review_item_created is False
        assert replay.invoice_registered_by_this_execution is False
    # WF-025: a replay creates no invoice record, no review item, no ledger entry, and no provider call.
    assert (
        h.registry_size(),
        h.ledger.review_item_count(),
        h.ledger.entry_count(),
        h.provider.call_count,
    ) == (
        records,
        reviews,
        entries,
        calls,
    )


def test_wf_022_same_key_with_a_different_invoice_is_an_idempotency_conflict() -> None:
    h = build_harness()
    original = h.run(key="shared-key")
    calls = h.provider.call_count
    conflict = h.run(invoice=OTHER_INVOICE, key="shared-key")

    assert conflict.routing_outcome is R.IDEMPOTENCY_CONFLICT
    assert conflict.idempotency_outcome is WorkflowIdempotencyOutcome.KEY_CONFLICT
    assert conflict.exception is not None
    assert conflict.exception.category is ExceptionCategory.IDEMPOTENCY_CONFLICT
    assert conflict.reason_codes == (
        "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST",
        "INVOICE_CHANGED",
    )
    assert conflict.original_workflow_execution_id == original.workflow_execution_id
    assert conflict.review_item_created is False
    assert conflict.retry_eligible is False
    assert h.provider.call_count == calls  # detected before any provider call
    assert h.registry_size() == 1
    assert h.ledger.review_item_count() == 1
    assert h.ledger.get("shared-key").result == original  # the original is intact


def test_wf_023_same_key_with_a_different_contract_is_an_idempotency_conflict() -> None:
    h = build_harness()
    original = h.run(key="shared-key")
    calls = h.provider.call_count
    conflict = h.run(contract=UNVERIFIED_CONTRACT, key="shared-key")

    assert conflict.routing_outcome is R.IDEMPOTENCY_CONFLICT
    assert conflict.reason_codes == (
        "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST",
        "CONTRACT_CHANGED",
    )
    assert conflict.original_workflow_execution_id == original.workflow_execution_id
    assert h.provider.call_count == calls
    assert h.registry_size() == 1
    assert h.ledger.review_item_count() == 1
    assert h.ledger.get("shared-key").result == original


def test_wf_023_swapping_contract_and_invoice_roles_is_a_different_request() -> None:
    h = build_harness()
    h.run(key="shared-key")
    swapped = h.service.run(source_path(MATCHING), source_path(CONTRACT), "shared-key")
    assert swapped.routing_outcome is R.IDEMPOTENCY_CONFLICT
    assert {"CONTRACT_CHANGED", "INVOICE_CHANGED"} <= set(swapped.reason_codes)


@pytest.mark.parametrize(
    ("changed", "code"),
    [
        ("business", "BUSINESS_POLICY_CHANGED"),
        ("dedup", "DEDUP_POLICY_CHANGED"),
        ("workflow", "WORKFLOW_POLICY_CHANGED"),
    ],
)
def test_wf_024_same_key_under_a_different_policy_version_is_an_idempotency_conflict(
    changed: str, code: str
) -> None:
    h = build_harness()
    original = h.run(key="shared-key")
    calls = h.provider.call_count

    business = (
        BusinessValidationService(
            dataclasses.replace(DEFAULT_POLICY, version="business-policy-v2")
        )
        if changed == "business"
        else h.business
    )
    dedup = (
        DeduplicationService(
            h.registry,
            dataclasses.replace(DEFAULT_DEDUP_POLICY, version="dedup-policy-v2"),
        )
        if changed == "dedup"
        else h.dedup
    )
    policy = (
        WorkflowPolicy(version="workflow-policy-v2") if changed == "workflow" else None
    )
    other = WorkflowService(
        FoundationPipeline(h.provider), business, dedup, h.ledger, policy
    )
    h.provider.use(DocumentKind.CONTRACT, CONTRACT)
    h.provider.use(DocumentKind.INVOICE, MATCHING)

    conflict = other.run(source_path(CONTRACT), source_path(MATCHING), "shared-key")

    assert conflict.routing_outcome is R.IDEMPOTENCY_CONFLICT
    assert conflict.reason_codes == (
        "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST",
        code,
    )
    assert h.provider.call_count == calls
    assert h.ledger.get("shared-key").result == original
    assert h.registry_size() == 1


def test_wf_024_an_identical_second_service_with_the_same_policies_replays() -> None:
    h = build_harness()
    h.run(key="shared-key")
    twin = WorkflowService(
        FoundationPipeline(h.provider), BusinessValidationService(), h.dedup, h.ledger
    )
    h.provider.use(DocumentKind.CONTRACT, CONTRACT)
    h.provider.use(DocumentKind.INVOICE, MATCHING)
    replay = twin.run(source_path(CONTRACT), source_path(MATCHING), "shared-key")
    assert replay.routing_outcome is R.IDEMPOTENT_REPLAY


def test_wf_025_replay_of_a_duplicate_and_of_a_review_case_creates_no_second_item() -> (
    None
):
    h = build_harness()
    h.run(key="a")
    h.run(invoice=OVERBILLED, key="b")
    h.run(
        invoice=OVERBILLED, key="c"
    )  # duplicate of b under another key: blocked, no review item
    reviews, records = h.ledger.review_item_count(), h.registry_size()
    for key in ("a", "b", "c"):
        again = h.run(invoice=OVERBILLED if key != "a" else MATCHING, key=key)
        assert again.routing_outcome is R.IDEMPOTENT_REPLAY
    assert (
        (h.ledger.review_item_count(), h.registry_size())
        == (reviews, records)
        == (2, 2)
    )


# ---------------------------------------------------------------- WF-026, WF-027


@pytest.mark.parametrize(
    "operation",
    [
        "begin",
        "get_execution",
        "find_record_by_content_hash",
        "find_record_by_identity",
        "add_record",
        "store_execution",
        "commit",
    ],
)
def test_wf_026_registry_failure_is_a_retryable_failure_and_never_a_success(
    operation: str,
) -> None:
    registry = HookedRegistry(failing_on(operation))
    h = build_harness(registry=registry)
    result = h.run(key="retry-key")

    assert result.routing_outcome is R.RETRYABLE_FAILURE
    assert result.routing_outcome not in {
        R.READY_FOR_HUMAN_REVIEW,
        R.BUSINESS_EXCEPTION,
        R.DUPLICATE_BLOCKED,
    }
    assert result.retry_eligible is True
    assert result.exception is not None
    assert result.exception.category is ExceptionCategory.REGISTRY_OR_INTERNAL_FAILURE
    assert "REGISTRY_FAILURE" in result.reason_codes
    assert stage_status(result, "DEDUPLICATION") == "FAILED"
    assert result.deduplication_report is not None
    assert result.deduplication_report.classification.value == "DEDUPLICATION_FAILED"
    assert result.invoice_registered_by_this_execution is False
    assert result.review_item_created is False
    assert h.ledger.entry_count() == 0
    assert h.ledger.review_item_count() == 0
    assert registry.record_count() == 0

    registry.hook = lambda name: None  # the registry recovers
    retry = h.run(key="retry-key")
    assert retry.routing_outcome is R.READY_FOR_HUMAN_REVIEW
    assert registry.record_count() == 1
    assert h.ledger.review_item_count() == 1


def test_wf_026_ledger_read_failure_stops_before_any_provider_call() -> None:
    ledger = FaultyLedger()
    ledger.fail_get = True
    h = build_harness(ledger=ledger)
    result = h.run()

    assert result.routing_outcome is R.RETRYABLE_FAILURE
    assert "LEDGER_FAILURE" in result.reason_codes
    assert h.provider.call_count == 0
    assert h.registry_size() == 0
    assert ledger.entry_count() == 0


def test_wf_027_failure_after_registration_is_retryable_and_recovers_without_a_second_record() -> (
    None
):
    ledger = FaultyLedger()
    ledger.fail_commit = True
    h = build_harness(ledger=ledger)

    failed = h.run(key="recover-key")

    assert failed.routing_outcome is R.RETRYABLE_FAILURE
    assert failed.retry_eligible is True
    assert "LEDGER_FAILURE" in failed.reason_codes
    assert "FAILED_AFTER_REGISTRATION" in failed.reason_codes
    # The invoice IS registered (as seen), and the result says so truthfully.
    assert failed.invoice_registered_by_this_execution is True
    assert h.registry_size() == 1
    assert ledger.entry_count() == 0
    assert ledger.review_item_count() == 0
    assert failed.review_item_created is False
    original_record_id = failed.deduplication_report.registered_record_id
    calls_after_failure = h.provider.call_count

    ledger.fail_commit = False
    recovered = h.run(key="recover-key")

    assert recovered.routing_outcome is R.READY_FOR_HUMAN_REVIEW
    assert recovered.deduplication_report.idempotency_outcome.value == "REPLAYED"
    assert recovered.deduplication_report.classification.value == "NEW_INVOICE"
    assert stage_status(recovered, "DEDUPLICATION") == "REPLAYED"
    assert recovered.invoice_registered_by_this_execution is False
    assert h.registry_size() == 1  # no second invoice record
    record = stored_record(
        h.registry, recovered.deduplication_report.business_identity.digest
    )
    assert record.record_id == original_record_id  # the original record is untouched
    assert ledger.review_item_count() == 1  # exactly one review item
    # The pipelines ran again: provider calls are NOT avoided on this recovery path.
    assert h.provider.call_count == calls_after_failure + 2

    again = h.run(key="recover-key")
    assert again.routing_outcome is R.IDEMPOTENT_REPLAY
    assert h.provider.call_count == calls_after_failure + 2
    assert ledger.review_item_count() == 1


def test_wf_027_after_a_failure_post_registration_a_different_invoice_under_the_key_conflicts() -> (
    None
):
    ledger = FaultyLedger()
    ledger.fail_commit = True
    h = build_harness(ledger=ledger)
    h.run(key="recover-key")
    ledger.fail_commit = False

    other = h.run(invoice=OTHER_INVOICE, key="recover-key")

    assert other.routing_outcome is R.IDEMPOTENCY_CONFLICT
    assert "DEDUPLICATION_KEY_CONFLICT" in other.reason_codes
    assert h.registry_size() == 1
    assert ledger.review_item_count() == 0


# ---------------------------------------------------------------- WF-029


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        (
            {"invoice_ai": BAD_TOTAL},
            {
                ("BUSINESS_VALIDATION", None): "BLOCKED",
                ("DEDUPLICATION", None): "SKIPPED",
            },
        ),
        (
            {"contract_error": TimeoutError_("t")},
            {
                ("EXTRACTION", "contract"): "FAILED",
                ("SOURCE_VERIFICATION", "contract"): "SKIPPED",
                ("BUSINESS_VALIDATION", None): "SKIPPED",
                ("DEDUPLICATION", None): "SKIPPED",
            },
        ),
        (
            {"invoice": MISSING_REQUIRED},
            {
                ("BUSINESS_VALIDATION", None): "BLOCKED",
                ("DEDUPLICATION", None): "SKIPPED",
            },
        ),
    ],
)
def test_wf_029_blocked_failed_and_skipped_stages_are_never_marked_passed(
    kwargs: dict, expected: dict
) -> None:
    result = build_harness().run(**kwargs)

    for (stage, subject), status in expected.items():
        assert stage_status(result, stage, subject) == status
    for item in result.stage_results:
        if item.status.value in {"BLOCKED", "SKIPPED", "FAILED"}:
            # No event reports the stage as completed, and its completion state was never reached.
            same = [
                e
                for e in result.events
                if e.stage is item.stage and e.subject is item.subject
            ]
            assert all(
                e.outcome not in {"COMPLETED", "COMPLETED_WITH_EXCEPTION"} for e in same
            )
            if item.status.value == "SKIPPED":
                assert same == []
    for stage, status in (
        ("BUSINESS_VALIDATION", "BLOCKED"),
        ("DEDUPLICATION", "SKIPPED"),
    ):
        if expected.get((stage, None)) == status:
            assert state_never_reached(result, STATE_AFTER[stage])


# ---------------------------------------------------------------- WF-030


def _stub_business(outcome):  # noqa: ANN001, ANN202
    return SimpleNamespace(
        policy_version="business-policy-v1",
        validate=lambda contract, invoice: SimpleNamespace(
            outcome=outcome,
            validation_run_id="stub-validation",
            input_findings=[],
            rule_results=[],
        ),
    )


def _stub_dedup(report):  # noqa: ANN001, ANN202
    return SimpleNamespace(
        policy_version="dedup-policy-v1", process=lambda invoice, key: report
    )


def _raising(error: Exception):  # noqa: ANN202
    def _raise(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        raise error

    return _raise


@pytest.mark.parametrize(
    ("make", "reason"),
    [
        (
            lambda h: {"business": _stub_business("A_NEW_OUTCOME_NOBODY_KNOWS")},
            "UNKNOWN_BUSINESS_OUTCOME",
        ),
        (lambda h: {"business": _stub_business(None)}, "UNKNOWN_BUSINESS_OUTCOME"),
        (
            lambda h: {
                "dedup": _stub_dedup(
                    SimpleNamespace(
                        classification="A_NEW_CLASSIFICATION",
                        reason_codes=("X",),
                        execution_id="e",
                    )
                )
            },
            "UNKNOWN_DEDUPLICATION_OUTCOME",
        ),
        (lambda h: {"dedup": _stub_dedup(None)}, "DEDUPLICATION_NOT_EXECUTED"),
    ],
)
def test_wf_030_unknown_component_outcome_fails_closed(make, reason: str) -> None:  # noqa: ANN001
    h = build_harness(**make(None))
    result = h.run()

    assert result.routing_outcome is R.PROCESSING_FAILED
    assert result.exception is not None
    assert result.exception.category is ExceptionCategory.REGISTRY_OR_INTERNAL_FAILURE
    assert reason in result.reason_codes
    assert result.retry_eligible is False
    assert result.review_item_created is False
    assert h.ledger.entry_count() == 0
    assert h.ledger.review_item_count() == 0
    assert result.routing_outcome is not R.READY_FOR_HUMAN_REVIEW


@pytest.mark.parametrize("where", ["pipeline", "business", "dedup"])
def test_wf_030_unexpected_component_exception_fails_closed_without_leaking_its_message(
    where: str,
) -> None:
    secret = "do-not-leak-this-0f2e"
    boom = RuntimeError(f"component exploded: {secret}")
    kwargs: dict = {}
    if where == "pipeline":
        kwargs["pipeline"] = SimpleNamespace(run=_raising(boom))
    elif where == "business":
        kwargs["business"] = SimpleNamespace(
            policy_version="business-policy-v1", validate=_raising(boom)
        )
    else:
        kwargs["dedup"] = SimpleNamespace(
            policy_version="dedup-policy-v1", process=_raising(boom)
        )
    h = build_harness(**kwargs)

    result = h.run()

    assert result.routing_outcome is R.PROCESSING_FAILED
    assert "UNEXPECTED_COMPONENT_ERROR" in result.reason_codes
    assert "ERROR_TYPE_RuntimeError" in result.reason_codes
    assert secret not in result.model_dump_json()
    assert h.ledger.entry_count() == 0
    assert h.ledger.review_item_count() == 0


def test_wf_030_a_defective_routing_decision_cannot_produce_a_success_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Defense in depth: the result model rejects a success outcome that lacks its evidence."""

    from awre.workflows import routing, service
    from awre.workflows.routing import RoutingDecision

    def defective(inputs):  # noqa: ANN001, ANN202
        return RoutingDecision(
            R.READY_FOR_HUMAN_REVIEW, ("FORCED",), None, WorkflowStage.ROUTING
        )

    monkeypatch.setattr(service, "decide", defective)
    assert routing.decide is not defective
    h = build_harness()
    result = h.run(invoice_ai=BAD_TOTAL)

    assert result.routing_outcome is R.PROCESSING_FAILED
    assert "RESULT_INVARIANT_VIOLATION" in result.reason_codes
    assert "REJECTED_OUTCOME_READY_FOR_HUMAN_REVIEW" in result.reason_codes
    assert h.ledger.review_item_count() == 0
    assert h.ledger.entry_count() == 0


# ---------------------------------------------------------------- WF-031, WF-032


def test_wf_031_evidence_references_the_correct_document_identities() -> None:
    h = build_harness()
    result = h.run()
    contract_sha, invoice_sha = sha256_of(CONTRACT), sha256_of(MATCHING)

    assert contract_sha != invoice_sha
    assert result.contract.content_sha256 == contract_sha
    assert result.contract.document_id == contract_sha
    assert result.invoice.content_sha256 == invoice_sha
    assert result.invoice.document_id == invoice_sha
    assert result.contract.source_filename == "valid-contract-001.txt"
    assert result.invoice.source_filename == "matching-invoice-001.txt"
    assert result.business_report.contract_content_sha256 == contract_sha
    assert result.business_report.invoice_content_sha256 == invoice_sha
    assert result.deduplication_report.content_sha256 == invoice_sha

    by_key = {
        (e.stage.value, None if e.subject is None else e.subject.value): e
        for e in result.events
    }
    assert by_key[("INGESTION", "contract")].related_execution_id == contract_sha
    assert by_key[("INGESTION", "invoice")].related_execution_id == invoice_sha
    for role in ("contract", "invoice"):
        assert (
            by_key[("EXTRACTION", role)].related_execution_id
            == result.extraction_execution_ids[role]
        )
        assert (
            by_key[("SOURCE_VERIFICATION", role)].related_execution_id
            == result.verification_run_ids[role]
        )
    assert len(set(result.pipeline_run_ids.values())) == 2
    assert len(set(result.verification_run_ids.values())) == 2
    assert (
        by_key[("BUSINESS_VALIDATION", None)].related_execution_id
        == result.business_validation_run_id
    )
    assert result.business_validation_run_id == result.business_report.validation_run_id
    assert (
        by_key[("DEDUPLICATION", None)].related_execution_id
        == result.deduplication_execution_id
    )
    assert result.deduplication_execution_id == result.deduplication_report.execution_id

    item = h.ledger.review_items()[0]
    assert (item.documents[0].content_sha256, item.documents[1].content_sha256) == (
        contract_sha,
        invoice_sha,
    )
    assert item.verification_run_ids == result.verification_run_ids
    assert item.verification_evidence
    assert {e.content_sha256 for e in item.verification_evidence} == {invoice_sha}
    assert {e.verification_run_id for e in item.verification_evidence} <= set(
        result.verification_run_ids.values()
    )


def test_wf_032_state_transition_evidence_is_ordered_and_consistent() -> None:
    result = build_harness().run()

    # Literal expectation of the complete ordered history.
    expected = [
        ("INGESTION", "contract", "RECEIVED", "RECEIVED"),
        ("INGESTION", "invoice", "RECEIVED", "INGESTION_COMPLETED"),
        ("EXTRACTION", "contract", "INGESTION_COMPLETED", "INGESTION_COMPLETED"),
        ("EXTRACTION", "invoice", "INGESTION_COMPLETED", "EXTRACTION_COMPLETED"),
        (
            "SOURCE_VERIFICATION",
            "contract",
            "EXTRACTION_COMPLETED",
            "EXTRACTION_COMPLETED",
        ),
        (
            "SOURCE_VERIFICATION",
            "invoice",
            "EXTRACTION_COMPLETED",
            "SOURCE_VERIFICATION_COMPLETED",
        ),
        (
            "BUSINESS_VALIDATION",
            None,
            "SOURCE_VERIFICATION_COMPLETED",
            "BUSINESS_VALIDATION_COMPLETED",
        ),
        (
            "DEDUPLICATION",
            None,
            "BUSINESS_VALIDATION_COMPLETED",
            "DEDUPLICATION_COMPLETED",
        ),
        ("ROUTING", None, "DEDUPLICATION_COMPLETED", "ROUTED"),
    ]
    observed = [
        (
            e.stage.value,
            None if e.subject is None else e.subject.value,
            e.previous_state.value,
            e.next_state.value,
        )
        for e in result.events
    ]
    assert observed == expected
    assert [e.sequence for e in result.events] == list(range(1, 10))
    assert {e.workflow_execution_id for e in result.events} == {
        result.workflow_execution_id
    }
    assert [e.elapsed_ms for e in result.events] == sorted(
        e.elapsed_ms for e in result.events
    )
    for earlier, later in zip(result.events, result.events[1:], strict=False):
        assert later.previous_state is earlier.next_state
    assert result.events[-1].outcome == "READY_FOR_HUMAN_REVIEW"
    assert result.final_state is WorkflowState.ROUTED


def test_wf_032_a_failed_run_records_only_events_that_actually_happened() -> None:
    result = build_harness().run(invoice_error=TimeoutError_("t"))

    observed = [
        (
            e.stage.value,
            None if e.subject is None else e.subject.value,
            e.outcome,
            e.next_state.value,
        )
        for e in result.events
    ]
    assert observed == [
        ("INGESTION", "contract", "COMPLETED", "RECEIVED"),
        ("INGESTION", "invoice", "COMPLETED", "INGESTION_COMPLETED"),
        ("EXTRACTION", "contract", "COMPLETED", "INGESTION_COMPLETED"),
        ("EXTRACTION", "invoice", "FAILED", "INGESTION_COMPLETED"),
        ("SOURCE_VERIFICATION", "contract", "COMPLETED", "INGESTION_COMPLETED"),
        ("ROUTING", None, "RETRYABLE_FAILURE", "ROUTED"),
    ]
    # The completed contract stages are real facts, but the workflow state never advanced past ingestion.
    assert state_never_reached(result, "EXTRACTION_COMPLETED")
    assert state_never_reached(result, "BUSINESS_VALIDATION_COMPLETED")


# ---------------------------------------------------------------- WF-033


@pytest.mark.parametrize(
    ("kwargs", "outcome", "retry", "intervention"),
    [
        ({}, R.READY_FOR_HUMAN_REVIEW, False, False),
        ({"invoice": OVERBILLED}, R.BUSINESS_EXCEPTION, False, True),
        ({"invoice_ai": BAD_TOTAL}, R.SOURCE_VERIFICATION_REQUIRED, False, True),
        ({"contract_error": TimeoutError_("t")}, R.RETRYABLE_FAILURE, True, False),
        ({"contract_error": RateLimitError("r")}, R.RETRYABLE_FAILURE, True, False),
        (
            {"contract_error": ServiceUnavailableError("u")},
            R.RETRYABLE_FAILURE,
            True,
            False,
        ),
        (
            {"contract_error": AuthenticationError("a")},
            R.PROCESSING_FAILED,
            False,
            True,
        ),
        ({"contract_error": ConfigurationError("c")}, R.PROCESSING_FAILED, False, True),
        ({"invoice_raw": "garbage"}, R.PROCESSING_FAILED, False, True),
    ],
)
def test_wf_033_retry_eligibility_and_intervention_are_explicit(
    kwargs: dict, outcome: RoutingOutcome, retry: bool, intervention: bool
) -> None:
    result = build_harness().run(**kwargs)
    assert result.routing_outcome is outcome
    assert result.retry_eligible is retry
    assert result.requires_intervention is intervention
    if result.exception is not None:
        assert result.exception.retryable is retry or outcome in {
            R.BUSINESS_EXCEPTION,
            R.SOURCE_VERIFICATION_REQUIRED,
        }


def test_wf_033_no_automatic_retry_is_performed() -> None:
    h = build_harness()
    result = h.run(contract_error=TimeoutError_("t"))
    assert result.retry_eligible is True
    assert (
        h.provider.call_count == 2
    )  # one call per document; the retryable failure was not retried


# ---------------------------------------------------------------- WF-034


def test_wf_034_execution_is_provider_independent() -> None:
    def invoice_payload(fixture: str) -> dict:
        data = document_fixture(fixture)
        return build_mock_payload(DocumentKind(data["kind"]), data["fields"])

    switchable = build_harness().run(key="k")
    scripted = ScriptedByKindProvider(
        {
            DocumentKind.CONTRACT: ScriptedMockProvider(invoice_payload(CONTRACT)),
            DocumentKind.INVOICE: ScriptedMockProvider(invoice_payload(MATCHING)),
        }
    )
    h = build_harness(pipeline=FoundationPipeline(scripted))
    other = h.service.run(source_path(CONTRACT), source_path(MATCHING), "k")

    assert (other.routing_outcome, other.reason_codes) == (
        switchable.routing_outcome,
        switchable.reason_codes,
    )
    assert other.business_report.outcome == switchable.business_report.outcome
    assert (
        other.deduplication_report.business_identity.digest
        == switchable.deduplication_report.business_identity.digest
    )
    assert other.request_fingerprint == switchable.request_fingerprint


def test_wf_034_package_imports_no_provider_framework_database_or_n8n_modules() -> None:
    forbidden = (
        "google",
        "openai",
        "anthropic",
        "requests",
        "httpx",
        "urllib",
        "socket",
        "fastapi",
        "flask",
        "django",
        "starlette",
        "sqlite3",
        "sqlalchemy",
        "psycopg",
        "redis",
        "pymongo",
        "n8n",
        "logging",
        "awre.extraction",
        "awre.pipeline.service",
        "awre.persistence",
    )
    package = REPO_ROOT / "src" / "awre" / "workflows"
    seen = 0
    for path in sorted(package.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                seen += 1
                assert not name.startswith(forbidden), f"{path.name} imports {name}"
    assert seen > 0


# ---------------------------------------------------------------- WF-035


def test_wf_035_no_result_event_or_review_item_carries_approval_or_payment() -> None:
    h = build_harness()
    results = [
        h.run(key="1"),
        h.run(invoice=OVERBILLED, key="2"),
        h.run(invoice=MATCHING, key="3"),  # exact duplicate
        h.run(invoice=CONFLICT_AMOUNT, key="4"),
        h.run(invoice_ai=BAD_TOTAL, key="5"),
        h.run(key="1"),  # replay
        h.run(invoice=OTHER_INVOICE, key="1"),  # conflict
        h.run(contract_error=TimeoutError_("t"), key="6"),
        h.run(contract_error=AuthenticationError("a"), key="7"),
    ]
    assert {r.routing_outcome for r in results} >= {
        R.READY_FOR_HUMAN_REVIEW,
        R.BUSINESS_EXCEPTION,
        R.DUPLICATE_BLOCKED,
        R.DUPLICATE_CONFLICT,
        R.SOURCE_VERIFICATION_REQUIRED,
        R.IDEMPOTENT_REPLAY,
        R.IDEMPOTENCY_CONFLICT,
        R.RETRYABLE_FAILURE,
        R.PROCESSING_FAILED,
    }
    for result in results:
        assert_no_approval(result)
    for item in h.ledger.review_items():
        assert item.financial_approval is False
        assert item.payment_action is False
        assert item.recommendation_only is True
        assert "not an approval" in item.summary
    assert not hasattr(results[0], "approved")
    assert not hasattr(results[0], "payment")


# ---------------------------------------------------------------- WF-036


def _run_threads(count: int, job) -> list:  # noqa: ANN001
    barrier = threading.Barrier(count)
    results: list = [None] * count
    errors: list[BaseException] = []

    def worker(index: int) -> None:
        try:
            barrier.wait(timeout=10)
            results[index] = job(index)
        except BaseException as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not errors, errors
    return results


def test_wf_036_concurrent_submissions_with_the_same_key_create_one_record_and_one_review_item() -> (
    None
):
    h = build_harness()
    h.provider.use(DocumentKind.CONTRACT, CONTRACT)
    h.provider.use(DocumentKind.INVOICE, MATCHING)
    paths = (source_path(CONTRACT), source_path(MATCHING))

    results = _run_threads(12, lambda i: h.service.run(*paths, "same-key"))

    outcomes = [r.routing_outcome for r in results]
    assert outcomes.count(R.READY_FOR_HUMAN_REVIEW) == 1
    assert outcomes.count(R.IDEMPOTENT_REPLAY) == 11
    assert h.registry_size() == 1
    assert h.ledger.entry_count() == 1
    assert h.ledger.review_item_count() == 1
    winner = next(r for r in results if r.routing_outcome is R.READY_FOR_HUMAN_REVIEW)
    assert all(
        r.original_workflow_execution_id == winner.workflow_execution_id
        for r in results
        if r.routing_outcome is R.IDEMPOTENT_REPLAY
    )
    assert h.ledger.get("same-key").result == winner


def test_wf_036_concurrent_submissions_of_one_invoice_under_different_keys_register_once() -> (
    None
):
    h = build_harness()
    h.provider.use(DocumentKind.CONTRACT, CONTRACT)
    h.provider.use(DocumentKind.INVOICE, MATCHING)
    paths = (source_path(CONTRACT), source_path(MATCHING))

    results = _run_threads(12, lambda i: h.service.run(*paths, f"key-{i}"))

    outcomes = [r.routing_outcome for r in results]
    assert outcomes.count(R.READY_FOR_HUMAN_REVIEW) == 1
    assert outcomes.count(R.DUPLICATE_BLOCKED) == 11
    assert h.registry_size() == 1
    assert h.ledger.review_item_count() == 1
    assert h.ledger.entry_count() == 12


# ---------------------------------------------------------------- WF-037, WF-038, WF-039


def test_wf_037_a_document_that_changes_after_identification_fails_closed(
    tmp_path: Path,
) -> None:
    h = build_harness()
    invoice = tmp_path / "invoice.txt"
    original = source_path(MATCHING).read_bytes()
    invoice.write_bytes(original)

    def tamper(kind: DocumentKind) -> None:
        if (
            kind is DocumentKind.CONTRACT
        ):  # the contract runs first; the invoice is read afterwards
            invoice.write_bytes(original + b"Notes: amended after the identity check\n")

    h.provider.before_call(tamper)
    result = h.run(invoice_path=invoice)

    assert result.routing_outcome is R.PROCESSING_FAILED
    assert "INVOICE_DOCUMENT_CHANGED_DURING_PROCESSING" in result.reason_codes
    assert (
        result.exception.category is ExceptionCategory.INVALID_OR_UNSUPPORTED_DOCUMENT
    )
    assert stage_status(result, "INGESTION", "invoice") == "FAILED"
    assert h.registry_size() == 0
    assert h.ledger.entry_count() == 0
    assert h.ledger.review_item_count() == 0


def test_wf_038_non_terminal_results_are_not_stored_and_do_not_consume_the_key() -> (
    None
):
    h = build_harness()
    failed = h.run(key="retry-me", contract_error=TimeoutError_("t"))
    assert failed.routing_outcome is R.RETRYABLE_FAILURE
    assert h.ledger.entry_count() == 0

    h.provider.clear_errors()
    succeeded = h.run(key="retry-me")
    assert succeeded.routing_outcome is R.READY_FOR_HUMAN_REVIEW
    assert succeeded.idempotency_outcome is WorkflowIdempotencyOutcome.FIRST_EXECUTION
    assert h.ledger.entry_count() == 1


def test_wf_038_an_invalid_document_can_be_corrected_under_the_same_key(
    tmp_path: Path,
) -> None:
    h = build_harness()
    bad = _write(tmp_path, "empty.txt", b"")
    assert h.run(key="fix-me", invoice_path=bad).routing_outcome is R.PROCESSING_FAILED
    assert h.ledger.entry_count() == 0
    assert h.run(key="fix-me").routing_outcome is R.READY_FOR_HUMAN_REVIEW


def test_wf_038_an_idempotency_conflict_is_not_stored_and_does_not_overwrite_the_original() -> (
    None
):
    h = build_harness()
    original = h.run(key="k")
    assert (
        h.run(invoice=OTHER_INVOICE, key="k").routing_outcome is R.IDEMPOTENCY_CONFLICT
    )
    assert h.ledger.entry_count() == 1
    assert h.ledger.get("k").result == original
    assert (
        h.run(key="k").routing_outcome is R.IDEMPOTENT_REPLAY
    )  # the original is still replayed


def test_wf_038_a_source_verification_result_is_terminal_and_replayed_under_its_key() -> (
    None
):
    h = build_harness()
    first = h.run(key="k", invoice_ai=BAD_TOTAL)
    assert first.routing_outcome is R.SOURCE_VERIFICATION_REQUIRED
    calls = h.provider.call_count

    again = h.run(
        key="k"
    )  # the AI would now answer faithfully, but the key holds the terminal result
    assert again.routing_outcome is R.IDEMPOTENT_REPLAY
    assert again.original_routing_outcome is R.SOURCE_VERIFICATION_REQUIRED
    assert h.provider.call_count == calls
    # A new key re-runs extraction and can succeed.
    fresh = h.run(key="k-new")
    assert fresh.routing_outcome is R.READY_FOR_HUMAN_REVIEW


def test_wf_039_replay_and_key_conflict_make_no_provider_call() -> None:
    h = build_harness()
    h.run(key="k")
    assert h.provider.call_count == 2
    h.run(key="k")
    assert h.provider.call_count == 2
    h.run(invoice=OTHER_INVOICE, key="k")
    assert h.provider.call_count == 2
    h.run(contract=UNVERIFIED_CONTRACT, key="k")
    assert h.provider.call_count == 2


def test_wf_039_a_different_key_does_call_the_provider_again() -> None:
    h = build_harness()
    h.run(key="k1")
    h.run(key="k2")  # an exact duplicate under a new key still runs extraction
    assert h.provider.call_count == 4


# ---------------------------------------------------------------- input validation


@pytest.mark.parametrize(
    "key", ["", " ", "has space", "ünïcode", "x" * 129, "semi;colon"]
)
def test_invalid_workflow_keys_are_rejected_before_any_side_effect(key: str) -> None:
    h = build_harness()
    with pytest.raises(InvalidIdempotencyKeyError):
        h.service.run(source_path(CONTRACT), source_path(MATCHING), key)
    assert h.provider.call_count == 0
    assert h.registry_size() == 0
    assert h.ledger.entry_count() == 0


def test_a_review_item_for_source_verification_carries_findings_and_run_references() -> (
    None
):
    h = build_harness()
    result = h.run(invoice_ai=BAD_TOTAL)
    item = h.ledger.review_items()[0]

    assert item.routing_outcome is R.SOURCE_VERIFICATION_REQUIRED
    assert (
        item.exception_category
        is ExceptionCategory.UNSUPPORTED_OR_CONTRADICTED_EXTRACTION
    )
    assert {(f.document_role.value, f.reason_code) for f in item.input_findings} >= {
        ("invoice", "EVIDENCE_CONTRADICTED")
    }
    assert item.verification_run_ids == result.verification_run_ids
    assert item.duplicate_classification is None
    assert item.business_findings == ()
    assert item.reason_codes == result.reason_codes


def test_a_review_item_for_a_business_exception_carries_located_evidence() -> None:
    h = build_harness()
    h.run(invoice=OVERBILLED)
    item = h.ledger.review_items()[0]

    fields = {(e.document_role.value, e.field_name) for e in item.verification_evidence}
    assert {("contract", "total_value"), ("invoice", "total_amount")} <= fields
    assert all(e.original_quote for e in item.verification_evidence)
    assert item.business_findings[0].observed_value == "1250.01"
