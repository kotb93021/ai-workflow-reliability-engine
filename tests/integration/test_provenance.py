"""Persistent execution provenance (REL-016 to REL-025, REL-027, REL-028).

Real SQLite. Expected values are literals. Database rows are read with independent SQL.
The extraction provider is the labeled offline simulation or the switchable mock.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from tests.api_helpers import ApiEnv, submit
from tests.persistence_helpers import (
    build_persistent_harness,
    count,
    make_v1_database_with_cases,
    query,
)
from tests.workflow_helpers import SwitchableProvider

from awre.extraction.errors import TimeoutError_
from awre.persistence import BEFORE_COMMIT, Database, FaultInjector
from awre.persistence.migrations import MIGRATION_V1, MIGRATION_V2, MIGRATION_V3

V1_CHECKSUM = "adc2db137bda5292c8cae7d02c3086da12357be4cd8bc647250b477b8edf6b88"
V2_CHECKSUM = "17d80a68a825cb6db41a10d7eed54cca0b2e053dd9d000356dacf71f1c99614d"
CONTRACT_SHA = "36794e0fe187e0543d27609bf2778e85aaf28c034e49acf3c42d5c85b0fa4ab7"
MATCHING_SHA = "1d190bee37bdbab323bc9d92d6ee0c15a2890a9f86da69e579c4c5d728e0d7f2"


def _rows(path: Path, sql: str) -> list[tuple[object, ...]]:
    return [tuple(row) for row in query(path, sql)]


def test_rel_016_and_017_and_018_a_new_execution_persists_separate_simulated_provenance(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        response = submit(client, "rel-016")
        assert response.status_code == 200
        data = response.json()["data"]
        execution_id = data["workflow_execution_id"]
        detail = client.get(f"/api/v1/workflows/{execution_id}").json()["data"]
    provenance = data["execution_provenance"]
    assert data["provider_mode"] == "offline" and data["simulated"] is True
    assert provenance["contract"]["provider_name"] == "offline-demo-simulated"
    assert provenance["invoice"]["provider_name"] == "offline-demo-simulated"
    assert provenance["contract"]["execution_mode"] == "mock"
    assert provenance["invoice"]["execution_mode"] == "mock"
    assert provenance["contract"]["simulated"] is True
    assert provenance["invoice"]["simulated"] is True
    assert provenance["contract"]["prompt_version"] == "contract-v1"
    assert provenance["invoice"]["prompt_version"] == "invoice-v1"
    assert provenance["contract"]["configured_model"] == "NOT_RECORDED"
    assert provenance["contract"]["response_model"] == "NOT_RECORDED"
    assert provenance["contract"]["token_usage_status"] == "NOT_RECORDED"
    assert provenance["contract"]["successful_live_execution"] is False
    assert provenance["contract"]["content_sha256"] == CONTRACT_SHA
    assert provenance["invoice"]["content_sha256"] == MATCHING_SHA
    assert (
        provenance["contract"]["extraction_execution_id"]
        != provenance["invoice"]["extraction_execution_id"]
    )
    assert detail["execution_provenance"] == provenance
    stored = _rows(
        env.db,
        "SELECT role, provider_name, execution_mode, simulated, successful_live_execution "
        "FROM extraction_provenance ORDER BY role",
    )
    assert stored == [
        ("contract", "offline-demo-simulated", "mock", "true", 0),
        ("invoice", "offline-demo-simulated", "mock", "true", 0),
    ]


def test_rel_019_a_historical_row_without_provenance_returns_not_recorded(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        created = submit(client, "rel-019").json()["data"]
        execution_id = created["workflow_execution_id"]
    # Synthetic historical fixture: remove provenance the way a pre-v3 row lacks it.
    conn = sqlite3.connect(str(env.db), isolation_level=None)
    payload = json.loads(
        conn.execute("SELECT result_json FROM workflow_executions").fetchone()[0]
    )
    payload.pop("contract_provenance", None)
    payload.pop("invoice_provenance", None)
    conn.execute("DELETE FROM extraction_provenance")
    conn.execute(
        "UPDATE workflow_executions SET result_json = ?", (json.dumps(payload),)
    )
    conn.close()
    with env.client() as client:
        detail = client.get(f"/api/v1/workflows/{execution_id}").json()["data"]
        health = client.get("/health").json()
    assert health["mode"] == "offline"
    for role in ("contract", "invoice"):
        recorded = detail["execution_provenance"][role]
        assert recorded["record_status"] == "NOT_RECORDED"
        assert recorded["provider_name"] == "NOT_RECORDED"
        assert recorded["execution_mode"] == "NOT_RECORDED"
        assert recorded["simulated"] == "NOT_RECORDED"
        assert recorded["successful_live_execution"] is False
    assert count(env.db, "extraction_provenance") == 0


def test_rel_020_a_failed_extraction_is_not_marked_as_live_success(
    tmp_path: Path,
) -> None:
    provider = SwitchableProvider()
    harness, stores = build_persistent_harness(tmp_path / "awre.db", provider=provider)
    try:
        result = harness.run(
            key="rel-020", invoice_error=TimeoutError_("synthetic timeout")
        )
    finally:
        stores.close()
    assert result.routing_outcome.value == "RETRYABLE_FAILURE"
    assert result.invoice_provenance.successful_live_execution is False
    assert result.invoice_provenance.execution_mode == "mock"
    assert result.invoice_provenance.extraction_outcome == "failed"
    assert result.contract_provenance.successful_live_execution is False
    assert count(tmp_path / "awre.db", "workflow_executions") == 0
    assert count(tmp_path / "awre.db", "extraction_provenance") == 0


def test_rel_021_and_022_replay_keeps_stored_provenance(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        first = submit(client, "rel-021").json()["data"]
        replay = submit(client, "rel-021").json()["data"]
    assert replay["outcome"] == "IDEMPOTENT_REPLAY"
    assert replay["execution_provenance"] == first["execution_provenance"]
    assert replay["provider_mode"] == "offline"
    assert (
        replay["execution_provenance"]["contract"]["provider_name"]
        == "offline-demo-simulated"
    )
    assert count(env.db, "workflow_executions") == 1
    stored_mode = _rows(
        env.db,
        "SELECT execution_mode FROM extraction_provenance WHERE role = 'contract'",
    )
    assert stored_mode == [("mock",)]

    class UnusedProvider:
        name = "unused-live-label"
        mode = "live"
        model = "unused"

        def generate(self, request: object) -> object:
            raise AssertionError("a replay must not extract again")

    changed = ApiEnv(tmp_path, mode="gemini")
    changed.db = env.db
    with changed.client(UnusedProvider()) as client:
        health = client.get("/health").json()
        replayed = submit(client, "rel-021").json()["data"]
        detail = client.get(
            f"/api/v1/workflows/{first['workflow_execution_id']}"
        ).json()["data"]
    assert health["mode"] == "gemini" and health["simulated"] is False
    assert replayed["provider_mode"] == "gemini"
    assert replayed["simulated"] is False
    assert replayed["execution_provenance"] == first["execution_provenance"]
    assert detail["execution_provenance"] == first["execution_provenance"]
    assert _rows(
        env.db,
        "SELECT provider_name, execution_mode FROM extraction_provenance WHERE role = 'contract'",
    ) == [("offline-demo-simulated", "mock")]


def test_rel_023_a_version_2_database_migrates_to_version_3(tmp_path: Path) -> None:
    path = tmp_path / "awre.db"
    make_v1_database_with_cases(path)
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        from awre.persistence.migrations import apply_migrations

        assert apply_migrations(conn, (MIGRATION_V1, MIGRATION_V2)) == 2
    finally:
        conn.close()
    before = _rows(
        path,
        "SELECT workflow_execution_id, result_json FROM workflow_executions ORDER BY rowid",
    )
    assert Database(path).initialize() == 3
    after = _rows(
        path,
        "SELECT workflow_execution_id, result_json FROM workflow_executions ORDER BY rowid",
    )
    assert after == before
    assert _rows(path, "SELECT version FROM schema_migrations ORDER BY version") == [
        (1,),
        (2,),
        (3,),
    ]
    assert "extraction_provenance" in {
        row[0]
        for row in query(path, "SELECT name FROM sqlite_master WHERE type='table'")
    }


def test_rel_024_original_migration_checksums_are_unchanged() -> None:
    assert MIGRATION_V1.checksum == V1_CHECKSUM
    assert MIGRATION_V2.checksum == V2_CHECKSUM
    assert MIGRATION_V3.version == 3
    assert MIGRATION_V3.checksum != V1_CHECKSUM
    assert MIGRATION_V3.checksum != V2_CHECKSUM


def test_rel_025_a_rolled_back_finalization_leaves_no_provenance_row(
    tmp_path: Path,
) -> None:
    path = tmp_path / "awre.db"
    faults = FaultInjector()
    faults.arm(BEFORE_COMMIT)
    harness, stores = build_persistent_harness(path, faults=faults)
    try:
        result = harness.run(key="rel-025")
    finally:
        stores.close()
    assert result.routing_outcome.value == "RETRYABLE_FAILURE"
    assert count(path, "workflow_executions") == 0
    assert count(path, "extraction_provenance") == 0


def test_rel_027_and_028_provenance_has_no_secret_and_approval_stays_false(
    tmp_path: Path,
) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        data = submit(client, "rel-027").json()["data"]
    blob = json.dumps(data["execution_provenance"])
    assert "AIza" not in blob
    assert "Authorization" not in blob
    assert "GEMINI" not in blob
    assert CONTRACT_SHA in blob
    sample = Path("samples/contracts/valid-contract-001.txt").read_text(
        encoding="utf-8"
    )
    assert sample.strip() not in blob
    assert data["financial_approval"] is False and data["payment_action"] is False
    assert _rows(
        env.db, "SELECT financial_approval, payment_action FROM workflow_executions"
    ) == [(0, 0)]
