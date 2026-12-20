"""Targeted reliability checks for Day 004 Task 002 (QG identifiers).

Expected outcomes are literals. These tests do not inspect source-code strings
to manufacture a mutation failure.
"""

from __future__ import annotations

import importlib.util
import logging
import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from awre.ingestion.errors import FileTooLargeError
from awre.ingestion.loader import ingest_document
from awre.persistence.errors import StoredDataError
from awre.persistence.reviews import status_from_row
from awre.workflows.models import WorkflowResult
from awre.workflows.routing import RoutingInputs, decide
from awre.workflows.states import RoutingOutcome
from tests.api_helpers import ApiEnv, error_code, submit
from tests.persistence_helpers import query
from tests.workflow_helpers import OVERBILLED, build_harness

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_qg_routing_and_result_invariants_are_independently_observable() -> None:
    harness = build_harness()
    ready = harness.run(key="ready")
    overbilled = harness.run(invoice=OVERBILLED, key="over")

    ready_decision = decide(
        RoutingInputs(
            business_report=ready.business_report,
            deduplication_report=ready.deduplication_report,
        )
    )
    over_decision = decide(
        RoutingInputs(
            business_report=overbilled.business_report,
            deduplication_report=overbilled.deduplication_report,
        )
    )
    assert ready_decision.outcome is RoutingOutcome.READY_FOR_HUMAN_REVIEW
    assert over_decision.outcome is RoutingOutcome.BUSINESS_EXCEPTION
    assert overbilled.routing_outcome is RoutingOutcome.BUSINESS_EXCEPTION

    fields = {name: getattr(overbilled, name) for name in WorkflowResult.model_fields}
    fields["routing_outcome"] = RoutingOutcome.READY_FOR_HUMAN_REVIEW
    fields["retry_eligible"] = False
    fields["exception"] = None
    with pytest.raises(ValidationError, match="READY_FOR_HUMAN_REVIEW requires"):
        WorkflowResult(**fields)


def test_qg_sql_update_guard_refuses_a_stale_version(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        created = submit(client, "review-sql")
        assert created.status_code == 200
        review_id = created.json()["data"]["review"]["review_item_id"]

    connection = sqlite3.connect(env.db)
    try:
        connection.execute("BEGIN IMMEDIATE")
        updated = connection.execute(
            "UPDATE review_states SET state = ?, version = ?, updated_at = ? "
            "WHERE review_item_id = ? AND version = ?",
            ("ACKNOWLEDGED", 2, "2026-12-20T00:00:00Z", review_id, 99),
        )
        assert updated.rowcount == 0
        connection.commit()
    finally:
        connection.close()

    state = query(
        env.db,
        "SELECT state, version FROM review_states WHERE review_item_id = ?",
        (review_id,),
    )
    assert len(state) == 1
    assert (state[0][0], state[0][1]) == ("OPEN", 1)
    assert query(env.db, "SELECT COUNT(*) FROM review_decisions")[0][0] == 0


def test_qg_review_decision_unique_constraint_is_independent(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        created = submit(client, "review-unique")
        review_id = created.json()["data"]["review"]["review_item_id"]
        decided = client.post(
            f"/api/v1/reviews/{review_id}/decision",
            json={"disposition": "ACKNOWLEDGE", "expected_version": 1},
        )
        assert decided.status_code == 200

    connection = sqlite3.connect(env.db)
    try:
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            connection.execute(
                "INSERT INTO review_decisions (decision_id, review_item_id, version, "
                "disposition, previous_state, new_state, reviewer_note, decided_at, "
                "actor, financial_approval, payment_action) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0)",
                (
                    "forged-decision",
                    review_id,
                    2,
                    "CLOSE_CASE",
                    "ACKNOWLEDGED",
                    "CLOSED",
                    None,
                    "2026-12-20T00:00:00Z",
                    "UNAUTHENTICATED_LOCAL_REQUEST",
                ),
            )
    finally:
        connection.close()
    assert query(env.db, "SELECT COUNT(*) FROM review_decisions")[0][0] == 1


def test_qg_corrupt_review_state_is_rejected_on_load() -> None:
    row = {
        "review_item_id": "item-1",
        "state": "NOT_A_STATE",
        "version": 1,
        "updated_at": "2026-12-20T00:00:00Z",
    }
    with pytest.raises(StoredDataError, match="stored review state failed validation"):
        status_from_row(row)  # type: ignore[arg-type]


def test_qg_upload_limits_are_enforced_at_ingestion_and_api(tmp_path: Path) -> None:
    oversized = tmp_path / "too-large.txt"
    oversized.write_bytes(b"synthetic oversized content")
    with pytest.raises(FileTooLargeError):
        ingest_document(oversized, max_file_bytes=8)

    env = ApiEnv(tmp_path / "api", max_file_bytes=1000)
    with env.client() as client:
        over_file = submit(client, "too-big-file", invoice=b"x" * 1001)
        over_body = submit(client, "too-big-body", invoice=b"x" * 200_000)
    assert (over_file.status_code, error_code(over_file)) == (413, "FILE_TOO_LARGE")
    assert (over_body.status_code, error_code(over_body)) == (413, "REQUEST_TOO_LARGE")
    assert query(env.db, "SELECT COUNT(*) FROM workflow_executions")[0][0] == 0


def test_qg_workflow_log_omits_document_text(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="awre.workflow")
    harness = build_harness()
    result = harness.run(key="log-1")
    text = caplog.text
    assert result.workflow_execution_id in text
    assert "outcome=READY_FOR_HUMAN_REVIEW" in text
    assert "SYNTHETIC INVOICE" not in text
    assert "Northwind Demo Supplies LLC" not in text


def test_qg_benchmark_percentile_and_summary_are_deterministic() -> None:
    path = REPO_ROOT / "scripts" / "benchmark_workflows.py"
    spec = importlib.util.spec_from_file_location("benchmark_workflows", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    samples = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert module.nearest_rank_percentile(samples, 50) == 30.0
    assert module.nearest_rank_percentile(samples, 95) == 50.0
    summary = module.summarize(samples, errors=0)
    assert summary["sample_count"] == 5
    assert summary["median_ms"] == 30.0
    assert summary["min_ms"] == 10.0
    assert summary["max_ms"] == 50.0
    assert summary["error_count"] == 0
    with pytest.raises(ValueError, match="empty"):
        module.nearest_rank_percentile([], 50)
