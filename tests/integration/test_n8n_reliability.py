"""n8n reliability tests for Day 004 Task 001 (REL-001 to REL-007, REL-011 to REL-015, REL-026).

Temporary n8n instances and synthetic accounts only. The owner's runtime folder is not used.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path

import httpx
import pytest
from tests.n8n_support import (
    REPO_ROOT,
    WORKFLOW_FILE,
    LiveAwre,
    N8nRuntime,
    n8n_installed,
    stack,
    submit,
)

pytestmark = pytest.mark.n8n_runtime

OWNER = {
    "email": "rel-owner@example.invalid",
    "firstName": "Rel",
    "lastName": "Owner",
    "password": "RelOwner1",
}


@pytest.fixture(autouse=True)
def _require_n8n() -> None:
    if not n8n_installed():
        pytest.fail("n8n is not installed", pytrace=False)


def _owner_present(config: object) -> bool:
    """n8n 2.50.16 keeps one user row even before owner setup, with a blank email.

    A user count of 1 therefore does not show that the synthetic owner survived.
    """

    database = Path(config.n8n_data_dir) / ".n8n" / "database.sqlite"  # type: ignore[attr-defined]
    connection = sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True)
    try:
        found = connection.execute(
            "SELECT COUNT(*) FROM user WHERE email = ?",
            (OWNER["email"],),
        ).fetchone()[0]
        return int(found) == 1
    finally:
        connection.close()


def _fresh(runtime: N8nRuntime) -> None:
    root = REPO_ROOT / "runtime" / "n8n" / "test-state" / runtime.name
    if root.exists():
        shutil.rmtree(root)


def _setup_owner(runtime: N8nRuntime) -> None:
    response = httpx.post(
        f"{runtime.config.n8n_url}/rest/owner/setup", json=OWNER, timeout=30
    )
    assert response.status_code == 200


def _changed_workflow(directory: Path, message: str) -> Path:
    workflow = json.loads(WORKFLOW_FILE.read_text(encoding="utf-8"))
    for node in workflow["nodes"]:
        if node["name"] == "Human Review Required":
            for assignment in node["parameters"]["assignments"]["assignments"]:
                if assignment["name"] == "message":
                    assignment["value"] = message
    path = directory / "changed-workflow.json"
    path.write_text(json.dumps(workflow), encoding="utf-8")
    return path


def test_rel_001_to_007_owner_and_unrelated_workflow_survive_a_published_update(
    tmp_path: Path,
) -> None:
    runtime = N8nRuntime("rel-update", port=15710)
    _fresh(runtime)
    unrelated = tmp_path / "unrelated.json"
    unrelated.write_text(
        json.dumps(
            {
                "id": "unrelatedRel0001",
                "name": "Unrelated Reliability Workflow",
                "active": False,
                "nodes": [
                    {
                        "id": "n1",
                        "name": "Manual",
                        "type": "n8n-nodes-base.manualTrigger",
                        "typeVersion": 1,
                        "position": [0, 0],
                        "parameters": {},
                    }
                ],
                "connections": {},
                "settings": {"executionOrder": "v1"},
                "pinData": {},
            }
        ),
        encoding="utf-8",
    )
    try:
        runtime.start()
        _setup_owner(runtime)
        imported = stack.run_n8n_cli(
            runtime.config, ["import:workflow", f"--input={unrelated}"]
        )
        assert imported.returncode == 0
        assert _owner_present(runtime.config)
        runtime.stop()

        changed = _changed_workflow(tmp_path, "UPDATED-PUBLISHED-MESSAGE")
        runtime.workflow = changed
        runtime.start()
        names = {name for _, name in stack.list_workflows(runtime.config)}
        assert "Unrelated Reliability Workflow" in names
        assert _owner_present(runtime.config)
        marker = runtime.config.workflow_marker.read_text(encoding="utf-8").strip()
        assert len(marker) == 64
        with LiveAwre(tmp_path / "awre") as live:
            response = submit(runtime, "rel-003")
            body = response.json()
            assert response.status_code == 200
            assert body["message"] == "UPDATED-PUBLISHED-MESSAGE"
            assert body["branch"] == "HUMAN_REVIEW"
            assert live.provider.calls == 2
        runtime.stop()
        runtime.start()  # REL-007 unchanged restart
        assert _owner_present(runtime.config)
        assert (
            runtime.config.workflow_marker.read_text(encoding="utf-8").strip() == marker
        )
    finally:
        runtime.stop()


def test_rel_005_a_failed_publication_keeps_the_previous_published_workflow(
    tmp_path: Path,
) -> None:
    runtime = N8nRuntime("rel-publish-fail", port=15722)
    _fresh(runtime)
    try:
        runtime.start()
        _setup_owner(runtime)
        marker_before = runtime.config.workflow_marker.read_text(
            encoding="utf-8"
        ).strip()
        runtime.stop()
        workflow = json.loads(WORKFLOW_FILE.read_text(encoding="utf-8"))
        webhook = next(
            node
            for node in workflow["nodes"]
            if node["type"] == "n8n-nodes-base.webhook"
        )
        clone = json.loads(json.dumps(webhook))
        clone["id"] = "clone-webhook-rel-005"
        clone["name"] = "Clone Webhook"
        clone["position"] = [webhook["position"][0], webhook["position"][1] + 180]
        workflow["nodes"].append(clone)
        broken = tmp_path / "publish-conflict.json"
        broken.write_text(json.dumps(workflow), encoding="utf-8")
        with pytest.raises(stack.StackError, match="publish:workflow failed"):
            stack.prepare_workflow(runtime.config, broken)
        assert _owner_present(runtime.config)
        assert (
            runtime.config.workflow_marker.read_text(encoding="utf-8").strip()
            == marker_before
        )
        runtime.start()
        with LiveAwre(tmp_path / "awre"):
            response = submit(runtime, "rel-005")
            assert response.status_code == 200
            assert response.json()["branch"] == "HUMAN_REVIEW"
            assert response.json()["message"] != "UPDATED-PUBLISHED-MESSAGE"
    finally:
        runtime.stop()


def test_rel_006_a_stale_marker_and_an_interrupted_update_are_retried_safely(
    tmp_path: Path,
) -> None:
    runtime = N8nRuntime("rel-retry", port=15724)
    _fresh(runtime)
    try:
        runtime.start()
        _setup_owner(runtime)
        runtime.stop()
        runtime.config.workflow_marker.write_text("0" * 64, encoding="utf-8")
        runtime.start()
        marker = runtime.config.workflow_marker.read_text(encoding="utf-8").strip()
        assert marker != "0" * 64 and len(marker) == 64
        assert _owner_present(runtime.config)
        runtime.stop()
        runtime.config.update_flag.write_text(marker, encoding="utf-8")
        runtime.start()
        assert not runtime.config.update_flag.exists()
        assert (
            runtime.config.workflow_marker.read_text(encoding="utf-8").strip() == marker
        )
        assert _owner_present(runtime.config)
        with LiveAwre(tmp_path / "awre"):
            response = submit(runtime, "rel-006")
            assert response.status_code == 200
            assert response.json()["branch"] == "HUMAN_REVIEW"
    finally:
        runtime.stop()


def test_rel_004_to_006_a_failed_update_keeps_the_previous_state(
    tmp_path: Path,
) -> None:
    runtime = N8nRuntime("rel-fail", port=15720)
    _fresh(runtime)
    try:
        runtime.start()
        _setup_owner(runtime)
        marker_before = runtime.config.workflow_marker.read_text(
            encoding="utf-8"
        ).strip()
        runtime.stop()
        broken = tmp_path / "broken.json"
        broken.write_text("{not-json", encoding="utf-8")
        with pytest.raises(stack.StackError):
            stack.prepare_workflow(runtime.config, broken)
        assert _owner_present(runtime.config)
        assert (
            runtime.config.workflow_marker.read_text(encoding="utf-8").strip()
            == marker_before
        )
        runtime.start()
        with LiveAwre(tmp_path / "awre"):
            response = submit(runtime, "rel-004")
            assert response.status_code == 200
            assert response.json()["branch"] == "HUMAN_REVIEW"
    finally:
        runtime.stop()


def test_rel_011_partial_startup_stops_only_the_process_that_start_created(
    tmp_path: Path,
) -> None:
    config = stack.StackConfig(
        state_root=tmp_path / "state",
        awre_database=tmp_path / "awre.db",
        awre_port=18020,
        n8n_port=15730,
    )
    holder = __import__("socket").socket()
    holder.bind(("127.0.0.1", config.n8n_port))
    holder.listen(1)
    try:
        stack.start_awre(config)
        with pytest.raises(stack.StackError, match="already in use"):
            stack.start_n8n(config)
        stack.stop_awre(config)
        assert stack.port_in_use(config.awre_port) is False
        assert holder.fileno() != -1
    finally:
        holder.close()
        stack.stop_all(config)


def test_rel_012_to_015_and_026_oversized_rejection_and_provenance(
    tmp_path: Path,
) -> None:
    runtime = N8nRuntime("rel-size", port=15740)
    try:
        runtime.start()
        with LiveAwre(tmp_path / "awre") as live:
            one = submit(runtime, "rel-012-one", invoice=b"a" * (1_048_576 + 1))
            assert one.status_code == 413
            assert one.json()["rejection"]["code"] == "FILE_TOO_LARGE"
            assert one.json()["retry"] is None
            oversized = submit(
                runtime, "rel-012", contract=b"c" * 1_500_000, invoice=b"i" * 1_500_000
            )
            assert oversized.status_code == 413
            assert "BACKEND_UNAVAILABLE" not in oversized.text
            boundary = "RELFRAME"

            def part(name: str, filename: str, data: bytes) -> bytes:
                return (
                    (
                        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                        "Content-Type: text/plain\r\n\r\n"
                    ).encode()
                    + data
                    + b"\r\n"
                )

            framed = (
                part("contract", "c" * 20000 + ".txt", b"a" * 1_048_576)
                + part("invoice", "invoice.txt", b"b" * 1_048_576)
                + f"--{boundary}--\r\n".encode()
            )
            framed_response = httpx.post(
                runtime.webhook_url,
                content=framed,
                headers={
                    "Content-Type": f"multipart/form-data; boundary={boundary}",
                    "Idempotency-Key": "rel-012-frame",
                },
                timeout=60,
            )
            assert framed_response.status_code == 413
            assert framed_response.json()["rejection"]["code"] == "REQUEST_TOO_LARGE"
            assert framed_response.json()["retry"] is None
            assert "BACKEND_UNAVAILABLE" not in framed_response.text
            body = oversized.json()
            # n8n 2.50.16 uses N8N_FORMDATA_FILE_SIZE_MAX as both the per-file and the total
            # file-byte limit (formidable sets maxTotalFileSize to maxFileSize). Two 1.5 MB
            # files exceed that 2 MiB total, so n8n itself answers 413. A request that n8n
            # accepts is rejected by the workflow from the bytes it actually received.
            if "automation_version" in body:
                assert body["rejection"]["code"] == "FILE_TOO_LARGE"
                assert body["retry"] is None
                assert body["automation_status"] == "REQUEST_REJECTED_AT_GATEWAY"
            else:
                assert body["code"] == 413
                assert (
                    body["message"]
                    == "The submitted form data exceeds the allowed size."
                )
            assert live.provider.calls == 0
            counts = {
                name: sqlite3.connect(f"file:{live.db.as_posix()}?mode=ro", uri=True)
                .execute(f"SELECT COUNT(*) FROM {name}")
                .fetchone()[0]
                for name in ("invoice_records", "workflow_executions", "review_items")
            }
            assert counts == {
                "invoice_records": 0,
                "workflow_executions": 0,
                "review_items": 0,
            }

        down = submit(runtime, "rel-015")
        assert down.status_code == 503
        assert down.json()["awre"]["error_code"] == "BACKEND_UNAVAILABLE"
        assert down.json()["retry"]["allowed"] is True

        with LiveAwre(tmp_path / "awre-ok") as live:
            fresh = submit(runtime, "rel-026")
            replay = submit(runtime, "rel-026")
            assert fresh.status_code == 200 and replay.status_code == 200
            stored = fresh.json()["provenance"]["execution_provenance"]
            assert stored["contract"]["provider_name"] == "offline-demo-simulated"
            assert stored["invoice"]["execution_mode"] == "mock"
            assert stored["contract"]["simulated"] is True
            assert replay.json()["provenance"]["execution_provenance"] == stored
            assert replay.json()["result_origin"] == "STORED_RESULT_REPLAY"
            assert fresh.json()["safety"]["financial_approval"] is False
            direct = httpx.get(
                f"http://127.0.0.1:8000/api/v1/workflows/{fresh.json()['awre']['workflow_execution_id']}",
                timeout=30,
            )
            assert direct.json()["data"]["execution_provenance"] == stored
            assert live.provider.calls == 2
    finally:
        runtime.stop()
