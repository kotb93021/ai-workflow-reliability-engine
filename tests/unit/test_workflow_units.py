"""Unit tests for the workflow package: states, policy tables, routing, models, ledger.

Expectations are written as literals here (transition pairs, retry dispositions,
routing outcomes per combination, canonical fingerprint text). None of them is
derived by calling the code under test.
"""

from __future__ import annotations

import hashlib
import itertools
import threading
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from awre.business import BusinessOutcome, BusinessValidationService, DocumentRole
from awre.deduplication import (
    DeduplicationService,
    DuplicateClassification,
    validate_idempotency_key,
)
from awre.extraction.errors import TimeoutError_
from awre.extraction.provider import ProviderRequest
from awre.extraction.providers.scripted import (
    FailingScriptedProvider,
    RawResponseProvider,
    ScriptedByKindProvider,
    ScriptedMockProvider,
)
from awre.schemas.document import DocumentKind
from awre.workflows import (
    ALLOWED_TRANSITIONS,
    DISPOSITIONS,
    DocumentFailure,
    ExceptionCategory,
    InMemoryWorkflowLedger,
    InvalidTransitionError,
    LedgerEntry,
    ReviewItem,
    RoutingInputs,
    RoutingOutcome,
    StateMachine,
    WorkflowResult,
    WorkflowStage,
    WorkflowState,
    assert_transition,
    category_for_provider_failure,
    decide,
    derive_invoice_key,
    disposition_for,
    may_continue_to_deduplication,
    workflow_request_fingerprint,
)
from tests.workflow_helpers import (
    CONFLICT_AMOUNT,
    MATCHING,
    OVERBILLED,
    build_harness,
)

R = RoutingOutcome
S = WorkflowState

# --- WF-028: the transition table, written out independently ----------------------------

ORDER = [
    "RECEIVED",
    "INGESTION_COMPLETED",
    "EXTRACTION_COMPLETED",
    "SOURCE_VERIFICATION_COMPLETED",
    "BUSINESS_VALIDATION_COMPLETED",
    "DEDUPLICATION_COMPLETED",
    "ROUTED",
]
EXPECTED_ALLOWED = {
    ("RECEIVED", "INGESTION_COMPLETED"),
    ("RECEIVED", "ROUTED"),
    ("INGESTION_COMPLETED", "EXTRACTION_COMPLETED"),
    ("INGESTION_COMPLETED", "ROUTED"),
    ("EXTRACTION_COMPLETED", "SOURCE_VERIFICATION_COMPLETED"),
    ("EXTRACTION_COMPLETED", "ROUTED"),
    ("SOURCE_VERIFICATION_COMPLETED", "BUSINESS_VALIDATION_COMPLETED"),
    ("SOURCE_VERIFICATION_COMPLETED", "ROUTED"),
    ("BUSINESS_VALIDATION_COMPLETED", "DEDUPLICATION_COMPLETED"),
    ("BUSINESS_VALIDATION_COMPLETED", "ROUTED"),
    ("DEDUPLICATION_COMPLETED", "ROUTED"),
}


@pytest.mark.parametrize(("source", "target"), list(itertools.product(ORDER, ORDER)))
def test_wf_028_every_transition_pair_is_allowed_exactly_when_the_table_says_so(
    source: str, target: str
) -> None:
    previous, requested = WorkflowState(source), WorkflowState(target)
    if (source, target) in EXPECTED_ALLOWED:
        assert_transition(previous, requested)
        machine = StateMachine()
        machine._state = (
            previous  # position the machine; the transition itself is the subject
        )
        assert machine.transition(requested) is requested
    else:
        with pytest.raises(InvalidTransitionError) as raised:
            assert_transition(previous, requested)
        assert raised.value.previous is previous
        assert raised.value.requested is requested
        machine = StateMachine()
        machine._state = previous
        with pytest.raises(InvalidTransitionError):
            machine.transition(requested)
        assert machine.state is previous  # a rejected transition changes nothing


def test_wf_028_the_table_object_equals_the_independent_table() -> None:
    actual = {
        (a.value, b.value)
        for a, targets in ALLOWED_TRANSITIONS.items()
        for b in targets
    }
    assert actual == EXPECTED_ALLOWED
    assert {state.value for state in WorkflowState} == set(ORDER)


def test_wf_028_routed_is_terminal_and_nothing_skips_backwards_or_self_loops() -> None:
    machine = StateMachine()
    assert machine.is_terminal is False
    machine.transition(S.INGESTION_COMPLETED)
    machine.transition(S.ROUTED)
    assert machine.is_terminal is True
    for target in S:
        with pytest.raises(InvalidTransitionError):
            machine.transition(target)


# --- fingerprint -----------------------------------------------------------------------

BASE = dict(
    contract_sha256="c" * 64,
    invoice_sha256="d" * 64,
    business_policy_version="business-policy-v1",
    dedup_policy_version="dedup-policy-v1",
    workflow_policy_version="workflow-policy-v1",
)


def test_fingerprint_matches_an_independently_written_canonical_form() -> None:
    text = (
        '{"business_policy_version":"business-policy-v1",'
        f'"contract_sha256":"{"c" * 64}",'
        '"dedup_policy_version":"dedup-policy-v1",'
        f'"invoice_sha256":"{"d" * 64}",'
        '"schema":"awre-workflow-request-v1",'
        '"workflow_policy_version":"workflow-policy-v1"}'
    )
    assert (
        workflow_request_fingerprint(**BASE)
        == hashlib.sha256(text.encode("utf-8")).hexdigest()
    )


@pytest.mark.parametrize(
    "change",
    [
        {"contract_sha256": "e" * 64},
        {"invoice_sha256": "e" * 64},
        {"business_policy_version": "business-policy-v2"},
        {"dedup_policy_version": "dedup-policy-v2"},
        {"workflow_policy_version": "workflow-policy-v2"},
        {"contract_sha256": "d" * 64, "invoice_sha256": "c" * 64},  # roles swapped
    ],
)
def test_every_request_component_changes_the_fingerprint(change: dict) -> None:
    assert workflow_request_fingerprint(
        **{**BASE, **change}
    ) != workflow_request_fingerprint(**BASE)


def test_fingerprint_is_deterministic() -> None:
    assert workflow_request_fingerprint(**BASE) == workflow_request_fingerprint(**BASE)


def test_derived_invoice_key_is_deterministic_valid_and_distinct_per_workflow_key() -> (
    None
):
    first, second = derive_invoice_key("workflow-1"), derive_invoice_key("workflow-2")
    assert first == derive_invoice_key("workflow-1")
    assert first != second
    assert first == "wf-" + hashlib.sha256(b"workflow-1").hexdigest()
    assert validate_idempotency_key(first) == first
    assert len(derive_invoice_key("x" * 128)) <= 128


# --- WF-033: retry dispositions, written out independently ---------------------------------

EXPECTED_DISPOSITIONS = {
    "INVALID_OR_UNSUPPORTED_DOCUMENT": (False, True),
    "PROVIDER_AUTHENTICATION": (False, True),
    "PROVIDER_CONFIGURATION": (False, True),
    "PROVIDER_TIMEOUT": (True, False),
    "PROVIDER_RATE_LIMIT": (True, False),
    "PROVIDER_UNAVAILABLE": (True, False),
    "INVALID_PROVIDER_RESPONSE": (False, True),
    "UNSUPPORTED_OR_CONTRADICTED_EXTRACTION": (False, True),
    "MISSING_INFORMATION": (False, True),
    "AMBIGUOUS_EVIDENCE": (False, True),
    "BUSINESS_RULE_VIOLATION": (False, True),
    "DUPLICATE_INVOICE": (False, False),
    "CONFLICTING_DUPLICATE": (False, True),
    "IDEMPOTENCY_CONFLICT": (False, True),
    "REGISTRY_OR_INTERNAL_FAILURE": (False, True),
}


def test_wf_033_every_category_has_an_explicit_disposition() -> None:
    assert {c.value for c in ExceptionCategory} == set(EXPECTED_DISPOSITIONS)
    assert set(DISPOSITIONS) == set(ExceptionCategory)
    for category in ExceptionCategory:
        disposition = disposition_for(category)
        assert (
            disposition.retryable,
            disposition.requires_intervention,
        ) == EXPECTED_DISPOSITIONS[category.value]


def test_wf_033_only_store_failures_make_an_internal_failure_retryable() -> None:
    internal = ExceptionCategory.REGISTRY_OR_INTERNAL_FAILURE
    for code in ("REGISTRY_FAILURE", "LEDGER_FAILURE"):
        assert disposition_for(internal, code).retryable is True
        assert disposition_for(internal, code).requires_intervention is False
    for code in (
        "UNEXPECTED_COMPONENT_ERROR",
        "UNKNOWN_BUSINESS_OUTCOME",
        "RESULT_INVARIANT_VIOLATION",
        None,
    ):
        assert disposition_for(internal, code).retryable is False
    # A reason code never makes any other category retryable.
    assert (
        disposition_for(
            ExceptionCategory.PROVIDER_AUTHENTICATION, "REGISTRY_FAILURE"
        ).retryable
        is False
    )


@pytest.mark.parametrize(
    ("provider_category", "expected"),
    [
        ("authentication", "PROVIDER_AUTHENTICATION"),
        ("permission", "PROVIDER_AUTHENTICATION"),
        ("configuration", "PROVIDER_CONFIGURATION"),
        ("unsupported_model", "PROVIDER_CONFIGURATION"),
        ("timeout", "PROVIDER_TIMEOUT"),
        ("rate_limit", "PROVIDER_RATE_LIMIT"),
        ("service_unavailable", "PROVIDER_UNAVAILABLE"),
        ("invalid_response", "INVALID_PROVIDER_RESPONSE"),
        ("refused_or_blocked", "INVALID_PROVIDER_RESPONSE"),
        ("unknown_provider_failure", "REGISTRY_OR_INTERNAL_FAILURE"),
        ("a_category_nobody_defined", "REGISTRY_OR_INTERNAL_FAILURE"),
        (None, "REGISTRY_OR_INTERNAL_FAILURE"),
    ],
)
def test_provider_categories_map_to_exception_categories_and_unknowns_fail_closed(
    provider_category: str | None, expected: str
) -> None:
    assert category_for_provider_failure(provider_category).value == expected


# --- routing precedence ---------------------------------------------------------------------


def _business(outcome: BusinessOutcome | str | None) -> SimpleNamespace:
    return SimpleNamespace(outcome=outcome, input_findings=[], rule_results=[])


def _dedup(classification: DuplicateClassification | str | None) -> SimpleNamespace:
    return SimpleNamespace(
        classification=classification,
        reason_codes=("DEDUP_CODE",),
        input_findings=(),
        conflicts=(),
    )


B = BusinessOutcome
D = DuplicateClassification

# Independent expectation for every combination that reaches duplicate classification.
EXPECTED_AFTER_DEDUP = {
    (B.BUSINESS_RULES_PASSED, D.NEW_INVOICE): R.READY_FOR_HUMAN_REVIEW,
    (B.BUSINESS_EXCEPTION, D.NEW_INVOICE): R.BUSINESS_EXCEPTION,
    (B.BUSINESS_RULES_PASSED, D.EXACT_FILE_DUPLICATE): R.DUPLICATE_BLOCKED,
    (B.BUSINESS_EXCEPTION, D.EXACT_FILE_DUPLICATE): R.DUPLICATE_BLOCKED,
    (B.BUSINESS_RULES_PASSED, D.BUSINESS_DUPLICATE): R.DUPLICATE_BLOCKED,
    (B.BUSINESS_EXCEPTION, D.BUSINESS_DUPLICATE): R.DUPLICATE_BLOCKED,
    (B.BUSINESS_RULES_PASSED, D.CONFLICTING_DUPLICATE): R.DUPLICATE_CONFLICT,
    (B.BUSINESS_EXCEPTION, D.CONFLICTING_DUPLICATE): R.DUPLICATE_CONFLICT,
    (B.BUSINESS_RULES_PASSED, D.VERIFICATION_REQUIRED): R.SOURCE_VERIFICATION_REQUIRED,
    (B.BUSINESS_EXCEPTION, D.VERIFICATION_REQUIRED): R.SOURCE_VERIFICATION_REQUIRED,
    (B.BUSINESS_RULES_PASSED, D.IDEMPOTENCY_CONFLICT): R.IDEMPOTENCY_CONFLICT,
    (B.BUSINESS_EXCEPTION, D.IDEMPOTENCY_CONFLICT): R.IDEMPOTENCY_CONFLICT,
    (B.BUSINESS_RULES_PASSED, D.DEDUPLICATION_FAILED): R.RETRYABLE_FAILURE,
    (B.BUSINESS_EXCEPTION, D.DEDUPLICATION_FAILED): R.RETRYABLE_FAILURE,
}


@pytest.mark.parametrize(("pair", "expected"), list(EXPECTED_AFTER_DEDUP.items()))
def test_routing_for_every_business_and_deduplication_combination(
    pair: tuple[BusinessOutcome, DuplicateClassification], expected: RoutingOutcome
) -> None:
    decision = decide(
        RoutingInputs(
            business_report=_business(pair[0]), deduplication_report=_dedup(pair[1])
        )
    )
    assert decision.outcome is expected


def test_the_matrix_covers_every_deduplication_classification_for_both_continuing_outcomes() -> (
    None
):
    assert {pair[1] for pair in EXPECTED_AFTER_DEDUP} == set(DuplicateClassification)
    assert len(EXPECTED_AFTER_DEDUP) == 2 * len(DuplicateClassification)


@pytest.mark.parametrize("dedup", list(DuplicateClassification) + [None, "UNKNOWN", 42])
@pytest.mark.parametrize(
    "outcome", [B.SOURCE_VERIFICATION_REQUIRED, B.VALIDATION_FAILED]
)
def test_a_blocked_business_gate_wins_over_any_deduplication_result(
    outcome: BusinessOutcome, dedup
) -> None:  # noqa: ANN001
    decision = decide(
        RoutingInputs(
            business_report=_business(outcome),
            deduplication_report=None if dedup is None else _dedup(dedup),
        )
    )
    expected = (
        R.SOURCE_VERIFICATION_REQUIRED
        if outcome is B.SOURCE_VERIFICATION_REQUIRED
        else R.PROCESSING_FAILED
    )
    assert decision.outcome is expected


@pytest.mark.parametrize("outcome", [None, "MYSTERY", 7, B.BUSINESS_RULES_PASSED.value])
def test_an_unrecognized_business_outcome_fails_closed_even_with_a_new_invoice(
    outcome,
) -> None:  # noqa: ANN001
    decision = decide(
        RoutingInputs(
            business_report=_business(outcome),
            deduplication_report=_dedup(D.NEW_INVOICE),
        )
    )
    assert decision.outcome is R.PROCESSING_FAILED
    assert decision.exception is not None


@pytest.mark.parametrize("classification", [None, "MYSTERY", 7, D.NEW_INVOICE.value])
def test_an_unrecognized_deduplication_classification_fails_closed(
    classification,
) -> None:  # noqa: ANN001
    decision = decide(
        RoutingInputs(
            business_report=_business(B.BUSINESS_RULES_PASSED),
            deduplication_report=_dedup(classification),
        )
    )
    assert decision.outcome is R.PROCESSING_FAILED


def test_nothing_observed_never_routes_to_ready() -> None:
    assert decide(RoutingInputs()).outcome is R.PROCESSING_FAILED
    assert (
        decide(RoutingInputs(deduplication_report=_dedup(D.NEW_INVOICE))).outcome
        is R.PROCESSING_FAILED
    )
    assert (
        decide(
            RoutingInputs(business_report=_business(B.BUSINESS_RULES_PASSED))
        ).outcome
        is R.PROCESSING_FAILED
    )


def test_ready_for_human_review_is_reachable_by_exactly_one_combination() -> None:
    business_values = [*BusinessOutcome, None, "X"]
    dedup_values = [*DuplicateClassification, None, "X"]
    ready = [
        (b, d)
        for b, d in itertools.product(business_values, dedup_values)
        if decide(
            RoutingInputs(
                business_report=None if b is None else _business(b),
                deduplication_report=None if d is None else _dedup(d),
            )
        ).outcome
        is R.READY_FOR_HUMAN_REVIEW
    ]
    assert ready == [(B.BUSINESS_RULES_PASSED, D.NEW_INVOICE)]


def _failure(
    role: DocumentRole, category: ExceptionCategory, code: str = "X"
) -> DocumentFailure:
    stage = (
        WorkflowStage.INGESTION
        if category is ExceptionCategory.INVALID_OR_UNSUPPORTED_DOCUMENT
        else WorkflowStage.EXTRACTION
    )
    return DocumentFailure(role, stage, category, code)


def test_precedence_component_error_beats_everything() -> None:
    decision = decide(
        RoutingInputs(
            component_error=(WorkflowStage.DEDUPLICATION, "RuntimeError"),
            ingestion_failures=[
                _failure(
                    DocumentRole.CONTRACT,
                    ExceptionCategory.INVALID_OR_UNSUPPORTED_DOCUMENT,
                )
            ],
            provider_failures=[
                _failure(DocumentRole.INVOICE, ExceptionCategory.PROVIDER_TIMEOUT)
            ],
            business_report=_business(B.BUSINESS_RULES_PASSED),
            deduplication_report=_dedup(D.NEW_INVOICE),
        )
    )
    assert decision.outcome is R.PROCESSING_FAILED
    assert "UNEXPECTED_COMPONENT_ERROR" in decision.reason_codes


def test_precedence_ingestion_failure_beats_provider_failure_and_reports() -> None:
    decision = decide(
        RoutingInputs(
            ingestion_failures=[
                _failure(
                    DocumentRole.CONTRACT,
                    ExceptionCategory.INVALID_OR_UNSUPPORTED_DOCUMENT,
                )
            ],
            provider_failures=[
                _failure(DocumentRole.INVOICE, ExceptionCategory.PROVIDER_TIMEOUT)
            ],
            business_report=_business(B.BUSINESS_RULES_PASSED),
            deduplication_report=_dedup(D.NEW_INVOICE),
        )
    )
    assert decision.outcome is R.PROCESSING_FAILED
    assert (
        decision.exception.category is ExceptionCategory.INVALID_OR_UNSUPPORTED_DOCUMENT
    )


def test_precedence_provider_failure_beats_business_and_deduplication_results() -> None:
    decision = decide(
        RoutingInputs(
            provider_failures=[
                _failure(DocumentRole.INVOICE, ExceptionCategory.PROVIDER_RATE_LIMIT)
            ],
            business_report=_business(B.BUSINESS_RULES_PASSED),
            deduplication_report=_dedup(D.NEW_INVOICE),
        )
    )
    assert decision.outcome is R.RETRYABLE_FAILURE


def test_precedence_one_non_retryable_provider_failure_makes_the_whole_failure_non_retryable() -> (
    None
):
    for order in (
        [DocumentRole.CONTRACT, DocumentRole.INVOICE],
        [DocumentRole.INVOICE, DocumentRole.CONTRACT],
    ):
        failures = [
            _failure(order[0], ExceptionCategory.PROVIDER_TIMEOUT, "TIMEOUT"),
            _failure(
                order[1], ExceptionCategory.PROVIDER_CONFIGURATION, "CONFIGURATION"
            ),
        ]
        decision = decide(RoutingInputs(provider_failures=failures))
        assert decision.outcome is R.PROCESSING_FAILED
        assert decision.exception.category is ExceptionCategory.PROVIDER_CONFIGURATION
        assert decision.exception.retryable is False


def test_conflicting_duplicate_wins_over_a_business_exception_and_keeps_its_codes() -> (
    None
):
    h = build_harness()
    h.run(key="1")
    result = h.run(invoice=CONFLICT_AMOUNT, key="2")
    decision = decide(
        RoutingInputs(
            business_report=result.business_report,
            deduplication_report=result.deduplication_report,
        )
    )
    assert decision.outcome is R.DUPLICATE_CONFLICT
    assert "RULE-004:AMOUNT_OVERBILLED" in decision.reason_codes
    assert "CONFLICT_TOTAL_AMOUNT" in decision.reason_codes


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        (B.BUSINESS_RULES_PASSED, True),
        (B.BUSINESS_EXCEPTION, True),
        (B.SOURCE_VERIFICATION_REQUIRED, False),
        (B.VALIDATION_FAILED, False),
        ("BUSINESS_RULES_PASSED", False),
        (None, False),
    ],
)
def test_duplicate_classification_runs_only_after_the_business_gate_passed_both_documents(
    outcome,
    expected: bool,  # noqa: ANN001
) -> None:
    assert may_continue_to_deduplication(_business(outcome)) is expected
    assert may_continue_to_deduplication(None) is False


# --- result and review item invariants -----------------------------------------------------


def _rebuild(result: WorkflowResult, **overrides) -> WorkflowResult:  # noqa: ANN003
    fields = {name: getattr(result, name) for name in WorkflowResult.model_fields}
    fields.update(overrides)
    return WorkflowResult(**fields)


@pytest.fixture(scope="module")
def ready_and_friends() -> dict[str, WorkflowResult]:
    h = build_harness()
    return {
        "ready": h.run(key="r"),
        "exception": h.run(invoice=OVERBILLED, key="e"),
        "duplicate": h.run(key="d"),
        "replay": h.run(key="r"),
    }


def test_a_consistent_result_rebuilds_unchanged(
    ready_and_friends: dict[str, WorkflowResult],
) -> None:
    for result in ready_and_friends.values():
        assert _rebuild(result) == result


@pytest.mark.parametrize(
    ("which", "overrides"),
    [
        ("ready", {"routing_outcome": R.SOURCE_VERIFICATION_REQUIRED}),
        ("ready", {"routing_outcome": R.BUSINESS_EXCEPTION}),
        ("ready", {"routing_outcome": R.DUPLICATE_BLOCKED}),
        ("ready", {"routing_outcome": R.DUPLICATE_CONFLICT}),
        ("ready", {"business_report": None}),
        ("ready", {"deduplication_report": None}),
        ("exception", {"routing_outcome": R.READY_FOR_HUMAN_REVIEW}),
        ("duplicate", {"routing_outcome": R.READY_FOR_HUMAN_REVIEW}),
        ("ready", {"retry_eligible": True}),
        ("ready", {"review_item_id": None, "review_item_created": False}),
        ("ready", {"review_item_created": False}),
        ("ready", {"request_fingerprint": None}),
        ("ready", {"exception": None, "routing_outcome": R.PROCESSING_FAILED}),
        ("duplicate", {"review_item_id": "forged-item", "review_item_created": True}),
        ("replay", {"original_workflow_execution_id": None}),
        ("replay", {"review_item_created": True}),
        ("replay", {"idempotency_outcome": "FIRST_EXECUTION"}),
        ("ready", {"final_state": S.DEDUPLICATION_COMPLETED}),
        ("ready", {"reason_codes": ()}),
    ],
)
def test_the_result_model_rejects_inconsistent_combinations(
    ready_and_friends: dict[str, WorkflowResult], which: str, overrides: dict
) -> None:
    from awre.workflows import WorkflowIdempotencyOutcome

    overrides = dict(overrides)
    if overrides.get("idempotency_outcome") == "FIRST_EXECUTION":
        overrides["idempotency_outcome"] = WorkflowIdempotencyOutcome.FIRST_EXECUTION
    with pytest.raises(ValidationError):
        _rebuild(ready_and_friends[which], **overrides)


def test_the_result_model_rejects_broken_event_sequences(
    ready_and_friends: dict[str, WorkflowResult],
) -> None:
    ready = ready_and_friends["ready"]
    with pytest.raises(ValidationError):
        _rebuild(
            ready, events=ready.events[:-1]
        )  # last event must be the routing event
    gapped = (*ready.events[:2], ready.events[3], *ready.events[4:])
    with pytest.raises(ValidationError):
        _rebuild(ready, events=gapped)


@pytest.mark.parametrize("flag", ["financial_approval", "payment_action"])
def test_wf_035_approval_and_payment_flags_cannot_be_true(
    ready_and_friends: dict[str, WorkflowResult], flag: str
) -> None:
    with pytest.raises(ValidationError):
        _rebuild(ready_and_friends["ready"], **{flag: True})


def test_review_items_cannot_be_built_for_outcomes_that_need_no_person() -> None:
    h = build_harness()
    h.run()
    item = h.ledger.review_items()[0]
    fields = {name: getattr(item, name) for name in ReviewItem.model_fields}
    for outcome in (
        R.DUPLICATE_BLOCKED,
        R.IDEMPOTENT_REPLAY,
        R.RETRYABLE_FAILURE,
        R.PROCESSING_FAILED,
    ):
        with pytest.raises(ValidationError):
            ReviewItem(**{**fields, "routing_outcome": outcome})
    for flag in ("financial_approval", "payment_action"):
        with pytest.raises(ValidationError):
            ReviewItem(**{**fields, flag: True})
    with pytest.raises(ValidationError):
        ReviewItem(**{**fields, "recommendation_only": False})


def test_events_report_whether_they_transitioned(
    ready_and_friends: dict[str, WorkflowResult],
) -> None:
    events = ready_and_friends["ready"].events
    assert [event.transitioned for event in events] == [
        False,
        True,
        False,
        True,
        False,
        True,
        True,
        True,
        True,
    ]


# --- ledger ---------------------------------------------------------------------------------


def test_the_ledger_stores_an_entry_and_its_review_item_together_and_first_writer_wins() -> (
    None
):
    h = build_harness()
    first = h.run(key="a")
    second = h.run(invoice=OVERBILLED, key="b")
    item = h.ledger.review_items()[0]
    ledger = InMemoryWorkflowLedger()

    one = LedgerEntry(
        idempotency_key="k", request_fingerprint=first.request_fingerprint, result=first
    )
    other = LedgerEntry(
        idempotency_key="k",
        request_fingerprint=second.request_fingerprint,
        result=second,
    )
    assert ledger.get("k") is None
    created = ledger.commit(one, item)
    assert created.created is True
    assert ledger.review_item_count() == 1
    again = ledger.commit(other, item)
    assert again.created is False
    assert again.entry == one  # the original is returned, not the newcomer
    assert ledger.get("k") == one
    assert (ledger.entry_count(), ledger.review_item_count()) == (1, 1)


def test_a_ledger_commit_without_a_review_item_stores_only_the_entry() -> None:
    result = build_harness().run(key="a")
    ledger = InMemoryWorkflowLedger()
    ledger.commit(
        LedgerEntry(
            idempotency_key="k",
            request_fingerprint=result.request_fingerprint,
            result=result,
        ),
        None,
    )
    assert (ledger.entry_count(), ledger.review_item_count()) == (1, 0)


def test_concurrent_ledger_commits_for_one_key_store_exactly_one_entry_and_one_review_item() -> (
    None
):
    h = build_harness()
    result = h.run(key="a")
    item = h.ledger.review_items()[0]
    ledger = InMemoryWorkflowLedger()
    barrier = threading.Barrier(20)
    outcomes = []

    def worker() -> None:
        barrier.wait(timeout=10)
        outcomes.append(
            ledger.commit(
                LedgerEntry(
                    idempotency_key="k",
                    request_fingerprint=result.request_fingerprint,
                    result=result,
                ),
                item,
            )
        )

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sum(1 for o in outcomes if o.created) == 1
    assert len(outcomes) == 20
    assert (ledger.entry_count(), ledger.review_item_count()) == (1, 1)


# --- offline providers and policy versions ---------------------------------------------------


def _request(kind: DocumentKind) -> ProviderRequest:
    return ProviderRequest(
        kind=kind,
        document_text="text",
        prompt_version="v",
        system_instruction="s",
        user_prompt="u",
        response_schema={},
        max_output_tokens=1,
    )


def test_scripted_by_kind_provider_routes_by_kind_and_never_guesses() -> None:
    contract = ScriptedMockProvider({"who": "contract"})
    invoice = ScriptedMockProvider({"who": "invoice"})
    provider = ScriptedByKindProvider(
        {DocumentKind.CONTRACT: contract, DocumentKind.INVOICE: invoice}
    )
    assert '"contract"' in provider.generate(_request(DocumentKind.CONTRACT)).raw_text
    assert '"invoice"' in provider.generate(_request(DocumentKind.INVOICE)).raw_text
    assert provider.generate(_request(DocumentKind.INVOICE)).mock_generated is True
    with pytest.raises(KeyError):
        ScriptedByKindProvider({DocumentKind.CONTRACT: contract}).generate(
            _request(DocumentKind.INVOICE)
        )


def test_failing_and_raw_scripted_providers_are_labeled_mock_and_behave_as_named() -> (
    None
):
    error = TimeoutError_("simulated")
    with pytest.raises(TimeoutError_):
        FailingScriptedProvider(error).generate(_request(DocumentKind.INVOICE))
    raw = RawResponseProvider("garbage").generate(_request(DocumentKind.INVOICE))
    assert (raw.raw_text, raw.mock_generated, raw.mode) == ("garbage", True, "mock")
    assert (
        RawResponseProvider(None).generate(_request(DocumentKind.INVOICE)).raw_text
        is None
    )


def test_policy_versions_are_exposed_by_the_existing_services() -> None:
    assert BusinessValidationService().policy_version == "business-policy-v1"
    h = build_harness()
    assert isinstance(h.dedup, DeduplicationService)
    assert h.dedup.policy_version == "dedup-policy-v1"
    assert MATCHING  # the fixture constants are importable for the workflow tests
