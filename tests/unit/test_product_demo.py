"""Product demonstration isolation, reset boundaries and scenario correctness.

Expected outcomes are literals taken from the documented synthetic documents. They are not
read back from the demonstration script.
"""

from __future__ import annotations

import importlib.util
import socket
import sqlite3
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from tests.api_helpers import (
    CONFLICT,
    CONTRACT,
    MATCHING,
    MISREAD,
    OVERBILLED,
    ApiEnv,
    submit,
)
from tests.n8n_support import stack

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_SCRIPT = REPO_ROOT / "scripts" / "product_demo.py"


def _load_demo():
    spec = importlib.util.spec_from_file_location("awre_product_demo", DEMO_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["awre_product_demo"] = module
    spec.loader.exec_module(module)
    return module


demo = _load_demo()


def _source_amount(path: Path, label: str) -> Decimal:
    prefix = f"{label}:"
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(prefix):
            return Decimal(line.split(":", 1)[1].strip())
    raise AssertionError(f"{path.name} has no {label}")


def test_demo_007_source_documents_define_the_overbilling_discrepancy() -> None:
    contract = _source_amount(CONTRACT, "Total Contract Value")
    matching = _source_amount(MATCHING, "Total Amount")
    overbilled = _source_amount(OVERBILLED, "Total Amount")
    assert contract == Decimal("1250.00")
    assert matching == Decimal("1250.00")
    assert overbilled == Decimal("1400.00")
    assert overbilled - contract == Decimal("150.00")
    misread_text = MISREAD.read_text(encoding="utf-8")
    assert "Total Amount: 1250.00" in misread_text
    assert "INV-2090" in misread_text


def test_demo_007_guided_scenarios_use_the_real_api(tmp_path: Path) -> None:
    env = ApiEnv(tmp_path)
    with env.client() as client:
        matching = submit(client, "demo-match", invoice=MATCHING)
        assert matching.status_code == 200
        assert matching.json()["data"]["outcome"] == "READY_FOR_HUMAN_REVIEW"
        assert matching.json()["data"]["financial_approval"] is False
        assert matching.json()["data"]["payment_action"] is False

        over = submit(client, "demo-over", invoice=OVERBILLED)
        assert over.status_code == 200
        over_data = over.json()["data"]
        assert over_data["outcome"] == "BUSINESS_EXCEPTION"
        detail = client.get(
            f"/api/v1/workflows/{over_data['workflow_execution_id']}"
        ).json()["data"]
        amount_rules = [
            rule
            for rule in detail["business_report"]["rule_results"]
            if rule["rule_id"] == "RULE-004"
        ]
        assert amount_rules[0]["monetary_discrepancy"] == "150.00"
        assert amount_rules[0]["expected_value"] == "1250.00"
        assert amount_rules[0]["observed_value"] == "1400.00"

        misread = submit(client, "demo-misread", invoice=MISREAD)
        assert misread.json()["data"]["outcome"] == "SOURCE_VERIFICATION_REQUIRED"

        duplicate = submit(client, "demo-dup", invoice=MATCHING)
        assert duplicate.json()["data"]["outcome"] == "DUPLICATE_BLOCKED"

        before = sqlite3.connect(f"file:{env.db.as_posix()}?mode=ro", uri=True)
        try:
            counts_before = (
                before.execute("SELECT COUNT(*) FROM invoice_records").fetchone()[0],
                before.execute("SELECT COUNT(*) FROM workflow_executions").fetchone()[
                    0
                ],
                before.execute("SELECT COUNT(*) FROM review_items").fetchone()[0],
            )
        finally:
            before.close()
        replay = submit(client, "demo-match", invoice=MATCHING)
        assert replay.json()["data"]["outcome"] == "IDEMPOTENT_REPLAY"
        after = sqlite3.connect(f"file:{env.db.as_posix()}?mode=ro", uri=True)
        try:
            counts_after = (
                after.execute("SELECT COUNT(*) FROM invoice_records").fetchone()[0],
                after.execute("SELECT COUNT(*) FROM workflow_executions").fetchone()[0],
                after.execute("SELECT COUNT(*) FROM review_items").fetchone()[0],
            )
        finally:
            after.close()
        assert counts_after == counts_before

        review_id = over_data["review"]["review_item_id"]
        review = client.get(f"/api/v1/reviews/{review_id}").json()["data"]
        decision = client.post(
            f"/api/v1/reviews/{review_id}/decision",
            json={
                "disposition": "ACKNOWLEDGE",
                "expected_version": review["review"]["version"],
                "note": "Independent test acknowledgement. Not a payment.",
            },
        )
        assert decision.status_code == 200
        stored = client.get(f"/api/v1/reviews/{review_id}").json()["data"]
        assert stored["decisions"][0]["disposition"] == "ACKNOWLEDGE"
        assert stored["review"]["state"] == "ACKNOWLEDGED"

        conflict = submit(client, "demo-conflict", invoice=CONFLICT)
        assert conflict.json()["data"]["outcome"] == "DUPLICATE_CONFLICT"

    connection = sqlite3.connect(f"file:{env.db.as_posix()}?mode=ro", uri=True)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert (
            connection.execute("SELECT COUNT(*) FROM review_decisions").fetchone()[0]
            == 1
        )
        flags = connection.execute(
            "SELECT financial_approval, payment_action FROM workflow_executions"
        ).fetchall()
        assert flags
        assert all(row == (0, 0) for row in flags)
    finally:
        connection.close()


def test_demo_005_the_demo_refuses_an_owner_database(tmp_path: Path) -> None:
    owner_db = tmp_path / "owner" / "awre-stack.db"
    owner_db.parent.mkdir()
    owner_db.write_bytes(b"owner-database")
    paths = demo.DemoPaths(
        root=tmp_path / "product-demo",
        database=owner_db,
        owner_stack=tmp_path / "owner",
        owner_stack_db=owner_db,
        owner_api_db=tmp_path / "awre-api.db",
    )
    with pytest.raises(demo.DemoError, match="owner database"):
        demo.demo_config(paths, awre_port=18010, n8n_port=18020)


def test_demo_006_reset_deletes_only_the_owned_demo_directory(tmp_path: Path) -> None:
    owner_stack = tmp_path / "stack"
    owner_stack.mkdir()
    owner_db = owner_stack / "awre-stack.db"
    owner_db.write_bytes(b"owner-stack-bytes")
    owner_api = tmp_path / "awre-api.db"
    owner_api.write_bytes(b"owner-api-bytes")
    demo_root = tmp_path / "product-demo"
    demo_root.mkdir()
    demo_db = demo_root / "awre-demo.db"
    demo_db.write_bytes(b"demo-bytes")
    (demo_root / "n8n-data").mkdir()
    paths = demo.DemoPaths(
        root=demo_root,
        database=demo_db,
        owner_stack=owner_stack,
        owner_stack_db=owner_db,
        owner_api_db=owner_api,
    )
    config = stack.StackConfig(
        runtime_dir=tmp_path / "rt",
        state_root=demo_root,
        awre_database=demo_db,
        awre_port=18010,
        n8n_port=18020,
    )
    demo.reset_demo(paths, config)
    assert not demo_root.exists()
    assert owner_db.read_bytes() == b"owner-stack-bytes"
    assert owner_api.read_bytes() == b"owner-api-bytes"
    assert owner_stack.is_dir()


def test_demo_006_reset_refuses_the_owner_stack_directory(tmp_path: Path) -> None:
    owner_stack = tmp_path / "product-demo"
    owner_stack.mkdir()
    paths = demo.DemoPaths(
        root=owner_stack,
        database=owner_stack / "awre-demo.db",
        owner_stack=owner_stack,
        owner_stack_db=owner_stack / "awre-stack.db",
        owner_api_db=tmp_path / "awre-api.db",
    )
    with pytest.raises(demo.DemoError, match="owner n8n directory"):
        demo.owned_demo_root(paths)


def test_demo_004_api_prerequisites_do_not_require_n8n() -> None:
    stack.check_api_prerequisites()
    source = (REPO_ROOT / "integrations" / "n8n" / "stack.py").read_text(
        encoding="utf-8"
    )
    assert "def check_api_prerequisites" in source
    assert "--awre-only" in source


def test_demo_011_the_demo_script_requires_no_credentials() -> None:
    source = DEMO_SCRIPT.read_text(encoding="utf-8")
    assert "GEMINI_API_KEY" not in source
    assert ".env" in source
    assert "financial approval" in source.lower() or "no payment" in source.lower()
    dashboard = (
        REPO_ROOT / "src" / "awre" / "dashboard" / "static" / "index.html"
    ).read_text(encoding="utf-8")
    assert "No financial approval or payment execution" in dashboard


@pytest.mark.skipif(sys.platform != "win32", reason="Windows stack process identity")
def test_demo_002_and_003_repeated_start_and_occupied_port(tmp_path: Path) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = stack.StackConfig(
        runtime_dir=tmp_path / "rt",
        state_root=tmp_path / "state",
        awre_database=tmp_path / "state" / "awre.db",
        awre_port=port,
        n8n_port=port + 1,
    )
    try:
        first = stack.start_services(config, awre_only=True)
        assert first["awre_already_running"] is False
        recorded = stack.recorded_pid(config, "awre")
        second = stack.start_services(config, awre_only=True)
        assert second["awre_already_running"] is True
        assert stack.recorded_pid(config, "awre") == recorded
        assert stack._http_ok(f"{config.awre_url}/dashboard")
    finally:
        stack.stop_all(config)

    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    occupied = holder.getsockname()[1]
    blocked = stack.StackConfig(
        runtime_dir=tmp_path / "rt2",
        state_root=tmp_path / "state2",
        awre_database=tmp_path / "state2" / "awre.db",
        awre_port=occupied,
        n8n_port=occupied + 1,
    )
    try:
        with pytest.raises(stack.StackError, match="already in use"):
            stack.start_services(blocked, awre_only=True)
        assert holder.fileno() != -1
    finally:
        holder.close()
        stack.stop_all(blocked)
