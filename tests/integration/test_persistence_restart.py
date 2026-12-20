"""Separate operating-system processes sharing one database file (PER-033).

Each step runs ``tests.persistence_worker`` in a new Python process, so nothing survives
between steps except the file on disk. That is a genuine restart, not a reopened connection in
the same interpreter.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from tests.persistence_helpers import EMPTY_COUNTS, query, table_counts
from tests.persistence_worker import CRASH_EXIT_CODE

from awre.persistence import (
    AFTER_COMMIT,
    AFTER_INVOICE_REGISTRATION,
    AFTER_REVIEW_ITEM,
    BEFORE_COMMIT,
    Database,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
ONE_REVIEW_CASE = {
    "invoice_records": 1,
    "deduplication_executions": 1,
    "workflow_executions": 1,
    "workflow_events": 9,
    "review_items": 1,
}


def worker(db: Path, key: str, *extra: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(REPO_ROOT / "src"), str(REPO_ROOT)])
    env.pop(
        "GEMINI_API_KEY", None
    )  # the worker is offline; make sure nothing could call a provider
    return subprocess.run(
        [sys.executable, "-m", "tests.persistence_worker", str(db), key, *extra],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def result_of(done: subprocess.CompletedProcess[str]) -> dict:
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_per_033_a_new_process_replays_a_result_committed_by_another_process(
    tmp_path: Path,
) -> None:
    db = tmp_path / "awre.db"
    first = result_of(worker(db, "restart-key"))
    assert first["routing_outcome"] == "READY_FOR_HUMAN_REVIEW"
    assert first["provider_calls"] == 2
    assert table_counts(db) == ONE_REVIEW_CASE

    second = result_of(worker(db, "restart-key"))
    assert second["pid"] != first["pid"]  # a different operating-system process
    assert second["routing_outcome"] == "IDEMPOTENT_REPLAY"
    assert second["idempotency_outcome"] == "REPLAYED"
    assert second["original_workflow_execution_id"] == first["workflow_execution_id"]
    assert second["provider_calls"] == 0
    assert second["review_item_created"] is False
    assert table_counts(db) == ONE_REVIEW_CASE

    # A third process with a new key and the same invoice applies the duplicate policy.
    third = result_of(worker(db, "another-key"))
    assert third["routing_outcome"] == "DUPLICATE_BLOCKED"
    counts = table_counts(db)
    assert (
        counts["invoice_records"],
        counts["review_items"],
        counts["workflow_executions"],
    ) == (1, 1, 2)
    assert Database(db).check_integrity().clean


def test_per_033_a_process_that_dies_before_commit_leaves_nothing_and_the_next_process_completes(
    tmp_path: Path,
) -> None:
    db = tmp_path / "awre.db"
    for point in (AFTER_INVOICE_REGISTRATION, AFTER_REVIEW_ITEM, BEFORE_COMMIT):
        done = worker(db, "crash-key", "--crash-at", point)
        assert done.returncode == CRASH_EXIT_CODE, (point, done.returncode, done.stderr)
        assert done.stdout.strip() == ""  # it never got to report anything
        assert table_counts(db) == EMPTY_COUNTS, point
        assert Database(db).check_integrity().clean

    recovered = result_of(worker(db, "crash-key"))
    assert recovered["routing_outcome"] == "READY_FOR_HUMAN_REVIEW"
    assert recovered["idempotency_outcome"] == "FIRST_EXECUTION"
    assert table_counts(db) == ONE_REVIEW_CASE
    assert Database(db).check_integrity().clean


def test_per_033_a_process_that_dies_after_commit_has_committed_and_the_next_process_replays(
    tmp_path: Path,
) -> None:
    db = tmp_path / "awre.db"
    done = worker(db, "crash-key", "--crash-at", AFTER_COMMIT)
    assert done.returncode == CRASH_EXIT_CODE, done.stderr
    assert (
        table_counts(db) == ONE_REVIEW_CASE
    )  # the commit happened before the process died
    committed_id = query(db, "SELECT workflow_execution_id FROM workflow_executions")[
        0
    ][0]

    retried = result_of(worker(db, "crash-key"))
    assert retried["routing_outcome"] == "IDEMPOTENT_REPLAY"
    assert retried["original_workflow_execution_id"] == committed_id
    assert retried["provider_calls"] == 0
    assert table_counts(db) == ONE_REVIEW_CASE
    assert Database(db).check_integrity().clean


@pytest.mark.parametrize("point", [AFTER_INVOICE_REGISTRATION, BEFORE_COMMIT])
def test_a_crash_does_not_leave_a_journal_that_blocks_the_next_open(
    tmp_path: Path, point: str
) -> None:
    db = tmp_path / "awre.db"
    assert worker(db, "k", "--crash-at", point).returncode == CRASH_EXIT_CODE
    # A hot WAL or journal may remain after an abrupt exit. Opening must recover it, not fail.
    assert Database(db).schema_version() == 3
    assert Database(db).check_integrity().clean
