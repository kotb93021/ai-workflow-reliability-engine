"""Durable persistence through the full workflow (PER-004 to PER-007, PER-012 to PER-023, PER-027 to
PER-032, PER-035 to PER-037).

Real SQLite files and the real pipeline, business, deduplication and workflow code. Only the
provider boundary and the named fault points are replaced. Expected values are literals and
fixture-derived hashes; database state is read by an independent plain-SQL connection.
"""

from __future__ import annotations

import dataclasses
import json
import sqlite3
import time
from pathlib import Path

import pytest
from tests.dedup_helpers import independent_sha256
from tests.persistence_helpers import (
    EMPTY_COUNTS,
    build_persistent_harness,
    count,
    query,
    raw_reader,
    table_counts,
)
from tests.workflow_helpers import (
    CONFLICT_AMOUNT,
    CONTRACT,
    MATCHING,
    MATCHING_PDF,
    OTHER_INVOICE,
    OVERBILLED,
    REISSUED,
    UNVERIFIED_CONTRACT,
    SwitchableProvider,
    build_harness,
)

from awre.business import DEFAULT_POLICY, BusinessValidationService
from awre.deduplication import DEFAULT_DEDUP_POLICY
from awre.persistence import (
    AFTER_COMMIT,
    AFTER_DEDUP_RESULT,
    AFTER_INVOICE_REGISTRATION,
    AFTER_REVIEW_ITEM,
    AFTER_WORKFLOW_RESULT,
    BEFORE_COMMIT,
    BEFORE_INVOICE_REGISTRATION,
    FAULT_POINTS,
    CommitOutcomeUncertainError,
    Database,
    FaultInjector,
    TransactionRolledBackError,
    open_stores,
)
from awre.workflows import WorkflowPolicy
from awre.workflows.states import RoutingOutcome as R

ONE_REVIEW_CASE = {
    "invoice_records": 1,
    "deduplication_executions": 1,
    "workflow_executions": 1,
    "workflow_events": 9,
    "review_items": 1,
}
STAGE_ORDER = [
    ("INGESTION", "contract"),
    ("INGESTION", "invoice"),
    ("EXTRACTION", "contract"),
    ("EXTRACTION", "invoice"),
    ("SOURCE_VERIFICATION", "contract"),
    ("SOURCE_VERIFICATION", "invoice"),
    ("BUSINESS_VALIDATION", None),
    ("DEDUPLICATION", None),
    ("ROUTING", None),
]


def reopen(path: Path, provider: SwitchableProvider, **kwargs):  # noqa: ANN003, ANN201
    """Fresh connection, fresh stores, fresh services over the same file (a simulated restart)."""

    return build_persistent_harness(path, provider=provider, **kwargs)


def integrity_is_clean(path: Path) -> None:
    assert Database(path).check_integrity().clean
    with raw_reader(path) as conn:
        assert [r[0] for r in conn.execute("PRAGMA integrity_check")] == ["ok"]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


# ------------------------------------------------------------------ PER-005 to PER-007


def test_per_005_a_terminal_result_persists_and_reloads_equal(tmp_path: Path) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    original = h.run(key="submission-1")
    assert original.routing_outcome is R.READY_FOR_HUMAN_REVIEW
    stores.close()

    row = query(path, "SELECT * FROM workflow_executions")[0]
    assert row["idempotency_key"] == "submission-1"
    assert row["routing_outcome"] == "READY_FOR_HUMAN_REVIEW"
    assert row["final_state"] == "ROUTED"
    assert row["workflow_execution_id"] == original.workflow_execution_id
    assert row["contract_sha256"] == independent_sha256(CONTRACT)
    assert row["invoice_sha256"] == independent_sha256(MATCHING)
    assert (
        row["workflow_policy_version"],
        row["business_policy_version"],
        row["dedup_policy_version"],
    ) == (
        "workflow-policy-v1",
        "business-policy-v1",
        "dedup-policy-v1",
    )
    assert (
        row["retry_eligible"],
        row["financial_approval"],
        row["payment_action"],
    ) == (0, 0, 0)

    h2, stores2 = reopen(path, h.provider)
    try:
        entry = h2.ledger.get("submission-1")
    finally:
        stores2.close()
    assert entry is not None
    assert entry.result == original
    assert entry.idempotency_key == "submission-1"
    assert entry.request_fingerprint == original.request_fingerprint


def test_per_006_a_review_item_persists_is_linked_and_reloads_equal(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    h.run(key="first")
    result = h.run(invoice=CONFLICT_AMOUNT, key="second")
    before = h.ledger.review_items()
    stores.close()
    assert result.routing_outcome is R.DUPLICATE_CONFLICT

    rows = query(
        path,
        "SELECT r.review_item_id, r.workflow_execution_id, r.routing_outcome, r.recommendation_only, "
        "r.financial_approval, r.payment_action, w.review_item_id AS linked, w.idempotency_key "
        "FROM review_items r JOIN workflow_executions w ON w.workflow_execution_id = r.workflow_execution_id "
        "ORDER BY r.rowid",
    )
    assert [r["routing_outcome"] for r in rows] == [
        "READY_FOR_HUMAN_REVIEW",
        "DUPLICATE_CONFLICT",
    ]
    assert [r["idempotency_key"] for r in rows] == ["first", "second"]
    assert all(r["review_item_id"] == r["linked"] for r in rows)
    assert rows[1]["review_item_id"] == result.review_item_id
    assert [
        (r["recommendation_only"], r["financial_approval"], r["payment_action"])
        for r in rows
    ] == [(1, 0, 0)] * 2
    document = json.loads(
        query(
            path,
            "SELECT item_json FROM review_items WHERE review_item_id = ?",
            (result.review_item_id,),
        )[0][0]
    )
    assert document["workflow_execution_id"] == result.workflow_execution_id

    h2, stores2 = reopen(path, h.provider)
    try:
        after = h2.ledger.review_items()
    finally:
        stores2.close()
    assert after == before
    assert len(after) == 2


def test_per_007_events_persist_in_order_with_consecutive_sequences(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    original = h.run(key="first")
    stores.close()

    rows = query(
        path, "SELECT sequence, stage, subject FROM workflow_events ORDER BY sequence"
    )
    assert [r["sequence"] for r in rows] == list(range(1, 10))
    assert [(r["stage"], r["subject"]) for r in rows] == STAGE_ORDER

    h2, stores2 = reopen(path, h.provider)
    try:
        loaded = h2.ledger.get("first").result
    finally:
        stores2.close()
    assert [e.sequence for e in loaded.events] == list(range(1, 10))
    assert [
        (e.stage.value, None if e.subject is None else e.subject.value)
        for e in loaded.events
    ] == STAGE_ORDER
    assert loaded.events == original.events


# ------------------------------------------------------------------ PER-012 to PER-014


def test_per_012_an_exact_file_duplicate_is_classified_after_a_reopen(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    first = h.run(key="submission-1")
    stores.close()

    h2, stores2 = reopen(path, h.provider)
    second = h2.run(key="submission-2")
    stores2.close()

    assert second.routing_outcome is R.DUPLICATE_BLOCKED
    assert second.deduplication_report.classification.value == "EXACT_FILE_DUPLICATE"
    assert "IDENTICAL_CONTENT_HASH" in second.reason_codes
    assert (
        second.deduplication_report.existing_record_id
        == first.deduplication_report.registered_record_id
    )
    assert second.review_item_id is None
    counts = table_counts(path)
    assert counts["invoice_records"] == 1
    assert counts["review_items"] == 1
    assert counts["workflow_executions"] == 2
    assert counts["deduplication_executions"] == 2
    integrity_is_clean(path)


@pytest.mark.parametrize("duplicate", [REISSUED, MATCHING_PDF])
def test_per_013_a_business_duplicate_is_classified_after_a_reopen(
    tmp_path: Path, duplicate: str
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    h.run(key="submission-1")
    stores.close()

    h2, stores2 = reopen(path, h.provider)
    second = h2.run(invoice=duplicate, key="submission-2")
    stores2.close()

    assert second.routing_outcome is R.DUPLICATE_BLOCKED
    assert second.deduplication_report.classification.value == "BUSINESS_DUPLICATE"
    assert "SAME_BUSINESS_IDENTITY_EQUIVALENT_DATA" in second.reason_codes
    assert count(path, "invoice_records") == 1
    assert count(path, "review_items") == 1


def test_per_014_a_conflicting_duplicate_after_a_reopen_names_the_conflict_and_keeps_the_original(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    first = h.run(key="submission-1")
    stores.close()
    record_before = tuple(query(path, "SELECT * FROM invoice_records")[0])

    h2, stores2 = reopen(path, h.provider)
    second = h2.run(invoice="conflicting-date-invoice-001", key="submission-2")
    stores2.close()

    assert second.routing_outcome is R.DUPLICATE_CONFLICT
    assert [c.field_name for c in second.deduplication_report.conflicts] == [
        "invoice_date"
    ]
    assert "CONFLICT_INVOICE_DATE" in second.reason_codes
    assert (
        second.deduplication_report.existing_record_id
        == first.deduplication_report.registered_record_id
    )
    assert tuple(query(path, "SELECT * FROM invoice_records")[0]) == record_before
    assert query(path, "SELECT invoice_date, total_amount FROM invoice_records")[0][
        :
    ] == ("2026-02-01", "1250.00")
    counts = table_counts(path)
    assert (
        counts["invoice_records"],
        counts["review_items"],
        counts["workflow_executions"],
    ) == (1, 2, 2)
    # The conflict's review item points at the original record.
    linked = query(
        path,
        "SELECT existing_record_id, duplicate_classification FROM review_items ORDER BY rowid",
    )[1]
    assert (linked[0], linked[1]) == (
        first.deduplication_report.registered_record_id,
        "CONFLICTING_DUPLICATE",
    )


# ------------------------------------------------------------------ PER-015 to PER-018, PER-029


def test_per_015_and_029_the_same_key_replays_after_a_reopen_without_a_provider_call(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    original = h.run(key="replay-key")
    calls = h.provider.call_count
    assert calls == 2
    stores.close()
    before = table_counts(path)

    provider = SwitchableProvider()

    def forbidden(_kind: object) -> None:
        raise AssertionError("a provider call was made during a replay")

    provider.before_call(forbidden)
    h2, stores2 = build_persistent_harness(path, provider=provider)
    replay = h2.run(key="replay-key")
    stores2.close()

    assert replay.routing_outcome is R.IDEMPOTENT_REPLAY
    assert replay.idempotency_outcome.value == "REPLAYED"
    assert replay.original_workflow_execution_id == original.workflow_execution_id
    assert replay.review_item_created is False
    assert provider.call_count == 0
    assert table_counts(path) == before == ONE_REVIEW_CASE


@pytest.mark.parametrize(
    "outcome_case",
    [
        ("first", {}, R.READY_FOR_HUMAN_REVIEW),
        ("invoice", {"invoice": OVERBILLED}, R.BUSINESS_EXCEPTION),
        ("blocked", {"invoice": "__duplicate__"}, R.DUPLICATE_BLOCKED),
        ("conflict", {"invoice": CONFLICT_AMOUNT}, R.DUPLICATE_CONFLICT),
        (
            "unverified",
            {"contract": UNVERIFIED_CONTRACT},
            R.SOURCE_VERIFICATION_REQUIRED,
        ),
    ],
    ids=lambda case: case[0],
)
def test_per_015_every_stored_terminal_outcome_replays_after_a_reopen(
    tmp_path: Path, outcome_case
) -> None:  # noqa: ANN001
    _, kwargs, expected = outcome_case
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    if outcome_case[0] != "first":
        h.run(key="seed")  # registers INV-2001 so duplicates and conflicts are possible
    if kwargs.get("invoice") == "__duplicate__":
        kwargs = {"invoice": REISSUED}
    original = h.run(key="subject", **kwargs)
    assert original.routing_outcome is expected
    stores.close()
    before = table_counts(path)

    h2, stores2 = reopen(path, SwitchableProvider())
    replay = h2.run(key="subject", **kwargs)
    stored = h2.ledger.get("subject").result
    stores2.close()

    assert replay.routing_outcome is R.IDEMPOTENT_REPLAY
    assert replay.original_workflow_execution_id == original.workflow_execution_id
    assert stored == original
    assert h2.provider.call_count == 0
    assert table_counts(path) == before


def test_per_016_the_same_key_with_a_different_invoice_conflicts_after_a_reopen(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    original = h.run(key="shared-key")
    stores.close()
    before = table_counts(path)

    h2, stores2 = reopen(path, SwitchableProvider())
    conflict = h2.run(invoice=OTHER_INVOICE, key="shared-key")
    stored = h2.ledger.get("shared-key").result
    stores2.close()

    assert conflict.routing_outcome is R.IDEMPOTENCY_CONFLICT
    assert conflict.reason_codes == (
        "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST",
        "INVOICE_CHANGED",
    )
    assert conflict.original_workflow_execution_id == original.workflow_execution_id
    assert h2.provider.call_count == 0
    assert stored == original
    assert table_counts(path) == before


def test_per_017_the_same_key_with_a_different_contract_conflicts_after_a_reopen(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    h.run(key="shared-key")
    stores.close()
    before = table_counts(path)

    h2, stores2 = reopen(path, SwitchableProvider())
    conflict = h2.run(contract=UNVERIFIED_CONTRACT, key="shared-key")
    stores2.close()

    assert conflict.routing_outcome is R.IDEMPOTENCY_CONFLICT
    assert conflict.reason_codes == (
        "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST",
        "CONTRACT_CHANGED",
    )
    assert h2.provider.call_count == 0
    assert table_counts(path) == before


@pytest.mark.parametrize(
    ("changed", "code"),
    [
        ("business", "BUSINESS_POLICY_CHANGED"),
        ("dedup", "DEDUP_POLICY_CHANGED"),
        ("workflow", "WORKFLOW_POLICY_CHANGED"),
    ],
)
def test_per_018_the_same_key_under_a_different_policy_conflicts_after_a_reopen(
    tmp_path: Path, changed: str, code: str
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    original = h.run(key="shared-key")
    stores.close()
    before = table_counts(path)

    kwargs = {
        "business": {
            "business": BusinessValidationService(
                dataclasses.replace(DEFAULT_POLICY, version="business-policy-v2")
            )
        },
        "dedup": {
            "dedup_policy": dataclasses.replace(
                DEFAULT_DEDUP_POLICY, version="dedup-policy-v2"
            )
        },
        "workflow": {"workflow_policy": WorkflowPolicy(version="workflow-policy-v2")},
    }[changed]
    h2, stores2 = reopen(path, SwitchableProvider(), **kwargs)
    conflict = h2.run(key="shared-key")
    stored = h2.ledger.get("shared-key").result
    stores2.close()

    assert conflict.routing_outcome is R.IDEMPOTENCY_CONFLICT
    assert conflict.reason_codes == (
        "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST",
        code,
    )
    assert h2.provider.call_count == 0
    assert stored == original
    assert table_counts(path) == before


def test_a_new_key_with_an_existing_invoice_identity_applies_the_duplicate_policy(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    h.run(key="key-a")
    stores.close()

    h2, stores2 = reopen(path, SwitchableProvider())
    second = h2.run(key="key-b")  # a new workflow key, the same invoice
    stores2.close()

    assert second.routing_outcome is R.DUPLICATE_BLOCKED
    assert second.idempotency_outcome.value == "FIRST_EXECUTION"
    assert count(path, "invoice_records") == 1
    # Two separate key namespaces: the invoice-level key is derived from the workflow key.
    keys = [
        r[0]
        for r in query(
            path, "SELECT idempotency_key FROM deduplication_executions ORDER BY rowid"
        )
    ]
    assert (
        len(keys) == 2
        and len(set(keys)) == 2
        and all(k.startswith("wf-") for k in keys)
    )
    assert [
        r[0]
        for r in query(
            path, "SELECT idempotency_key FROM workflow_executions ORDER BY rowid"
        )
    ] == ["key-a", "key-b"]


# ------------------------------------------------------------------ PER-019 to PER-023, PER-035


def _fault_run(tmp_path: Path, point: str):  # noqa: ANN202
    path = tmp_path / "awre.db"
    faults = FaultInjector()
    faults.arm(point)
    h, stores = build_persistent_harness(path, faults=faults)
    result = h.run(key="faulty")
    assert faults.reached[point] == 1  # the fault really fired where claimed
    return path, h, stores, result, faults


ROLLED_BACK = {
    BEFORE_INVOICE_REGISTRATION: ("REGISTRY_FAILURE",),
    AFTER_INVOICE_REGISTRATION: ("REGISTRY_FAILURE",),
    AFTER_DEDUP_RESULT: ("REGISTRY_FAILURE",),
    AFTER_WORKFLOW_RESULT: ("TRANSACTION_ROLLED_BACK", "LEDGER_FAILURE"),
    AFTER_REVIEW_ITEM: ("TRANSACTION_ROLLED_BACK", "LEDGER_FAILURE"),
    BEFORE_COMMIT: ("TRANSACTION_ROLLED_BACK",),
}


@pytest.mark.parametrize("point", list(ROLLED_BACK))
def test_per_019_to_022_and_035_a_failure_before_commit_leaves_no_row_and_a_retry_succeeds(
    tmp_path: Path, point: str
) -> None:
    path, h, stores, result, _ = _fault_run(tmp_path, point)

    assert result.routing_outcome is R.RETRYABLE_FAILURE
    assert result.retry_eligible is True
    assert result.reason_codes[: len(ROLLED_BACK[point])] == ROLLED_BACK[point]
    assert result.review_item_created is False
    # Nothing the run reports claims a registered invoice.
    assert (
        result.deduplication_report is None
        or result.deduplication_report.registered is False
    )
    assert "FAILED_AFTER_REGISTRATION" not in result.reason_codes
    # Independent observation: no row in any table, from a separate connection.
    assert table_counts(path) == EMPTY_COUNTS
    integrity_is_clean(path)

    # A retry with the same key (fault spent) finishes normally.
    retry = h.run(key="faulty")
    stores.close()
    assert retry.routing_outcome is R.READY_FOR_HUMAN_REVIEW
    assert retry.idempotency_outcome.value == "FIRST_EXECUTION"
    assert table_counts(path) == ONE_REVIEW_CASE
    integrity_is_clean(path)


def test_per_022_a_failure_just_before_commit_is_reported_as_rolled_back_not_uncertain(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    faults = FaultInjector()
    faults.arm(BEFORE_COMMIT)
    stores = open_stores(path, faults=faults)
    try:
        with pytest.raises(TransactionRolledBackError):
            with stores.boundary.transaction():
                stores.session.execute(
                    "INSERT INTO schema_migrations VALUES (99, 'probe', ?, 'now')",
                    ("d" * 64,),
                )
        assert not stores.session.conn.in_transaction
    finally:
        stores.close()
    # The rolled-back probe (version 99) is absent; only the real migrations remain.
    assert [r[0] for r in query(path, "SELECT version FROM schema_migrations")] == [
        1,
        2,
        3,
    ]


def test_per_022_a_commit_refused_by_a_deferred_foreign_key_is_reported_as_rolled_back(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    stores = open_stores(path)
    try:
        with pytest.raises(TransactionRolledBackError, match="commit failed"):
            with stores.boundary.transaction():
                # An invoice record whose registering execution does not exist. The deferred foreign
                # key is not checked until COMMIT, and COMMIT must refuse it.
                stores.session.execute(
                    "INSERT INTO invoice_records VALUES ('r', ?, ?, 'd', 'v', 'i', 'n', 'i', 'c', 'USD', "
                    "'1.00', '2026-02-01', 'vr', 'missing-exec', 'k', '[]')",
                    ("1" * 64, "2" * 64),
                )
        assert not stores.session.conn.in_transaction
        assert not stores.boundary.in_transaction
    finally:
        stores.close()
    assert count(path, "invoice_records") == 0


def test_per_023_a_failure_after_commit_is_uncertain_the_rows_are_committed_and_a_retry_replays(
    tmp_path: Path,
) -> None:
    path, h, stores, result, _ = _fault_run(tmp_path, AFTER_COMMIT)
    calls_after_first = h.provider.call_count

    assert result.routing_outcome is R.RETRYABLE_FAILURE
    assert result.reason_codes[0] == "COMMIT_OUTCOME_UNCERTAIN"
    assert result.retry_eligible is True
    assert (
        result.deduplication_report is None
    )  # the response is not trusted to describe the rows
    assert (
        table_counts(path) == ONE_REVIEW_CASE
    )  # but the transaction really did commit

    retry = h.run(key="faulty")
    stores.close()
    assert retry.routing_outcome is R.IDEMPOTENT_REPLAY
    assert retry.idempotency_outcome.value == "REPLAYED"
    assert h.provider.call_count == calls_after_first  # the replay called no provider
    assert (
        table_counts(path) == ONE_REVIEW_CASE
    )  # no second invoice, execution or review item
    assert (
        query(path, "SELECT routing_outcome FROM workflow_executions")[0][0]
        == "READY_FOR_HUMAN_REVIEW"
    )
    integrity_is_clean(path)


def test_per_023_the_uncertain_boundary_error_is_distinct_and_rows_are_committed(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    faults = FaultInjector()
    faults.arm(AFTER_COMMIT)
    stores = open_stores(path, faults=faults)
    try:
        with pytest.raises(CommitOutcomeUncertainError):
            with stores.boundary.transaction():
                stores.session.execute(
                    "INSERT INTO schema_migrations VALUES (99, 'probe', ?, 'now')",
                    ("d" * 64,),
                )
    finally:
        stores.close()
    assert [
        r[0]
        for r in query(path, "SELECT version FROM schema_migrations ORDER BY version")
    ] == [1, 2, 3, 99]


def test_per_035_every_fault_point_has_a_documented_outcome_class(
    tmp_path: Path,
) -> None:
    expected = {
        BEFORE_INVOICE_REGISTRATION: ("rolled back", EMPTY_COUNTS),
        AFTER_INVOICE_REGISTRATION: ("rolled back", EMPTY_COUNTS),
        AFTER_DEDUP_RESULT: ("rolled back", EMPTY_COUNTS),
        AFTER_WORKFLOW_RESULT: ("rolled back", EMPTY_COUNTS),
        AFTER_REVIEW_ITEM: ("rolled back", EMPTY_COUNTS),
        BEFORE_COMMIT: ("rolled back", EMPTY_COUNTS),
        AFTER_COMMIT: ("uncertain", ONE_REVIEW_CASE),
    }
    assert set(expected) == set(FAULT_POINTS)
    for index, point in enumerate(FAULT_POINTS):
        directory = tmp_path / f"case-{index}"
        directory.mkdir()
        path, _, stores, result, _ = _fault_run(directory, point)
        stores.close()
        kind, counts = expected[point]
        assert result.routing_outcome is R.RETRYABLE_FAILURE, point
        codes = set(result.reason_codes)
        assert ("COMMIT_OUTCOME_UNCERTAIN" in codes) == (kind == "uncertain"), point
        assert table_counts(path) == counts, point


def test_a_non_atomic_service_can_leave_a_registered_invoice_without_a_result(
    tmp_path: Path,
) -> None:
    """The reason the finalization boundary exists: without it, fault D strands a registration."""

    path = tmp_path / "awre.db"
    faults = FaultInjector()
    faults.arm(AFTER_WORKFLOW_RESULT)
    h, stores = build_persistent_harness(path, faults=faults, atomic=False)
    result = h.run(key="faulty")
    stores.close()

    assert result.routing_outcome is R.RETRYABLE_FAILURE
    assert (
        "FAILED_AFTER_REGISTRATION" in result.reason_codes
    )  # the ADR-016 recovery path, reported honestly
    counts = table_counts(path)
    assert counts["invoice_records"] == 1  # the registration committed on its own
    assert counts["workflow_executions"] == 0
    assert counts["review_items"] == 0


# ------------------------------------------------------------------ PER-027


def test_per_027_a_closed_connection_is_an_explicit_failure_before_any_provider_call(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    stores.session.conn.close()  # the database becomes unusable underneath the service
    result = h.run(key="k")

    assert result.routing_outcome is R.RETRYABLE_FAILURE
    assert result.reason_codes[0] == "LEDGER_FAILURE"
    assert result.retry_eligible is True
    assert h.provider.call_count == 0
    assert result.review_item_id is None
    stores.session.close()  # idempotent
    assert table_counts(path) == EMPTY_COUNTS


def test_per_027_a_missing_table_rolls_back_the_registration_and_is_never_a_success(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.execute("DROP TABLE workflow_events")  # simulate damage to the schema
    conn.close()

    result = h.run(key="k")
    stores.close()

    assert result.routing_outcome is R.RETRYABLE_FAILURE
    assert result.reason_codes[:2] == ("TRANSACTION_ROLLED_BACK", "LEDGER_FAILURE")
    assert "FAILED_AFTER_REGISTRATION" not in result.reason_codes
    assert count(path, "invoice_records") == 0
    assert count(path, "deduplication_executions") == 0
    assert count(path, "workflow_executions") == 0


# ------------------------------------------------------------------ PER-030


def test_per_030_the_service_without_a_boundary_is_the_unchanged_in_memory_service() -> (
    None
):
    h = build_harness()
    assert h.service._finalization is None  # noqa: SLF001 - the documented default
    first = h.run(key="k1")
    second = h.run(key="k2")
    assert first.routing_outcome is R.READY_FOR_HUMAN_REVIEW
    assert second.routing_outcome is R.DUPLICATE_BLOCKED
    assert h.registry_size() == 1
    assert h.ledger.review_item_count() == 1


# ------------------------------------------------------------------ PER-031


def test_per_031_no_stored_row_or_document_carries_an_approval_or_payment_action(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    h.run(key="1")
    h.run(invoice=CONFLICT_AMOUNT, key="2")
    h.run(invoice=OVERBILLED, key="3")
    h.run(invoice=REISSUED, key="4")
    h.run(contract=UNVERIFIED_CONTRACT, key="5")
    stores.close()

    assert count(path, "workflow_executions") == 5
    assert (
        query(
            path,
            "SELECT COUNT(*) FROM workflow_executions WHERE financial_approval <> 0 OR payment_action <> 0",
        )[0][0]
        == 0
    )
    assert (
        query(
            path,
            "SELECT COUNT(*) FROM review_items WHERE financial_approval <> 0 OR payment_action <> 0 OR recommendation_only <> 1",
        )[0][0]
        == 0
    )
    for table, column in (
        ("workflow_executions", "result_json"),
        ("review_items", "item_json"),
    ):
        for row in query(path, f"SELECT {column} FROM {table}"):  # noqa: S608 - fixed names
            document = json.loads(row[0])
            assert document["financial_approval"] is False
            assert document["payment_action"] is False
    for row in query(path, "SELECT report_json FROM deduplication_executions"):
        document = json.loads(row[0])
        assert (
            document["financial_approval"] is False
            and document["payment_action"] is False
        )
    stored = " ".join(
        r[0] for r in query(path, "SELECT result_json FROM workflow_executions")
    ).lower()
    assert '"financial_approval":true' not in stored


# ------------------------------------------------------------------ PER-032


def test_per_032_no_provider_call_happens_while_a_write_transaction_is_open(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    provider = SwitchableProvider()
    h, stores = build_persistent_harness(path, provider=provider)
    observed: list[tuple[bool, bool]] = []

    def observe(_kind: object) -> None:
        observed.append(
            (stores.session.in_write_transaction, stores.session.conn.in_transaction)
        )

    provider.before_call(observe)
    h.run(key="k1")
    h.run(invoice=CONFLICT_AMOUNT, key="k2")
    assert len(observed) == 4  # two provider calls per submission
    assert observed == [(False, False)] * 4

    # The observer would notice an open transaction: prove it can fail.
    with stores.boundary.transaction():
        observe(None)
    assert observed[-1] == (True, True)
    stores.close()


def test_per_032_the_write_transaction_is_not_open_during_ingestion_or_business_validation(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    states: list[bool] = []
    original = h.business.validate

    def spy(contract, invoice):  # noqa: ANN001, ANN202
        states.append(stores.session.conn.in_transaction)
        return original(contract, invoice)

    h.business.validate = spy  # type: ignore[method-assign]
    h.service._business = h.business  # noqa: SLF001
    h.run(key="k1")
    stores.close()
    assert states == [False]


# ------------------------------------------------------------------ PER-034 (single connection side)


def test_per_034_lock_contention_beyond_the_busy_timeout_is_an_explicit_bounded_failure(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path, busy_timeout_ms=200)
    holder = sqlite3.connect(str(path), isolation_level=None)
    holder.execute(
        "BEGIN IMMEDIATE"
    )  # another writer holds the lock for the whole test
    try:
        started = time.monotonic()
        result = h.run(key="blocked")
        elapsed = time.monotonic() - started
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    assert result.routing_outcome is R.RETRYABLE_FAILURE
    assert result.retry_eligible is True
    assert result.reason_codes[0] == "TRANSACTION_NOT_STARTED"
    assert result.deduplication_report is None
    assert elapsed < 10  # bounded: 200 ms timeout, no unbounded retry loop
    assert table_counts(path) == EMPTY_COUNTS

    after = h.run(key="blocked")  # the lock is gone, the same key now succeeds
    stores.close()
    assert after.routing_outcome is R.READY_FOR_HUMAN_REVIEW
    assert table_counts(path) == ONE_REVIEW_CASE


# ------------------------------------------------------------------ PER-036 and PER-037


SCENARIO = [
    ("k1", {}),
    ("k2", {}),  # exact file duplicate
    ("k3", {"invoice": REISSUED}),  # business duplicate
    ("k4", {"invoice": CONFLICT_AMOUNT}),  # conflict plus business exception
    ("k5", {"invoice": OVERBILLED}),  # new invoice with a business exception
    ("k6", {"invoice": OVERBILLED}),  # resubmitted exception
    ("k1", {}),  # replay
    ("k1", {"invoice": OTHER_INVOICE}),  # key conflict
    ("k7", {"contract": UNVERIFIED_CONTRACT}),  # source verification required
    ("k8", {"invoice": OTHER_INVOICE}),  # a second distinct new invoice
]


def _signature(result) -> tuple:  # noqa: ANN001
    report = result.deduplication_report
    return (
        result.routing_outcome.value,
        result.idempotency_outcome.value,
        result.reason_codes,
        None if report is None else report.classification.value,
        result.review_item_created,
        result.retry_eligible,
        result.exception.category.value if result.exception else None,
        [(e.stage.value, e.outcome) for e in result.events],
    )


def test_per_037_the_in_memory_and_sqlite_backends_give_the_same_outcomes(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    memory = build_harness()
    durable, stores = build_persistent_harness(path)
    for key, kwargs in SCENARIO:
        assert _signature(durable.run(key=key, **kwargs)) == _signature(
            memory.run(key=key, **kwargs)
        ), (key, kwargs)
    assert durable.registry_size() == memory.registry_size()
    assert durable.ledger.review_item_count() == memory.ledger.review_item_count()
    assert durable.ledger.entry_count() == memory.ledger.entry_count()
    stores.close()
    # The independent view agrees with both.
    # Three distinct business identities are ever registered: INV-2001, INV-2009, INV-2002.
    assert count(path, "invoice_records") == memory.registry_size() == 3
    assert count(path, "review_items") == memory.ledger.review_item_count()


def test_per_036_integrity_and_foreign_key_checks_are_clean_after_a_mixed_workload(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    h, stores = build_persistent_harness(path)
    for key, kwargs in SCENARIO:
        h.run(key=key, **kwargs)
    stores.close()
    # And after fault-injected rollbacks on the same file.
    for point in FAULT_POINTS:
        faults = FaultInjector()
        faults.arm(point)
        h2, stores2 = reopen(path, h.provider, faults=faults)
        h2.run(key=f"fault-{point}", invoice=OTHER_INVOICE)
        stores2.close()
    integrity_is_clean(path)
    # Every foreign key points at a real row, checked with plain SQL.
    assert (
        query(
            path,
            "SELECT COUNT(*) FROM workflow_events e LEFT JOIN workflow_executions w ON w.workflow_execution_id = e.workflow_execution_id WHERE w.workflow_execution_id IS NULL",
        )[0][0]
        == 0
    )
    assert (
        query(
            path,
            "SELECT COUNT(*) FROM invoice_records r LEFT JOIN deduplication_executions d ON d.execution_id = r.registered_by_execution_id WHERE d.execution_id IS NULL",
        )[0][0]
        == 0
    )
    # One registered invoice per identity and one review item per review outcome.
    assert (
        query(
            path,
            "SELECT COUNT(*) FROM (SELECT identity_digest FROM invoice_records GROUP BY identity_digest HAVING COUNT(*) > 1)",
        )[0][0]
        == 0
    )
    assert (
        query(
            path,
            "SELECT COUNT(*) FROM workflow_executions WHERE (routing_outcome IN ('READY_FOR_HUMAN_REVIEW','SOURCE_VERIFICATION_REQUIRED','BUSINESS_EXCEPTION','DUPLICATE_CONFLICT')) <> (review_item_id IS NOT NULL)",
        )[0][0]
        == 0
    )
