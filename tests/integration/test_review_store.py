"""Review state storage on real SQLite files (REV-004 to REV-011, API-035 to API-038).

Rows are verified with independent plain SQL through a separate read-only connection. Only the
named fault points are replaced; nothing in the database layer is mocked.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest
from tests.persistence_helpers import (
    build_persistent_harness,
    dump_v1_tables,
    make_v1_database_with_cases,
    query,
    raw_reader,
)
from tests.workflow_helpers import MATCHING, OVERBILLED

from awre.persistence import (
    AFTER_REVIEW_DECISION_INSERT,
    AFTER_REVIEW_STATE_UPDATE,
    FaultInjector,
    open_stores,
)
from awre.persistence.database import Database
from awre.persistence.migrations import MIGRATION_V1, MIGRATIONS
from awre.reviews import (
    InvalidReviewNoteError,
    InvalidReviewTransitionError,
    ReviewDisposition,
    ReviewNotFoundError,
    ReviewStorageError,
    StaleReviewVersionError,
)

#: The published checksum of migration 1, written as a literal. Computed once from the committed
#: version 1 statements (git HEAD of Day 003 Task 001); changing the version 1 statements would
#: change it and make every existing database look tampered with.
PUBLISHED_V1_CHECKSUM = (
    "adc2db137bda5292c8cae7d02c3086da12357be4cd8bc647250b477b8edf6b88"
)


def _create_case(path: Path, *, key: str = "k1", invoice: str = MATCHING) -> str:
    harness, stores = build_persistent_harness(path)
    try:
        result = harness.run(invoice=invoice, key=key)
    finally:
        stores.close()
    assert result.review_item_id is not None
    return result.review_item_id


def _state(path: Path, review_item_id: str) -> tuple[str, int]:
    row = query(
        path,
        "SELECT state, version FROM review_states WHERE review_item_id = ?",
        (review_item_id,),
    )[0]
    return row[0], row[1]


# ------------------------------------------------------------------------------- REV-004, REV-005


def test_rev_004_a_decision_for_an_unknown_review_item_is_an_explicit_not_found(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    stores = open_stores(path)
    try:
        with pytest.raises(ReviewNotFoundError):
            stores.reviews.decide(
                "no-such-item", ReviewDisposition.ACKNOWLEDGE, None, 1
            )
    finally:
        stores.close()
    assert query(path, "SELECT COUNT(*) FROM review_decisions")[0][0] == 0


def test_rev_005_a_decision_updates_the_state_and_appends_one_event_together(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    item = _create_case(path)
    assert _state(path, item) == ("OPEN", 1)

    stores = open_stores(path)
    try:
        outcome = stores.reviews.decide(
            item, ReviewDisposition.ACKNOWLEDGE, "Looked at it.", 1
        )
    finally:
        stores.close()

    assert (outcome.status.state.value, outcome.status.version) == ("ACKNOWLEDGED", 2)
    assert _state(path, item) == ("ACKNOWLEDGED", 2)
    rows = query(
        path,
        "SELECT version, disposition, previous_state, new_state, reviewer_note, actor, "
        "financial_approval, payment_action FROM review_decisions WHERE review_item_id = ?",
        (item,),
    )
    assert [tuple(row) for row in rows] == [
        (
            2,
            "ACKNOWLEDGE",
            "OPEN",
            "ACKNOWLEDGED",
            "Looked at it.",
            "UNAUTHENTICATED_LOCAL_REQUEST",
            0,
            0,
        )
    ]


def test_rev_005_stale_invalid_and_bad_note_decisions_record_nothing(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    item = _create_case(path)
    stores = open_stores(path)
    try:
        stores.reviews.decide(item, ReviewDisposition.CLOSE_CASE, None, 1)
        with pytest.raises(StaleReviewVersionError):
            stores.reviews.decide(item, ReviewDisposition.ACKNOWLEDGE, None, 1)
        with pytest.raises(InvalidReviewTransitionError):
            stores.reviews.decide(
                item, ReviewDisposition.ACKNOWLEDGE, None, 2
            )  # CLOSED is terminal
        with pytest.raises(InvalidReviewNoteError):
            stores.reviews.decide(item, ReviewDisposition.ACKNOWLEDGE, "   ", 2)
    finally:
        stores.close()
    assert _state(path, item) == ("CLOSED", 2)
    assert query(path, "SELECT COUNT(*) FROM review_decisions")[0][0] == 1


@pytest.mark.parametrize(
    "point", [AFTER_REVIEW_DECISION_INSERT, AFTER_REVIEW_STATE_UPDATE]
)
def test_api_036_a_failure_between_the_insert_and_the_update_rolls_back_both(
    tmp_path: Path, point: str
) -> None:
    path = tmp_path / "awre.db"
    item = _create_case(path)
    faults = FaultInjector()
    faults.arm(point)
    stores = open_stores(path, faults=faults)
    try:
        with pytest.raises(ReviewStorageError):
            stores.reviews.decide(item, ReviewDisposition.ACKNOWLEDGE, None, 1)
        assert not stores.session.conn.in_transaction
    finally:
        stores.close()
    assert faults.reached[point] == 1  # the fault fired where claimed
    assert _state(path, item) == ("OPEN", 1)
    assert query(path, "SELECT COUNT(*) FROM review_decisions")[0][0] == 0

    retry = open_stores(
        path
    )  # the same decision then succeeds: nothing was half-recorded
    try:
        assert (
            retry.reviews.decide(
                item, ReviewDisposition.ACKNOWLEDGE, None, 1
            ).status.version
            == 2
        )
    finally:
        retry.close()


# ----------------------------------------------------------------------------------------- REV-006


def test_rev_006_decision_history_is_append_only_in_the_database_itself(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    item = _create_case(path)
    stores = open_stores(path)
    try:
        stores.reviews.decide(item, ReviewDisposition.ACKNOWLEDGE, None, 1)
    finally:
        stores.close()

    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute("UPDATE review_decisions SET reviewer_note = 'rewritten'")
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            conn.execute("DELETE FROM review_decisions")
    finally:
        conn.close()
    assert query(path, "SELECT COUNT(*) FROM review_decisions")[0][0] == 1


# ----------------------------------------------------------------------------------------- REV-007


@pytest.mark.parametrize(
    ("column", "value"),
    [("actor", "alice@example.com"), ("financial_approval", 1), ("payment_action", 1)],
)
def test_rev_007_the_database_refuses_an_identity_claim_or_an_approval_flag(
    tmp_path: Path, column: str, value: object
) -> None:
    path = tmp_path / "awre.db"
    item = _create_case(path)
    values = {
        "decision_id": "d1",
        "review_item_id": item,
        "version": 2,
        "disposition": "ACKNOWLEDGE",
        "previous_state": "OPEN",
        "new_state": "ACKNOWLEDGED",
        "reviewer_note": None,
        "decided_at": "2026-12-20T00:00:00.000+00:00",
        "actor": "UNAUTHENTICATED_LOCAL_REQUEST",
        "financial_approval": 0,
        "payment_action": 0,
    }
    values[column] = value  # type: ignore[assignment]
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                f"INSERT INTO review_decisions ({', '.join(values)}) VALUES ({', '.join('?' for _ in values)})",
                tuple(values.values()),
            )
    finally:
        conn.close()
    assert query(path, "SELECT COUNT(*) FROM review_decisions")[0][0] == 0


# ----------------------------------------------------------------------------------------- REV-008


def test_rev_008_decisions_leave_the_workflow_evidence_byte_identical(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    item = _create_case(path)
    before = dump_v1_tables(path)
    assert (
        before["review_items"]
        and before["workflow_executions"]
        and before["invoice_records"]
    )

    stores = open_stores(path)
    try:
        for disposition, version in (
            (ReviewDisposition.ACKNOWLEDGE, 1),
            (ReviewDisposition.REQUEST_CORRECTION, 2),
            (ReviewDisposition.CLOSE_CASE, 3),
        ):
            stores.reviews.decide(item, disposition, None, version)
    finally:
        stores.close()

    assert dump_v1_tables(path) == before
    assert _state(path, item) == ("CLOSED", 4)
    assert [
        r[0]
        for r in query(path, "SELECT new_state FROM review_decisions ORDER BY version")
    ] == [
        "ACKNOWLEDGED",
        "CORRECTION_REQUESTED",
        "CLOSED",
    ]


# ----------------------------------------------------------------------------------------- REV-009


def test_rev_009_the_published_version_1_migration_is_unchanged() -> None:
    assert MIGRATIONS[0] is MIGRATION_V1
    assert MIGRATION_V1.checksum == PUBLISHED_V1_CHECKSUM
    assert [m.version for m in MIGRATIONS] == [1, 2, 3]


# ------------------------------------------------------------------------------ REV-010, REV-011


def test_rev_010_a_version_1_database_upgrades_in_place_with_its_data_preserved(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    outcomes = make_v1_database_with_cases(path)
    assert outcomes == [
        "READY_FOR_HUMAN_REVIEW",
        "BUSINESS_EXCEPTION",
        "DUPLICATE_CONFLICT",
    ]
    assert (
        query(path, "SELECT MAX(version) FROM schema_migrations")[0][0] == 1
    )  # still version 1
    assert "review_states" not in {
        r[0] for r in query(path, "SELECT name FROM sqlite_master WHERE type='table'")
    }
    before = dump_v1_tables(path)
    assert len(before["review_items"]) == 3

    assert Database(path).initialize() == 3  # upgrade in place

    assert dump_v1_tables(path) == before  # nothing lost, nothing changed
    assert [
        tuple(r)
        for r in query(
            path, "SELECT version, name FROM schema_migrations ORDER BY version"
        )
    ] == [
        (1, "initial persistence schema"),
        (2, "review state and decision history"),
        (3, "extraction provenance"),
    ]
    item_ids = [
        r[0]
        for r in query(path, "SELECT review_item_id FROM review_items ORDER BY rowid")
    ]
    states = query(
        path, "SELECT review_item_id, state, version FROM review_states ORDER BY rowid"
    )
    assert [tuple(r) for r in states] == [(item_id, "OPEN", 1) for item_id in item_ids]
    assert query(path, "SELECT COUNT(*) FROM review_decisions")[0][0] == 0
    with raw_reader(path) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

    # Upgrading again changes nothing, and decisions work on the migrated data.
    assert Database(path).initialize() == 3
    stores = open_stores(path)
    try:
        assert (
            stores.reviews.decide(
                item_ids[1], ReviewDisposition.CLOSE_CASE, None, 1
            ).status.version
            == 2
        )
    finally:
        stores.close()


def test_rev_011_a_review_item_created_after_the_upgrade_starts_open_at_version_1(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    make_v1_database_with_cases(path)
    assert Database(path).initialize() == 3
    old_items = {r[0] for r in query(path, "SELECT review_item_id FROM review_items")}

    new_item = _create_case(
        path, key="after-upgrade", invoice=OVERBILLED
    )  # a new case: BUSINESS_EXCEPTION
    assert new_item not in old_items
    assert _state(path, new_item) == ("OPEN", 1)
    assert query(path, "SELECT COUNT(*) FROM review_states")[0][0] == len(old_items) + 1
    assert (
        query(path, "SELECT COUNT(*) FROM review_states")[0][0]
        == query(path, "SELECT COUNT(*) FROM review_items")[0][0]
    )


# ------------------------------------------------------------------------------------- concurrency


def test_api_035_concurrent_decisions_with_the_same_expected_version_record_exactly_one(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    item = _create_case(path)
    workers = 8
    barrier = threading.Barrier(workers)
    results: list[str] = []
    lock = threading.Lock()

    def worker(index: int) -> None:
        stores = open_stores(path)  # each thread owns its own session
        try:
            barrier.wait()
            disposition = (
                ReviewDisposition.ACKNOWLEDGE
                if index % 2
                else ReviewDisposition.REQUEST_CORRECTION
            )
            try:
                stores.reviews.decide(item, disposition, None, 1)
                outcome = "recorded"
            except StaleReviewVersionError:
                outcome = "stale"
            except Exception as error:  # noqa: BLE001 - recorded so the assertion below shows it
                outcome = f"unexpected:{type(error).__name__}"
        finally:
            stores.close()
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert sorted(results) == ["recorded"] + ["stale"] * (workers - 1)
    assert query(path, "SELECT COUNT(*) FROM review_decisions")[0][0] == 1
    assert _state(path, item)[1] == 2
    with raw_reader(path) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
