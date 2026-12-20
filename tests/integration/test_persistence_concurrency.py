"""Concurrent submissions against one SQLite file (PER-024 to PER-026, PER-034).

Each worker thread opens its own connection, stores and services (one connection per thread).
Only the provider boundary is replaced. A barrier inside the provider forces every worker to
finish its pre-transaction idempotency read before any worker can write, so every worker sees
"no stored result" and the race is decided inside the write transaction, not by timing luck.

Tested scope: threads in one process sharing one database file. Not tested: multiple hosts,
network filesystems, or an unbounded number of writers.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from tests.dedup_helpers import independent_sha256
from tests.persistence_helpers import build_persistent_harness, query, table_counts
from tests.workflow_helpers import (
    CONTRACT,
    MATCHING,
    OTHER_INVOICE,
    OVERBILLED,
    UNDERBILLED,
    SwitchableProvider,
)

from awre.persistence import Database
from awre.workflows.states import RoutingOutcome as R

WORKERS = 4
ROUNDS = 3


def race(
    path: Path, jobs: list[dict[str, Any]]
) -> tuple[list[Any], list[SwitchableProvider]]:
    """Run each job (kwargs for ``Harness.run``) on its own thread, connection and provider."""

    Database(path).initialize()  # migrations run once, before the race
    barrier = threading.Barrier(len(jobs), timeout=60)
    providers = [SwitchableProvider() for _ in jobs]
    waited: dict[int, bool] = {}

    def make_hook(index: int) -> Callable[[object], None]:
        def hook(_kind: object) -> None:
            if not waited.get(index):
                waited[index] = True
                barrier.wait()  # every worker has read the ledger (a miss) before anyone writes

        return hook

    def work(index: int) -> Any:
        providers[index].before_call(make_hook(index))
        harness, stores = build_persistent_harness(path, provider=providers[index])
        try:
            return harness.run(**jobs[index])
        finally:
            stores.close()

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = [pool.submit(work, i) for i in range(len(jobs))]
        results = [
            future.result(timeout=120) for future in futures
        ]  # an exception here fails the test
    return results, providers


def assert_database_is_sound(path: Path) -> None:
    assert Database(path).check_integrity().clean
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
            "SELECT COUNT(*) FROM (SELECT workflow_execution_id FROM review_items GROUP BY workflow_execution_id HAVING COUNT(*) > 1)",
        )[0][0]
        == 0
    )


@pytest.mark.parametrize("round_number", range(ROUNDS))
def test_per_024_concurrent_identical_requests_with_one_key_store_one_of_everything(
    tmp_path: Path, round_number: int
) -> None:
    path = tmp_path / f"awre-{round_number}.db"
    results, providers = race(path, [{"key": "same-key"} for _ in range(WORKERS)])

    outcomes = sorted(r.routing_outcome.value for r in results)
    assert outcomes == sorted(
        ["READY_FOR_HUMAN_REVIEW"] + ["IDEMPOTENT_REPLAY"] * (WORKERS - 1)
    )
    winner = next(r for r in results if r.routing_outcome is R.READY_FOR_HUMAN_REVIEW)
    assert winner.idempotency_outcome.value == "FIRST_EXECUTION"
    for replay in (r for r in results if r.routing_outcome is R.IDEMPOTENT_REPLAY):
        assert replay.original_workflow_execution_id == winner.workflow_execution_id
        assert replay.review_item_created is False

    assert table_counts(path) == {
        "invoice_records": 1,
        "deduplication_executions": 1,
        "workflow_executions": 1,
        "workflow_events": 9,
        "review_items": 1,
    }
    assert (
        query(path, "SELECT workflow_execution_id FROM workflow_executions")[0][0]
        == winner.workflow_execution_id
    )
    # Known limitation, observed rather than hidden: the barrier forced every worker past the
    # first idempotency read, so every worker called the provider (2 calls each). Durable
    # idempotency makes the *result* single, it does not prevent concurrent provider calls.
    assert sum(p.call_count for p in providers) == 2 * WORKERS
    assert_database_is_sound(path)


DIFFERENT_INVOICES = [MATCHING, OVERBILLED, OTHER_INVOICE, UNDERBILLED]


@pytest.mark.parametrize("round_number", range(ROUNDS))
def test_per_025_concurrent_different_requests_with_one_key_store_one_and_conflict_the_rest(
    tmp_path: Path, round_number: int
) -> None:
    path = tmp_path / f"awre-{round_number}.db"
    jobs = [{"key": "shared-key", "invoice": invoice} for invoice in DIFFERENT_INVOICES]
    results, _ = race(path, jobs)

    stored_outcomes = {R.READY_FOR_HUMAN_REVIEW, R.BUSINESS_EXCEPTION}
    winners = [
        (job, r)
        for job, r in zip(jobs, results, strict=True)
        if r.routing_outcome in stored_outcomes
    ]
    losers = [r for r in results if r.routing_outcome is R.IDEMPOTENCY_CONFLICT]
    assert len(winners) == 1
    assert len(losers) == WORKERS - 1
    winner_job, winner = winners[0]
    for loser in losers:
        assert loser.idempotency_outcome.value == "KEY_CONFLICT"
        assert loser.reason_codes[0] == "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST"
        assert loser.original_workflow_execution_id == winner.workflow_execution_id
        assert loser.review_item_created is False

    # Exactly the winner's request is stored, and only the winner's invoice is registered.
    rows = query(
        path,
        "SELECT workflow_execution_id, invoice_sha256, contract_sha256 FROM workflow_executions",
    )
    assert len(rows) == 1
    assert rows[0]["workflow_execution_id"] == winner.workflow_execution_id
    assert rows[0]["invoice_sha256"] == independent_sha256(winner_job["invoice"])
    assert rows[0]["contract_sha256"] == independent_sha256(CONTRACT)
    counts = table_counts(path)
    assert (
        counts["invoice_records"],
        counts["deduplication_executions"],
        counts["review_items"],
    ) == (1, 1, 1)
    registered = query(path, "SELECT content_sha256 FROM invoice_records")[0][0]
    assert registered == independent_sha256(winner_job["invoice"])
    assert_database_is_sound(path)


@pytest.mark.parametrize("round_number", range(ROUNDS))
def test_per_026_concurrent_different_keys_with_one_invoice_register_it_once(
    tmp_path: Path, round_number: int
) -> None:
    path = tmp_path / f"awre-{round_number}.db"
    results, _ = race(path, [{"key": f"key-{i}"} for i in range(WORKERS)])

    firsts = [r for r in results if r.routing_outcome is R.READY_FOR_HUMAN_REVIEW]
    blocked = [r for r in results if r.routing_outcome is R.DUPLICATE_BLOCKED]
    assert len(firsts) == 1
    assert len(blocked) == WORKERS - 1
    registered_id = firsts[0].deduplication_report.registered_record_id
    for result in blocked:
        assert (
            result.deduplication_report.classification.value == "EXACT_FILE_DUPLICATE"
        )
        assert result.deduplication_report.existing_record_id == registered_id
        assert result.deduplication_report.registered is False
        assert result.review_item_id is None
        assert (
            result.idempotency_outcome.value == "FIRST_EXECUTION"
        )  # each distinct key ran once

    assert table_counts(path) == {
        "invoice_records": 1,
        "deduplication_executions": WORKERS,
        "workflow_executions": WORKERS,
        "workflow_events": 9 * WORKERS,
        "review_items": 1,
    }
    assert query(path, "SELECT record_id FROM invoice_records")[0][0] == registered_id
    assert sorted(
        r[0] for r in query(path, "SELECT idempotency_key FROM workflow_executions")
    ) == [f"key-{i}" for i in range(WORKERS)]
    assert_database_is_sound(path)


@pytest.mark.parametrize("round_number", range(ROUNDS))
def test_concurrent_different_keys_with_different_invoices_all_succeed_independently(
    tmp_path: Path, round_number: int
) -> None:
    path = tmp_path / f"awre-{round_number}.db"
    jobs = [
        {"key": f"key-{i}", "invoice": invoice}
        for i, invoice in enumerate(DIFFERENT_INVOICES)
    ]
    results, _ = race(path, jobs)

    # Expected outcomes come from the business fixtures: only the matching invoice is clean.
    expected = {
        MATCHING: R.READY_FOR_HUMAN_REVIEW,
        OVERBILLED: R.BUSINESS_EXCEPTION,
        OTHER_INVOICE: R.BUSINESS_EXCEPTION,
        UNDERBILLED: R.BUSINESS_EXCEPTION,
    }
    for job, result in zip(jobs, results, strict=True):
        assert result.routing_outcome is expected[job["invoice"]], job
    assert table_counts(path) == {
        "invoice_records": 4,
        "deduplication_executions": 4,
        "workflow_executions": 4,
        "workflow_events": 36,
        "review_items": 4,
    }
    assert sorted(
        r[0] for r in query(path, "SELECT content_sha256 FROM invoice_records")
    ) == sorted(independent_sha256(invoice) for invoice in DIFFERENT_INVOICES)
    assert_database_is_sound(path)


def test_per_034_concurrent_writers_wait_a_bounded_time_and_never_corrupt_the_file(
    tmp_path: Path,
) -> None:
    """Many writers, a tiny busy timeout: each either finishes or fails explicitly and retryably."""

    path = tmp_path / "awre.db"
    Database(path).initialize()
    count = 8

    def work(index: int) -> Any:
        harness, stores = build_persistent_harness(path, busy_timeout_ms=1)
        try:
            return harness.run(
                key=f"key-{index}", invoice=OVERBILLED if index % 2 else MATCHING
            )
        finally:
            stores.close()

    with ThreadPoolExecutor(max_workers=count) as pool:
        results = [
            f.result(timeout=120) for f in [pool.submit(work, i) for i in range(count)]
        ]

    allowed = {
        R.READY_FOR_HUMAN_REVIEW,
        R.BUSINESS_EXCEPTION,
        R.DUPLICATE_BLOCKED,
        R.RETRYABLE_FAILURE,
    }
    assert {r.routing_outcome for r in results} <= allowed
    for result in results:
        if result.routing_outcome is R.RETRYABLE_FAILURE:
            assert result.retry_eligible is True
            assert result.review_item_id is None
    # Whatever happened, the file is consistent and every stored execution has exactly its events.
    assert Database(path).check_integrity().clean
    stored = query(
        path,
        "SELECT w.workflow_execution_id FROM workflow_executions w "
        "WHERE (SELECT COUNT(*) FROM workflow_events e WHERE e.workflow_execution_id = w.workflow_execution_id) <> 9",
    )
    assert stored == []
    assert_database_is_sound(path)

    # A retry of every failed key (no contention now) completes it, with no duplicate invoices.
    for index, result in enumerate(results):
        if result.routing_outcome is R.RETRYABLE_FAILURE:
            harness, stores = build_persistent_harness(path)
            try:
                again = harness.run(
                    key=f"key-{index}", invoice=OVERBILLED if index % 2 else MATCHING
                )
            finally:
                stores.close()
            assert again.routing_outcome is not R.RETRYABLE_FAILURE
    assert table_counts(path)["workflow_executions"] == count
    assert table_counts(path)["invoice_records"] == 2
    assert_database_is_sound(path)
