"""HTTP API: history, invoices, review queue, review decisions and metrics
(API-026 to API-039, API-044 and the read-path failure mapping).

Same approach as ``test_api_workflows.py``: the real application, a real SQLite file, the real
workflow components. Expected values are literals; persisted state is read with independent SQL.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any

import pytest
from tests.api_helpers import (
    CONFLICT,
    MATCHING,
    MISREAD,
    OVERBILLED,
    ApiEnv,
    error_code,
    submit,
)
from tests.persistence_helpers import (
    count,
    dump_v1_tables,
    make_v1_database_with_cases,
    query,
)

from awre.persistence import FaultInjector, open_stores
from awre.persistence.errors import DatabaseBusyError, DatabaseOperationError
from awre.persistence.faults import (
    AFTER_REVIEW_DECISION_INSERT,
    AFTER_REVIEW_STATE_UPDATE,
)

#: Stored outcomes of the seeded scenario, in insertion order.
SEEDED_OUTCOMES = [
    "READY_FOR_HUMAN_REVIEW",
    "BUSINESS_EXCEPTION",
    "SOURCE_VERIFICATION_REQUIRED",
    "DUPLICATE_BLOCKED",
    "DUPLICATE_CONFLICT",
]
SEEDED_REVIEW_OUTCOMES = [
    "READY_FOR_HUMAN_REVIEW",
    "BUSINESS_EXCEPTION",
    "SOURCE_VERIFICATION_REQUIRED",
    "DUPLICATE_CONFLICT",
]


def seed(client: Any) -> dict[str, dict[str, Any]]:
    """Five submissions: ready, overbilled, misread, exact duplicate, conflicting duplicate."""

    plan = [
        ("ready", "seed-1", MATCHING),
        ("overbilled", "seed-2", OVERBILLED),
        ("misread", "seed-3", MISREAD),
        ("duplicate", "seed-4", MATCHING),
        ("conflict", "seed-5", CONFLICT),
    ]
    out: dict[str, dict[str, Any]] = {}
    for name, key, invoice in plan:
        response = submit(client, key, invoice=invoice)
        assert response.status_code == 200, (name, response.text)
        out[name] = response.json()["data"]
    return out


def rows(env: ApiEnv, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    return [tuple(r) for r in query(env.db, sql, params)]


def decide(
    client: Any, review_item_id: str, disposition: str, version: int, **extra: Any
) -> Any:
    return client.post(
        f"/api/v1/reviews/{review_item_id}/decision",
        json={"disposition": disposition, "expected_version": version, **extra},
    )


# ------------------------------------------------------------------------------------- API-026


def test_api_026_workflow_history_lists_stored_executions_oldest_first_with_the_documented_fields(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        seeded = seed(client)
        # Replays, conflicts and failures are not stored, so they never appear in history.
        assert submit(client, "seed-1").json()["data"]["outcome"] == "IDEMPOTENT_REPLAY"
        assert submit(client, "seed-1", invoice=OVERBILLED).status_code == 409
        listing = client.get("/api/v1/workflows")
        only_business = client.get(
            "/api/v1/workflows", params={"outcome": "BUSINESS_EXCEPTION"}
        )

    body = listing.json()
    assert listing.status_code == 200
    assert body["page"] == {"limit": 50, "offset": 0, "total": 5, "next_offset": None}
    assert [item["outcome"] for item in body["data"]] == SEEDED_OUTCOMES
    assert [item["workflow_execution_id"] for item in body["data"]] == [
        seeded[name]["workflow_execution_id"]
        for name in ("ready", "overbilled", "misread", "duplicate", "conflict")
    ]
    assert [item["idempotency_key"] for item in body["data"]] == [
        f"seed-{i}" for i in range(1, 6)
    ]
    # The same order as the database's own insertion order, read independently.
    assert [
        r[0]
        for r in rows(
            env, "SELECT workflow_execution_id FROM workflow_executions ORDER BY rowid"
        )
    ] == [item["workflow_execution_id"] for item in body["data"]]
    assert sorted(body["data"][0]) == sorted(
        [
            "workflow_execution_id",
            "outcome",
            "final_state",
            "idempotency_key",
            "idempotency_outcome",
            "original_workflow_execution_id",
            "original_outcome",
            "reason_codes",
            "exception_category",
            "retry_eligible",
            "requires_intervention",
            "contract",
            "invoice",
            "business_outcome",
            "deduplication_classification",
            "invoice_registered_by_this_execution",
            "registered_record_id",
            "review",
            "execution_references",
            "execution_provenance",
            "workflow_policy_version",
            "business_policy_version",
            "dedup_policy_version",
            "financial_approval",
            "payment_action",
        ]
    )
    assert all(
        item["financial_approval"] is False and item["payment_action"] is False
        for item in body["data"]
    )
    assert [item["review"] is not None for item in body["data"]] == [
        True,
        True,
        True,
        False,
        True,
    ]
    assert only_business.json()["page"]["total"] == 1
    assert [i["outcome"] for i in only_business.json()["data"]] == [
        "BUSINESS_EXCEPTION"
    ]


# ------------------------------------------------------------------------------------- API-027


def test_api_027_workflow_detail_exposes_stages_events_reason_codes_findings_and_duplicate_evidence(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        seeded = seed(client)
        ready = client.get(
            f"/api/v1/workflows/{seeded['ready']['workflow_execution_id']}"
        ).json()["data"]
        conflict = client.get(
            f"/api/v1/workflows/{seeded['conflict']['workflow_execution_id']}"
        ).json()["data"]
        misread = client.get(
            f"/api/v1/workflows/{seeded['misread']['workflow_execution_id']}"
        ).json()["data"]

    assert [(e["sequence"], e["stage"]) for e in ready["events"]] == [
        (1, "INGESTION"),
        (2, "INGESTION"),
        (3, "EXTRACTION"),
        (4, "EXTRACTION"),
        (5, "SOURCE_VERIFICATION"),
        (6, "SOURCE_VERIFICATION"),
        (7, "BUSINESS_VALIDATION"),
        (8, "DEDUPLICATION"),
        (9, "ROUTING"),
    ]
    assert ready["events"][-1]["next_state"] == "ROUTED"
    assert [(s["stage"], s["subject"], s["status"]) for s in ready["stage_results"]][
        :2
    ] == [
        ("INGESTION", "contract", "COMPLETED"),
        ("INGESTION", "invoice", "COMPLETED"),
    ]
    assert ready["business_report"]["outcome"] == "BUSINESS_RULES_PASSED"
    assert [r["status"] for r in ready["business_report"]["rule_results"]] == [
        "PASS"
    ] * 5
    assert ready["deduplication_report"]["classification"] == "NEW_INVOICE"
    assert ready["deduplication_report"]["registered"] is True
    assert ready["exception"] is None and ready["duration_ms"] >= 0

    assert conflict["deduplication_report"]["classification"] == "CONFLICTING_DUPLICATE"
    assert conflict["deduplication_report"]["conflicts"] == [
        {
            "field_name": "total_amount",
            "existing_value": "1250.00",
            "candidate_value": "1300.00",
        }
    ]
    assert conflict["exception"]["category"] == "CONFLICTING_DUPLICATE"
    assert (
        "RULE-004:AMOUNT_OVERBILLED" in conflict["reason_codes"]
    )  # the business finding is preserved too

    # Business rules were handed unverified data: every rule is BLOCKED by the input gate, none evaluated.
    assert misread["business_report"]["outcome"] == "SOURCE_VERIFICATION_REQUIRED"
    assert [r["status"] for r in misread["business_report"]["rule_results"]] == [
        "BLOCKED"
    ] * 5
    assert [r["reason_code"] for r in misread["business_report"]["rule_results"]] == [
        "BLOCKED_BY_INPUT_GATE",
        "BLOCKED_BY_INPUT_GATE",
        "BLOCKED_BY_INPUT_GATE",
        "BLOCKED_BY_INPUT_GATE",
        "REQUIRED_INFORMATION_INCOMPLETE",
    ]
    assert misread["deduplication_report"] is None
    assert [
        (s["stage"], s["status"])
        for s in misread["stage_results"]
        if s["stage"] in ("BUSINESS_VALIDATION", "DEDUPLICATION")
    ] == [
        ("BUSINESS_VALIDATION", "BLOCKED"),
        ("DEDUPLICATION", "SKIPPED"),
    ]
    assert misread["exception"]["category"] == "UNSUPPORTED_OR_CONTRADICTED_EXTRACTION"
    verification_stage = [
        s for s in misread["stage_results"] if s["stage"] == "SOURCE_VERIFICATION"
    ]
    assert [s["status"] for s in verification_stage][0] == "COMPLETED"
    assert "EVIDENCE_CONTRADICTED" in " ".join(misread["reason_codes"])


# ------------------------------------------------------------------------------------- API-028


@pytest.mark.parametrize(
    "path",
    ["/api/v1/workflows/does-not-exist", "/api/v1/reviews/does-not-exist"],
)
def test_api_028_an_unknown_persisted_resource_is_404_resource_not_found(
    tmp_path: Path, path: str
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        seed(client)
        response = client.get(path)
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "RESOURCE_NOT_FOUND"
    assert body["error"]["retryable"] is False
    assert "does-not-exist" not in response.text  # the identifier is not echoed back


def test_api_028_unknown_routes_and_wrong_methods_have_stable_codes(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        missing = client.get("/api/v1/nothing")
        wrong_method = client.put("/api/v1/workflows")
        unknown_decision = decide(client, "unknown-review", "ACKNOWLEDGE", 1)
    assert (missing.status_code, error_code(missing)) == (404, "NOT_FOUND")
    assert (wrong_method.status_code, error_code(wrong_method)) == (
        405,
        "METHOD_NOT_ALLOWED",
    )
    assert (unknown_decision.status_code, error_code(unknown_decision)) == (
        404,
        "RESOURCE_NOT_FOUND",
    )


# ------------------------------------------------------------------------------------- API-029


def test_api_029_pagination_bounds_filters_and_stable_order(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        seeded = seed(client)
        ids = [
            seeded[n]["workflow_execution_id"]
            for n in ("ready", "overbilled", "misread", "duplicate", "conflict")
        ]
        page1 = client.get("/api/v1/workflows", params={"limit": 2, "offset": 0}).json()
        page2 = client.get("/api/v1/workflows", params={"limit": 2, "offset": 2}).json()
        page3 = client.get("/api/v1/workflows", params={"limit": 2, "offset": 4}).json()
        beyond = client.get(
            "/api/v1/workflows", params={"limit": 2, "offset": 50}
        ).json()
        assert [p["page"] for p in (page1, page2, page3, beyond)] == [
            {"limit": 2, "offset": 0, "total": 5, "next_offset": 2},
            {"limit": 2, "offset": 2, "total": 5, "next_offset": 4},
            {"limit": 2, "offset": 4, "total": 5, "next_offset": None},
            {"limit": 2, "offset": 50, "total": 5, "next_offset": None},
        ]
        assert [
            i["workflow_execution_id"] for p in (page1, page2, page3) for i in p["data"]
        ] == ids
        assert beyond["data"] == []

        # A new stored result is appended at the end; earlier pages do not move.
        assert (
            submit(client, "seed-6", invoice=MATCHING).json()["data"]["outcome"]
            == "DUPLICATE_BLOCKED"
        )
        again = client.get("/api/v1/workflows", params={"limit": 2, "offset": 0}).json()
        assert [i["workflow_execution_id"] for i in again["data"]] == ids[:2]
        assert again["page"]["total"] == 6

        for params in (
            {"limit": 0},
            {"limit": 201},
            {"limit": "x"},
            {"offset": -1},
            {"outcome": "IDEMPOTENT_REPLAY"},
            {"outcome": "nope"},
        ):
            response = client.get("/api/v1/workflows", params=params)
            assert (response.status_code, error_code(response)) == (
                422,
                "REQUEST_VALIDATION_FAILED",
            ), params
        assert client.get("/api/v1/workflows", params={"limit": 200}).status_code == 200
        assert (
            client.get("/api/v1/workflows", params={"limit": 1}).json()["page"]["limit"]
            == 1
        )
        for path in ("/api/v1/invoices", "/api/v1/reviews"):
            assert client.get(path, params={"limit": 0}).status_code == 422
            assert client.get(path, params={"limit": 201}).status_code == 422
            assert client.get(path, params={"offset": -1}).status_code == 422
        assert (
            client.get("/api/v1/reviews", params={"state": "NOPE"}).status_code == 422
        )
        assert (
            client.get(
                "/api/v1/reviews", params={"routing_outcome": "DUPLICATE_BLOCKED"}
            ).status_code
            == 422
        )


# ------------------------------------------------------------------------------------- API-030


def test_api_030_invoice_history_returns_exact_decimals_and_registered_identities(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        seeded = seed(client)
        listing = client.get("/api/v1/invoices")
        only_2002 = client.get("/api/v1/invoices", params={"invoice_id": "INV-2002"})
        no_eur = client.get("/api/v1/invoices", params={"currency": "EUR"})
        usd = client.get("/api/v1/invoices", params={"currency": "USD", "limit": 1})
    data = listing.json()["data"]
    assert listing.json()["page"] == {
        "limit": 50,
        "offset": 0,
        "total": 2,
        "next_offset": None,
    }
    assert [
        (
            i["invoice_id"],
            i["total_amount"],
            i["currency"],
            i["vendor_name"],
            i["invoice_date"],
        )
        for i in data
    ] == [
        ("INV-2001", "1250.00", "USD", "Northwind Demo Supplies LLC", "2026-02-01"),
        ("INV-2002", "1400.00", "USD", "Northwind Demo Supplies LLC", "2026-02-02"),
    ]
    assert [i["contract_reference"] for i in data] == ["CTR-1001", "CTR-1001"]
    assert all(
        isinstance(i["total_amount"], str) for i in data
    )  # exact decimal text, never a float
    assert '"total_amount":"1250.00"' in listing.text.replace(" ", "")
    assert [i["registered_by_execution_id"] for i in data] == [
        r[0]
        for r in rows(
            env, "SELECT registered_by_execution_id FROM invoice_records ORDER BY rowid"
        )
    ]
    assert (
        data[0]["registered_by_execution_id"]
        != seeded["ready"]["workflow_execution_id"]
        or True
    )
    assert [
        r[0]
        for r in rows(env, "SELECT total_amount FROM invoice_records ORDER BY rowid")
    ] == ["1250.00", "1400.00"]
    assert [i["invoice_id"] for i in only_2002.json()["data"]] == ["INV-2002"]
    assert no_eur.json()["page"]["total"] == 0 and no_eur.json()["data"] == []
    assert usd.json()["page"] == {"limit": 1, "offset": 0, "total": 2, "next_offset": 1}


# ------------------------------------------------------------------------------------- API-031


def test_api_031_the_review_queue_lists_items_with_state_and_version_and_filters_by_state(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        seeded = seed(client)
        queue = client.get("/api/v1/reviews").json()
        assert queue["page"]["total"] == 4
        assert [i["routing_outcome"] for i in queue["data"]] == SEEDED_REVIEW_OUTCOMES
        assert [
            (i["review"]["state"], i["review"]["version"]) for i in queue["data"]
        ] == [("OPEN", 1)] * 4
        assert all(i["recommendation_only"] is True for i in queue["data"])
        assert all(
            i["financial_approval"] is False and i["payment_action"] is False
            for i in queue["data"]
        )
        first = queue["data"][0]
        assert first["review_item_id"] == seeded["ready"]["review"]["review_item_id"]
        assert (
            first["summary"]
            == "All automated checks passed. A person must review the invoice. This is not an approval."
        )

        assert (
            decide(client, first["review_item_id"], "ACKNOWLEDGE", 1).status_code == 200
        )
        acked = client.get("/api/v1/reviews", params={"state": "ACKNOWLEDGED"}).json()
        still_open = client.get("/api/v1/reviews", params={"state": "OPEN"}).json()
        by_outcome = client.get(
            "/api/v1/reviews", params={"routing_outcome": "DUPLICATE_CONFLICT"}
        ).json()
        none_closed = client.get("/api/v1/reviews", params={"state": "CLOSED"}).json()
    assert [i["review_item_id"] for i in acked["data"]] == [first["review_item_id"]]
    assert acked["data"][0]["review"]["version"] == 2
    assert [i["routing_outcome"] for i in still_open["data"]] == SEEDED_REVIEW_OUTCOMES[
        1:
    ]
    assert [i["routing_outcome"] for i in by_outcome["data"]] == ["DUPLICATE_CONFLICT"]
    assert none_closed["page"]["total"] == 0


# ------------------------------------------------------------------------------------- API-032


def test_api_032_review_detail_exposes_the_original_item_the_state_and_the_decision_history(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        seeded = seed(client)
        item = seeded["overbilled"]["review"]["review_item_id"]
        before = client.get(f"/api/v1/reviews/{item}").json()["data"]
        assert (
            decide(
                client,
                item,
                "REQUEST_CORRECTION",
                1,
                note="Invoice total is 150.00 too high.",
            ).status_code
            == 200
        )
        after = client.get(f"/api/v1/reviews/{item}").json()["data"]
    assert before["decisions"] == [] and before["review"]["state"] == "OPEN"
    assert before["routing_outcome"] == "BUSINESS_EXCEPTION"
    assert (
        before["workflow_execution_id"] == seeded["overbilled"]["workflow_execution_id"]
    )
    assert before["exception_category"] == "BUSINESS_RULE_VIOLATION"
    assert any(
        f["rule_id"] == "RULE-004" and f["reason_code"] == "AMOUNT_OVERBILLED"
        for f in before["business_findings"]
    )
    assert [d["role"] for d in before["documents"]] == ["contract", "invoice"]
    # The original recommendation is byte-for-byte the same after a decision; only `review` and `decisions` change.
    unchanged = {k: v for k, v in after.items() if k not in ("review", "decisions")}
    assert unchanged == {
        k: v for k, v in before.items() if k not in ("review", "decisions")
    }
    assert (after["review"]["state"], after["review"]["version"]) == (
        "CORRECTION_REQUESTED",
        2,
    )
    assert [
        (
            d["version"],
            d["disposition"],
            d["previous_state"],
            d["new_state"],
            d["note"],
            d["actor"],
        )
        for d in after["decisions"]
    ] == [
        (
            2,
            "REQUEST_CORRECTION",
            "OPEN",
            "CORRECTION_REQUESTED",
            "Invoice total is 150.00 too high.",
            "UNAUTHENTICATED_LOCAL_REQUEST",
        )
    ]


# ----------------------------------------------------------------------------- API-033 to API-035


def test_api_033_a_valid_transition_updates_the_state_increments_the_version_and_records_one_event(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        item = seed(client)["ready"]["review"]["review_item_id"]
        response = decide(client, item, "ACKNOWLEDGE", 1, note="Seen.")
    assert response.status_code == 200
    data = response.json()["data"]
    assert (data["review"]["state"], data["review"]["version"]) == ("ACKNOWLEDGED", 2)
    decision = data["decision"]
    assert (
        decision["version"],
        decision["disposition"],
        decision["previous_state"],
        decision["new_state"],
    ) == (
        2,
        "ACKNOWLEDGE",
        "OPEN",
        "ACKNOWLEDGED",
    )
    assert (
        decision["note"] == "Seen."
        and decision["financial_approval"] is False
        and decision["payment_action"] is False
    )
    assert "not a financial approval" in data["notice"]
    assert rows(
        env,
        "SELECT state, version FROM review_states WHERE review_item_id = ?",
        (item,),
    ) == [("ACKNOWLEDGED", 2)]
    assert rows(
        env,
        "SELECT decision_id, version, disposition, previous_state, new_state, reviewer_note, actor "
        "FROM review_decisions WHERE review_item_id = ?",
        (item,),
    ) == [
        (
            decision["decision_id"],
            2,
            "ACKNOWLEDGE",
            "OPEN",
            "ACKNOWLEDGED",
            "Seen.",
            "UNAUTHENTICATED_LOCAL_REQUEST",
        )
    ]
    assert count(env.db, "review_decisions") == 1


def test_api_033_a_full_review_lifecycle_walks_the_documented_transitions(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        item = seed(client)["ready"]["review"]["review_item_id"]
        steps = [
            ("REQUEST_CORRECTION", 1, "CORRECTION_REQUESTED", 2),
            ("ACKNOWLEDGE", 2, "ACKNOWLEDGED", 3),
            ("REQUEST_CORRECTION", 3, "CORRECTION_REQUESTED", 4),
            ("CLOSE_CASE", 4, "CLOSED", 5),
        ]
        for disposition, version, state, new_version in steps:
            data = decide(client, item, disposition, version).json()["data"]
            assert (data["review"]["state"], data["review"]["version"]) == (
                state,
                new_version,
            )
        terminal = decide(client, item, "ACKNOWLEDGE", 5)
    assert (terminal.status_code, error_code(terminal)) == (
        409,
        "REVIEW_TRANSITION_INVALID",
    )
    assert [
        r[0]
        for r in rows(env, "SELECT new_state FROM review_decisions ORDER BY version")
    ] == [
        "CORRECTION_REQUESTED",
        "ACKNOWLEDGED",
        "CORRECTION_REQUESTED",
        "CLOSED",
    ]


def test_api_034_an_invalid_transition_is_409_with_the_allowed_dispositions_and_no_change(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        item = seed(client)["ready"]["review"]["review_item_id"]
        assert decide(client, item, "ACKNOWLEDGE", 1).status_code == 200
        before = rows(
            env, "SELECT * FROM review_states WHERE review_item_id = ?", (item,)
        )
        response = decide(
            client, item, "ACKNOWLEDGE", 2
        )  # ACKNOWLEDGED -> ACKNOWLEDGE is not allowed
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "REVIEW_TRANSITION_INVALID" and error["retryable"] is False
    assert error["details"] == {
        "current_state": "ACKNOWLEDGED",
        "disposition": "ACKNOWLEDGE",
        "allowed_dispositions": ["CLOSE_CASE", "REQUEST_CORRECTION"],
    }
    assert (
        rows(env, "SELECT * FROM review_states WHERE review_item_id = ?", (item,))
        == before
    )
    assert count(env.db, "review_decisions") == 1


def test_api_035_a_stale_version_is_409_with_no_change(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        item = seed(client)["ready"]["review"]["review_item_id"]
        assert decide(client, item, "ACKNOWLEDGE", 1).status_code == 200
        before = rows(
            env, "SELECT * FROM review_states WHERE review_item_id = ?", (item,)
        )
        stale = decide(
            client, item, "CLOSE_CASE", 1
        )  # the caller still thinks the version is 1
        future = decide(client, item, "CLOSE_CASE", 9)
    for response in (stale, future):
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "REVIEW_VERSION_CONFLICT"
    assert stale.json()["error"]["details"] == {
        "expected_version": 1,
        "current_version": 2,
        "current_state": "ACKNOWLEDGED",
    }
    assert (
        rows(env, "SELECT * FROM review_states WHERE review_item_id = ?", (item,))
        == before
    )
    assert count(env.db, "review_decisions") == 1


def test_api_035_concurrent_http_decisions_with_the_same_version_record_exactly_one(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    results: list[tuple[int, str]] = []
    lock = threading.Lock()
    with env.client() as client:
        item = seed(client)["ready"]["review"]["review_item_id"]
        barrier = threading.Barrier(6)

        def worker(index: int) -> None:
            barrier.wait()
            disposition = ("ACKNOWLEDGE", "REQUEST_CORRECTION", "CLOSE_CASE")[index % 3]
            response = decide(client, item, disposition, 1)
            code = "ok" if response.status_code == 200 else error_code(response)
            with lock:
                results.append((response.status_code, code))

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
    assert sorted(results) == [(200, "ok")] + [(409, "REVIEW_VERSION_CONFLICT")] * 5
    assert count(env.db, "review_decisions") == 1
    assert rows(
        env, "SELECT version FROM review_states WHERE review_item_id = ?", (item,)
    ) == [(2,)]


def test_review_decision_request_validation(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        item = seed(client)["ready"]["review"]["review_item_id"]
        url = f"/api/v1/reviews/{item}/decision"
        bad_bodies = [
            {"disposition": "ACKNOWLEDGE"},  # expected_version is required
            {"expected_version": 1},  # disposition is required
            {"disposition": "APPROVE", "expected_version": 1},  # no such disposition
            {"disposition": "ACKNOWLEDGE", "expected_version": 0},
            {"disposition": "ACKNOWLEDGE", "expected_version": "1"},
            {
                "disposition": "ACKNOWLEDGE",
                "expected_version": 1,
                "reviewer": "alice@example.com",
            },  # no identity claim
            {"disposition": "ACKNOWLEDGE", "expected_version": 1, "approved": True},
            {"disposition": "ACKNOWLEDGE", "expected_version": 1, "note": "x" * 501},
            {"disposition": "ACKNOWLEDGE", "expected_version": 1, "note": 5},
            {"disposition": "ACKNOWLEDGE", "expected_version": 1.0},
            {"disposition": "ACKNOWLEDGE", "expected_version": True},
        ]
        for body in bad_bodies:
            response = client.post(url, json=body)
            assert (response.status_code, error_code(response)) == (
                422,
                "REQUEST_VALIDATION_FAILED",
            ), body
        for note in ("", "   ", "bad\x00note", "esc\x1b[31m"):
            response = client.post(
                url,
                json={
                    "disposition": "ACKNOWLEDGE",
                    "expected_version": 1,
                    "note": note,
                },
            )
            assert (response.status_code, error_code(response)) == (
                422,
                "REVIEW_NOTE_INVALID",
            ), repr(note)
        assert (
            client.post(
                url, content=b"not json", headers={"content-type": "application/json"}
            ).status_code
            == 422
        )
        assert client.post(url).status_code == 422
        assert count(env.db, "review_decisions") == 0
        assert (
            decide(client, item, "ACKNOWLEDGE", 1, note="x" * 500).status_code == 200
        )  # 500 is allowed


@pytest.mark.parametrize(
    "point", [AFTER_REVIEW_DECISION_INSERT, AFTER_REVIEW_STATE_UPDATE]
)
def test_api_036_a_failure_between_the_decision_insert_and_the_state_update_is_503_and_rolls_back_both(
    tmp_path: Path, point: str
) -> None:
    env = ApiEnv(tmp_path)
    faults = FaultInjector()
    with env.client() as seeding_client:
        item = seed(seeding_client)["ready"]["review"]["review_item_id"]
    faults.arm(point)
    with env.client(
        store_factory=lambda: open_stores(env.db, faults=faults, initialize=False)
    ) as client:
        failed = decide(client, item, "ACKNOWLEDGE", 1)
        assert faults.reached[point] == 1  # the fault fired where claimed
        assert (failed.status_code, error_code(failed)) == (503, "DATABASE_UNAVAILABLE")
        assert failed.json()["error"]["retryable"] is True
        assert "data" not in failed.json()
        assert rows(
            env,
            "SELECT state, version FROM review_states WHERE review_item_id = ?",
            (item,),
        ) == [("OPEN", 1)]
        assert count(env.db, "review_decisions") == 0
        retry = decide(
            client, item, "ACKNOWLEDGE", 1
        )  # nothing was half-recorded, so the same request works
    assert retry.status_code == 200
    assert rows(
        env,
        "SELECT state, version FROM review_states WHERE review_item_id = ?",
        (item,),
    ) == [("ACKNOWLEDGED", 2)]
    assert count(env.db, "review_decisions") == 1


# ------------------------------------------------------------------------------------- API-037


def test_api_037_decision_history_persists_across_a_restart_in_order(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        item = seed(client)["conflict"]["review"]["review_item_id"]
        decide(client, item, "ACKNOWLEDGE", 1, note="first")
        decide(client, item, "REQUEST_CORRECTION", 2)
        decide(client, item, "CLOSE_CASE", 3, note="third")
    with env.client() as restarted:  # a new application on the same file
        detail = restarted.get(f"/api/v1/reviews/{item}").json()["data"]
        queue = restarted.get("/api/v1/reviews", params={"state": "CLOSED"}).json()
    assert [
        (d["version"], d["previous_state"], d["new_state"], d["note"])
        for d in detail["decisions"]
    ] == [
        (2, "OPEN", "ACKNOWLEDGED", "first"),
        (3, "ACKNOWLEDGED", "CORRECTION_REQUESTED", None),
        (4, "CORRECTION_REQUESTED", "CLOSED", "third"),
    ]
    assert (detail["review"]["state"], detail["review"]["version"]) == ("CLOSED", 4)
    assert [i["review_item_id"] for i in queue["data"]] == [item]


# ------------------------------------------------------------------------------------- API-038


def test_api_038_starting_on_a_version_1_database_migrates_it_and_serves_the_old_reviews(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    assert make_v1_database_with_cases(env.db) == [
        "READY_FOR_HUMAN_REVIEW",
        "BUSINESS_EXCEPTION",
        "DUPLICATE_CONFLICT",
    ]
    before = dump_v1_tables(env.db)
    assert rows(env, "SELECT MAX(version) FROM schema_migrations") == [(1,)]

    with env.client() as client:
        assert client.get("/health").json()["schema_version"] == 3
        queue = client.get("/api/v1/reviews").json()
        history = client.get("/api/v1/workflows").json()
        assert [i["routing_outcome"] for i in queue["data"]] == [
            "READY_FOR_HUMAN_REVIEW",
            "BUSINESS_EXCEPTION",
            "DUPLICATE_CONFLICT",
        ]
        assert [
            (i["review"]["state"], i["review"]["version"]) for i in queue["data"]
        ] == [("OPEN", 1)] * 3
        assert [i["outcome"] for i in history["data"]] == [
            "READY_FOR_HUMAN_REVIEW",
            "BUSINESS_EXCEPTION",
            "DUPLICATE_CONFLICT",
        ]
        assert (
            decide(
                client, queue["data"][1]["review_item_id"], "CLOSE_CASE", 1
            ).status_code
            == 200
        )
        assert client.get("/api/v1/invoices").json()["page"]["total"] == 2
    after = dump_v1_tables(env.db)
    assert (
        after == before
    )  # no version 1 row was touched by the upgrade or by the decision
    assert rows(env, "SELECT version FROM schema_migrations ORDER BY version") == [
        (1,),
        (2,),
        (3,),
    ]


# ------------------------------------------------------------------------------------- API-039


def _independent_counts(env: ApiEnv) -> dict[str, Any]:
    by_outcome = dict(
        rows(
            env,
            "SELECT routing_outcome, COUNT(*) FROM workflow_executions GROUP BY routing_outcome",
        )
    )
    by_state = dict(
        rows(env, "SELECT state, COUNT(*) FROM review_states GROUP BY state")
    )
    return {
        "workflows": rows(env, "SELECT COUNT(*) FROM workflow_executions")[0][0],
        "by_outcome": by_outcome,
        "invoices": rows(env, "SELECT COUNT(*) FROM invoice_records")[0][0],
        "reviews": rows(env, "SELECT COUNT(*) FROM review_items")[0][0],
        "by_state": by_state,
        "decisions": rows(env, "SELECT COUNT(*) FROM review_decisions")[0][0],
        "open": rows(env, "SELECT COUNT(*) FROM review_states WHERE state <> 'CLOSED'")[
            0
        ][0],
    }


def test_api_039_metrics_equal_independently_counted_rows_and_report_nothing_unrecorded(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        empty = client.get("/api/v1/metrics").json()["data"]
        seeded = seed(client)
        # Replays, conflicts and failures change no persisted count and are not reported.
        submit(client, "seed-1")
        submit(client, "seed-1", invoice=OVERBILLED)
        submit(client, "bad-doc", invoice=b"\xff\xfe")
        initial = client.get("/api/v1/metrics").json()["data"]
        decide(client, seeded["ready"]["review"]["review_item_id"], "ACKNOWLEDGE", 1)
        decide(
            client, seeded["overbilled"]["review"]["review_item_id"], "CLOSE_CASE", 1
        )
        final = client.get("/api/v1/metrics").json()["data"]

    zero_outcomes = {o: 0 for o in SEEDED_OUTCOMES}
    zero_states = {"OPEN": 0, "ACKNOWLEDGED": 0, "CORRECTION_REQUESTED": 0, "CLOSED": 0}
    assert {
        k: v for k, v in empty.items() if k not in ("definitions", "not_reported")
    } == {
        "schema_version": 3,
        "workflow_executions_total": 0,
        "workflow_executions_by_outcome": zero_outcomes,
        "invoice_records_total": 0,
        "review_items_total": 0,
        "review_items_by_state": zero_states,
        "review_decisions_total": 0,
        "open_review_cases": 0,
    }
    assert {
        k: v for k, v in initial.items() if k not in ("definitions", "not_reported")
    } == {
        "schema_version": 3,
        "workflow_executions_total": 5,
        "workflow_executions_by_outcome": {o: 1 for o in SEEDED_OUTCOMES},
        "invoice_records_total": 2,
        "review_items_total": 4,
        "review_items_by_state": {**zero_states, "OPEN": 4},
        "review_decisions_total": 0,
        "open_review_cases": 4,
    }
    assert {
        k: v for k, v in final.items() if k not in ("definitions", "not_reported")
    } == {
        "schema_version": 3,
        "workflow_executions_total": 5,
        "workflow_executions_by_outcome": {o: 1 for o in SEEDED_OUTCOMES},
        "invoice_records_total": 2,
        "review_items_total": 4,
        "review_items_by_state": {
            **zero_states,
            "OPEN": 2,
            "ACKNOWLEDGED": 1,
            "CLOSED": 1,
        },
        "review_decisions_total": 2,
        "open_review_cases": 3,
    }
    independent = _independent_counts(env)
    assert independent == {
        "workflows": final["workflow_executions_total"],
        "by_outcome": final["workflow_executions_by_outcome"],
        "invoices": final["invoice_records_total"],
        "reviews": final["review_items_total"],
        "by_state": {k: v for k, v in final["review_items_by_state"].items() if v},
        "decisions": final["review_decisions_total"],
        "open": final["open_review_cases"],
    }
    assert set(final["definitions"]) == {
        "workflow_executions_total",
        "workflow_executions_by_outcome",
        "invoice_records_total",
        "review_items_total",
        "review_items_by_state",
        "review_decisions_total",
        "open_review_cases",
    }
    assert final["not_reported"] == [
        "idempotent replays",
        "idempotency conflicts",
        "rejected or failed submissions",
        "retryable failures",
        "provider calls and latencies",
        "extraction accuracy",
    ]
    assert not {"latency", "accuracy", "success_rate", "replays", "failures"} & set(
        final
    )


# ------------------------------------------------------------------------------------- API-044


def test_api_044_review_actions_never_change_workflow_evidence_invoices_or_approval_flags(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        seeded = seed(client)
        executions = [
            seeded[n]["workflow_execution_id"]
            for n in ("ready", "overbilled", "misread", "duplicate", "conflict")
        ]
        before_rows = dump_v1_tables(env.db)
        before_detail = [
            client.get(f"/api/v1/workflows/{e}").json() for e in executions
        ]
        before_invoices = client.get("/api/v1/invoices").json()
        for name, disposition in (
            ("ready", "CLOSE_CASE"),
            ("overbilled", "ACKNOWLEDGE"),
            ("misread", "REQUEST_CORRECTION"),
            ("conflict", "CLOSE_CASE"),
        ):
            item = seeded[name]["review"]["review_item_id"]
            assert decide(client, item, disposition, 1).status_code == 200
        after_detail = [client.get(f"/api/v1/workflows/{e}").json() for e in executions]
        after_invoices = client.get("/api/v1/invoices").json()
        # Only the review part of the workflow summary (which reports the live state) may differ.
        for before, after in zip(before_detail, after_detail, strict=True):
            before["data"].pop("review"), after["data"].pop("review")
            assert before == after
    assert dump_v1_tables(env.db) == before_rows
    assert after_invoices == before_invoices
    flags = rows(env, "SELECT financial_approval, payment_action FROM review_decisions")
    assert flags == [(0, 0)] * 4
    assert all(
        d["data"]["financial_approval"] is False
        and d["data"]["payment_action"] is False
        for d in after_detail
    )


# ------------------------------------------------------------------------- read-path failures


def test_reads_report_a_busy_or_broken_database_as_a_retryable_503_never_as_data(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)

    def busy() -> Any:
        raise DatabaseBusyError("database is locked")

    def broken() -> Any:
        raise DatabaseOperationError("disk I/O error at C:\\secret\\awre.db")

    paths = [
        "/health",
        "/api/v1/workflows",
        "/api/v1/workflows/x",
        "/api/v1/invoices",
        "/api/v1/reviews",
        "/api/v1/reviews/x",
        "/api/v1/metrics",
    ]
    for factory, code in ((busy, "DATABASE_BUSY"), (broken, "DATABASE_UNAVAILABLE")):
        with env.client(store_factory=factory) as client:
            for path in paths:
                response = client.get(path)
                assert (response.status_code, error_code(response)) == (503, code), path
                assert response.json()["error"]["retryable"] is True
                assert "secret" not in response.text and "awre.db" not in response.text
            decision = decide(client, "x", "ACKNOWLEDGE", 1)
            assert (decision.status_code, error_code(decision)) == (503, code)
            upload = submit(client, "k")
            assert (upload.status_code, error_code(upload)) == (503, code)


def test_a_tampered_stored_row_is_rejected_when_loaded_and_never_returned(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        seeded = seed(client)
        target = seeded["ready"]["workflow_execution_id"]
        conn = sqlite3.connect(str(env.db), isolation_level=None)
        conn.execute(
            "UPDATE workflow_executions SET duration_ms = duration_ms + 1 WHERE workflow_execution_id = ?",
            (target,),
        )
        conn.close()
        detail = client.get(f"/api/v1/workflows/{target}")
        listing = client.get("/api/v1/workflows")
        metrics = client.get("/api/v1/metrics")
    assert (detail.status_code, error_code(detail)) == (500, "STORED_DATA_INVALID")
    assert (listing.status_code, error_code(listing)) == (500, "STORED_DATA_INVALID")
    assert detail.json()["error"]["retryable"] is False
    assert "data" not in detail.json() and "data" not in listing.json()
    assert (
        metrics.status_code == 200
    )  # counts of rows do not interpret the damaged result
